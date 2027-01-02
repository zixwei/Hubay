"""Agent routes (main.py split, move-only).

Moved verbatim from app/main.py: the /agents segment (24 routes:
register, profile, order, list, disconnect, connect cancel/revoke,
approve, suspend, subscription attach/verify/revoke/read, identity
bind/read/release, heartbeat, wake isolated/read/write, card
submit/verification, endpoint read) plus Agent*In/Subscription*In/
ApproveAgentBody/IdentityBindIn/HeartbeatIn/WakeChannelIn/
IsolatedWakeIn models and _with_response_tier/_admit_denied/
_effective_or_latest_subscription/_console_envelope/
_wake_channel_auth helpers (main.py re-exports the models and
helpers; /bootstrap stays in main.py and uses the re-exported
_with_response_tier). The one main.py helper this segment called,
_get_task_for_tenant, was extracted verbatim to app/task_lookup.py
(shared, main.py re-exports it); _fleet_call is imported from
app.routers.fleet where it already lives. Services are imported
under the same aliases main.py uses, so the existing monkeypatch
surface keeps affecting these routes. See docs/code-map.md.
"""
import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import agent_card
from app import api_adapter as adapter_service
from app import approvals as approvals_service
from app import entitlement as entitlement_service
from app import fleet as fleet_service
from app import jws as jws_lib
from app import observability as audit
from app import registry
from app import storage as db
from app import wake_notify
from app.identity import (is_tenant_admin, require_agent_auth,
                          require_api_key, require_tenant_auth)
from app.iso_time import _parse_iso_ts
from app.routers.fleet import _fleet_call
from app.routers.identity_bindings import ACCOUNT_REF_HASH_PATTERN, _check_identity_ref
from app.routers.skills import _agent_in_tenant_or_404
from app.task_lookup import _get_task_for_tenant
from octopus.fleet.constants import RESERVED_AGENT_IDS

router = APIRouter()


class AgentIn(BaseModel):
    agent_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    # 连接流程: 先在 Hub 挂名, agent 真连上时才有 endpoint, 故可空/可省略。
    # 此前 min_length=1 让桌面端表单 (endpoint 传空串) 每次连接都 422。
    endpoint: str = ""
    capabilities: list[str] = []


@router.post("/agents")
def create_agent(body: AgentIn, auth=Depends(require_tenant_auth)):
    # F1/F1r: reserved ids (console/orchestrator/worker system senders +
    # user/owner/lead/sweeper principal tokens) name a system/caller
    # kind, never an agent; registering one (console above all) would
    # hand an external agent the system-sender identity.
    if body.agent_id.strip().lower() in RESERVED_AGENT_IDS:
        raise HTTPException(status_code=400, detail="reserved_agent_id")
    try:
        agent = registry.register_agent(
            auth["tenant_id"], body.agent_id, body.name, body.endpoint, body.capabilities
        )
    except ValueError as e:
        code = 400 if str(e) in ("invalid_capability", "reserved_agent_id") else 409
        raise HTTPException(status_code=code, detail=str(e))
    audit.record(
        auth["tenant_id"], "agent.register", body.agent_id,
        {"name": body.name, "principal": audit.principal(auth)},
    )
    return agent


class AgentProfileIn(BaseModel):
    # None = leave unchanged. name may not become empty; role may be
    # cleared. agent_id and product are not editable here.
    name: str | None = Field(default=None, max_length=256)
    role: str | None = Field(default=None, max_length=256)
    # Static capability tags, owner-maintained; None = unchanged.
    capabilities: list[str] | None = Field(default=None, max_length=32)
    # Response tier (realtime/near_realtime/daily); None = unchanged.
    response_tier: str | None = Field(default=None, max_length=32)
    # #qsbm6z: owner switch for agent-to-agent dispatch; None = unchanged,
    # default ON for every member.
    can_dispatch: bool | None = None


@router.patch("/agents/{agent_id}")
def update_agent_profile(agent_id: str, body: AgentProfileIn,
                         auth=Depends(require_tenant_auth)):
    if body.response_tier is not None:
        # Validate before any write: a bad tier must not leave the
        # profile half-landed.
        try:
            adapter_service.validate_tier_for_agent(
                auth["tenant_id"], agent_id, body.response_tier)
        except adapter_service.AdapterError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message)
    try:
        agent = registry.update_agent_profile(
            auth["tenant_id"], agent_id, body.name, body.role, body.capabilities,
            can_dispatch=body.can_dispatch,
        )
    except ValueError as e:
        detail = str(e)
        code = 404 if detail.endswith("not found") else 400
        raise HTTPException(status_code=code, detail=detail)
    if body.response_tier is not None:
        try:
            adapter_service.set_response_tier(
                auth["tenant_id"], agent_id, body.response_tier)
        except adapter_service.AdapterError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message)
    audit.record(
        auth["tenant_id"], "agent.update_profile", agent_id,
        {"name": agent["name"], "role": agent.get("role", ""),
         "capabilities": agent.get("capabilities", []),
         "response_tier": body.response_tier,
         "can_dispatch": agent.get("can_dispatch", True),
         "principal": audit.principal(auth)},
    )
    return _with_response_tier(auth["tenant_id"], agent)


def _with_response_tier(tenant_id, agent):
    tier = adapter_service.tier_of(tenant_id, agent["agent_id"])
    agent["response_tier"] = tier
    agent["response_tier_label"] = adapter_service.TIER_LABELS[tier]
    return agent


class AgentOrderIn(BaseModel):
    # Full visible member sequence after a drag (#yta086). Bounded so a
    # malformed client cannot write an unbounded order list.
    agent_ids: list[str] = Field(default_factory=list, max_length=512)


@router.put("/agents/order")
def reorder_agents(body: AgentOrderIn, auth=Depends(require_tenant_auth)):
    """Owner drag-reorder: persist member order on the Hub so every
    client (and a restart) shows the same sequence. Tenant-key only --
    an agent key must not reshuffle the owner's list."""
    ids = [a.strip() for a in body.agent_ids]
    if not ids or any(not a for a in ids) or len(set(ids)) != len(ids):
        raise HTTPException(status_code=400, detail="invalid_agent_ids")
    ordered = db.set_agent_order(auth["tenant_id"], ids)
    if ordered is None:
        raise HTTPException(status_code=404, detail="agent not found")
    audit.record(
        auth["tenant_id"], "agent.reorder", "agents-order",
        {"agent_ids": ids, "principal": audit.principal(auth)},
    )
    return {"agent_ids": ordered}


@router.get("/agents")
def list_agents(auth=Depends(require_api_key)):
    return [_with_response_tier(auth["tenant_id"], agent)
            for agent in registry.list_agents(tenant_id=auth["tenant_id"])]



@router.post("/agents/{agent_id}/disconnect")
def disconnect_agent(agent_id: str, auth=Depends(require_tenant_auth)):
    """#jwwcpv: disconnect a connected agent (owner action, app confirms
    twice before calling). Immediately offline, agent_key/session
    invalid (issued keys revoked + member suspended so env keys are
    refused too), audited with who/when/whom. Re-approval through the
    normal owner admission path is required before a fresh connect code
    can reconnect the same agent_id."""
    tenant_id = auth["tenant_id"]
    now = datetime.now(timezone.utc).isoformat()
    outcome = db.disconnect_agent(tenant_id, agent_id, now)
    if outcome is None:
        raise HTTPException(status_code=404, detail="agent not found")
    audit.record(tenant_id, "agent.disconnect", agent_id, {
        "agent_id": agent_id,
        "disconnected_at": now,
        "previous_status": outcome["previous_status"],
        "revoked_keys": outcome["revoked_keys"],
        "principal": audit.principal(auth),
    })
    agent = registry.get_agent(agent_id, tenant_id)
    agent["disconnected"] = True
    agent["revoked_keys"] = outcome["revoked_keys"]
    return agent



@router.delete("/agents/{agent_id}")
def delete_agent_member(agent_id: str, auth=Depends(require_tenant_auth)):
    """Hard-delete a member profile (tenant-admin action; an
    admin-scope fleet credential qualifies). Irreversible: issued
    keys/codes are revoked and the profile row is removed; history
    keeps the agent_id string. An agent principal can never delete
    itself, and an admin-scope member must be demoted by the owner
    before anyone deletes it."""
    tenant_id = auth["tenant_id"]
    if auth.get("agent_id") == agent_id:
        raise HTTPException(status_code=403, detail="cannot_delete_self")
    _agent_in_tenant_or_404(agent_id, tenant_id)
    for key in db.list_agent_key_scopes(tenant_id, agent_id):
        raw = key.get("scopes")
        if raw:
            try:
                import json as _json
                if "admin" in _json.loads(raw):
                    raise HTTPException(
                        status_code=409,
                        detail="admin_agent_must_be_demoted_first")
            except (TypeError, ValueError):
                raise HTTPException(
                    status_code=409,
                    detail="admin_agent_must_be_demoted_first")
    now = datetime.now(timezone.utc).isoformat()
    outcome = db.delete_agent(tenant_id, agent_id, now)
    if outcome is None:
        raise HTTPException(status_code=404, detail="agent not found")
    audit.record(tenant_id, "agent.delete", agent_id, {
        "agent_id": agent_id,
        "deleted_at": now,
        "previous_status": outcome["previous_status"],
        "revoked_keys": outcome["revoked_keys"],
        "principal": audit.principal(auth),
    })
    return {"agent_id": agent_id, "deleted": True,
            "previous_status": outcome["previous_status"],
            "revoked_keys": outcome["revoked_keys"]}



@router.post("/agents/{agent_id}/connect/cancel")
def cancel_pending_connection(agent_id: str,
                              auth=Depends(require_tenant_auth)):
    """#j7xnag: cancel a connecting / pending-approval member.

    Pending only (Unconnected idempotent): old connect codes and the
    pending agent.admit record are invalidated in the storage
    transaction and the retained profile returns to Unconnected, from
    which a fresh owner-issued code can reconnect. Active/Suspended
    members are refused untouched -- disconnect/delete of an
    already-connected member is a different, existing action.
    """
    tenant_id = auth["tenant_id"]
    now = datetime.now(timezone.utc).isoformat()
    outcome, counts = db.cancel_pending_connection(
        tenant_id, agent_id, now, tenant_id)
    if outcome == "not_found":
        raise HTTPException(status_code=404, detail="agent not found")
    if outcome == "not_connecting":
        raise HTTPException(status_code=409,
                            detail="agent_not_connecting")
    audit.record(tenant_id, "agent.connect_cancel", agent_id, {
        "agent_id": agent_id,
        "cancelled_at": now,
        **counts,
        "principal": audit.principal(auth),
    })
    agent = registry.get_agent(agent_id, tenant_id)
    agent["connection_cancelled"] = True
    agent.update(counts)
    return agent


@router.post("/agents/{agent_id}/connect/revoke")
def revoke_connect_keys(agent_id: str, auth=Depends(require_tenant_auth)):
    _agent_in_tenant_or_404(agent_id, auth["tenant_id"])
    revoked = db.revoke_issued_agent_keys(
        auth["tenant_id"], agent_id, datetime.now(timezone.utc).isoformat())
    audit.record(auth["tenant_id"], "connect_code.revoke", agent_id,
                 {"revoked": revoked, "principal": audit.principal(auth)})
    return {"agent_id": agent_id, "revoked": revoked}



# --- #c98gun subscription admission ---
# Body models live here, not next to ApprovalRequestBody: FastAPI resolves
# a route's body annotation when the decorator runs, and the approve and
# subscription routes below are defined long before that class.


class SubscriptionIn(BaseModel):
    vendor: str = Field(min_length=1)
    plan_label: str = Field(min_length=1)
    account_ref_hash: str = Field(min_length=1)
    reference: str = ""
    expires_at: str = Field(min_length=1)
    notes: str = ""


class SubscriptionVerifyIn(BaseModel):
    verified_by: str = Field(min_length=1)
    notes: str = ""


class SubscriptionRevokeIn(BaseModel):
    notes: str = ""


class ApproveAgentBody(BaseModel):
    approval_id: str | None = None


def _admit_denied(auth, agent_id: str, reason: str):
    """Audit agent.admit_denied, then refuse with 403 `reason` (brief
    §2.5: every refused approval is audited). The denial handler also
    records the generic request.denied, as for every 403."""
    audit.record(auth["tenant_id"], "agent.admit_denied", agent_id, {
        "agent_id": agent_id,
        "reason": reason,
        "principal": audit.principal(auth),
    })
    raise HTTPException(status_code=403, detail=reason)


def _effective_or_latest_subscription(tenant_id: str, agent_id: str, now_dt):
    """Ruling 2 (xuse, 2026-12-08): a member's effective subscription is
    its row with status 'valid' that has not expired. When it has one,
    approve / suspend / GET judge that row, even while a newer declaration
    is pending; otherwise its latest row (None: no record). Read-only,
    outside any transaction: approve re-checks the same rule inside its
    CAS transaction (db.approve_agent_with_subscription)."""
    for s in db.list_subscriptions(tenant_id):
        if s["agent_id"] == agent_id and s["status"] == "valid":
            expires = _parse_iso_ts(s["expires_at"])
            if expires is not None and expires >= now_dt:
                return s
    return db.get_subscription(tenant_id, agent_id)


@router.post("/agents/{agent_id}/approve")
def approve_agent(agent_id: str, body: ApproveAgentBody | None = None,
                  auth=Depends(require_tenant_auth)):
    """Pending -> Active. #c98gun: three checks in a fixed order (brief
    §2.5), each with its own 403 detail: card -> subscription -> owner
    confirmation. The confirmation is consumed only after the CAS has
    committed (brief §4.4). No body = no confirmation = 403
    admission_not_confirmed (not 422)."""
    tenant_id = auth["tenant_id"]
    # 0. Member exists in this tenant (existing 404 detail).
    if db.get_agent(agent_id, tenant_id=tenant_id) is None:
        raise HTTPException(status_code=404, detail=f"agent {agent_id} not found")
    # 1. T13 card check, rule unchanged: no card at all is backward
    # compatible; a card that exists but is not VERIFIED blocks approval.
    existing_card = db.get_agent_card(agent_id)
    if existing_card is not None and \
            existing_card.get("verification_state") != "VERIFIED":
        _admit_denied(auth, agent_id, "card_not_verified")
    # 2. Subscription, read-only (re-checked in the CAS transaction, step 4).
    now_dt = datetime.now(timezone.utc)
    sub = _effective_or_latest_subscription(tenant_id, agent_id, now_dt)
    if sub is None or sub["status"] in (
        "pending_verification", "revoked", "superseded", "released"
    ):
        _admit_denied(auth, agent_id, "subscription_missing")
    if sub["status"] == "expired":
        _admit_denied(auth, agent_id, "subscription_expired")
    if sub["status"] != "valid":
        _admit_denied(auth, agent_id, "subscription_missing")
    expires = _parse_iso_ts(sub["expires_at"])
    if expires is None or expires < now_dt:
        # No grace at approve time (brief §2.5).
        _admit_denied(auth, agent_id, "subscription_expired")
    if db.is_subscription_hash_bound(tenant_id, agent_id, sub["account_ref_hash"]):
        _admit_denied(auth, agent_id, "subscription_bound")
    # 3. Owner confirmation, read-only (pattern of PUT /budgets/{id}/limit).
    approval_id = body.approval_id if body is not None else None
    if approval_id is None:
        _admit_denied(auth, agent_id, "admission_not_confirmed")
    confirmation = approvals_service.get_approval(approval_id)
    if confirmation is None or confirmation["tenant_id"] != tenant_id:
        raise HTTPException(status_code=404, detail="not_found")
    if (
        confirmation["operation"] != "agent.admit"
        or confirmation["target"] != agent_id
        or confirmation["status"] != "granted"
        or confirmation["used"]
    ):
        _admit_denied(auth, agent_id, "admission_not_confirmed")
    # 4. CAS + subscription re-check + confirmation consume in one
    # transaction (Codex P2, PR #50 round 1: consuming separately left a
    # crash window where the confirmation stayed reusable).
    outcome, _agent_row = "race", None
    for _attempt in range(3):
        outcome, _agent_row = db.approve_agent_with_subscription(
            tenant_id, agent_id, consume_approval_id=approval_id
        )
        if outcome != "race":
            break
    if outcome == "race":
        raise HTTPException(status_code=409, detail="agent_status_race")
    if outcome == "not_found":
        raise HTTPException(status_code=404, detail=f"agent {agent_id} not found")
    if outcome in ("subscription_missing", "subscription_expired", "subscription_bound"):
        _admit_denied(auth, agent_id, outcome)
    if outcome == "confirmation_consumed":
        # The confirmation was consumed (or revoked) after the read-only
        # check; the admission was rolled back with it.
        _admit_denied(auth, agent_id, "admission_not_confirmed")
    if outcome == "already_active":
        # No state change, but the presented confirmation is spent (the
        # storage call consumed it in its transaction, Codex P2 round 2).
        return registry.get_agent(agent_id, tenant_id)
    # 5. Audit only. agent.status.changed was already written inside
    # db.approve_agent_with_subscription's transaction; writing it here too
    # would emit it twice (#yrqyzz part-1 fallback lesson).
    audit.record(tenant_id, "agent.approve", agent_id, {
        "principal": audit.principal(auth),
        "approval_id": approval_id,
    })
    return registry.get_agent(agent_id, tenant_id)


@router.post("/agents/{agent_id}/suspend")
def suspend_agent(agent_id: str, auth=Depends(require_tenant_auth)):
    """#c98gun: a member leaving releases its subscription in force (it can
    be bound to someone else). Suspension itself never requires a
    subscription: a member without one is suspended as before."""
    tenant_id = auth["tenant_id"]
    if db.get_agent(agent_id, tenant_id=tenant_id) is None:
        raise HTTPException(status_code=404, detail=f"agent {agent_id} not found")
    target = _effective_or_latest_subscription(
        tenant_id, agent_id, datetime.now(timezone.utc)
    )
    if target is not None and target["status"] == "valid":
        row, _suspended, outcome = db.transition_subscription_status(
            tenant_id, agent_id, "released",
            subscription_id=target["subscription_id"],
        )
        if outcome == "race":
            raise HTTPException(status_code=409, detail="agent_status_race")
        if outcome == "ok":
            agent = registry.get_agent(agent_id, tenant_id)
            if agent["status"] != "Suspended":
                # Pending (verified, not yet approved) member: the release
                # suspends only Active members, so suspend it the usual way
                # (ruling 4: no regression for Pending members).
                try:
                    agent = registry.suspend_agent(tenant_id, agent_id)
                except ValueError as e:
                    raise HTTPException(status_code=404, detail=str(e))
            audit.record(tenant_id, "agent.suspend", agent_id,
                         {"principal": audit.principal(auth)})
            audit.record(tenant_id, "subscription.released", agent_id, {
                "agent_id": agent_id,
                "subscription_id": row["subscription_id"],
                "principal": audit.principal(auth),
            })
            return agent
        # not_found / not_flippable: the binding changed concurrently;
        # fall through to the plain suspension below.
    try:
        agent = registry.suspend_agent(tenant_id, agent_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    audit.record(tenant_id, "agent.suspend", agent_id, {"principal": audit.principal(auth)})
    # #yrqyzz: the agent.status.changed event lives inside
    # db.set_agent_status / db.transition_subscription_status; no
    # route-level event write.
    return agent


@router.post("/agents/{agent_id}/subscription")
def attach_subscription(agent_id: str, body: SubscriptionIn,
                        auth=Depends(require_tenant_auth)):
    """#c98gun: attach or update a declaration (pending_verification).
    Only the SHA-256 of the account identifier is accepted; the Hub never
    sees the raw value."""
    tenant_id = auth["tenant_id"]
    _agent_in_tenant_or_404(agent_id, tenant_id)
    if re.fullmatch(ACCOUNT_REF_HASH_PATTERN, body.account_ref_hash) is None:
        raise HTTPException(status_code=400, detail="account_ref_hash must be 64 lowercase hex")
    try:
        datetime.fromisoformat(body.expires_at.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=400, detail="expires_at must be ISO-8601")
    row = db.upsert_subscription_declaration(
        tenant_id, agent_id, body.vendor, body.plan_label, body.account_ref_hash,
        body.reference, body.expires_at, body.notes,
    )
    audit.record(tenant_id, "subscription.attached", agent_id, {
        "agent_id": agent_id,
        "vendor": body.vendor,
        "plan_label": body.plan_label,
        "account_ref_hash": body.account_ref_hash,
        "expires_at": body.expires_at,
        "principal": audit.principal(auth),
    })
    return row


@router.post("/agents/{agent_id}/subscription/verify")
def verify_agent_subscription(agent_id: str, body: SubscriptionVerifyIn,
                              auth=Depends(require_tenant_auth)):
    """#c98gun: the admin verified the proof outside the Hub. The member's
    old valid row (if any) becomes superseded in the same transaction."""
    tenant_id = auth["tenant_id"]
    _agent_in_tenant_or_404(agent_id, tenant_id)
    try:
        row, superseded = db.verify_subscription(
            tenant_id, agent_id, body.verified_by, body.notes
        )
    except ValueError as e:
        if str(e) == "not_found":
            raise HTTPException(status_code=404, detail="not_found")
        if str(e) == "not_pending":
            raise HTTPException(status_code=409, detail="subscription_not_pending")
        if str(e) == "subscription_bound":
            raise HTTPException(status_code=403, detail="subscription_bound")
        raise
    entitlement_service.invalidate(tenant_id, agent_id)
    entitlement_service.invalidate(tenant_id, None)
    audit.record(tenant_id, "subscription.verified", agent_id, {
        "agent_id": agent_id,
        "verified_by": body.verified_by,
        "principal": audit.principal(auth),
    })
    if superseded is not None:
        audit.record(tenant_id, "subscription.superseded", agent_id, {
            "agent_id": agent_id,
            "subscription_id": superseded["subscription_id"],
            "principal": audit.principal(auth),
        })
    return row


@router.post("/agents/{agent_id}/subscription/revoke")
def revoke_agent_subscription(agent_id: str, body: SubscriptionRevokeIn,
                              auth=Depends(require_tenant_auth)):
    """#c98gun: revoke (cancelled / refunded / banned). An Active member is
    suspended in the same transaction; its agent key stops working."""
    tenant_id = auth["tenant_id"]
    _agent_in_tenant_or_404(agent_id, tenant_id)
    row, suspended, outcome = db.transition_subscription_status(
        tenant_id, agent_id, "revoked"
    )
    if outcome == "not_found":
        raise HTTPException(status_code=404, detail="not_found")
    if outcome == "not_flippable":
        raise HTTPException(status_code=409, detail="subscription_not_active")
    if outcome == "race":
        raise HTTPException(status_code=409, detail="agent_status_race")
    entitlement_service.invalidate(tenant_id, agent_id)
    entitlement_service.invalidate(tenant_id, None)
    audit.record(tenant_id, "subscription.revoked", agent_id, {
        "agent_id": agent_id,
        "subscription_id": row["subscription_id"],
        "notes": body.notes,
        "principal": audit.principal(auth),
    })
    if suspended:
        audit.record(tenant_id, "agent.suspend", agent_id, {
            "agent_id": agent_id,
            "principal": audit.principal(auth),
            "reason": "subscription_revoked",
        })
    return {
        "subscription": row,
        "agent_suspended": suspended,
        "agent": registry.get_agent(agent_id, tenant_id),
    }


@router.get("/agents/{agent_id}/subscription")
def get_agent_subscription(agent_id: str, auth=Depends(require_api_key)):
    """#c98gun: tenant key, or the member's own agent key. No record is
    200 with subscription null, not 404. The row shown is the one the
    status is derived from (ruling 2)."""
    if not is_tenant_admin(auth) and auth.get("agent_id") != agent_id:
        raise HTTPException(status_code=403, detail="tenant admin credential required")
    tenant_id = auth["tenant_id"]
    _agent_in_tenant_or_404(agent_id, tenant_id)
    return {
        "agent_id": agent_id,
        "tenant_id": tenant_id,
        "subscription": _effective_or_latest_subscription(
            tenant_id, agent_id, datetime.now(timezone.utc)
        ),
        "subscription_status": db.subscription_status_for_agent(tenant_id, agent_id),
    }




# --- Google sign-in identity binding (docs/google-login.md) ---
# Metadata only: the app sends vendor + SHA-256 of the vendor's stable
# account id (Google `sub`). No token, no email, no raw id is accepted or
# stored. Binding never admits, suspends or re-checks anyone: approve and
# the subscription review do not read it (storage block comment).


class IdentityBindIn(BaseModel):
    vendor: str = Field(min_length=1)
    account_ref_hash: str = Field(min_length=1)


@router.post("/agents/{agent_id}/identity")
def bind_agent_identity(agent_id: str, body: IdentityBindIn,
                        auth=Depends(require_tenant_auth)):
    """Bind the signed-in owner to this member's effective subscription.
    200 with created=false when this identity already holds it (idempotent;
    the app re-binds on every sign-in). 409 when the member has no
    subscription in force (detail = the admission verdict, rule unchanged)
    or another identity holds it (identity_bound_to_other)."""
    tenant_id = auth["tenant_id"]
    _agent_in_tenant_or_404(agent_id, tenant_id)
    _check_identity_ref(body.vendor, body.account_ref_hash)
    outcome, row, released = db.bind_login_identity(
        tenant_id, agent_id, body.vendor, body.account_ref_hash
    )
    if outcome == "not_found":
        raise HTTPException(status_code=404, detail="not_found")
    if outcome in ("subscription_missing", "subscription_expired", "subscription_bound"):
        raise HTTPException(status_code=409, detail=outcome)
    if outcome == "identity_conflict":
        raise HTTPException(status_code=409, detail="identity_bound_to_other")
    if outcome == "ok":
        audit.record(tenant_id, "identity.bound", agent_id, {
            "agent_id": agent_id,
            "vendor": body.vendor,
            "account_ref_hash": body.account_ref_hash,
            "subscription_id": row["subscription_id"],
            "released_stale": released,
            "principal": audit.principal(auth),
        })
    return {"binding": row, "binding_status": "bound", "created": outcome == "ok"}


@router.get("/agents/{agent_id}/identity")
def get_agent_identity(agent_id: str, auth=Depends(require_api_key)):
    """Tenant key, or the member's own agent key (same rule as GET
    /agents/{id}/subscription). No binding is 200 with binding null."""
    if not is_tenant_admin(auth) and auth.get("agent_id") != agent_id:
        raise HTTPException(status_code=403, detail="tenant admin credential required")
    tenant_id = auth["tenant_id"]
    _agent_in_tenant_or_404(agent_id, tenant_id)
    binding, status = db.get_login_identity_binding(tenant_id, agent_id)
    return {
        "agent_id": agent_id,
        "tenant_id": tenant_id,
        "binding": binding,
        "binding_status": status,
    }


@router.post("/agents/{agent_id}/identity/release")
def release_agent_identity(agent_id: str, auth=Depends(require_tenant_auth)):
    """Release the member's binding (stale ones included). The member's
    status and subscription are untouched."""
    tenant_id = auth["tenant_id"]
    _agent_in_tenant_or_404(agent_id, tenant_id)
    released = db.release_login_identity(tenant_id, agent_id)
    if released == 0:
        raise HTTPException(status_code=409, detail="identity_not_bound")
    audit.record(tenant_id, "identity.released", agent_id, {
        "agent_id": agent_id,
        "released": released,
        "principal": audit.principal(auth),
    })
    return {"agent_id": agent_id, "released": released}


def _console_envelope(*, tenant_id, task_id, event_type, payload):
    """Build a Channel-C envelope for a Hub-initiated event (sender =
    recipient = "console", legacy issue 3) using the same build_envelope
    the message bus uses -- no parallel envelope shape (legacy issue 6:
    reuses build_envelope's bare `"signature": None`, no extra signature_*
    keys added)."""
    from app.messaging import build_envelope

    return build_envelope(
        tenant_id=tenant_id,
        sender_agent_id="console",
        recipient_agent_id="console",
        task_id=task_id,
        event_type=event_type,
        payload=payload,
    )


class HeartbeatIn(BaseModel):
    # Watch-loop recovery report: reconnected=True exactly once, on the
    # first heartbeat after a disconnect, with why it dropped.
    reconnected: bool = False
    disconnect_reason: str | None = None
    reconnect_event_id: str | None = None
    # Member self-report for the status card; all optional, old
    # clients omit them and keep working unchanged.
    runtime_location: str | None = None
    model_name: str | None = None
    model_provider: str | None = None
    # Busy/idle self-report on the keepalive channel (2026-12-28:
    # members all showed idle because watch only sent keepalive and
    # status_table was only written by POST /fleet/heartbeat).
    # Optional: omitted = old-client keepalive, behavior unchanged.
    # Enum excludes "lost" (set by others/sweep only); progress and
    # attempt_id are length/pattern capped like FleetHeartbeatIn.
    status: str | None = Field(
        default=None, pattern=r"^(working|blocked|idle|done)$")
    progress: str | None = Field(default=None, max_length=500)
    attempt_id: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}#[0-9]{1,6}$")


@router.post("/agents/{agent_id}/heartbeat")
def heartbeat_agent(agent_id: str, payload: HeartbeatIn | None = None,
                    auth=Depends(require_agent_auth)):
    if auth["agent_id"] != agent_id:
        raise HTTPException(status_code=403, detail="cannot heartbeat for another agent")
    try:
        # Unreachable via require_agent_auth (it already proves the agent
        # registered and Active in this tenant); kept as defense in depth.
        result = registry.heartbeat(auth["tenant_id"], agent_id,
            reconnected=bool(payload and payload.reconnected),
            disconnect_reason=payload.disconnect_reason if payload else None,
            reconnect_event_id=payload.reconnect_event_id if payload else None,
            runtime_location=payload.runtime_location if payload else None,
            model_name=payload.model_name if payload else None,
            model_provider=payload.model_provider if payload else None)
    except ValueError:
        raise HTTPException(status_code=404, detail="agent not found")
    # Presence (last_seen) is already recorded above, so a rejected
    # status report never makes a live watcher look offline. With a
    # status, write status_table through the same fleet path as
    # POST /fleet/heartbeat: role comes from auth (never the body),
    # attempt ownership/lease rules are the board's (working/blocked
    # must hold the attempt; working without one only as the generic
    # main-chat busy label). progress/attempt_id without status are
    # ignored (additive old-client pin).
    fleet_hb = None
    status_rejected = None
    if payload is not None and payload.status:
        try:
            fleet_hb = _fleet_call(
                fleet_service.heartbeat, auth["tenant_id"], auth,
                payload.status, payload.attempt_id,
                payload.progress or "")
        except HTTPException as exc:
            # Keepalive is liveness, status is advisory: a rejected
            # status (unheld/expired attempt) still returns 200 with
            # the heartbeat body + rejected marker, so audit /
            # pending_deliveries / batched_wakes below are never
            # blocked behind a stale status file. POST
            # /fleet/heartbeat keeps its strict 409.
            status_rejected = {"code": exc.status_code,
                               "detail": str(exc.detail)}
    audit.record(auth["tenant_id"], "agent.heartbeat", agent_id, {"principal": audit.principal(auth)})
    # Realtime step 2: normal wakes batch to the next heartbeat -- hand
    # over the merged pending deliveries + batched wake summary here
    # (still pending until ACK; heartbeat delivers, it does not ACK).
    pending = db.watch_deliveries(auth["tenant_id"], agent_id, since=0,
                                  limit=50)
    result = dict(result)
    result["pending_deliveries"] = pending
    result["pending_count"] = db.count_pending_deliveries(
        auth["tenant_id"], agent_id)
    result["pending_truncated"] = result["pending_count"] > len(pending)
    result["batched_wakes"] = wake_notify.take_batched(
        auth["tenant_id"], agent_id)
    if status_rejected is not None:
        result["heartbeat_status_rejected"] = status_rejected
    if fleet_hb is not None:
        result["heartbeat_status"] = fleet_hb.status.value
        result["heartbeat_progress"] = fleet_hb.progress or None
        result["heartbeat_attempt_id"] = fleet_hb.attempt_id
        result["heartbeat_at"] = (
            fleet_hb.at.isoformat() if fleet_hb.at else None)
    return result


class WakeChannelIn(BaseModel):
    # Partial update: only fields actually sent change; null/"" clears.
    # webhook_secret is write-only (never returned); clearing the URL
    # clears the secret too unless a new secret rides along.
    email: str | None = None
    webhook_url: str | None = None
    webhook_secret: str | None = None


def _wake_channel_auth(agent_id: str, auth) -> str:
    """Tenant key: any member of its tenant (the app). Agent key: only
    itself -- an agent can never read or move another agent's wake
    channel. Unknown / cross-tenant member -> 404."""
    if auth.get("agent_id") is not None and auth["agent_id"] != agent_id:
        raise HTTPException(
            status_code=403,
            detail="agent key may only manage its own wake channel")
    _agent_in_tenant_or_404(agent_id, auth["tenant_id"])
    return auth["tenant_id"]


class IsolatedWakeIn(BaseModel):
    # Exactly one existing task id; no list, so a merged payload is
    # impossible by construction (#z6ap7z).
    task_id: str


@router.post("/agents/{agent_id}/wake/isolated")
def post_agent_wake_isolated(agent_id: str, body: IsolatedWakeIn,
                             auth=Depends(require_api_key)):
    """Isolated single-test-ID real webhook wake (#z6ap7z).

    Direct primary-key task lookup only (no tenant/fleet panel scan);
    the task must be assigned to this agent. Self-dispatch normally
    sends no wake, so an agent may trigger its own isolated test wake.
    Bypasses throttle/coalesce/budget merging: payload task_ids is
    exactly [task_id]. Production Trigger config is not read or changed.
    """
    tenant_id = _wake_channel_auth(agent_id, auth)
    task = _get_task_for_tenant(body.task_id, tenant_id)
    if task["agent_id"] != agent_id:
        raise HTTPException(
            status_code=403,
            detail="isolated wake task is not assigned to this agent")
    result = wake_notify.notify_isolated(tenant_id, agent_id,
                                         body.task_id)
    if result == "ignored":
        raise HTTPException(status_code=400, detail="invalid task_id")
    audit.record(tenant_id, "agent.wake.isolated", agent_id, {
        "task_id": body.task_id, "result": result,
        "principal": audit.principal(auth),
    })
    return {"result": result, "agent_id": agent_id,
            "task_id": body.task_id, "task_ids": [body.task_id],
            "isolated": True}


@router.get("/agents/{agent_id}/wake/isolated/{task_id}")
def get_agent_wake_isolated(agent_id: str, task_id: str,
                            auth=Depends(require_api_key)):
    """Isolated receive side (#z6ap7z): only this agent's deliveries
    for exactly this task id -- never the merged watch/mine batch."""
    tenant_id = _wake_channel_auth(agent_id, auth)
    task = _get_task_for_tenant(task_id, tenant_id)
    if task["agent_id"] != agent_id:
        raise HTTPException(
            status_code=403,
            detail="isolated wake task is not assigned to this agent")
    deliveries = db.list_deliveries(
        tenant_id, recipient_agent_id=agent_id, task_id=task_id)
    return {"agent_id": agent_id, "task_id": task_id,
            "task_ids": [task_id], "isolated": True,
            "deliveries": deliveries}


@router.get("/agents/{agent_id}/wake")
def get_agent_wake(agent_id: str, auth=Depends(require_api_key)):
    tenant_id = _wake_channel_auth(agent_id, auth)
    return wake_notify.public_view(tenant_id, agent_id)


@router.put("/agents/{agent_id}/wake")
def put_agent_wake(agent_id: str, body: WakeChannelIn,
                   auth=Depends(require_api_key)):
    tenant_id = _wake_channel_auth(agent_id, auth)
    fields = {name: getattr(body, name) for name in body.model_fields_set}
    try:
        view = wake_notify.register(tenant_id, agent_id, fields)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    # Audit shape only: which channels exist now, never the secret (and
    # not the address/URL either -- the row itself is the record).
    audit.record(tenant_id, "agent.wake.register", agent_id, {
        "fields": sorted(fields),
        "has_email": bool(view["email"]),
        "has_webhook": bool(view["webhook_url"]),
        "has_webhook_secret": view["has_webhook_secret"],
        "principal": audit.principal(auth),
    })
    return view


@router.post("/agents/{agent_id}/card")
def submit_agent_card(agent_id: str, body: dict, auth=Depends(require_api_key)):
    """T13: submit an agent card (detached JWS RFC 7797 over canonical JSON).

    The card body carries the card fields plus an optional "signature"
    (the detached JWS compact string). The card WITHOUT the signature
    field is the canonical-JSON input. Unsigned -> UNVERIFIED (never
    auto-trusted); bad signature / unknown / revoked / expired kid /
    identity mismatch -> INVALID; all checks pass -> VERIFIED."""
    tenant_id = auth["tenant_id"]
    # 1. Agent must exist and belong to the auth tenant -> else 404.
    if db.get_agent(agent_id, tenant_id=tenant_id) is None:
        raise HTTPException(status_code=404, detail="agent not found")
    # 2. Path agent_id must equal body agent_id -> 400; body tenant_id
    # must equal the auth tenant -> 404 (cross-tenant never 403).
    if body.get("agent_id") != agent_id:
        raise HTTPException(status_code=400, detail="agent_id mismatch")
    if body.get("tenant_id") != tenant_id:
        raise HTTPException(status_code=404, detail="agent not found")
    # 3. Strip "signature" to get the card dict; compute canonical JSON.
    signature = body.get("signature")
    card = {k: v for k, v in body.items() if k != "signature"}
    # 4. Verify against the trust store.
    state, reason = agent_card.verify_card(
        card, signature, get_key=db.get_agent_card_key
    )
    # 5. Upsert the card with that state (verified_at = now when VERIFIED).
    db.insert_agent_card(agent_id, tenant_id, card, signature, state, reason=reason)
    # 6. Audit EVERY submission (every state determination is a transition).
    kid = None
    if signature:
        try:
            header, _p, _s = jws_lib.parse_compact(signature, allow_empty_payload=True)
            kid = header.get("kid")
        except ValueError:
            kid = None
    audit.record(
        tenant_id,
        "agent_card.verified",
        agent_id,
        {
            "tenant_id": tenant_id,
            "agent_id": agent_id,
            "verification_state": state,
            "reason": reason,
            "kid": kid,
            "principal": audit.principal(auth),
        },
    )
    # 7. Return the stored card.
    return {
        "agent_id": agent_id,
        "tenant_id": tenant_id,
        "card": card,
        "verification_state": state,
        "reason": reason,
    }


@router.get("/agents/{agent_id}/card/verification")
def get_agent_card_verification(agent_id: str, auth=Depends(require_api_key)):
    """T13: read the card's verification state."""
    tenant_id = auth["tenant_id"]
    if db.get_agent(agent_id, tenant_id=tenant_id) is None:
        raise HTTPException(status_code=404, detail="agent not found")
    stored = db.get_agent_card(agent_id)
    if stored is None:
        raise HTTPException(status_code=404, detail="no card submitted")
    return {
        "agent_id": agent_id,
        "tenant_id": tenant_id,
        "verification_state": stored.get("verification_state"),
        "reason": stored.get("reason"),
        "card": stored.get("card") or stored.get("card_json") or {},
    }


@router.get("/agents/{agent_id}")
def get_agent_endpoint(agent_id: str, auth=Depends(require_api_key)):
    agent = registry.get_agent(agent_id, tenant_id=auth["tenant_id"])
    if not agent:
        raise HTTPException(status_code=404, detail="agent not found")
    return agent

