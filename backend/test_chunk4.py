import asyncio
import os
import shutil
import tempfile
from datetime import date, datetime, timedelta

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import event, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import get_db
from app.main import app
from app.models import (
    Booking,
    BookingStatus,
    CoachClass,
    Passenger,
    SeatLockStatus,
    TrainScheduleInventory,
)


def make_test_db():
    tmp_dir = tempfile.mkdtemp(prefix="rail_chunk4_")
    src_db = os.path.join(os.path.dirname(__file__), "railway.db")
    test_db_path = os.path.join(tmp_dir, "test_railway.db")
    shutil.copy2(src_db, test_db_path)

    test_engine = create_async_engine(
        f"sqlite+aiosqlite:///{test_db_path}",
        connect_args={"timeout": 30},
        echo=False,
    )

    @event.listens_for(test_engine.sync_engine, "connect")
    def _pragmas(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA synchronous=NORMAL;")
        cursor.execute("PRAGMA busy_timeout=30000;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.close()

    SessionLocal = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    return tmp_dir, test_engine, SessionLocal


def test_chunk4_end_to_end():
    tmp_dir, test_engine, SessionLocal = make_test_db()

    async def override_get_db():
        async with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db

    try:
        client = TestClient(app)
        today = date.today().isoformat()

        # 0. Unauthenticated lock should fail with 401
        unauth = client.post(
            "/api/bookings/lock",
            json={
                "train_id": 1,
                "travel_date": today,
                "source_code": "SBC",
                "dest_code": "NDLS",
                "coach_class": "2A",
                "passengers": [{"name": "Test One", "age": 28, "gender": "M"}],
            },
        )
        assert unauth.status_code == 401, unauth.text

        # 1. Register two users
        u1 = client.post(
            "/api/auth/register",
            json={"full_name": "User One", "email": "u1_c4@rail.in", "password": "password123"},
        )
        assert u1.status_code == 201, u1.text
        token1 = u1.json()["access_token"]
        headers1 = {"Authorization": f"Bearer {token1}"}

        u2 = client.post(
            "/api/auth/register",
            json={"full_name": "User Two", "email": "u2_c4@rail.in", "password": "password123"},
        )
        assert u2.status_code == 201, u2.text
        token2 = u2.json()["access_token"]
        headers2 = {"Authorization": f"Bearer {token2}"}

        # 2. Search train 12627 (SBC -> NDLS)
        search_res = client.get(
            "/api/trains/search",
            params={"source": "SBC", "destination": "NDLS", "travel_date": today},
        )
        assert search_res.status_code == 200, search_res.text
        train = next(t for t in search_res.json() if t["train_number"] == "12627")
        train_id = train["train_id"]

        # 3. Lock 2 seats in 2A with LB and UB berth preferences
        lock_res = client.post(
            "/api/bookings/lock",
            headers=headers1,
            json={
                "train_id": train_id,
                "travel_date": today,
                "source_code": "SBC",
                "dest_code": "NDLS",
                "coach_class": "2A",
                "passengers": [
                    {"name": "Alice", "age": 30, "gender": "F", "berth_preference": "LB"},
                    {"name": "Bob", "age": 32, "gender": "M", "berth_preference": "UB"},
                ],
            },
        )
        assert lock_res.status_code == 200, lock_res.text
        locked = lock_res.json()
        pnr = locked["pnr"]
        assert len(pnr) == 10 and pnr.isdigit() and pnr[0] in ("4", "8")
        assert locked["status"] == "PENDING_PAYMENT"
        assert locked["locked_until"] is not None
        assert locked["passengers"][0]["seat_lock_status"] == "LOCKED"
        assert locked["passengers"][0]["current_status"].endswith("/LB")
        assert locked["passengers"][1]["current_status"].endswith("/UB")
        print(f"OK Lock + berth preference passed: PNR={pnr}")

        # 4. PNR Lookup
        pnr_res = client.get(f"/api/bookings/pnr/{pnr}")
        assert pnr_res.status_code == 200, pnr_res.text
        assert pnr_res.json()["pnr"] == pnr
        assert client.get("/api/bookings/pnr/9999999999").status_code == 404

        # 5. Another user cannot pay for user1's booking
        wrong_pay = client.post(
            f"/api/bookings/{pnr}/payment-callback",
            headers=headers2,
            json={"payment_method": "UPI", "transaction_ref": "TXN9999"},
        )
        assert wrong_pay.status_code == 403, wrong_pay.text

        # 6. Owner completes payment -> CONFIRMED + BOOKED
        pay_res = client.post(
            f"/api/bookings/{pnr}/payment-callback",
            headers=headers1,
            json={"payment_method": "UPI", "transaction_ref": "TXN123456"},
        )
        assert pay_res.status_code == 200, pay_res.text
        confirmed = pay_res.json()
        assert confirmed["status"] == "CONFIRMED"
        assert confirmed["locked_until"] is None
        assert confirmed["payment_id"] == "UPI:TXN123456"
        assert all(p["seat_lock_status"] == "BOOKED" for p in confirmed["passengers"])

        # Double payment fails cleanly
        dup_pay = client.post(
            f"/api/bookings/{pnr}/payment-callback",
            headers=headers1,
            json={"payment_method": "CARD", "transaction_ref": "TXN123457"},
        )
        assert dup_pay.status_code == 400, dup_pay.text
        print("OK Payment callback + authorization + double-pay guard passed")

        # 7. Expired lock releases seat on payment attempt
        exp_lock = client.post(
            "/api/bookings/lock",
            headers=headers1,
            json={
                "train_id": train_id,
                "travel_date": today,
                "source_code": "SBC",
                "dest_code": "NDLS",
                "coach_class": "2A",
                "passengers": [{"name": "Expired Pax", "age": 40, "gender": "M"}],
            },
        )
        assert exp_lock.status_code == 200, exp_lock.text
        exp_pnr = exp_lock.json()["pnr"]

        async def expire_booking():
            past = datetime.utcnow() - timedelta(minutes=1)
            async with SessionLocal() as s:
                async with s.begin():
                    await s.execute(
                        update(Booking)
                        .where(Booking.pnr == exp_pnr)
                        .values(locked_until=past)
                    )
                    b_id = await s.scalar(select(Booking.id).where(Booking.pnr == exp_pnr))
                    await s.execute(
                        update(Passenger)
                        .where(Passenger.booking_id == b_id)
                        .values(locked_until=past)
                    )

        asyncio.run(expire_booking())

        exp_pay = client.post(
            f"/api/bookings/{exp_pnr}/payment-callback",
            headers=headers1,
            json={"payment_method": "UPI", "transaction_ref": "TXN_EXP_1"},
        )
        assert exp_pay.status_code == 409, exp_pay.text

        exp_lookup = client.get(f"/api/bookings/pnr/{exp_pnr}").json()
        assert exp_lookup["status"] == "EXPIRED"
        assert exp_lookup["passengers"][0]["seat_lock_status"] == "RELEASED"
        print("OK Expired lock cleanup passed")

        # 8. Concurrent seat locking + RAC/WL/REGRET fallback
        # 2A has 48 total seats; 2 are booked above, leaving 46 seats.
        # Set RAC=2, WL=2 so we can verify CNF -> RAC -> WL -> REGRET deterministically.
        async def set_small_rac_wl():
            async with SessionLocal() as s:
                async with s.begin():
                    await s.execute(
                        update(TrainScheduleInventory)
                        .where(
                            TrainScheduleInventory.train_id == train_id,
                            TrainScheduleInventory.travel_date == date.today(),
                            TrainScheduleInventory.coach_class == CoachClass.AC2,
                        )
                        .values(rac_capacity=2, wl_capacity=2)
                    )

        asyncio.run(set_small_rac_wl())

        async def run_concurrent_locks():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
                # Fire 20 concurrent requests of 3 passengers each (60 total > 46+2+2=50)
                tasks = [
                    ac.post(
                        "/api/bookings/lock",
                        headers=headers2,
                        json={
                            "train_id": train_id,
                            "travel_date": today,
                            "source_code": "SBC",
                            "dest_code": "NDLS",
                            "coach_class": "2A",
                            "passengers": [
                                {"name": f"C{i}-1", "age": 25, "gender": "M"},
                                {"name": f"C{i}-2", "age": 26, "gender": "F"},
                                {"name": f"C{i}-3", "age": 27, "gender": "M"},
                            ],
                        },
                    )
                    for i in range(20)
                ]
                return await asyncio.gather(*tasks)

        responses = asyncio.run(run_concurrent_locks())
        ok_resps = [r for r in responses if r.status_code == 200]
        regret_resps = [r for r in responses if r.status_code == 409]
        assert len(responses) == len(ok_resps) + len(regret_resps), [
            (r.status_code, r.text) for r in responses if r.status_code not in (200, 409)
        ]
        assert len(regret_resps) > 0, "Expected some 409 REGRET responses once capacity filled"

        # Verify no duplicate physical seat allocations across all DB passengers
        async def verify_no_double_booking():
            async with SessionLocal() as s:
                rows = (
                    await s.execute(
                        select(Passenger.seat_id, Passenger.current_status)
                        .join(Booking, Passenger.booking_id == Booking.id)
                        .where(
                            Booking.train_id == train_id,
                            Booking.coach_class == CoachClass.AC2,
                            Booking.status != BookingStatus.EXPIRED,
                        )
                    )
                ).all()
                seat_ids = [sid for sid, _ in rows if sid is not None]
                assert len(seat_ids) == len(set(seat_ids)), "Duplicate seat_id allocated!"
                assert len(seat_ids) == 48, f"Expected all 48 seats filled, got {len(seat_ids)}"
                statuses = [st for _, st in rows]
                racs = [st for st in statuses if st.startswith("RAC/")]
                wls = [st for st in statuses if st.startswith("WL/")]
                assert len(racs) <= 2 and len(wls) <= 2, (racs, wls)
                return len(seat_ids), racs, wls

        filled, racs, wls = asyncio.run(verify_no_double_booking())
        print(
            f"OK Concurrent locking passed: {len(ok_resps)} succeeded, {len(regret_resps)} REGRET, "
            f"seats={filled}/48, RAC={racs}, WL={wls}"
        )

        # Search availability should now show 0 confirmed seats (RAC/WL/REGRET depending on remainder)
        search_after = client.get(
            "/api/trains/search",
            params={"source": "SBC", "destination": "NDLS", "travel_date": today},
        ).json()
        t_after = next(t for t in search_after if t["train_number"] == "12627")
        c2a = next(c for c in t_after["classes"] if c["coach_class"] == "2A")
        assert c2a["availability_type"] in ("RAC", "WAITLIST", "REGRET"), c2a
        print(f"OK Search availability reflects live locks: 2A -> {c2a['status_label']}")

        print("ALL CHUNK 4 TESTS PASSED!")
    finally:
        app.dependency_overrides.clear()
        asyncio.run(test_engine.dispose())
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    test_chunk4_end_to_end()
