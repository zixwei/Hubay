"""Regression matrix for the PR #298 independent-review FAIL items F1-F8.

F1 payload-bound urgent approval (no bait-and-switch, reason shows title)
F2 mention-driven urgent dispatch downgrades to normal unless approved
F3 agent-credential REST parity + emergency stop covers REST agent writes
F4 blacklist variant matrix + decide-time re-check
F5 emergency stop fails closed on unrecognized values
F6 exact-requester spend (no tenant bearer) + grant TTL
F7 effective-level gating (omitted level resolving urgent is CONFIRM)
F8 blackboard payload binding, agent rule refused at policy time,
   invalid calls never burn a grant
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from conftest import admit_agent

import pytest
from fastapi.testclient import TestClient

from app import config, mcp_policy, storage
from app.identity.keyhash import hash_key_map

ADMIN = {"X-API-Key": "tkey-a"}
TENANT_MCP = {"Authorization": "Bearer tkey-a"}
MUSE = {"Authorization": "Bearer muse-key"}
WUSE = {"Authorization": "Bearer wuse-key"}
MUSE_REST = {"X-API-Key": "muse-key"}
WUSE_REST = {"X-API-Key": "wuse-key"}


@pytest.fixture()
def hub(tmp_path, monkeypatch):
    db_path = tmp_path / "mcp_tiers_regressions.db"
    monkeypatch.setenv("AI_FLEET_DB", f"sqlite:///{db_path}")
    monkeypatch.setenv("AI_FLEET_TENANT_API_KEYS",
                       json.dumps(hash_key_map({"tkey-a": "tenant-a"})))
    monkeypatch.setenv("AI_FLEET_AGENT_API_KEYS", json.dumps(hash_key_map({
        "muse-key": {"agent_id": "muse", "tenant_id": "tenant-a"},
        "wuse-key": {"agent_id": "wuse", "tenant_id": "tenant-a"},
    })))
    monkeypatch.setattr(config, "DATABASE_PATH", str(db_path))
    monkeypatch.delenv("OCTOPUS_MCP_EMERGENCY_STOP", raising=False)
    monkeypatch.delenv("AI_FLEET_ADAPTER_AUTO_WAKE", raising=False)
    storage.init_db()
    from app.main import app
    with TestClient(app) as client:
        for aid in ("console", "muse", "wuse"):
            if aid == "console":
                # Reserved system sender (PR310 F1r): seeded directly,
                # POST /agents refuses reserved ids.
                from app.messaging import now_iso
                storage.insert_agent(aid, "tenant-a", aid,
                                     f"http://{aid}", [], "Pending",
                                     now_iso())
            else:
                r = client.post("/agents", headers=ADMIN, json={
                    "agent_id": aid, "name": aid, "endpoint": f"http://{aid}"})
                assert r.status_code == 200, r.text
            admit_agent(client, "tkey-a", aid, account_ref=f"tier-{aid}")
        yield client


def _call(client, name, arguments=None, headers=None):
    r = client.post("/mcp", headers=headers or MUSE, json={
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": name, "arguments": arguments or {}}})
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    return result["isError"], json.loads(result["content"][0]["text"])


def _grant(client, approval_id):
    r = client.post(f"/approvals/{approval_id}/approve",
                    headers=ADMIN, json={})
    assert r.status_code == 200, r.text


def _approval(client, approval_id):
    r = client.get(f"/approvals/{approval_id}", headers=ADMIN)
    assert r.status_code == 200, r.text
    return r.json()


def _task_titles(client):
    r = client.get("/tasks", headers=ADMIN)
    assert r.status_code == 200, r.text
    return [t["title"] for t in r.json()]



# --- Split parts (move-only, 2027-01-01) ---------------------------
# The test bodies live in mcp_approval_tiers_test_*.py part files
# beside this facade and are exec'd into this namespace in order,
# exactly like Dart part files (same pattern as
# test_agent_connect.py): the shared hub fixture, helpers, skip
# marks and every test nodeid under
# test_mcp_approval_tiers_regressions.py are unchanged. Part
# files carry no test_ prefix and no _test.py suffix, so pytest
# never collects them standalone; not importable alone.
_PART_FILES = (
    "mcp_approval_tiers_test_core.py",
    "mcp_approval_tiers_test_f6r_payloads.py",
    "mcp_approval_tiers_test_f6r_matrix.py",
    "mcp_approval_tiers_test_f6r_blob_fleet.py",
    "mcp_approval_tiers_test_round11_12.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
