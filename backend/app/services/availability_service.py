from datetime import date, datetime
from sqlalchemy import select, func, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    TrainScheduleInventory, Booking, Passenger, Seat, Coach,
    CoachClass, BookingStatus
)

CLASS_MULTIPLIERS = {
    CoachClass.SL: 1.0,
    CoachClass.AC3: 2.6,
    CoachClass.AC2: 3.8,
}

def calculate_fare(distance_km: int, base_rate: float, coach_class: CoachClass) -> float:
    raw = distance_km * base_rate * CLASS_MULTIPLIERS[coach_class]
    return float(max(50, round(raw / 5) * 5))  # Round to nearest ₹5, min ₹50

async def get_segment_availability(
    db: AsyncSession,
    train_id: int,
    travel_date: date,
    from_seq: int,
    to_seq: int,
    distance_km: int,
    base_rate: float,
) -> list[dict]:
    # 1. Fetch pre-generated daily inventory for all classes of this train
    inv_stmt = select(TrainScheduleInventory).where(
        TrainScheduleInventory.train_id == train_id,
        TrainScheduleInventory.travel_date == travel_date,
    )
    inventories = (await db.execute(inv_stmt)).scalars().all()
    now = datetime.utcnow()

    results = []
    # Sort consistently: SL -> 3A -> 2A
    order = {CoachClass.SL: 1, CoachClass.AC3: 2, CoachClass.AC2: 3}
    for inv in sorted(inventories, key=lambda x: order.get(x.coach_class, 99)):
        fare = calculate_fare(distance_km, base_rate, inv.coach_class)

        # 2. Count distinct physical seats blocked on overlapping segments
        occupied_seats_stmt = (
            select(func.count(func.distinct(Passenger.seat_id)))
            .join(Booking, Passenger.booking_id == Booking.id)
            .join(Seat, Passenger.seat_id == Seat.id)
            .join(Coach, Seat.coach_id == Coach.id)
            .where(
                Booking.train_id == train_id,
                Booking.travel_date == travel_date,
                Coach.coach_class == inv.coach_class,
                Passenger.seat_id.is_not(None),
                Passenger.from_stop_seq < to_seq,
                Passenger.to_stop_seq > from_seq,
                or_(
                    Booking.status.in_([BookingStatus.CONFIRMED, BookingStatus.RAC]),
                    and_(
                        Booking.status == BookingStatus.PENDING_PAYMENT,
                        Booking.locked_until > now,
                    ),
                ),
            )
        )
        occupied_count = (await db.execute(occupied_seats_stmt)).scalar() or 0
        available_seats = max(0, inv.total_seats - occupied_count)

        if available_seats > 0:
            results.append({
                "coach_class": inv.coach_class,
                "fare": fare,
                "status_label": f"AVL {available_seats}",
                "availability_type": "AVAILABLE",
                "available_count": available_seats,
            })
            continue

        # 3. If physical seats are 0, count active RAC and WL passengers (including unexpired holds)
        active_queue_filter = or_(
            Booking.status.in_([BookingStatus.CONFIRMED, BookingStatus.RAC, BookingStatus.WAITLIST]),
            and_(
                Booking.status == BookingStatus.PENDING_PAYMENT,
                Booking.locked_until > now,
            ),
        )

        rac_count_stmt = (
            select(func.count(Passenger.id))
            .join(Booking, Passenger.booking_id == Booking.id)
            .where(
                Booking.train_id == train_id,
                Booking.travel_date == travel_date,
                Booking.coach_class == inv.coach_class,
                Passenger.current_status.like("RAC/%"),
                active_queue_filter,
            )
        )
        rac_used = (await db.execute(rac_count_stmt)).scalar() or 0

        if rac_used < inv.rac_capacity:
            next_rac = rac_used + 1
            results.append({
                "coach_class": inv.coach_class,
                "fare": fare,
                "status_label": f"RAC {next_rac}",
                "availability_type": "RAC",
                "available_count": inv.rac_capacity - rac_used,
            })
            continue

        wl_count_stmt = (
            select(func.count(Passenger.id))
            .join(Booking, Passenger.booking_id == Booking.id)
            .where(
                Booking.train_id == train_id,
                Booking.travel_date == travel_date,
                Booking.coach_class == inv.coach_class,
                Passenger.current_status.like("WL/%"),
                active_queue_filter,
            )
        )
        wl_used = (await db.execute(wl_count_stmt)).scalar() or 0

        if wl_used < inv.wl_capacity:
            next_wl = wl_used + 1
            results.append({
                "coach_class": inv.coach_class,
                "fare": fare,
                "status_label": f"WL {next_wl}",
                "availability_type": "WAITLIST",
                "available_count": inv.wl_capacity - wl_used,
            })
        else:
            results.append({
                "coach_class": inv.coach_class,
                "fare": fare,
                "status_label": "REGRET",
                "availability_type": "REGRET",
                "available_count": 0,
            })

    return results
