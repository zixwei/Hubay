"""Busy/idle on the keepalive channel (2026-12-28 members all idle).

Watch loops only POST /agents/{id}/heartbeat; status_table was only
written by POST /fleet/heartbeat, so nobody fed the frontend derive.
HeartbeatIn now accepts optional status/progress/attempt_id:
enum+length+pattern validated (422), ownership enforced (403 other
agent; attempt not held = 200 + heartbeat_status_rejected, keepalive
never blocked), old clients (no status) unchanged.
"""
import json
import os
import sys
import time
from types import SimpleNamespace

import pytest
from conftest import admit_agent
from fastapi.testclient import TestClient

from app.identity.keyhash import hash_key, hash_key_map
from app.main import app

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import agent_connect as ac  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    db_path = tmp_path / "hb-status.db"
    monkeypatch.setenv("AI_FLEET_DB", f"sqlite:///{db_path}")
    monkeypatch.setenv(
        "AI_FLEET_TENANT_API_KEYS",
        json.dumps(hash_key_map({"tenant-key-a": "tenant-a"})),
    )
    monkeypatch.setenv(
        "AI_FLEET_AGENT_API_KEYS",
        json.dumps(hash_key_map({
            "key-worker": {"agent_id": "worker-a", "tenant_id": "tenant-a"},
            "key-other": {"agent_id": "other-a", "tenant_id": "tenant-a"},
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
OTHER = {"X-API-Key": "key-other"}


def _setup(client):
    for aid in ("worker-a", "other-a"):
        assert client.post("/agents", json={
            "agent_id": aid, "name": aid,
            "endpoint": f"http://{aid}.local"}, headers=TENANT).status_code == 200
        admit_agent(client, "tenant-key-a", aid,
                    account_ref=f"test-sub-{aid}")


def _row(client, aid="worker-a"):
    r = client.get("/agents", headers=TENANT)
    assert r.status_code == 200
    rows = [a for a in r.json() if a["agent_id"] == aid]
    assert len(rows) == 1
    return rows[0]


def test_keepalive_with_status_writes_status_table():
    client = TestClient(app)
    _setup(client)
    # Main-chat busy: generic label, no attempt (board rule).
    r = client.post("/agents/worker-a/heartbeat", json={
        "status": "working", "progress": "处理主人任务"}, headers=WORKER)
    assert r.status_code == 200, r.text
    assert r.json()["heartbeat_status"] == "working"
    row = _row(client)
    assert row["heartbeat_status"] == "working"
    assert row["heartbeat_progress"] == "处理主人任务"
    assert row["heartbeat_at"]

    r = client.post("/agents/worker-a/heartbeat", json={
        "status": "idle"}, headers=WORKER)
    assert r.status_code == 200
    assert _row(client)["heartbeat_status"] == "idle"


def test_old_client_keepalive_unchanged_and_does_not_clear_status():
    client = TestClient(app)
    _setup(client)
    client.post("/agents/worker-a/heartbeat", json={
        "status": "working", "progress": "处理主人任务"}, headers=WORKER)
    # Old client: empty body and no body at all (regression pin).
    assert client.post("/agents/worker-a/heartbeat", json={},
                       headers=WORKER).status_code == 200
    assert client.post("/agents/worker-a/heartbeat",
                       headers=WORKER).status_code == 200
    # progress/attempt without status are ignored, not an error.
    assert client.post("/agents/worker-a/heartbeat", json={
        "progress": "orphan", "attempt_id": "T-001#1"},
        headers=WORKER).status_code == 200
    row = _row(client)
    assert row["heartbeat_status"] == "working"
    assert row["heartbeat_progress"] == "处理主人任务"


def test_heartbeat_status_validation_and_ownership():
    client = TestClient(app)
    _setup(client)
    # Enum: lost/nope rejected at the schema (422), never stored.
    for bad in ("lost", "nope", "WORKING", ""):
        r = client.post("/agents/worker-a/heartbeat", json={
            "status": bad}, headers=WORKER)
        assert r.status_code == 422, (bad, r.text)
    # Length: progress capped at 500.
    r = client.post("/agents/worker-a/heartbeat", json={
        "status": "idle", "progress": "x" * 501}, headers=WORKER)
    assert r.status_code == 422
    # Attempt pattern.
    r = client.post("/agents/worker-a/heartbeat", json={
        "status": "idle", "attempt_id": "not an attempt"}, headers=WORKER)
    assert r.status_code == 422
    # Ownership: cannot heartbeat (or report status) for another agent.
    r = client.post("/agents/worker-a/heartbeat", json={
        "status": "idle"}, headers=OTHER)
    assert r.status_code == 403
    # Attempt ownership: working on an attempt I do not hold, working
    # with free-text progress but no attempt, blocked without attempt:
    # status rejected (409 marker) but keepalive still 200 with the
    # full heartbeat body -- pending/batched must not be blocked
    # behind a stale status file (wuse B-STATUS-REJECT-COUPLES).
    for body in ({"status": "working", "attempt_id": "T-999#1",
                  "progress": "mine?"},
                 {"status": "working", "progress": "free text busy"},
                 {"status": "blocked"}):
        r = client.post("/agents/worker-a/heartbeat", json=body,
                        headers=WORKER)
        assert r.status_code == 200, r.text
        got = r.json()
        assert got["heartbeat_status_rejected"]["code"] == 409, got
        assert "pending_deliveries" in got and "batched_wakes" in got
        assert got.get("heartbeat_status") is None
    # Rejected status never stored.
    assert _row(client).get("heartbeat_status") in (None, "idle")
    # Recovery ack + unheld attempt still acks (reconnected fields
    # ride the same heartbeat and must not be lost to the rejection).
    r = client.post("/agents/worker-a/heartbeat", json={
        "reconnected": True, "reconnect_event_id": "evt-1",
        "status": "working", "attempt_id": "T-999#1",
        "progress": "mine?"}, headers=WORKER)
    assert r.status_code == 200, r.text
    assert r.json()["heartbeat_status_rejected"]["code"] == 409


# ---- status-file (script side) ----

def _write(path, obj):
    path.write_text(json.dumps(obj), encoding="utf-8")
    return str(path)


def test_status_file_three_states(tmp_path):
    p = tmp_path / "status.json"
    # Missing / bad JSON / invalid status: keepalive only (None).
    assert ac._read_status_file(str(p), 1800) is None
    p.write_text("{bad json", encoding="utf-8")
    assert ac._read_status_file(str(p), 1800) is None
    assert ac._read_status_file(
        _write(p, {"status": "lost"}), 1800) is None
    assert ac._read_status_file(None, 1800) is None
    # Valid: progress capped, attempt kept only when well-formed.
    got = ac._read_status_file(_write(p, {
        "status": "working", "progress": "x" * 600,
        "attempt_id": "T-001#2"}), 1800)
    assert got == {"status": "working", "progress": "x" * 500,
                   "attempt_id": "T-001#2"}
    got = ac._read_status_file(_write(p, {
        "status": "idle", "attempt_id": "bogus"}), 1800)
    assert got == {"status": "idle", "progress": ""}


def test_status_file_expiry(tmp_path):
    p = tmp_path / "status.json"
    now = time.time()
    # updated_at older than max-age: expired, not reported.
    _write(p, {"status": "working", "progress": "处理主人任务",
               "updated_at": now - 3600})
    assert ac._read_status_file(str(p), 1800, now=now) is None
    # Fresh updated_at wins even if mtime is old.
    _write(p, {"status": "working", "progress": "处理主人任务",
               "updated_at": now - 60})
    os.utime(p, (now - 7200, now - 7200))
    assert ac._read_status_file(str(p), 1800, now=now)["status"] == "working"
    # No updated_at: mtime decides.
    _write(p, {"status": "idle"})
    os.utime(p, (now - 3600, now - 3600))
    assert ac._read_status_file(str(p), 1800, now=now) is None
    # ISO8601 updated_at accepted.
    from datetime import datetime, timezone
    _write(p, {"status": "idle",
               "updated_at": datetime.fromtimestamp(
                   now - 30, timezone.utc).isoformat()})
    assert ac._read_status_file(str(p), 1800, now=now)["status"] == "idle"


def test_watch_reports_status_file_then_unknown_on_expiry(
        tmp_path, monkeypatch):
    p = tmp_path / "status.json"
    _write(p, {"status": "working", "progress": "处理主人任务"})
    calls = []
    responses = iter([
        (200, {"events": [], "next_cursor": 1}),   # watch cycle 1
        (200, {"ok": True}),                        # heartbeat working
        (200, {"events": [], "next_cursor": 2}),   # watch cycle 2
        (200, {"ok": True}),                        # bare keepalive
        (401, {"detail": "revoked"}),               # stop loop
    ])

    def fake_request(method, path, body=None, hub=None, key=None,
                     timeout=30):
        calls.append((method, path, body))
        if path.startswith("/deliveries/watch") and len(calls) > 2:
            # File expires between cycles (session crashed).
            _write(p, {"status": "working", "progress": "处理主人任务",
                       "updated_at": time.time() - 7200})
        return next(responses)

    monkeypatch.setattr(ac, "request", fake_request)
    monkeypatch.setattr(ac, "_watch_sleep", lambda s: None)
    monkeypatch.setattr(ac, "AGENT_ID", "worker-a")
    args = SimpleNamespace(
        wait=25, since=0, limit=50, ack=False, loop=True,
        mark_working=False, status_file=str(p), status_max_age=1800)
    assert ac.cmd_watch(args) == 1  # fatal 401 exit
    heartbeats = [b for m, path, b in calls if path.endswith("/heartbeat")]
    assert heartbeats[0] == {"status": "working",
                             "progress": "处理主人任务"}
    # Expiry is unknown, never idle: bare keepalive only, the server
    # work-session lease expires on its own clock.
    assert heartbeats[1] == {}


def test_status_file_nonobject_matrix_never_raises(tmp_path):
    # wuse B-STATUS-NONOBJECT-CRASH: list/dict status hit the
    # frozenset membership test unhashable and killed watch.
    p = tmp_path / "status.json"
    for bad in (["working"], {"s": "working"}, 1, True, None, 1.5):
        assert ac._read_status_file(
            _write(p, {"status": bad}), 1800) is None, bad
    for top in (["working"], "working", 1, True, None):
        assert ac._read_status_file(_write(p, top), 1800) is None, top


def test_status_file_expiry_bypass_matrix(tmp_path):
    # wuse B-STATUS-EXPIRY-BYPASS: NaN/Infinity/far-future updated_at
    # with an old mtime must not report working forever.
    p = tmp_path / "status.json"
    now = time.time()
    for stamp in (float("nan"), float("inf"), float("-inf"),
                  now + 10 * 365 * 86400, True, [now], {"t": now}):
        _write(p, {"status": "working", "progress": "处理主人任务",
                   "updated_at": stamp})
        os.utime(p, (now - 7200, now - 7200))
        assert ac._read_status_file(str(p), 1800, now=now) is None, stamp
    # Far-future stamp with a fresh mtime: mtime decides (fresh file
    # is a live session), small clock skew tolerated.
    _write(p, {"status": "working", "updated_at": now + 86400})
    assert ac._read_status_file(str(p), 1800, now=now)["status"] == "working"
    _write(p, {"status": "working", "updated_at": now + 120})
    os.utime(p, (now - 7200, now - 7200))
    assert ac._read_status_file(str(p), 1800, now=now)["status"] == "working"


def test_watch_recovery_ack_not_blocked_by_rejected_status(
        tmp_path, monkeypatch):
    # Script-side pin for B-STATUS-REJECT-COUPLES: recovery heartbeat
    # merged with a stale-attempt status gets 409, retry without
    # status acks and dequeues (old server behavior).
    p = tmp_path / "status.json"
    _write(p, {"status": "working", "progress": "mine?",
               "attempt_id": "T-999#1"})
    calls = []
    responses = iter([
        (503, {"detail": "down"}),                  # disconnect
        (200, {"events": [], "next_cursor": 1}),    # reconnect
        (409, {"detail": "attempt not held"}),      # merged rejected
        (200, {"ok": True}),                        # stripped ack
        (401, {"detail": "revoked"}),               # stop loop
    ])

    def fake_request(method, path, body=None, hub=None, key=None,
                     timeout=30):
        calls.append((method, path, body))
        return next(responses)

    monkeypatch.setattr(ac, "request", fake_request)
    monkeypatch.setattr(ac, "_watch_sleep", lambda s: None)
    monkeypatch.setattr(ac, "AGENT_ID", "worker-a")
    args = SimpleNamespace(
        wait=25, since=0, limit=50, ack=False, loop=True,
        mark_working=False, status_file=str(p), status_max_age=1800)
    assert ac.cmd_watch(args) == 1
    heartbeats = [b for m, path, b in calls if path.endswith("/heartbeat")]
    assert len(heartbeats) == 2
    assert heartbeats[0]["status"] == "working"
    assert heartbeats[0]["reconnected"] is True
    assert "status" not in heartbeats[1]
    assert heartbeats[1]["reconnected"] is True
    assert heartbeats[1]["reconnect_event_id"] == \
        heartbeats[0]["reconnect_event_id"]
