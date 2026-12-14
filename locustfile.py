"""Locust workloads for the Equipment Lending System.

Use ReadOnlyUser to measure browsing without changing the database.
Use MixedWorkloadUser to measure browsing AND real equipment/loan creation.

The mixed workload writes persistent equipment and loan records. Run it only
against a development or disposable test environment, not production.
"""

from datetime import date, timedelta
from uuid import uuid4

from locust import HttpUser, between, task


class ReadOnlyUser(HttpUser):
    """Measure API browsing without creating any records."""

    wait_time = between(1, 3)

    @task(5)
    def list_equipment(self):
        self.client.get(
            "/equipment?limit=50&offset=0",
            name="GET /equipment (paginated)"
        )

    @task(3)
    def list_loans(self):
        self.client.get(
            "/loans?limit=50&offset=0",
            name="GET /loans (paginated)"
        )

    @task(1)
    def check_gateway(self):
        self.client.get("/health", name="GET /health")


class MixedWorkloadUser(HttpUser):
    """Simulate browsing plus equipment -> loan -> cancellation workflows."""

    wait_time = between(1, 3)

    @task(5)
    def list_equipment(self):
        self.client.get(
            "/equipment?limit=50&offset=0",
            name="GET /equipment (paginated)"
        )

    @task(3)
    def list_loans(self):
        self.client.get(
            "/loans?limit=50&offset=0",
            name="GET /loans (paginated)"
        )

    @task(2)
    def create_equipment_and_loan(self):
        # Unique equipment per workflow avoids artificial concurrent loan conflicts.
        equipment_name = f"Locust-{uuid4().hex[:16]}"

        with self.client.post(
            "/equipment",
            json={
                "name": equipment_name,
                "description": "Performance test equipment",
            },
            name="POST /equipment",
            catch_response=True,
        ) as response:
            if response.status_code != 201:
                response.failure(
                    f"Expected equipment HTTP 201; got {response.status_code}"
                )
                return
            try:
                equipment_id = int(response.json()["id"])
            except (ValueError, KeyError, TypeError):
                response.failure("Equipment response has no valid id")
                return

        # All newly created equipment IDs are distinct, so the dates can overlap
        # between different simulated users without creating booking conflicts.
        start = date.today() + timedelta(days=30)
        end = start + timedelta(days=2)

        with self.client.post(
            "/loans",
            json={
                "equipment_id": equipment_id,
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
            },
            name="POST /loans",
            catch_response=True,
        ) as response:
            if response.status_code != 201:
                response.failure(
                    f"Expected loan HTTP 201; got {response.status_code}"
                )
                return
            try:
                loan_id = int(response.json()["id"])
            except (ValueError, KeyError, TypeError):
                response.failure("Loan response has no valid id")
                return

        # Covers the cancellation endpoint while leaving a historical loan record.
        with self.client.post(
            f"/loans/{loan_id}/cancel",
            name="POST /loans/{id}/cancel",
            catch_response=True,
        ) as response:
            if response.status_code not in (200, 204):
                response.failure(
                    f"Expected cancellation HTTP 200/204; got {response.status_code}"
                )
