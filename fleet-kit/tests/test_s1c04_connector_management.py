"""Stage 1 item 4 - Connector management (read surface).

The generic registry write routes (manual register / enable /
disable) are removed; rows are seeded directly and only the
audit-S3 read surface (list/detail) remains.
"""
import json

import pytest
from conftest import admit_agent
from fastapi.testclient import TestClient

from app import config
from app import storage as db
from app.identity.keyhash import hash_key, hash_key_map
from app.main import app


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    tmp = tmp_path / "fleet.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp}")
    config.DATABASE_PATH = str(tmp)
    db.init_db()
    monkeypatch.setenv(
        "AI_FLEET_TENANT_API_KEYS",
        json.dumps(hash_key_map({"key-a": "tenant-a", "key-b": "tenant-b"})),
    )
    monkeypatch.setenv(
        "AI_FLEET_AGENT_API_KEYS",
        json.dumps(hash_key_map({"agent-key-a": {"agent_id": "agent-a", "tenant_id": "tenant-a"}})),
    )
    monkeypatch.setenv(
        "AI_FLEET_OPERATOR_API_KEY",
        hash_key("operator-key"),
    )
    yield


@pytest.fixture
def client():
    return TestClient(app)


def _tenant_headers(key="key-a"):
    return {"X-API-Key": key}


def _agent_headers(key="agent-key-a"):
    return {"X-API-Key": key}


def _connector_payload(connector_id="conn-1", **overrides):
    payload = {
        "connector_id": connector_id,
        "vendor": "acme",
        "api_type": "REST",
        "protocol_version": "v1",
        "sdk_version": "1.2.3",
        "connector_version": "0.1.0",
        "auth_method": "api_key",
        "endpoint": "https://api.acme.example/v1",
        "test_evidence": "smoke test passed",
        "known_limits": "rate limit 100/min",
    }
    payload.update(overrides)
    return payload


def _seed(connector_id="conn-1", tenant_id="tenant-a", **overrides):
    payload = _connector_payload(connector_id, **overrides)
    db.insert_connector(
        payload["connector_id"], tenant_id, payload["vendor"],
        payload["api_type"], payload["protocol_version"],
        payload["sdk_version"], payload["connector_version"],
        payload["auth_method"], payload["endpoint"],
        payload["test_evidence"], payload["known_limits"],
        "Pending", "2026-01-01T00:00:00Z")
    return db.get_connector(connector_id, tenant_id=tenant_id)


def _register_and_approve_agent(client):
    resp = client.post(
        "/agents",
        json={"agent_id": "agent-a", "name": "Agent A", "endpoint": "https://agent-a.example"},
        headers=_tenant_headers(),
    )
    assert resp.status_code == 200, resp.text
    admit_agent(client, "key-a", "agent-a")


def test_get_seeded_connector(client):
    data = _seed()
    resp = client.get("/connectors/conn-1", headers=_tenant_headers())
    assert resp.status_code == 200, resp.text
    assert resp.json() == data
    assert resp.json()["status"] == "Pending"


def test_generic_registry_write_routes_removed(client):
    _seed()
    resp = client.post("/connectors", json=_connector_payload("conn-2"),
                       headers=_tenant_headers())
    assert resp.status_code == 405, resp.text
    for action in ("enable", "disable"):
        resp = client.post(f"/connectors/conn-1/{action}",
                           headers=_tenant_headers())
        assert resp.status_code == 404, resp.text


def test_unknown_connector_is_404(client):
    resp = client.get("/connectors/nope", headers=_tenant_headers())
    assert resp.status_code == 404, resp.text


def test_cross_tenant_isolation(client):
    _seed()

    resp = client.get("/connectors/conn-1", headers=_tenant_headers("key-b"))
    assert resp.status_code == 404, resp.text

    resp = client.get("/connectors", headers=_tenant_headers("key-b"))
    assert resp.status_code == 200, resp.text
    assert [c["connector_id"] for c in resp.json()] == []


def test_agent_key_can_read(client):
    _seed()
    _register_and_approve_agent(client)

    resp = client.get("/connectors", headers=_agent_headers())
    assert resp.status_code == 200, resp.text
    assert [c["connector_id"] for c in resp.json()] == ["conn-1"]


def test_unauthenticated_rejected(client):
    resp = client.get("/connectors")
    assert resp.status_code == 401, resp.text


def test_list_order_and_shape(client):
    _seed("conn-1")
    _seed("conn-2")

    resp = client.get("/connectors", headers=_tenant_headers())
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert [c["connector_id"] for c in data] == ["conn-1", "conn-2"]
    expected_keys = {
        "connector_id",
        "tenant_id",
        "vendor",
        "api_type",
        "protocol_version",
        "sdk_version",
        "connector_version",
        "auth_method",
        "endpoint",
        "test_evidence",
        "known_limits",
        "status",
        "created_at",
    }
    for item in data:
        assert expected_keys.issubset(item.keys())
        assert item["tenant_id"] == "tenant-a"
        assert item["status"] == "Pending"
