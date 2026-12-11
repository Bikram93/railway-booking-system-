import enum
from datetime import datetime, date, time
from sqlalchemy import (
    String, Integer, Float, Boolean, DateTime, Date, Time,
    ForeignKey, Enum, UniqueConstraint, Index
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.database import Base

class CoachClass(str, enum.Enum):
    SL = "SL"    # Sleeper
    AC3 = "3A"   # 3-Tier AC
    AC2 = "2A"   # 2-Tier AC

class BerthType(str, enum.Enum):
    LB = "LB"    # Lower Berth
    MB = "MB"    # Middle Berth
    UB = "UB"    # Upper Berth
    SL = "SL"    # Side Lower
    SU = "SU"    # Side Upper

class BookingStatus(str, enum.Enum):
    PENDING_PAYMENT = "PENDING_PAYMENT"
    CONFIRMED = "CONFIRMED"
    RAC = "RAC"
    WAITLIST = "WAITLIST"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"

class SeatLockStatus(str, enum.Enum):
    LOCKED = "LOCKED"
    BOOKED = "BOOKED"
    RELEASED = "RELEASED"

class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    full_name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    bookings: Mapped[list["Booking"]] = relationship(back_populates="user")
    saved_passengers: Mapped[list["SavedPassenger"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

class Station(Base):
    __tablename__ = "stations"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(10), unique=True, index=True)  # e.g., SBC, NDLS
    name: Mapped[str] = mapped_column(String(100))
    city: Mapped[str] = mapped_column(String(80))

class Train(Base):
    __tablename__ = "trains"

    id: Mapped[int] = mapped_column(primary_key=True)
    train_number: Mapped[str] = mapped_column(String(10), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    base_fare_per_km: Mapped[float] = mapped_column(Float, default=0.60)  # Base SL rate

    routes: Mapped[list["TrainRoute"]] = relationship(
        back_populates="train", order_by="TrainRoute.stop_sequence"
    )
    coaches: Mapped[list["Coach"]] = relationship(back_populates="train")

class TrainRoute(Base):
    __tablename__ = "train_routes"
    __table_args__ = (
        UniqueConstraint("train_id", "stop_sequence", name="uq_train_stop_seq"),
        UniqueConstraint("train_id", "station_id", name="uq_train_station"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    train_id: Mapped[int] = mapped_column(ForeignKey("trains.id", ondelete="CASCADE"))
    station_id: Mapped[int] = mapped_column(ForeignKey("stations.id"))
    stop_sequence: Mapped[int] = mapped_column(Integer)  # 1, 2, 3...
    arrival_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    departure_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    distance_from_source_km: Mapped[int] = mapped_column(Integer)
    day_offset: Mapped[int] = mapped_column(Integer, default=0)  # 0 = Day 1, 1 = Day 2

    train: Mapped["Train"] = relationship(back_populates="routes")
    station: Mapped["Station"] = relationship()

class Coach(Base):
    __tablename__ = "coaches"
    __table_args__ = (
        UniqueConstraint("train_id", "coach_number", name="uq_train_coach"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    train_id: Mapped[int] = mapped_column(ForeignKey("trains.id", ondelete="CASCADE"))
    coach_number: Mapped[str] = mapped_column(String(10))  # e.g., S1, B1, A1
    coach_class: Mapped[CoachClass] = mapped_column(Enum(CoachClass))
    capacity: Mapped[int] = mapped_column(Integer)

    train: Mapped["Train"] = relationship(back_populates="coaches")
    seats: Mapped[list["Seat"]] = relationship(back_populates="coach")

class Seat(Base):
    """Physical berth definition per coach (reused across dates)."""
    __tablename__ = "seats"
    __table_args__ = (
        UniqueConstraint("coach_id", "seat_number", name="uq_coach_seat"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    coach_id: Mapped[int] = mapped_column(ForeignKey("coaches.id", ondelete="CASCADE"))
    seat_number: Mapped[int] = mapped_column(Integer)
    berth_type: Mapped[BerthType] = mapped_column(Enum(BerthType))

    coach: Mapped["Coach"] = relationship(back_populates="seats")

class TrainScheduleInventory(Base):
    """Pre-generated daily availability counters for fast train search & RAC/WL tracking."""
    __tablename__ = "train_schedule_inventory"
    __table_args__ = (
        UniqueConstraint("train_id", "travel_date", "coach_class", name="uq_daily_inventory"),
        Index("idx_train_date_class", "train_id", "travel_date", "coach_class"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    train_id: Mapped[int] = mapped_column(ForeignKey("trains.id", ondelete="CASCADE"))
    travel_date: Mapped[date] = mapped_column(Date, index=True)
    coach_class: Mapped[CoachClass] = mapped_column(Enum(CoachClass))
    total_seats: Mapped[int] = mapped_column(Integer)
    rac_capacity: Mapped[int] = mapped_column(Integer, default=10)
    wl_capacity: Mapped[int] = mapped_column(Integer, default=20)

class Booking(Base):
    __tablename__ = "bookings"
    __table_args__ = (
        Index("idx_booking_train_date_class", "train_id", "travel_date", "coach_class"),
        Index("idx_booking_pnr", "pnr"),
        Index("idx_booking_status_lock", "status", "locked_until"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    pnr: Mapped[str] = mapped_column(String(10), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    train_id: Mapped[int] = mapped_column(ForeignKey("trains.id"))
    travel_date: Mapped[date] = mapped_column(Date, index=True)
    source_station_id: Mapped[int] = mapped_column(ForeignKey("stations.id"))
    dest_station_id: Mapped[int] = mapped_column(ForeignKey("stations.id"))
    from_stop_seq: Mapped[int] = mapped_column(Integer)
    to_stop_seq: Mapped[int] = mapped_column(Integer)
    coach_class: Mapped[CoachClass] = mapped_column(Enum(CoachClass))
    status: Mapped[BookingStatus] = mapped_column(Enum(BookingStatus), default=BookingStatus.PENDING_PAYMENT)
    total_fare: Mapped[float] = mapped_column(Float)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # 5-min lock expiry
    payment_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    razorpay_order_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    razorpay_signature: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="bookings")
    passengers: Mapped[list["Passenger"]] = relationship(back_populates="booking", cascade="all, delete-orphan")

class Passenger(Base):
    __tablename__ = "passengers"
    __table_args__ = (
        Index("idx_seat_date_lookup", "seat_id", "travel_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100))
    age: Mapped[int] = mapped_column(Integer)
    gender: Mapped[str] = mapped_column(String(10))
    berth_preference: Mapped[BerthType | None] = mapped_column(Enum(BerthType), nullable=True)

    # Allocation details
    seat_id: Mapped[int | None] = mapped_column(ForeignKey("seats.id"), nullable=True)
    travel_date: Mapped[date] = mapped_column(Date)
    from_stop_seq: Mapped[int] = mapped_column(Integer)
    to_stop_seq: Mapped[int] = mapped_column(Integer)
    current_status: Mapped[str] = mapped_column(String(20))  # e.g., "CNF/B1/24/LB", "RAC/3", "WL/5"
    waitlist_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    seat_lock_status: Mapped[SeatLockStatus] = mapped_column(
        Enum(SeatLockStatus), default=SeatLockStatus.LOCKED
    )
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    booking: Mapped["Booking"] = relationship(back_populates="passengers")
    seat: Mapped["Seat | None"] = relationship()


class SavedPassenger(Base):
    """Reusable passenger profile (e.g., 'me', 'wife', 'father') for one-sentence AI bookings."""
    __tablename__ = "saved_passengers"
    __table_args__ = (
        UniqueConstraint("user_id", "label", name="uq_user_saved_pax_label"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    label: Mapped[str] = mapped_column(String(40))  # e.g., "me", "wife", "father"
    name: Mapped[str] = mapped_column(String(100))
    age: Mapped[int] = mapped_column(Integer)
    gender: Mapped[str] = mapped_column(String(10))
    default_berth_preference: Mapped[BerthType | None] = mapped_column(Enum(BerthType), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="saved_passengers")

