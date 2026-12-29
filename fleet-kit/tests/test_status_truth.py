"""Status-truth contract (docs/status-truth-contract.md).

Pulse reported-figures landing: unknown never renders idle/0,
stale keeps last-good with as-of, scope never inherits across
tenants, server generation stops old overwriting new.
"""
from datetime import datetime, timedelta, timezone

from app.status_truth import accept_newer, stable_for_etag, truth_envelope

NOW = datetime(2026, 12, 29, 18, 0, tzinfo=timezone.utc)


def env(**kw):
    base = dict(state="working", as_of=NOW - timedelta(minutes=5),
                tenant_id="t1", subject_type="member", subject_id="xuse",
                generation=3, source="fleet-heartbeat", now=NOW,
                stale_after_seconds=1800)
    base.update(kw)
    return truth_envelope(**base)


def test_reported_fresh():
    e = env()
    assert e["freshness"] == "reported" and e["state"] == "working"
    assert e["age_seconds"] == 300 and e["generation"] == 3
    assert e["scope"] == {"tenant_id": "t1", "subject_type": "member",
                          "subject_id": "xuse"}


def test_stale_keeps_last_good_with_as_of():
    e = env(as_of=NOW - timedelta(hours=2))
    assert e["freshness"] == "stale" and e["state"] == "working"
    assert e["as_of"] is not None and e["age_seconds"] == 7200


def test_unknown_never_idle_or_zero():
    for kw in (dict(state=""), dict(state="unknown"), dict(as_of=None),
               dict(as_of="garbage"), dict(reported=False),
               dict(as_of=NOW + timedelta(hours=1))):
        e = env(**kw)
        assert e["freshness"] == "unknown", kw
        assert e["state"] == "unknown", kw
        assert e["state"] not in ("idle", "0", "offline", "active")


def test_scopeless_report_not_mergeable():
    e = env(tenant_id="")
    assert e["scope"] is None and e["freshness"] == "reported"
    assert accept_newer(env(), e) is False


def test_legacy_generation_is_lowest():
    assert env(generation=0)["generation"] is None
    assert env(generation=None)["generation"] is None
    assert env(generation=True)["generation"] is None


def test_accept_newer_scope_and_generation():
    old = env(generation=3)
    assert accept_newer(old, env(generation=4)) is True
    assert accept_newer(old, env(generation=2)) is False
    assert accept_newer(old, env(generation=None)) is False
    # Switching tenant never inherits the old tenant's state.
    assert accept_newer(old, env(generation=99, tenant_id="t2")) is False
    assert accept_newer(old, env(generation=99, subject_id="wuse")) is False
    # Unknown candidate never overwrites a known last-good.
    assert accept_newer(old, env(state="")) is False
    # Equal generation: later as_of wins, replay tie keeps old.
    assert accept_newer(old, env(as_of=NOW - timedelta(minutes=1))) is True
    assert accept_newer(old, env()) is False
    # First known report replaces unknown/absent.
    assert accept_newer(env(state=""), old) is True
    assert accept_newer(None, old) is True


def test_etag_stable_strips_age():
    a = {"truth": env(), "items": [{"age_seconds": 1, "x": 2}]}
    b = {"truth": env(as_of=NOW - timedelta(minutes=5)), "items": [
        {"age_seconds": 999, "x": 2}]}
    assert stable_for_etag(a)["items"] == [{"x": 2}]
    assert "age_seconds" not in stable_for_etag(a)["truth"]


def test_heartbeat_generation_increments_and_persists():
    from octopus.fleet import Board
    from octopus.fleet.models import AgentStatus
    from octopus.fleet.store import _dec_board, _enc_board
    board = Board()
    board.heartbeat("xuse", AgentStatus.IDLE)
    assert board.status_table["xuse"].generation == 1
    board.heartbeat("xuse", AgentStatus.IDLE)
    assert board.status_table["xuse"].generation == 2
    board2 = Board()
    _dec_board(board2, _enc_board(board))
    assert board2.status_table["xuse"].generation == 2
    assert board2.status_table["xuse"].reported is True


def test_malformed_heartbeat_row_is_unknown_not_fresh_idle():
    from octopus.fleet import Board
    from octopus.fleet.store import _dec_board, _enc_board
    board = Board()
    _dec_board(board, {"status_table": {"xuse": {
        "role": "xuse", "status": "bogus", "at": "garbage",
        "attempt_id": None, "lease_expires": None, "progress": ""}}})
    hb = board.status_table["xuse"]
    assert hb.reported is False
    from app import fleet as fleet_service
    view = fleet_service.heartbeat_view(hb, NOW, "t1")
    assert view["status"] == "unknown"
    assert view["presence_state"] == "unknown"
    assert view["status_truth"]["freshness"] == "unknown"
    assert view["at"] is None and view["progress"] == ""


def test_heartbeat_view_stale_and_online():
    from app import fleet as fleet_service
    from octopus.fleet.models import AgentStatus, Heartbeat
    fresh = Heartbeat("xuse", AgentStatus.WORKING, "T-1#1",
                      NOW - timedelta(minutes=5), None, "doing",
                      generation=7)
    view = fleet_service.heartbeat_view(fresh, NOW, "t1")
    assert view["presence_state"] == "online"
    assert view["status_truth"]["freshness"] == "reported"
    assert view["generation"] == 7
    old = Heartbeat("xuse", AgentStatus.IDLE, None,
                    NOW - timedelta(hours=3), None, "", generation=7)
    view = fleet_service.heartbeat_view(old, NOW, "t1")
    assert view["presence_state"] == "stale"
    assert view["status"] == "idle"  # last-good, labelled stale
    assert view["status_truth"]["freshness"] == "stale"
    assert view["status_truth"]["as_of"] is not None


def test_home_unknown_status_not_active():
    from app.home_workbench import derive_home_view
    view, reason = derive_home_view(
        {"status": "bogus", "conclusion": None, "unresolved": []}, "user")
    assert view == "unknown" and "未知" in reason
    view, _ = derive_home_view(
        {"status": "", "conclusion": None, "unresolved": []}, "user")
    assert view == "unknown"
