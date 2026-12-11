import json
import re
from datetime import date, timedelta
from typing import Any

import httpx
from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_ai_credentials, get_razorpay_credentials
from app.models import (
    BerthType, CoachClass, SavedPassenger, Station, Train, TrainRoute, TrainScheduleInventory
)
from app.schemas.ai import AiActionPayload, AiChatRequest, AiChatResponse
from app.schemas.bookings import BookingLockRequest, BookingResponse, PassengerInput
from app.services.availability_service import get_segment_availability
from app.services.booking_engine import lock_and_allocate_seats

CONFIRM_PATTERN = re.compile(
    r"\b(yes|yep|yeah|confirm|confirmed|book it|proceed|go ahead|lock it|pay now|ok book)\b",
    re.IGNORECASE,
)

CLASS_ORDER_FOR_UPGRADE = ["3A", "2A", "SL"]

ALIAS_SYNONYMS = {
    "me": "me",
    "myself": "me",
    "self": "me",
    "i": "me",
    "wife": "wife",
    "spouse": "wife",
    "partner": "wife",
    "husband": "husband",
    "father": "father",
    "dad": "father",
    "papa": "father",
    "mother": "mother",
    "mom": "mother",
    "mama": "mother",
    "son": "son",
    "daughter": "daughter",
    "brother": "brother",
    "sister": "sister",
    "friend": "friend",
}

ALIAS_EXTRACT_PATTERN = re.compile(
    r"\b(?:my\s+)?(myself|self|me|wife|spouse|partner|husband|father|dad|papa|mother|mom|mama|son|daughter|brother|sister|friend)\b",
    re.IGNORECASE,
)


async def get_saved_passengers_tool(
    db: AsyncSession, user_id: int, labels: list[str] | None = None
) -> dict[str, Any]:
    """Fetch reusable passenger profiles for the current user by label (e.g., ['me', 'wife'])."""
    rows = (
        await db.execute(
            select(SavedPassenger)
            .where(SavedPassenger.user_id == user_id)
            .order_by(SavedPassenger.id.asc())
        )
    ).scalars().all()

    by_label = {r.label.lower(): r for r in rows}

    if not labels:
        return {
            "profiles": [
                {
                    "label": r.label,
                    "name": r.name,
                    "age": r.age,
                    "gender": r.gender,
                    "berth_preference": r.default_berth_preference.value if r.default_berth_preference else None,
                }
                for r in rows
            ],
            "missing_labels": [],
        }

    matched: list[dict[str, Any]] = []
    missing: list[str] = []
    seen: set[str] = set()
    for raw_lbl in labels:
        norm = ALIAS_SYNONYMS.get(raw_lbl.strip().lower(), raw_lbl.strip().lower())
        if norm in seen:
            continue
        seen.add(norm)
        prof = by_label.get(norm)
        if prof:
            matched.append(
                {
                    "label": prof.label,
                    "name": prof.name,
                    "age": prof.age,
                    "gender": prof.gender,
                    "berth_preference": prof.default_berth_preference.value if prof.default_berth_preference else None,
                }
            )
        else:
            missing.append(norm)

    return {"profiles": matched, "missing_labels": missing}


def _extract_requested_profile_labels(text: str) -> list[str]:
    labels: list[str] = []
    for m in ALIAS_EXTRACT_PATTERN.finditer(text):
        norm = ALIAS_SYNONYMS.get(m.group(1).lower(), m.group(1).lower())
        if norm not in labels:
            labels.append(norm)
    return labels


def _parse_date_str(raw: str | None) -> date:
    if not raw:
        return date.today() + timedelta(days=1)
    cleaned = raw.strip().lower()
    if cleaned == "today":
        return date.today()
    if cleaned == "tomorrow":
        return date.today() + timedelta(days=1)
    if cleaned in ("day after tomorrow", "day after"):
        return date.today() + timedelta(days=2)
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        return date.today() + timedelta(days=1)


def _normalize_class(raw: str | None) -> str | None:
    if not raw:
        return None
    u = raw.strip().upper().replace(" ", "")
    if u in ("3A", "3AC", "AC3", "3TIER", "3-TIER", "IIIAC"):
        return "3A"
    if u in ("2A", "2AC", "AC2", "2TIER", "2-TIER", "IIAC"):
        return "2A"
    if u in ("SL", "SLEEPER"):
        return "SL"
    return None


def _normalize_berth(raw: str | None) -> str | None:
    if not raw:
        return None
    u = raw.strip().upper()
    if u in ("SL", "SIDE LOWER", "SIDELOWER"):
        return "SL"
    if u in ("SU", "SIDE UPPER", "SIDEUPPER"):
        return "SU"
    if u in ("LB", "LOWER", "LOWER BERTH"):
        return "LB"
    if u in ("MB", "MIDDLE", "MIDDLE BERTH"):
        return "MB"
    if u in ("UB", "UPPER", "UPPER BERTH"):
        return "UB"
    return None


def _normalize_gender(raw: str | None) -> str:
    if not raw:
        return "M"
    u = raw.strip().upper()
    if u.startswith("F") or u == "WOMAN":
        return "F"
    if u.startswith("O"):
        return "O"
    return "M"


def _pick_best_class(classes: list[dict[str, Any]], preferred: str | None) -> tuple[dict[str, Any] | None, str]:
    """Select the fastest confirmed/RAC class, avoiding WL when another class has seats."""
    by_code = {
        (c["coach_class"].value if isinstance(c["coach_class"], CoachClass) else str(c["coach_class"])): c
        for c in classes
    }

    if preferred and preferred in by_code:
        pref_info = by_code[preferred]
        if pref_info["availability_type"] == "AVAILABLE":
            return pref_info, f"{preferred} has confirmed seats ({pref_info['status_label']})."

    # Prefer AVAILABLE in requested or other classes before RAC, and RAC before WL
    candidates = [preferred] + [c for c in CLASS_ORDER_FOR_UPGRADE if c != preferred]
    for avail_target in ("AVAILABLE", "RAC", "WAITLIST"):
        for code in candidates:
            if code and code in by_code and by_code[code]["availability_type"] == avail_target:
                info = by_code[code]
                if preferred and code != preferred and preferred in by_code:
                    return info, (
                        f"Requested {preferred} is {by_code[preferred]['status_label']}; "
                        f"fastest confirmed/better option is {code} ({info['status_label']} at ₹{info['fare']})."
                    )
                return info, f"Best available option is {code} ({info['status_label']} at ₹{info['fare']})."

    first = classes[0] if classes else None
    return first, "All classes are currently REGRET on this date."


async def check_availability_tool(
    db: AsyncSession,
    train_query: str | None = None,
    source_code: str | None = None,
    dest_code: str | None = None,
    travel_date: str | None = None,
    preferred_class: str | None = None,
) -> dict[str, Any]:
    """Search live train & segment availability across SL, 3A, 2A (plus +1/+2 days if full)."""
    target_date = _parse_date_str(travel_date)
    pref_cls = _normalize_class(preferred_class)

    train: Train | None = None
    if train_query:
        q = train_query.strip()
        stmt = (
            select(Train)
            .options(selectinload(Train.routes).selectinload(TrainRoute.station))
            .where(or_(Train.train_number == q, Train.name.ilike(f"%{q}%")))
            .limit(1)
        )
        train = (await db.execute(stmt)).scalar_one_or_none()

    if not train and source_code and dest_code:
        src_u, dst_u = source_code.strip().upper(), dest_code.strip().upper()
        all_trains = (
            await db.execute(select(Train).options(selectinload(Train.routes).selectinload(TrainRoute.station)))
        ).scalars().all()
        for t in all_trains:
            seqs = {r.station.code: r.stop_sequence for r in t.routes}
            if src_u in seqs and dst_u in seqs and seqs[src_u] < seqs[dst_u]:
                train = t
                break

    if not train:
        return {"found": False, "error": "No matching train found for your query."}

    ordered_routes = sorted(train.routes, key=lambda r: r.stop_sequence)
    if len(ordered_routes) < 2:
        return {"found": False, "error": f"Train {train.train_number} has incomplete route stops."}

    src_rt = ordered_routes[0]
    dst_rt = ordered_routes[-1]
    if source_code:
        match_src = next((r for r in ordered_routes if r.station.code == source_code.strip().upper()), None)
        if match_src:
            src_rt = match_src
    if dest_code:
        match_dst = next((r for r in ordered_routes if r.station.code == dest_code.strip().upper()), None)
        if match_dst:
            dst_rt = match_dst

    if src_rt.stop_sequence >= dst_rt.stop_sequence:
        src_rt, dst_rt = ordered_routes[0], ordered_routes[-1]

    distance_km = max(1, dst_rt.distance_from_source_km - src_rt.distance_from_source_km)

    # Check schedule exists for date
    inv_exists = await db.scalar(
        select(TrainScheduleInventory.id).where(
            TrainScheduleInventory.train_id == train.id,
            TrainScheduleInventory.travel_date == target_date,
        )
    )
    if not inv_exists:
        return {
            "found": False,
            "error": f"No schedule found for {train.train_number} {train.name} on {target_date.isoformat()}.",
        }

    classes = await get_segment_availability(
        db=db,
        train_id=train.id,
        travel_date=target_date,
        from_seq=src_rt.stop_sequence,
        to_seq=dst_rt.stop_sequence,
        distance_km=distance_km,
        base_rate=train.base_fare_per_km,
    )
    serialized_classes = [
        {
            "coach_class": c["coach_class"].value if isinstance(c["coach_class"], CoachClass) else str(c["coach_class"]),
            "fare": c["fare"],
            "status_label": c["status_label"],
            "availability_type": c["availability_type"],
            "available_count": c["available_count"],
        }
        for c in classes
    ]

    best_cls, reason = _pick_best_class(serialized_classes, pref_cls)

    # If best on target_date is WAITLIST or REGRET, probe +1 and +2 days for an AVAILABLE/RAC option
    alternative_date = None
    if best_cls and best_cls["availability_type"] in ("WAITLIST", "REGRET"):
        for delta in (1, 2):
            alt_d = target_date + timedelta(days=delta)
            alt_inv = await db.scalar(
                select(TrainScheduleInventory.id).where(
                    TrainScheduleInventory.train_id == train.id,
                    TrainScheduleInventory.travel_date == alt_d,
                )
            )
            if not alt_inv:
                continue
            alt_classes = await get_segment_availability(
                db=db,
                train_id=train.id,
                travel_date=alt_d,
                from_seq=src_rt.stop_sequence,
                to_seq=dst_rt.stop_sequence,
                distance_km=distance_km,
                base_rate=train.base_fare_per_km,
            )
            alt_serialized = [
                {
                    "coach_class": c["coach_class"].value if isinstance(c["coach_class"], CoachClass) else str(c["coach_class"]),
                    "fare": c["fare"],
                    "status_label": c["status_label"],
                    "availability_type": c["availability_type"],
                    "available_count": c["available_count"],
                }
                for c in alt_classes
            ]
            alt_best, _ = _pick_best_class(alt_serialized, pref_cls)
            if alt_best and alt_best["availability_type"] in ("AVAILABLE", "RAC"):
                alternative_date = {
                    "travel_date": alt_d.isoformat(),
                    "coach_class": alt_best["coach_class"],
                    "status_label": alt_best["status_label"],
                    "fare": alt_best["fare"],
                }
                break

    return {
        "found": True,
        "train_id": train.id,
        "train_number": train.train_number,
        "train_name": train.name,
        "source_code": src_rt.station.code,
        "source_name": src_rt.station.name,
        "dest_code": dst_rt.station.code,
        "dest_name": dst_rt.station.name,
        "departure_time": src_rt.departure_time.strftime("%H:%M") if src_rt.departure_time else None,
        "arrival_time": dst_rt.arrival_time.strftime("%H:%M") if dst_rt.arrival_time else None,
        "distance_km": distance_km,
        "travel_date": target_date.isoformat(),
        "classes": serialized_classes,
        "recommended_class": best_cls["coach_class"] if best_cls else (pref_cls or "3A"),
        "recommendation_reason": reason,
        "alternative_date": alternative_date,
    }


async def lock_seat_tool(
    db: AsyncSession,
    user_id: int,
    train_id: int,
    travel_date: str,
    source_code: str,
    dest_code: str,
    coach_class: str,
    passengers: list[dict[str, Any]],
) -> dict[str, Any]:
    """Atomically lock seats for 5 minutes and return BookingResponse dict."""
    norm_cls = _normalize_class(coach_class) or "3A"
    pax_inputs = [
        PassengerInput(
            name=str(p["name"]).strip()[:100],
            age=int(p["age"]),
            gender=_normalize_gender(p.get("gender")),
            berth_preference=BerthType(_normalize_berth(p.get("berth_preference")))
            if _normalize_berth(p.get("berth_preference"))
            else None,
        )
        for p in passengers
    ]
    req = BookingLockRequest(
        train_id=int(train_id),
        travel_date=_parse_date_str(travel_date),
        source_code=source_code.strip().upper(),
        dest_code=dest_code.strip().upper(),
        coach_class=CoachClass(norm_cls),
        passengers=pax_inputs,
    )
    booking = await lock_and_allocate_seats(db=db, user_id=user_id, payload=req)
    return BookingResponse.model_validate(booking).model_dump(mode="json")


def _extract_passengers_from_text(text: str, default_berth: str | None) -> list[dict[str, Any]]:
    passengers: list[dict[str, Any]] = []

    # Pattern 1: CSV / multi-line rows or "for Name, Age, Gender[, Berth]"
    line_pattern = re.compile(
        r"(?:^|[\n;]|\bfor\s*:?\s*)([A-Za-z]{2,20}(?:\s+[A-Za-z]{1,20}){0,2})\s*,\s*(\d{1,3})\s*,\s*(Male|Female|Other|M|F|O)(?:\s*,\s*(Side Lower|Side Upper|Lower|Middle|Upper|LB|MB|UB|SL|SU))?",
        re.IGNORECASE | re.MULTILINE,
    )
    for m in line_pattern.finditer(text):
        name = re.split(r"\bfor\s+", m.group(1).strip(), flags=re.IGNORECASE)[-1].strip()
        if len(name) >= 2:
            passengers.append(
                {
                    "name": name.title(),
                    "age": max(1, min(120, int(m.group(2)))),
                    "gender": _normalize_gender(m.group(3)),
                    "berth_preference": _normalize_berth(m.group(4)) or default_berth,
                }
            )
    if passengers:
        return passengers[:6]

    # Pattern 2: Natural phrasing without commas, e.g. "for Rahul 28 Male" / "for Priya 25 F"
    nat_pattern = re.compile(
        r"(?:\bfor\s+|\bpassenger\s+)([A-Za-z]{2,20}(?:\s+[A-Za-z]{1,20}){0,2})\s+(?:aged?\s+)?(\d{1,3})\s*(?:yrs?|years?|yo)?\s*(?:,|\s)+\s*(Male|Female|Other|M|F|O)\b",
        re.IGNORECASE,
    )
    for m in nat_pattern.finditer(text):
        name = re.split(r"\bfor\s+", m.group(1).strip(), flags=re.IGNORECASE)[-1].strip()
        if len(name) >= 2:
            passengers.append(
                {
                    "name": name.title(),
                    "age": max(1, min(120, int(m.group(2)))),
                    "gender": _normalize_gender(m.group(3)),
                    "berth_preference": default_berth,
                }
            )

    return passengers[:6]


async def _extract_intent_from_message(db: AsyncSession, text: str) -> dict[str, Any]:
    # Date extraction
    travel_date = None
    iso_m = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", text)
    if iso_m:
        travel_date = iso_m.group(1)
    elif re.search(r"\bday after tomorrow\b", text, re.IGNORECASE):
        travel_date = (date.today() + timedelta(days=2)).isoformat()
    elif re.search(r"\btomorrow\b", text, re.IGNORECASE):
        travel_date = (date.today() + timedelta(days=1)).isoformat()
    elif re.search(r"\btoday\b", text, re.IGNORECASE):
        travel_date = date.today().isoformat()
    else:
        travel_date = (date.today() + timedelta(days=1)).isoformat()

    # Class extraction
    cls_m = re.search(r"\b(3AC|2AC|AC\s*3|AC\s*2|3A|2A|SL|Sleeper)\b", text, re.IGNORECASE)
    preferred_class = _normalize_class(cls_m.group(1)) if cls_m else None

    # Berth extraction
    berth_m = re.search(
        r"\b(side\s+lower|side\s+upper|lower\s+berth|middle\s+berth|upper\s+berth|lower|middle|upper|LB|MB|UB|SU)\b",
        text,
        re.IGNORECASE,
    )
    berth_pref = _normalize_berth(berth_m.group(1)) if berth_m else None

    # Train number or train name match against DB
    train_query = None
    num_m = re.search(r"\b(\d{5})\b", text)
    if num_m:
        train_query = num_m.group(1)
    else:
        trains = (await db.execute(select(Train))).scalars().all()
        low_text = text.lower()
        for t in trains:
            if t.name.lower() in low_text:
                train_query = t.train_number
                break
        if not train_query:
            # Partial token match (e.g. "Rajdhani", "Shatabdi", "Karnataka", "Duronto")
            for t in trains:
                words = [w for w in re.split(r"[\s\-]+", t.name.lower()) if len(w) >= 4 and w not in ("express", "mail")]
                if any(w in low_text for w in words):
                    train_query = t.train_number
                    break

    # Station extraction (from X to Y)
    source_code = None
    dest_code = None
    route_m = re.search(r"\bfrom\s+([A-Za-z ]{2,25}?)\s+to\s+([A-Za-z ]{2,25}?)(?=\s+(?:for|on|in|tomorrow|today|$))", text, re.IGNORECASE)
    if route_m:
        stations = (await db.execute(select(Station))).scalars().all()
        src_q, dst_q = route_m.group(1).strip().lower(), route_m.group(2).strip().lower()
        for s in stations:
            if s.code.lower() == src_q or src_q in s.city.lower() or src_q in s.name.lower():
                source_code = s.code
            if s.code.lower() == dst_q or dst_q in s.city.lower() or dst_q in s.name.lower():
                dest_code = s.code

    passengers = _extract_passengers_from_text(text, berth_pref)
    requested_labels = [] if passengers else _extract_requested_profile_labels(text)

    return {
        "train_query": train_query,
        "source_code": source_code,
        "dest_code": dest_code,
        "travel_date": travel_date,
        "preferred_class": preferred_class,
        "berth_preference": berth_pref,
        "passengers": passengers,
        "requested_labels": requested_labels,
    }


TOOL_DECLARATIONS = [
    {
        "name": "get_saved_passengers_tool",
        "description": (
            "Fetch saved passenger profiles for the logged-in user (e.g., 'me', 'wife', 'father'). "
            "Always call this when the user refers to themselves or family members like 'me and my wife'."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "labels": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional profile labels like ['me', 'wife']. Omit to list all saved profiles.",
                }
            },
        },
    },
    {
        "name": "check_availability_tool",
        "description": (
            "Query live SQLite database for train route and segment-aware seat availability across SL, 3A, and 2A. "
            "Always call this before recommending or locking seats; never guess availability."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "train_query": {"type": "string", "description": "5-digit train number or train name (e.g. '12951' or 'Mumbai Rajdhani')"},
                "source_code": {"type": "string", "description": "Optional source station code (e.g. 'CSMT', 'SBC')"},
                "dest_code": {"type": "string", "description": "Optional destination station code (e.g. 'NDLS')"},
                "travel_date": {"type": "string", "description": "Journey date in YYYY-MM-DD (or 'today'/'tomorrow')"},
                "preferred_class": {"type": "string", "enum": ["SL", "3A", "2A"]},
            },
        },
    },
    {
        "name": "lock_seat_tool",
        "description": (
            "Lock confirmed/RAC/WL seats atomically for 5 minutes after user explicitly confirms the itinerary. "
            "Returns the locked booking with PNR so the UI can open Razorpay Checkout."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "train_id": {"type": "integer"},
                "travel_date": {"type": "string", "description": "YYYY-MM-DD"},
                "source_code": {"type": "string"},
                "dest_code": {"type": "string"},
                "coach_class": {"type": "string", "enum": ["SL", "3A", "2A"]},
                "passengers": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "age": {"type": "integer"},
                            "gender": {"type": "string", "enum": ["M", "F", "O"]},
                            "berth_preference": {"type": "string", "enum": ["LB", "MB", "UB", "SL", "SU"]},
                        },
                        "required": ["name", "age", "gender"],
                    },
                },
            },
            "required": ["train_id", "travel_date", "source_code", "dest_code", "coach_class", "passengers"],
        },
    },
]


def _build_pending_itinerary(
    avail: dict[str, Any], passengers: list[dict[str, Any]], chosen_class: str | None = None
) -> dict[str, Any]:
    cls_code = chosen_class or avail["recommended_class"]
    cls_info = next((c for c in avail["classes"] if c["coach_class"] == cls_code), avail["classes"][0])
    return {
        "train_id": avail["train_id"],
        "train_number": avail["train_number"],
        "train_name": avail["train_name"],
        "source_code": avail["source_code"],
        "dest_code": avail["dest_code"],
        "travel_date": avail["travel_date"],
        "coach_class": cls_info["coach_class"],
        "status_label": cls_info["status_label"],
        "per_pax_fare": cls_info["fare"],
        "total_fare": cls_info["fare"] * len(passengers),
        "passengers": passengers,
    }


async def _run_gemini_agent(
    db: AsyncSession, user_id: int, req: AiChatRequest, api_key: str, model: str
) -> AiChatResponse | None:
    today_iso = date.today().isoformat()
    tomorrow_iso = (date.today() + timedelta(days=1)).isoformat()
    system_text = (
        f"You are an IRCTC Railway AI Booking Assistant. Today is {today_iso}; tomorrow is {tomorrow_iso}. "
        "1) Extract train_number/name, travel_date, class_type (SL/3A/2A), passengers (name, age, gender, berth_preference). "
        "2) If the user says 'me', 'myself', 'my wife', 'my father', etc., call get_saved_passengers_tool first to resolve their saved passenger details. "
        "3) ALWAYS call check_availability_tool to inspect live SL, 3A, 2A availability; avoid WL if AVAILABLE or RAC exists in another class. "
        "4) Do NOT call lock_seat_tool unless the user explicitly confirms booking or confirm_booking=true. "
        "5) Keep replies concise and structured."
    )

    contents: list[dict[str, Any]] = []
    for h in req.history[-6:]:
        contents.append({"role": "user" if h.role == "user" else "model", "parts": [{"text": h.content}]})

    user_prompt = req.message
    if req.pending_itinerary and (req.confirm_booking or CONFIRM_PATTERN.search(req.message)):
        user_prompt += f"\n[User confirmed itinerary: {json.dumps(req.pending_itinerary)}. Call lock_seat_tool now.]"
    contents.append({"role": "user", "parts": [{"text": user_prompt}]})

    last_availability = None
    last_saved_passengers: list[dict[str, Any]] = []
    locked_booking = None
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            for _ in range(4):
                payload = {
                    "systemInstruction": {"parts": [{"text": system_text}]},
                    "contents": contents,
                    "tools": [{"functionDeclarations": TOOL_DECLARATIONS}],
                }
                res = await client.post(url, json=payload)
                if res.status_code != 200:
                    return None
                data = res.json()
                cand = (data.get("candidates") or [{}])[0]
                content = cand.get("content", {})
                parts = content.get("parts") or []
                contents.append({"role": "model", "parts": parts})

                fn_calls = [p["functionCall"] for p in parts if "functionCall" in p]
                if not fn_calls:
                    reply_text = "\n".join(p.get("text", "") for p in parts if "text" in p).strip()
                    rzp_key, rzp_secret = get_razorpay_credentials()
                    if locked_booking:
                        return AiChatResponse(
                            reply=reply_text or f"Seats locked! PNR {locked_booking['pnr']} ready for Razorpay checkout.",
                            provider="gemini",
                            availability=last_availability["classes"] if last_availability else None,
                            action=AiActionPayload(
                                type="OPEN_PAYMENT",
                                booking=BookingResponse.model_validate(locked_booking),
                                train_summary=last_availability or req.pending_itinerary,
                                auto_trigger_razorpay=bool(rzp_key and rzp_secret),
                            ),
                        )
                    pending = req.pending_itinerary
                    if not pending and last_availability:
                        extracted = await _extract_intent_from_message(db, req.message)
                        pax_list = extracted.get("passengers") or last_saved_passengers
                        if pax_list:
                            pending = _build_pending_itinerary(last_availability, pax_list)
                    return AiChatResponse(
                        reply=reply_text or "Here is what I found.",
                        provider="gemini",
                        availability=last_availability["classes"] if last_availability else None,
                        action=AiActionPayload(
                            type="CONFIRM_ITINERARY" if pending else "NONE",
                            pending_itinerary=pending,
                        ),
                    )

                fn_responses = []
                for call in fn_calls:
                    name = call["name"]
                    args = call.get("args") or {}
                    if name == "get_saved_passengers_tool":
                        tool_out = await get_saved_passengers_tool(db, user_id=user_id, **args)
                        if tool_out.get("profiles"):
                            last_saved_passengers = [
                                {
                                    "name": p["name"],
                                    "age": p["age"],
                                    "gender": p["gender"],
                                    "berth_preference": p.get("berth_preference"),
                                }
                                for p in tool_out["profiles"]
                            ]
                    elif name == "check_availability_tool":
                        tool_out = await check_availability_tool(db, **args)
                        if tool_out.get("found"):
                            last_availability = tool_out
                    elif name == "lock_seat_tool":
                        try:
                            tool_out = await lock_seat_tool(db, user_id=user_id, **args)
                            locked_booking = tool_out
                        except HTTPException as exc:
                            tool_out = {"error": exc.detail}
                    else:
                        tool_out = {"error": f"Unknown tool {name}"}
                    fn_responses.append(
                        {"functionResponse": {"name": name, "response": {"result": tool_out}}}
                    )
                contents.append({"role": "user", "parts": fn_responses})
    except httpx.HTTPError:
        return None

    return None


async def handle_ai_booking_chat(
    db: AsyncSession, user_id: int, req: AiChatRequest
) -> AiChatResponse:
    """Process natural-language booking requests via LLM function calling or built-in NLP tools."""
    ai_cfg = get_ai_credentials()
    rzp_key, rzp_secret = get_razorpay_credentials()
    has_rzp = bool(rzp_key and rzp_secret)

    # Try Google Gemini Function Calling when configured (unless direct UI button confirmation)
    if ai_cfg["gemini_api_key"] and not req.confirm_booking:
        gemini_resp = await _run_gemini_agent(
            db, user_id, req, ai_cfg["gemini_api_key"], ai_cfg["gemini_model"]
        )
        if gemini_resp:
            return gemini_resp

    # Step 3: User confirmed a pending itinerary -> call lock_seat_tool & trigger Razorpay payment
    is_confirming = req.confirm_booking or bool(req.pending_itinerary and CONFIRM_PATTERN.search(req.message))
    if is_confirming and req.pending_itinerary:
        it = req.pending_itinerary
        booking_dict = await lock_seat_tool(
            db=db,
            user_id=user_id,
            train_id=it["train_id"],
            travel_date=it["travel_date"],
            source_code=it["source_code"],
            dest_code=it["dest_code"],
            coach_class=it["coach_class"],
            passengers=it["passengers"],
        )
        pax_summary = ", ".join(
            f"{p['name']} ({p['current_status']})" for p in booking_dict["passengers"]
        )
        return AiChatResponse(
            reply=(
                f"Seats locked for 5 minutes! PNR **{booking_dict['pnr']}** "
                f"({it['train_number']} {it['train_name']} • {it['coach_class']} • ₹{booking_dict['total_fare']}). "
                f"Allocated: {pax_summary}. Opening payment checkout now..."
            ),
            provider="local-nlp",
            extracted=it,
            action=AiActionPayload(
                type="OPEN_PAYMENT",
                booking=BookingResponse.model_validate(booking_dict),
                train_summary=it,
                auto_trigger_razorpay=has_rzp,
            ),
        )

    # Step 1 & 2: Intent extraction + Saved Passenger Profile resolution + live multi-class check
    extracted = await _extract_intent_from_message(db, req.message)
    missing_profiles: list[str] = []
    if not extracted["passengers"] and extracted.get("requested_labels"):
        saved_res = await get_saved_passengers_tool(db, user_id=user_id, labels=extracted["requested_labels"])
        missing_profiles = saved_res["missing_labels"]
        if saved_res["profiles"] and not missing_profiles:
            extracted["passengers"] = [
                {
                    "name": p["name"],
                    "age": p["age"],
                    "gender": p["gender"],
                    "berth_preference": extracted.get("berth_preference") or p.get("berth_preference"),
                }
                for p in saved_res["profiles"]
            ]

    if not extracted["train_query"] and not (extracted["source_code"] and extracted["dest_code"]):
        return AiChatResponse(
            reply=(
                "Please mention a train name/number (e.g. 'Mumbai Rajdhani' or '12951') or route "
                "('from SBC to NDLS'), date, class (SL/3A/2A), and passenger details (e.g. 'Rahul, 28, Male' or 'for me and my wife')."
            ),
            provider="local-nlp",
            extracted=extracted,
        )

    avail = await check_availability_tool(
        db=db,
        train_query=extracted["train_query"],
        source_code=extracted["source_code"],
        dest_code=extracted["dest_code"],
        travel_date=extracted["travel_date"],
        preferred_class=extracted["preferred_class"],
    )
    if not avail.get("found"):
        return AiChatResponse(
            reply=avail.get("error", "Could not find train availability."),
            provider="local-nlp",
            extracted=extracted,
        )

    chosen_class = avail["recommended_class"]
    if missing_profiles:
        missing_str = ", ".join(f"'{m}'" for m in missing_profiles)
        return AiChatResponse(
            reply=(
                f"Found **{avail['train_number']} {avail['train_name']}** "
                f"({avail['source_code']} → {avail['dest_code']} on {avail['travel_date']}). "
                f"I couldn't find saved passenger profile(s) for {missing_str}. "
                "Add them under **Saved Profiles** above, or type their Name, Age, Gender."
            ),
            provider="local-nlp",
            extracted=extracted,
            availability=avail["classes"],
        )

    if not extracted["passengers"]:
        class_lines = " | ".join(f"{c['coach_class']}: {c['status_label']} (₹{c['fare']})" for c in avail["classes"])
        return AiChatResponse(
            reply=(
                f"Found **{avail['train_number']} {avail['train_name']}** "
                f"({avail['source_code']} → {avail['dest_code']} on {avail['travel_date']}). "
                f"Live availability: {class_lines}. {avail['recommendation_reason']} "
                "Please provide passenger details (e.g., 'for Rahul, 28, Male' or 'for me and my wife')."
            ),
            provider="local-nlp",
            extracted=extracted,
            availability=avail["classes"],
        )

    pending_itinerary = _build_pending_itinerary(avail, extracted["passengers"], chosen_class)

    alt_note = ""
    if avail.get("alternative_date"):
        alt = avail["alternative_date"]
        alt_note = f" (Tip: {alt['travel_date']} also has {alt['coach_class']} {alt['status_label']} at ₹{alt['fare']}.)"

    pax_desc = ", ".join(
        f"{p['name']} ({p['age']}/{p['gender']}"
        + (f", {p['berth_preference']}" if p.get("berth_preference") else "")
        + ")"
        for p in extracted["passengers"]
    )
    class_summary = " | ".join(f"{c['coach_class']}: {c['status_label']} ₹{c['fare']}" for c in avail["classes"])

    return AiChatResponse(
        reply=(
            f"**{avail['train_number']} {avail['train_name']}** ({avail['source_code']} → {avail['dest_code']}, {avail['travel_date']})\n"
            f"Live Classes: {class_summary}\n"
            f"{avail['recommendation_reason']}{alt_note}\n"
            f"Passengers: {pax_desc} | Total: ₹{pending_itinerary['total_fare']}.\n"
            "Click **Confirm & Lock Seat** (or reply 'yes') to lock seats for 5 minutes and launch Razorpay checkout."
        ),
        provider="local-nlp",
        extracted=extracted,
        availability=avail["classes"],
        action=AiActionPayload(
            type="CONFIRM_ITINERARY",
            pending_itinerary=pending_itinerary,
        ),
    )
