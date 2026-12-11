# backend/test_setup.py
import asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select, func
from app.main import app
from app.database import AsyncSessionLocal
from app.models import Station, Train, Seat
import uuid


client = TestClient(app)

async def check_database_counts():
    async with AsyncSessionLocal() as db:
        stations = await db.scalar(select(func.count(Station.id)))
        trains = await db.scalar(select(func.count(Train.id)))
        seats = await db.scalar(select(func.count(Seat.id)))
        print(f"DB Check -> Stations: {stations}, Trains: {trains}, Seats: {seats}")
        assert stations >= 20, "Stations not seeded!"
        assert trains == 10, "Trains not seeded!"
        assert seats == 3200, "Seats not seeded!"

def test_auth_flow():
    # 1. Test Health Endpoint
    res = client.get("/health")
    assert res.status_code == 200


    # 2  register block inside test_auth_flow() with:
    unique_email = f"passenger_{uuid.uuid4().hex[:6]}@rail.in"
    reg_res = client.post("/api/auth/register", json={
    "full_name": "Test Passenger",
    "email": unique_email,
    "password": "secretpassword"
})
    assert reg_res.status_code in (200, 201), reg_res.text



    # 3. Test Login with Seeded User
    login_res = client.post("/api/auth/login", json={
        "email": "imbk@rail.in",
        "password": "password123"
    })
    assert login_res.status_code == 200, login_res.text
    token = login_res.json()["access_token"]

    

    # 4. Test Protected /me Route
    me_res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_res.status_code == 200
    assert me_res.json()["email"] == "rahul@rail.in"
    print("Auth Check -> Register, Login, and JWT verification passed!")

if __name__ == "__main__":
    asyncio.run(check_database_counts())
    test_auth_flow()
    print("🎉 All Chunk 1 & Chunk 2 tests passed successfully!")
