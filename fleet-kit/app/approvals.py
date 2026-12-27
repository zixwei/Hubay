"""Module - Human approval for high-risk operations (Stage 1, item 15).

Approvals are tenant-scoped, single-use, and human-decided: an agent (or a
tenant) may request an approval, but only a tenant admin or the operator
may grant or deny it. The single, bounded exception is the workflow review
approval (workflow.step.review, spec §3): the engine names one reviewer
agent on it (reviewer_agent_id), and that agent, never the step's executor
or any other agent, may also decide it (workflows.is_designated_reviewer).
A granted approval authorizes exactly one execution
of the named operation; the operation's route consumes it. Without a
granted, unused approval the operation does not execute.
"""
import uuid
from datetime import datetime, timedelta, timezone

from app.messaging import now_iso
from app import mcp_policy
from app import storage as db


PENDING_TTL = timedelta(days=7)


def request_approval(tenant_id, operation, target, requested_by, reason="",
                     reviewer_agent_id=None, expires_at=None,
                     quorum_required=1):
    """reviewer_agent_id is set only by the workflow engine (never from a
    request body): the one agent allowed to decide a workflow review."""
    approval_id = uuid.uuid4().hex
    created_at = now_iso()
    # F6r: reason excerpts caller text; a lone surrogate in it must
    # degrade, not crash the sqlite insert into HTTP 500.
    db.insert_approval(
        approval_id,
        tenant_id,
        mcp_policy.clean_surrogates(operation),
        mcp_policy.clean_surrogates(target),
        mcp_policy.clean_surrogates(requested_by),
        mcp_policy.clean_surrogates(reason),
        "pending",
        created_at,
        reviewer_agent_id=reviewer_agent_id,
    )
    # Audit S3 item 9/11: pending rows carry an expiry (default 7d)
    # and a quorum; both are plain fields the UI counts down / votes on.
    if expires_at is None:
        expires_at = (datetime.now(timezone.utc) + PENDING_TTL).isoformat()
    extra = {"expires_at": expires_at}
    if quorum_required and int(quorum_required) > 1:
        extra["quorum_required"] = int(quorum_required)
    db.update_approval_fields(approval_id, tenant_id, created_at, extra)
    return get_approval(approval_id)


def get_approval(approval_id, tenant_id=None):
    return db.get_approval(approval_id, tenant_id=tenant_id)


def list_approvals(tenant_id=None, status=None, limit=None, offset=0):
    return db.list_approvals(tenant_id=tenant_id, status=status,
                             limit=limit, offset=offset)


def approval_counts(tenant_id):
    return db.approval_counts(tenant_id)


def decide_approval(tenant_id, approval_id, granted, decided_by, reason=""):
    row = db.get_approval(approval_id, tenant_id=tenant_id)
    if row is None:
        raise ValueError("not found")
    if granted and mcp_policy.is_blacklisted(row.get("operation")):
        # DENY tier re-checked at decide time: a pre-existing or
        # internally created pending row for a blacklisted operation
        # (password_reset, export_credentials, charge, ...) can never
        # be granted, so no approval row can authorize one.
        raise ValueError("operation_blacklisted")
    if row["status"] not in ("pending", "needs_info"):
        raise ValueError(
            f"cannot move approval {approval_id} from {row['status']}"
        )
    if int(row.get("quorum_required") or 1) > 1:
        # Quorum rows decide by votes only (vote_approval); a single
        # approve/deny click must not bypass the count.
        raise ValueError("quorum_required")
    status = "granted" if granted else "denied"
    db.set_approval_decision(
        approval_id,
        status,
        mcp_policy.clean_surrogates(decided_by),
        now_iso(),
        mcp_policy.clean_surrogates(reason),
        tenant_id=tenant_id,
    )
    return get_approval(approval_id, tenant_id=tenant_id)


def consume_approval(approval_id):
    return db.consume_approval(approval_id)


def unconsume_approval(approval_id):
    """Refund a consumed grant after a proven no-effect duplicate
    (policy_gate.refund_no_effect_confirm). Handler failures never
    refund: the grant stays spent."""
    return db.unconsume_approval(approval_id)


# --- Standing "always allow" grants ---
#
# A tenant admin may pre-authorize a specific requester for a specific
# routine CONFIRM operation, so repeated calls stop requiring a human
# click per effect. Eligibility is deliberately narrow: only the
# messaging/status operations, never action cards, budget changes,
# workflow steps, or anything on the DENY blacklist (spend/delete).

ALWAYS_ALLOW_OPERATIONS = frozenset({
    "rest.send_task",
    "rest.send_message",
    "rest.group_send",
    "rest.post_blackboard",
    "rest.update_task_status",
    "mcp.send_task",
    "mcp.send_message",
    "mcp.group_send",
    "mcp.post_blackboard",
    "mcp.update_task_status",
})


def always_allow_eligible(operation) -> bool:
    """True when an operation may carry a standing grant: a normalized
    always-allow operation that is not on the DENY blacklist."""
    normalized = mcp_policy.normalize_operation(operation)
    return (normalized in ALWAYS_ALLOW_OPERATIONS
            and not mcp_policy.is_blacklisted(normalized))


def create_standing_grant(tenant_id, requested_by, operation, created_by,
                          expires_at=None, target_scope="", max_uses=None,
                          paused=False):
    if not always_allow_eligible(operation):
        raise ValueError("operation_not_always_allow_eligible")
    if not isinstance(requested_by, str) or not requested_by.strip():
        # Malformed requester fails closed with ValueError, never a
        # NOT NULL crash at the storage layer (M4/M8).
        raise ValueError("requested_by_required")
    grant = db.insert_approval_grant(
        uuid.uuid4().hex,
        tenant_id,
        mcp_policy.clean_surrogates(requested_by),
        mcp_policy.normalize_operation(operation),
        mcp_policy.clean_surrogates(created_by),
        now_iso(),
    )
    extra = {}
    if expires_at is not None:
        extra["expires_at"] = expires_at
    if target_scope:
        extra["target_scope"] = mcp_policy.clean_surrogates(target_scope)
    if max_uses is not None:
        extra["max_uses"] = int(max_uses)
    if paused:
        extra["paused"] = 1
    if extra:
        grant = db.update_approval_grant(
            grant["grant_id"], tenant_id, now_iso(), extra) or grant
    return grant


def update_standing_grant(tenant_id, grant_id, **fields):
    """Edit expiry/scope/max-uses/paused (item 4). Unknown fields and
    ineligible operations fail closed."""
    extra = {}
    for key in ("expires_at", "target_scope", "max_uses", "paused"):
        if key in fields:
            extra[key] = fields[key]
    if "paused" in extra:
        extra["paused"] = 1 if extra["paused"] else 0
    if "max_uses" in extra and extra["max_uses"] is not None:
        extra["max_uses"] = int(extra["max_uses"])
        if extra["max_uses"] < 0:
            raise ValueError("max_uses_negative")
    if not extra:
        raise ValueError("nothing_to_update")
    return db.update_approval_grant(grant_id, tenant_id, now_iso(), extra)


def list_standing_grants(tenant_id):
    return db.list_approval_grants(tenant_id)


def revoke_standing_grant(tenant_id, grant_id) -> bool:
    return db.delete_approval_grant(grant_id, tenant_id)


def _scope_matches(scope, target):
    """target_scope: '' = any target; 'prefix*' = prefix; else exact."""
    if not scope:
        return True
    if target is None:
        # Caller could not name the target (policy_gate today): a
        # scoped grant must not silently widen to any target.
        return False
    if scope.endswith("*"):
        return str(target).startswith(scope[:-1])
    return str(target) == scope


def standing_grant_for(tenant_id, requested_by, operation, target=None,
                       consume_use=True):
    """The standing grant matching this exact requester+operation, or
    None. Ineligible operations never match, even if a row exists.
    Paused/expired/exhausted grants never match; a match spends one
    use atomically (max_uses), so the cap holds under concurrency."""
    if not always_allow_eligible(operation):
        return None
    if not isinstance(requested_by, str) or not requested_by:
        return None
    # M8: clean symmetrically with create (which stores cleaned), so a
    # surrogate-bearing requester matches its own grant instead of
    # silently never matching.
    grant = db.get_approval_grant(
        tenant_id, mcp_policy.clean_surrogates(requested_by),
        mcp_policy.normalize_operation(operation))
    if grant is None:
        return None
    if not _scope_matches(grant.get("target_scope") or "", target):
        return None
    if consume_use:
        if not db.consume_standing_grant_use(
                grant["grant_id"], tenant_id, now_iso()):
            return None
        grant = db.get_approval_grant_by_id(grant["grant_id"], tenant_id)
    elif grant.get("paused"):
        return None
    return grant


# --- P0 action cards (octopus.fleet) ride on this approval flow ---
#
# An action card is an approval with operation fleet.action_card, target =
# the card id, requested_by = the proposing agent. It is written in the
# same transaction as the board write that created the card and linked in
# fleet_action_approvals, so a hand-made approval with that operation can
# never confirm a card. It is decided through the normal
# POST /approvals/{id}/approve|deny routes, by the tenant's own key only
# (the user; never an agent, never the operator), and consumed exactly
# once by POST /fleet/action-cards/{card_id}/execute.

ACTION_CARD_OPERATION = "fleet.action_card"
RESERVED_OPERATIONS = frozenset({ACTION_CARD_OPERATION})


def is_action_card(row) -> bool:
    return bool(row) and row.get("operation") == ACTION_CARD_OPERATION


def action_card_reason(card) -> str:
    """Plain-language request line shown on the approvals page."""
    parts = [f"[{card.kind.value}] {card.action}"]
    if card.impact:
        parts.append(f"impact: {card.impact}")
    if card.if_not_done:
        parts.append(f"if not done: {card.if_not_done}")
    if card.rollback:
        parts.append(f"rollback: {card.rollback}")
    parts.append(f"attempt: {card.attempt_id}")
    return " | ".join(parts)


def request_action_card_approval_in_txn(conn, tenant_id, card):
    """Create the card's approval and its link on an open connection
    (no commit; the caller's board write owns the transaction)."""
    approval_id = uuid.uuid4().hex
    created_at = now_iso()
    db.insert_approval_in_txn(
        conn, approval_id, tenant_id, ACTION_CARD_OPERATION, card.id,
        card.proposed_by, action_card_reason(card), "pending", created_at,
    )
    db.insert_fleet_action_approval(conn, approval_id, tenant_id, card.id, created_at)
    return approval_id


def approval_for_card(tenant_id, card_id):
    link = db.get_fleet_action_approval_by_card(tenant_id, card_id)
    if link is None:
        return None
    return db.get_approval(link["approval_id"], tenant_id=tenant_id)


def card_for_approval(row):
    """The card id a decided approval confirms, or None when the approval
    is not a linked action card of its own tenant."""
    if not is_action_card(row):
        return None
    link = db.get_fleet_action_approval(row["approval_id"])
    if link is None or link["tenant_id"] != row["tenant_id"]:
        return None
    return link["card_id"]


# --- Internal-messaging backlog void ---
# Owner decision 2026-12-19: internal agent communication never needs
# human approval. Approvals requested before that exemption landed
# (rest.send_message / rest.group_send urgent variants) are stale:
# the message already landed at normal level, so granting now would
# authorize nothing useful and denying one by one is pure toil
# (2647 pending rows on 2026-12-20). Void them in bulk at startup;
# only these internal messaging operations, only while pending.
INTERNAL_MESSAGING_OPERATIONS = frozenset({
    "rest.send_message", "mcp.send_message",
    "rest.group_send", "mcp.group_send",
    "rest.send_task", "mcp.send_task",
})


def approve_all_routine(tenant_id, decided_by):
    """One-click approve: grant every pending routine approval of
    this tenant in one transaction (docs/decision-inbox-one-click-
    approval.md). Only ALWAYS_ALLOW_OPERATIONS exact spellings;
    action cards, budget, workflow, blacklist and spelling variants
    stay pending for individual review. Returns the granted rows
    plus the pending count left behind (all of it individual)."""
    ops = sorted(
        op for op in ALWAYS_ALLOW_OPERATIONS
        if not mcp_policy.is_blacklisted(op))
    rows = db.bulk_grant_pending_approvals(
        tenant_id, ops, decided_by, now_iso())
    remaining = approval_counts(tenant_id).get("pending", 0)
    return {"approved": len(rows), "rows": rows,
            "remaining_pending": remaining}


def void_pending_internal_messaging() -> int:
    """Deny every still-pending internal-messaging approval; returns
    the number voided. Idempotent: a second run voids zero."""
    return db.void_pending_approvals(
        sorted(INTERNAL_MESSAGING_OPERATIONS),
        decided_by="system:internal-messaging-void",
        decided_at=now_iso(),
    )


# --- Audit S3 perms lifecycle (items 1/2/3/8/9/10/11/12) -------------

STATUSES = ("pending", "needs_info", "granted", "denied", "revoked",
            "withdrawn", "expired")


def _parse_iso(value):
    try:
        dt = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def remaining_seconds(row, now=None):
    """Seconds left: pending/needs_info count to expires_at, granted
    counts to decided_at+APPROVAL_TTL; None when not applicable."""
    now = now or datetime.now(timezone.utc)
    status = (row or {}).get("status")
    if status in ("pending", "needs_info"):
        exp = _parse_iso(row.get("expires_at"))
        return None if exp is None else int((exp - now).total_seconds())
    if status == "granted" and not row.get("used"):
        decided = _parse_iso(row.get("decided_at"))
        if decided is None:
            return None
        return int((decided + mcp_policy.APPROVAL_TTL - now).total_seconds())
    return None


def enrich(row, now=None):
    if row is None:
        return None
    out = dict(row)
    out["remaining_seconds"] = remaining_seconds(row, now=now)
    out["request_reason"] = row.get("reason", "")
    out["decision_reason"] = row.get("decision_reason", "") or ""
    return out


def expire_stale(tenant_id):
    return db.expire_pending_approvals(tenant_id, now_iso())


def revoke_granted(tenant_id, approval_id, revoked_by, reason=""):
    """Item 1: revoke a granted-but-unused approval. A used grant is
    spent history and cannot be revoked (409 at the route)."""
    row = db.get_approval(approval_id, tenant_id=tenant_id)
    if row is None:
        raise ValueError("not found")
    if row["status"] != "granted":
        raise ValueError(f"cannot revoke approval in {row['status']}")
    if row.get("used"):
        raise ValueError("already_used")
    updated = db.transition_approval_status(
        approval_id, tenant_id, ("granted",), "revoked", now_iso(),
        {"decision_reason": mcp_policy.clean_surrogates(reason),
         "decided_by": mcp_policy.clean_surrogates(revoked_by),
         "decided_at": now_iso()})
    if updated is None:
        raise ValueError("already_used")
    return enrich(updated)


def withdraw_approval(tenant_id, approval_id, withdrawn_by, reason=""):
    """Item 2: requester (or tenant) withdraws a live request."""
    row = db.get_approval(approval_id, tenant_id=tenant_id)
    if row is None:
        raise ValueError("not found")
    updated = db.transition_approval_status(
        approval_id, tenant_id, ("pending", "needs_info"), "withdrawn",
        now_iso(),
        {"decision_reason": mcp_policy.clean_surrogates(reason),
         "decided_by": mcp_policy.clean_surrogates(withdrawn_by),
         "decided_at": now_iso()})
    if updated is None:
        raise ValueError(f"cannot withdraw approval in {row['status']}")
    return enrich(updated)


def reassign_approval(tenant_id, approval_id, assigned_to):
    """Item 2: hand a live approval to another decider/agent."""
    row = db.get_approval(approval_id, tenant_id=tenant_id)
    if row is None:
        raise ValueError("not found")
    if row["status"] not in ("pending", "needs_info"):
        raise ValueError(f"cannot reassign approval in {row['status']}")
    if not isinstance(assigned_to, str) or not assigned_to.strip():
        raise ValueError("assigned_to_required")
    updated = db.update_approval_fields(
        approval_id, tenant_id, now_iso(),
        {"assigned_to": mcp_policy.clean_surrogates(assigned_to.strip())})
    return enrich(updated)


def batch_decide(tenant_id, approval_ids, granted, decided_by, reason=""):
    """Item 3: decide many pending rows; per-item outcome, never a
    silent partial. Action cards and quorum rows stay individual."""
    results = []
    for approval_id in list(approval_ids or [])[:100]:
        row = db.get_approval(str(approval_id), tenant_id=tenant_id)
        if row is None:
            results.append({"approval_id": approval_id, "ok": False,
                            "error": "not_found"})
            continue
        if is_action_card(row):
            results.append({"approval_id": approval_id, "ok": False,
                            "error": "action_card_individual"})
            continue
        if int(row.get("quorum_required") or 1) > 1:
            results.append({"approval_id": approval_id, "ok": False,
                            "error": "quorum_required"})
            continue
        try:
            updated = decide_approval(
                tenant_id, approval_id, granted, decided_by, reason=reason)
            results.append({"approval_id": approval_id, "ok": True,
                            "status": updated["status"]})
        except ValueError as exc:
            results.append({"approval_id": approval_id, "ok": False,
                            "error": str(exc)})
    return {"results": results,
            "decided": sum(1 for r in results if r["ok"]),
            "failed": sum(1 for r in results if not r["ok"])}


def search(tenant_id, **kw):
    expire_stale(tenant_id)
    return [enrich(r) for r in db.search_approvals(tenant_id, **kw)]


def remind(tenant_id, approval_id):
    """Item 9: nudge a pending approval; records count + last time."""
    expire_stale(tenant_id)
    row = db.get_approval(approval_id, tenant_id=tenant_id)
    if row is None:
        raise ValueError("not found")
    if row["status"] not in ("pending", "needs_info"):
        raise ValueError(f"cannot remind approval in {row['status']}")
    updated = db.update_approval_fields(
        approval_id, tenant_id, now_iso(),
        {"last_reminded_at": now_iso(),
         "reminder_count": int(row.get("reminder_count") or 0) + 1})
    return enrich(updated)


def add_comment(tenant_id, approval_id, author, body, kind="comment"):
    row = db.get_approval(approval_id, tenant_id=tenant_id)
    if row is None:
        raise ValueError("not found")
    if not isinstance(body, str) or not body.strip():
        raise ValueError("body_required")
    return db.insert_approval_comment(
        uuid.uuid4().hex, approval_id, tenant_id,
        mcp_policy.clean_surrogates(author), kind,
        mcp_policy.clean_surrogates(body.strip()), now_iso())


def request_info(tenant_id, approval_id, author, body):
    """Item 10: needs_info -- park the request with a question."""
    comment = add_comment(tenant_id, approval_id, author, body,
                          kind="needs_info")
    updated = db.transition_approval_status(
        approval_id, tenant_id, ("pending",), "needs_info", now_iso())
    if updated is None:
        row = db.get_approval(approval_id, tenant_id=tenant_id)
        raise ValueError(f"cannot request info in {row['status']}")
    return {"approval": enrich(updated), "comment": comment}


def respond_info(tenant_id, approval_id, author, body):
    """Item 10: answer a needs_info question -> back to pending."""
    comment = add_comment(tenant_id, approval_id, author, body,
                          kind="response")
    updated = db.transition_approval_status(
        approval_id, tenant_id, ("needs_info",), "pending", now_iso())
    if updated is None:
        row = db.get_approval(approval_id, tenant_id=tenant_id)
        raise ValueError(f"cannot respond in {row['status']}")
    return {"approval": enrich(updated), "comment": comment}


def set_quorum(tenant_id, approval_id, quorum_required):
    row = db.get_approval(approval_id, tenant_id=tenant_id)
    if row is None:
        raise ValueError("not found")
    if row["status"] not in ("pending", "needs_info"):
        raise ValueError(f"cannot set quorum in {row['status']}")
    quorum = int(quorum_required)
    if quorum < 1 or quorum > 10:
        raise ValueError("quorum_out_of_range")
    return enrich(db.update_approval_fields(
        approval_id, tenant_id, now_iso(), {"quorum_required": quorum}))


def active_delegate_for(tenant_id, delegate_agent_id, now=None):
    """Delegator whose live delegation covers this agent, or None."""
    now = now or datetime.now(timezone.utc)
    for d in db.list_approval_delegates(tenant_id):
        if d["delegate_agent_id"] != delegate_agent_id:
            continue
        exp = _parse_iso(d.get("expires_at"))
        if exp is None or exp > now:
            return d["delegator"]
    return None


def vote_approval(tenant_id, approval_id, voter, granted, reason="",
                  via_delegate=""):
    """Item 11: one vote toward quorum. Grant votes reaching quorum
    grant; deny votes reaching quorum deny. Re-voting replaces the
    voter's own vote. Blacklisted ops can never collect a grant."""
    row = db.get_approval(approval_id, tenant_id=tenant_id)
    if row is None:
        raise ValueError("not found")
    if row["status"] not in ("pending", "needs_info"):
        raise ValueError(f"cannot vote in {row['status']}")
    if granted and mcp_policy.is_blacklisted(row.get("operation")):
        raise ValueError("operation_blacklisted")
    votes = db.upsert_approval_vote(
        approval_id, tenant_id, mcp_policy.clean_surrogates(voter),
        "granted" if granted else "denied",
        mcp_policy.clean_surrogates(reason),
        mcp_policy.clean_surrogates(via_delegate), now_iso())
    quorum = int(row.get("quorum_required") or 1)
    grants = sum(1 for v in votes if v["decision"] == "granted")
    denies = sum(1 for v in votes if v["decision"] == "denied")
    final = None
    if grants >= quorum:
        final = "granted"
    elif denies >= quorum:
        final = "denied"
    if final:
        db.set_approval_decision(
            approval_id, final, voter, now_iso(),
            mcp_policy.clean_surrogates(reason), tenant_id=tenant_id)
    return {"approval": enrich(db.get_approval(approval_id,
                                               tenant_id=tenant_id)),
            "votes": votes, "quorum_required": quorum,
            "grant_votes": grants, "deny_votes": denies,
            "decided": final}


def resolve_target(tenant_id, row):
    """Item 12: what the target points at, for jump/copy in the UI."""
    target = (row or {}).get("target") or ""
    card_id = card_for_approval(row) if row else None
    if card_id:
        return {"kind": "action_card", "id": card_id, "target": target,
                "copy_text": card_id, "jump": f"fleet/action-cards/{card_id}"}
    if target and db.get_task(target) is not None:
        task = db.get_task(target)
        if task.get("tenant_id") == tenant_id:
            return {"kind": "task", "id": target, "target": target,
                    "copy_text": target, "jump": f"tasks/{target}"}
    if target and db.get_agent(target, tenant_id=tenant_id) is not None:
        return {"kind": "agent", "id": target, "target": target,
                "copy_text": target, "jump": f"agents/{target}"}
    if ":" in target:
        prefix, _, digest = target.partition(":")
        if len(digest) >= 32:
            return {"kind": "payload_hash", "id": digest, "target": target,
                    "copy_text": target, "jump": None,
                    "prefix": prefix}
    return {"kind": "unknown", "id": target, "target": target,
            "copy_text": target, "jump": None}


def approval_detail(tenant_id, approval_id):
    """Item 12: enriched row + timeline + resolved target."""
    expire_stale(tenant_id)
    row = db.get_approval(approval_id, tenant_id=tenant_id)
    if row is None:
        return None
    comments = db.list_approval_comments(approval_id, tenant_id)
    votes = db.list_approval_votes(approval_id, tenant_id)
    timeline = [{"at": row.get("created_at"), "kind": "requested",
                 "actor": row.get("requested_by", ""),
                 "body": row.get("reason", "")}]
    if row.get("last_reminded_at"):
        timeline.append({"at": row["last_reminded_at"], "kind": "reminded",
                         "actor": "", "body": str(row.get("reminder_count") or 0)})
    for c in comments:
        timeline.append({"at": c["created_at"], "kind": c["kind"],
                         "actor": c["author"], "body": c["body"]})
    for v in votes:
        timeline.append({"at": v["created_at"], "kind": f"vote:{v['decision']}",
                         "actor": v["voter"], "body": v["reason"]})
    if row.get("decided_at"):
        timeline.append({"at": row["decided_at"],
                         "kind": f"status:{row['status']}",
                         "actor": row.get("decided_by", ""),
                         "body": row.get("decision_reason", "") or ""})
    timeline.sort(key=lambda e: str(e.get("at") or ""))
    return {"approval": enrich(row), "comments": comments,
            "votes": votes, "timeline": timeline,
            "target": resolve_target(tenant_id, row)}
