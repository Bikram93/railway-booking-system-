import hashlib
import hmac
import random
from datetime import datetime, timedelta
import httpx
from fastapi import HTTPException
from sqlalchemy import text, select, func, and_, or_
from sqlalchemy.orm import aliased, selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_razorpay_credentials
from app.models import (
    Train, Station, TrainRoute, Coach, Seat, TrainScheduleInventory,
    Booking, Passenger, BookingStatus, SeatLockStatus
)
from app.schemas.bookings import BookingLockRequest, PaymentCallbackRequest, RazorpayVerifyRequest
from app.services.availability_service import calculate_fare

LOCK_DURATION_MINUTES = 5


async def generate_unique_pnr(db: AsyncSession) -> str:
    while True:
        pnr = random.choice(["4", "8"]) + "".join(str(random.randint(0, 9)) for _ in range(9))
        exists = await db.scalar(select(Booking.id).where(Booking.pnr == pnr))
        if not exists:
            return pnr


async def lock_and_allocate_seats(
    db: AsyncSession, user_id: int, payload: BookingLockRequest
) -> Booking:
    now = datetime.utcnow()
    lock_expiry = now + timedelta(minutes=LOCK_DURATION_MINUTES)

    # Close any implicit read transaction opened by dependencies (e.g., get_current_user)
    if db.in_transaction():
        await db.commit()

    # Atomic transaction block
    async with db.begin():
        # Acquire immediate SQLite write lock so concurrent requests queue safely
        await db.execute(text("BEGIN IMMEDIATE"))

        # 1. Validate Train & Route segment
        train = await db.scalar(select(Train).where(Train.id == payload.train_id))
        if not train:
            raise HTTPException(status_code=404, detail="Train not found")

        SrcSt, DstSt = aliased(Station), aliased(Station)
        SrcRt, DstRt = aliased(TrainRoute), aliased(TrainRoute)

        route_row = (
            await db.execute(
                select(SrcSt, SrcRt, DstSt, DstRt)
                .join(SrcRt, SrcRt.station_id == SrcSt.id)
                .join(DstRt, DstRt.train_id == SrcRt.train_id)
                .join(DstSt, DstRt.station_id == DstSt.id)
                .where(
                    SrcRt.train_id == payload.train_id,
                    SrcSt.code == payload.source_code.upper(),
                    DstSt.code == payload.dest_code.upper(),
                    SrcRt.stop_sequence < DstRt.stop_sequence,
                )
            )
        ).first()

        if not route_row:
            raise HTTPException(status_code=400, detail="Invalid source/destination stops for this train")

        src_st, src_rt, dst_st, dst_rt = route_row
        from_seq, to_seq = src_rt.stop_sequence, dst_rt.stop_sequence
        distance_km = dst_rt.distance_from_source_km - src_rt.distance_from_source_km

        # 2. Check Daily Inventory
        inv = await db.scalar(
            select(TrainScheduleInventory).where(
                TrainScheduleInventory.train_id == payload.train_id,
                TrainScheduleInventory.travel_date == payload.travel_date,
                TrainScheduleInventory.coach_class == payload.coach_class,
            )
        )
        if not inv:
            raise HTTPException(status_code=404, detail="Schedule not available for date/class")

        # 3. Find occupied seats (either BOOKED or actively LOCKED with locked_until > now)
        occupied_stmt = (
            select(Passenger.seat_id)
            .join(Booking, Passenger.booking_id == Booking.id)
            .join(Seat, Passenger.seat_id == Seat.id)
            .join(Coach, Seat.coach_id == Coach.id)
            .where(
                Booking.train_id == payload.train_id,
                Booking.travel_date == payload.travel_date,
                Coach.coach_class == payload.coach_class,
                Passenger.seat_id.is_not(None),
                Passenger.from_stop_seq < to_seq,
                Passenger.to_stop_seq > from_seq,
                or_(
                    Passenger.seat_lock_status == SeatLockStatus.BOOKED,
                    and_(
                        Passenger.seat_lock_status == SeatLockStatus.LOCKED,
                        Passenger.locked_until > now,
                    ),
                ),
            )
        )
        occupied_ids = set((await db.execute(occupied_stmt)).scalars().all())

        # Fetch all physical seats in this coach class
        all_seats = (
            await db.execute(
                select(Seat, Coach)
                .join(Coach, Seat.coach_id == Coach.id)
                .where(
                    Coach.train_id == payload.train_id,
                    Coach.coach_class == payload.coach_class,
                )
                .order_by(Coach.coach_number, Seat.seat_number)
            )
        ).all()

        free_seats = [(s, c) for s, c in all_seats if s.id not in occupied_ids]

        # 4. Count active RAC & WL passengers (excluding expired locks)
        active_booking_filter = or_(
            Booking.status.in_([BookingStatus.CONFIRMED, BookingStatus.RAC, BookingStatus.WAITLIST]),
            and_(
                Booking.status == BookingStatus.PENDING_PAYMENT,
                Booking.locked_until > now,
            ),
        )

        rac_used = (
            await db.scalar(
                select(func.count(Passenger.id))
                .join(Booking, Passenger.booking_id == Booking.id)
                .where(
                    Booking.train_id == payload.train_id,
                    Booking.travel_date == payload.travel_date,
                    Booking.coach_class == payload.coach_class,
                    Passenger.current_status.like("RAC/%"),
                    active_booking_filter,
                )
            )
        ) or 0

        wl_used = (
            await db.scalar(
                select(func.count(Passenger.id))
                .join(Booking, Passenger.booking_id == Booking.id)
                .where(
                    Booking.train_id == payload.train_id,
                    Booking.travel_date == payload.travel_date,
                    Booking.coach_class == payload.coach_class,
                    Passenger.current_status.like("WL/%"),
                    active_booking_filter,
                )
            )
        ) or 0

        total_remaining = (
            len(free_seats)
            + max(0, inv.rac_capacity - rac_used)
            + max(0, inv.wl_capacity - wl_used)
        )
        if len(payload.passengers) > total_remaining:
            raise HTTPException(status_code=409, detail="REGRET: No confirmed, RAC, or WL seats remaining")

        # 5. Create Pending Booking & Unique 10-Digit PNR
        per_pax_fare = calculate_fare(distance_km, train.base_fare_per_km, payload.coach_class)
        pnr = await generate_unique_pnr(db)

        booking = Booking(
            pnr=pnr,
            user_id=user_id,
            train_id=payload.train_id,
            travel_date=payload.travel_date,
            source_station_id=src_st.id,
            dest_station_id=dst_st.id,
            from_stop_seq=from_seq,
            to_stop_seq=to_seq,
            coach_class=payload.coach_class,
            status=BookingStatus.PENDING_PAYMENT,
            total_fare=per_pax_fare * len(payload.passengers),
            locked_until=lock_expiry,
        )
        db.add(booking)
        await db.flush()

        # 6. Assign Berth Preference -> Any Free Seat -> RAC -> WL
        for pax in payload.passengers:
            if free_seats:
                preferred_idx = next(
                    (i for i, (s, _) in enumerate(free_seats) if s.berth_type == pax.berth_preference),
                    0,
                )
                seat, coach = free_seats.pop(preferred_idx)
                status_label = f"CNF/{coach.coach_number}/{seat.seat_number}/{seat.berth_type.value}"

                db.add(
                    Passenger(
                        booking_id=booking.id,
                        name=pax.name,
                        age=pax.age,
                        gender=pax.gender,
                        berth_preference=pax.berth_preference,
                        seat_id=seat.id,
                        seat_lock_status=SeatLockStatus.LOCKED,
                        locked_until=lock_expiry,
                        travel_date=payload.travel_date,
                        from_stop_seq=from_seq,
                        to_stop_seq=to_seq,
                        current_status=status_label,
                    )
                )
            elif rac_used < inv.rac_capacity:
                rac_used += 1
                db.add(
                    Passenger(
                        booking_id=booking.id,
                        name=pax.name,
                        age=pax.age,
                        gender=pax.gender,
                        berth_preference=pax.berth_preference,
                        seat_id=None,
                        seat_lock_status=SeatLockStatus.LOCKED,
                        locked_until=lock_expiry,
                        travel_date=payload.travel_date,
                        from_stop_seq=from_seq,
                        to_stop_seq=to_seq,
                        current_status=f"RAC/{rac_used}",
                        waitlist_number=rac_used,
                    )
                )
            else:
                wl_used += 1
                db.add(
                    Passenger(
                        booking_id=booking.id,
                        name=pax.name,
                        age=pax.age,
                        gender=pax.gender,
                        berth_preference=pax.berth_preference,
                        seat_id=None,
                        seat_lock_status=SeatLockStatus.LOCKED,
                        locked_until=lock_expiry,
                        travel_date=payload.travel_date,
                        from_stop_seq=from_seq,
                        to_stop_seq=to_seq,
                        current_status=f"WL/{wl_used}",
                        waitlist_number=wl_used,
                    )
                )

        booking_id = booking.id

    # Fetch committed booking with passengers outside the write lock
    result = await db.execute(
        select(Booking)
        .options(selectinload(Booking.passengers))
        .where(Booking.id == booking_id)
    )
    return result.scalar_one()


def _resolve_final_booking_status(passengers: list[Passenger]) -> BookingStatus:
    """Determine confirmed/RAC/waitlist booking status from allocated passengers."""
    statuses = [p.current_status for p in passengers]
    if any(s.startswith("CNF/") for s in statuses):
        return BookingStatus.CONFIRMED
    if any(s.startswith("RAC/") for s in statuses):
        return BookingStatus.RAC
    return BookingStatus.WAITLIST


async def _load_payable_booking(db: AsyncSession, user_id: int, pnr: str) -> Booking:
    """Fetch a pending booking and validate existence, ownership, and state."""
    stmt = (
        select(Booking)
        .options(selectinload(Booking.passengers))
        .where(Booking.pnr == pnr)
    )
    booking = (await db.execute(stmt)).scalar_one_or_none()
    if not booking:
        raise HTTPException(status_code=404, detail="PNR not found")
    if booking.user_id != user_id:
        raise HTTPException(status_code=403, detail="Not authorized to pay for this booking")
    if booking.status != BookingStatus.PENDING_PAYMENT:
        raise HTTPException(status_code=400, detail=f"Booking is already {booking.status.value}")
    return booking


def _mark_booking_expired(booking: Booking) -> None:
    booking.status = BookingStatus.EXPIRED
    booking.locked_until = None
    for pax in booking.passengers:
        pax.seat_lock_status = SeatLockStatus.RELEASED
        pax.locked_until = None


def _confirm_booking(
    booking: Booking, payment_id: str, razorpay_signature: str | None = None
) -> None:
    booking.status = _resolve_final_booking_status(booking.passengers)
    booking.payment_id = payment_id[:64]
    if razorpay_signature is not None:
        booking.razorpay_signature = razorpay_signature[:128]
    booking.locked_until = None
    for pax in booking.passengers:
        pax.seat_lock_status = SeatLockStatus.BOOKED
        pax.locked_until = None


async def _fetch_booking_with_passengers(db: AsyncSession, booking_id: int) -> Booking:
    result = await db.execute(
        select(Booking)
        .options(selectinload(Booking.passengers))
        .where(Booking.id == booking_id)
    )
    return result.scalar_one()


async def finalize_payment_callback(
    db: AsyncSession, user_id: int, pnr: str, payment: PaymentCallbackRequest
) -> Booking:
    now = datetime.utcnow()
    expired_lock = False

    if db.in_transaction():
        await db.commit()

    async with db.begin():
        await db.execute(text("BEGIN IMMEDIATE"))
        booking = await _load_payable_booking(db, user_id, pnr)

        if booking.locked_until is None or booking.locked_until <= now:
            _mark_booking_expired(booking)
            expired_lock = True
        else:
            _confirm_booking(booking, f"{payment.payment_method}:{payment.transaction_ref}")

        booking_id = booking.id

    if expired_lock:
        raise HTTPException(
            status_code=409,
            detail="Seat lock expired. Please search and lock seats again.",
        )

    return await _fetch_booking_with_passengers(db, booking_id)


async def create_razorpay_order_for_booking(
    db: AsyncSession, user_id: int, pnr: str
) -> dict:
    """Step 1 of Razorpay 2-step flow: create an authenticated server-side order."""
    key_id, key_secret = get_razorpay_credentials()
    if not key_id or not key_secret:
        raise HTTPException(
            status_code=503,
            detail="Razorpay Test Mode keys are not configured. Set RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET in backend/.env.",
        )

    now = datetime.utcnow()
    expired_lock = False

    if db.in_transaction():
        await db.commit()

    async with db.begin():
        booking = await _load_payable_booking(db, user_id, pnr)
        if booking.locked_until is None or booking.locked_until <= now:
            _mark_booking_expired(booking)
            expired_lock = True
        else:
            amount_paise = int(round(booking.total_fare * 100))
            existing_order_id = booking.razorpay_order_id
            train_id = booking.train_id

    if expired_lock:
        raise HTTPException(
            status_code=409,
            detail="Seat lock expired. Please search and lock seats again.",
        )

    if existing_order_id:
        return {
            "pnr": pnr,
            "order_id": existing_order_id,
            "amount": amount_paise,
            "currency": "INR",
            "key_id": key_id,
        }

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            rzp_res = await client.post(
                "https://api.razorpay.com/v1/orders",
                auth=(key_id, key_secret),
                json={
                    "amount": amount_paise,
                    "currency": "INR",
                    "receipt": pnr,
                    "notes": {"pnr": pnr, "train_id": str(train_id)},
                },
            )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Unable to reach Razorpay Orders API: {exc}",
        ) from exc

    if rzp_res.status_code not in (200, 201):
        raise HTTPException(
            status_code=502,
            detail=f"Razorpay order creation failed ({rzp_res.status_code}): {rzp_res.text}",
        )

    order_data = rzp_res.json()
    order_id = order_data["id"]

    async with db.begin():
        await db.execute(text("BEGIN IMMEDIATE"))
        booking = await _load_payable_booking(db, user_id, pnr)
        if booking.locked_until is None or booking.locked_until <= datetime.utcnow():
            _mark_booking_expired(booking)
            expired_lock = True
        else:
            booking.razorpay_order_id = order_id

    if expired_lock:
        raise HTTPException(
            status_code=409,
            detail="Seat lock expired before Razorpay order could be attached.",
        )

    return {
        "pnr": pnr,
        "order_id": order_id,
        "amount": order_data.get("amount", amount_paise),
        "currency": order_data.get("currency", "INR"),
        "key_id": key_id,
    }


async def verify_razorpay_payment(
    db: AsyncSession, user_id: int, payload: RazorpayVerifyRequest
) -> Booking:
    """Step 2 of Razorpay 2-step flow: verify HMAC-SHA256 signature before confirming seats."""
    _, key_secret = get_razorpay_credentials()
    if not key_secret:
        raise HTTPException(
            status_code=503,
            detail="Razorpay Test Mode secret is not configured on the server.",
        )

    now = datetime.utcnow()
    pnr = payload.pnr.strip()
    expired_lock = False

    if db.in_transaction():
        await db.commit()

    async with db.begin():
        await db.execute(text("BEGIN IMMEDIATE"))
        booking = await _load_payable_booking(db, user_id, pnr)

        if booking.locked_until is None or booking.locked_until <= now:
            _mark_booking_expired(booking)
            expired_lock = True
        else:
            if not booking.razorpay_order_id or booking.razorpay_order_id != payload.razorpay_order_id:
                raise HTTPException(
                    status_code=400,
                    detail="Razorpay order ID does not match this booking.",
                )

            message = f"{payload.razorpay_order_id}|{payload.razorpay_payment_id}".encode("utf-8")
            expected_signature = hmac.new(
                key_secret.encode("utf-8"),
                message,
                hashlib.sha256,
            ).hexdigest()

            if not hmac.compare_digest(expected_signature, payload.razorpay_signature):
                raise HTTPException(
                    status_code=400,
                    detail="Invalid Razorpay payment signature. Booking not confirmed.",
                )

            _confirm_booking(
                booking,
                payment_id=payload.razorpay_payment_id,
                razorpay_signature=payload.razorpay_signature,
            )

        booking_id = booking.id

    if expired_lock:
        raise HTTPException(
            status_code=409,
            detail="Seat lock expired. Please search and lock seats again.",
        )

    return await _fetch_booking_with_passengers(db, booking_id)
