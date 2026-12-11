from datetime import date, datetime
from pydantic import BaseModel, Field
from app.models import CoachClass, BerthType, BookingStatus, SeatLockStatus


class PassengerInput(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    age: int = Field(..., ge=1, le=120)
    gender: str = Field(..., pattern="^(M|F|O)$")
    berth_preference: BerthType | None = None


class BookingLockRequest(BaseModel):
    train_id: int
    travel_date: date
    source_code: str
    dest_code: str
    coach_class: CoachClass
    passengers: list[PassengerInput] = Field(..., min_length=1, max_length=6)


class PaymentCallbackRequest(BaseModel):
    payment_method: str = Field(..., pattern="^(UPI|CARD|NETBANKING|RAZORPAY_TEST)$")
    transaction_ref: str = Field(..., min_length=4, max_length=64)


class RazorpayOrderRequest(BaseModel):
    pnr: str = Field(..., min_length=10, max_length=10)


class RazorpayOrderResponse(BaseModel):
    pnr: str
    order_id: str
    amount: int
    currency: str
    key_id: str


class RazorpayVerifyRequest(BaseModel):
    pnr: str = Field(..., min_length=10, max_length=10)
    razorpay_order_id: str = Field(..., min_length=4, max_length=64)
    razorpay_payment_id: str = Field(..., min_length=4, max_length=64)
    razorpay_signature: str = Field(..., min_length=16, max_length=128)


class PassengerOut(BaseModel):
    id: int
    name: str
    age: int
    gender: str
    berth_preference: BerthType | None
    seat_lock_status: SeatLockStatus
    current_status: str

    class Config:
        from_attributes = True


class BookingResponse(BaseModel):
    id: int
    pnr: str
    train_id: int
    travel_date: date
    coach_class: CoachClass
    status: BookingStatus
    total_fare: float
    locked_until: datetime | None
    payment_id: str | None
    razorpay_order_id: str | None = None
    passengers: list[PassengerOut]

    class Config:
        from_attributes = True
