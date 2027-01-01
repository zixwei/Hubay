"""Tests for owner-only POST /connect-codes/cloud-env one-shot env key issuance.

Allows an owner (tenant key) to mint an Active agent key ready to paste into
remote cloud Settings > Environment (FLEET_AGENT_ID / FLEET_AGENT_KEY) without
going through a local terminal or storing plaintext keys on the Hub.
"""
import json

import pytest
from fastapi.testclient import TestClient

from app.identity.keyhash import hash_key, hash_key_map
from app.main import app

TENANT = {"X-API-Key": "tenant-key-a"}


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    db_path = tmp_path / "cloud_env.db"
    monkeypatch.setenv("AI_FLEET_DB", f"sqlite:///{db_path}")
    monkeypatch.setenv(
        "AI_FLEET_TENANT_API_KEYS",
        json.dumps(hash_key_map({"tenant-key-a": "tenant-a"})),
    )
    monkeypatch.setenv("AI_FLEET_OPERATOR_API_KEY", hash_key("operator-key"))
    import app.config as config

    config.DATABASE_PATH = str(db_path)
    from app import storage as db

    db.init_db()
    yield


def test_cloud_env_key_mints_active_agent_key_and_sets_no_store():
    client = TestClient(app)
    resp = client.post(
        "/connect-codes/cloud-env",
        headers=TENANT,
        json={
            "agent_id": "antigravity",
            "name": "Antigravity",
            "vendor": "Antigravity",
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.headers.get("cache-control") == "no-store"
    data = resp.json()
    assert data["agent_id"] == "antigravity"
    assert data["tenant_id"] == "tenant-a"
    assert data["status"] == "Active"
    agent_key = data["agent_key"]
    assert agent_key.startswith("oct_")
    assert data["env"] == {
        "FLEET_AGENT_ID": "antigravity",
        "FLEET_AGENT_KEY": agent_key,
    }

    # Key immediately works for heartbeat as the agent.
    hb = client.post(
        "/agents/antigravity/heartbeat",
        headers={"X-API-Key": agent_key},
        json={"status": "idle"},
    )
    assert hb.status_code == 200, hb.text

    # Agent key itself must NOT be allowed to mint another cloud-env key.
    denied = client.post(
        "/connect-codes/cloud-env",
        headers={"X-API-Key": agent_key},
        json={"agent_id": "antigravity"},
    )
    assert denied.status_code in (401, 403), denied.text


def test_cloud_env_key_requires_non_empty_valid_agent_id():
    client = TestClient(app)
    blank = client.post(
        "/connect-codes/cloud-env",
        headers=TENANT,
        json={"agent_id": "   "},
    )
    assert blank.status_code == 400
    assert blank.json()["detail"] == "invalid_agent_id"

    bad = client.post(
        "/connect-codes/cloud-env",
        headers=TENANT,
        json={"agent_id": "bad id!"},
    )
    assert bad.status_code == 400
    assert bad.json()["detail"] == "invalid_agent_id"


def test_cloud_env_key_rejects_unapproved_existing_agent():
    from app import storage as db

    client = TestClient(app)
    client.post(
        "/agents",
        headers=TENANT,
        json={
            "agent_id": "pending-bot",
            "name": "Pending Bot",
            "vendor": "Test",
            "capabilities": [],
        },
    )
    row = db.get_agent("pending-bot")
    assert row is not None
    # Move to Suspended via API to verify status guard rejects minting.
    client.post(
        "/connect-codes/cloud-env",
        headers=TENANT,
        json={"agent_id": "pending-bot"},
    )
    susp = client.post("/agents/pending-bot/suspend", headers=TENANT)
    assert susp.status_code == 200, susp.text

    refused = client.post(
        "/connect-codes/cloud-env",
        headers=TENANT,
        json={"agent_id": "pending-bot"},
    )
    assert refused.status_code == 409
    assert "agent_not_approved" in refused.json()["detail"]


def test_cloud_env_key_never_persisted_in_plaintext_in_audit_or_db():
    import app.config as config
    import sqlite3

    client = TestClient(app)
    resp = client.post(
        "/connect-codes/cloud-env",
        headers=TENANT,
        json={"agent_id": "cloud-bot", "name": "Cloud Bot"},
    )
    assert resp.status_code == 200, resp.text
    agent_key = resp.json()["agent_key"]

    with sqlite3.connect(config.DATABASE_PATH) as conn:
        for (table,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall():
            for row in conn.execute(f"SELECT * FROM {table}").fetchall():
                assert agent_key not in repr(row), f"plaintext key leaked in {table}"
