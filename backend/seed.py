import asyncio
from datetime import date, time, timedelta
from sqlalchemy import select
from app.database import engine, Base, AsyncSessionLocal
from app.models import (
    User, Station, Train, TrainRoute, Coach, Seat,
    TrainScheduleInventory, SavedPassenger, CoachClass, BerthType
)
from app.core.security import hash_password


STATIONS_DATA = [
    ("SBC", "KSR Bengaluru City Jn", "Bengaluru"),
    ("YPR", "Yesvantpur Jn", "Bengaluru"),
    ("MAS", "MGR Chennai Central", "Chennai"),
    ("KPD", "Katpadi Jn", "Vellore"),
    ("JTJ", "Jolarpettai Jn", "Tirupattur"),
    ("BZA", "Vijayawada Jn", "Vijayawada"),
    ("SC", "Secunderabad Jn", "Hyderabad"),
    ("KCG", "Kacheguda", "Hyderabad"),
    ("NGP", "Nagpur Jn", "Nagpur"),
    ("BPL", "Rani Kamalapati", "Bhopal"),
    ("JHS", "Virangana Lakshmibai Jhansi", "Jhansi"),
    ("AGC", "Agra Cantt", "Agra"),
    ("NDLS", "New Delhi", "New Delhi"),
    ("NZM", "Hazrat Nizamuddin", "New Delhi"),
    ("CSMT", "Chhatrapati Shivaji Maharaj Terminus", "Mumbai"),
    ("PUNE", "Pune Jn", "Pune"),
    ("SUR", "Solapur", "Solapur"),
    ("ADI", "Ahmedabad Jn", "Ahmedabad"),
    ("BRC", "Vadodara Jn", "Vadodara"),
    ("ST", "Surat", "Surat"),
    ("HWH", "Howrah Jn", "Kolkata"),
    ("VSKP", "Visakhapatnam Jn", "Visakhapatnam"),
]

TRAINS_DATA = [
    ("12627", "Karnataka Express", 0.65, [
        ("SBC", None, time(19, 20), 0, 0),
        ("YPR", time(19, 33), time(19, 35), 6, 0),
        ("SC", time(6, 50), time(7, 0), 650, 1),
        ("NGP", time(16, 15), time(16, 20), 1230, 1),
        ("BPL", time(22, 10), time(22, 20), 1620, 1),
        ("JHS", time(2, 15), time(2, 23), 1910, 2),
        ("AGC", time(5, 10), time(5, 15), 2125, 2),
        ("NDLS", time(9, 0), None, 2320, 2),
    ]),
    ("12007", "Shatabdi Express", 0.85, [
        ("MAS", None, time(6, 0), 0, 0),
        ("KPD", time(7, 43), time(7, 45), 130, 0),
        ("JTJ", time(8, 53), time(8, 55), 214, 0),
        ("SBC", time(11, 0), None, 362, 0),
    ]),
    ("12657", "Bengaluru Mail", 0.60, [
        ("MAS", None, time(22, 50), 0, 0),
        ("KPD", time(0, 43), time(0, 45), 130, 1),
        ("JTJ", time(1, 58), time(2, 0), 214, 1),
        ("SBC", time(4, 35), None, 362, 1),
    ]),
    ("11013", "Coimbatore - LTT Express", 0.60, [
        ("SBC", None, time(16, 0), 0, 0),
        ("SC", time(4, 10), time(4, 20), 650, 1),
        ("SUR", time(10, 15), time(10, 20), 980, 1),
        ("PUNE", time(14, 25), time(14, 30), 1240, 1),
        ("CSMT", time(17, 50), None, 1430, 1),
    ]),
    ("12840", "Howrah Mail", 0.65, [
        ("MAS", None, time(19, 15), 0, 0),
        ("BZA", time(1, 50), time(2, 0), 430, 1),
        ("VSKP", time(7, 50), time(8, 10), 780, 1),
        ("HWH", time(22, 40), None, 1660, 1),
    ]),
    ("12951", "Mumbai Rajdhani", 1.10, [
        ("CSMT", None, time(17, 0), 0, 0),
        ("ST", time(19, 43), time(19, 48), 263, 0),
        ("BRC", time(21, 6), time(21, 16), 392, 0),
        ("NDLS", time(8, 32), None, 1386, 1),
    ]),
    ("12213", "Yesvantpur Duronto", 0.95, [
        ("YPR", None, time(23, 40), 0, 0),
        ("SC", time(10, 15), time(10, 25), 644, 1),
        ("NGP", time(18, 40), time(18, 45), 1224, 1),
        ("NZM", time(7, 10), None, 2310, 2),
    ]),
    ("12723", "Telangana Express", 0.65, [
        ("SC", None, time(6, 25), 0, 0),
        ("NGP", time(15, 0), time(15, 5), 580, 0),
        ("BPL", time(21, 5), time(21, 10), 970, 0),
        ("JHS", time(1, 5), time(1, 13), 1260, 1),
        ("NDLS", time(7, 40), None, 1670, 1),
    ]),
    ("12903", "Golden Temple Mail", 0.65, [
        ("CSMT", None, time(18, 45), 0, 0),
        ("ST", time(22, 15), time(22, 20), 263, 0),
        ("BRC", time(0, 10), time(0, 20), 392, 1),
        ("AGC", time(11, 20), time(11, 25), 1190, 1),
        ("NZM", time(14, 5), None, 1378, 1),
    ]),
    ("12863", "HWH - YPR Express", 0.62, [
        ("HWH", None, time(20, 35), 0, 0),
        ("VSKP", time(10, 5), time(10, 25), 880, 1),
        ("BZA", time(16, 10), time(16, 20), 1230, 1),
        ("KPD", time(23, 45), time(23, 50), 1780, 1),
        ("YPR", time(4, 15), None, 1960, 2),
    ]),
]

# Standard Indian Railways bay berth patterns
BERTH_PATTERNS = {
    CoachClass.SL: [BerthType.LB, BerthType.MB, BerthType.UB, BerthType.LB, BerthType.MB, BerthType.UB, BerthType.SL, BerthType.SU],
    CoachClass.AC3: [BerthType.LB, BerthType.MB, BerthType.UB, BerthType.LB, BerthType.MB, BerthType.UB, BerthType.SL, BerthType.SU],
    CoachClass.AC2: [BerthType.LB, BerthType.UB, BerthType.LB, BerthType.UB, BerthType.SL, BerthType.SU],
}

COACH_CONFIG = [
    ("S1", CoachClass.SL, 72),
    ("S2", CoachClass.SL, 72),
    ("B1", CoachClass.AC3, 64),
    ("B2", CoachClass.AC3, 64),
    ("A1", CoachClass.AC2, 48),
]

async def seed_database():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as session:
        # 1. Seed Demo Users
        admin = User(
            full_name="IRCTC Admin",
            email="admin@rail.in",
            hashed_password=hash_password("admin123"),
            is_admin=True,
        )
        demo_user = User(
            full_name="Rahul Sharma",
            email="rahul@rail.in",
            hashed_password=hash_password("user123"),
            is_admin=False,
        )
        session.add_all([admin, demo_user])
        await session.flush()

        # Saved Passenger Profiles for one-sentence AI bookings
        session.add_all([
            SavedPassenger(
                user_id=demo_user.id,
                label="me",
                name="Rahul Sharma",
                age=28,
                gender="M",
                default_berth_preference=BerthType.LB,
            ),
            SavedPassenger(
                user_id=demo_user.id,
                label="wife",
                name="Ananya Sharma",
                age=26,
                gender="F",
                default_berth_preference=BerthType.LB,
            ),
        ])

        # 2. Seed Stations
        station_map: dict[str, Station] = {}
        for code, name, city in STATIONS_DATA:
            st = Station(code=code, name=name, city=city)
            session.add(st)
            station_map[code] = st
        await session.flush()

        # 3. Seed Trains, Routes, Coaches, Seats & 30-Day Schedule Inventory
        today = date.today()
        for t_num, t_name, base_fare, stops in TRAINS_DATA:
            train = Train(train_number=t_num, name=t_name, base_fare_per_km=base_fare)
            session.add(train)
            await session.flush()

            # Add Routes
            for idx, (st_code, arr, dep, dist, day_off) in enumerate(stops, start=1):
                route = TrainRoute(
                    train_id=train.id,
                    station_id=station_map[st_code].id,
                    stop_sequence=idx,
                    arrival_time=arr,
                    departure_time=dep,
                    distance_from_source_km=dist,
                    day_offset=day_off,
                )
                session.add(route)

            # Add Coaches & Seats
            class_totals = {CoachClass.SL: 0, CoachClass.AC3: 0, CoachClass.AC2: 0}
            for c_num, c_class, capacity in COACH_CONFIG:
                coach = Coach(train_id=train.id, coach_number=c_num, coach_class=c_class, capacity=capacity)
                session.add(coach)
                await session.flush()

                pattern = BERTH_PATTERNS[c_class]
                seats = [
                    Seat(
                        coach_id=coach.id,
                        seat_number=seat_no,
                        berth_type=pattern[(seat_no - 1) % len(pattern)]
                    )
                    for seat_no in range(1, capacity + 1)
                ]
                session.add_all(seats)
                class_totals[c_class] += capacity

            # Pre-generate 30-day inventory per class
            inventories = []
            for day_offset in range(30):
                t_date = today + timedelta(days=day_offset)
                for c_class, total_cap in class_totals.items():
                    inventories.append(
                        TrainScheduleInventory(
                            train_id=train.id,
                            travel_date=t_date,
                            coach_class=c_class,
                            total_seats=total_cap,
                            rac_capacity=12,
                            wl_capacity=25,
                        )
                    )
            session.add_all(inventories)

        await session.commit()
        print("✅ Seed complete: 22 stations, 10 trains, 3,200 physical seats, and 30 days of inventory created.")

if __name__ == "__main__":
    asyncio.run(seed_database())
