"""PR #51 P2-1: connector.* / budget.* outbox events.

Same contract as the #yrqyzz hooks (tests/test_yrqyzz_events_stream.py):
the outbox row is written in the same SQLite transaction as the business
write, under the resource owner's tenant, with a dense per-tenant
tenant_seq; no-op transitions write nothing; existing endpoints and
existing event payloads are unchanged.
"""
import json

import pytest
from fastapi.testclient import TestClient

from app import config
from app import storage as db
from app.identity.keyhash import hash_key, hash_key_map
from app.main import app

KEY_A = "pr51-key-a"
KEY_B = "pr51-key-b"
OPERATOR_KEY = "pr51-operator-key"


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    config.DATABASE_PATH = str(tmp_path / "fleet.db")
    db.init_db()
    monkeypatch.setenv(
        "AI_FLEET_TENANT_API_KEYS",
        json.dumps(hash_key_map({KEY_A: "tenant-a", KEY_B: "tenant-b"})),
    )
    monkeypatch.setenv("AI_FLEET_AGENT_API_KEYS", json.dumps({}))
    monkeypatch.setenv("AI_FLEET_OPERATOR_API_KEY", hash_key(OPERATOR_KEY))
    yield


@pytest.fixture
def client():
    return TestClient(app)


def _connector(connector_id="conn-1"):
    return {
        "connector_id": connector_id,
        "vendor": "acme",
        "api_type": "REST",
        "protocol_version": "v1",
        "sdk_version": "1.0.0",
        "connector_version": "0.1.0",
        "auth_method": "api_key",
        "endpoint": "https://api.acme.example/v1",
    }


def _rows(tenant_id, prefix):
    return [
        r for r in db.list_hub_events_after(0, tenant_id=tenant_id)
        if r["event_type"].startswith(prefix)
    ]


def _seed_connector(tenant_id="tenant-a"):
    body = _connector()
    db.insert_connector(
        body["connector_id"], tenant_id, body["vendor"], body["api_type"],
        body["protocol_version"], body["sdk_version"],
        body["connector_version"], body["auth_method"], body["endpoint"],
        "", "", "Pending", "2026-01-01T00:00:00Z")


def test_connector_register_enable_disable_emit_events(client):
    _seed_connector()
    db.set_connector_status("conn-1", "Active", tenant_id="tenant-a")
    db.set_connector_status("conn-1", "Disabled", tenant_id="tenant-a")
    rows = _rows("tenant-a", "connector.")
    assert [r["event_type"] for r in rows] == [
        "connector.registered",
        "connector.status.changed",
        "connector.status.changed",
    ]
    payloads = [json.loads(r["envelope_json"])["payload"] for r in rows]
    assert payloads[1] == {"connector_id": "conn-1", "from": "Pending", "to": "Active"}
    assert payloads[2] == {"connector_id": "conn-1", "from": "Active", "to": "Disabled"}
    assert all(r["task_id"] == "conn-1" for r in rows)
    # Dense per-tenant cursor, as for every other outbox row.
    assert [r["tenant_seq"] for r in rows] == [1, 2, 3]


def test_connector_events_are_tenant_isolated(client):
    _seed_connector()
    # tenant-b cannot see tenant-a's connector, and gets no rows.
    assert client.get("/connectors/conn-1", headers={"X-API-Key": KEY_B}).status_code == 404
    assert _rows("tenant-b", "") == []
    body = client.get("/events", headers={"X-API-Key": KEY_B}).json()
    assert body["events"] == []


def test_connector_noop_status_writes_no_event(client):
    _seed_connector()
    db.set_connector_status("conn-1", "Active", tenant_id="tenant-a")
    db.set_connector_status("conn-1", "Active", tenant_id="tenant-a")
    assert len(_rows("tenant-a", "connector.status.changed")) == 1






def test_existing_connector_responses_unchanged(client):
    h = {"X-API-Key": KEY_A}
    _seed_connector()
    created = client.get("/connectors/conn-1", headers=h).json()
    assert created["connector_id"] == "conn-1" and created["status"] == "Pending"
