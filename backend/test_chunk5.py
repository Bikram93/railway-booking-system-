import asyncio
import os
import shutil
import tempfile
from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import event, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import get_db
from app.main import app
from app.models import Booking, CoachClass, Passenger, TrainScheduleInventory


def make_test_db():
    tmp_dir = tempfile.mkdtemp(prefix="rail_chunk5_")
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


def test_chunk5_end_to_end():
    tmp_dir, test_engine, SessionLocal = make_test_db()

    async def override_get_db():
        async with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db

    try:
        client = TestClient(app)
        today = date.today().isoformat()

        # 1. Login seeded admin and seeded user
        admin_login = client.post(
            "/api/auth/login",
            json={"email": "admin@rail.in", "password": "admin123"},
        )
        assert admin_login.status_code == 200, admin_login.text
        admin_headers = {"Authorization": f"Bearer {admin_login.json()['access_token']}"}

        user_login = client.post(
            "/api/auth/login",
            json={"email": "rahul@rail.in", "password": "user123"},
        )
        assert user_login.status_code == 200, user_login.text
        user_headers = {"Authorization": f"Bearer {user_login.json()['access_token']}"}

        # Non-admin blocked from admin endpoints
        assert client.get("/api/admin/trains", headers=user_headers).status_code == 403

        # 2. Admin: list trains, create a new train, update fare
        trains_res = client.get("/api/admin/trains", headers=admin_headers)
        assert trains_res.status_code == 200, trains_res.text
        assert len(trains_res.json()) >= 10

        # Invalid duplicate station rejected cleanly
        bad_train = client.post(
            "/api/admin/trains",
            headers=admin_headers,
            json={
                "train_number": "99999",
                "name": "Bad Duplicate",
                "base_fare_per_km": 0.7,
                "stops": [
                    {"station_code": "SBC", "departure_time": "08:00", "distance_from_source_km": 0},
                    {"station_code": "SBC", "arrival_time": "10:00", "distance_from_source_km": 100},
                ],
            },
        )
        assert bad_train.status_code == 400, bad_train.text

        create_res = client.post(
            "/api/admin/trains",
            headers=admin_headers,
            json={
                "train_number": "12609",
                "name": "Bengaluru Chennai Express",
                "base_fare_per_km": 0.75,
                "stops": [
                    {"station_code": "SBC", "departure_time": "08:00", "distance_from_source_km": 0, "day_offset": 0},
                    {"station_code": "MAS", "arrival_time": "14:00", "distance_from_source_km": 362, "day_offset": 0},
                ],
            },
        )
        assert create_res.status_code == 200, create_res.text
        new_train_id = create_res.json()["train_id"]

        fare_res = client.patch(
            f"/api/admin/trains/{new_train_id}/fare",
            headers=admin_headers,
            json={"base_fare_per_km": 0.90},
        )
        assert fare_res.status_code == 200, fare_res.text
        assert fare_res.json()["base_fare_per_km"] == 0.90
        print("OK Admin create train & update fare passed")

        # 3. Fill 2A seats on the new train (48 seats) + create RAC/1, WL/1, WL/2 to test FIFO upgrade
        # Fill first 47 seats (7*6 + 5 = 47)
        for batch in [6, 6, 6, 6, 6, 6, 6, 5]:
            lk = client.post(
                "/api/bookings/lock",
                headers=user_headers,
                json={
                    "train_id": new_train_id,
                    "travel_date": today,
                    "source_code": "SBC",
                    "dest_code": "MAS",
                    "coach_class": "2A",
                    "passengers": [{"name": f"Filler {i}", "age": 30, "gender": "M"} for i in range(batch)],
                },
            )
            assert lk.status_code == 200, lk.text
            pay = client.post(
                f"/api/bookings/{lk.json()['pnr']}/payment-callback",
                headers=user_headers,
                json={"payment_method": "UPI", "transaction_ref": f"TXNFILL{lk.json()['pnr']}"},
            )
            assert pay.status_code == 200, pay.text

        # Mixed CNF + RAC booking (1 CNF + 1 RAC/1)
        mix_lk = client.post(
            "/api/bookings/lock",
            headers=user_headers,
            json={
                "train_id": new_train_id,
                "travel_date": today,
                "source_code": "SBC",
                "dest_code": "MAS",
                "coach_class": "2A",
                "passengers": [
                    {"name": "Cancel Me CNF", "age": 35, "gender": "M"},
                    {"name": "Stay RAC1", "age": 29, "gender": "F"},
                ],
            },
        )
        assert mix_lk.status_code == 200, mix_lk.text
        mix_pnr = mix_lk.json()["pnr"]
        mix_pay = client.post(
            f"/api/bookings/{mix_pnr}/payment-callback",
            headers=user_headers,
            json={"payment_method": "UPI", "transaction_ref": "TXNMIX1"},
        ).json()
        assert mix_pay["status"] == "CONFIRMED"
        assert mix_pay["passengers"][0]["current_status"].startswith("CNF/")
        assert mix_pay["passengers"][1]["current_status"] == "RAC/1"
        freed_seat_label = mix_pay["passengers"][0]["current_status"]
        cnf_pax_id = mix_pay["passengers"][0]["id"]

        # Waitlist booking (WL/1 and WL/2) — reduce rac_capacity to 1 so next goes to WL
        async def clamp_rac():
            async with SessionLocal() as s:
                async with s.begin():
                    await s.execute(
                        update(TrainScheduleInventory)
                        .where(
                            TrainScheduleInventory.train_id == new_train_id,
                            TrainScheduleInventory.travel_date == date.today(),
                            TrainScheduleInventory.coach_class == CoachClass.AC2,
                        )
                        .values(rac_capacity=1, wl_capacity=5)
                    )

        asyncio.run(clamp_rac())

        wl_lk = client.post(
            "/api/bookings/lock",
            headers=user_headers,
            json={
                "train_id": new_train_id,
                "travel_date": today,
                "source_code": "SBC",
                "dest_code": "MAS",
                "coach_class": "2A",
                "passengers": [
                    {"name": "WL First", "age": 24, "gender": "M"},
                    {"name": "WL Second", "age": 25, "gender": "F"},
                ],
            },
        )
        assert wl_lk.status_code == 200, wl_lk.text
        wl_pnr = wl_lk.json()["pnr"]
        wl_pay = client.post(
            f"/api/bookings/{wl_pnr}/payment-callback",
            headers=user_headers,
            json={"payment_method": "CARD", "transaction_ref": "TXNWL12"},
        ).json()
        assert wl_pay["status"] == "WAITLIST"
        assert wl_pay["passengers"][0]["current_status"] == "WL/1"
        assert wl_pay["passengers"][1]["current_status"] == "WL/2"

        # 4. Partial cancel CNF passenger -> Stay RAC1 upgrades to freed CNF seat, WL/1 -> RAC/1, WL/2 -> WL/1
        cancel_res = client.post(
            f"/api/bookings/{mix_pnr}/cancel",
            headers=user_headers,
            json={"passenger_ids": [cnf_pax_id]},
        )
        assert cancel_res.status_code == 200, cancel_res.text
        after_mix = cancel_res.json()
        assert after_mix["passengers"][0]["current_status"] == "CAN"
        assert after_mix["passengers"][1]["current_status"] == freed_seat_label
        assert after_mix["status"] == "CONFIRMED"

        wl_after = client.get(f"/api/bookings/pnr/{wl_pnr}").json()
        assert wl_after["status"] == "RAC"
        assert wl_after["passengers"][0]["current_status"] == "RAC/1"
        assert wl_after["passengers"][1]["current_status"] == "WL/1"
        print("OK Partial cancellation + RAC->CNF + WL->RAC + renumbering passed")

        # 5. My Bookings returns user's bookings
        my_res = client.get("/api/bookings/my-bookings", headers=user_headers)
        assert my_res.status_code == 200, my_res.text
        pnrs = [b["pnr"] for b in my_res.json()]
        assert mix_pnr in pnrs and wl_pnr in pnrs

        # 6. Admin cancels train run on today -> cancels inventory and marks PNRs + passengers CANCELLED/CAN
        run_cancel = client.delete(
            f"/api/admin/trains/{new_train_id}/schedule/{today}",
            headers=admin_headers,
        )
        assert run_cancel.status_code == 200, run_cancel.text

        wl_cancelled = client.get(f"/api/bookings/pnr/{wl_pnr}").json()
        assert wl_cancelled["status"] == "CANCELLED"
        assert all(p["current_status"] == "CAN" and p["seat_lock_status"] == "RELEASED" for p in wl_cancelled["passengers"])
        print("OK Admin schedule run cancellation passed")

        print("ALL CHUNK 5 TESTS PASSED!")
    finally:
        app.dependency_overrides.clear()
        asyncio.run(test_engine.dispose())
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    test_chunk5_end_to_end()
