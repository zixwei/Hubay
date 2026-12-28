"""FCM HTTP v1 sender (Firebase peripheral plugin, card D).

Real sender behind the card C seam (app/push_sender.py). Caliber:

- Credential only from the Hub secret vault: the owner stores the
  Firebase service-account JSON as the HUB_ONLY secret
  ``hubay-fcm-service-account`` (same caliber as the wake SMTP
  account); no agent can read or be granted it, it is never
  hardcoded, never logged, never echoed by any endpoint. Project
  hubay-349b5 (Spark, no billing) is the expected project, but the
  project id is read from the stored JSON, not baked in.
- Fail-closed: plugin off, tenant unknown, credential missing or
  malformed -> PushProviderError("fcm_credential_missing") and
  ZERO network I/O. Nothing falls back to the mock sender, so a
  missing credential can never look like a delivered push.
- OAuth2 service-account flow: RS256 JWT (cryptography, already a
  Hub dependency) exchanged at the service account's token_uri for
  an access token scoped to firebase.messaging only. The access
  token is cached in memory per tenant until shortly before expiry
  and is never logged or persisted.
- Data-only message: {"message": {"token": ..., "data": {...}}}
  with data restricted to reason/count/task_id/group_id string
  values (card C payload). No notification title/body ever.
  Pre-review decision 3: TTL 1h and collapse_key=reason+task_id on
  every platform block (android ttl/collapse_key, apns
  expiration/collapse-id, webpush TTL header), so a stale push
  expires instead of landing weeks later (FCM default TTL).
  Transient 429/5xx/network retry (max 2, 60s/300s) lives in the
  dispatcher (app/push_sender.py), non-blocking.
- The FCM endpoint must be https (wuse B-ENDPOINT-HTTP): it is
  env-overridable and check_outbound_url allows http on a public
  host, which would send the OAuth Bearer token in cleartext.
  Non-https (or userinfo-bearing) endpoint -> refused before any
  network I/O, fail-closed, non-retryable.
- Every outbound URL (token_uri and the FCM endpoint) passes
  app/outbound.check_outbound_url (strict) and is opened through
  open_no_redirect, so a 3xx never forwards the Authorization
  header to a second origin.
- Error mapping (FCM HTTP v1 FcmError details): UNREGISTERED means
  the token is dead -> the dispatcher deletes the row (token-match
  guarded). INVALID_ARGUMENT deletes ONLY when the provider message
  unambiguously names the registration token -- a generic
  INVALID_ARGUMENT is far more likely our own malformed request or
  project config, and deleting on it could wipe the whole token
  table (AMD review catch). 401 clears the cached access token and
  retries exactly once; 403 is a credential/permission failure;
  429/5xx are retryable; none of these delete the token.
- Logs carry status/error code + token hash only: never the token,
  the credential, the access token, or the provider response body
  (which may echo the registration token).
"""
from __future__ import annotations

import base64
import json
import hashlib
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from app import config
from app.outbound import OutboundRejected, check_outbound_url, \
    open_no_redirect
from app.push_sender import PushProviderError, enabled, token_tail_hash

logger = logging.getLogger("agent_fleet_hub.push.fcm")

FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
_DEFAULT_TOKEN_URI = "https://oauth2.googleapis.com/token"
_DATA_KEYS = frozenset({"reason", "count", "task_id", "group_id"})
_MAX_RESPONSE_BYTES = 64 * 1024
TTL_SECONDS = 3600
_PROJECT_ID_RE = re.compile(r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$")


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def load_service_account(tenant_id: str | None) -> dict | None:
    """Service-account JSON from the vault, or None.

    Anything missing/malformed is None (honestly not configured),
    never a guess and never an environment fallback. Required:
    client_email, private_key (PEM), project_id. token_uri defaults
    to Google's OAuth2 endpoint and must be https when present.
    """
    if not tenant_id:
        return None
    try:
        from app import secret_vault
        raw = secret_vault.get_for_hub(
            tenant_id, secret_vault.FCM_SERVICE_ACCOUNT_SECRET_NAME)
    except Exception:  # noqa: BLE001 -- vault down = not configured
        logger.exception("FCM credential vault read failed tenant=%s",
                         tenant_id)
        return None
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    email = data.get("client_email")
    key = data.get("private_key")
    project = data.get("project_id")
    if not isinstance(email, str) or "@" not in email \
            or any(c.isspace() for c in email):
        return None
    if not isinstance(key, str) or "PRIVATE KEY" not in key:
        return None
    if not isinstance(project, str) \
            or not _PROJECT_ID_RE.match(project.strip()):
        return None
    token_uri = data.get("token_uri") or _DEFAULT_TOKEN_URI
    if not isinstance(token_uri, str) \
            or not token_uri.startswith("https://"):
        return None
    return {"client_email": email, "private_key": key,
            "project_id": project.strip(), "token_uri": token_uri}


def credential_configured(tenant_id: str | None) -> bool:
    """Boolean for the status endpoint; never echoes the credential."""
    return load_service_account(tenant_id) is not None


def _sign_jwt(account: dict, *, now: float) -> str:
    """RS256 service-account JWT for the OAuth2 token exchange."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    header = {"alg": "RS256", "typ": "JWT"}
    claims = {
        "iss": account["client_email"],
        "scope": FCM_SCOPE,
        "aud": account["token_uri"],
        "iat": int(now),
        "exp": int(now) + 3600,
    }
    signing_input = ".".join((
        _b64url(json.dumps(header, separators=(",", ":")).encode()),
        _b64url(json.dumps(claims, separators=(",", ":")).encode()),
    )).encode("ascii")
    private_key = serialization.load_pem_private_key(
        account["private_key"].encode("utf-8"), password=None)
    signature = private_key.sign(
        signing_input, padding.PKCS1v15(), hashes.SHA256())
    return signing_input.decode("ascii") + "." + _b64url(signature)


class FcmPushSender:
    """FCM HTTP v1 sender; injectable opener/loader/clock for tests.

    ``opener(request, timeout=...)`` defaults to open_no_redirect.
    ``credential_loader(tenant_id)`` defaults to the vault loader.
    """

    name = "fcm"

    def __init__(self, endpoint: str | None = None, *, opener=None,
                 credential_loader=None, resolver=None,
                 clock=time.time):
        self._endpoint = endpoint
        self._opener = opener or open_no_redirect
        self._loader = credential_loader or load_service_account
        self._resolver = resolver
        self._clock = clock
        self._lock = threading.Lock()
        # tenant_id -> (access_token, expires_at_epoch, project_id)
        self._tokens: dict[str, tuple[str, float, str]] = {}

    @property
    def endpoint(self) -> str:
        return (self._endpoint or getattr(
            config, "PUSH_FCM_ENDPOINT",
            "https://fcm.googleapis.com")).rstrip("/")

    def _timeout(self) -> float:
        return max(1, int(getattr(
            config, "PUSH_FCM_TIMEOUT_SECONDS", 10)))

    def reset_for_tests(self) -> None:
        with self._lock:
            self._tokens.clear()

    @staticmethod
    def _require_https(url: str) -> None:
        """B-ENDPOINT-HTTP: Bearer/JWT only ever over https.

        Scheme compared case-insensitively after strip; userinfo
        refused (credential-in-URL confusion). Raises the
        non-retryable fail-closed code before any network I/O.
        """
        parts = urllib.parse.urlsplit(url.strip())
        if parts.scheme.lower() != "https" or not parts.netloc \
                or parts.username or parts.password:
            raise PushProviderError("fcm_endpoint_not_https")

    # -- HTTP plumbing -------------------------------------------------
    def _post(self, url: str, body: bytes, headers: dict) -> tuple:
        """POST via the no-redirect opener; returns (status, json).

        HTTPError is a provider answer, not an exception here.
        Network failures raise PushProviderError("fcm_network_error").
        The response body is parsed but never logged.
        """
        self._require_https(url)
        try:
            check_outbound_url(url, purpose="push_fcm",
                               resolver=self._resolver)
        except OutboundRejected as exc:
            raise PushProviderError(
                f"outbound_rejected:{exc}") from None
        request = urllib.request.Request(
            url, data=body, method="POST", headers=headers)
        try:
            with self._opener(request, timeout=self._timeout()) as resp:
                status = resp.status
                raw = resp.read(_MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            status = exc.code
            try:
                raw = exc.read(_MAX_RESPONSE_BYTES + 1)
            except Exception:  # noqa: BLE001 -- body unreadable
                raw = b""
        except Exception:  # noqa: BLE001 -- DNS/connect/TLS/timeout
            raise PushProviderError("fcm_network_error") from None
        try:
            parsed = json.loads(raw[:_MAX_RESPONSE_BYTES]) \
                if raw else {}
        except (ValueError, RecursionError):
            parsed = {}
        return status, parsed if isinstance(parsed, dict) else {}

    # -- OAuth2 --------------------------------------------------------
    def _access_token(self, tenant_id: str, account: dict,
                      *, force_refresh: bool = False) -> str:
        now = self._clock()
        with self._lock:
            cached = self._tokens.get(tenant_id)
            if cached and not force_refresh \
                    and cached[1] - 60 > now \
                    and cached[2] == account["project_id"]:
                return cached[0]
        try:
            assertion = _sign_jwt(account, now=now)
        except Exception:  # noqa: BLE001 -- malformed private key
            raise PushProviderError(
                "fcm_credential_invalid") from None
        body = urllib.parse.urlencode({
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": assertion,
        }).encode("ascii")
        status, parsed = self._post(account["token_uri"], body, {
            "Content-Type": "application/x-www-form-urlencoded"})
        token = parsed.get("access_token")
        if status != 200 or not isinstance(token, str) or not token:
            logger.warning("FCM token exchange failed tenant=%s "
                           "status=%s", tenant_id, status)
            # B-TOKEN-EXCHANGE-RETRY: transient 429/5xx from the
            # token endpoint is retryable like a messages:send
            # 429/5xx; 400 invalid_grant etc stay auth errors.
            if status == 429 or status >= 500:
                raise PushProviderError("fcm_retryable")
            raise PushProviderError("fcm_auth_error")
        expires_in = parsed.get("expires_in")
        if isinstance(expires_in, bool) \
                or not isinstance(expires_in, (int, float)) \
                or expires_in <= 0:
            expires_in = 3600
        expires_in = min(float(expires_in), 3600.0)
        with self._lock:
            self._tokens[tenant_id] = (
                token, now + float(expires_in), account["project_id"])
        return token

    # -- Send ----------------------------------------------------------
    def send(self, token: str, payload: dict,
             tenant_id: str | None = None) -> dict:
        if not enabled():
            raise PushProviderError("push_plugin_disabled")
        if not isinstance(payload, dict) \
                or not set(payload) <= _DATA_KEYS \
                or not all(isinstance(v, str)
                           for v in payload.values()):
            # Programmer error upstream; refuse rather than let a
            # body/title field ride along to Google.
            raise PushProviderError("fcm_payload_rejected")
        # B-ENDPOINT-HTTP: refuse before credential load / token
        # exchange / any network, so the Bearer can never ride http.
        self._require_https(self.endpoint)
        account = self._loader(tenant_id) if tenant_id else None
        if account is None:
            # Fail-closed, zero network I/O (card D caliber).
            raise PushProviderError("fcm_credential_missing")
        url = (f"{self.endpoint}/v1/projects/"
               f"{account['project_id']}/messages:send")
        body = json.dumps({"message": self._message(
            token, payload)}).encode("utf-8")
        for attempt in (0, 1):
            access = self._access_token(
                tenant_id, account, force_refresh=attempt == 1)
            status, parsed = self._post(url, body, {
                "Authorization": f"Bearer {access}",
                "Content-Type": "application/json"})
            if status == 200:
                logger.info("push fcm send token_hash=%s reason=%s "
                            "count=%s", token_tail_hash(token),
                            payload.get("reason"), payload.get("count"))
                return {"status": "fcm_sent",
                        "token_hash": token_tail_hash(token),
                        "payload": dict(payload)}
            code = self._error_code(status, parsed)
            if status == 401 and attempt == 0:
                with self._lock:
                    self._tokens.pop(tenant_id, None)
                continue  # one retry with a fresh access token
            logger.warning("push fcm send failed token_hash=%s "
                           "status=%s code=%s",
                           token_tail_hash(token), status, code)
            raise PushProviderError(code)
        raise PushProviderError("fcm_auth_error")  # unreachable

    def _message(self, token: str, payload: dict) -> dict:
        """Data-only message + decision-3 TTL/collapse per platform.

        collapse_key = reason+task_id (reason alone without a task);
        apns-collapse-id caps at 64 bytes, so an over-long key is
        hashed (identity preserved, length bounded) for all blocks.
        """
        collapse = payload.get("reason", "")
        if payload.get("task_id"):
            collapse = f"{collapse}:{payload['task_id']}"
        if len(collapse.encode("utf-8")) > 64:
            collapse = hashlib.sha256(
                collapse.encode("utf-8")).hexdigest()[:64]
        return {
            "token": token,
            "data": dict(payload),
            "android": {"ttl": f"{TTL_SECONDS}s",
                        "collapse_key": collapse},
            "apns": {"headers": {
                "apns-expiration": str(
                    int(self._clock()) + TTL_SECONDS),
                "apns-collapse-id": collapse}},
            "webpush": {"headers": {"TTL": str(TTL_SECONDS)}},
        }

    @staticmethod
    def _error_code(status: int, parsed: dict) -> str:
        """Map an FCM HTTP v1 error body to a stable provider code.

        Only UNREGISTERED (and a token-naming INVALID_ARGUMENT)
        return a dead-token code the dispatcher deletes on; every
        other failure keeps the row.
        """
        error = parsed.get("error") if isinstance(parsed, dict) \
            else None
        if not isinstance(error, dict):
            error = {}
        details = error.get("details")
        fcm_code = None
        if isinstance(details, list):
            for item in details:
                if isinstance(item, dict) \
                        and isinstance(item.get("errorCode"), str):
                    fcm_code = item["errorCode"]
                    break
        message = error.get("message")
        message = message if isinstance(message, str) else ""
        if fcm_code == "UNREGISTERED":
            return "UNREGISTERED"
        if fcm_code == "INVALID_ARGUMENT" \
                and "registration token" in message.lower():
            return "INVALID_ARGUMENT"
        if status in (401, 403) or fcm_code in (
                "UNAUTHENTICATED", "PERMISSION_DENIED"):
            return "fcm_auth_error"
        if status == 429 or status >= 500 or fcm_code in (
                "QUOTA_EXCEEDED", "UNAVAILABLE", "INTERNAL"):
            return "fcm_retryable"
        if fcm_code:
            return f"fcm_error:{fcm_code.lower()}"
        return f"fcm_http_{status}"
