from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.database import get_db
from app.models import SavedPassenger, User
from app.schemas.passengers import SavedPassengerCreate, SavedPassengerOut

router = APIRouter(prefix="/api/passengers", tags=["Saved Passenger Profiles"])


@router.get("/saved", response_model=list[SavedPassengerOut])
async def list_saved_passengers(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return all saved passenger profiles for the authenticated user."""
    stmt = (
        select(SavedPassenger)
        .where(SavedPassenger.user_id == current_user.id)
        .order_by(SavedPassenger.id.asc())
    )
    return (await db.execute(stmt)).scalars().all()


@router.post("/saved", response_model=SavedPassengerOut)
async def upsert_saved_passenger(
    payload: SavedPassengerCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create or update a saved passenger profile keyed by lowercase label (e.g., 'me', 'wife')."""
    norm_label = payload.label.strip().lower()
    existing = await db.scalar(
        select(SavedPassenger).where(
            SavedPassenger.user_id == current_user.id,
            SavedPassenger.label == norm_label,
        )
    )
    if existing:
        existing.name = payload.name.strip()
        existing.age = payload.age
        existing.gender = payload.gender
        existing.default_berth_preference = payload.default_berth_preference
        profile = existing
    else:
        profile = SavedPassenger(
            user_id=current_user.id,
            label=norm_label,
            name=payload.name.strip(),
            age=payload.age,
            gender=payload.gender,
            default_berth_preference=payload.default_berth_preference,
        )
        db.add(profile)

    await db.commit()
    await db.refresh(profile)
    return profile


@router.delete("/saved/{profile_id}")
async def delete_saved_passenger(
    profile_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete a saved passenger profile belonging to the authenticated user."""
    profile = await db.scalar(
        select(SavedPassenger).where(
            SavedPassenger.id == profile_id,
            SavedPassenger.user_id == current_user.id,
        )
    )
    if not profile:
        raise HTTPException(status_code=404, detail="Saved passenger profile not found")
    await db.delete(profile)
    await db.commit()
    return {"message": f"Deleted saved profile '{profile.label}'"}
