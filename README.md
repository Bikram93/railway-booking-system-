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
│   │   │   ├── bookings.py                 # Seat lock, payment callback, and PNR response schemas
│   │   │   └── trains.py                   # Station autocomplete & train search availability schemas
│   │   ├── api/
│   │   │   ├── deps.py                     # OAuth2 JWT dependency & admin role guard
│   │   │   └── routes/
│   │   │       ├── auth.py                 # Register, login, /me profile
│   │   │       ├── trains.py               # Station search & segment-based train availability
│   │   │       ├── bookings.py             # Atomic seat lock, payment callback, PNR lookup, history & cancel
│   │   │       ├── payments.py             # [Placeholder] Payment verification & webhook
│   │   │       └── admin.py                # Admin train creation, fare updates & schedule cancellation
│   │   └── services/
│   │       ├── availability_service.py     # Segment overlap seat counting, fare calculation, RAC/WL status
│   │       ├── booking_engine.py           # Concurrency-safe seat lock, PNR generation & RAC/WL allocation
│   │       ├── cancellation_service.py     # Full/partial cancellation & FIFO RAC/WL auto-upgrade engine
│   │       └── pnr_generator.py            # [Placeholder] Dedicated PNR generator helper
│   ├── tests/
│   │   └── load_test.py                    # Locust 100-concurrent-user load test + double-booking check
│   ├── seed.py                             # Seeds 22 stations, 10 trains, 3,200 seats, 30-day inventory
│   ├── test_setup.py                       # Auth & DB seed verification script
│   ├── test_chunk3.py                      # Station autocomplete & train search verification script
│   ├── test_chunk4.py                      # Atomic seat lock, payment callback & concurrency verification script
│   ├── test_chunk5.py                      # PNR, cancellation FIFO upgrade & admin verification script
│   ├── requirements.txt
│   └── railway.db                          # Auto-generated SQLite database (gitignored)
│
└── frontend/
    ├── index.html
    ├── package.json
    ├── vite.config.js                      # Vite config (dev server on port 5173)
    └── src/
        ├── main.jsx                        # React root mount
        ├── App.jsx                         # App shell with Navbar tabs, Search/PNR, MyBookings, Admin & Modals
        ├── api/
        │   └── axiosClient.js              # Axios instance (http://localhost:8000/api) + JWT interceptors
        ├── context/
        │   └── AuthContext.jsx             # Global session state (sessionStorage) & auth modal state
        ├── components/
        │   ├── AuthModal.jsx               # Login / Register modal
        │   ├── CheckoutModal.jsx           # 3-step passenger, simulated payment & receipt modal
        │   ├── PnrEnquiryWidget.jsx        # Live 10-digit PNR status enquiry card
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
            ├── MyBookingsPage.jsx          # User booking history with full/partial ticket cancellation
            └── AdminDashboard.jsx          # Admin panel to add trains, edit fares & cancel date runs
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
  - **Booking Lifecycle:** `PENDING_PAYMENT` (5-min hold via `locked_until`), `CONFIRMED`, `RAC`, `WAITLIST`, `CANCELLED`, `EXPIRED`
  - **Seat Lock Lifecycle:** `LOCKED` (5-min hold), `BOOKED` (post-payment), `RELEASED` (expired)
  - **Segment-Aware Availability** (`backend/app/services/availability_service.py`): Checks overlapping `(from_stop_seq, to_stop_seq)` segments for `CONFIRMED`, `RAC`, and unexpired `PENDING_PAYMENT` bookings, calculates dynamic class fares (`SL: 1.0x`, `3A: 2.6x`, `2A: 3.8x`, rounded to ₹5, min ₹50), and computes `AVL`, `RAC`, `WL`, or `REGRET` labels.
  - **Atomic Seat Locking & Booking Engine** (`backend/app/services/booking_engine.py`): Executes `BEGIN IMMEDIATE` inside an atomic SQLAlchemy transaction to prevent double-booking under concurrency, generates unique 10-digit PNRs, allocates requested berth preferences (`LB`, `MB`, `UB`, `SL`, `SU`) before falling back to `RAC` / `WL` / `409 REGRET`, and finalizes bookings on payment callback (`CheckoutModal.jsx` 3-step passenger → simulated payment → e-ticket receipt flow).

### Active API Routes
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Health check (`{"status": "ok"}`) |
| `POST` | `/api/auth/register` | Register a new passenger and return bearer JWT |
| `POST` | `/api/auth/login` | Authenticate user and return bearer JWT |
| `GET` | `/api/auth/me` | Fetch authenticated user profile |
| `GET` | `/api/trains/stations?q=...` | Search stations by code, name, or city (max 25) |
| `GET` | `/api/trains/search` | Search direct trains for `source`, `destination`, and `travel_date` with live class availability |
| `POST` | `/api/bookings/lock` | Atomically lock seats (5-min hold) and generate a 10-digit PNR |
| `POST` | `/api/bookings/{pnr}/payment-callback` | Verify simulated payment and finalize booking status |
| `GET` | `/api/bookings/pnr/{pnr}` | Look up booking and passenger statuses by PNR |
| `GET` | `/api/bookings/my-bookings` | Fetch authenticated user's booking history |
| `POST` | `/api/bookings/{pnr}/cancel` | Cancel full ticket or selected passengers with FIFO RAC/WL auto-upgrade |
| `GET` | `/api/admin/trains` | *(Admin)* List all trains |
| `POST` | `/api/admin/trains` | *(Admin)* Create a new train with coaches, seats & 30-day inventory |
| `PATCH` | `/api/admin/trains/{train_id}/fare` | *(Admin)* Update base fare per km |
| `DELETE` | `/api/admin/trains/{train_id}/schedule/{travel_date}` | *(Admin)* Cancel train run on a date and cancel affected PNRs |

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

> **Seeded Data (`seed.py`):** Populates 22 Indian railway stations, 10 trains (with 5 coaches per train: `S1`, `S2`, `B1`, `B2`, `A1` = 320 seats/train, 3,200 total seats), 30 days of `TrainScheduleInventory`, and demo accounts (`admin@rail.in` / `admin123` and `rahul@rail.in` / `user123`).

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
python test_chunk4.py
python test_chunk5.py
python test_setup.py
```

---

## Roadmap (Remaining Placeholders)
- [x] Atomic seat lock, PNR generation, RAC/WL allocation, and simulated payment checkout (`bookings.py`, `booking_engine.py`, `CheckoutModal.jsx`)
- [x] Ticket cancellation & RAC/WL auto-upgrade (`bookings.py`, `cancellation_service.py`)
- [x] Live PNR enquiry, booking history & cancellation UI (`PnrEnquiryWidget.jsx`, `MyBookingsPage.jsx`)
- [x] Admin train/schedule management (`admin.py`, `AdminDashboard.jsx`)
- [x] 100-concurrent-user Locust load test (`tests/load_test.py`)
