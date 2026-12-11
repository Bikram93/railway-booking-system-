from fastapi import HTTPException
from sqlalchemy import text, select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Booking, Passenger, Seat, Coach,
    BookingStatus, SeatLockStatus
)
from app.services.booking_engine import _resolve_final_booking_status

async def promote_waitlist_queue(
    db: AsyncSession,
    train_id: int,
    travel_date,
    coach_class,
    freed_seat_id: int,
    freed_from_seq: int,
    freed_to_seq: int,
):
    """Promotes the oldest eligible RAC passenger into a freed physical berth, then shifts WL -> RAC."""
    # Fetch seat & coach details for formatting status string
    seat_row = (
        await db.execute(
            select(Seat, Coach)
            .join(Coach, Seat.coach_id == Coach.id)
            .where(Seat.id == freed_seat_id)
        )
    ).first()
    if not seat_row:
        return
    seat, coach = seat_row

    # 1. Find oldest active RAC passenger whose segment fits inside the freed segment
    rac_stmt = (
        select(Passenger, Booking)
        .join(Booking, Passenger.booking_id == Booking.id)
        .where(
            Booking.train_id == train_id,
            Booking.travel_date == travel_date,
            Booking.coach_class == coach_class,
            Booking.status.in_([BookingStatus.RAC, BookingStatus.CONFIRMED]),
            Passenger.seat_lock_status == SeatLockStatus.BOOKED,
            Passenger.current_status.like("RAC/%"),
            Passenger.from_stop_seq >= freed_from_seq,
            Passenger.to_stop_seq <= freed_to_seq,
        )
        .order_by(Passenger.id.asc())
        .limit(1)
    )
    rac_match = (await db.execute(rac_stmt)).first()

    if rac_match:
        promoted_pax, rac_booking = rac_match
        promoted_pax.seat_id = seat.id
        promoted_pax.current_status = f"CNF/{coach.coach_number}/{seat.seat_number}/{seat.berth_type.value}"
        promoted_pax.waitlist_number = None

        # Update parent booking status if all passengers in that PNR are now CNF
        await db.flush()
        all_pax = (
            await db.execute(select(Passenger).where(Passenger.booking_id == rac_booking.id))
        ).scalars().all()
        if all(p.current_status.startswith("CNF") or p.seat_lock_status == SeatLockStatus.RELEASED for p in all_pax):
            rac_booking.status = BookingStatus.CONFIRMED

        # 2. Promote oldest WL passenger into RAC
        wl_stmt = (
            select(Passenger, Booking)
            .join(Booking, Passenger.booking_id == Booking.id)
            .where(
                Booking.train_id == train_id,
                Booking.travel_date == travel_date,
                Booking.coach_class == coach_class,
                Booking.status.in_([BookingStatus.CONFIRMED, BookingStatus.RAC, BookingStatus.WAITLIST]),
                Passenger.seat_lock_status == SeatLockStatus.BOOKED,
                Passenger.current_status.like("WL/%"),
            )
            .order_by(Passenger.id.asc())
            .limit(1)
        )
        wl_match = (await db.execute(wl_stmt)).first()
        if wl_match:
            wl_pax, wl_booking = wl_match
            wl_pax.current_status = "RAC/1"
            if wl_booking.status == BookingStatus.WAITLIST:
                wl_booking.status = BookingStatus.RAC

    else:
        # No RAC passenger waiting; check if a WL passenger can move directly to CNF
        wl_stmt = (
            select(Passenger, Booking)
            .join(Booking, Passenger.booking_id == Booking.id)
            .where(
                Booking.train_id == train_id,
                Booking.travel_date == travel_date,
                Booking.coach_class == coach_class,
                Booking.status.in_([BookingStatus.CONFIRMED, BookingStatus.RAC, BookingStatus.WAITLIST]),
                Passenger.seat_lock_status == SeatLockStatus.BOOKED,
                Passenger.current_status.like("WL/%"),
                Passenger.from_stop_seq >= freed_from_seq,
                Passenger.to_stop_seq <= freed_to_seq,
            )
            .order_by(Passenger.id.asc())
            .limit(1)
        )
        wl_match = (await db.execute(wl_stmt)).first()
        if wl_match:
            wl_pax, wl_booking = wl_match
            wl_pax.seat_id = seat.id
            wl_pax.current_status = f"CNF/{coach.coach_number}/{seat.seat_number}/{seat.berth_type.value}"
            wl_pax.waitlist_number = None
            wl_booking.status = BookingStatus.CONFIRMED

    # 3. Re-number remaining active RAC and WL queues sequentially (RAC/1, RAC/2... and WL/1, WL/2...)
    await renumber_queues(db, train_id, travel_date, coach_class)

async def renumber_queues(db: AsyncSession, train_id: int, travel_date, coach_class):
    rac_list = (
        await db.execute(
            select(Passenger)
            .join(Booking, Passenger.booking_id == Booking.id)
            .where(
                Booking.train_id == train_id,
                Booking.travel_date == travel_date,
                Booking.coach_class == coach_class,
                Passenger.seat_lock_status == SeatLockStatus.BOOKED,
                Passenger.current_status.like("RAC/%"),
            )
            .order_by(Passenger.id.asc())
        )
    ).scalars().all()
    for idx, p in enumerate(rac_list, start=1):
        p.current_status = f"RAC/{idx}"
        p.waitlist_number = idx

    wl_list = (
        await db.execute(
            select(Passenger)
            .join(Booking, Passenger.booking_id == Booking.id)
            .where(
                Booking.train_id == train_id,
                Booking.travel_date == travel_date,
                Booking.coach_class == coach_class,
                Passenger.seat_lock_status == SeatLockStatus.BOOKED,
                Passenger.current_status.like("WL/%"),
            )
            .order_by(Passenger.id.asc())
        )
    ).scalars().all()
    for idx, p in enumerate(wl_list, start=1):
        p.current_status = f"WL/{idx}"
        p.waitlist_number = idx

async def cancel_booking_or_passengers(
    db: AsyncSession,
    user_id: int,
    pnr: str,
    passenger_ids: list[int] | None = None,
) -> Booking:
    if db.in_transaction():
        await db.commit()

    async with db.begin():
        await db.execute(text("BEGIN IMMEDIATE"))

        booking = (
            await db.execute(
                select(Booking)
                .options(selectinload(Booking.passengers))
                .where(Booking.pnr == pnr, Booking.user_id == user_id)
            )
        ).scalar_one_or_none()

        if not booking:
            raise HTTPException(status_code=404, detail="Booking not found")

        if booking.status in [BookingStatus.CANCELLED, BookingStatus.EXPIRED]:
            raise HTTPException(status_code=400, detail=f"Ticket is already {booking.status.value}")

        active_passengers = [
            p for p in booking.passengers if p.seat_lock_status != SeatLockStatus.RELEASED
        ]
        if not active_passengers:
            raise HTTPException(status_code=400, detail="No active passengers left to cancel")

        # If passenger_ids is None or empty, cancel the entire PNR
        targets = (
            active_passengers
            if not passenger_ids
            else [p for p in active_passengers if p.id in passenger_ids]
        )
        if not targets:
            raise HTTPException(status_code=400, detail="Selected passenger IDs not found on this PNR")

        freed_seats = []
        for pax in targets:
            if pax.seat_id is not None:
                freed_seats.append((pax.seat_id, pax.from_stop_seq, pax.to_stop_seq))
            pax.seat_id = None
            pax.seat_lock_status = SeatLockStatus.RELEASED
            pax.locked_until = None
            pax.current_status = "CAN"
            pax.waitlist_number = None

        # Update parent booking status based on remaining active passengers
        remaining_active = [
            p for p in booking.passengers if p.seat_lock_status != SeatLockStatus.RELEASED
        ]
        if not remaining_active:
            booking.status = BookingStatus.CANCELLED
            booking.locked_until = None
        else:
            booking.status = _resolve_final_booking_status(remaining_active)

        await db.flush()

        # Trigger FIFO auto-upgrades for every confirmed seat freed
        for seat_id, f_seq, t_seq in freed_seats:
            await promote_waitlist_queue(
                db=db,
                train_id=booking.train_id,
                travel_date=booking.travel_date,
                coach_class=booking.coach_class,
                freed_seat_id=seat_id,
                freed_from_seq=f_seq,
                freed_to_seq=t_seq,
            )

        # Ensure RAC/WL numbers stay tidy even if an RAC/WL ticket was cancelled
        if not freed_seats:
            await renumber_queues(db, booking.train_id, booking.travel_date, booking.coach_class)

        booking_id = booking.id

    res = await db.execute(
        select(Booking).options(selectinload(Booking.passengers)).where(Booking.id == booking_id)
    )
    return res.scalar_one()
