from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy import event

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
