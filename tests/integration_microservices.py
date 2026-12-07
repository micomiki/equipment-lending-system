"""Live integration tests for the Docker Compose Equipment Lending System.

Run explicitly (NOT as part of the default `pytest -q` discovery):
    python -m pytest -q tests/integration_microservices.py

CAUTION: Creates one equipment record per run, because equipment deletion is disabled.
Run against a disposable test stack/database, not production data.
"""

import json
import os
import subprocess
import time
from datetime import date, timedelta
from uuid import uuid4

import httpx

GATEWAY = os.environ.get("GATEWAY_URL", "http://localhost:8080")


def _tables(service: str, db_path: str) -> set[str]:
    """Inspect a service's own SQLite database inside its container."""
    code = (
        "import json,sqlite3; "
        f"conn=sqlite3.connect({db_path!r}); "
        "print(json.dumps([row[0] for row in "
        "conn.execute(\"SELECT name FROM sqlite_master WHERE type='table'\")]))"
    )
    result = subprocess.run(
        ["docker", "compose", "exec", "-T", service, "python", "-c", code],
        text=True,
        capture_output=True,
        check=True,
        timeout=30,
    )
    return set(json.loads(result.stdout.strip()))


def _cached_equipment(equipment_id: int) -> dict | None:
    code = (
        "import json,sqlite3; "
        "conn=sqlite3.connect('/data/loans.db'); "
        "conn.row_factory=sqlite3.Row; "
        f"row=conn.execute('SELECT * FROM equipment_cache WHERE equipment_id=?',({equipment_id},)).fetchone(); "
        "print(json.dumps(dict(row) if row else None))"
    )
    result = subprocess.run(
        ["docker", "compose", "exec", "-T", "loan", "python", "-c", code],
        text=True,
        capture_output=True,
        check=True,
        timeout=30,
    )
    return json.loads(result.stdout.strip())


def test_gateway_reaches_both_services():
    with httpx.Client(timeout=10) as client:
        for path in ("/equipment", "/loans"):
            response = client.get(GATEWAY + path)
            assert response.status_code == 200, response.text
            assert isinstance(response.json(), list)


def test_databases_are_separate():
    equipment_tables = _tables("equipment", "/data/equipment.db")
    loan_tables = _tables("loan", "/data/loans.db")
    assert "equipment" in equipment_tables
    assert "loans" not in equipment_tables
    assert "loans" in loan_tables
    assert "equipment_cache" in loan_tables
    assert "equipment" not in loan_tables


def test_equipment_event_and_loan_workflow():
    # Creates an equipment record; deletion is intentionally disabled in this project.
    unique_name = f"Integration-check-{uuid4().hex[:12]}"
    with httpx.Client(timeout=15) as client:
        created_response = client.post(
            GATEWAY + "/equipment",
            json={"name": unique_name, "description": "automated live integration test"},
        )
        assert created_response.status_code == 201, created_response.text
        equipment = created_response.json()
        equipment_id = equipment["id"]

        # RabbitMQ delivery is asynchronous. Poll the Loan Service's local cache.
        deadline = time.monotonic() + 15
        cached = None
        while time.monotonic() < deadline:
            cached = _cached_equipment(equipment_id)
            if cached is not None and cached["name"] == unique_name:
                break
            time.sleep(0.5)
        assert cached is not None, f"No RabbitMQ cache record for equipment {equipment_id}"
        assert cached["name"] == unique_name

        # A newly created equipment item avoids overlap with existing loans.
        start = date.today() + timedelta(days=30)
        end = start + timedelta(days=2)
        loan_response = client.post(
            GATEWAY + "/loans",
            json={
                "equipment_id": equipment_id,
                "start_date": start.isoformat(),
                "end_date": end.isoformat(),
            },
        )
        assert loan_response.status_code == 201, loan_response.text
        loan = loan_response.json()
        assert loan["equipment_id"] == equipment_id
        assert loan["start_date"] == start.isoformat()
        assert loan["end_date"] == end.isoformat()

        fetched_response = client.get(GATEWAY + f"/loans/{loan['id']}")
        assert fetched_response.status_code == 200, fetched_response.text
        assert fetched_response.json()["equipment_id"] == equipment_id

        # Cancel the test loan to avoid leaving an active reservation.
        cancel_response = client.post(GATEWAY + f"/loans/{loan['id']}/cancel")
        assert cancel_response.status_code == 200, cancel_response.text
