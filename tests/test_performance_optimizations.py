"""Regression tests for performance fixes; add to project's tests/ folder."""

import sqlite3
import threading

import httpx
import pytest
from fastapi.testclient import TestClient

from messaging import publisher
from services.equipment_service import database as equipment_db
from services.equipment_service import main as equipment_api
from services.loan_service import database as loan_db
from services.loan_service import main as loan_api


@pytest.fixture
def isolated_services(tmp_path, monkeypatch):
    monkeypatch.setattr(loan_db, "DB_PATH", tmp_path / "loans_test.db")
    monkeypatch.setattr(equipment_db, "DB_PATH", tmp_path / "equipment_test.db")
    monkeypatch.setattr(equipment_api, "publish_event", lambda *args: None)
    monkeypatch.setattr(
        loan_api,
        "get_equipment",
        lambda eid: {"id": eid, "name": "Test", "description": ""} if eid == 1 else None,
    )
    with TestClient(equipment_api.app) as equipment, TestClient(loan_api.app) as loan:
        yield equipment, loan


def _loan(client, start, end):
    return client.post(
        "/loans", json={"equipment_id": 1, "start_date": start, "end_date": end}
    )


def test_wal_enabled_and_indexes_exist(isolated_services):
    for path, index in (
        (loan_db.DB_PATH, "idx_loans_availability"),
        (equipment_db.DB_PATH, "idx_equipment_active"),
    ):
        with sqlite3.connect(path) as conn:
            assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
            names = {r[1] for r in conn.execute("PRAGMA index_list(" + ("loans" if "loans" in str(path) else "equipment") + ")")}
            assert index in names


def test_network_call_is_outside_sqlite_write_transaction(isolated_services, monkeypatch):
    _, loan = isolated_services
    db_path = loan_db.DB_PATH

    def equipment_check(eid):
        # If create_loan has already executed BEGIN IMMEDIATE this would fail
        # immediately with 'database is locked'.
        with sqlite3.connect(db_path, timeout=0) as other:
            other.execute("BEGIN IMMEDIATE")
            other.rollback()
        return {"id": eid, "name": "Test", "description": ""}

    monkeypatch.setattr(loan_api, "get_equipment", equipment_check)
    assert _loan(loan, "2027-01-01", "2027-01-02").status_code == 201


def test_loan_overlap_and_deletion_guard_still_enforced(isolated_services):
    _, loan = isolated_services
    assert _loan(loan, "2027-01-01", "2027-01-04").status_code == 201
    assert _loan(loan, "2027-01-04", "2027-01-05").status_code == 409
    with loan_db.db() as conn:
        conn.execute(
            "INSERT INTO equipment_deletion_guards(equipment_id,status) VALUES (?,?)",
            (1, "pending"),
        )
    assert _loan(loan, "2027-01-06", "2027-01-07").status_code == 409


def test_equipment_list_pagination_does_not_change_default(isolated_services):
    equipment, _ = isolated_services
    for n in range(4):
        assert equipment.post(
            "/equipment", json={"name": f"Item {n}", "description": ""}
        ).status_code == 201
    assert len(equipment.get("/equipment").json()) == 4
    assert [r["name"] for r in equipment.get("/equipment?limit=2&offset=1").json()] == [
        "Item 1", "Item 2"
    ]
    assert equipment.get("/equipment?limit=0").status_code == 422


def test_loan_list_pagination_does_not_change_default(isolated_services):
    _, loan = isolated_services
    for start, end in [
        ("2027-01-01", "2027-01-02"),
        ("2027-01-03", "2027-01-04"),
        ("2027-01-05", "2027-01-06"),
    ]:
        assert _loan(loan, start, end).status_code == 201
    assert len(loan.get("/loans").json()) == 3
    assert [r["id"] for r in loan.get("/loans?limit=2&offset=1").json()] == [2, 3]
    assert loan.get("/loans?offset=-1").status_code == 422


def test_equipment_unavailable_is_still_503(isolated_services, monkeypatch):
    _, loan = isolated_services

    def unavailable(eid):
        raise httpx.ConnectError("No connection")

    monkeypatch.setattr(loan_api, "get_equipment", unavailable)
    assert _loan(loan, "2027-01-01", "2027-01-02").status_code == 503


def test_rabbitmq_connection_is_reused_per_thread(monkeypatch):
    connections = []

    class FakeChannel:
        is_open = True

        def __init__(self):
            self.published = []

        def exchange_declare(self, **kwargs):
            assert kwargs["exchange"] == "equipment.events"

        def confirm_delivery(self):
            pass

        def basic_publish(self, **kwargs):
            self.published.append(kwargs)

    class FakeConnection:
        is_open = True

        def __init__(self, _):
            self._channel = FakeChannel()
            connections.append(self)

        def channel(self):
            return self._channel

        def close(self):
            self.is_open = False

    monkeypatch.setattr(publisher, "_STATE", threading.local())
    monkeypatch.setattr(publisher.pika, "BlockingConnection", FakeConnection)
    event = {"id": 4, "name": "Test", "description": ""}
    publisher.publish_event("equipment.created", event)
    publisher.publish_event("equipment.updated", event)
    assert len(connections) == 1
    assert len(connections[0]._channel.published) == 2
