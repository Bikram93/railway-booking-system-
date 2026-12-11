from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.routes import auth, trains, bookings, payments, admin, ai
from app.database import ensure_booking_payment_columns


@asynccontextmanager
async def lifespan(app: FastAPI):
    await ensure_booking_payment_columns()
    yield


app = FastAPI(title="IRCTC Railway Reservation API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:5174"],  # Vite React dev server
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(trains.router)
app.include_router(bookings.router)
app.include_router(payments.router)
app.include_router(admin.router)
app.include_router(ai.router)

@app.get("/health")
async def health_check():
    return {"status": "ok"}



# Place at the very bottom of backend/app/main.py (after all API routers):
FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
