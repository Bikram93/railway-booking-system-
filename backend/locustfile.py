import random
from datetime import date, timedelta
from locust import HttpUser, task, between

ROUTES = [
    ("SBC", "NDLS"),
    ("MAS", "SBC"),
    ("CSMT", "NDLS"),
    ("SC", "NDLS"),
    ("MAS", "HWH"),
]

CLASSES = ["SL", "3A", "2A"]

class RailwayBookingUser(HttpUser):
    wait_time = between(0.5, 2.0)

    def on_start(self):
        """Authenticate each simulated user and attach JWT Bearer token."""
        res = self.client.post(
            "/api/auth/login",
            json={"email": "rahul@rail.in", "password": "user123"},
            name="/api/auth/login",
        )
        if res.status_code == 200:
            token = res.json()["access_token"]
            self.headers = {"Authorization": f"Bearer {token}"}
        else:
            self.headers = {}
        self.booked_pnrs = []

    @task(4)
    def search_trains(self):
        """High-frequency train search & live availability check."""
        src, dst = random.choice(ROUTES)
        travel_date = (date.today() + timedelta(days=random.randint(1, 25))).isoformat()
        self.client.get(
            "/api/trains/search",
            params={"source": src, "destination": dst, "travel_date": travel_date},
            name="/api/trains/search",
        )

    @task(2)
    def lock_and_book_ticket(self):
        """End-to-end atomic seat lock + payment confirmation under concurrency."""
        src, dst = random.choice(ROUTES)
        travel_date = (date.today() + timedelta(days=random.randint(1, 15))).isoformat()

        search_res = self.client.get(
            "/api/trains/search",
            params={"source": src, "destination": dst, "travel_date": travel_date},
            name="/api/trains/search",
        )
        if search_res.status_code != 200 or not search_res.json():
            return

        train = random.choice(search_res.json())
        coach_class = random.choice(CLASSES)

        # Step 1: Lock seat atomically
        with self.client.post(
            "/api/bookings/lock",
            headers=self.headers,
            json={
                "train_id": train["train_id"],
                "travel_date": travel_date,
                "source_code": src,
                "dest_code": dst,
                "coach_class": coach_class,
                "passengers": [
                    {
                        "name": f"LoadPax {random.randint(1000, 9999)}",
                        "age": random.randint(18, 65),
                        "gender": random.choice(["M", "F"]),
                        "berth_preference": random.choice(["LB", "MB", "UB", "SL"]),
                    }
                ],
            },
            name="/api/bookings/lock",
            catch_response=True,
        ) as lock_res:
            if lock_res.status_code == 200:
                pnr = lock_res.json()["pnr"]
                lock_res.success()
            elif lock_res.status_code == 409:
                # Train/class quota legitimately full (REGRET)
                lock_res.success()
                return
            else:
                lock_res.failure(f"Lock failed ({lock_res.status_code}): {lock_res.text}")
                return

        # Step 2: Finalize payment callback
        pay_res = self.client.post(
            f"/api/bookings/{pnr}/payment-callback",
            headers=self.headers,
            json={
                "payment_method": "UPI",
                "transaction_ref": f"LOCUST{random.randint(100000, 999999)}",
            },
            name="/api/bookings/[pnr]/payment-callback",
        )
        if pay_res.status_code == 200:
            self.booked_pnrs.append(pnr)

    @task(2)
    def check_pnr_status(self):
        """Public PNR status enquiry lookup."""
        if not self.booked_pnrs:
            return
        pnr = random.choice(self.booked_pnrs)
        self.client.get(
            f"/api/bookings/pnr/{pnr}",
            name="/api/bookings/pnr/[pnr]",
        )
