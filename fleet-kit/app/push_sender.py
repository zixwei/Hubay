"""Push plugin skeleton (Firebase peripheral plugin, card C).

Owner-device push tokens + a mock sender. This is NOT the agent wake
channel (app/wake_notify.py, table agent_wake_channels) and never
replaces it: wake wakes agents, this reminds the owner's terminal
device. Core task/message/wake/SSE paths do not import or depend on
this module; deleting it plus its router and table removes the plugin.

Caliber (design hubay-firebase-plugin-design-20261228.md sections
3-5, muse decision + wuse pre-review PASS with conditions):

- Default OFF: ``push_plugin_enabled`` (env
  ``AI_FLEET_PUSH_PLUGIN_ENABLED``) defaults to false. While off,
  registration is a no-op (nothing is written) and notify sends
  nothing. Unregister/list still work so consent withdrawal can
  always delete a stored token row.
- Independent table ``push_device_tokens`` (storage SCHEMA), primary
  key (tenant_id, device_id). A token is a sensitive identifier: it
  is never echoed by the API and never logged; logs/audit carry only
  a truncated hash (``token_tail_hash``).
- Payloads are data-only: reason + ids + count, no title/body/sender
  text, same no-content principle as wake. The client re-fetches
  from the Hub after receipt.
- Throttle/coalesce: at most one dispatch per (tenant, user) per
  ``AI_FLEET_PUSH_MIN_INTERVAL_SECONDS`` (default 60); bursts merge
  into one pending dispatch (count summed) flushed after the window.
- Lifecycle: tokens unseen for 90 days are purged; each user keeps
  at most 10 devices and registering an 11th EVICTS the
  least-recently-seen device (chosen over rejecting the new one, so
  a fresh install never fails to register). Provider feedback
  UNREGISTERED / INVALID_ARGUMENT deletes the row
  (``handle_provider_feedback``); the mock sender never produces it,
  the seam exists for the real FCM sender (card D).
- Sender: card D landed the real FCM HTTP v1 sender
  (app/fcm_sender.py, service account from the Hub secret vault,
  credential missing = fail-closed zero sends). The process-wide
  dispatcher uses it by default; MockPushSender remains for tests
  and explicit injection only, never as a silent fallback.
- Failure never blocks the caller: ``notify`` swallows per-device
  send errors into its result dict and never raises into a
  task/message path. Invalid reason/ids are programmer errors and
  do raise ValueError before any state changes.
- Retry (pre-review decision 3, wuse B-TTL-COLLAPSE-RETRY):
  transient provider failures (fcm_retryable 429/5xx incl.
  token-exchange 429/5xx, fcm_network_error) retry per device,
  max 2 retries after 60s then 300s, non-blocking: the retry is
  queued and a daemon Timer (or an explicit flush_due()) fires
  it. Config/auth/dead-token errors never retry. A retry
  re-checks the token row still exists with the same token;
  UNREGISTERED on a retry still deletes the row. One queued
  retry per (tenant, user, device): a newer payload supersedes
  the older chain without resetting the attempt bound, retries
  older than RETRY_STALE_SECONDS or queued while the plugin is
  disabled at due time are dropped, and the queue is capped at
  RETRY_QUEUE_MAX (oldest evicted).
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time
from datetime import datetime, timedelta, timezone

from app import config
from app import storage as db
from app.outbound import OutboundRejected, check_outbound_url
from app.wake_notify import REASONS

logger = logging.getLogger("agent_fleet_hub.push")

# Serializes token-table mutations in-process (single uvicorn
# worker, same caliber as wake throttle state): the cap check,
# ownership check and eviction are read-then-write and must not
# interleave between two concurrent registrations.
_MUTATION_LOCK = threading.Lock()

# FCM-capable client platforms (design section 5.1: Windows/Linux
# have no official FCM path and stay on SSE + local notifications).
PLATFORMS = frozenset({"android", "ios", "macos", "web"})

# Provider error codes that mean the token is dead (FCM HTTP v1
# UNREGISTERED / INVALID_ARGUMENT); the row is deleted, not retried.
DEAD_TOKEN_CODES = frozenset({"UNREGISTERED", "INVALID_ARGUMENT"})

# Transient codes worth a bounded retry (decision 3): provider
# 429/5xx and network failures. Everything else is final.
RETRYABLE_CODES = frozenset({"fcm_retryable", "fcm_network_error"})
RETRY_DELAYS_SECONDS = (60, 300)  # retry 1 after 60s, retry 2 after 300s
# B-RETRY-QUEUE-DEDUPE-STALE: one queued retry per
# (tenant, user, device); a newer payload supersedes the older
# queued one (attempt never resets below the superseded chain's
# attempt, so the max-2 bound holds). Retries older than the
# stale bound are dropped instead of sent with a fresh TTL, and
# the queue is capped (oldest queued evicted first).
RETRY_STALE_SECONDS = 900
RETRY_QUEUE_MAX = 1000

_MAX_DEVICE_ID = 128
_MAX_TOKEN = 4096
_MAX_APP_VERSION = 64
_MAX_ID = 256


class PushError(Exception):
    """Registration/unregister refusal with an HTTP-ish status."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class PushProviderError(Exception):
    """A sender-side provider failure; ``code`` is the provider's
    stable error code (e.g. FCM UNREGISTERED), never a token."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def enabled() -> bool:
    """Owner switch push_plugin_enabled, default false."""
    return bool(getattr(config, "PUSH_PLUGIN_ENABLED", False))


def token_tail_hash(token: str) -> str:
    """Truncated hash for logs/audit/API; the token itself is never
    echoed or logged anywhere."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:12]


def _now_iso(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).isoformat()


def _clean(value, field: str, max_len: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PushError(400, f"{field} is required")
    value = value.strip()
    if len(value) > max_len or any(c.isspace() for c in value):
        raise PushError(400, f"{field} is malformed")
    return value


def _validate_registration(device_id, platform, token, app_version):
    device_id = _clean(device_id, "device_id", _MAX_DEVICE_ID)
    token = _clean(token, "token", _MAX_TOKEN)
    if not isinstance(platform, str) or platform not in PLATFORMS:
        raise PushError(400, "unsupported_platform")
    if app_version is None:
        app_version = ""
    if not isinstance(app_version, str) \
            or len(app_version) > _MAX_APP_VERSION \
            or any(c.isspace() for c in app_version):
        raise PushError(400, "app_version is malformed")
    return device_id, platform, token, app_version


def register_token(tenant_id: str, user_id: str, device_id, platform,
                   token, app_version="", *, now: datetime | None = None
                   ) -> dict:
    """Register or refresh one device token for (tenant, user).

    Refresh (same device_id, same user) updates token/platform/
    app_version and last_seen_at, preserving created_at. A device_id
    already owned by another user in the tenant is refused (409),
    never silently taken over. Past the per-user cap the
    least-recently-seen device is evicted. While the plugin is off
    this is a no-op and writes nothing.
    """
    if not enabled():
        return {"enabled": False, "status": "push_plugin_disabled",
                "registered": False}
    with _MUTATION_LOCK:
        return _register_token_locked(tenant_id, user_id, device_id,
                                      platform, token, app_version,
                                      now=now)


def _register_token_locked(tenant_id, user_id, device_id, platform,
                           token, app_version, *, now=None):
    device_id, platform, token, app_version = _validate_registration(
        device_id, platform, token, app_version)
    now_iso = _now_iso(now)
    cleanup_expired(tenant_id=tenant_id, now=now)
    evicted = None
    with db.connect() as conn:
        row = conn.execute(
            "SELECT user_id, created_at FROM push_device_tokens "
            "WHERE tenant_id = ? AND device_id = ?",
            (tenant_id, device_id)).fetchone()
        if row is not None and row[0] != user_id:
            raise PushError(409, "device_owned_by_other_user")
        if row is None:
            cap = max(1, int(getattr(
                config, "PUSH_MAX_DEVICES_PER_USER", 10)))
            rows = conn.execute(
                "SELECT device_id FROM push_device_tokens "
                "WHERE tenant_id = ? AND user_id = ? "
                "ORDER BY last_seen_at ASC, device_id ASC",
                (tenant_id, user_id)).fetchall()
            while len(rows) >= cap:
                evicted = rows.pop(0)[0]
                conn.execute(
                    "DELETE FROM push_device_tokens "
                    "WHERE tenant_id = ? AND device_id = ?",
                    (tenant_id, evicted))
            conn.execute(
                "INSERT INTO push_device_tokens (tenant_id, user_id, "
                "device_id, platform, token, app_version, created_at, "
                "updated_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, "
                "?, ?, ?)",
                (tenant_id, user_id, device_id, platform, token,
                 app_version, now_iso, now_iso, now_iso))
        else:
            conn.execute(
                "UPDATE push_device_tokens SET platform = ?, token = ?, "
                "app_version = ?, updated_at = ?, last_seen_at = ? "
                "WHERE tenant_id = ? AND device_id = ?",
                (platform, token, app_version, now_iso, now_iso,
                 tenant_id, device_id))
    logger.info("push token registered tenant=%s user=%s device=%s "
                "platform=%s token_hash=%s evicted=%s",
                tenant_id, user_id, device_id, platform,
                token_tail_hash(token), evicted)
    return {"enabled": True, "status": "registered", "registered": True,
            "device_id": device_id, "platform": platform,
            "app_version": app_version,
            "token_hash": token_tail_hash(token),
            "evicted_device_id": evicted, "updated_at": now_iso}


def unregister_token(tenant_id: str, user_id: str, device_id) -> bool:
    """Delete the caller's own device row. Works while the plugin is
    off (consent withdrawal must always be able to delete). Another
    user's row is indistinguishable from absent."""
    device_id = _clean(device_id, "device_id", _MAX_DEVICE_ID)
    with db.connect() as conn:
        cur = conn.execute(
            "DELETE FROM push_device_tokens WHERE tenant_id = ? "
            "AND user_id = ? AND device_id = ?",
            (tenant_id, user_id, device_id))
        return cur.rowcount > 0


def list_devices(tenant_id: str, user_id: str) -> list[dict]:
    """The caller's devices, metadata only -- never the token."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT device_id, platform, token, app_version, "
            "created_at, updated_at, last_seen_at "
            "FROM push_device_tokens WHERE tenant_id = ? AND user_id = ? "
            "ORDER BY last_seen_at DESC, device_id ASC",
            (tenant_id, user_id)).fetchall()
    return [{"device_id": r[0], "platform": r[1],
             "token_hash": token_tail_hash(r[2]), "app_version": r[3],
             "created_at": r[4], "updated_at": r[5],
             "last_seen_at": r[6]} for r in rows]


def cleanup_expired(*, tenant_id: str | None = None,
                    now: datetime | None = None) -> int:
    """Purge tokens unseen for PUSH_TOKEN_TTL_DAYS (default 90).
    Returns rows deleted. Tenant-scoped when tenant_id is given."""
    ttl_days = max(1, int(getattr(config, "PUSH_TOKEN_TTL_DAYS", 90)))
    cutoff = ((now or datetime.now(timezone.utc))
              - timedelta(days=ttl_days)).isoformat()
    with db.connect() as conn:
        if tenant_id is None:
            cur = conn.execute(
                "DELETE FROM push_device_tokens WHERE last_seen_at < ?",
                (cutoff,))
        else:
            cur = conn.execute(
                "DELETE FROM push_device_tokens WHERE tenant_id = ? "
                "AND last_seen_at < ?", (tenant_id, cutoff))
        return cur.rowcount


def handle_provider_feedback(tenant_id: str, device_id: str,
                             error_code: str,
                             token: str | None = None) -> bool:
    """FCM UNREGISTERED / INVALID_ARGUMENT seam: the token is dead,
    delete its row and return True. Any other code keeps the row.
    When the failed token is known the delete matches on it too, so
    a stale failure for an already-refreshed token never deletes
    the fresh row (AMD review catch)."""
    if error_code not in DEAD_TOKEN_CODES:
        return False
    with _MUTATION_LOCK, db.connect() as conn:
        if token is None:
            cur = conn.execute(
                "DELETE FROM push_device_tokens WHERE tenant_id = ? "
                "AND device_id = ?", (tenant_id, device_id))
        else:
            cur = conn.execute(
                "DELETE FROM push_device_tokens WHERE tenant_id = ? "
                "AND device_id = ? AND token = ?",
                (tenant_id, device_id, token))
        deleted = cur.rowcount > 0
    if deleted:
        logger.info("push token deleted on provider feedback "
                    "tenant=%s device=%s code=%s",
                    tenant_id, device_id, error_code)
    return deleted


def build_data_payload(reason: str, *, task_id: str | None = None,
                       group_id: str | None = None,
                       count: int = 1) -> dict:
    """Data-only payload: reason + ids + count, nothing else.

    FCM data values are strings. No title/body/sender text ever
    rides along (same caliber as wake); unknown reasons or malformed
    ids are programmer errors and raise before any send.
    """
    if reason not in REASONS:
        raise ValueError(f"unknown push reason: {reason!r}")
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise ValueError("count must be a positive int")
    payload = {"reason": reason, "count": str(count)}
    for key, value in (("task_id", task_id), ("group_id", group_id)):
        if value is None:
            continue
        if not isinstance(value, str) or not value.strip() \
                or len(value) > _MAX_ID \
                or any(c.isspace() for c in value):
            raise ValueError(f"{key} is malformed")
        payload[key] = value
    return payload


class MockPushSender:
    """Mock sender (card C): records instead of calling FCM.

    The outbound destination check still runs against the configured
    FCM endpoint (app/outbound.py, strict mode) so the check path is
    exercised before the real sender lands in card D; a rejected
    endpoint raises PushProviderError and nothing is recorded. The
    recorded log carries payload + token hash only, never the token.
    No network I/O happens here.
    """

    name = "mock"

    def __init__(self, endpoint: str | None = None, resolver=None):
        self._endpoint = endpoint
        self._resolver = resolver
        self.sent: list[dict] = []

    @property
    def endpoint(self) -> str:
        return self._endpoint or getattr(
            config, "PUSH_FCM_ENDPOINT", "https://fcm.googleapis.com")

    def send(self, token: str, payload: dict,
             tenant_id: str | None = None) -> dict:
        try:
            check_outbound_url(self.endpoint, purpose="push_fcm_mock",
                               resolver=self._resolver)
        except OutboundRejected as exc:
            raise PushProviderError(
                f"outbound_rejected:{exc}") from None
        record = {"status": "mock_sent",
                  "token_hash": token_tail_hash(token),
                  "payload": dict(payload)}
        self.sent.append(record)
        logger.info("push mock send token_hash=%s reason=%s count=%s",
                    record["token_hash"], payload.get("reason"),
                    payload.get("count"))
        return record


def _sender_takes_tenant(sender) -> bool:
    """True when sender.send accepts tenant_id (card D seam);
    signature inspection, never try/except around the send itself
    (an internal TypeError must not trigger a second send)."""
    import inspect
    try:
        params = inspect.signature(sender.send).parameters
    except (TypeError, ValueError):
        return False
    return "tenant_id" in params or any(
        p.kind is inspect.Parameter.VAR_KEYWORD
        for p in params.values())


class PushDispatcher:
    """60s throttle + coalesce in front of a sender.

    State is process-local (single uvicorn worker, same caliber as
    wake_notify). One dispatch per (tenant, user) per interval;
    bursts merge into a pending dispatch whose count is the sum and
    whose ids/reason are the latest, flushed by flush_due() once the
    window ends. A merged dispatch is only ever sent by an explicit
    flush_due() call (card D wires the timer; the skeleton keeps the
    seam synchronous and testable).
    """

    def __init__(self, sender=None, *, clock=time.monotonic,
                 timer_factory=None):
        # Card D default (sender=None): real FCM sender, fail-closed
        # when the vault holds no service account. Resolved lazily
        # on first use: fcm_sender imports this module, and the
        # process-wide dispatcher below is built at import time.
        self._sender = sender
        self._clock = clock
        # timer_factory(delay, fn) -> handle with start(); tests
        # inject a fake so no real 60s/300s waits happen.
        self._timer_factory = timer_factory or self._daemon_timer
        self._lock = threading.Lock()
        self._last_sent: dict[tuple, float] = {}
        self._pending: dict[tuple, dict] = {}
        # Queued transient-failure retries (decision 3), keyed by
        # (tenant, user, device) so a newer payload supersedes an
        # older queued chain for the same device instead of
        # overlapping it: values carry token/payload/attempt/due/
        # queued_at.
        self._retries: dict[tuple, dict] = {}

    @staticmethod
    def _daemon_timer(delay, fn):
        timer = threading.Timer(delay, fn)
        timer.daemon = True
        return timer

    @property
    def sender(self):
        if self._sender is None:
            from app.fcm_sender import FcmPushSender
            self._sender = FcmPushSender()
        return self._sender

    @sender.setter
    def sender(self, value) -> None:
        self._sender = value

    def _interval(self) -> float:
        return max(0, int(getattr(
            config, "PUSH_MIN_INTERVAL_SECONDS", 60)))

    def reset_for_tests(self) -> None:
        with self._lock:
            self._last_sent.clear()
            self._pending.clear()
            self._retries.clear()
        if isinstance(self.sender, MockPushSender):
            self.sender.sent.clear()
        reset = getattr(self.sender, "reset_for_tests", None)
        if callable(reset):
            reset()

    def notify(self, tenant_id: str, user_id: str, reason: str, *,
               task_id: str | None = None,
               group_id: str | None = None, count: int = 1) -> dict:
        """Queue/send one semantic event to the user's devices.

        Never raises for send failures; invalid reason/ids raise
        ValueError via build_data_payload before state changes.
        """
        payload = build_data_payload(reason, task_id=task_id,
                                     group_id=group_id, count=count)
        if not enabled():
            return {"status": "push_plugin_disabled", "sent": 0}
        key = (tenant_id, user_id)
        now = self._clock()
        with self._lock:
            last = self._last_sent.get(key)
            if last is not None and now - last < self._interval():
                pending = self._pending.get(key)
                if pending is None:
                    self._pending[key] = dict(payload)
                else:
                    pending["count"] = str(
                        int(pending["count"]) + int(payload["count"]))
                    pending["reason"] = payload["reason"]
                    for id_key in ("task_id", "group_id"):
                        if id_key in payload:
                            pending[id_key] = payload[id_key]
                return {"status": "coalesced", "sent": 0,
                        "pending_count": int(
                            self._pending[key]["count"])}
            self._last_sent[key] = now
            pending = self._pending.pop(key, None)
            if pending is not None:
                # Window ended before flush_due() ran: merge the
                # coalesced pending into this dispatch instead of
                # discarding it (count summed, latest reason/ids).
                merged = dict(pending)
                merged["count"] = str(
                    int(pending["count"]) + int(payload["count"]))
                merged["reason"] = payload["reason"]
                for id_key in ("task_id", "group_id"):
                    if id_key in payload:
                        merged[id_key] = payload[id_key]
                payload = merged
        return self._dispatch(tenant_id, user_id, payload)

    def flush_due(self) -> list[dict]:
        """Send due coalesced dispatches and due retries."""
        if not enabled():
            # Disabled at due time: queued retries are dropped,
            # not held indefinitely and sent stale on re-enable.
            with self._lock:
                self._retries.clear()
            return []
        now = self._clock()
        due = []
        with self._lock:
            for key, payload in list(self._pending.items()):
                last = self._last_sent.get(key, 0.0)
                if now - last >= self._interval():
                    due.append((key, payload))
                    del self._pending[key]
                    self._last_sent[key] = now
            # Stale bound checked at due time: an old retry is
            # dropped, never sent with a fresh 1h TTL.
            retries = []
            for key, retry in list(self._retries.items()):
                if now - retry["queued_at"] > RETRY_STALE_SECONDS:
                    del self._retries[key]
                elif retry["due"] <= now:
                    retries.append(retry)
                    del self._retries[key]
        results = [self._dispatch(tenant_id, user_id, payload)
                   for (tenant_id, user_id), payload in due]
        for retry in retries:
            results.append(self._dispatch(
                retry["tenant_id"], retry["user_id"],
                retry["payload"], only_device=retry["device_id"],
                expect_token=retry["token"],
                attempt=retry["attempt"]))
        return results

    def _schedule_retry(self, tenant_id, user_id, device_id, token,
                        payload, attempt) -> int | bool:
        """Queue the next retry (max len(RETRY_DELAYS)); returns
        the scheduled attempt number, False when retries are
        exhausted. Non-blocking: a daemon Timer fires flush_due
        after the backoff; flush_due() also picks it up.
        """
        if attempt >= len(RETRY_DELAYS_SECONDS):
            return False
        scheduled = attempt + 1
        now = self._clock()
        key = (tenant_id, user_id, device_id)
        with self._lock:
            existing = self._retries.get(key)
            if existing is not None:
                # Newer payload supersedes the older queued chain
                # (single chain per device); attempt keeps the
                # higher of the two so superseding cannot reset
                # the max-2 retry bound.
                scheduled = max(scheduled, existing["attempt"])
                if scheduled > len(RETRY_DELAYS_SECONDS):
                    del self._retries[key]
                    return False
            elif len(self._retries) >= RETRY_QUEUE_MAX:
                oldest = min(self._retries,
                             key=lambda k: self._retries[k]
                             ["queued_at"])
                del self._retries[oldest]
            delay = RETRY_DELAYS_SECONDS[scheduled - 1]
            self._retries[key] = {
                "tenant_id": tenant_id, "user_id": user_id,
                "device_id": device_id, "token": token,
                "payload": dict(payload), "attempt": scheduled,
                "due": now + delay, "queued_at": now}
        try:
            self._timer_factory(delay, self.flush_due).start()
        except Exception:  # noqa: BLE001 -- flush_due still picks up
            logger.exception("push retry timer failed tenant=%s",
                             tenant_id)
        return scheduled

    def _dispatch(self, tenant_id: str, user_id: str,
                  payload: dict, *, only_device: str | None = None,
                  expect_token: str | None = None,
                  attempt: int = 0) -> dict:
        cleanup_expired(tenant_id=tenant_id)
        with db.connect() as conn:
            rows = conn.execute(
                "SELECT device_id, token FROM push_device_tokens "
                "WHERE tenant_id = ? AND user_id = ?",
                (tenant_id, user_id)).fetchall()
        if only_device is not None:
            # Retry: only that device, and only if its row still
            # holds the token that failed (refreshed/deleted rows
            # are not retried against a stale token).
            rows = [(d, t) for d, t in rows
                    if d == only_device and t == expect_token]
        if not rows:
            return {"status": "no_devices", "sent": 0}
        sent = 0
        errors = []
        for device_id, token in rows:
            try:
                if _sender_takes_tenant(self.sender):
                    self.sender.send(token, payload,
                                     tenant_id=tenant_id)
                else:
                    self.sender.send(token, payload)
                sent += 1
                # A newer successful dispatch supersedes any older
                # queued retry for this device.
                with self._lock:
                    self._retries.pop(
                        (tenant_id, user_id, device_id), None)
            except PushProviderError as exc:
                if handle_provider_feedback(tenant_id, device_id,
                                            exc.code, token=token):
                    errors.append({"device_id": device_id,
                                   "code": exc.code,
                                   "token_deleted": True})
                elif exc.code in RETRYABLE_CODES and (
                        scheduled := self._schedule_retry(
                            tenant_id, user_id, device_id, token,
                            payload, attempt)):
                    errors.append({"device_id": device_id,
                                   "code": exc.code,
                                   "retry_scheduled": True,
                                   "attempt": scheduled})
                else:
                    errors.append({"device_id": device_id,
                                   "code": exc.code})
            except Exception:  # noqa: BLE001 -- never block the caller
                logger.exception("push send failed tenant=%s user=%s "
                                 "device=%s", tenant_id, user_id,
                                 device_id)
                errors.append({"device_id": device_id,
                               "code": "send_error"})
        result = {"status": "sent" if sent else "send_failed",
                  "sent": sent, "payload": dict(payload)}
        if errors:
            result["errors"] = errors
        return result


# Process-wide dispatcher for future call sites (card D). Nothing in
# the core imports this yet; the skeleton only proves the seam.
dispatcher = PushDispatcher()
