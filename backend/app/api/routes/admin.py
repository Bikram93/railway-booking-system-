from datetime import date, time, timedelta
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, delete
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import (
    User, Station, Train, TrainRoute, Coach, Seat,
    TrainScheduleInventory, Booking, CoachClass, BerthType, BookingStatus, SeatLockStatus
)
from app.api.deps import get_current_admin

router = APIRouter(prefix="/api/admin", tags=["Admin Management"])

class RouteStopCreate(BaseModel):
    station_code: str
    arrival_time: str | None = None    # "HH:MM"
    departure_time: str | None = None  # "HH:MM"
    distance_from_source_km: int
    day_offset: int = 0

class TrainCreateRequest(BaseModel):
    train_number: str = Field(..., min_length=4, max_length=10)
    name: str = Field(..., min_length=3, max_length=120)
    base_fare_per_km: float = Field(0.65, gt=0)
    stops: list[RouteStopCreate] = Field(..., min_length=2)

class FareUpdateRequest(BaseModel):
    base_fare_per_km: float = Field(..., gt=0)

def parse_hhmm(val: str | None) -> time | None:
    if not val:
        return None
    try:
        h, m = map(int, val.split(":"))
        return time(h, m)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid time format '{val}'; expected HH:MM") from exc

@router.get("/trains")
async def list_all_trains(
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    trains = (await db.execute(select(Train).order_by(Train.train_number))).scalars().all()
    return [
        {
            "id": t.id,
            "train_number": t.train_number,
            "name": t.name,
            "base_fare_per_km": t.base_fare_per_km,
        }
        for t in trains
    ]

@router.post("/trains")
async def create_new_train(
    payload: TrainCreateRequest,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    exists = await db.scalar(select(Train.id).where(Train.train_number == payload.train_number))
    if exists:
        raise HTTPException(status_code=400, detail="Train number already exists")

    train = Train(
        train_number=payload.train_number,
        name=payload.name,
        base_fare_per_km=payload.base_fare_per_km,
    )
    db.add(train)
    await db.flush()

    # Validate & add stops
    seen_stations: set[str] = set()
    for idx, stop in enumerate(payload.stops, start=1):
        code = stop.station_code.strip().upper()
        if code in seen_stations:
            raise HTTPException(status_code=400, detail=f"Duplicate station code {code} in route")
        seen_stations.add(code)
        st = await db.scalar(select(Station).where(Station.code == code))
        if not st:
            raise HTTPException(status_code=404, detail=f"Station code {stop.station_code} not found")
        db.add(
            TrainRoute(
                train_id=train.id,
                station_id=st.id,
                stop_sequence=idx,
                arrival_time=parse_hhmm(stop.arrival_time),
                departure_time=parse_hhmm(stop.departure_time),
                distance_from_source_km=stop.distance_from_source_km,
                day_offset=stop.day_offset,
            )
        )

    # Create standard coaches (S1, B1, A1) & seats
    coach_specs = [("S1", CoachClass.SL, 72), ("B1", CoachClass.AC3, 64), ("A1", CoachClass.AC2, 48)]
    berth_cycle = [BerthType.LB, BerthType.MB, BerthType.UB, BerthType.LB, BerthType.MB, BerthType.UB, BerthType.SL, BerthType.SU]

    for c_num, c_class, cap in coach_specs:
        coach = Coach(train_id=train.id, coach_number=c_num, coach_class=c_class, capacity=cap)
        db.add(coach)
        await db.flush()
        db.add_all([
            Seat(coach_id=coach.id, seat_number=s_no, berth_type=berth_cycle[(s_no - 1) % len(berth_cycle)])
            for s_no in range(1, cap + 1)
        ])

    # Generate 30 days of inventory
    today = date.today()
    for d_off in range(30):
        t_date = today + timedelta(days=d_off)
        for _, c_class, cap in coach_specs:
            db.add(
                TrainScheduleInventory(
                    train_id=train.id,
                    travel_date=t_date,
                    coach_class=c_class,
                    total_seats=cap,
                    rac_capacity=10,
                    wl_capacity=20,
                )
            )

    await db.commit()
    return {"message": f"Train {train.train_number} created with 30-day schedule", "train_id": train.id}

@router.patch("/trains/{train_id}/fare")
async def update_train_fare(
    train_id: int,
    payload: FareUpdateRequest,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    train = await db.scalar(select(Train).where(Train.id == train_id))
    if not train:
        raise HTTPException(status_code=404, detail="Train not found")
    train.base_fare_per_km = payload.base_fare_per_km
    await db.commit()
    return {"message": "Fare updated", "train_number": train.train_number, "base_fare_per_km": train.base_fare_per_km}

@router.delete("/trains/{train_id}/schedule/{travel_date}")
async def cancel_train_run_on_date(
    train_id: int,
    travel_date: date,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    train = await db.scalar(select(Train).where(Train.id == train_id))
    if not train:
        raise HTTPException(status_code=404, detail="Train not found")

    # Remove schedule inventory so no new bookings occur
    await db.execute(
        delete(TrainScheduleInventory).where(
            TrainScheduleInventory.train_id == train_id,
            TrainScheduleInventory.travel_date == travel_date,
        )
    )
    # Mark existing bookings and active passengers on that date as CANCELLED
    bookings = (
        await db.execute(
            select(Booking)
            .options(selectinload(Booking.passengers))
            .where(
                Booking.train_id == train_id,
                Booking.travel_date == travel_date,
                Booking.status != BookingStatus.CANCELLED,
            )
        )
    ).scalars().all()
    for b in bookings:
        b.status = BookingStatus.CANCELLED
        b.locked_until = None
        for pax in b.passengers:
            pax.seat_id = None
            pax.seat_lock_status = SeatLockStatus.RELEASED
            pax.locked_until = None
            pax.current_status = "CAN"
            pax.waitlist_number = None

    await db.commit()
    return {"message": f"Cancelled train run on {travel_date}; {len(bookings)} PNRs cancelled."}
