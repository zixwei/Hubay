"""Work-session lease (2026-12-30): off-board work auto-busy,
timeout unknown, never idle.

Root cause pinned here: splitting/PR work has no card attempt, the
manual status file expired into a watch-sent idle, and a fresh
keepalive flipped an expired working report back to online/idle --
members showed idle while working.
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from conftest import admit_agent
from fastapi.testclient import TestClient

from app.identity.keyhash import hash_key, hash_key_map
from app.main import app
from app.status_truth import work_session_state

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import agent_connect as ac  # noqa: E402

NOW = datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    db_path = tmp_path / "work-session.db"
    monkeypatch.setenv("AI_FLEET_DB", f"sqlite:///{db_path}")
    monkeypatch.setenv(
        "AI_FLEET_TENANT_API_KEYS",
        json.dumps(hash_key_map({"tenant-key-a": "tenant-a"})),
    )
    monkeypatch.setenv(
        "AI_FLEET_AGENT_API_KEYS",
        json.dumps(hash_key_map({
            "key-worker": {"agent_id": "worker-a", "tenant_id": "tenant-a"},
        })),
    )
    monkeypatch.setenv("AI_FLEET_OPERATOR_API_KEY", hash_key("operator-key"))
    import app.config as config
    config.DATABASE_PATH = str(db_path)
    from app import storage as db
    db.init_db()
    yield


TENANT = {"X-API-Key": "tenant-key-a"}
WORKER = {"X-API-Key": "key-worker"}


def test_work_session_state_matrix():
    live = NOW + timedelta(minutes=15)
    past = NOW - timedelta(minutes=1)
    assert work_session_state(status="working", as_of=NOW,
                              lease_expires=live, now=NOW) == "working"
    # Lease expiry is unknown, never idle.
    assert work_session_state(
        status="working", as_of=NOW - timedelta(minutes=20),
        lease_expires=past, now=NOW) == "unknown"
    # Legacy row, no lease: freshness window alone, then unknown.
    assert work_session_state(status="working", as_of=NOW,
                              lease_expires=None, now=NOW) == "working"
    assert work_session_state(
        status="working", as_of=NOW - timedelta(hours=2),
        lease_expires=None, now=NOW) == "unknown"
    # Only an explicit fresh idle/done releases.
    assert work_session_state(status="idle", as_of=NOW,
                              lease_expires=None, now=NOW) == "idle"
    assert work_session_state(status="done", as_of=NOW,
                              lease_expires=None, now=NOW) == "done"
    assert work_session_state(
        status="idle", as_of=NOW - timedelta(hours=2),
        lease_expires=None, now=NOW) == "unknown"
    # Malformed evidence is unknown.
    for bad in (None, "", "lost", "bogus"):
        assert work_session_state(status=bad, as_of=NOW,
                                  lease_expires=live,
                                  now=NOW) == "unknown"
    assert work_session_state(status="working", as_of="garbage",
                              lease_expires=live, now=NOW) == "unknown"


def test_board_working_heartbeat_starts_and_releases_lease():
    from octopus.fleet.board import Board
    from octopus.fleet.constants import WORK_SESSION_LEASE
    from octopus.fleet.models import AgentStatus

    clock = [NOW]
    board = Board(clock=lambda: clock[0])
    hb = board.heartbeat("worker-a", AgentStatus.WORKING,
                         progress="处理主人任务")
    assert hb.lease_expires == NOW + WORK_SESSION_LEASE
    # Renewal extends from the new beat, not the first.
    clock[0] = NOW + timedelta(minutes=10)
    hb = board.heartbeat("worker-a", AgentStatus.WORKING,
                         progress="处理主人任务")
    assert hb.lease_expires == clock[0] + WORK_SESSION_LEASE
    # Explicit idle releases; no lease rides the idle row.
    hb = board.heartbeat("worker-a", AgentStatus.IDLE)
    assert hb.lease_expires is None


def test_heartbeat_view_expired_session_unknown_not_lease_expired():
    from app import fleet as fleet_service
    from octopus.fleet.models import AgentStatus, Heartbeat

    expired = Heartbeat(
        "worker-a", AgentStatus.WORKING, None,
        NOW - timedelta(minutes=20), NOW - timedelta(minutes=5),
        "处理主人任务", generation=3)
    view = fleet_service.heartbeat_view(expired, NOW, "tenant-a")
    assert view["work_session_state"] == "unknown"
    assert view["presence_state"] == "unknown"
    assert view["lease_expired"] is False

    # Card-attempt lease expiry keeps its reclaimable token.
    card = Heartbeat(
        "worker-a", AgentStatus.WORKING, "T-1#1",
        NOW - timedelta(hours=2), NOW - timedelta(hours=1),
        "doing", generation=3)
    view = fleet_service.heartbeat_view(card, NOW, "tenant-a")
    assert view["lease_expired"] is True
    assert view["presence_state"] == "lease_expired"


def test_registry_expired_session_unknown_despite_fresh_keepalive():
    from app import registry
    from octopus.fleet.models import AgentStatus, Heartbeat

    real_now = datetime.now(timezone.utc)
    hb = Heartbeat(
        "worker-a", AgentStatus.WORKING, None,
        real_now - timedelta(minutes=20),
        real_now - timedelta(minutes=5), "处理主人任务", generation=3)
    board = SimpleNamespace(status_table={"worker-a": hb}, tasks={})
    row = {"agent_id": "worker-a", "tenant_id": "tenant-a",
           "last_seen_at": real_now.isoformat()}
    registry._enrich_presence(row, board=board)
    assert row["presence"] == "online"  # watcher alive
    assert row["work_session_state"] == "unknown"
    assert row["presence_state"] == "unknown"  # never online/idle


def test_agents_row_carries_live_work_session():
    client = TestClient(app)
    assert client.post("/agents", json={
        "agent_id": "worker-a", "name": "worker-a",
        "endpoint": "http://worker-a.local"},
        headers=TENANT).status_code == 200
    admit_agent(client, "tenant-key-a", "worker-a",
                account_ref="test-sub-worker-a")
    r = client.post("/agents/worker-a/heartbeat", json={
        "status": "working", "progress": "处理主人任务"}, headers=WORKER)
    assert r.status_code == 200, r.text
    rows = [a for a in client.get("/agents", headers=TENANT).json()
            if a["agent_id"] == "worker-a"]
    assert len(rows) == 1
    assert rows[0]["work_session_state"] == "working"
    assert rows[0]["work_session_lease_expires_at"]
    assert rows[0]["presence_state"] == "online"
    # Explicit idle releases the session.
    assert client.post("/agents/worker-a/heartbeat", json={
        "status": "idle"}, headers=WORKER).status_code == 200
    rows = [a for a in client.get("/agents", headers=TENANT).json()
            if a["agent_id"] == "worker-a"]
    assert rows[0]["work_session_state"] == "idle"
    assert rows[0]["work_session_lease_expires_at"] is None


def test_watch_delivery_auto_marks_busy(tmp_path, monkeypatch):
    calls = []
    responses = iter([
        (200, {"events": [{"delivery_id": "dlv-1"}], "next_cursor": 1}),
        (200, {"ok": True}),   # heartbeat before ack: bare keepalive
        (200, {"ok": True}),   # ack
        (200, {"events": [], "next_cursor": 2}),
        (200, {"ok": True}),   # heartbeat: auto busy (one beat)
        (200, {"events": [], "next_cursor": 3}),
        (200, {"ok": True}),   # heartbeat: bare, no lease renewal
        (200, {"events": [], "next_cursor": 4}),
        (200, {"ok": True}),   # heartbeat: bare again
        (401, {"detail": "revoked"}),
    ])

    def fake_request(method, path, body=None, hub=None, key=None,
                     timeout=30):
        calls.append((method, path, body))
        return next(responses)

    monkeypatch.setattr(ac, "request", fake_request)
    monkeypatch.setattr(ac, "_watch_sleep", lambda s: None)
    monkeypatch.setattr(ac, "AGENT_ID", "worker-a")
    args = SimpleNamespace(
        wait=25, since=0, limit=50, ack=True, loop=True,
        mark_working=False, status_file=None, status_max_age=1800)
    assert ac.cmd_watch(args) == 1
    heartbeats = [b for _m, path, b in calls if path.endswith("/heartbeat")]
    assert heartbeats[0] == {}
    assert heartbeats[1] == {"status": "working",
                             "progress": "处理主人任务"}
    # B2 #574 timing pin: exactly one working beat per dispatch;
    # later cycles are bare keepalive so the server 15m lease is
    # not renewed into ~30m of displayed busy.
    assert heartbeats[2:] == [{}, {}]
    assert sum(1 for b in heartbeats if b.get("status") == "working") == 1


def test_watch_explicit_idle_file_wins_over_auto_busy(tmp_path, monkeypatch):
    p = tmp_path / "status.json"
    p.write_text(json.dumps({"status": "idle"}), encoding="utf-8")
    calls = []
    responses = iter([
        (200, {"events": [{"delivery_id": "dlv-1"}], "next_cursor": 1}),
        (200, {"ok": True}),
        (200, {"ok": True}),
        (200, {"events": [], "next_cursor": 2}),
        (200, {"ok": True}),
        (401, {"detail": "revoked"}),
    ])

    def fake_request(method, path, body=None, hub=None, key=None,
                     timeout=30):
        calls.append((method, path, body))
        return next(responses)

    monkeypatch.setattr(ac, "request", fake_request)
    monkeypatch.setattr(ac, "_watch_sleep", lambda s: None)
    monkeypatch.setattr(ac, "AGENT_ID", "worker-a")
    args = SimpleNamespace(
        wait=25, since=0, limit=50, ack=True, loop=True,
        mark_working=False, status_file=str(p), status_max_age=1800)
    assert ac.cmd_watch(args) == 1
    heartbeats = [b for _m, path, b in calls if path.endswith("/heartbeat")]
    assert heartbeats == [{"status": "idle", "progress": ""}] * 2
