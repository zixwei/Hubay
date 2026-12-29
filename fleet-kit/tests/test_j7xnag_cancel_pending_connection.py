"""#j7xnag: cancel a connecting / pending-approval member end to end.

Pending profile + unused connect code + pending agent.admit approval:
owner cancel invalidates code and approval in one transaction, resets
the retained profile to Unconnected, and a fresh owner-issued code can
reconnect. Active/Suspended members are refused untouched (cancel is
not a back-door disconnect/delete).
"""
import json

import pytest
from fastapi.testclient import TestClient

from app.identity.keyhash import hash_key, hash_key_map
from app.main import app

TENANT = {"X-API-Key": "key-a"}
TENANT_B = {"X-API-Key": "key-b"}


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    db_path = tmp_path / "j7xnag.db"
    monkeypatch.setenv("AI_FLEET_DB", f"sqlite:///{db_path}")
    monkeypatch.setenv(
        "AI_FLEET_TENANT_API_KEYS",
        json.dumps(hash_key_map({"key-a": "tenant-a", "key-b": "tenant-b"})),
    )
    monkeypatch.setenv("AI_FLEET_OPERATOR_API_KEY", hash_key("operator-key"))
    import app.config as config

    config.DATABASE_PATH = str(db_path)
    from app import storage as db

    db.init_db()
    yield


@pytest.fixture
def client():
    return TestClient(app)


def _register_pending(client, agent_id="deepseek-harness"):
    resp = client.post("/agents", headers=TENANT, json={
        "agent_id": agent_id,
        "name": "DeepSeek Harness",
        "endpoint": "https://example.invalid/deepseek-harness",
        "capabilities": ["execute"],
    })
    assert resp.status_code in (200, 201), resp.text
    assert resp.json()["status"] == "Pending"
    return resp.json()


def _issue(client, agent_id):
    resp = client.post("/connect-codes", headers=TENANT, json={
        "agent_id": agent_id, "name": agent_id, "vendor": "DeepSeek"})
    assert resp.status_code == 200, resp.text
    return resp.json()["code"]


def _agent(client, agent_id, headers=TENANT):
    rows = client.get("/agents", headers=headers).json()
    return next(a for a in rows if a["agent_id"] == agent_id)


def test_cancel_pending_invalidates_code_and_approval_then_reconnects(client):
    _register_pending(client)
    # Legacy unused code row (minted before the 2026-12-29 mint-time
    # Pending gate): seed directly, the API now refuses to mint for
    # a Pending member.
    from datetime import datetime, timedelta, timezone
    from app import storage as _db
    _now = datetime.now(timezone.utc)
    old_code = "legacy-pending-code"
    _db.create_connect_code(
        hash_key(old_code), "tenant-a", "deepseek-harness",
        "deepseek-harness", "DeepSeek", [],
        (_now + timedelta(minutes=60)).isoformat(), _now.isoformat())

    pending = client.post("/approvals", headers=TENANT, json={
        "operation": "agent.admit", "target": "deepseek-harness",
        "reason": "connecting"})
    assert pending.status_code == 200, pending.text
    pending_id = pending.json()["approval_id"]

    # A granted-but-unused admission confirmation is residue too: seed
    # one directly (the API dedupes identical pending requests).
    from app import storage as db
    db.insert_approval(
        "granted-admit-1", "tenant-a", "agent.admit",
        "deepseek-harness", "tenant-a", "seed", "granted",
        "2026-12-28T00:00:00+00:00")

    resp = client.post(
        "/agents/deepseek-harness/connect/cancel",
        headers=TENANT, json={})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "Unconnected"
    assert body["connection_cancelled"] is True
    assert body["previous_status"] == "Pending"
    assert body["revoked_codes"] == 1
    assert body["denied_approvals"] == 1
    assert body["consumed_confirmations"] == 1
    assert body["presence"] == "offline"
    assert body["disconnected_at"]

    # Pending record invalidated, granted confirmation consumed.
    approvals = {
        a["approval_id"]: a
        for a in client.get("/approvals", headers=TENANT).json()
    }
    assert approvals[pending_id]["status"] == "denied"
    assert approvals["granted-admit-1"]["used"] in (1, True)

    # Old code rejected indistinguishably from a bogus code.
    rejected = client.post("/connect/redeem", json={"code": old_code})
    bogus = client.post("/connect/redeem", json={"code": "not-a-real-code"})
    assert rejected.status_code == bogus.status_code == 401
    assert rejected.json()["detail"] == bogus.json()["detail"]
    assert _agent(client, "deepseek-harness")["status"] == "Unconnected"

    # Idempotent repeat still succeeds and changes no counts.
    again = client.post(
        "/agents/deepseek-harness/connect/cancel",
        headers=TENANT, json={})
    assert again.status_code == 200, again.text
    assert again.json()["status"] == "Unconnected"
    assert again.json()["revoked_codes"] == 0
    assert again.json()["denied_approvals"] == 0

    # Fresh owner-issued code reconnects the retained profile.
    fresh_code = _issue(client, "deepseek-harness")
    redeemed = client.post("/connect/redeem", json={"code": fresh_code})
    assert redeemed.status_code == 200, redeemed.text
    assert redeemed.json()["status"] == "Active"
    headers = {"X-API-Key": redeemed.json()["agent_key"]}
    assert client.post(
        "/agents/deepseek-harness/heartbeat",
        headers=headers, json={}).status_code == 200
    row = _agent(client, "deepseek-harness")
    assert row["status"] == "Active"
    assert row["disconnected_at"] is None

    audit = client.get("/audit", headers=TENANT).json()
    entries = [e for e in audit if e["action"] == "agent.connect_cancel"]
    assert any(e["detail"]["revoked_codes"] == 1 for e in entries)


def test_cancel_refuses_active_and_suspended_untouched(client):
    code = _issue(client, "already-connected")
    connected = client.post("/connect/redeem", json={"code": code})
    assert connected.status_code == 200, connected.text
    key_headers = {"X-API-Key": connected.json()["agent_key"]}
    pending_code = _issue(client, "already-connected")

    resp = client.post(
        "/agents/already-connected/connect/cancel",
        headers=TENANT, json={})
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"] == "agent_not_connecting"
    assert _agent(client, "already-connected")["status"] == "Active"
    assert client.post(
        "/agents/already-connected/heartbeat",
        headers=key_headers, json={}).status_code == 200
    # The pre-issued reconnect code was not revoked either.
    rotated = client.post("/connect/redeem", json={"code": pending_code})
    assert rotated.status_code == 200, rotated.text

    assert client.post(
        "/agents/already-connected/suspend",
        headers=TENANT, json={}).status_code == 200
    resp = client.post(
        "/agents/already-connected/connect/cancel",
        headers=TENANT, json={})
    assert resp.status_code == 409, resp.text
    assert _agent(client, "already-connected")["status"] == "Suspended"


def test_cancel_requires_tenant_owner_and_known_agent(client):
    _register_pending(client, "pending-one")
    assert client.post(
        "/agents/pending-one/connect/cancel", json={}).status_code == 401
    # Another tenant cannot cancel (and cannot see) this profile.
    assert client.post(
        "/agents/pending-one/connect/cancel",
        headers=TENANT_B, json={}).status_code == 404
    assert client.post(
        "/agents/nope/connect/cancel",
        headers=TENANT, json={}).status_code == 404
    assert _agent(client, "pending-one")["status"] == "Pending"
