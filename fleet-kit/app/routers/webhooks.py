"""Webhook routes (main.py split, move-only).

Moved verbatim from app/main.py: POST /webhooks/platform and
POST /webhooks/github, plus the ALLOWED_JWS_ALGS /
JWS_TIME_WINDOW_SECONDS constants. No behavior change; app modules
are imported under the same aliases main.py uses (storage as db,
observability as audit, jws as jws_lib, github_link as
github_service), so the existing monkeypatch surface keeps
affecting these routes. The shared _parse_iso_ts helper lives in
app/iso_time.py. See docs/code-map.md.
"""
import hashlib
import json
import time
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app import github_link as github_service
from app import jws as jws_lib
from app import observability as audit
from app import storage as db
from app.iso_time import _parse_iso_ts  # noqa: F401  (shared helper)

router = APIRouter()


ALLOWED_JWS_ALGS = ["ES256", "EdDSA"]
JWS_TIME_WINDOW_SECONDS = 300


@router.post("/webhooks/platform")
async def webhook_platform(request: Request):
    """Receive a platform webhook: the body is a JWS compact string.

    Checks in order (frozen spec):
      1. JWS compact parse -> 401
      2. alg allowlist exactly ["ES256", "EdDSA"] -> 401
      3. kid required -> 401
      4. kid lookup: unknown / REVOKED / outside valid_from~valid_until -> 401
      5. header alg must equal the key's registered alg -> 401
      6. signature verify -> 401
      7. payload JSON: event_id/task_id/tenant_id/iat present, and payload
         event_id == X-Fleet-Event-Id header -> else 401
      8. |now - iat| <= 300s -> 401
      9. task exists and belongs to payload tenant_id -> else 404 (no
         existence leak, never 403)
     10. already delivered -> 200 {"duplicate": true}
     11. first delivery -> record delivered_events, 202 {"duplicate": false}

    Every attempt is audited as "webhook.attempt" with the event id and
    outcome. No X-API-Key dependency: webhook auth is the JWS itself.
    """
    raw_body = await request.body()
    event_id_header = request.headers.get("X-Fleet-Event-Id")

    # Audit context, filled in as parsing proceeds; the audit lands before
    # any raise/return, so even rejected attempts are recorded.
    kid = None
    payload_event_id = None
    payload_task_id = None
    payload_tenant_id = None
    task_row = None

    def _audit(outcome, reason):
        event_id = event_id_header or payload_event_id
        tenant_for_audit = payload_tenant_id
        if tenant_for_audit is None and task_row is not None:
            tenant_for_audit = task_row.get("tenant_id")
        if tenant_for_audit is None:
            tenant_for_audit = "unknown"
        target = payload_task_id or event_id
        audit.record(
            tenant_for_audit,
            "webhook.attempt",
            target,
            {
                "task_id": payload_task_id,
                "tenant_id": payload_tenant_id,
                "trace_id": task_row.get("trace_id") if task_row else None,
                "event_id": event_id,
                "outcome": outcome,
                "reason": reason,
                "principal": f"webhook:{kid}" if kid else "webhook:unknown",
            },
        )

    def _deny(status_code, reason):
        _audit("rejected", reason)
        raise HTTPException(status_code=status_code, detail=reason)

    # 1. Parse the JWS compact form.
    try:
        jws_text = raw_body.decode("utf-8")
        header, payload_bytes, _signature = jws_lib.parse_compact(jws_text)
    except (ValueError, UnicodeDecodeError):
        _deny(401, "malformed_jws")

    # 2. Alg allowlist (covers none / HS256 / RS256 / missing).
    alg = header.get("alg")
    if alg not in ALLOWED_JWS_ALGS:
        _deny(401, "disallowed_alg")

    # 3. kid required.
    kid = header.get("kid")
    if not kid:
        _deny(401, "missing_kid")

    # 4. Trust store: unknown / revoked (immediate, no grace) / out of window.
    key_row = db.get_webhook_key(kid)
    if key_row is None:
        _deny(401, "unknown_kid")
    if key_row.get("status") == "REVOKED":
        _deny(401, "revoked_kid")
    now_dt = datetime.now(timezone.utc)
    valid_from = _parse_iso_ts(key_row.get("valid_from"))
    valid_until = _parse_iso_ts(key_row.get("valid_until"))
    if (valid_from is not None and now_dt < valid_from) or (
        valid_until is not None and now_dt > valid_until
    ):
        _deny(401, "key_not_valid")

    # 5. The header alg must be the alg the key was registered for
    # (no algorithm confusion: an ES256 header never verifies with an EdDSA key).
    if alg != key_row.get("alg"):
        _deny(401, "alg_mismatch")

    # 6. Signature verify (covers tampered body N2 and tampered signature N3).
    try:
        public_key = jws_lib.public_key_from_jwk(key_row["public_key_jwk"])
        _header, payload_bytes = jws_lib.verify_compact(
            jws_text, public_key, ALLOWED_JWS_ALGS
        )
    except ValueError:
        _deny(401, "bad_signature")

    # 7. Payload JSON + required fields + event id covered by the signature.
    try:
        payload = json.loads(payload_bytes.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        _deny(401, "malformed_jws")
    if not isinstance(payload, dict):
        _deny(401, "malformed_jws")
    payload_event_id = payload.get("event_id")
    payload_task_id = payload.get("task_id")
    payload_tenant_id = payload.get("tenant_id")
    iat = payload.get("iat")
    if not payload_event_id or not payload_task_id or not payload_tenant_id or iat is None:
        _deny(401, "malformed_jws")
    if payload_event_id != event_id_header:
        _deny(401, "event_id_mismatch")

    # 8. Time window |now - iat| <= 300s.
    try:
        iat_int = int(iat)
    except (TypeError, ValueError):
        _deny(401, "expired")
    if abs(time.time() - iat_int) > JWS_TIME_WINDOW_SECONDS:
        _deny(401, "expired")

    # 9. Task must exist and belong to the payload tenant (else 404, no leak).
    task_row = db.get_task(payload_task_id)
    if task_row is None or task_row.get("tenant_id") != payload_tenant_id:
        _deny(404, "unregistered_task")

    # 10. Replay: already delivered -> 200 {"duplicate": true}, no second effect.
    if db.get_delivered_event(payload_event_id) is not None:
        _audit("duplicate", None)
        return JSONResponse(status_code=200, content={"duplicate": True})

    # 11. First delivery: record, then 202 {"duplicate": false}.
    #     A concurrent INSERT OR IGNORE returning False is a replay.
    inserted = db.insert_delivered_event(
        payload_event_id, payload_task_id, payload_tenant_id
    )
    if not inserted:
        _audit("duplicate", None)
        return JSONResponse(status_code=200, content={"duplicate": True})
    _audit("accepted", None)
    return JSONResponse(status_code=202, content={"duplicate": False})


@router.post("/webhooks/github")
async def webhook_github(request: Request):
    """GitHub webhook: pull_request / issue_comment / check_run land in
    the configured group-chat timeline + task ledger; CI failure @s the
    responsible agent; a merged PR closes its linked in-review fleet
    task through the review gate. Signature first, idempotent on the
    delivery id, fail-closed when no secret is configured."""
    secret = github_service.webhook_secret()
    if not secret:
        raise HTTPException(status_code=503,
                            detail="github webhook not configured")
    raw_body = await request.body()
    if not github_service.verify_signature(
            secret, raw_body, request.headers.get("X-Hub-Signature-256")):
        audit.record(github_service.tenant_id(), "github.webhook.rejected",
                     request.headers.get("X-GitHub-Delivery") or "unknown",
                     {"reason": "bad_signature",
                      "principal": {"kind": "webhook", "agent_id": None}})
        raise HTTPException(status_code=401, detail="bad_signature")
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="malformed_json")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="malformed_json")
    delivery_id = request.headers.get("X-GitHub-Delivery") or (
        "gh-" + hashlib.sha256(raw_body).hexdigest()[:32])
    event_type = request.headers.get("X-GitHub-Event") or ""
    result = await run_in_threadpool(
        github_service.handle_event, delivery_id, event_type, payload)
    return JSONResponse(status_code=200 if result.get("duplicate") else 202,
                        content=result)
