"""Approvals routes (main.py split, move-only).

Moved verbatim from app/main.py: the /approvals prefix (8 routes),
ApprovalRequestBody/ApprovalDecisionBody models, _decide_approval_route
and the _advance_workflow/_advance_fleet_action_card/
_advance_workflow_approval hooks (re-exported by main.py for its
remaining task callers). Same aliases as main.py
(approvals_service/audit/mcp_policy/workflow_service/fleet_service).
See docs/code-map.md.
"""
import hashlib
import logging
from collections import Counter

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import approvals as approvals_service
from app import fleet as fleet_service
from app import mcp_policy
from app import observability as audit
from app import workflows as workflow_service
from app.identity import require_api_key, require_task_auth

logger = logging.getLogger("agent_fleet_hub")

router = APIRouter()


class ApprovalRequestBody(BaseModel):
    tenant_id: str | None = None
    operation: str = Field(min_length=1)
    target: str = ""
    reason: str = ""


class ApprovalDecisionBody(BaseModel):
    reason: str = ""


@router.post("/approvals")
def create_approval(body: ApprovalRequestBody, auth=Depends(require_task_auth)):
    # auth carries "auth_kind": "tenant" / "agent" / "operator" (see
    # app/identity _check_client_key). Operator has no tenant of its own,
    # so it names the tenant in the body; tenant/agent keys use their own.
    if auth.get("auth_kind") == "operator":
        if body.tenant_id is None:
            raise HTTPException(status_code=400, detail="tenant_id required")
        tenant_id = body.tenant_id
    else:
        tenant_id = auth["tenant_id"]
        if body.tenant_id is not None and body.tenant_id != tenant_id:
            raise HTTPException(status_code=404, detail="not_found")
    if mcp_policy.is_blacklisted(body.operation):
        # DENY tier: blacklisted operations (delete account, cancel
        # subscription, payment, password change, credential export...)
        # are never approvable, so no approval row is created for them.
        raise HTTPException(status_code=403, detail="operation_blacklisted")
    normalized_operation = mcp_policy.normalize_operation(body.operation)
    if normalized_operation.startswith(("mcp.", "rest.")):
        # Policy CONFIRM approvals are created by the gate itself with
        # the true payload-bound target and human-readable reason; a
        # hand-made row could pose with a misleading reason. The check
        # is on the normalized name, so MCP.send_task / " mcp.send_task"
        # / fullwidth spellings cannot pose either.
        raise HTTPException(
            status_code=400,
            detail=f"operation {body.operation} is reserved")
    if normalized_operation in {
            mcp_policy.normalize_operation(op)
            for op in approvals_service.RESERVED_OPERATIONS}:
        # P0 action cards create their own approval with the card; a
        # hand-made one could otherwise pose as a card confirmation.
        raise HTTPException(status_code=400, detail=f"operation {body.operation} is reserved")
    if auth.get("auth_kind") == "operator":
        requested_by = "operator"
    else:
        requested_by = auth.get("agent_id") or auth["tenant_id"]
    approval = approvals_service.request_approval(
        tenant_id, body.operation, body.target, requested_by, reason=body.reason
    )
    audit.record(
        tenant_id,
        "approval.request",
        approval["approval_id"],
        {
            "tenant_id": tenant_id,
            "operation": body.operation,
            "target": body.target,
            "principal": audit.principal(auth),
        },
    )
    return approval


@router.get("/approvals")
def list_approvals(status: str = None, limit: int = None, offset: int = 0,
                   auth=Depends(require_api_key)):
    if limit is not None:
        limit = max(1, min(limit, 500))
    return approvals_service.list_approvals(
        tenant_id=auth["tenant_id"], status=status, limit=limit,
        offset=max(0, offset))


@router.get("/approvals/counts")
def approval_counts_route(auth=Depends(require_api_key)):
    return approvals_service.approval_counts(tenant_id=auth["tenant_id"])


@router.get("/approvals/{approval_id}")
def get_approval_route(approval_id: str, auth=Depends(require_api_key)):
    row = approvals_service.get_approval(approval_id, tenant_id=auth["tenant_id"])
    if row is None:
        raise HTTPException(status_code=404, detail="not_found")
    return row


def _decide_approval_route(approval_id: str, body: ApprovalDecisionBody,
                           auth, granted: bool):
    row = approvals_service.get_approval(approval_id)
    if row is None:
        raise HTTPException(status_code=404, detail="not_found")
    if granted and mcp_policy.is_blacklisted(row.get("operation")):
        # DENY tier re-checked at decide time (also in the service):
        # a pre-existing pending row for a blacklisted operation can
        # never be granted.
        raise HTTPException(status_code=403, detail="operation_blacklisted")
    # Only a human authority decides: operator or the owning tenant's key.
    # Agent keys can request but never approve their own request.
    # One bounded exception (workflow-spec §3): the reviewer agent the
    # workflow engine named on a pending workflow.step.review approval may
    # decide that approval. The step's executor, any other agent, and every
    # other approval stay 403.
    if approvals_service.is_action_card(row) and auth.get("auth_kind") != "tenant":
        # P0 action cards (R-01 class actions) are confirmed by the user
        # only: the owning tenant's own key, never an agent key and never
        # the cross-tenant operator key.
        if auth.get("auth_kind") == "operator":
            raise HTTPException(status_code=403, detail="action cards are decided by the tenant's user only")
        raise HTTPException(status_code=403, detail="tenant admin credential required")
    if auth.get("auth_kind") == "operator":
        decided_by = "operator"
    elif auth.get("auth_kind") == "agent":
        if not workflow_service.is_designated_reviewer(row, auth):
            raise HTTPException(status_code=403, detail="tenant admin credential required")
        decided_by = auth["agent_id"]
    elif auth["tenant_id"] != row["tenant_id"]:
        raise HTTPException(status_code=404, detail="not_found")
    else:
        decided_by = auth["tenant_id"]
    try:
        updated = approvals_service.decide_approval(
            row["tenant_id"], approval_id, granted, decided_by, reason=body.reason
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    detail = {
        "tenant_id": row["tenant_id"],
        "operation": row["operation"],
        "target": row["target"],
        "principal": audit.principal(auth),
    }
    if row["operation"] == workflow_service.OP_REVIEW:
        # Who decided the review, and whom the engine had designated.
        detail["decided_by"] = decided_by
        detail["reviewer_agent_id"] = row.get("reviewer_agent_id")
        detail["reason"] = body.reason
    audit.record(
        row["tenant_id"],
        "approval.grant" if granted else "approval.deny",
        approval_id,
        detail,
    )
    # Workflow v0.1: a decision on an approval the workflow engine
    # requested (paid / over-budget step, or a step review) resumes or
    # stops its run.
    _advance_workflow_approval(updated)
    # P0 fleet: a decision on an action card's approval confirms or
    # rejects the card on the board (Board.decide_action as the user).
    _advance_fleet_action_card(updated, body.reason)
    return updated


@router.post("/approvals/approve-all-routine")
def approve_all_routine_approvals(auth=Depends(require_task_auth)):
    """One-click approve of routine pending approvals (decision
    inbox, docs/decision-inbox-one-click-approval.md). Tenant key
    only -- never an agent, never the operator. One request grants
    the whole routine backlog in one transaction (the client loop
    it replaces crawled at 38/392 through the tunnel); action
    cards, budget, workflow and blacklist rows stay pending for
    individual review. Per-row approval.decided events are emitted
    in the same transaction; one summary audit entry binds the
    granted id set by hash."""
    if auth.get("auth_kind") != "tenant":
        raise HTTPException(status_code=403, detail="tenant_key_required")
    tenant_id = auth["tenant_id"]
    result = approvals_service.approve_all_routine(tenant_id, tenant_id)
    rows = result["rows"]
    if rows:
        import hashlib
        from collections import Counter
        ids = sorted(r["approval_id"] for r in rows)
        audit.record(
            tenant_id,
            "approval.grant_all_routine",
            tenant_id,
            {
                "tenant_id": tenant_id,
                "approved": len(rows),
                "operations": dict(Counter(r["operation"] for r in rows)),
                "approval_ids_sha256": hashlib.sha256(
                    "\n".join(ids).encode()).hexdigest(),
                # Full id set when it fits a sane audit entry; larger
                # batches reconstruct from per-row approval.decided
                # events, bound by the hash above.
                "approval_ids": ids if len(ids) <= 1000 else [],
                "approval_ids_truncated": len(ids) > 1000,
                "remaining_pending": result["remaining_pending"],
                "principal": audit.principal(auth),
            },
        )
    return {"approved": result["approved"],
            "remaining_pending": result["remaining_pending"]}


@router.post("/approvals/{approval_id}/approve")
def approve_approval(
    approval_id: str, body: ApprovalDecisionBody, auth=Depends(require_task_auth)
):
    return _decide_approval_route(approval_id, body, auth, True)


@router.post("/approvals/{approval_id}/deny")
def deny_approval(
    approval_id: str, body: ApprovalDecisionBody, auth=Depends(require_task_auth)
):
    return _decide_approval_route(approval_id, body, auth, False)


@router.post("/approvals/{approval_id}/always-allow")
def always_allow_approval(approval_id: str,
                          auth=Depends(require_task_auth)):
    """Create a standing grant from this approval's requester+operation
    and approve the approval itself. Tenant key only: the user
    pre-authorizes future effects, never an agent, never the operator."""
    if auth.get("auth_kind") != "tenant":
        raise HTTPException(status_code=403, detail="tenant_key_required")
    tenant_id = auth["tenant_id"]
    row = approvals_service.get_approval(approval_id, tenant_id=tenant_id)
    if row is None:
        raise HTTPException(status_code=404, detail="not_found")
    if row["status"] != "pending":
        # M1: a denied/granted row must not mint a standing grant.
        raise HTTPException(status_code=409, detail="approval_not_pending")
    try:
        grant = approvals_service.create_standing_grant(
            tenant_id, row["requested_by"], row["operation"],
            created_by=tenant_id)
    except ValueError:
        raise HTTPException(
            status_code=400, detail="operation_not_always_allow_eligible")
    audit.record(tenant_id, "approvals.standing_grant_created",
                 row["operation"], {
                     "approval_id": approval_id,
                     "grant_id": grant["grant_id"],
                     "requested_by": row["requested_by"],
                 })
    try:
        updated = approvals_service.decide_approval(
            tenant_id, approval_id, True, decided_by=tenant_id,
            reason="always-allow")
    except ValueError:
        # M3: decide race (row decided between check and decide): the
        # grant is live and valid; return it with the current row
        # instead of a 500.
        updated = approvals_service.get_approval(
            approval_id, tenant_id=tenant_id) or row
        return {"approval": updated, "grant": grant}
    # M2: canonical approval.grant audit, same shape as the decide
    # route, so always-allow grants are indistinguishable in audit.
    audit.record(tenant_id, "approval.grant", approval_id, {
        "tenant_id": tenant_id,
        "operation": row["operation"],
        "target": row["target"],
        "principal": audit.principal(auth),
        "via": "always-allow",
        "grant_id": grant["grant_id"],
    })
    return {"approval": updated, "grant": grant}


# --- Workflow v0.1 (workflow-spec-v0.1) ---


def _advance_workflow(task):
    """Never turns a task status request into an error: a failure here is
    logged, and the run can be re-driven with POST
    /workflow-runs/{id}/reconcile (idempotent)."""
    try:
        workflow_service.on_task_changed(task)
    except Exception:
        logger.exception("workflow advance failed for task %s", task.get("task_id"))


def _advance_fleet_action_card(approval, reason):
    """Never turns an approval decision into an error: a failure is logged
    and the card is reconciled on the next fleet sweep (the decided
    approval is the durable record)."""
    try:
        if approvals_service.is_action_card(approval):
            fleet_service.on_approval_decided(dict(approval, decision_reason=reason))
    except Exception:
        logger.exception("fleet action card update failed for approval %s",
                         approval.get("approval_id"))


def _advance_workflow_approval(approval):
    try:
        workflow_service.on_approval_decided(approval)
    except Exception:
        logger.exception(
            "workflow advance failed for approval %s", approval.get("approval_id")
        )


# --- Group chat v0.1 (docs/group-chat-spec-v0.1.md) ---
#
# Create / list / get / messages / timeline take either key
# (require_api_key): an agent key acts as that member -- it creates chats
# it joins, sees only chats it belongs to, and posts as itself (never
# dispatched to itself). Rename / pin / members / delete / files /
# handoffs stay tenant-key only (require_tenant_auth: agent keys 403).
# The operator key is refused on all of them, like on every non-task
# route. Another tenant's chat id, and a chat an agent is not a member
# of, are 404, never 403. Validation and state errors map as:
# ValueError -> 400, GroupChatNotFound -> 404, GroupChatConflict -> 409,

GROUP_KEY_PATTERN = r"^[A-Za-z0-9._:-]{1,128}$"
