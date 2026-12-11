from datetime import date
from typing import Any, Literal
from pydantic import BaseModel, Field
from app.schemas.bookings import BookingResponse


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class AiChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    history: list[ChatMessage] = Field(default_factory=list)
    pending_itinerary: dict[str, Any] | None = None
    confirm_booking: bool = False


class AiActionPayload(BaseModel):
    type: Literal["NONE", "CONFIRM_ITINERARY", "OPEN_PAYMENT"] = "NONE"
    pending_itinerary: dict[str, Any] | None = None
    booking: BookingResponse | None = None
    train_summary: dict[str, Any] | None = None
    auto_trigger_razorpay: bool = False


class AiChatResponse(BaseModel):
    reply: str
    provider: str  # "gemini" | "openai" | "local-nlp"
    extracted: dict[str, Any] | None = None
    availability: list[dict[str, Any]] | None = None
    action: AiActionPayload = Field(default_factory=AiActionPayload)
