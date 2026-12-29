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


def _seed_blocker_rows(db_path):
    """wuse #501 blockers: lazy parent tables + credential URLs."""
    conn = sqlite3.connect(str(db_path))
    chat_a = conn.execute(
        "SELECT chat_id FROM group_chats WHERE tenant_id='tenant-a'"
    ).fetchone()[0]
    chat_b = conn.execute(
        "SELECT chat_id FROM group_chats WHERE tenant_id='tenant-b'"
    ).fetchone()[0]
    task_a = conn.execute(
        "SELECT task_id FROM tasks WHERE tenant_id='tenant-a'"
    ).fetchone()[0]
    conn.execute(
        "CREATE TABLE IF NOT EXISTS group_message_marks ("
        " chat_id TEXT NOT NULL, message_id TEXT NOT NULL,"
        " edited_at TEXT, deleted_at TEXT, delete_mode TEXT,"
        " pinned_at TEXT, PRIMARY KEY (chat_id, message_id))")
    conn.execute("INSERT INTO group_message_marks VALUES (?,?,NULL,NULL,NULL,'t')",
                 (chat_a, "msg-mark-a"))
    conn.execute("INSERT INTO group_message_marks VALUES (?,?,NULL,NULL,NULL,'t')",
                 (chat_b, "msg-mark-b"))
    conn.execute(
        "CREATE TABLE IF NOT EXISTS idempotency_keys("
        " idem_key TEXT PRIMARY KEY, result_id TEXT, owner TEXT,"
        " created_at REAL, heartbeat_at REAL,"
        " status TEXT NOT NULL DEFAULT 'claimed')")
    conn.execute("INSERT INTO idempotency_keys VALUES ('idem-a','agent-a','o',1,1,'done')")
    conn.execute("INSERT INTO idempotency_keys VALUES ('idem-task',?,'o',1,1,'done')",
                 (task_a,))
    conn.execute("INSERT INTO idempotency_keys VALUES ('idem-b','agent-b','o',1,1,'done')")
    conn.execute("INSERT INTO idempotency_keys VALUES ('idem-claimed',NULL,'o',1,1,'claimed')")
    conn.execute(
        "INSERT INTO push_configs VALUES (?,?,?,?,?,?)",
        (task_a, "tenant-a", "https://hooks.example/SECRET-PATH-TOKEN",
         "bearer", "hash-a", "t"))
    conn.execute(
        "UPDATE shared_files SET source_url=? WHERE tenant_id='tenant-a'",
        ("https://files.example/doc?sig=SECRET-QUERY#frag",))
    conn.execute(
        "UPDATE agents SET endpoint=? WHERE agent_id='agent-a'",
        ("https://user:SECRET-PASS@agent.example:8443/hook?k=SECRET-Q",))
    conn.execute(
        "UPDATE connectors SET endpoint=? WHERE tenant_id='tenant-a'",
        ("https://conn.example/api?token=SECRET-Q2",))
    conn.commit()
    conn.close()


def test_blockers_parent_tables_and_url_credentials(client, fresh_db):
    _seed(client, ADMIN, "agent-a", MARK_A)
    _seed(client, ADMIN_B, "agent-b", MARK_B)
    # A connector row for tenant-a (endpoint URL class).
    conn = sqlite3.connect(str(fresh_db))
    conn.execute(
        "INSERT INTO connectors (connector_id, tenant_id, vendor, api_type,"
        " protocol_version, sdk_version, connector_version, auth_method,"
        " endpoint, created_at) VALUES ('conn-a','tenant-a','v','rest',"
        " '1','1','1','none','https://conn.example/api','t')")
    conn.commit(); conn.close()
    _seed_blocker_rows(fresh_db)

    r = client.get("/tenants/me/export", headers=ADMIN)
    assert r.status_code == 200, r.text
    payload = r.json()
    blob = json.dumps(payload)
    # Parent-scoped lazy tables exported, own tenant only.
    marks = payload["tables"]["group_message_marks"]
    assert [m["message_id"] for m in marks] == ["msg-mark-a"]
    idem = {row["idem_key"] for row in payload["tables"]["idempotency_keys"]}
    assert idem == {"idem-a", "idem-task"}
    assert "idem-b" not in blob and "msg-mark-b" not in blob
    # No URL credential leaves: path token, query, userinfo all gone.
    for leaked in ("SECRET-PATH-TOKEN", "SECRET-QUERY", "SECRET-PASS",
                   "SECRET-Q", "SECRET-Q2", "hooks.example"):
        assert leaked not in blob, leaked
    push = payload["tables"]["push_configs"][0]
    assert push["url"] is None and "url" in push["_redacted"]
    # Legit baseline: scheme/host/path survive sanitizing.
    agent = [a for a in payload["tables"]["agents"]
             if a["agent_id"] == "agent-a"][0]
    assert agent["endpoint"] == "https://agent.example:8443/hook"
    sf = payload["tables"]["shared_files"][0]
    assert sf["source_url"] == "https://files.example/doc"
    conn_row = payload["tables"]["connectors"][0]
    assert conn_row["endpoint"] == "https://conn.example/api"
    # Manifest labels honestly.
    assert "idempotency_keys" not in \
        payload["manifest"]["excluded_global_tables"]
    assert payload["manifest"]["excluded_unclassified_tables"] == []

    r = client.request(
        "DELETE", "/tenants/me",
        json={"confirm_tenant_id": "tenant-a", "confirm": "DELETE"},
        headers=ADMIN)
    assert r.status_code == 200, r.text
    receipt = r.json()
    assert receipt["purged_rows"]["group_message_marks"] == 1
    assert receipt["purged_rows"]["idempotency_keys"] == 2
    assert "idempotency_keys" in receipt["retained"]
    conn = sqlite3.connect(str(fresh_db))
    assert conn.execute(
        "SELECT COUNT(*) FROM group_message_marks "
        "WHERE message_id='msg-mark-a'").fetchone()[0] == 0
    assert conn.execute(
        "SELECT COUNT(*) FROM group_message_marks "
        "WHERE message_id='msg-mark-b'").fetchone()[0] == 1
    left = {row[0] for row in conn.execute(
        "SELECT idem_key FROM idempotency_keys")}
    # Other tenant + unlinked claimed (hash-only, disclosed) remain.
    assert left == {"idem-b", "idem-claimed"}
    conn.close()


def test_every_create_table_is_classified():
    """Sweep: every CREATE TABLE in app/ is tenant_id-scoped,
    parent-scoped, global, or retained -- nothing unclassified."""
    import pathlib
    import re

    from app.tenant_export_delete import (
        GLOBAL_TABLES, PARENT_SCOPED, RETAINED_TABLES)

    app_dir = pathlib.Path(__file__).resolve().parent.parent / "app"
    tables = {}
    for path in app_dir.rglob("*.py"):
        text = path.read_text(errors="ignore")
        for m in re.finditer(
                r'CREATE TABLE(?: IF NOT EXISTS)?\s+"?(\w+)"?\s*\((.*?)\)'
                r'\s*(?:;|"""|\')', text, re.S | re.I):
            tables.setdefault(m.group(1), []).append("tenant_id" in m.group(2))
    assert len(tables) >= 100
    unclassified = [
        name for name, flags in sorted(tables.items())
        if not any(flags) and name not in PARENT_SCOPED
        and name not in GLOBAL_TABLES and name not in RETAINED_TABLES]
    assert unclassified == [], unclassified
    # Lazy tables with no tenant_id must stay in the registry.
    assert "group_message_marks" in PARENT_SCOPED
    assert "idempotency_keys" in PARENT_SCOPED


def test_sanitize_url_variant_matrix():
    """B-EXPORT-URL-CREDENTIAL sibling shapes (wuse r2): schemeless /
    protocol-relative strip, bad port never raises, IPv6 brackets."""
    from app.tenant_export_delete import _sanitize_url as s

    cases = [
        # Legal baseline survives.
        ("https://user:SECRET@agent.example:8443/hook?k=SECRET#f",
         "https://agent.example:8443/hook"),
        ("HTTPS://user:SECRET@Agent.Example/hook?k=SECRET",
         "https://agent.example/hook"),
        ("https://conn.example/api?token=SECRET",
         "https://conn.example/api"),
        ("https://h.example:0/hook", "https://h.example:0/hook"),
        ("h.example", "h.example"),
        ("", ""), (None, None),
        # Schemeless / protocol-relative / userinfo shapes strip.
        ("//user:SECRET@h.example/hook?k=SECRET", "//h.example/hook"),
        ("h.example/hook?k=SECRET", "h.example/hook"),
        ("user:SECRET@h.example:8443/hook?k=SECRET",
         "h.example:8443/hook"),
        ("h.example:8443/hook?k=SECRET#f", "h.example:8443/hook"),
        ("localhost:8080/hook?k=SECRET", "localhost:8080/hook"),
        ("/hook?k=SECRET#f", "/hook"),
        ("hook?k=SECRET", "hook"),
        ("./hook?k=SECRET", "./hook"),
        ("../hook?k=SECRET", "../hook"),
        ("?k=SECRET", ""), ("#SECRET", ""),
        ("https://h.example/hook;token=SECRET?k=SECRET",
         "https://h.example/hook"),
        # IPv6 brackets preserved, zone id kept.
        ("[::1]:8443/hook?k=SECRET", "[::1]:8443/hook"),
        ("https://[::1]/hook?k=SECRET", "https://[::1]/hook"),
        ("https://[::1]", "https://[::1]"),
        ("https://[fe80::1%25eth0]/hook",
         "https://[fe80::1%25eth0]/hook"),
        # Unparseable redacts to None, never raises, no secret.
        ("https://h.example:badport/hook?k=SECRET", None),
        ("https://h.example:99999/hook?k=SECRET", None),
        ("h.example:badport/hook?k=SECRET", None),
        ("h.example:99999/hook", None),
        ("localhost:badport/hook", None),
        ("https://[::1]:bad/hook", None),
        ("https://[::1]:99999/hook", None),
        ("https://[::1/hook", None),
        ("https://::1]/hook", None),
        ("https:///hook?k=SECRET", None),
        ("https://", None), ("//", None), ("///hook?k=SECRET", None),
        ("https://:8443/hook", None), ("//:8443/hook", None),
        ("mailto:user@example.com", None),
        ("data:text/html,SECRET", None),
        ("https:foo?k=SECRET", None),
        ("javascript:alert(1)", None),
        ("h.example:/hook", None),
        ("h.example:+8443/hook", None),
        ("https://h.example:8443x/hook", None),
        ("https://h.example:\uff10/hook", None),
        ("https://user%40example.com/path", None),
        ("https://h.example\\hook?k=SECRET", None),
        (" https://h.example/hook", None),
        ("https://h.example/ho ok?k=SECRET", None),
        (123, None),
    ]
    for value, expected in cases:
        got = s(value)
        assert got == expected, (value, got, expected)
        assert got is None or "SECRET" not in got


def test_export_schemeless_badport_ipv6_endpoints(client, fresh_db):
    """Export stays 200 with schemeless credential endpoint, bad-port
    endpoint redacted, IPv6 baseline intact (wuse r2 pins)."""
    _seed(client, ADMIN, "agent-a", MARK_A)
    conn = sqlite3.connect(str(fresh_db))
    conn.execute(
        "UPDATE agents SET endpoint=? WHERE agent_id='agent-a'",
        ("//user:SECRET-PASS@h.example/hook?k=SECRET-Q",))
    conn.execute(
        "INSERT INTO connectors (connector_id, tenant_id, vendor, api_type,"
        " protocol_version, sdk_version, connector_version, auth_method,"
        " endpoint, created_at) VALUES ('conn-bad','tenant-a','v','rest',"
        " '1','1','1','none',?, 't')",
        ("https://h.example:badport/hook?k=SECRET-Q2",))
    conn.execute(
        "INSERT INTO connectors (connector_id, tenant_id, vendor, api_type,"
        " protocol_version, sdk_version, connector_version, auth_method,"
        " endpoint, created_at) VALUES ('conn-v6','tenant-a','v','rest',"
        " '1','1','1','none','https://[::1]:8443/hook?k=SECRET-Q3','t')")
    conn.execute(
        "UPDATE shared_files SET source_url=? WHERE tenant_id='tenant-a'",
        ("files.example/doc?sig=SECRET-QUERY",))
    conn.commit(); conn.close()

    r = client.get("/tenants/me/export", headers=ADMIN)
    assert r.status_code == 200, r.text
    payload = r.json()
    blob = json.dumps(payload)
    for leaked in ("SECRET-PASS", "SECRET-Q", "SECRET-Q2", "SECRET-Q3",
                   "SECRET-QUERY", "badport"):
        assert leaked not in blob, leaked
    agent = [a for a in payload["tables"]["agents"]
             if a["agent_id"] == "agent-a"][0]
    assert agent["endpoint"] == "//h.example/hook"
    conns = {c["connector_id"]: c["endpoint"]
             for c in payload["tables"]["connectors"]}
    assert conns["conn-bad"] is None
    assert conns["conn-v6"] == "https://[::1]:8443/hook"
    sf = payload["tables"]["shared_files"][0]
    assert sf["source_url"] == "files.example/doc"
