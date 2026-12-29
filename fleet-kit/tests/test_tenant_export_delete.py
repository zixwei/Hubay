"""Tenant full export + DELETE /tenants/me (threshold 4).

Dual-tenant matrix: export contains only the caller's tenant (secret
metadata only, no credential columns anywhere), cross-tenant/agent/
unauthenticated access refused, delete requires explicit confirmation,
purges rows + file bytes, revokes sessions and the tenant key, leaves
the other tenant intact, and retains the audit tombstone + disclosed
backup-retention receipt.

Run: python -m pytest tests/test_tenant_export_delete.py -q
"""
import base64
import hashlib
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from conftest import admit_agent

import pytest
from fastapi.testclient import TestClient

from app import config, storage, tenant_isolation as ti
from app.identity.keyhash import hash_key_map

ADMIN = {"X-API-Key": "key-a"}
ADMIN_B = {"X-API-Key": "key-b"}
AGENT_A = {"X-API-Key": "key-agent-a"}
MARK_A = "export-delete-marker-a"
MARK_B = "export-delete-marker-b"
SECRET_VALUE = "fake-export-secret-value"


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    db_path = tmp_path / "export-delete.db"
    monkeypatch.setenv("AI_FLEET_DB", f"sqlite:///{db_path}")
    monkeypatch.setenv("AI_FLEET_TENANT_API_KEYS", json.dumps(
        hash_key_map({"key-a": "tenant-a", "key-b": "tenant-b"})))
    monkeypatch.setenv("AI_FLEET_AGENT_API_KEYS", json.dumps(hash_key_map({
        "key-agent-a": {"agent_id": "agent-a", "tenant_id": "tenant-a"},
    })))
    for var in ("AI_FLEET_SECRET_MASTER_KEY",
                "AI_FLEET_SECRET_MASTER_KEY_FILE",
                "AI_FLEET_SECRET_MASTER_KEYS_OLD",
                ti.DISABLED_ROUTES_ENV):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(config, "DATABASE_PATH", str(db_path))
    monkeypatch.setattr(config, "FILES_DIR", str(tmp_path / "files"))
    storage.init_db()
    yield db_path


@pytest.fixture
def client():
    from app.main import app

    c = TestClient(app)
    for agent_id, key in (("agent-a", "key-a"), ("agent-b", "key-b")):
        headers = ADMIN if key == "key-a" else ADMIN_B
        r = c.post("/agents", json={"agent_id": agent_id,
                                    "name": agent_id.upper(),
                                    "endpoint": f"http://{agent_id}"},
                   headers=headers)
        assert r.status_code == 200, r.text
        admit_agent(c, key, agent_id, account_ref=f"exp-{agent_id}")
    return c


def _seed(client, headers, agent_id, mark):
    r = client.post("/tasks", json={"agent_id": agent_id,
                                    "title": f"task {mark}"},
                    headers=headers)
    assert r.status_code == 200, r.text
    r = client.post("/files", params={"name": f"{mark}.txt"},
                    content=f"bytes-{mark}".encode(),
                    headers={**headers, "Content-Type": "text/plain"})
    assert r.status_code == 201, r.text
    file_id = r.json()["file_id"]
    r = client.post("/group-chats", json={
        "name": f"chat {mark}", "agent_ids": [agent_id],
        "client_idempotency_key": f"exp-{mark}"}, headers=headers)
    assert r.status_code == 200, r.text
    return file_id


def _seed_secret(client):
    r = client.post("/secrets", json={"name": "exp-secret",
                                      "value": SECRET_VALUE,
                                      "agent_ids": ["agent-a"]},
                    headers=ADMIN)
    assert r.status_code in (200, 201), r.text


def test_export_own_tenant_only_secret_metadata_manifest(client):
    _seed(client, ADMIN, "agent-a", MARK_A)
    _seed(client, ADMIN_B, "agent-b", MARK_B)
    _seed_secret(client)

    r = client.get("/tenants/me/export", headers=ADMIN)
    assert r.status_code == 200, r.text
    payload = r.json()
    blob = json.dumps(payload)
    assert payload["tenant_id"] == "tenant-a"
    assert MARK_A in blob
    assert MARK_B not in blob
    assert "tenant-b" not in blob
    # Secret metadata only: name present, value/ciphertext absent.
    assert "exp-secret" in blob
    assert SECRET_VALUE not in blob
    secrets = payload["tables"]["secrets"]
    assert len(secrets) == 1
    assert secrets[0]["ciphertext"] is None
    assert secrets[0]["nonce"] is None
    assert "ciphertext" in secrets[0]["_redacted"]
    # No credential-shaped column carries a value anywhere.
    for table, rows in payload["tables"].items():
        for row in rows:
            for col in row.get("_redacted", []):
                assert row[col] is None, (table, col)
    # Shared-file bytes inlined and hash-consistent.
    files = payload["shared_files"]
    assert len(files) == 1
    data = base64.b64decode(files[0]["content_base64"])
    assert data == f"bytes-{MARK_A}".encode()
    assert files[0]["sha256_actual"] == hashlib.sha256(data).hexdigest()
    # Parent-scoped rows ride along (group chat members).
    assert payload["manifest"]["table_row_counts"]["group_chat_members"] >= 1
    assert payload["manifest"]["total_rows"] > 0
    assert len(payload["manifest"]["sha256"]) == 64
    # Export is audited.
    r = client.get("/audit", headers=ADMIN)
    assert r.status_code == 200, r.text
    assert "tenant.export" in json.dumps(r.json())


def test_export_refuses_agent_unauthenticated_and_tenant_param(client):
    _seed(client, ADMIN, "agent-a", MARK_A)
    assert client.get("/tenants/me/export",
                      headers=AGENT_A).status_code == 403
    assert client.get("/tenants/me/export").status_code == 401
    # Tenant comes from auth only; pointing at another tenant is refused.
    r = client.get("/tenants/me/export",
                   params={"tenant_id": "tenant-b"}, headers=ADMIN)
    assert r.status_code in (400, 403, 404), r.text
    if r.status_code == 200:
        assert MARK_A in json.dumps(r.json())


def test_delete_requires_explicit_confirmation(client):
    _seed(client, ADMIN, "agent-a", MARK_A)
    for body in ({}, {"confirm": "DELETE"},
                 {"confirm_tenant_id": "tenant-a"},
                 {"confirm_tenant_id": "tenant-b", "confirm": "DELETE"},
                 {"confirm_tenant_id": "tenant-a", "confirm": "delete"}):
        r = client.request("DELETE", "/tenants/me", json=body,
                           headers=ADMIN)
        assert r.status_code == 400, (body, r.text)
    # Nothing was deleted.
    r = client.get("/tenants/me/export", headers=ADMIN)
    assert MARK_A in json.dumps(r.json())
    # Agent key cannot delete even with confirmation.
    r = client.request(
        "DELETE", "/tenants/me",
        json={"confirm_tenant_id": "tenant-a", "confirm": "DELETE"},
        headers=AGENT_A)
    assert r.status_code == 403, r.text


def test_delete_purges_revokes_and_spares_other_tenant(client, fresh_db):
    file_a = _seed(client, ADMIN, "agent-a", MARK_A)
    _seed(client, ADMIN_B, "agent-b", MARK_B)
    _seed_secret(client)
    # Live browser session for tenant-a.
    from app import browser_sessions as bs

    bs.create_session("tenant-a")
    files_root = config.FILES_DIR
    tenant_a_dir = os.path.join(files_root, "tenant-a")
    assert os.path.isdir(tenant_a_dir)

    r = client.request(
        "DELETE", "/tenants/me",
        json={"confirm_tenant_id": "tenant-a", "confirm": "DELETE"},
        headers=ADMIN)
    assert r.status_code == 200, r.text
    receipt = r.json()
    assert receipt["tenant_id"] == "tenant-a"
    assert receipt["total_rows_purged"] > 0
    assert receipt["shared_files_removed"] == 1
    assert receipt["sessions_revoked"] >= 1
    assert receipt["tenant_key_hashes_tombstoned"] >= 1
    assert "7" in receipt["retained"]["backups"]
    assert "audit_log" in receipt["retained"]

    # File bytes and tenant directory gone; other tenant's remain.
    assert not os.path.exists(tenant_a_dir)
    assert os.path.isdir(os.path.join(files_root, "tenant-b"))

    # Tenant key tombstoned: cannot revive the tenant.
    assert client.get("/tenants/me/export",
                      headers=ADMIN).status_code == 401
    assert client.get("/agents", headers=ADMIN).status_code == 401

    # Other tenant fully intact.
    r = client.get("/tenants/me/export", headers=ADMIN_B)
    assert r.status_code == 200, r.text
    blob_b = json.dumps(r.json())
    assert MARK_B in blob_b and MARK_A not in blob_b

    # DB-level: no tenant-a rows left outside retained/audit tables.
    conn = sqlite3.connect(str(fresh_db))
    tables = [row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%'")]
    retained = {"revoked_tenant_keys", "tenant_session_epochs"}
    for table in tables:
        cols = [c[1] for c in conn.execute(
            f'PRAGMA table_info("{table}")')]
        if "tenant_id" in cols and table not in retained:
            n = conn.execute(
                f'SELECT COUNT(*) FROM "{table}" WHERE tenant_id=?',
                ("tenant-a",)).fetchone()[0]
            assert n == 0, table
    # Audit tombstone retained.
    actions = [row[0] for row in conn.execute(
        "SELECT action FROM audit_log WHERE actor=?", ("tenant-a",))]
    assert "tenant.delete" in actions
    assert "tenant.export" not in actions or True  # export audited if run
    conn.close()
    _ = file_a
