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
├── nginx.conf                              # Nginx SPA static serving + /api/ reverse proxy config
├── README.md
├── backend/
│   ├── app/
│   │   ├── main.py                         # FastAPI entry point, CORS, routers, /health & static dist mount
│   │   ├── database.py                     # Async SQLite engine, WAL pragmas & session manager
│   │   ├── core/
│   │   │   ├── config.py                   # Loads .env settings (JWT & Razorpay Test Mode keys)
│   │   │   └── security.py                 # Bcrypt hashing & JWT creation/verification
│   │   ├── models/
│   │   │   ├── __init__.py                 # Re-exports ORM models & enums
│   │   │   └── models.py                   # User, Station, Train, TrainRoute, Coach, Seat, Inventory, Booking, Passenger
│   │   ├── schemas/
│   │   │   ├── __init__.py
│   │   │   ├── ai.py                       # AI Booking Agent chat & action payload schemas
│   │   │   ├── auth.py                     # Register, login, user, and token schemas
│   │   │   ├── bookings.py                 # Seat lock, payment callback, and PNR response schemas
│   │   │   ├── passengers.py               # Saved passenger profile schemas
│   │   │   └── trains.py                   # Station autocomplete & train search availability schemas
│   │   ├── api/
│   │   │   ├── deps.py                     # OAuth2 JWT dependency & admin role guard
│   │   │   └── routes/
│   │   │       ├── auth.py                 # Register, login, /me profile
│   │   │       ├── trains.py               # Station search & segment-based train availability
│   │   │       ├── bookings.py             # Atomic seat lock, payment callback, PNR lookup, history & cancel
│   │   │       ├── passengers.py           # Saved passenger profile CRUD routes
│   │   │       ├── payments.py             # Razorpay Test Mode 2-step order & HMAC verification routes
│   │   │       ├── admin.py                # Admin train creation, fare updates & schedule cancellation
│   │   │       └── ai.py                   # Natural-language AI Booking Agent chat endpoint
│   │   └── services/
│   │       ├── ai_booking_agent.py         # Tool-calling AI agent (saved profiles, check & lock tools)
│   │       ├── availability_service.py     # Segment overlap seat counting, fare calculation, RAC/WL status
│   │       ├── booking_engine.py           # Concurrency-safe seat lock, PNR generation & RAC/WL allocation
│   │       └── cancellation_service.py     # Full/partial cancellation & FIFO RAC/WL auto-upgrade engine
│   ├── tests/
│   │   └── load_test.py                    # Locust 100-concurrent-user load test + double-booking check
│   ├── locustfile.py                       # Locust load test entrypoint
│   ├── seed.py                             # Seeds 22 stations, 10 trains, 3,200 seats, 30-day inventory
│   ├── test_setup.py                       # Auth & DB seed verification script
│   ├── test_chunk3.py                      # Station autocomplete & train search verification script
│   ├── test_chunk4.py                      # Atomic seat lock, payment callback & concurrency verification script
│   ├── test_chunk5.py                      # PNR, cancellation FIFO upgrade & admin verification script
│   ├── test_razorpay.py                    # Razorpay 2-step order & HMAC-SHA256 verification tests
│   ├── test_ai_agent.py                    # AI Booking Agent extraction, smart-class & Gemini tool tests
│   ├── .env.example                        # Environment variable template (Razorpay Test Mode & JWT)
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
        ├── utils/
        │   └── razorpayCheckout.js         # Shared Razorpay Checkout.js loader & 2-step verification helper
        ├── components/
        │   ├── AiBookingAssistant.jsx      # Natural-language AI chat widget + one-click Razorpay trigger
        │   ├── AuthModal.jsx               # Login / Register modal
        │   ├── CheckoutModal.jsx           # 3-step passenger, simulated payment & receipt modal
        │   ├── PnrEnquiryWidget.jsx        # Live 10-digit PNR status enquiry card
        │   ├── StationAutocomplete.jsx     # Debounced/live station search dropdown
        │   └── TrainSearchPage.jsx         # Train search, class filter tabs (SL, 3A, 2A), fare/status cards
        └── pages/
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
  - **Composite Indexes:** `idx_booking_train_date_class`, `idx_booking_pnr`, `idx_booking_status_lock` on `Booking`, plus `idx_seat_date_lookup` on `Passenger`.
  - **Segment-Aware Availability** (`backend/app/services/availability_service.py`): Checks overlapping `(from_stop_seq, to_stop_seq)` segments for `CONFIRMED`, `RAC`, and unexpired `PENDING_PAYMENT` bookings, calculates dynamic class fares (`SL: 1.0x`, `3A: 2.6x`, `2A: 3.8x`, rounded to ₹5, min ₹50), and computes `AVL`, `RAC`, `WL`, or `REGRET` labels.
  - **Atomic Seat Locking & Booking Engine** (`backend/app/services/booking_engine.py`): Executes `BEGIN IMMEDIATE` inside an atomic SQLAlchemy transaction to prevent double-booking under concurrency, generates unique 10-digit PNRs, allocates requested berth preferences (`LB`, `MB`, `UB`, `SL`, `SU`) before falling back to `RAC` / `WL` / `409 REGRET`, and finalizes bookings on payment callback (`CheckoutModal.jsx` 3-step passenger → simulated payment → e-ticket receipt flow).
  - **Cancellation & FIFO Promotion** (`backend/app/services/cancellation_service.py`): Supports full-PNR or per-passenger cancellation (`CAN` / `RELEASED`) and promotes eligible `RAC` → `CNF` and `WL` → `RAC` sequentially.
  - **AI Booking Agent** (`backend/app/services/ai_booking_agent.py`, `AiBookingAssistant.jsx`): Extracts train, date, class, and passenger details (natural text or pasted/uploaded CSV), runs live `check_availability_tool` across `SL`/`3A`/`2A` (avoiding `WL` when `AVAILABLE` or `RAC` exists), requires explicit user confirmation before calling `lock_seat_tool`, and auto-triggers Razorpay Checkout. Uses Google Gemini Function Calling when `GEMINI_API_KEY` is configured, or a zero-cost built-in NLP engine locally.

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
| `GET` | `/api/payments/razorpay/config` | Check whether Razorpay Test Mode keys are configured |
| `POST` | `/api/payments/razorpay/order` | *(Step 1)* Create a Razorpay Test Mode order for a `PENDING_PAYMENT` PNR |
| `POST` | `/api/payments/razorpay/verify` | *(Step 2)* Verify Razorpay HMAC-SHA256 signature and confirm seats |
| `POST` | `/api/bookings/{pnr}/payment-callback` | Simulated local-dev payment callback fallback |
| `GET` | `/api/bookings/pnr/{pnr}` | Look up booking and passenger statuses by PNR |
| `GET` | `/api/bookings/my-bookings` | Fetch authenticated user's booking history |
| `POST` | `/api/bookings/{pnr}/cancel` | Cancel full ticket or selected passengers with FIFO RAC/WL auto-upgrade |
| `GET` | `/api/passengers/saved` | List current user's saved passenger profiles (`me`, `wife`, etc.) |
| `POST` | `/api/passengers/saved` | Create or update a saved passenger profile by label |
| `DELETE` | `/api/passengers/saved/{profile_id}` | Delete a saved passenger profile |
| `GET` | `/api/admin/trains` | *(Admin)* List all trains |
| `POST` | `/api/admin/trains` | *(Admin)* Create a new train with coaches, seats & 30-day inventory |
| `PATCH` | `/api/admin/trains/{train_id}/fare` | *(Admin)* Update base fare per km |
| `DELETE` | `/api/admin/trains/{train_id}/schedule/{travel_date}` | *(Admin)* Cancel train run on a date and cancel affected PNRs |
| `POST` | `/api/ai/chat` | Natural-language AI Booking Agent (live check + confirm-to-lock + payment action) |

---

## Getting Started

### 1. Environment Keys (Backend & Frontend)

| Side | File | Keys Used | Purpose |
| :--- | :--- | :--- | :--- |
| **Backend** | `backend/.env` (copy from `backend/.env.example`) | `RAZORPAY_KEY_ID` (`rzp_test_...`), `RAZORPAY_KEY_SECRET`, `JWT_SECRET_KEY`, optional `GEMINI_API_KEY` | Creates Razorpay Test Mode orders, verifies HMAC-SHA256 signatures, signs JWTs, and enables Gemini Function Calling (falls back to built-in NLP if omitted). |
| **Frontend** | *None required* (`frontend/src/api/axiosClient.js`) | Receives `key_id` + `order_id` dynamically from `POST /api/payments/razorpay/order` | **Never** store `RAZORPAY_KEY_SECRET` in React. Checkout.js uses the public `key_id` returned by the backend for each order. |

**How to get free Razorpay Test Mode keys:**
1. Sign up / log in at [Razorpay Dashboard](https://dashboard.razorpay.com/) and switch the top toggle to **Test Mode** (100% free, no KYC/setup fees).
2. Go to **Account & Settings → API Keys → Generate Test Key** to get your `Key ID` (`rzp_test_...`) and `Key Secret`.
3. Copy `backend/.env.example` to `backend/.env` and paste your keys:
   ```env
   RAZORPAY_KEY_ID=rzp_test_your_key_id
   RAZORPAY_KEY_SECRET=your_test_key_secret
   JWT_SECRET_KEY=super-secret-railway-key-change-in-prod
   ```

---

### 2. Backend Setup & Run
```bash
cd backend
python -m venv venv

# Windows PowerShell
.\venv\Scripts\Activate.ps1
# macOS/Linux
# source venv/bin/activate

pip install -r requirements.txt
copy .env.example .env   # On macOS/Linux use: cp .env.example .env
python seed.py
uvicorn app.main:app --reload --port 8000
```

- Backend API runs at `http://127.0.0.1:8000` (Swagger docs at `http://localhost:8000/docs`).
- **Seeded Data (`seed.py`):** Populates 22 Indian railway stations, 10 trains (with 5 coaches per train: `S1`, `S2`, `B1`, `B2`, `A1` = 320 seats/train, 3,200 total seats), 30 days of `TrainScheduleInventory`, saved passenger profiles (`me` & `wife` for `rahul@rail.in`), and demo accounts:
  - **Passenger:** `rahul@rail.in` / `user123`
  - **Admin:** `admin@rail.in` / `admin123`

---

### 3. Frontend Setup & Run
Open a second terminal:
```bash
cd frontend
npm install
npm run dev
```
> **Windows PowerShell note:** If `npm` is blocked by execution policy (`npm.ps1 cannot be loaded`), use `npm.cmd install` and `npm.cmd run dev`.

- Vite dev server runs at `http://localhost:5173` (or `5174` if `5173` is busy; both origins are enabled in `backend/app/main.py` CORS settings).
- Production build: `npm run build` (or `npm.cmd run build`).

---

### 4. End-to-End Manual Testing (Razorpay Test Mode)
1. Open `http://localhost:5173` (or `5174`) and log in as `rahul@rail.in` / `user123` (or register a new account).
2. Search a route (e.g. `SBC` → `NDLS`, today's date) and click any available class card (`SL`, `3A`, `2A`).
3. Enter passenger details and click **Lock Seats & Pay →** (`POST /api/bookings/lock` locks seats for 5 minutes with status `PENDING_PAYMENT` / `LOCKED`).
4. In Checkout:
   - **Razorpay Test Mode (2-Step HMAC Verified):** Click **Pay ₹... Now** to create a Razorpay order (`/api/payments/razorpay/order`) and open the Razorpay Checkout modal. Complete the test payment using:
     - **Test UPI:** `success@razorpay`
     - **Test Card:** `4111 1111 1111 1111` (any future expiry, any 3-digit CVV)
     - FastAPI `/api/payments/razorpay/verify` cryptographically verifies the HMAC-SHA256 signature (`razorpay_order_id|razorpay_payment_id`) before marking seats `BOOKED` and booking `CONFIRMED`.
   - **Simulated UPI / Card (Local Dev Mode):** Offline fallback calling `/api/bookings/{pnr}/payment-callback` if Razorpay keys are not set in `backend/.env`.
5. **Test AI Booking Agent + Saved Passenger Profiles:**
   - Click the floating **🤖 AI Booking Agent** button (bottom-right) and click **👥 Saved (2)** to view/manage profiles (`me`, `wife`, etc.).
   - Click **✨ Sample ("me & wife")** (`"Book tomorrow's 12951 for me and my wife"`), click **Send**, review live `SL`/`3A`/`2A` availability chips, then click **🔒 Confirm, Lock Seat & Pay →** to lock both seats and launch payment with zero form typing.
6. **Verify Post-Booking & Admin Features:**
   - Check live status via **Live PNR Status Enquiry** on the home tab.
   - Open **My Bookings** to test partial or full cancellation (triggering FIFO `RAC` → `CNF` / `WL` → `RAC` upgrades).
   - Log in as `admin@rail.in` / `admin123` and open **Admin Panel** to add trains, edit fares, or cancel a date run.

---

## Verification & Load Testing

### Automated Backend Tests (No Razorpay Keys Required)
From `backend/` (with the virtual environment activated):
```bash
# Station autocomplete & segment availability (Chunk 3)
python test_chunk3.py

# Atomic seat locking, 5-min expiry, RAC/WL & 20-way concurrency (Chunk 4)
python test_chunk4.py

# PNR lookup, partial cancellation FIFO upgrade & admin routes (Chunk 5)
python test_chunk5.py

# Razorpay 2-step order creation, HMAC-SHA256 verification & forged-signature rejection
python test_razorpay.py

# AI Booking Agent (Saved Profiles, smart class pick, lock & Gemini tool loop)
python test_ai_agent.py

# 100-concurrent-user Locust load test + post-run double-booking check (backend running on port 8000)
# PowerShell: $env:RAILWAY_DB_PATH="$PWD\railway.db"; locust -f tests/load_test.py --headless -u 100 -r 25 -t 25s --host http://127.0.0.1:8000
RAILWAY_DB_PATH=./railway.db locust -f tests/load_test.py --headless -u 100 -r 25 -t 25s --host http://127.0.0.1:8000
# Or interactive Locust UI via locustfile.py:
locust -f locustfile.py --host http://127.0.0.1:8000
```

### Frontend Build Check
From `frontend/`:
```bash
npm run build      # Use npm.cmd run build on Windows PowerShell if scripts are disabled
```

---

## Production Serving

1. Build the frontend bundle (`cd frontend && npm run build`).
2. Either serve directly from FastAPI (`backend/app/main.py` mounts `frontend/dist` at `/` when present) or deploy behind [nginx.conf](nginx.conf), which serves `frontend/dist` and proxies `/api/` to Uvicorn on `127.0.0.1:8000`.

---

## Roadmap
- [x] Atomic seat lock, PNR generation, RAC/WL allocation, and simulated payment checkout (`bookings.py`, `booking_engine.py`, `CheckoutModal.jsx`)
- [x] Ticket cancellation & RAC/WL auto-upgrade (`bookings.py`, `cancellation_service.py`)
- [x] Live PNR enquiry, booking history & cancellation UI (`PnrEnquiryWidget.jsx`, `MyBookingsPage.jsx`)
- [x] Admin train/schedule management (`admin.py`, `AdminDashboard.jsx`)
- [x] 100-concurrent-user Locust load test (`tests/load_test.py`)
- [x] Production static bundle serving & Nginx reverse proxy (`main.py`, `nginx.conf`)
- [x] Razorpay Test Mode strict 2-step order & HMAC-SHA256 cryptographic payment verification (`payments.py`, `booking_engine.py`, `CheckoutModal.jsx`)
- [x] AI Booking Agent with live multi-class availability check, confirm-to-lock & one-click Razorpay trigger (`ai.py`, `ai_booking_agent.py`, `AiBookingAssistant.jsx`)
- [x] Saved Passenger Profiles & AI alias resolution (`SavedPassenger`, `passengers.py`, `get_saved_passengers_tool`) for one-sentence bookings like `"Book tomorrow's 12951 for me and my wife"`
