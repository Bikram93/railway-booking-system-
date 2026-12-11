from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import get_razorpay_credentials
from app.database import get_db
from app.models import User
from app.schemas.bookings import (
    BookingResponse,
    RazorpayOrderRequest,
    RazorpayOrderResponse,
    RazorpayVerifyRequest,
)
from app.services.booking_engine import (
    create_razorpay_order_for_booking,
    verify_razorpay_payment,
)

router = APIRouter(prefix="/api/payments", tags=["Razorpay Payments"])


@router.get("/razorpay/config")
async def get_razorpay_status():
    """Indicate whether Razorpay Test Mode credentials are configured."""
    key_id, key_secret = get_razorpay_credentials()
    return {
        "configured": bool(key_id and key_secret),
        "mode": "test" if key_id.startswith("rzp_test_") else ("live" if key_id else "unconfigured"),
    }


@router.post("/razorpay/order", response_model=RazorpayOrderResponse)
async def create_razorpay_order(
    payload: RazorpayOrderRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Step 1: Create a Razorpay Order for an active PENDING_PAYMENT booking."""
    return await create_razorpay_order_for_booking(
        db=db, user_id=current_user.id, pnr=payload.pnr.strip()
    )


@router.post("/razorpay/verify", response_model=BookingResponse)
async def verify_razorpay_signature(
    payload: RazorpayVerifyRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Step 2: Cryptographically verify Razorpay HMAC-SHA256 signature before confirming seats."""
    return await verify_razorpay_payment(db=db, user_id=current_user.id, payload=payload)
