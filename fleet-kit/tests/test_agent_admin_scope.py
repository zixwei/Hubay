"""Admin-scope agent credential = tenant-admin-equivalent.

Explicit admin scope only (legacy/default never), catastrophic
surfaces owner-only, no self-propagation, DELETE member guards.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import config, mcp_policy, storage
from app.identity.keyhash import hash_key_map
from app.routers import agents as agents_router
from app.routers import audit_s3_perms, auth as auth_router
from app.routers import secrets as secrets_router
from app.routers import tenants as tenants_router

TENANT = "tenant-a"
OWNER = {"X-API-Key": "tkey-a"}
ADMIN_AGENT = {"X-API-Key": "akey-admin"}   # fleet-1, explicit admin
PLAIN_AGENT = {"X-API-Key": "akey-plain"}   # plain-1, default scopes
LEGACY_AGENT = {"X-API-Key": "akey-legacy"}  # legacy-1, scopes None


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "admin.db"
    monkeypatch.setenv("AI_FLEET_DB", f"sqlite:///{db_path}")
    monkeypatch.setenv("AI_FLEET_TENANT_API_KEYS",
                       json.dumps(hash_key_map({"tkey-a": TENANT})))
    monkeypatch.setenv("AI_FLEET_AGENT_API_KEYS", json.dumps(hash_key_map({
        "akey-admin": {"agent_id": "fleet-1", "tenant_id": TENANT,
                       "scopes": ["read", "list", "write", "delete",
                                  "admin"]},
        "akey-plain": {"agent_id": "plain-1", "tenant_id": TENANT,
                       "scopes": ["read", "list", "write", "delete"]},
        "akey-legacy": {"agent_id": "legacy-1", "tenant_id": TENANT},
    })))
    monkeypatch.delenv(mcp_policy.EMERGENCY_STOP_ENV, raising=False)
    monkeypatch.setattr(config, "DATABASE_PATH", str(db_path))
    storage.init_db()
    with storage.connect() as conn:
        for agent_id in ("fleet-1", "plain-1", "legacy-1", "old-gemini",
                         "gemi-worker"):
            conn.execute(
                "INSERT OR IGNORE INTO agents (agent_id, tenant_id,"
                " name, endpoint, status, created_at) VALUES"
                " (?, ?, ?, '', 'Active', '2026-01-01')",
                (agent_id, TENANT, agent_id))
        conn.execute(
            "INSERT INTO issued_agent_keys (key_hash, tenant_id,"
            " agent_id, scopes, created_at) VALUES"
            " ('h-old', ?, 'old-gemini', '[\"read\"]', '2026-01-01')",
            (TENANT,))
        conn.execute(
            "INSERT INTO issued_agent_keys (key_hash, tenant_id,"
            " agent_id, scopes, created_at) VALUES"
            " ('h-fleet', ?, 'fleet-1', '[\"read\", \"admin\"]',"
            " '2026-01-01')", (TENANT,))
        conn.commit()
    app = FastAPI()
    app.include_router(agents_router.router)
    app.include_router(audit_s3_perms.router)
    app.include_router(auth_router.router)
    app.include_router(secrets_router.router)
    app.include_router(tenants_router.router)
    return TestClient(app)


def test_admin_agent_does_tenant_admin_action(client):
    # Plain and legacy agents still refused.
    for headers in (PLAIN_AGENT, LEGACY_AGENT):
        r = client.post("/agents/gemi-worker/suspend", json={},
                        headers=headers)
        assert r.status_code == 403, r.text
    # Suspend is a tenant-admin surface.
    r = client.post("/agents/plain-1/suspend", json={},
                    headers=ADMIN_AGENT)
    assert r.status_code == 200, r.text


def test_admin_agent_excluded_surfaces(client):
    assert client.get("/secrets", headers=ADMIN_AGENT).status_code == 403
    assert client.get("/tenants/me/export",
                      headers=ADMIN_AGENT).status_code == 403
    r = client.request("DELETE", "/tenants/me",
                       json={"confirm": "DELETE",
                             "confirm_tenant_id": TENANT},
                       headers=ADMIN_AGENT)
    assert r.status_code == 403
    # Owner still reaches them (export is metadata-only payload).
    assert client.get("/secrets", headers=OWNER).status_code == 200


def test_no_self_propagation(client):
    # Admin agent cannot grant admin to another agent.
    r = client.patch("/agents/plain-1/scopes", headers=ADMIN_AGENT,
                     json={"scopes": ["read", "admin"]})
    assert r.status_code == 403, r.text
    # Nor demote an admin agent (itself included).
    r = client.patch("/agents/fleet-1/scopes", headers=ADMIN_AGENT,
                     json={"scopes": ["read"]})
    assert r.status_code == 403, r.text
    # Owner grants and revokes admin.
    with storage.connect() as conn:
        conn.execute(
            "INSERT INTO issued_agent_keys (key_hash, tenant_id,"
            " agent_id, scopes, created_at) VALUES"
            " ('h-plain', ?, 'plain-1', '[\"read\"]', '2026-01-01')",
            (TENANT,))
        conn.commit()
    r = client.patch("/agents/plain-1/scopes", headers=OWNER,
                     json={"scopes": ["read", "admin"]})
    assert r.status_code == 200, r.text
    r = client.patch("/agents/plain-1/scopes", headers=OWNER,
                     json={"scopes": ["read"]})
    assert r.status_code == 200, r.text


def test_delete_member_guards_and_cleanup(client):
    # Self-delete refused.
    r = client.delete("/agents/fleet-1", headers=ADMIN_AGENT)
    assert r.status_code == 403, r.text
    # Admin-scope target must be demoted first (owner calling).
    r = client.delete("/agents/fleet-1", headers=OWNER)
    assert r.status_code == 409, r.text
    # Plain agent cannot delete anyone.
    r = client.delete("/agents/old-gemini", headers=PLAIN_AGENT)
    assert r.status_code == 403, r.text
    # Admin agent deletes old member; gemi-worker untouched.
    r = client.delete("/agents/old-gemini", headers=ADMIN_AGENT)
    assert r.status_code == 200, r.text
    assert r.json()["deleted"] is True
    assert r.json()["revoked_keys"] == 1
    ids = [a["agent_id"] for a in
           client.get("/agents", headers=OWNER).json()]
    assert "old-gemini" not in ids and "gemi-worker" in ids
    # Second delete is 404, not a silent success.
    assert client.delete("/agents/old-gemini",
                         headers=ADMIN_AGENT).status_code == 404


# B1/B2 (#719 fix): owner-only surfaces an admin agent must not reach.
# Matrix: admin / plain / legacy agents 403 on every surface, the
# owner still reaches each one. Design clause -> test mapping is in
# the PR body.
OWNER_ONLY_CALLS = [
    ("POST", "/auth/session", None),
    ("POST", "/auth/session/exchange", None),
    ("POST", "/approvals/batch-decide",
     {"approval_ids": ["no-such-approval"], "granted": True}),
    ("POST", "/approval-grants",
     {"requested_by": "fleet-1", "operation": "rest.send_task"}),
    ("PATCH", "/approval-grants/no-such-grant", {"paused": True}),
]


def test_owner_only_surfaces_refuse_every_agent(client):
    for method, path, body in OWNER_ONLY_CALLS:
        for headers in (ADMIN_AGENT, PLAIN_AGENT, LEGACY_AGENT):
            r = client.request(method, path, json=body, headers=headers)
            assert r.status_code == 403, (method, path, r.text)
            # No session cookie is minted for an agent principal.
            assert "set-cookie" not in r.headers, (method, path)


def test_owner_still_reaches_owner_only_surfaces(client):
    # Batch-decide reaches the service (unknown id: decided 0).
    r = client.post("/approvals/batch-decide", headers=OWNER,
                    json={"approval_ids": ["no-such-approval"],
                          "granted": True})
    assert r.status_code == 200, r.text
    assert r.json()["decided"] == 0
    # Standing grant create + patch.
    r = client.post("/approval-grants", headers=OWNER,
                    json={"requested_by": "fleet-1",
                          "operation": "rest.send_task"})
    assert r.status_code == 200, r.text
    grant_id = r.json()["grant"]["grant_id"]
    r = client.patch(f"/approval-grants/{grant_id}", headers=OWNER,
                     json={"paused": True})
    assert r.status_code == 200, r.text
    # Session minting stays owner-only but works for the owner.
    # (Session-cookie replay needs the cookie middleware, absent in
    # this bare-router harness; covered by the session test suites.)
    r = client.post("/auth/session", headers=OWNER)
    assert r.status_code == 200, r.text
    assert "set-cookie" in r.headers
    assert r.json()["role"] == "tenant_admin"


def test_owner_exchange_still_works(client):
    # Exchange mints a session and tombstones the tenant key; it must
    # keep working for the owner while agents are refused above.
    r = client.post("/auth/session/exchange", headers=OWNER)
    assert r.status_code == 200, r.text
    assert "set-cookie" in r.headers
