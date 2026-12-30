"""Billing routes (main.py split, move-only).

Moved verbatim from app/main.py: GET /billing/plans,
POST /billing/checkout-session, POST /billing/webhook/stripe and
POST /billing/paypal/order, plus the CheckoutIn model. No behavior
change; billing is imported under the same alias main.py uses
(billing_service), so the existing monkeypatch surface keeps
affecting these routes. See docs/code-map.md.
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app import billing as billing_service
from app.identity import require_api_key

router = APIRouter()


# --- Payment entry (app/billing.py, docs/payment-entry-neon.md) ---
# /billing/ is entitlement-allowlisted so a refused client can always
# reach renewal. Real collection is fail-closed behind the billing
# kill switch + mode gates; defaults refuse every charge path.


class CheckoutIn(BaseModel):
    plan: str = Field(min_length=1)
    success_url: str = Field(min_length=1)
    cancel_url: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1)


@router.get("/billing/plans")
def billing_plans(auth=Depends(require_api_key)):
    """Plan catalogue + whether collection is open. No secrets."""
    return billing_service.plans()


@router.post("/billing/checkout-session")
def billing_checkout_session(body: CheckoutIn,
                             auth=Depends(require_api_key)):
    try:
        return billing_service.create_stripe_checkout_session(
            tenant_id=auth["tenant_id"],
            agent_id=auth.get("agent_id") or "",
            plan=body.plan, success_url=body.success_url,
            cancel_url=body.cancel_url,
            idempotency_key=body.idempotency_key)
    except billing_service.BillingDisabled as e:
        raise HTTPException(status_code=403, detail=str(e))
    except billing_service.BillingConfigError as e:
        raise HTTPException(status_code=503, detail=str(e))


@router.post("/billing/webhook/stripe")
async def billing_stripe_webhook(request: Request):
    """Signature-verified, deduped; returns the Neon entitlement
    action. Grants nothing here (reconcile-before-grant in Neon)."""
    body = await request.body()
    try:
        return billing_service.handle_stripe_webhook(
            body, request.headers.get("stripe-signature") or "")
    except billing_service.BillingConfigError as e:
        raise HTTPException(status_code=401, detail=str(e))
    except ValueError:
        raise HTTPException(status_code=400, detail="bad_json")


@router.post("/billing/paypal/order")
def billing_paypal_order(body: CheckoutIn,
                         auth=Depends(require_api_key)):
    try:
        return billing_service.create_paypal_order(
            tenant_id=auth["tenant_id"], plan=body.plan)
    except billing_service.BillingDisabled as e:
        raise HTTPException(status_code=403, detail=str(e))
    except billing_service.BillingConfigError as e:
        raise HTTPException(status_code=503, detail=str(e))
