# 🚆 Railway Booking System (IRCTC Clone)

A full-stack railway reservation application inspired by IRCTC, built with **React (Vite)**, **FastAPI**, and **Async SQLite (WAL mode)**. Designed to handle concurrent users with segment-aware seat availability, atomic seat allocation, RAC/Waitlist progression, and JWT authentication.

---




## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Frontend** | React 18, Vite 6, Axios |
| **Backend** | FastAPI, SQLAlchemy 2 (Async), Pydantic v2, Uvicorn |
| **Database** | SQLite with `aiosqlite` (`WAL` journal mode, 30s busy timeout, FK enforcement) |
| **Auth & Security** | JWT (`python-jose`), bcrypt password hashing (`passlib`) |

---

## Project Structure

```text
railway-booking-system/
├── .gitignore
├── README.md
├── backend/
│   ├── app/
│   │   ├── main.py                         # FastAPI entry point, CORS, routers, /health
│   │   ├── database.py                     # Async SQLite engine, WAL pragmas & session manager
│   │   ├── core/
│   │   │   ├── config.py                   # [Placeholder] Environment variables & settings
│   │   │   └── security.py                 # Bcrypt hashing & JWT creation/verification
│   │   ├── models/
│   │   │   ├── __init__.py                 # Re-exports ORM models & enums
│   │   │   └── models.py                   # User, Station, Train, TrainRoute, Coach, Seat, Inventory, Booking, Passenger
│   │   ├── schemas/
│   │   │   ├── __init__.py
│   │   │   ├── auth.py                     # Register, login, user, and token schemas
│   │   │   └── trains.py                   # Station autocomplete & train search availability schemas
│   │   ├── api/
│   │   │   ├── deps.py                     # OAuth2 JWT dependency & admin role guard
│   │   │   └── routes/
│   │   │       ├── auth.py                 # Register, login, /me profile
│   │   │       ├── trains.py               # Station search & segment-based train availability
│   │   │       ├── bookings.py             # [Placeholder] Atomic booking, PNR lookup, cancellation
│   │   │       ├── payments.py             # [Placeholder] Payment verification & webhook
│   │   │       └── admin.py                # [Placeholder] Train & schedule management
│   │   └── services/
│   │       ├── availability_service.py     # Segment overlap seat counting, fare calculation, RAC/WL status
│   │       ├── booking_engine.py           # [Placeholder] Concurrency-safe seat lock & RAC/WL allocation
│   │       └── pnr_generator.py            # [Placeholder] Unique 10-digit PNR generator
│   ├── tests/
│   │   └── load_test.py                    # [Placeholder] Locust 100-concurrent-user load test
│   ├── seed.py                             # Seeds 22 stations, 10 trains, 3,200 seats, 30-day inventory
│   ├── test_setup.py                       # Auth & DB seed verification script
│   ├── test_chunk3.py                      # Station autocomplete & train search verification script
│   ├── requirements.txt
│   └── railway.db                          # Auto-generated SQLite database (gitignored)
│
└── frontend/
    ├── index.html
    ├── package.json
    ├── vite.config.js                      # Vite config (dev server on port 5173)
    └── src/
        ├── main.jsx                        # React root mount
        ├── App.jsx                         # App shell with Navbar, AuthModal & TrainSearchPage
        ├── api/
        │   └── axiosClient.js              # Axios instance (http://localhost:8000/api) + JWT interceptors
        ├── context/
        │   └── AuthContext.jsx             # Global session state (sessionStorage) & auth modal state
        ├── components/
        │   ├── AuthModal.jsx               # Login / Register modal
        │   ├── StationAutocomplete.jsx     # Debounced/live station search dropdown
        │   ├── TrainSearchPage.jsx         # Train search, class filter tabs (SL, 3A, 2A), fare/status cards
        │   ├── Navbar.jsx                  # [Placeholder]
        │   ├── TrainSearchForm.jsx         # [Placeholder]
        │   ├── TrainCard.jsx               # [Placeholder]
        │   └── PassengerForm.jsx           # [Placeholder]
        └── pages/
            ├── Home.jsx                    # [Placeholder]
            ├── SearchResults.jsx           # [Placeholder]
            ├── BookingCheckout.jsx         # [Placeholder]
            ├── MyBookings.jsx              # [Placeholder]
            └── AdminDashboard.jsx          # [Placeholder]
```

---

## Implemented Features & Endpoints

### Database & Concurrency Design
- **SQLite WAL Configuration** (`backend/app/database.py`):
  - `PRAGMA journal_mode=WAL;` for concurrent non-blocking reads and writes
  - `PRAGMA synchronous=NORMAL;`
  - `PRAGMA busy_timeout=30000;` (30-second lock wait)
  - `PRAGMA foreign_keys=ON;`
- **ORM Schema** (`backend/app/models/models.py`):
  - **Classes:** `SL` (Sleeper), `3A` (3-Tier AC), `2A` (2-Tier AC)
  - **Berths:** `LB`, `MB`, `UB`, `SL`, `SU`
  - **Booking Lifecycle:** `PENDING_PAYMENT` (5-min hold via `expires_at`), `CONFIRMED`, `RAC`, `WAITLIST`, `CANCELLED`, `EXPIRED`
  - **Segment-Aware Availability** (`backend/app/services/availability_service.py`): Checks overlapping `(from_stop_seq, to_stop_seq)` segments for `CONFIRMED`, `RAC`, and unexpired `PENDING_PAYMENT` bookings, calculates dynamic class fares (`SL: 1.0x`, `3A: 2.6x`, `2A: 3.8x`, rounded to ₹5, min ₹50), and computes `AVL`, `RAC`, `WL`, or `REGRET` labels.

### Active API Routes
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Health check (`{"status": "ok"}`) |
| `POST` | `/api/auth/register` | Register a new passenger and return bearer JWT |
| `POST` | `/api/auth/login` | Authenticate user and return bearer JWT |
| `GET` | `/api/auth/me` | Fetch authenticated user profile |
| `GET` | `/api/trains/stations?q=...` | Search stations by code, name, or city (max 25) |
| `GET` | `/api/trains/search` | Search direct trains for `source`, `destination`, and `travel_date` with live class availability |

---

## Getting Started

### 1. Backend Setup
```bash
cd backend
python -m venv venv

# Windows PowerShell
.\venv\Scripts\Activate.ps1
# macOS/Linux
# source venv/bin/activate

pip install -r requirements.txt
python seed.py
uvicorn app.main:app --reload --port 8000
```

> **Seeded Data (`seed.py`):** Populates 22 Indian railway stations, 10 trains (with 5 coaches per train: `S1`, `S2`, `B1`, `B2`, `A1` = 320 seats/train, 3,200 total seats), and 30 days of `TrainScheduleInventory`.
> Note: Seeded demo users in `seed.py` use placeholder password strings (`hashed_admin_pw` / `hashed_user_pw`), so register a new user via the UI or `POST /api/auth/register` to log in.

API docs are available at `http://localhost:8000/docs`.

### 2. Frontend Setup
```bash
cd frontend
npm install
npm run dev
```
- The Vite dev server runs at `http://localhost:5173` (or `5174` if `5173` is busy; both origins are enabled in `backend/app/main.py` CORS settings).
- Production build: `npm run build`

---

## Verification Scripts

From `backend/` (with the virtual environment activated):
```bash
python test_chunk3.py
python test_setup.py
```

---

## Roadmap (Remaining Placeholders)
- [ ] Atomic seat lock, passenger booking, PNR generation, and cancellation (`bookings.py`, `booking_engine.py`, `pnr_generator.py`)
- [ ] Payment verification / mock gateway (`payments.py`, `BookingCheckout.jsx`)
- [ ] Booking history & cancellation UI (`MyBookings.jsx`)
- [ ] Admin train/schedule management (`admin.py`, `AdminDashboard.jsx`)
- [ ] 100-concurrent-user Locust load test (`tests/load_test.py`)
