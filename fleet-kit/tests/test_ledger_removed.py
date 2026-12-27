"""Ledger removal: budget/cost tables dropped, routes gone.

Owner-confirmed deletion (PR #464 follow-up): init_db drops the
five ledger tables on stock DBs and never recreates them; the
/budgets, /costs and /quota routes no longer exist; dispatch is
not gated by budget/quota any more.
"""
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from conftest import admit_agent

import pytest
from fastapi.testclient import TestClient

from app.identity.keyhash import hash_key_map

TENANT_KEYS = {"key-a": "tenant-a"}
ADMIN = {"X-API-Key": "key-a"}
LEDGER_TABLES = ("budgets", "metering_records", "budget_events",
                 "cost_ledger", "agent_cost_profiles")


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    db_path = tmp_path / "ledger.db"
    # Stock DB with the old ledger tables present.
    conn = sqlite3.connect(str(db_path))
    for table in LEDGER_TABLES:
        conn.execute(f"CREATE TABLE {table} (id TEXT)")
        conn.execute(f"INSERT INTO {table} VALUES ('x')")
    conn.commit()
    conn.close()
    monkeypatch.setenv("AI_FLEET_DB", f"sqlite:///{db_path}")
    monkeypatch.setenv("AI_FLEET_TENANT_API_KEYS",
                       json.dumps(hash_key_map(TENANT_KEYS)))
    import app.config as config

    config.DATABASE_PATH = str(db_path)
    from app import storage as db

    db.init_db()
    yield db_path


def test_ledger_tables_dropped(fresh_db):
    conn = sqlite3.connect(str(fresh_db))
    names = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    conn.close()
    for table in LEDGER_TABLES:
        assert table not in names
    # Core infra tables stay.
    assert "audit_log" in names
    assert "task_ledger" in names


def test_ledger_routes_gone_and_dispatch_ungated():
    from app.main import app

    client = TestClient(app)
    for method, path in (("GET", "/budgets/tenant-a"),
                         ("PUT", "/budgets/tenant-a/limit"),
                         ("POST", "/budgets/tenant-a/cost"),
                         ("GET", "/budgets/tenant-a/events"),
                         ("GET", "/costs"), ("POST", "/costs"),
                         ("GET", "/costs/summary"), ("GET", "/quota")):
        r = client.request(method, path, headers=ADMIN, json={})
        assert r.status_code == 404, (method, path, r.status_code)
    r = client.post("/agents", json={"agent_id": "worker-a",
                                     "name": "w",
                                     "endpoint": "http://w"},
                    headers=ADMIN)
    assert r.status_code == 200, r.text
    admit_agent(client, "key-a", "worker-a")
    r = client.post("/tasks", json={"agent_id": "worker-a",
                                    "title": "t",
                                    "task_class": "NON_ESSENTIAL"},
                    headers=ADMIN)
    assert r.status_code == 200, r.text
