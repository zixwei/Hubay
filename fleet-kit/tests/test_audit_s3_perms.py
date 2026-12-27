"""Audit S3 permissions items 1-12 (router mounted standalone:
main.py wiring is the parent's one include_router line)."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import approvals as svc
from app import config, mcp_policy, storage
from app.identity.keyhash import hash_key_map
from app.routers import audit_s3_perms

ADMIN = {"X-API-Key": "tkey-a"}
AGENT = {"X-API-Key": "akey-1"}      # agent-1, tenant-a
DELEGATE = {"X-API-Key": "akey-2"}   # agent-2, tenant-a
TENANT = "tenant-a"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "perms.db"
    monkeypatch.setenv("AI_FLEET_DB", f"sqlite:///{db_path}")
    monkeypatch.setenv("AI_FLEET_TENANT_API_KEYS",
                       json.dumps(hash_key_map({"tkey-a": TENANT})))
    monkeypatch.setenv("AI_FLEET_AGENT_API_KEYS", json.dumps(hash_key_map({
        "akey-1": {"agent_id": "agent-1", "tenant_id": TENANT},
        "akey-2": {"agent_id": "agent-2", "tenant_id": TENANT},
    })))
    monkeypatch.delenv(mcp_policy.EMERGENCY_STOP_ENV, raising=False)
    monkeypatch.setattr(config, "DATABASE_PATH", str(db_path))
    storage.init_db()
    with storage.connect() as conn:
        for agent_id in ("agent-1", "agent-2"):
            conn.execute(
                "INSERT OR IGNORE INTO agents (agent_id, tenant_id, "
                "name, endpoint, status, created_at) VALUES (?, ?, ?, "
                "'', 'Active', '2026-01-01')",
                (agent_id, TENANT, agent_id))
        conn.commit()
    app = FastAPI()
    app.include_router(audit_s3_perms.router)
    return TestClient(app)


def _mk(operation="rest.send_task", target="t1", by="agent-1",
        reason="please", **kw):
    return svc.request_approval(TENANT, operation, target, by,
                                reason=reason, **kw)


def test_1_revoke_granted_unused_only(client):
    row = _mk()
    svc.decide_approval(TENANT, row["approval_id"], True, TENANT,
                        reason="ok")
    r = client.post(f"/approvals/{row['approval_id']}/revoke",
                    json={"reason": "changed mind"}, headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "revoked"
    # double-reason: request reason kept, decision reason separate
    assert r.json()["request_reason"] == "please"
    assert r.json()["decision_reason"] == "changed mind"
    # used grant cannot be revoked
    row2 = _mk(target="t2")
    svc.decide_approval(TENANT, row2["approval_id"], True, TENANT)
    assert svc.consume_approval(row2["approval_id"])
    r = client.post(f"/approvals/{row2['approval_id']}/revoke",
                    json={}, headers=ADMIN)
    assert r.status_code == 409
    # agent cannot revoke
    assert client.post(f"/approvals/{row2['approval_id']}/revoke",
                       json={}, headers=AGENT).status_code in (401, 403)


def test_2_withdraw_and_reassign(client):
    row = _mk()
    r = client.post(f"/approvals/{row['approval_id']}/reassign",
                    json={"assigned_to": "agent-2"}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["assigned_to"] == "agent-2"
    # other agent cannot withdraw someone else's request
    assert client.post(f"/approvals/{row['approval_id']}/withdraw",
                       json={}, headers=DELEGATE).status_code == 403
    r = client.post(f"/approvals/{row['approval_id']}/withdraw",
                    json={"reason": "no longer needed"}, headers=AGENT)
    assert r.status_code == 200 and r.json()["status"] == "withdrawn"


def test_3_batch_decide_per_item(client):
    a, b = _mk(target="a"), _mk(target="b")
    card = _mk(operation="fleet.action_card", target="card1")
    r = client.post("/approvals/batch-decide", headers=ADMIN, json={
        "approval_ids": [a["approval_id"], b["approval_id"],
                         card["approval_id"], "missing"],
        "granted": True, "reason": "batch"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["decided"] == 2 and body["failed"] == 2
    errors = {x["approval_id"]: x.get("error") for x in body["results"]}
    assert errors[card["approval_id"]] == "action_card_individual"
    assert errors["missing"] == "not_found"
    assert svc.get_approval(a["approval_id"])["decision_reason"] == "batch"


def test_4_standing_grant_limits(client):
    r = client.post("/approval-grants", headers=ADMIN, json={
        "requested_by": "agent-1", "operation": "mcp.send_task",
        "max_uses": 1, "target_scope": "task-*"})
    assert r.status_code == 200, r.text
    grant = r.json()["grant"]
    # scoped grant does not widen to unnamed/other targets
    assert svc.standing_grant_for(TENANT, "agent-1", "mcp.send_task") is None
    assert svc.standing_grant_for(
        TENANT, "agent-1", "mcp.send_task", target="other") is None
    got = svc.standing_grant_for(
        TENANT, "agent-1", "mcp.send_task", target="task-9")
    assert got and got["used_count"] == 1
    # exhausted
    assert svc.standing_grant_for(
        TENANT, "agent-1", "mcp.send_task", target="task-9") is None
    # edit: raise cap, pause, resume, expire
    r = client.patch(f"/approval-grants/{grant['grant_id']}",
                     headers=ADMIN, json={"max_uses": 5, "paused": True})
    assert r.status_code == 200 and r.json()["grant"]["paused"] == 1
    assert svc.standing_grant_for(
        TENANT, "agent-1", "mcp.send_task", target="task-9") is None
    client.patch(f"/approval-grants/{grant['grant_id']}", headers=ADMIN,
                 json={"paused": False,
                       "expires_at": (datetime.now(timezone.utc)
                                      - timedelta(minutes=1)).isoformat()})
    assert svc.standing_grant_for(
        TENANT, "agent-1", "mcp.send_task", target="task-9") is None


def test_5_mcp_policy_read_only(client):
    r = client.get("/mcp-policy", headers=ADMIN)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["read_only"] is True
    assert "update_task_status" in body["confirm_tools"]
    assert body["approval_ttl_minutes"] == 30
    assert "revoked" in body["approval_statuses"]


def test_6_emergency_stop_confirm_and_auto_expire(client):
    assert client.get("/emergency-stop", headers=ADMIN).json()["active"] is False
    # no second confirmation -> refused
    r = client.post("/emergency-stop", headers=ADMIN,
                    json={"active": True})
    assert r.status_code == 400
    r = client.post("/emergency-stop", headers=ADMIN, json={
        "active": True, "confirm": True, "ttl_minutes": 30,
        "reason": "incident"})
    assert r.status_code == 200, r.text
    assert r.json()["active"] is True and r.json()["auto_expires"] is True
    # real gate: non-read MCP tool denied, read still allowed
    assert mcp_policy.emergency_stop_active() is True
    assert mcp_policy.classify(
        "send_task", {}, read_only=False, known=True)[0] == mcp_policy.DENY
    assert mcp_policy.classify(
        "list_tasks", {}, read_only=True, known=True)[0] == mcp_policy.ALLOW
    # auto-expire: move expiry into the past
    storage.set_emergency_stop_state(
        True, TENANT, "incident",
        datetime.now(timezone.utc).isoformat(),
        (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat())
    assert mcp_policy.emergency_stop_active() is False
    # agent cannot flip it
    assert client.post("/emergency-stop", headers=AGENT, json={
        "active": True, "confirm": True}).status_code in (401, 403)


def test_7_agent_scopes_get_patch(client):
    with storage.connect() as conn:
        conn.execute(
            "INSERT INTO issued_agent_keys (key_hash, tenant_id, "
            "agent_id, scopes, created_at) VALUES ('h1', ?, 'agent-1', "
            "'[\"read\", \"list\", \"write\"]', '2026-01-01')", (TENANT,))
        conn.commit()
    r = client.get("/agents/agent-1/scopes", headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["scopes"] == ["list", "read", "write"]
    assert "admin" not in r.json()["all_scopes"]
    r = client.patch("/agents/agent-1/scopes", headers=ADMIN,
                     json={"scopes": ["read"]})
    assert r.status_code == 200 and r.json()["keys_updated"] == 1
    assert client.get("/agents/agent-1/scopes",
                      headers=ADMIN).json()["scopes"] == ["read"]
    assert client.patch("/agents/agent-1/scopes", headers=ADMIN,
                        json={"scopes": ["admin"]}).status_code == 400
    assert client.patch("/agents/agent-1/scopes", headers=ADMIN,
                        json={"scopes": ["root"]}).status_code == 400
    assert client.get("/agents/nope/scopes",
                      headers=ADMIN).status_code == 404


def test_8_search_and_export(client):
    _mk(target="alpha", reason="needle here")
    _mk(target="beta", by="agent-2")
    r = client.get("/approval-search", headers=ADMIN,
                   params={"q": "needle"})
    assert r.status_code == 200 and r.json()["count"] == 1
    r = client.get("/approval-search", headers=ADMIN,
                   params={"status": "pending", "requested_by": "agent-2"})
    assert r.json()["count"] == 1
    assert client.get("/approval-search", headers=ADMIN,
                      params={"status": "bogus"}).status_code == 400
    r = client.get("/approval-export", headers=ADMIN,
                   params={"format": "csv"})
    assert r.status_code == 200 and "approval_id" in r.text
    assert "needle here" in r.text
    r = client.get("/approval-export", headers=ADMIN)
    assert r.json()["count"] == 2


def test_9_expiry_remind_remaining(client):
    past = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    row = _mk(expires_at=past)
    # search sweeps it to expired (not hidden by a 3-status filter)
    r = client.get("/approval-search", headers=ADMIN,
                   params={"status": "expired"})
    assert r.json()["count"] == 1
    assert svc.get_approval(row["approval_id"])["status"] == "expired"
    live = _mk(target="live")
    assert live["expires_at"]  # default pending TTL set
    r = client.post(f"/approvals/{live['approval_id']}/remind",
                    headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["reminder_count"] == 1
    assert r.json()["remaining_seconds"] > 0
    svc.decide_approval(TENANT, live["approval_id"], True, TENANT)
    detail = client.get(f"/approvals/{live['approval_id']}/detail",
                        headers=ADMIN).json()
    assert 0 < detail["approval"]["remaining_seconds"] <= 30 * 60


def test_10_comments_needs_info(client):
    row = _mk()
    r = client.post(f"/approvals/{row['approval_id']}/needs-info",
                    headers=ADMIN, json={"body": "which env?"})
    assert r.status_code == 200, r.text
    assert r.json()["approval"]["status"] == "needs_info"
    # requester answers -> back to pending
    r = client.post(f"/approvals/{row['approval_id']}/respond",
                    headers=AGENT, json={"body": "prod"})
    assert r.status_code == 200
    assert r.json()["approval"]["status"] == "pending"
    r = client.post(f"/approvals/{row['approval_id']}/comments",
                    headers=ADMIN, json={"body": "noted"})
    assert r.status_code == 200
    detail = client.get(f"/approvals/{row['approval_id']}/detail",
                        headers=ADMIN).json()
    kinds = [c["kind"] for c in detail["comments"]]
    assert kinds == ["needs_info", "response", "comment"]


def test_11_quorum_and_delegate(client):
    row = _mk(quorum_required=2)
    # single decide cannot bypass quorum
    with pytest.raises(ValueError, match="quorum_required"):
        svc.decide_approval(TENANT, row["approval_id"], True, TENANT)
    # undelegated agent cannot vote; self-vote blocked
    assert client.post(f"/approvals/{row['approval_id']}/vote",
                       headers=DELEGATE,
                       json={"granted": True}).status_code == 403
    assert client.post(f"/approvals/{row['approval_id']}/vote",
                       headers=AGENT,
                       json={"granted": True}).status_code == 403
    r = client.post("/approval-delegates", headers=ADMIN,
                    json={"delegate_agent_id": "agent-2"})
    assert r.status_code == 200, r.text
    r = client.post(f"/approvals/{row['approval_id']}/vote",
                    headers=DELEGATE, json={"granted": True})
    assert r.status_code == 200, r.text
    assert r.json()["decided"] is None and r.json()["grant_votes"] == 1
    r = client.post(f"/approvals/{row['approval_id']}/vote",
                    headers=ADMIN, json={"granted": True})
    assert r.json()["decided"] == "granted"
    assert svc.get_approval(row["approval_id"])["status"] == "granted"
    # delegate removal
    assert client.delete("/approval-delegates/agent-2",
                         headers=ADMIN).status_code == 200


def test_12_detail_timeline_target(client):
    with storage.connect() as conn:
        conn.execute(
            "INSERT INTO tasks (task_id, tenant_id, agent_id, title, "
            "status, created_at, updated_at) VALUES ('task-42', ?, "
            "'agent-1', 'T', 'submitted', '2026-01-01', '2026-01-01')",
            (TENANT,))
        conn.commit()
    row = _mk(target="task-42", reason="do it")
    svc.decide_approval(TENANT, row["approval_id"], False, TENANT,
                        reason="not now")
    r = client.get(f"/approvals/{row['approval_id']}/detail",
                   headers=ADMIN)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["target"] == {"kind": "task", "id": "task-42",
                              "target": "task-42",
                              "copy_text": "task-42",
                              "jump": "tasks/task-42"}
    kinds = [e["kind"] for e in body["timeline"]]
    assert kinds[0] == "requested" and "status:denied" in kinds
    # double-reason on the row itself
    assert body["approval"]["request_reason"] == "do it"
    assert body["approval"]["decision_reason"] == "not now"
    # payload-hash target resolves as hash, copyable, no jump
    hashed = _mk(target="task:" + "a" * 64)
    body = client.get(f"/approvals/{hashed['approval_id']}/detail",
                      headers=ADMIN).json()
    assert body["target"]["kind"] == "payload_hash"
    assert body["target"]["jump"] is None
