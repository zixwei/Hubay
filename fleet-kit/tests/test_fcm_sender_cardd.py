"""Push plugin card D: FCM HTTP v1 real sender, fail-closed.

No credential in hand and none registered: every test injects a
fake credential loader and a fake HTTP opener. Pins: credential
missing/malformed or plugin off = zero network I/O; OAuth2 JWT
exchange + access-token cache; data-only message shape (no
notification/body); UNREGISTERED deletes the token row while a
generic INVALID_ARGUMENT does not; 401 refreshes once; auth /
retryable / network errors keep the row; token and credential
never appear in logs or results; status endpoint honesty.
"""
import io
import json
import logging
import urllib.error

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app import config, fcm_sender, push_sender, registry
from app import storage as db
from app.identity.keyhash import hash_key_map
from app.main import app

TENANT = {"X-API-Key": "key-a"}
DEVICE_TOKEN = "fcm-device-token-abc123"
PAYLOAD = {"reason": "message", "count": "2", "task_id": "t-1"}


def _private_key_pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()).decode()


ACCOUNT = {
    "client_email": "fcm@hubay-349b5.iam.gserviceaccount.com",
    "private_key": _private_key_pem(),
    "project_id": "hubay-349b5",
    "token_uri": "https://oauth2.googleapis.com/token",
}


class FakeResponse(io.BytesIO):
    def __init__(self, status, payload):
        super().__init__(json.dumps(payload).encode())
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class FakeOpener:
    """Records requests; answers from a queue of (status, json) or
    an exception instance to raise."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.requests = []

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        status, payload = answer
        if status >= 400:
            raise urllib.error.HTTPError(
                request.full_url, status, "err", {},
                io.BytesIO(json.dumps(payload).encode()))
        return FakeResponse(status, payload)


def public_resolver(host):
    return ["142.250.72.14"]


def make_sender(opener, account=ACCOUNT):
    return fcm_sender.FcmPushSender(
        opener=opener, resolver=public_resolver,
        credential_loader=lambda tenant_id: account)


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    config.DATABASE_PATH = str(tmp_path / "fleet.db")
    db.init_db()
    monkeypatch.setenv("AI_FLEET_TENANT_API_KEYS", json.dumps(
        hash_key_map({"key-a": "tenant-a"})))
    registry.register_agent("tenant-a", "agent-a", "A", "http://a", [])
    registry.approve_agent("tenant-a", "agent-a")
    monkeypatch.setattr(config, "PUSH_PLUGIN_ENABLED", True)
    push_sender.dispatcher.reset_for_tests()
    yield
    push_sender.dispatcher.reset_for_tests()


def token_ok():
    return (200, {"access_token": "ya29.test", "expires_in": 3600})


def fcm_error(status, code, message="boom"):
    return (status, {"error": {
        "code": status, "message": message, "status": "X",
        "details": [{"@type": "type.googleapis.com/"
                              "google.firebase.fcm.v1.FcmError",
                     "errorCode": code}]}})


# -- fail-closed -------------------------------------------------------

def test_missing_credential_zero_network(monkeypatch):
    opener = FakeOpener([])
    sender = make_sender(opener, account=None)
    with pytest.raises(push_sender.PushProviderError) as exc:
        sender.send(DEVICE_TOKEN, PAYLOAD, tenant_id="tenant-a")
    assert exc.value.code == "fcm_credential_missing"
    assert opener.requests == []


def test_no_tenant_zero_network():
    opener = FakeOpener([])
    sender = make_sender(opener)
    with pytest.raises(push_sender.PushProviderError) as exc:
        sender.send(DEVICE_TOKEN, PAYLOAD)
    assert exc.value.code == "fcm_credential_missing"
    assert opener.requests == []


def test_plugin_off_zero_network(monkeypatch):
    monkeypatch.setattr(config, "PUSH_PLUGIN_ENABLED", False)
    opener = FakeOpener([])
    with pytest.raises(push_sender.PushProviderError) as exc:
        make_sender(opener).send(
            DEVICE_TOKEN, PAYLOAD, tenant_id="tenant-a")
    assert exc.value.code == "push_plugin_disabled"
    assert opener.requests == []


def test_payload_with_body_field_rejected():
    opener = FakeOpener([])
    with pytest.raises(push_sender.PushProviderError) as exc:
        make_sender(opener).send(
            DEVICE_TOKEN, {"reason": "message", "body": "secret text"},
            tenant_id="tenant-a")
    assert exc.value.code == "fcm_payload_rejected"
    assert opener.requests == []


def test_load_service_account_malformed_is_none(monkeypatch):
    from app import secret_vault
    for raw in (None, "not-json", "[]", json.dumps({"x": 1}),
                json.dumps({**ACCOUNT, "token_uri": "http://evil"}),
                json.dumps({**ACCOUNT, "project_id": "a/b"})):
        monkeypatch.setattr(secret_vault, "get_for_hub",
                            lambda t, n, raw=raw: raw)
        assert fcm_sender.load_service_account("tenant-a") is None
    monkeypatch.setattr(secret_vault, "get_for_hub",
                        lambda t, n: json.dumps(ACCOUNT))
    loaded = fcm_sender.load_service_account("tenant-a")
    assert loaded["project_id"] == "hubay-349b5"
    assert fcm_sender.credential_configured("tenant-a") is True


def test_hub_only_secret_not_grantable():
    from app import secret_vault
    assert secret_vault.FCM_SERVICE_ACCOUNT_SECRET_NAME \
        in secret_vault.HUB_ONLY_SECRETS
    with pytest.raises(secret_vault.VaultError):
        secret_vault.get_for_hub("tenant-a", "some-other-secret")


# -- happy path --------------------------------------------------------

def test_send_data_only_and_token_cache(caplog):
    opener = FakeOpener([token_ok(), (200, {"name": "projects/x"}),
                         (200, {"name": "projects/x"})])
    sender = make_sender(opener)
    with caplog.at_level(logging.INFO):
        result = sender.send(DEVICE_TOKEN, PAYLOAD,
                             tenant_id="tenant-a")
        sender.send(DEVICE_TOKEN, PAYLOAD, tenant_id="tenant-a")
    assert result["status"] == "fcm_sent"
    # 1 token exchange + 2 sends: access token cached.
    assert len(opener.requests) == 3
    exchange, first = opener.requests[0], opener.requests[1]
    assert exchange.full_url == "https://oauth2.googleapis.com/token"
    assert b"grant_type=urn" in exchange.data
    assert first.full_url == (
        "https://fcm.googleapis.com/v1/projects/"
        "hubay-349b5/messages:send")
    assert first.headers["Authorization"] == "Bearer ya29.test"
    body = json.loads(first.data)
    message = body["message"]
    assert message["token"] == DEVICE_TOKEN
    assert message["data"] == PAYLOAD
    # Decision 3: TTL 1h + collapse reason:task_id, every platform.
    assert message["android"] == {
        "ttl": "3600s", "collapse_key": "message:t-1"}
    assert message["webpush"] == {"headers": {"TTL": "3600"}}
    apns = message["apns"]["headers"]
    assert apns["apns-collapse-id"] == "message:t-1"
    assert abs(int(apns["apns-expiration"])
               - (__import__("time").time() + 3600)) < 120
    assert "notification" not in json.dumps(body)
    # Token / credential / access token never logged or returned.
    assert DEVICE_TOKEN not in caplog.text
    assert "ya29.test" not in caplog.text
    assert ACCOUNT["private_key"][:40] not in caplog.text
    assert DEVICE_TOKEN not in json.dumps(result)


def test_jwt_claims_scope_and_audience():
    import base64
    jwt = fcm_sender._sign_jwt(ACCOUNT, now=1_700_000_000)
    header, claims, _sig = jwt.split(".")
    pad = lambda s: s + "=" * (-len(s) % 4)  # noqa: E731
    assert json.loads(base64.urlsafe_b64decode(pad(header))) == {
        "alg": "RS256", "typ": "JWT"}
    decoded = json.loads(base64.urlsafe_b64decode(pad(claims)))
    assert decoded["iss"] == ACCOUNT["client_email"]
    assert decoded["scope"] == fcm_sender.FCM_SCOPE
    assert decoded["aud"] == ACCOUNT["token_uri"]
    assert decoded["exp"] - decoded["iat"] == 3600


# -- error mapping -----------------------------------------------------

@pytest.mark.parametrize("answer,code", [
    (fcm_error(404, "UNREGISTERED"), "UNREGISTERED"),
    (fcm_error(400, "INVALID_ARGUMENT",
               "The registration token is not a valid FCM "
               "registration token"), "INVALID_ARGUMENT"),
    # Generic INVALID_ARGUMENT (our bug / project config) must NOT
    # delete tokens: mapped to a non-dead code.
    (fcm_error(400, "INVALID_ARGUMENT", "Invalid JSON payload"),
     "fcm_error:invalid_argument"),
    (fcm_error(403, "PERMISSION_DENIED"), "fcm_auth_error"),
    (fcm_error(429, "QUOTA_EXCEEDED"), "fcm_retryable"),
    (fcm_error(503, "UNAVAILABLE"), "fcm_retryable"),
    (fcm_error(400, "SENDER_ID_MISMATCH"),
     "fcm_error:sender_id_mismatch"),
])
def test_error_code_mapping(answer, code):
    opener = FakeOpener([token_ok(), answer])
    with pytest.raises(push_sender.PushProviderError) as exc:
        make_sender(opener).send(
            DEVICE_TOKEN, PAYLOAD, tenant_id="tenant-a")
    assert exc.value.code == code


def test_401_refreshes_once_then_succeeds():
    opener = FakeOpener([token_ok(), fcm_error(401, "UNAUTHENTICATED"),
                         token_ok(), (200, {"name": "x"})])
    result = make_sender(opener).send(
        DEVICE_TOKEN, PAYLOAD, tenant_id="tenant-a")
    assert result["status"] == "fcm_sent"
    assert len(opener.requests) == 4


def test_401_twice_is_auth_error_no_loop():
    opener = FakeOpener([token_ok(), fcm_error(401, "UNAUTHENTICATED"),
                         token_ok(), fcm_error(401, "UNAUTHENTICATED")])
    with pytest.raises(push_sender.PushProviderError) as exc:
        make_sender(opener).send(
            DEVICE_TOKEN, PAYLOAD, tenant_id="tenant-a")
    assert exc.value.code == "fcm_auth_error"
    assert len(opener.requests) == 4


def test_network_error_keeps_code_stable():
    opener = FakeOpener([token_ok(), OSError("conn reset")])
    with pytest.raises(push_sender.PushProviderError) as exc:
        make_sender(opener).send(
            DEVICE_TOKEN, PAYLOAD, tenant_id="tenant-a")
    assert exc.value.code == "fcm_network_error"


def test_token_exchange_failure_is_auth_error():
    opener = FakeOpener([(400, {"error": "invalid_grant"})])
    with pytest.raises(push_sender.PushProviderError) as exc:
        make_sender(opener).send(
            DEVICE_TOKEN, PAYLOAD, tenant_id="tenant-a")
    assert exc.value.code == "fcm_auth_error"
    assert len(opener.requests) == 1


def test_outbound_rejected_private_endpoint():
    sender = fcm_sender.FcmPushSender(
        endpoint="https://169.254.169.254",
        opener=FakeOpener([token_ok()]),
        resolver=public_resolver,
        credential_loader=lambda tenant_id: ACCOUNT)
    with pytest.raises(push_sender.PushProviderError) as exc:
        sender.send(DEVICE_TOKEN, PAYLOAD, tenant_id="tenant-a")
    assert exc.value.code.startswith("outbound_rejected")


# -- dispatcher integration --------------------------------------------

def _register_device():
    push_sender.register_token(
        "tenant-a", "owner", "dev-1", "android", DEVICE_TOKEN)


def test_dispatcher_unregistered_deletes_row():
    _register_device()
    opener = FakeOpener([token_ok(), fcm_error(404, "UNREGISTERED")])
    dispatcher = push_sender.PushDispatcher(sender=make_sender(opener))
    result = dispatcher.notify("tenant-a", "owner", "message")
    assert result["sent"] == 0
    assert result["errors"][0]["code"] == "UNREGISTERED"
    assert result["errors"][0]["token_deleted"] is True
    assert push_sender.list_devices("tenant-a", "owner") == []


def test_dispatcher_generic_invalid_argument_keeps_row():
    _register_device()
    opener = FakeOpener([token_ok(), fcm_error(
        400, "INVALID_ARGUMENT", "Invalid JSON payload")])
    dispatcher = push_sender.PushDispatcher(sender=make_sender(opener))
    result = dispatcher.notify("tenant-a", "owner", "message")
    assert result["sent"] == 0
    assert len(push_sender.list_devices("tenant-a", "owner")) == 1


def test_dispatcher_missing_credential_fail_closed():
    _register_device()
    opener = FakeOpener([])
    dispatcher = push_sender.PushDispatcher(
        sender=make_sender(opener, account=None))
    result = dispatcher.notify("tenant-a", "owner", "message")
    assert result["status"] == "send_failed"
    assert result["errors"][0]["code"] == "fcm_credential_missing"
    assert opener.requests == []
    assert len(push_sender.list_devices("tenant-a", "owner")) == 1


def test_default_dispatcher_sender_is_fcm_not_mock():
    assert isinstance(push_sender.dispatcher.sender,
                      fcm_sender.FcmPushSender)


def test_status_endpoint_honest_no_credential():
    client = TestClient(app)
    r = client.get("/push/status", headers=TENANT)
    assert r.status_code == 200
    body = r.json()
    assert body["sender"] == "fcm"
    assert body["credential_configured"] is False
    assert "private_key" not in json.dumps(body)


# -- wuse FAIL blockers ------------------------------------------------

def test_http_endpoint_refused_zero_network():
    """B-ENDPOINT-HTTP: http public endpoint must never carry the
    OAuth Bearer; refused before token exchange, zero network."""
    opener = FakeOpener([])
    sender = fcm_sender.FcmPushSender(
        endpoint="http://fcm.googleapis.com",
        opener=opener, resolver=public_resolver,
        credential_loader=lambda tenant_id: ACCOUNT)
    with pytest.raises(push_sender.PushProviderError) as exc:
        sender.send(DEVICE_TOKEN, PAYLOAD, tenant_id="tenant-a")
    assert exc.value.code == "fcm_endpoint_not_https"
    assert opener.requests == []
    # Userinfo / scheme tricks refused the same way.
    for bad in ("https://user:pass@fcm.googleapis.com",
                "//fcm.googleapis.com", "ftp://fcm.googleapis.com"):
        sender = fcm_sender.FcmPushSender(
            endpoint=bad, opener=opener, resolver=public_resolver,
            credential_loader=lambda tenant_id: ACCOUNT)
        with pytest.raises(push_sender.PushProviderError) as exc:
            sender.send(DEVICE_TOKEN, PAYLOAD, tenant_id="tenant-a")
        assert exc.value.code == "fcm_endpoint_not_https"
    assert opener.requests == []


def test_collapse_without_task_and_long_task_hashed():
    opener = FakeOpener([token_ok(), (200, {"name": "x"}),
                         (200, {"name": "x"})])
    sender = make_sender(opener)
    sender.send(DEVICE_TOKEN, {"reason": "message", "count": "1"},
                tenant_id="tenant-a")
    body = json.loads(opener.requests[1].data)
    assert body["message"]["android"]["collapse_key"] == "message"
    sender.send(DEVICE_TOKEN,
                {"reason": "message", "count": "1",
                 "task_id": "t" * 200}, tenant_id="tenant-a")
    body = json.loads(opener.requests[2].data)
    collapse = body["message"]["apns"]["headers"]["apns-collapse-id"]
    assert len(collapse.encode()) <= 64
    assert body["message"]["android"]["collapse_key"] == collapse


class FakeTimer:
    def __init__(self, delays):
        self.delays = delays

    def __call__(self, delay, fn):
        self.delays.append(delay)
        return self

    def start(self):
        pass


def test_retryable_retries_twice_then_drops():
    """B-TTL-COLLAPSE-RETRY: 429/5xx retry max 2, 60s/300s,
    non-blocking queue; third failure drops, row kept."""
    _register_device()
    opener = FakeOpener([token_ok(),
                         fcm_error(503, "UNAVAILABLE"),
                         fcm_error(429, "QUOTA_EXCEEDED"),
                         fcm_error(503, "UNAVAILABLE")])
    now = [1000.0]
    delays = []
    dispatcher = push_sender.PushDispatcher(
        sender=make_sender(opener), clock=lambda: now[0],
        timer_factory=FakeTimer(delays))
    result = dispatcher.notify("tenant-a", "owner", "message")
    assert result["errors"][0]["retry_scheduled"] is True
    assert delays == [60]
    # Not due yet: flush sends nothing.
    assert dispatcher.flush_due() == []
    now[0] += 61
    result = dispatcher.flush_due()[0]
    assert result["errors"][0]["retry_scheduled"] is True
    assert result["errors"][0]["attempt"] == 2
    assert delays == [60, 300]
    now[0] += 301
    result = dispatcher.flush_due()[0]
    assert result["sent"] == 0
    assert "retry_scheduled" not in result["errors"][0]
    assert dispatcher.flush_due() == []
    # Row kept throughout; 1 token exchange + 3 attempts.
    assert len(push_sender.list_devices("tenant-a", "owner")) == 1
    assert len(opener.requests) == 4


def test_retry_success_and_unregistered_on_retry_deletes():
    _register_device()
    opener = FakeOpener([token_ok(),
                         fcm_error(503, "UNAVAILABLE"),
                         (200, {"name": "x"})])
    now = [1000.0]
    dispatcher = push_sender.PushDispatcher(
        sender=make_sender(opener), clock=lambda: now[0],
        timer_factory=FakeTimer([]))
    dispatcher.notify("tenant-a", "owner", "message")
    now[0] += 61
    assert dispatcher.flush_due()[0]["sent"] == 1

    opener = FakeOpener([token_ok(),
                         fcm_error(503, "UNAVAILABLE"),
                         fcm_error(404, "UNREGISTERED")])
    dispatcher = push_sender.PushDispatcher(
        sender=make_sender(opener), clock=lambda: now[0],
        timer_factory=FakeTimer([]))
    # Bypass the 60s coalesce window for the second notify.
    now[0] += 3600
    dispatcher.notify("tenant-a", "owner", "message")
    now[0] += 61
    result = dispatcher.flush_due()[0]
    assert result["errors"][0]["token_deleted"] is True
    assert push_sender.list_devices("tenant-a", "owner") == []


def test_non_retryable_never_retries():
    _register_device()
    opener = FakeOpener([token_ok(),
                         fcm_error(403, "PERMISSION_DENIED")])
    delays = []
    dispatcher = push_sender.PushDispatcher(
        sender=make_sender(opener), timer_factory=FakeTimer(delays))
    result = dispatcher.notify("tenant-a", "owner", "message")
    assert result["errors"][0]["code"] == "fcm_auth_error"
    assert "retry_scheduled" not in result["errors"][0]
    assert delays == []


def test_token_exchange_transient_retryable_then_succeeds():
    """B-TOKEN-EXCHANGE-RETRY: token_uri 429/5xx is fcm_retryable,
    dispatcher schedules a retry that then succeeds."""
    _register_device()
    for status in (429, 503):
        opener = FakeOpener([(status, {"error": "temporarily"})])
        with pytest.raises(push_sender.PushProviderError) as exc:
            make_sender(opener).send(
                DEVICE_TOKEN, PAYLOAD, tenant_id="tenant-a")
        assert exc.value.code == "fcm_retryable"
    opener = FakeOpener([(503, {"error": "temporarily"}),
                         token_ok(), (200, {"name": "x"})])
    now = [1000.0]
    dispatcher = push_sender.PushDispatcher(
        sender=make_sender(opener), clock=lambda: now[0],
        timer_factory=FakeTimer([]))
    result = dispatcher.notify("tenant-a", "owner", "message")
    assert result["errors"][0]["code"] == "fcm_retryable"
    assert result["errors"][0]["retry_scheduled"] is True
    now[0] += 61
    assert dispatcher.flush_due()[0]["sent"] == 1


def test_token_exchange_400_never_retries():
    _register_device()
    opener = FakeOpener([(400, {"error": "invalid_grant"})])
    delays = []
    dispatcher = push_sender.PushDispatcher(
        sender=make_sender(opener), timer_factory=FakeTimer(delays))
    result = dispatcher.notify("tenant-a", "owner", "message")
    assert result["errors"][0]["code"] == "fcm_auth_error"
    assert "retry_scheduled" not in result["errors"][0]
    assert delays == []
    assert dispatcher._retries == {}


def test_retry_queue_dedupe_newer_supersedes_older():
    """B-RETRY-QUEUE-DEDUPE-STALE: repeated notify while a retry
    chain is pending keeps one chain; the newer payload wins."""
    _register_device()
    opener = FakeOpener([token_ok(),
                         fcm_error(503, "UNAVAILABLE"),
                         fcm_error(503, "UNAVAILABLE"),
                         (200, {"name": "x"})])
    now = [1000.0]
    dispatcher = push_sender.PushDispatcher(
        sender=make_sender(opener), clock=lambda: now[0],
        timer_factory=FakeTimer([]))
    dispatcher.notify("tenant-a", "owner", "message", task_id="t-1")
    assert len(dispatcher._retries) == 1
    # Past the 60s coalesce window, retry due but not yet flushed:
    # a second notify fails again and supersedes, not overlaps.
    now[0] += 61
    dispatcher.notify("tenant-a", "owner", "message", task_id="t-2")
    assert len(dispatcher._retries) == 1
    queued = next(iter(dispatcher._retries.values()))
    assert queued["payload"]["task_id"] == "t-2"
    now[0] += 61
    results = dispatcher.flush_due()
    assert len(results) == 1
    assert results[0]["sent"] == 1
    assert results[0]["payload"]["task_id"] == "t-2"
    assert dispatcher._retries == {}


def test_retry_disabled_at_due_and_stale_dropped(monkeypatch):
    _register_device()
    opener = FakeOpener([token_ok(),
                         fcm_error(503, "UNAVAILABLE")])
    now = [1000.0]
    dispatcher = push_sender.PushDispatcher(
        sender=make_sender(opener), clock=lambda: now[0],
        timer_factory=FakeTimer([]))
    dispatcher.notify("tenant-a", "owner", "message")
    assert len(dispatcher._retries) == 1
    # Disabled at due time: dropped, not sent stale on re-enable.
    monkeypatch.setattr(config, "PUSH_PLUGIN_ENABLED", False)
    now[0] += 61
    assert dispatcher.flush_due() == []
    assert dispatcher._retries == {}
    monkeypatch.setattr(config, "PUSH_PLUGIN_ENABLED", True)
    assert dispatcher.flush_due() == []
    assert len(opener.requests) == 2

    # Stale bound: queued longer than RETRY_STALE_SECONDS drops.
    opener = FakeOpener([token_ok(),
                         fcm_error(503, "UNAVAILABLE")])
    dispatcher = push_sender.PushDispatcher(
        sender=make_sender(opener), clock=lambda: now[0],
        timer_factory=FakeTimer([]))
    now[0] += 3600
    dispatcher.notify("tenant-a", "owner", "message")
    assert len(dispatcher._retries) == 1
    now[0] += push_sender.RETRY_STALE_SECONDS + 1
    assert dispatcher.flush_due() == []
    assert dispatcher._retries == {}
    assert len(opener.requests) == 2


def test_retry_queue_capped_oldest_evicted(monkeypatch):
    monkeypatch.setattr(push_sender, "RETRY_QUEUE_MAX", 2)
    now = [1000.0]
    dispatcher = push_sender.PushDispatcher(
        sender=push_sender.MockPushSender(), clock=lambda: now[0],
        timer_factory=FakeTimer([]))
    for device in ("dev-1", "dev-2", "dev-3"):
        now[0] += 1
        dispatcher._schedule_retry(
            "tenant-a", "owner", device, "tok",
            {"reason": "message", "count": "1"}, 0)
    assert len(dispatcher._retries) == 2
    assert ("tenant-a", "owner", "dev-1") not in dispatcher._retries
