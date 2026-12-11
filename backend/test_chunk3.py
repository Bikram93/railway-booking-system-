from datetime import date
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)
today = date.today().isoformat()

def test_stations_autocomplete():
    res = client.get("/api/trains/stations", params={"q": "Beng"})
    assert res.status_code == 200, res.text
    codes = [s["code"] for s in res.json()]
    assert "SBC" in codes and "YPR" in codes
    print("✅ Station autocomplete passed:", codes)

def test_train_search_valid_route():
    res = client.get("/api/trains/search", params={
        "source": "SBC",
        "destination": "NDLS",
        "travel_date": today
    })
    assert res.status_code == 200, res.text
    trains = res.json()
    assert len(trains) >= 1, "Expected Karnataka Express (12627)"
    
    train = trains[0]
    print(f"✅ Found Train: {train['train_number']} - {train['train_name']} ({train['distance_km']} km)")
    for cls in train["classes"]:
        print(f"   Class {cls['coach_class']}: ₹{cls['fare']} | {cls['status_label']}")
    
    # Verify seeded capacities (SL=144, 3A=128, 2A=48)
    sl = next(c for c in train["classes"] if c["coach_class"] == "SL")
    assert sl["available_count"] == 144

def test_reverse_direction_returns_empty():
    # Train 12007 & 12657 go MAS -> SBC, NOT SBC -> MAS
    res = client.get("/api/trains/search", params={
        "source": "SBC",
        "destination": "MAS",
        "travel_date": today
    })
    assert res.status_code == 200
    assert res.json() == [], "Should not match reverse-direction stops!"
    print("✅ Stop sequence direction check passed!")

if __name__ == "__main__":
    test_stations_autocomplete()
    test_train_search_valid_route()
    test_reverse_direction_returns_empty()
    print("🎉 All Chunk 3 backend tests passed!")
