from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.database import get_db
from app.models import User
from app.schemas.ai import AiChatRequest, AiChatResponse
from app.services.ai_booking_agent import handle_ai_booking_chat

router = APIRouter(prefix="/api/ai", tags=["AI Booking Agent"])


@router.post("/chat", response_model=AiChatResponse)
async def ai_booking_chat(
    payload: AiChatRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Natural-language AI booking assistant backed by live availability & atomic seat-lock tools."""
    return await handle_ai_booking_chat(db=db, user_id=current_user.id, req=payload)
