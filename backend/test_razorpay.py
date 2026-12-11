import asyncio
import hashlib
import hmac
import os
import shutil
import tempfile
from datetime import date, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import event, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import get_db
from app.main import app
from app.models import Booking, Passenger


def make_test_db():
    tmp_dir = tempfile.mkdtemp(prefix="rail_rzp_")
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


def sign_razorpay(order_id: str, payment_id: str, secret: str) -> str:
    return hmac.new(
        secret.encode("utf-8"),
        f"{order_id}|{payment_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def test_razorpay_two_step_verification():
    tmp_dir, test_engine, SessionLocal = make_test_db()

    async def override_get_db():
        async with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db

    try:
        client = TestClient(app)
        today = date.today().isoformat()

        # Login seeded passenger
        login_res = client.post(
            "/api/auth/login",
            json={"email": "rahul@rail.in", "password": "user123"},
        )
        assert login_res.status_code == 200, login_res.text
        headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

        # Search train
        trains = client.get(
            "/api/trains/search",
            params={"source": "SBC", "destination": "NDLS", "travel_date": today},
        ).json()
        train_id = trains[0]["train_id"]

        # Lock 1 seat
        lock_res = client.post(
            "/api/bookings/lock",
            headers=headers,
            json={
                "train_id": train_id,
                "travel_date": today,
                "source_code": "SBC",
                "dest_code": "NDLS",
                "coach_class": "3A",
                "passengers": [{"name": "Razorpay Tester", "age": 29, "gender": "M", "berth_preference": "LB"}],
            },
        )
        assert lock_res.status_code == 200, lock_res.text
        pnr = lock_res.json()["pnr"]
        total_fare = lock_res.json()["total_fare"]

        # 1. Without configured keys -> config reports false and order creation returns 503
        with patch.dict(os.environ, {"RAZORPAY_KEY_ID": "", "RAZORPAY_KEY_SECRET": ""}):
            cfg = client.get("/api/payments/razorpay/config")
            assert cfg.status_code == 200 and cfg.json()["configured"] is False
            no_key = client.post("/api/payments/razorpay/order", headers=headers, json={"pnr": pnr})
            assert no_key.status_code == 503, no_key.text
        print("OK Unconfigured Razorpay guard passed")

        # 2. With Test Mode keys -> Step 1 creates order via Razorpay Orders API
        test_key_id = "rzp_test_1234567890"
        test_secret = "rzp_test_secret_abcdef"
        fake_order_id = "order_TestRzpOrder01"
        expected_paise = int(round(total_fare * 100))

        mock_rzp_resp = MagicMock()
        mock_rzp_resp.status_code = 200
        mock_rzp_resp.json.return_value = {
            "id": fake_order_id,
            "amount": expected_paise,
            "currency": "INR",
        }

        with patch.dict(os.environ, {"RAZORPAY_KEY_ID": test_key_id, "RAZORPAY_KEY_SECRET": test_secret}):
            cfg = client.get("/api/payments/razorpay/config").json()
            assert cfg == {"configured": True, "mode": "test"}

            with patch("app.services.booking_engine.httpx.AsyncClient") as mock_client_cls:
                mock_client = AsyncMock()
                mock_client.post.return_value = mock_rzp_resp
                mock_client_cls.return_value.__aenter__.return_value = mock_client

                order_res = client.post(
                    "/api/payments/razorpay/order",
                    headers=headers,
                    json={"pnr": pnr},
                )
                assert order_res.status_code == 200, order_res.text
                order_body = order_res.json()
                assert order_body["order_id"] == fake_order_id
                assert order_body["amount"] == expected_paise
                assert order_body["currency"] == "INR"
                assert order_body["key_id"] == test_key_id

            # Idempotent re-call returns same order without calling Razorpay again
            order_again = client.post(
                "/api/payments/razorpay/order",
                headers=headers,
                json={"pnr": pnr},
            )
            assert order_again.status_code == 200
            assert order_again.json()["order_id"] == fake_order_id

            # 3. Forged signature MUST NOT confirm booking
            bad_verify = client.post(
                "/api/payments/razorpay/verify",
                headers=headers,
                json={
                    "pnr": pnr,
                    "razorpay_order_id": fake_order_id,
                    "razorpay_payment_id": "pay_TestPayment999",
                    "razorpay_signature": "0" * 64,
                },
            )
            assert bad_verify.status_code == 400, bad_verify.text
            still_pending = client.get(f"/api/bookings/pnr/{pnr}").json()
            assert still_pending["status"] == "PENDING_PAYMENT"
            assert still_pending["passengers"][0]["seat_lock_status"] == "LOCKED"

            # Order ID mismatch rejected
            bad_order = client.post(
                "/api/payments/razorpay/verify",
                headers=headers,
                json={
                    "pnr": pnr,
                    "razorpay_order_id": "order_WrongOrder99",
                    "razorpay_payment_id": "pay_TestPayment999",
                    "razorpay_signature": sign_razorpay("order_WrongOrder99", "pay_TestPayment999", test_secret),
                },
            )
            assert bad_order.status_code == 400, bad_order.text
            print("OK Forged signature & order mismatch rejected; booking stayed PENDING_PAYMENT")

            # 4. Step 2: Valid HMAC-SHA256 signature confirms booking & marks seats BOOKED
            pay_id = "pay_TestPayment123"
            valid_sig = sign_razorpay(fake_order_id, pay_id, test_secret)
            ok_verify = client.post(
                "/api/payments/razorpay/verify",
                headers=headers,
                json={
                    "pnr": pnr,
                    "razorpay_order_id": fake_order_id,
                    "razorpay_payment_id": pay_id,
                    "razorpay_signature": valid_sig,
                },
            )
            assert ok_verify.status_code == 200, ok_verify.text
            confirmed = ok_verify.json()
            assert confirmed["status"] == "CONFIRMED"
            assert confirmed["payment_id"] == pay_id
            assert confirmed["razorpay_order_id"] == fake_order_id
            assert confirmed["locked_until"] is None
            assert confirmed["passengers"][0]["seat_lock_status"] == "BOOKED"
            print("OK Step 2 HMAC-SHA256 verification confirmed booking:", pnr)

            # 5. Expired lock rejected with 409 even if signature is valid
            exp_lock = client.post(
                "/api/bookings/lock",
                headers=headers,
                json={
                    "train_id": train_id,
                    "travel_date": today,
                    "source_code": "SBC",
                    "dest_code": "NDLS",
                    "coach_class": "3A",
                    "passengers": [{"name": "Expired Rzp", "age": 31, "gender": "F"}],
                },
            ).json()
            exp_pnr = exp_lock["pnr"]

            async def expire_and_attach_order():
                past = datetime.utcnow() - timedelta(minutes=1)
                async with SessionLocal() as s:
                    async with s.begin():
                        await s.execute(
                            update(Booking)
                            .where(Booking.pnr == exp_pnr)
                            .values(locked_until=past, razorpay_order_id="order_Expired01")
                        )
                        b_id = await s.scalar(select(Booking.id).where(Booking.pnr == exp_pnr))
                        await s.execute(
                            update(Passenger)
                            .where(Passenger.booking_id == b_id)
                            .values(locked_until=past)
                        )

            asyncio.run(expire_and_attach_order())

            exp_verify = client.post(
                "/api/payments/razorpay/verify",
                headers=headers,
                json={
                    "pnr": exp_pnr,
                    "razorpay_order_id": "order_Expired01",
                    "razorpay_payment_id": "pay_Expired01",
                    "razorpay_signature": sign_razorpay("order_Expired01", "pay_Expired01", test_secret),
                },
            )
            assert exp_verify.status_code == 409, exp_verify.text
            exp_state = client.get(f"/api/bookings/pnr/{exp_pnr}").json()
            assert exp_state["status"] == "EXPIRED"
            assert exp_state["passengers"][0]["seat_lock_status"] == "RELEASED"
            print("OK Expired lock rejected & released during Razorpay verify")

        print("ALL RAZORPAY 2-STEP VERIFICATION TESTS PASSED!")
    finally:
        app.dependency_overrides.clear()
        asyncio.run(test_engine.dispose())
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    test_razorpay_two_step_verification()
