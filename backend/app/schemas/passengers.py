from pydantic import BaseModel, Field
from app.models import BerthType


class SavedPassengerCreate(BaseModel):
    label: str = Field(..., min_length=1, max_length=40, description="Alias e.g. 'me', 'wife', 'father'")
    name: str = Field(..., min_length=2, max_length=100)
    age: int = Field(..., ge=1, le=120)
    gender: str = Field(..., pattern="^(M|F|O)$")
    default_berth_preference: BerthType | None = None


class SavedPassengerOut(BaseModel):
    id: int
    label: str
    name: str
    age: int
    gender: str
    default_berth_preference: BerthType | None

    class Config:
        from_attributes = True
