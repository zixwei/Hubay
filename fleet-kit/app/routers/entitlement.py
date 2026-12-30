"""Entitlement status route (main.py split, move-only).

Moved verbatim from app/main.py: GET /entitlement/status, a
1-route prefix (the smallest remaining handler in the PR1
inventory). No behavior change; config and entitlement are
imported under the same aliases main.py uses (config,
entitlement_service), so the existing monkeypatch surface
(app.config.ENTITLEMENT_GATE_ENABLED) keeps affecting this route.
The /internal/entitlement/webhook route lives in
app/routers/internal.py under its own internal prefix.
"""
from fastapi import APIRouter, Depends

from app import config
from app import entitlement as entitlement_service
from app.identity import require_api_key

router = APIRouter()


@router.get("/entitlement/status")
def entitlement_status(auth=Depends(require_api_key)):
    """1a: the caller's entitlement state + 1b sync health. Allowlisted
    in every state so a refused client can always read its reason.
    payment_ref and credentials are never returned."""
    state = entitlement_service.sync_state()
    return {
        "tenant_id": auth["tenant_id"],
        "agent_id": auth.get("agent_id"),
        "state": entitlement_service.entitlement_state(
            auth["tenant_id"], auth.get("agent_id")),
        "gate_enabled": config.ENTITLEMENT_GATE_ENABLED,
        "sync": {
            "last_success_at": state["last_success_at"],
            "last_reconcile_at": state["last_reconcile_at"],
            "consecutive_failures": state["consecutive_failures"],
        },
    }
