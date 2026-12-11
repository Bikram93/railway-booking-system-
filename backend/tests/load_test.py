import os
import random
import sqlite3
import uuid
from datetime import date, timedelta

from locust import HttpUser, between, events, task

ROUTES = [
    ("SBC", "NDLS"),
    ("MAS", "SBC"),
    ("CSMT", "NDLS"),
    ("SC", "NDLS"),
]
BERTH_PREFS = ["LB", "MB", "UB", "SL", "SU", None]
PAYMENT_METHODS = ["UPI", "CARD", "NETBANKING", "RAZORPAY_TEST"]


class RailwayBookingUser(HttpUser):
    """Simulates concurrent passengers searching, locking seats, paying, checking PNR, and cancelling."""

    wait_time = between(0.2, 0.8)

    def on_start(self):
        self.headers = {}
        self.booked_pnrs: list[str] = []
        email = f"load_{uuid.uuid4().hex[:10]}@rail.in"
        res = self.client.post(
            "/api/auth/register",
            json={
                "full_name": "Load Test Passenger",
                "email": email,
                "password": "password123",
            },
            name="/api/auth/register",
        )
        if res.status_code in (200, 201):
            token = res.json()["access_token"]
            self.headers = {"Authorization": f"Bearer {token}"}

    @task(2)
    def autocomplete_stations(self):
        query = random.choice(["Beng", "Del", "Mum", "Che", "Hyd"])
        self.client.get(
            "/api/trains/stations",
            params={"q": query},
            name="/api/trains/stations",
        )

    @task(3)
    def search_trains(self):
        src, dst = random.choice(ROUTES)
        travel_date = (date.today() + timedelta(days=random.randint(0, 2))).isoformat()
        self.client.get(
            "/api/trains/search",
            params={"source": src, "destination": dst, "travel_date": travel_date},
            name="/api/trains/search",
        )

    @task(5)
    def lock_pay_and_optional_cancel(self):
        if not self.headers:
            return

        # Focus contention on SBC -> NDLS (today/tomorrow) plus other routes
        src, dst = ("SBC", "NDLS") if random.random() < 0.7 else random.choice(ROUTES)
        travel_date = (date.today() + timedelta(days=random.randint(0, 1))).isoformat()

        search_res = self.client.get(
            "/api/trains/search",
            params={"source": src, "destination": dst, "travel_date": travel_date},
            name="/api/trains/search",
        )
        if search_res.status_code != 200:
            return

        trains = search_res.json()
        if not trains:
            return

        train = random.choice(trains)
        available_classes = [
            c["coach_class"] for c in train.get("classes", []) if c["availability_type"] != "REGRET"
        ]
        if not available_classes:
            return

        chosen_class = random.choice(available_classes)
        pax_count = random.randint(1, 2)
        passengers = [
            {
                "name": f"Pax {uuid.uuid4().hex[:6]}",
                "age": random.randint(18, 65),
                "gender": random.choice(["M", "F"]),
                "berth_preference": random.choice(BERTH_PREFS),
            }
            for _ in range(pax_count)
        ]

        pnr = None
        with self.client.post(
            "/api/bookings/lock",
            headers=self.headers,
            json={
                "train_id": train["train_id"],
                "travel_date": travel_date,
                "source_code": train["source_code"],
                "dest_code": train["dest_code"],
                "coach_class": chosen_class,
                "passengers": passengers,
            },
            name="/api/bookings/lock",
            catch_response=True,
        ) as lock_res:
            if lock_res.status_code == 200:
                pnr = lock_res.json()["pnr"]
                lock_res.success()
            elif lock_res.status_code == 409:
                # Expected REGRET when all seats + RAC + WL are exhausted under heavy load
                lock_res.success()
                return
            else:
                lock_res.failure(f"Unexpected lock status {lock_res.status_code}: {lock_res.text}")
                return

        # Complete payment callback
        with self.client.post(
            f"/api/bookings/{pnr}/payment-callback",
            headers=self.headers,
            json={
                "payment_method": random.choice(PAYMENT_METHODS),
                "transaction_ref": f"TXN{uuid.uuid4().hex[:12].upper()}",
            },
            name="/api/bookings/{pnr}/payment-callback",
            catch_response=True,
        ) as pay_res:
            if pay_res.status_code == 200:
                pay_res.success()
                self.booked_pnrs.append(pnr)
            elif pay_res.status_code == 409:
                pay_res.success()
                return
            else:
                pay_res.failure(f"Unexpected payment status {pay_res.status_code}: {pay_res.text}")
                return

        # Verify PNR status lookup
        self.client.get(f"/api/bookings/pnr/{pnr}", name="/api/bookings/pnr/{pnr}")

        # 15% of completed bookings exercise cancellation + RAC/WL promotion under load
        if random.random() < 0.15:
            with self.client.post(
                f"/api/bookings/{pnr}/cancel",
                headers=self.headers,
                json={},
                name="/api/bookings/{pnr}/cancel",
                catch_response=True,
            ) as cancel_res:
                if cancel_res.status_code in (200, 400):
                    cancel_res.success()
                else:
                    cancel_res.failure(f"Unexpected cancel status {cancel_res.status_code}: {cancel_res.text}")

    @task(1)
    def list_my_bookings(self):
        if not self.headers:
            return
        self.client.get(
            "/api/bookings/my-bookings",
            headers=self.headers,
            name="/api/bookings/my-bookings",
        )


def check_no_overlapping_seat_allocations(db_path: str) -> tuple[int, int]:
    """Verify no physical seat is double-booked on overlapping stop segments."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            """
            SELECT p.seat_id, b.travel_date, p.from_stop_seq, p.to_stop_seq
            FROM passengers p
            JOIN bookings b ON p.booking_id = b.id
            WHERE p.seat_id IS NOT NULL
              AND p.seat_lock_status IN ('LOCKED', 'BOOKED')
              AND b.status IN ('CONFIRMED', 'RAC', 'PENDING_PAYMENT')
            """
        ).fetchall()
    finally:
        conn.close()

    by_seat_date: dict[tuple[int, str], list[tuple[int, int]]] = {}
    conflicts = 0
    for seat_id, t_date, f_seq, t_seq in rows:
        key = (seat_id, t_date)
        for prev_f, prev_t in by_seat_date.get(key, []):
            if prev_f < t_seq and prev_t > f_seq:
                conflicts += 1
        by_seat_date.setdefault(key, []).append((f_seq, t_seq))

    return len(rows), conflicts


@events.test_stop.add_listener
def on_test_stop(environment, **kwargs):
    db_path = os.getenv("RAILWAY_DB_PATH")
    if db_path and os.path.exists(db_path):
        total_allocs, conflicts = check_no_overlapping_seat_allocations(db_path)
        print(
            f"[Integrity Check] Active seat allocations={total_allocs}, "
            f"overlapping double-bookings={conflicts}"
        )
        if conflicts > 0:
            environment.process_exit_code = 1
