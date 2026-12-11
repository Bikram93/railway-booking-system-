import asyncio
import os
import shutil
import tempfile
from datetime import date, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import event, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import get_db
from app.main import app
from app.models import CoachClass, Train, TrainScheduleInventory


def make_test_db():
    tmp_dir = tempfile.mkdtemp(prefix="rail_ai_")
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


def test_ai_booking_agent():
    tmp_dir, test_engine, SessionLocal = make_test_db()

    async def override_get_db():
        async with SessionLocal() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db

    try:
        client = TestClient(app)
        tomorrow = (date.today() + timedelta(days=1)).isoformat()

        # 0. Auth guard & Saved Passenger Profile CRUD
        unauth = client.post("/api/ai/chat", json={"message": "Book Mumbai Rajdhani tomorrow"})
        assert unauth.status_code == 401

        login = client.post(
            "/api/auth/login",
            json={"email": "rahul@rail.in", "password": "user123"},
        )
        assert login.status_code == 200, login.text
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        saved_list = client.get("/api/passengers/saved", headers=headers)
        assert saved_list.status_code == 200, saved_list.text
        labels = [p["label"] for p in saved_list.json()]
        assert "me" in labels and "wife" in labels

        # Upsert & delete a temporary 'friend' profile
        up_res = client.post(
            "/api/passengers/saved",
            headers=headers,
            json={"label": "friend", "name": "Karan", "age": 29, "gender": "M", "default_berth_preference": "SL"},
        )
        assert up_res.status_code == 200, up_res.text
        del_res = client.delete(f"/api/passengers/saved/{up_res.json()['id']}", headers=headers)
        assert del_res.status_code == 200, del_res.text
        print("OK Saved Passenger Profile CRUD passed")

        # 0B. One-sentence booking using Saved Passenger Profiles ("Book tomorrow's 12951 for me and my wife")
        with patch.dict(os.environ, {"GEMINI_API_KEY": "", "OPENAI_API_KEY": "", "RAZORPAY_KEY_ID": "", "RAZORPAY_KEY_SECRET": ""}):
            sp_chat = client.post(
                "/api/ai/chat",
                headers=headers,
                json={"message": "Book tomorrow's 12951 for me and my wife"},
            )
            assert sp_chat.status_code == 200, sp_chat.text
            sp_body = sp_chat.json()
            assert sp_body["action"]["type"] == "CONFIRM_ITINERARY"
            sp_it = sp_body["action"]["pending_itinerary"]
            assert sp_it["train_number"] == "12951"
            assert [p["name"] for p in sp_it["passengers"]] == ["Rahul Sharma", "Ananya Sharma"]
            print("OK One-sentence saved profile resolution ('me and my wife') passed")

            # Missing profile prompt ('father')
            miss_chat = client.post(
                "/api/ai/chat",
                headers=headers,
                json={"message": "Book tomorrow's 12951 for me and my father"},
            )
            assert miss_chat.status_code == 200
            assert "father" in miss_chat.json()["reply"].lower()
            assert miss_chat.json()["action"]["type"] == "NONE"
            print("OK Missing saved profile prompt passed")

        # 1. Natural language request -> Intent extraction + live availability check (NO lock yet)
        with patch.dict(os.environ, {"GEMINI_API_KEY": "", "OPENAI_API_KEY": "", "RAZORPAY_KEY_ID": "", "RAZORPAY_KEY_SECRET": ""}):
            chat1 = client.post(
                "/api/ai/chat",
                headers=headers,
                json={
                    "message": "Book a 3AC lower berth ticket on Mumbai Rajdhani for tomorrow for Rahul, 28, Male",
                },
            )
            assert chat1.status_code == 200, chat1.text
            body1 = chat1.json()
            assert body1["provider"] == "local-nlp"
            assert body1["action"]["type"] == "CONFIRM_ITINERARY"
            it = body1["action"]["pending_itinerary"]
            assert it["train_number"] == "12951"
            assert it["travel_date"] == tomorrow
            assert it["coach_class"] == "3A"
            assert it["passengers"] == [
                {"name": "Rahul", "age": 28, "gender": "M", "berth_preference": "LB"}
            ]
            print("OK Natural-language intent extraction & live availability check passed")

            # 2. Confirm booking -> calls lock_seat_tool -> returns OPEN_PAYMENT + 5-min locked PNR
            with patch.dict(os.environ, {"RAZORPAY_KEY_ID": "rzp_test_123", "RAZORPAY_KEY_SECRET": "sec_123"}):
                chat2 = client.post(
                    "/api/ai/chat",
                    headers=headers,
                    json={
                        "message": "yes confirm",
                        "pending_itinerary": it,
                    },
                )
                assert chat2.status_code == 200, chat2.text
                body2 = chat2.json()
                assert body2["action"]["type"] == "OPEN_PAYMENT"
                assert body2["action"]["auto_trigger_razorpay"] is True
                booking = body2["action"]["booking"]
                assert booking["status"] == "PENDING_PAYMENT"
                assert booking["passengers"][0]["seat_lock_status"] == "LOCKED"
                assert booking["passengers"][0]["current_status"].endswith("/LB")
                print(f"OK Confirm & lock_seat_tool passed: PNR={booking['pnr']}")

            # 3. Smart best-way class selection: fill 3A on 12951 so 3A becomes WL/REGRET -> agent picks 2A AVAILABLE
            async def make_3a_full():
                async with SessionLocal() as s:
                    async with s.begin():
                        t_id = await s.scalar(select(Train.id).where(Train.train_number == "12951"))
                        await s.execute(
                            update(TrainScheduleInventory)
                            .where(
                                TrainScheduleInventory.train_id == t_id,
                                TrainScheduleInventory.travel_date == date.today() + timedelta(days=1),
                                TrainScheduleInventory.coach_class == CoachClass.AC3,
                            )
                            .values(total_seats=0, rac_capacity=0, wl_capacity=5)
                        )

            asyncio.run(make_3a_full())

            smart_chat = client.post(
                "/api/ai/chat",
                headers=headers,
                json={
                    "message": "Book a 3AC ticket on Mumbai Rajdhani for tomorrow for Neha, 26, Female",
                },
            )
            assert smart_chat.status_code == 200, smart_chat.text
            smart_it = smart_chat.json()["action"]["pending_itinerary"]
            assert smart_it["coach_class"] == "2A", f"Expected smart fallback to 2A AVAILABLE, got {smart_it}"
            print("OK Smart class upgrade (avoiding WL in 3A -> 2A AVL) passed")

            # 4. Pasted multi-passenger CSV extraction
            csv_chat = client.post(
                "/api/ai/chat",
                headers=headers,
                json={
                    "message": "Book 2AC on 12627 tomorrow for:\nPriya, 25, F, UB\nAmit, 30, M, LB",
                },
            )
            assert csv_chat.status_code == 200, csv_chat.text
            csv_it = csv_chat.json()["action"]["pending_itinerary"]
            assert csv_it["train_number"] == "12627"
            assert len(csv_it["passengers"]) == 2
            assert csv_it["passengers"][0]["berth_preference"] == "UB"
            assert csv_it["passengers"][1]["berth_preference"] == "LB"
            print("OK Multi-passenger CSV paste extraction passed")

        # 5. Mocked Gemini Function Calling loop
        mock_fn_resp = MagicMock()
        mock_fn_resp.status_code = 200
        mock_fn_resp.json.return_value = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "functionCall": {
                                    "name": "check_availability_tool",
                                    "args": {
                                        "train_query": "12951",
                                        "travel_date": tomorrow,
                                        "preferred_class": "2A",
                                    },
                                }
                            }
                        ]
                    }
                }
            ]
        }
        mock_text_resp = MagicMock()
        mock_text_resp.status_code = 200
        mock_text_resp.json.return_value = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"text": "2A is available on Mumbai Rajdhani tomorrow. Reply yes to lock!"}
                        ]
                    }
                }
            ]
        }
        with patch.dict(os.environ, {"GEMINI_API_KEY": "fake_gemini_key"}):
            with patch("app.services.ai_booking_agent.httpx.AsyncClient") as mock_client_cls:
                mock_client = AsyncMock()
                mock_client.post.side_effect = [mock_fn_resp, mock_text_resp]
                mock_client_cls.return_value.__aenter__.return_value = mock_client

                gem_res = client.post(
                    "/api/ai/chat",
                    headers=headers,
                    json={"message": "Book 2A on Mumbai Rajdhani tomorrow for Rahul, 28, Male"},
                )
                assert gem_res.status_code == 200, gem_res.text
                gem_body = gem_res.json()
                assert gem_body["provider"] == "gemini"
                assert gem_body["action"]["type"] == "CONFIRM_ITINERARY"
                assert gem_body["action"]["pending_itinerary"]["coach_class"] == "2A"
                print("OK Gemini Function Calling tool loop passed")

        print("ALL AI BOOKING AGENT TESTS PASSED!")
    finally:
        app.dependency_overrides.clear()
        asyncio.run(test_engine.dispose())
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    test_ai_booking_agent()
