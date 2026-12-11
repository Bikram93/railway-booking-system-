from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy import event, text

DATABASE_URL = "sqlite+aiosqlite:///./railway.db"

engine = create_async_engine(
    DATABASE_URL,
    connect_args={"timeout": 30},  # Wait up to 30s if another writer holds the lock
    echo=False,
)

@event.listens_for(engine.sync_engine, "connect")
def configure_sqlite_pragmas(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL;")       # Non-blocking concurrent reads/writes
    cursor.execute("PRAGMA synchronous=NORMAL;")    # Safe & fast disk sync for WAL
    cursor.execute("PRAGMA busy_timeout=30000;")    # 30,000ms lock queue wait
    cursor.execute("PRAGMA foreign_keys=ON;")       # Enforce relational integrity
    cursor.close()

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)

class Base(DeclarativeBase):
    pass

async def get_db():
    async with AsyncSessionLocal() as session:
        yield session


async def ensure_booking_payment_columns():
    """Idempotently add Razorpay columns to existing SQLite bookings tables."""
    async with engine.begin() as conn:
        cols = {
            row[1]
            for row in (await conn.execute(text("PRAGMA table_info(bookings)"))).fetchall()
        }
        if cols and "razorpay_order_id" not in cols:
            await conn.execute(text("ALTER TABLE bookings ADD COLUMN razorpay_order_id VARCHAR(64)"))
            await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_bookings_razorpay_order_id ON bookings (razorpay_order_id)"))
        if cols and "razorpay_signature" not in cols:
            await conn.execute(text("ALTER TABLE bookings ADD COLUMN razorpay_signature VARCHAR(128)"))


async def init_db():
    """Create any missing tables (e.g., saved_passengers) and migrate existing columns."""
    import app.models  # noqa: F401 - register ORM models on Base.metadata

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await ensure_booking_payment_columns()
