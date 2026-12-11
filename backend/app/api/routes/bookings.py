from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import User, Booking
from app.api.deps import get_current_user
from app.schemas.bookings import (
    BookingLockRequest, PaymentCallbackRequest, BookingResponse
)
from app.services.booking_engine import lock_and_allocate_seats, finalize_payment_callback

from pydantic import BaseModel



router = APIRouter(prefix="/api/bookings", tags=["Bookings & Payments"])


@router.post("/lock", response_model=BookingResponse)
async def lock_seats_for_booking(
    payload: BookingLockRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await lock_and_allocate_seats(db=db, user_id=current_user.id, payload=payload)


@router.post("/{pnr}/payment-callback", response_model=BookingResponse)
async def process_payment_callback(
    pnr: str,
    payload: PaymentCallbackRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await finalize_payment_callback(
        db=db, user_id=current_user.id, pnr=pnr.strip(), payment=payload
    )


@router.get("/pnr/{pnr}", response_model=BookingResponse)
async def lookup_pnr(pnr: str, db: AsyncSession = Depends(get_db)):
    stmt = (
        select(Booking)
        .options(selectinload(Booking.passengers))
        .where(Booking.pnr == pnr.strip())
    )
    booking = (await db.execute(stmt)).scalar_one_or_none()
    if not booking:
        raise HTTPException(status_code=404, detail="PNR not found")
    return booking


class CancelRequest(BaseModel):
    passenger_ids: list[int] | None = None  # Omit or empty to cancel full ticket

@router.get("/my-bookings", response_model=list[BookingResponse])
async def get_my_bookings(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(Booking)
        .options(selectinload(Booking.passengers))
        .where(Booking.user_id == current_user.id)
        .order_by(Booking.created_at.desc())
    )
    return (await db.execute(stmt)).scalars().all()

@router.post("/{pnr}/cancel", response_model=BookingResponse)
async def cancel_ticket(
    pnr: str,
    payload: CancelRequest = CancelRequest(),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.services.cancellation_service import cancel_booking_or_passengers
    return await cancel_booking_or_passengers(
        db=db,
        user_id=current_user.id,
        pnr=pnr.strip(),
        passenger_ids=payload.passenger_ids,
    )
