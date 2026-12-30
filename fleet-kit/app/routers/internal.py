"""Internal routes (main.py split, move-only).

Moved verbatim from app/main.py: POST /internal/entitlement/webhook,
a 1-route prefix (the smallest remaining handler). No behavior
change; entitlement is imported under the same alias main.py uses
(entitlement_service), so the existing monkeypatch surface keeps
affecting this route.
"""
import json

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from app import entitlement as entitlement_service

router = APIRouter()


@router.post("/internal/entitlement/webhook")
async def entitlement_webhook(request: Request):
    """1b push path (webhook first, minute pull is the backstop):
    Neon-side changes land immediately and invalidate the decision
    cache, so revocation refuses within 5 minutes. HMAC-SHA256 over
    the raw body; unset secret disables the endpoint (fail closed)."""
    body = await request.body()
    signature = request.headers.get("x-entitlement-signature") or ""
    if not entitlement_service.verify_webhook_signature(body, signature):
        raise HTTPException(status_code=401, detail="bad_signature")
    try:
        payload = json.loads(body or b"{}")
    except ValueError:
        raise HTTPException(status_code=400, detail="bad_json")
    records = payload.get("records") if isinstance(payload, dict) else None
    if records is None and isinstance(payload, dict) and payload.get("tenant_id"):
        records = [payload]
    if not isinstance(records, list):
        raise HTTPException(status_code=400, detail="bad_records")
    try:
        result = await run_in_threadpool(
            entitlement_service.apply_records, records, "neon-webhook")
    except entitlement_service.EntitlementSyncError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, **result}
