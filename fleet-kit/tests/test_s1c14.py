import json
import sqlite3

import pytest
from conftest import admit_agent
from fastapi.testclient import TestClient

from app.main import app
import app.config as config
import app.storage as db
from app.identity.keyhash import hash_key, hash_key_map


def _tenant_headers():
    return {"X-API-Key": "key-a"}


def _tenant_b_headers():
    return {"X-API-Key": "key-b"}


def _agent_headers(agent):
    return {"X-API-Key": f"agent-key-{agent}"}


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/test.db")
    monkeypatch.setenv(
        "AI_FLEET_TENANT_API_KEYS",
        json.dumps(hash_key_map({"key-a": "tenant-a", "key-b": "tenant-b"})),
    )
    monkeypatch.setenv(
        "AI_FLEET_AGENT_API_KEYS",
        json.dumps(
            hash_key_map(
                {
                    "agent-key-orch": {"agent_id": "orch", "tenant_id": "tenant-a"},
                    "agent-key-worker-a": {"agent_id": "worker-a", "tenant_id": "tenant-a"},
                    "agent-key-helper": {"agent_id": "helper", "tenant_id": "tenant-a"},
                }
            )
        ),
    )
    config.DATABASE_PATH = str(tmp_path / "test.db")
    db.init_db()
    yield TestClient(app)


def _register_agent(client, agent_id):
    resp = client.post(
        "/agents",
        json={"agent_id": agent_id, "name": agent_id, "endpoint": "https://example.invalid/x"},
        headers=_tenant_headers(),
    )
    assert resp.status_code == 200
    admit_agent(client, "key-a", agent_id, account_ref=f"test-subscription-{agent_id}")


def _rows(db_path, **where):
    # Same pattern as tests/test_denial_flood.py: read the audit log
    # straight from the DB. GET /audit is tenant-scoped, so entries filed
    # under sys:unauthenticated are invisible there.
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute("SELECT * FROM audit_log ORDER BY seq").fetchall()]
    conn.close()
    for r in rows:
        r["detail"] = json.loads(r["detail"])
    return [r for r in rows if all(r.get(k) == v for k, v in where.items())]


def _audit_entries(client):
    resp = client.get("/audit", headers=_tenant_headers())
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    return data


def _denied_entries(client, status):
    return [
        entry
        for entry in _audit_entries(client)
        if entry.get("action") == "request.denied"
        and isinstance(entry.get("detail"), dict)
        and entry["detail"].get("status") == status
    ]




def test_audit_log_queryable(fresh_db):
    client = fresh_db
    _register_agent(client, "worker-a")

    entries = _audit_entries(client)
    assert entries

    resp = client.get("/audit/verify", headers=_tenant_headers())
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}


def test_denied_401_audited(fresh_db, tmp_path):
    client = fresh_db
    resp = client.get("/tasks", headers={"X-API-Key": "wrong-key"})
    assert resp.status_code == 401
    # Unauthenticated denials are filed under sys:unauthenticated, which
    # GET /audit (tenant-scoped) never shows: read the log directly.
    denied = _rows(tmp_path / "test.db", action="request.denied")
    assert any(
        row["detail"]["status"] == 401 and row["actor"] == "sys:unauthenticated"
        for row in denied
    )


def test_denied_403_audited(fresh_db):
    client = fresh_db
    # The agent key must be live (registered + approved) or the request
    # fails earlier with 401 "invalid agent credential".
    _register_agent(client, "worker-a")
    resp = client.post(
        "/agents",
        json={"agent_id": "other", "name": "other",
              "endpoint": "https://example.invalid/y"},
        headers=_agent_headers("worker-a"),
    )
    assert resp.status_code == 403
    assert _denied_entries(client, 403)


def test_denied_404_audited(fresh_db):
    client = fresh_db
    resp = client.get("/tasks/does-not-exist", headers=_tenant_headers())
    assert resp.status_code == 404
    assert _denied_entries(client, 404)


def test_denied_409_audited(fresh_db):
    client = fresh_db
    _register_agent(client, "worker-a")
    resp = client.post(
        "/agents",
        json={"agent_id": "worker-a", "name": "worker-a", "endpoint": "https://example.invalid/x"},
        headers=_tenant_headers(),
    )
    assert resp.status_code == 409
    assert _denied_entries(client, 409)


def test_denied_429_audited(fresh_db, tmp_path):
    client = fresh_db
    # Credential scope blocks after 5 consecutive failures of the same key
    # (AuthAttemptLimiter defaults: per_credential=5): requests 1-5 are 401,
    # the 6th is refused 429 with Retry-After before the key is checked.
    last = None
    for _ in range(10):
        last = client.get("/tasks", headers={"X-API-Key": "wrong-key"})
        if last.status_code == 429:
            break
    assert last is not None
    assert last.status_code == 429
    assert last.headers.get("Retry-After") is not None
    # The unauthenticated denial budget is 1 individual entry, so the 429
    # is suppressed into the denial summary: force-flush the window and
    # assert the summary records it.
    from app import main

    main._flush_denials(force=True)
    summaries = _rows(tmp_path / "test.db", action="request.denied.summary")
    assert any(
        row["detail"].get("statuses", {}).get("429", 0) >= 1 for row in summaries
    )










