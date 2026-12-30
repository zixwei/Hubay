"""Dispatch-entry automation: auto card+lease, derived status, alerts.

Pins: explicit dispatch (auto_claim=true) naming an assignee
lands claimed with a lease + working heartbeat (never
idle-looking); ordinary creation without the flag keeps classic
pending_handoff + assignee (a244105 default-on broke 39 tests);
payment/R-01 never auto-claim even when asked; unclaimable
(deps) stays
pending_handoff without failing dispatch; derived state mirrors
#574 work_session_state verdicts (expiry/stale/malformed = unknown,
never idle); timeout alerts report unknown with dedupe keys and
only report the 10m handoff mark (#573 owns reminding).

Run: python -m pytest tests/test_dispatch_auto.py -q
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from conftest import admit_agent

import pytest
from fastapi.testclient import TestClient

from app import dispatch_auto
from app.identity.keyhash import hash_key, hash_key_map

TENANT_KEYS = {"key-a": "tenant-a"}
AGENT_KEYS = {
    "key-coder": {"agent_id": "coder", "tenant_id": "tenant-a"},
    "key-lead": {"agent_id": "lead-agent", "tenant_id": "tenant-a"},
}
ADMIN = {"X-API-Key": "key-a"}
NOW = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self):
        self.t = NOW

    def __call__(self):
        return self.t

    def tick(self, **kw):
        self.t += timedelta(**kw)


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    db_path = tmp_path / "dispatch.db"
    monkeypatch.setenv("AI_FLEET_DB", f"sqlite:///{db_path}")
    monkeypatch.setenv("AI_FLEET_TENANT_API_KEYS",
                       json.dumps(hash_key_map(TENANT_KEYS)))
    monkeypatch.setenv("AI_FLEET_AGENT_API_KEYS",
                       json.dumps(hash_key_map(AGENT_KEYS)))
    monkeypatch.setenv("AI_FLEET_OPERATOR_API_KEY",
                       hash_key("op-key-dispatch-0123456789"))
    monkeypatch.setenv("AI_FLEET_FLEET_LEAD_AGENT",
                       json.dumps({"tenant-a": "lead-agent"}))
    import app.config as config
    config.DATABASE_PATH = str(db_path)
    from app import storage as db
    db.init_db()
    yield db_path


@pytest.fixture
def clock(monkeypatch):
    from app import fleet
    c = Clock()
    monkeypatch.setattr(fleet, "_utc_now", c)
    return c


@pytest.fixture
def client(clock):
    from app.main import app
    c = TestClient(app)
    for agent_id in ("coder", "lead-agent"):
        r = c.post("/agents", json={"agent_id": agent_id,
                                    "name": agent_id,
                                    "endpoint": f"http://{agent_id}"},
                   headers=ADMIN)
        assert r.status_code == 200, r.text
        admit_agent(c, "key-a", agent_id,
                    account_ref=f"dispatch-sub-{agent_id}")
    return c


def _add(client, task_id, **extra):
    r = client.post("/fleet/tasks",
                    json={"task_id": task_id, "title": "t", **extra},
                    headers=ADMIN)
    assert r.status_code == 200, r.text
    return r.json()


def _board(client):
    r = client.get("/fleet/board", headers=ADMIN)
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------- pure pins

def test_should_auto_claim_matrix():
    f = dispatch_auto.should_auto_claim
    # ordinary creation is not a dispatch: no opt-in, no claim
    assert f(assignee="coder") is False
    assert f(assignee="coder", auto_claim=False) is False
    assert f(assignee="coder", auto_claim=True) is True
    assert f(assignee="coder", category="ordinary",
             auto_claim=True) is True
    assert f(assignee="coder", category="payment",
             auto_claim=True) is False
    assert f(assignee="coder", category="r01",
             auto_claim=True) is False
    assert f(assignee=None, auto_claim=True) is False


def test_derive_member_state_mirrors_work_session_contract():
    d = dispatch_auto.derive_member_state
    fresh = NOW - timedelta(minutes=5)
    live = NOW + timedelta(minutes=30)
    dead = NOW - timedelta(minutes=1)
    assert d(heartbeat_status="working", heartbeat_at=fresh,
             lease_expires=live, held_attempt="T-1#1",
             now=NOW)["state"] == "working"
    # expiry / stale / malformed: unknown, never idle
    for kw in (dict(heartbeat_status="working", heartbeat_at=fresh,
                    lease_expires=dead, held_attempt="T-1#1"),
               dict(heartbeat_status="working",
                    heartbeat_at=NOW - timedelta(hours=2),
                    lease_expires=live, held_attempt="T-1#1"),
               dict(heartbeat_status="working", heartbeat_at="junk",
                    lease_expires=live, held_attempt="T-1#1"),
               dict(heartbeat_status="idle",
                    heartbeat_at=NOW - timedelta(hours=2))):
        out = d(now=NOW, **kw)
        assert out["state"] == "unknown" and out["alert"] is True
    assert d(heartbeat_status="idle", heartbeat_at=fresh,
             now=NOW)["state"] == "idle"
    # auto-claim window: live lease, no heartbeat yet -> working
    out = d(lease_expires=live, held_attempt="T-1#1", now=NOW)
    assert out == {"state": "working", "source": "auto-lease",
                   "alert": False}
    assert d(now=NOW)["state"] == "unknown"


def test_timeout_alerts_kinds_and_dedupe():
    tasks = [
        {"task_id": "T-1", "status": "in_progress", "holder": "coder",
         "current_attempt": "T-1#1",
         "lease_expires": (NOW - timedelta(minutes=2)).isoformat()},
        {"task_id": "T-2", "status": "pending_handoff",
         "assignee": "coder",
         "handoff_at": (NOW - timedelta(minutes=11)).isoformat()},
        {"task_id": "T-3", "status": "pending_handoff",
         "assignee": "coder",
         "handoff_at": (NOW - timedelta(minutes=9)).isoformat()},
    ]
    hbs = [{"role": "coder", "reported_status": "working",
            "attempt_id": "T-1#1",
            "at": (NOW - timedelta(hours=1)).isoformat()}]
    alerts = dispatch_auto.timeout_alerts(tasks, hbs, now=NOW)
    assert [a["kind"] for a in alerts] == [
        "lease_expired", "pending_handoff_overdue",
        "heartbeat_overdue"]
    assert all(a["state"] == "unknown" for a in alerts)
    assert len({a["dedupe_key"] for a in alerts}) == 3


# ---------------------------------------------------------- wiring

def test_dispatch_auto_claims_ordinary_card(client, clock):
    t = _add(client, "T-100", assignee="coder", reviewer="lead-agent",
             auto_claim=True)
    assert t["status"] == "claimed"
    assert t["holder"] == "coder"
    assert t["current_attempt"] == "T-100#1"
    assert t["lease_minutes"] == 60
    b = _board(client)
    assert b["member_states"]["coder"]["state"] == "working"
    assert b["timeout_alerts"] == []


def test_ordinary_creation_keeps_pending_handoff(client):
    # No auto_claim flag: classic semantics, assignee preserved,
    # manual claim still works afterwards.
    t = _add(client, "T-106", assignee="coder", reviewer="lead-agent")
    assert t["status"] == "pending_handoff"
    assert t["assignee"] == "coder" and t["holder"] is None
    r = client.post("/fleet/tasks/T-106/claim", json={},
                    headers={"X-API-Key": "key-coder"})
    assert r.status_code == 200, r.text


def test_dispatch_never_auto_claims_payment_or_opt_out(client):
    t = _add(client, "T-101", assignee="coder", category="payment",
             auto_claim=True)
    assert t["status"] == "pending_handoff" and t["holder"] is None
    assert t["assignee"] == "coder"
    t = _add(client, "T-102", assignee="coder", auto_claim=False)
    assert t["status"] == "pending_handoff" and t["holder"] is None


def test_dispatch_unclaimable_deps_stays_pending(client):
    _add(client, "T-103")
    t = _add(client, "T-104", assignee="coder", depends_on=["T-103"],
             auto_claim=True)
    assert t["status"] == "pending_handoff" and t["holder"] is None


def test_board_alerts_after_lease_expiry(client, clock):
    _add(client, "T-105", assignee="coder", lease_minutes=30,
         auto_claim=True)
    clock.tick(minutes=31)
    b = _board(client)
    kinds = {a["kind"] for a in b["timeout_alerts"]}
    assert "lease_expired" in kinds
    assert all(a["state"] == "unknown" for a in b["timeout_alerts"])
    assert b["member_states"]["coder"]["state"] == "unknown"
