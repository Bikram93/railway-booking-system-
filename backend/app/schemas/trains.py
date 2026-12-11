from datetime import date, time
from pydantic import BaseModel
from app.models import CoachClass

class StationOut(BaseModel):
    id: int
    code: str
    name: str
    city: str

    class Config:
        from_attributes = True

class ClassAvailability(BaseModel):
    coach_class: CoachClass
    fare: float
    status_label: str       # e.g., "AVL 42", "RAC 4", "WL 12", "REGRET"
    availability_type: str  # "AVAILABLE" | "RAC" | "WAITLIST" | "REGRET"
    available_count: int

class TrainSearchResult(BaseModel):
    train_id: int
    train_number: str
    train_name: str
    source_code: str
    source_name: str
    from_stop_seq: int
    departure_time: time | None
    dest_code: str
    dest_name: str
    to_stop_seq: int
    arrival_time: time | None
    distance_km: int
    duration_days: int
    classes: list[ClassAvailability]
