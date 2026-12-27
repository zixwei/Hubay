"""Audit S3 secret lifecycle: metadata/tags, enabled, per-member
temporary grants, version history/rollback, trash/restore/purge,
per-secret audit + last_accessed, rotation over history/trash.

The router under test (app/routers/audit_s3_secrets.py) is mounted
onto the real app here the way main.py will include it; existing
/secrets routes come from main unchanged. Fake values only.
"""
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.identity.keyhash import hash_key_map

TENANT = {"X-API-Key": "key-a"}
# Thin-client gate headers for gated sync writes (rotate).
CURRENT = {**TENANT, "X-Octopus-Client-Version": "0.1.102",
           "X-Octopus-Sync-Protocol": "2"}
TENANT_B = {"X-API-Key": "key-b"}
XUSE = {"X-API-Key": "key-xuse"}
MUSE = {"X-API-Key": "key-muse"}
FAKE = "fake-s3-secret-value-0123456789"
FAKE2 = "fake-s3-secret-value-v2-0123456789"
FAKE3 = "fake-s3-secret-value-v3-0123456789"

_router_mounted = False


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    db_path = tmp_path / "vault.db"
    monkeypatch.setenv("AI_FLEET_DB", f"sqlite:///{db_path}")
    monkeypatch.setenv(
        "AI_FLEET_TENANT_API_KEYS",
        json.dumps(hash_key_map({"key-a": "tenant-a", "key-b": "tenant-b"})),
    )
    monkeypatch.setenv(
        "AI_FLEET_AGENT_API_KEYS",
        json.dumps(hash_key_map({
            "key-xuse": {"agent_id": "xuse", "tenant_id": "tenant-a"},
            "key-muse": {"agent_id": "muse", "tenant_id": "tenant-a"},
        })),
    )
    for var in ("AI_FLEET_SECRET_MASTER_KEY",
                "AI_FLEET_SECRET_MASTER_KEY_FILE",
                "AI_FLEET_SECRET_MASTER_KEYS_OLD"):
        monkeypatch.delenv(var, raising=False)
    import app.config as config

    monkeypatch.setattr(config, "DATABASE_PATH", str(db_path))
    from app import storage as db

    db.init_db()
    yield db_path


@pytest.fixture
def client(fresh_db):
    global _router_mounted
    from conftest import admit_agent

    from app.main import app
    from app.routers import audit_s3_secrets

    if not _router_mounted:
        app.include_router(audit_s3_secrets.router)
        _router_mounted = True
    c = TestClient(app)
    for agent_id in ("xuse", "muse"):
        r = c.post("/agents", headers=TENANT, json={
            "agent_id": agent_id, "name": agent_id,
            "endpoint": f"http://{agent_id}"})
        assert r.status_code == 200, r.text
        admit_agent(c, "key-a", agent_id,
                    account_ref=f"test-subscription-{agent_id}")
    return c


def _put(client, name="demo-key", value=FAKE, agent_ids=("xuse",)):
    body = {"name": name, "value": value}
    if agent_ids is not None:
        body["agent_ids"] = list(agent_ids)
    r = client.post("/secrets", headers=TENANT, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _read(client, name="demo-key", headers=XUSE):
    return client.get(f"/agent/secrets/{name}", headers=headers)


def _iso(**delta):
    return (datetime.now(timezone.utc)
            + timedelta(**delta)).isoformat()


# 3. note / tags PATCH metadata ------------------------------------

def test_metadata_patch_note_tags(client):
    meta = _put(client)
    assert meta["note"] == "" and meta["tags"] == []
    assert meta["enabled"] is True and meta["version"] == 1

    r = client.patch("/secrets/demo-key/metadata", headers=TENANT,
                     json={"note": "groq prod", "tags": ["ai", " prod "]})
    assert r.status_code == 200, r.text
    assert r.json()["note"] == "groq prod"
    assert r.json()["tags"] == ["ai", "prod"]  # trimmed, deduped

    # Partial patch leaves the other field; null clears.
    r = client.patch("/secrets/demo-key/metadata", headers=TENANT,
                     json={"note": None})
    assert r.json()["note"] == "" and r.json()["tags"] == ["ai", "prod"]

    listed = client.get("/secrets", headers=TENANT).json()
    assert listed[0]["tags"] == ["ai", "prod"]

    for body in ({}, {"tags": "ai"}, {"tags": ["x" * 33]},
                 {"note": 123}, {"tags": [""]}):
        r = client.patch("/secrets/demo-key/metadata", headers=TENANT,
                         json=body)
        assert r.status_code == 400, (body, r.text)
        assert r.json()["detail"] == "invalid_metadata"
    r = client.patch("/secrets/nope/metadata", headers=TENANT,
                     json={"note": "x"})
    assert r.status_code == 404
    # Agent keys cannot manage metadata.
    assert client.patch("/secrets/demo-key/metadata", headers=XUSE,
                        json={"note": "x"}).status_code == 403


# 4. enabled disable / enable --------------------------------------

def test_enabled_disable_blocks_agent_read(client):
    _put(client)
    assert _read(client).status_code == 200

    r = client.patch("/secrets/demo-key/enabled", headers=TENANT,
                     json={"enabled": False})
    assert r.status_code == 200 and r.json()["enabled"] is False
    denied = _read(client)
    assert denied.status_code == 403
    assert denied.json() == {"detail": "secret_not_granted"}
    # Still listed for the agent, flagged disabled; owner sees it too.
    mine = client.get("/agent/secrets", headers=XUSE).json()
    assert mine[0]["enabled"] is False
    assert client.get("/secrets", headers=TENANT).json()[0][
        "enabled"] is False

    r = client.patch("/secrets/demo-key/enabled", headers=TENANT,
                     json={"enabled": True})
    assert r.json()["enabled"] is True
    assert _read(client).json()["value"] == FAKE

    for body in ({}, {"enabled": "yes"}, {"enabled": 0}):
        r = client.patch("/secrets/demo-key/enabled", headers=TENANT,
                         json=body)
        assert r.status_code == 400
        assert r.json()["detail"] == "invalid_enabled"


# 5. per-member temporary grant expires_at --------------------------

def test_temporary_grant_expiry(client):
    _put(client, agent_ids=())
    assert _read(client).status_code == 403

    # Temporary grant for one member only.
    r = client.put("/secrets/demo-key/grants/xuse", headers=TENANT,
                   json={"expires_at": _iso(hours=2)})
    assert r.status_code == 200, r.text
    grant = r.json()["grants"][0]
    assert grant["agent_id"] == "xuse" and grant["expired"] is False
    assert grant["expires_at"] is not None
    assert _read(client).status_code == 200
    assert _read(client, headers=MUSE).status_code == 403
    mine = client.get("/agent/secrets", headers=XUSE).json()
    assert mine[0]["grant_expires_at"] == grant["expires_at"]

    # Whole-set grants replace keeps the temp expiry (dialog save
    # must not silently make it permanent).
    r = client.put("/secrets/demo-key/grants", headers=TENANT,
                   json={"agent_ids": ["xuse", "muse"]})
    by_id = {g["agent_id"]: g for g in r.json()["grants"]}
    assert by_id["xuse"]["expires_at"] == grant["expires_at"]
    assert by_id["muse"]["expires_at"] is None

    # Retime into the past: lapsed, read refused, list hides it.
    r = client.put("/secrets/demo-key/grants/xuse", headers=TENANT,
                   json={"expires_at": _iso(hours=-1)})
    by_id = {g["agent_id"]: g for g in r.json()["grants"]}
    assert by_id["xuse"]["expired"] is True
    assert _read(client).status_code == 403
    assert client.get("/agent/secrets", headers=XUSE).json() == []
    # The other member's permanent grant is untouched.
    assert _read(client, headers=MUSE).status_code == 200

    # Null makes it permanent again; DELETE revokes one member.
    client.put("/secrets/demo-key/grants/xuse", headers=TENANT,
               json={"expires_at": None})
    assert _read(client).status_code == 200
    r = client.delete("/secrets/demo-key/grants/xuse", headers=TENANT)
    assert r.status_code == 200
    assert [g["agent_id"] for g in r.json()["grants"]] == ["muse"]
    assert _read(client).status_code == 403
    assert client.delete(
        "/secrets/demo-key/grants/xuse",
        headers=TENANT).status_code == 404

    # Validation: unknown agent / bad timestamp never echo input.
    r = client.put("/secrets/demo-key/grants/ghost", headers=TENANT,
                   json={"expires_at": None})
    assert r.status_code == 400 and r.json()["detail"] == "unknown_agent"
    r = client.put("/secrets/demo-key/grants/xuse", headers=TENANT,
                   json={"expires_at": "not-a-time"})
    assert r.status_code == 400
    assert r.json()["detail"] == "invalid_grant_expiry"


# 6. version history + rollback -------------------------------------

def test_version_history_and_rollback(client):
    _put(client)
    _put(client, value=FAKE2, agent_ids=None)
    meta = _put(client, value=FAKE3, agent_ids=None)
    assert meta["version"] == 3
    assert _read(client).json()["value"] == FAKE3

    r = client.get("/secrets/demo-key/versions", headers=TENANT)
    assert r.status_code == 200, r.text
    versions = r.json()["versions"]
    assert [v["version"] for v in versions] == [3, 2, 1]
    assert versions[0]["current"] is True
    assert all(v["current"] is False for v in versions[1:])
    for fake in (FAKE, FAKE2, FAKE3):
        assert fake not in r.text  # metadata only, never values

    # Rollback to v1: becomes a new current version, v3 archived.
    r = client.post("/secrets/demo-key/versions/1/rollback",
                    headers=TENANT)
    assert r.status_code == 200, r.text
    assert r.json()["version"] == 4
    assert _read(client).json()["value"] == FAKE
    versions = client.get(
        "/secrets/demo-key/versions", headers=TENANT).json()["versions"]
    assert [v["version"] for v in versions] == [4, 3, 2, 1]

    # Rollback to current is a no-op; missing version 404s.
    r = client.post("/secrets/demo-key/versions/4/rollback",
                    headers=TENANT)
    assert r.json()["version"] == 4
    assert client.post("/secrets/demo-key/versions/99/rollback",
                       headers=TENANT).status_code == 404
    assert client.get("/secrets/nope/versions",
                      headers=TENANT).status_code == 404


# 7. trash: soft delete / restore / purge ----------------------------

def test_trash_soft_delete_restore_purge(client):
    _put(client)
    # Purge cannot bypass the trash while active.
    r = client.delete("/secrets/demo-key/purge", headers=TENANT)
    assert r.status_code == 409
    assert r.json()["detail"] == "secret_not_in_trash"

    assert client.delete("/secrets/demo-key",
                         headers=TENANT).status_code == 200
    # Gone from normal paths, present in trash with grants kept.
    assert client.get("/secrets", headers=TENANT).json() == []
    assert _read(client).status_code == 403
    assert client.get("/secrets/demo-key",
                      headers=TENANT).status_code == 404
    assert client.delete("/secrets/demo-key",
                         headers=TENANT).status_code == 404
    trash = client.get("/secrets/trash/list", headers=TENANT).json()
    assert [s["name"] for s in trash["secrets"]] == ["demo-key"]
    assert trash["secrets"][0]["deleted_at"] is not None
    assert trash["secrets"][0]["agent_ids"] == ["xuse"]
    # Tenant B's trash is empty (isolation).
    assert client.get("/secrets/trash/list",
                      headers=TENANT_B).json() == {"secrets": []}

    # The trashed name stays occupied until restore/purge.
    r = client.post("/secrets", headers=TENANT,
                    json={"name": "demo-key", "value": FAKE2})
    # 409 once main.py maps the code when wiring the router;
    # until then main's vault map defaults it to 400.
    assert r.status_code in (400, 409)
    assert r.json()["detail"] == "secret_in_trash"

    # Restore brings value + grants back.
    r = client.post("/secrets/demo-key/restore", headers=TENANT)
    assert r.status_code == 200 and r.json()["deleted_at"] is None
    assert _read(client).json()["value"] == FAKE

    # Delete again, then purge for real.
    client.delete("/secrets/demo-key", headers=TENANT)
    r = client.delete("/secrets/demo-key/purge", headers=TENANT)
    assert r.status_code == 200 and r.json() == {
        "name": "demo-key", "purged": True}
    assert client.get("/secrets/trash/list",
                      headers=TENANT).json() == {"secrets": []}
    assert client.post("/secrets/demo-key/restore",
                       headers=TENANT).status_code == 404
    assert client.delete("/secrets/demo-key/purge",
                         headers=TENANT).status_code == 404
    # Name is free again after purge.
    _put(client, value=FAKE2)
    assert _read(client).json()["value"] == FAKE2


# 8. per-secret audit + last_accessed --------------------------------

def test_secret_audit_and_last_accessed(client):
    _put(client)
    listed = client.get("/secrets", headers=TENANT).json()[0]
    assert listed["last_accessed_at"] is None

    assert _read(client).status_code == 200
    assert _read(client).status_code == 200
    client.patch("/secrets/demo-key/metadata", headers=TENANT,
                 json={"note": "n"})

    listed = client.get("/secrets", headers=TENANT).json()[0]
    assert listed["last_accessed_at"] is not None
    assert listed["last_accessed_by"] == "xuse"

    r = client.get("/secrets/demo-key/audit", headers=TENANT)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["last_accessed_by"] == "xuse"
    assert body["last_accessed_at"] == listed["last_accessed_at"]
    assert body["access_count"] == 2
    actions = [e["action"] for e in body["entries"]]
    assert actions[0] == "secret.metadata"  # newest first
    assert actions.count("secret.access") == 2
    assert "secret.create" in actions
    assert FAKE not in r.text

    # Unknown name 404s; another tenant sees nothing of it.
    assert client.get("/secrets/nope/audit",
                      headers=TENANT).status_code == 404
    assert client.get("/secrets/demo-key/audit",
                      headers=TENANT_B).status_code == 404
    assert client.get("/secrets/demo-key/audit",
                      headers=XUSE).status_code == 403


# 1. rotation covers trash + history (UI entry calls this) -----------

def test_rotate_covers_versions_and_trash(client):
    _put(client)
    _put(client, value=FAKE2, agent_ids=None)
    _put(client, name="trashed-key", value=FAKE3, agent_ids=())
    client.delete("/secrets/trashed-key", headers=TENANT)

    r = client.post("/secrets/rotate", headers=CURRENT)
    assert r.status_code == 200, r.text
    assert r.json()["failed"] == []
    assert r.json()["rotated"] == 2  # active + trashed
    assert r.json()["versions_rotated"] == 1

    # History still rolls back after rotation; trash restores.
    client.post("/secrets/demo-key/versions/1/rollback", headers=TENANT)
    assert _read(client).json()["value"] == FAKE
    client.post("/secrets/trashed-key/restore", headers=TENANT)
    client.put("/secrets/trashed-key/grants/xuse", headers=TENANT,
               json={})
    assert _read(client, name="trashed-key").json()["value"] == FAKE3


# Stock-DB migration: old secrets shape gains the new columns -------

def test_stock_db_migration_adds_columns(tmp_path, monkeypatch):
    db_path = tmp_path / "old.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE secrets (
            tenant_id TEXT NOT NULL, name TEXT NOT NULL,
            nonce TEXT NOT NULL, ciphertext TEXT NOT NULL,
            key_id TEXT NOT NULL, created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL, validity_days INTEGER,
            expires_at TEXT,
            reminded_7d INTEGER NOT NULL DEFAULT 0,
            reminded_3d INTEGER NOT NULL DEFAULT 0,
            reminded_1d INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (tenant_id, name));
        CREATE TABLE secret_grants (
            tenant_id TEXT NOT NULL, name TEXT NOT NULL,
            agent_id TEXT NOT NULL, granted_at TEXT NOT NULL,
            PRIMARY KEY (tenant_id, name, agent_id));
        INSERT INTO secrets VALUES ('tenant-a','old-key','n','c','k',
            '2026-01-01T00:00:00+00:00','2026-01-01T00:00:00+00:00',
            NULL,NULL,0,0,0);
        INSERT INTO secret_grants VALUES
            ('tenant-a','old-key','xuse','2026-01-01T00:00:00+00:00');
        """)
    conn.commit()
    conn.close()

    import app.config as config
    from app import storage as db

    monkeypatch.setattr(config, "DATABASE_PATH", str(db_path))
    db.init_db()
    db.init_db()  # idempotent

    rows = db.list_secrets("tenant-a")
    assert len(rows) == 1
    assert rows[0]["enabled"] == 1 and rows[0]["deleted_at"] is None
    assert rows[0]["version"] == 1 and rows[0]["note"] == ""
    assert db.list_secret_grants_detailed("tenant-a", "old-key") == [{
        "agent_id": "xuse",
        "granted_at": "2026-01-01T00:00:00+00:00",
        "expires_at": None,
    }]
    assert db.list_secret_versions("tenant-a", "old-key") == []
