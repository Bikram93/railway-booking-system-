from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.routes import admin, ai, auth, bookings, passengers, payments, trains
from app.database import init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize SQLite tables (including saved_passengers) and migrate columns on startup."""
    await init_db()
    yield


app = FastAPI(
    title="IRCTC Railway Reservation API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:5174",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register all API routers
app.include_router(auth.router)
app.include_router(trains.router)
app.include_router(bookings.router)
app.include_router(payments.router)
app.include_router(passengers.router)
app.include_router(admin.router)
app.include_router(ai.router)


@app.get("/health")
async def health_check():
    return {"status": "ok"}


# Serve built React SPA when frontend/dist exists (after all API routers)
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
