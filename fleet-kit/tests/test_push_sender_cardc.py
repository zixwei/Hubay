"""Push plugin card C: token table + mock sender skeleton.

Covers register/refresh/unregister, tenant isolation, token never
echoed, 90-day expiry purge, 10-device cap evicting the
least-recently-seen, 60s throttle/coalesce, data-only payload (no
title/body/sender), default-off zero behavior, the outbound check
on the mock sender, and the UNREGISTERED delete seam. No real FCM:
the sender is a mock and records payload + token hash only.
"""
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import config, push_sender, registry
from app import storage as db
from app.identity.keyhash import hash_key_map
from app.main import app

TENANT = {"X-API-Key": "key-a"}
TENANT_B = {"X-API-Key": "key-b"}
AGENT_A = {"X-API-Key": "agent-key-a"}
TOKEN = "fcm-token-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
NOW = datetime(2026, 12, 28, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    config.DATABASE_PATH = str(tmp_path / "fleet.db")
    db.init_db()
    monkeypatch.setenv("AI_FLEET_TENANT_API_KEYS", json.dumps(
        hash_key_map({"key-a": "tenant-a", "key-b": "tenant-b"})))
    monkeypatch.setenv(
        "AI_FLEET_AGENT_API_KEYS",
        json.dumps(hash_key_map(
            {"agent-key-a": {"agent_id": "agent-a",
                             "tenant_id": "tenant-a"}})))
    registry.register_agent("tenant-a", "agent-a", "A", "http://a", [])
    registry.approve_agent("tenant-a", "agent-a")
    monkeypatch.setattr(config, "PUSH_PLUGIN_ENABLED", False)
    push_sender.dispatcher.reset_for_tests()
    yield
    push_sender.dispatcher.reset_for_tests()


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setattr(config, "PUSH_PLUGIN_ENABLED", True)


def register(client, device="dev-1", token=TOKEN, headers=TENANT, **kw):
    body = {"device_id": device, "platform": "android",
            "token": token, "app_version": "0.1.102", **kw}
    return client.post("/push/devices", json=body, headers=headers)


def rows():
    with db.connect() as conn:
        return conn.execute(
            "SELECT tenant_id, user_id, device_id, token "
            "FROM push_device_tokens ORDER BY device_id").fetchall()


# -- default off: zero behavior -------------------------------------

def test_default_off_register_is_noop_and_notify_sends_nothing():
    with TestClient(app) as client:
        r = client.get("/push/status", headers=TENANT)
        assert r.json()["enabled"] is False
        # Card D: default sender is real FCM, fail-closed without a
        # vault credential (no mock fallback).
        assert r.json()["sender"] == "fcm"
        assert r.json()["credential_configured"] is False
        r = register(client)
        assert r.status_code == 201, r.text
        assert r.json()["registered"] is False
        assert r.json()["status"] == "push_plugin_disabled"
        assert rows() == []
        assert client.get("/push/devices",
                          headers=TENANT).json()["devices"] == []
    result = push_sender.dispatcher.notify(
        "tenant-a", "owner", "task_assigned", task_id="t1")
    assert result == {"status": "push_plugin_disabled", "sent": 0}


def test_unregister_works_while_disabled(enabled, monkeypatch):
    with TestClient(app) as client:
        assert register(client).json()["registered"] is True
        monkeypatch.setattr(config, "PUSH_PLUGIN_ENABLED", False)
        r = client.delete("/push/devices/dev-1", headers=TENANT)
        assert r.status_code == 200, r.text
        assert rows() == []


# -- register / refresh / unregister --------------------------------

def test_register_refresh_unregister_and_token_never_echoed(enabled):
    with TestClient(app) as client:
        r = register(client)
        assert r.status_code == 201, r.text
        assert r.json()["registered"] is True
        assert TOKEN not in r.text
        assert r.json()["token_hash"] == \
            push_sender.token_tail_hash(TOKEN)
        created = rows()
        assert created[0][1] == "owner"

        new_token = "fcm-token-BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB"
        r = register(client, token=new_token)
        assert r.json()["registered"] is True
        assert TOKEN not in r.text and new_token not in r.text
        assert len(rows()) == 1
        assert rows()[0][3] == new_token

        devices = client.get("/push/devices",
                             headers=TENANT).json()["devices"]
        assert [d["device_id"] for d in devices] == ["dev-1"]
        assert new_token not in json.dumps(devices)

        r = client.delete("/push/devices/dev-1", headers=TENANT)
        assert r.json()["deleted"] is True
        assert rows() == []
        assert client.delete(
            "/push/devices/dev-1", headers=TENANT).status_code == 404


def test_tenant_isolation_and_user_from_credential(enabled):
    with TestClient(app) as client:
        assert register(client).json()["registered"] is True
        # Cross-tenant: invisible, undeletable.
        assert client.get("/push/devices",
                          headers=TENANT_B).json()["devices"] == []
        assert client.delete("/push/devices/dev-1",
                             headers=TENANT_B).status_code == 404
        # Agent key registers as itself, not as the owner.
        r = register(client, device="dev-agent", headers=AGENT_A)
        assert r.json()["registered"] is True
        assert {row[1] for row in rows()} == {"owner", "agent-a"}
        # Body user_id cannot spoof another user.
        r = register(client, device="dev-x", user_id="agent-a")
        assert r.status_code == 403
        # Same device_id owned by another user in the tenant: 409,
        # never silently taken over.
        r = register(client, device="dev-1", headers=AGENT_A)
        assert r.status_code == 409
        # No key: 401.
        assert client.get("/push/devices").status_code == 401


def test_register_validation(enabled):
    with TestClient(app) as client:
        assert register(client, platform="windows").status_code == 400
        for bad in ([], {}, 1, True, None):
            assert register(client, platform=bad).status_code == 400
        assert register(client, token="").status_code == 400
        assert register(client, device="has space").status_code == 400
        assert rows() == []


# -- lifecycle: 90-day purge, 10-device cap --------------------------

def test_expired_tokens_purged_after_90_days(enabled):
    old = NOW - timedelta(days=91)
    fresh = NOW - timedelta(days=89)
    push_sender.register_token("tenant-a", "owner", "dev-old",
                               "android", TOKEN, now=old)
    push_sender.register_token("tenant-a", "owner", "dev-fresh",
                               "ios", TOKEN, now=fresh)
    assert push_sender.cleanup_expired(now=NOW) == 1
    assert [row[2] for row in rows()] == ["dev-fresh"]


def test_device_cap_evicts_least_recently_seen(enabled):
    for i in range(10):
        push_sender.register_token(
            "tenant-a", "owner", f"dev-{i}", "android", TOKEN,
            now=NOW + timedelta(minutes=i))
    result = push_sender.register_token(
        "tenant-a", "owner", "dev-new", "web", TOKEN,
        now=NOW + timedelta(hours=1))
    assert result["evicted_device_id"] == "dev-0"
    devices = {row[2] for row in rows()}
    assert len(devices) == 10
    assert "dev-0" not in devices and "dev-new" in devices
    # Refreshing an existing device at the cap evicts nobody.
    result = push_sender.register_token(
        "tenant-a", "owner", "dev-new", "web", TOKEN,
        now=NOW + timedelta(hours=2))
    assert result["evicted_device_id"] is None
    assert len(rows()) == 10


def test_unregistered_feedback_deletes_row(enabled):
    push_sender.register_token("tenant-a", "owner", "dev-1",
                               "android", TOKEN, now=NOW)
    assert push_sender.handle_provider_feedback(
        "tenant-a", "dev-1", "UNAVAILABLE") is False
    assert len(rows()) == 1
    # Stale failure for an already-refreshed token must not delete
    # the fresh row.
    assert push_sender.handle_provider_feedback(
        "tenant-a", "dev-1", "UNREGISTERED",
        token="stale-old-token") is False
    assert len(rows()) == 1
    assert push_sender.handle_provider_feedback(
        "tenant-a", "dev-1", "UNREGISTERED", token=TOKEN) is True
    assert rows() == []


# -- payload + throttle + mock sender --------------------------------

def test_data_only_payload_has_no_content():
    payload = push_sender.build_data_payload(
        "group_mention", task_id="t1", group_id="g1", count=3)
    assert payload == {"reason": "group_mention", "count": "3",
                       "task_id": "t1", "group_id": "g1"}
    for forbidden in ("title", "body", "text", "sender", "excerpt"):
        assert forbidden not in payload
    with pytest.raises(ValueError):
        push_sender.build_data_payload("marketing_blast")
    with pytest.raises(ValueError):
        push_sender.build_data_payload("message", count=0)


def test_throttle_coalesces_within_60s_then_flushes(enabled):
    push_sender.register_token("tenant-a", "owner", "dev-1",
                               "android", TOKEN)
    clock = [1000.0]
    # Resolver injected: tests must not depend on live DNS (a
    # fake-IP proxy resolver would make the outbound check refuse
    # the real FCM hostname).
    sender = push_sender.MockPushSender(
        resolver=lambda host: ["142.250.72.14"])
    dispatcher = push_sender.PushDispatcher(
        sender=sender, clock=lambda: clock[0])

    first = dispatcher.notify("tenant-a", "owner", "task_assigned",
                              task_id="t1")
    assert first["status"] == "sent" and first["sent"] == 1

    clock[0] += 10
    merged = dispatcher.notify("tenant-a", "owner", "message",
                               task_id="t2", count=2)
    assert merged["status"] == "coalesced"
    assert merged["pending_count"] == 2
    clock[0] += 10
    merged = dispatcher.notify("tenant-a", "owner", "message",
                               task_id="t3")
    assert merged["pending_count"] == 3
    assert len(dispatcher.sender.sent) == 1

    # Window not over: flush is a no-op. Past 60s: one merged send.
    assert dispatcher.flush_due() == []
    clock[0] += 41
    flushed = dispatcher.flush_due()
    assert len(flushed) == 1 and flushed[0]["sent"] == 1
    assert len(dispatcher.sender.sent) == 2
    payload = dispatcher.sender.sent[1]["payload"]
    assert payload == {"reason": "message", "count": "3",
                       "task_id": "t3"}
    assert TOKEN not in json.dumps(dispatcher.sender.sent)


def test_mock_sender_runs_outbound_check():
    sender = push_sender.MockPushSender(
        endpoint="https://169.254.169.254/latest/meta-data")
    with pytest.raises(push_sender.PushProviderError) as exc:
        sender.send(TOKEN, {"reason": "message", "count": "1"})
    assert exc.value.code.startswith("outbound_rejected:")
    assert sender.sent == []

    ok = push_sender.MockPushSender(
        resolver=lambda host: ["142.250.72.14"])
    record = ok.send(TOKEN, {"reason": "message", "count": "1"})
    assert record["status"] == "mock_sent"
    assert TOKEN not in json.dumps(ok.sent)


def test_dispatch_unregistered_sender_deletes_token(enabled):
    push_sender.register_token("tenant-a", "owner", "dev-1",
                               "android", TOKEN)

    class DeadSender:
        def send(self, token, payload):
            raise push_sender.PushProviderError("UNREGISTERED")

    dispatcher = push_sender.PushDispatcher(sender=DeadSender())
    result = dispatcher.notify("tenant-a", "owner", "message",
                               task_id="t1")
    assert result["sent"] == 0
    assert result["errors"][0]["token_deleted"] is True
    assert rows() == []


def test_notify_after_window_merges_pending_without_flush(enabled):
    push_sender.register_token("tenant-a", "owner", "dev-1",
                               "android", TOKEN)
    clock = [2000.0]
    sender = push_sender.MockPushSender(
        resolver=lambda host: ["142.250.72.14"])
    dispatcher = push_sender.PushDispatcher(
        sender=sender, clock=lambda: clock[0])
    first = dispatcher.notify("tenant-a", "owner", "task_assigned",
                              task_id="t1")
    assert first["status"] == "sent"
    clock[0] += 10
    dispatcher.notify("tenant-a", "owner", "message",
                      task_id="t2", count=2)
    clock[0] += 10
    merged = dispatcher.notify("tenant-a", "owner", "message",
                               task_id="t3")
    assert merged["pending_count"] == 3
    # Past the window, notify arrives before flush_due(): the
    # coalesced pending must merge into this dispatch, not vanish.
    clock[0] += 41
    result = dispatcher.notify("tenant-a", "owner", "fleet_urgent",
                               task_id="t4")
    assert result["status"] == "sent" and result["sent"] == 1
    assert len(dispatcher.sender.sent) == 2
    payload = dispatcher.sender.sent[1]["payload"]
    assert payload == {"reason": "fleet_urgent", "count": "4",
                       "task_id": "t4"}
    assert dispatcher.flush_due() == []
