"""Fleet coordination routes (main.py split, move-only).

Moved verbatim from app/main.py: the P0 fleet segment (31
/fleet routes: board, named-acks, presence, tasks claim/
category/reviewer, stocktake-categories, heartbeat, attempts
release/deliver/snapshot/failure/fail, review/complete/amend/
merge-gate/handoff/transition/return-expired, questions,
action-cards, wakes, sweep) plus Fleet*In models,
FLEET_ID_PATTERN/ATTEMPT_ID_PATTERN and
_fleet_call/_fleet_audit/_require_fleet_agent/_named_call
helpers (main.py re-exports the models, patterns and helpers).
The three /fleet/tasks/{id}/ledger|timeline|audit-page read
aliases stay in main.py with the tasks segment they share
helpers with. The two main.py helpers this segment called,
_assert_member_can_accept and _resolve_wake_level, were
extracted verbatim to app/dispatch_gates.py (shared, main.py
re-exports them); no behavior change. Services are imported
under the same aliases main.py uses, so the existing
monkeypatch surface keeps affecting these routes.
See docs/code-map.md.
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app import dispatch_auto
from app import fleet as fleet_service
from app import mcp_policy
from app import observability as audit
from app import orchestration
from app import storage as db
from app import wake_notify
from app.dispatch_gates import _assert_member_can_accept, _resolve_wake_level
from app.identity import require_api_key, require_tenant_auth
from app.messaging import loads_stored_json
from app.observability import metrics as metrics_service
from app.rest_burn import _rest_burn
from octopus.fleet import FleetError

router = APIRouter()


# --- P0 fleet coordination (octopus.fleet, wired in app/fleet.py) ---
#
# Who may call what (least privilege, same split as the task routes):
# - agent key: acts as itself (its agent_id is its P0 role) on claim,
#   heartbeat, release, deliver, snapshot, failure, Q, action cards, and
#   may review / resolve only what names it;
# - tenant/admin key: acts as the user -- adds tasks, reviews as the user,
#   answers Qs addressed to the user (or the lead when no lead agent is
#   configured), and is the only key that can confirm an action card (via
#   POST /approvals/{id}/approve|deny);
# - operator key: none of these (401 from require_api_key, as elsewhere).
# P0 rule violations are 409 (the request was well-formed, the board's
# state refuses it); unknown ids 404; a lost compare-and-set beyond the
# retries 409.

def _fleet_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except fleet_service.FleetNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except fleet_service.FleetForbidden as e:
        raise HTTPException(status_code=403, detail=str(e))
    except fleet_service.FleetConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except FleetError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


def _fleet_audit(auth, action, target, detail=None):
    d = {"principal": audit.principal(auth)}
    d.update(detail or {})
    # #yahj8m impl C: correlation chain into the audit detail and
    # the log context. The attempt identity (task#attempt) is the
    # correlation id; take it from the target or an attempt_id in
    # the detail, validated -- never a free-form caller string.
    correlation_id = metrics_service.validate_correlation_id(
        target if isinstance(target, str) else None)
    if correlation_id is None:
        correlation_id = metrics_service.validate_correlation_id(
            d.get("attempt_id"))
    if correlation_id is not None:
        d.setdefault("correlation_id", correlation_id)
        metrics_service.bind_correlation_id(correlation_id)
    audit.record(auth["tenant_id"], action, target, d)


def _require_fleet_agent(auth):
    if auth.get("agent_id") is None:
        raise HTTPException(status_code=401, detail="agent credential required")


FLEET_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
ATTEMPT_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}#[0-9]{1,6}$"


class FleetInstructionIn(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    kind: str = Field(default="original", pattern=r"^(original|relay)$")
    source: str = Field(default="user", max_length=128)


class FleetCriterionIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    check: str = Field(min_length=1, max_length=2000)


class FleetNonGoalIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    judge: str = Field(min_length=1, max_length=2000)


class FleetTaskIn(dispatch_auto.DispatchFields, BaseModel):
    task_id: str = Field(pattern=FLEET_ID_PATTERN)
    title: str = Field(min_length=1, max_length=500)
    depends_on: list[str] = []
    hub_task_id: str | None = None
    reviewer: str | None = Field(default=None, max_length=128)
    assignee: str | None = Field(default=None, max_length=128)
    acceptance: str = Field(default="", max_length=2000)
    # None (omitted) resolves by sender in _resolve_wake_level:
    # owner/console urgent, agent normal (gap 3, same as TaskIn).
    level: str | None = Field(default=None,
                              pattern=r"^(urgent|normal|notice)$")
    # Six-field card (all-or-none, enforced by Board).
    instruction: FleetInstructionIn | None = None
    deliverables: list[str] = []
    acceptance_criteria: list[FleetCriterionIn] = []
    non_goals: list[FleetNonGoalIn] = []
    priority: int = Field(default=0, ge=-100, le=100)
    blocking_release: bool = False
    unresolved: list[str] = []
    # Taskflow step 1 (N4): "" ordinary | payment | r01. An unmarked
    # card tripping a payment/R-01 keyword is refused (409) until the
    # creator marks it or confirm_category=true confirms ordinary.
    category: str = Field(default="", pattern=r"^(|payment|r01)$")
    confirm_category: bool = False
    approval_id: str | None = None


class FleetClaimIn(BaseModel):
    lease_minutes: int | None = Field(default=None, ge=1, le=240)  # S-F2: 4h lease cap, overflow -> 422 not 500
    expected_version: int | None = Field(default=None, ge=0)
    restatement: str = Field(default="", max_length=2000)
    instruction_version: int | None = Field(default=None, ge=1)


class FleetHeartbeatIn(BaseModel):
    status: str = Field(min_length=1)
    attempt_id: str | None = Field(default=None, pattern=ATTEMPT_ID_PATTERN)
    progress: str = Field(default="", max_length=500)


class FleetReasonIn(BaseModel):
    reason: str = Field(default="", max_length=2000)


class FleetDeliverIn(BaseModel):
    output_ref: str = Field(min_length=1, max_length=2000)
    # Optional self-reported spend in the task receipt (未核,
    # self_reported tier); recorded against the attempt's task.
    cost_cents: int | None = Field(default=None, ge=0, le=10 ** 12)
    tokens_in: int | None = Field(default=None, ge=0, le=10 ** 12)
    tokens_out: int | None = Field(default=None, ge=0, le=10 ** 12)
    model: str = Field(default="", max_length=128)
    head: str = Field(default="", max_length=128)  # conclusion binding


class FleetReviewIn(BaseModel):
    accept: bool
    note: str = Field(default="", max_length=2000)
    head: str | None = Field(default=None, max_length=128)
    instruction_version: int | None = Field(default=None, ge=1)


class FleetAmendIn(BaseModel):
    change: str = Field(min_length=1, max_length=2000)
    impact: str = Field(min_length=1, max_length=2000)
    instruction: FleetInstructionIn | None = None
    deliverables: list[str] | None = None
    acceptance_criteria: list[FleetCriterionIn] | None = None
    non_goals: list[FleetNonGoalIn] | None = None
    unresolved: list[str] | None = None


class FleetHandoffIn(BaseModel):
    to: str = Field(min_length=1, max_length=128)
    note: str = Field(default="", max_length=2000)
    snapshot: "FleetSnapshotIn | None" = None


class FleetTransitionIn(BaseModel):
    target: str = Field(min_length=1, max_length=64)
    reason: str = Field(default="", max_length=2000)


class FleetSnapshotIn(BaseModel):
    goal: str | None = Field(default=None, max_length=2000)
    acceptance: list[str] | None = None
    done: list[str] | None = None
    failed: list[str] | None = None
    decisions: list[str] | None = None
    blocker: str | None = Field(default=None, max_length=500)
    next_steps: list[str] | None = None
    cautions: list[str] | None = None


class FleetFailureIn(BaseModel):
    method: str = Field(min_length=1, max_length=200)
    why: str = Field(default="", max_length=2000)


class FleetQuestionIn(BaseModel):
    attempt_id: str = Field(pattern=ATTEMPT_ID_PATTERN)
    text: str = Field(min_length=1, max_length=2000)
    options: dict[str, str]
    recommendation: str = Field(default="", max_length=200)
    resolver: str = Field(min_length=1, max_length=128)
    reversible: bool
    default_option: str | None = None
    blocked_part: str | None = Field(default=None, max_length=500)
    hand_off_part: bool = False
    release_parent: bool = False


class FleetResolveIn(BaseModel):
    option: str = Field(min_length=1, max_length=200)


class FleetActionCardIn(BaseModel):
    attempt_id: str = Field(pattern=ATTEMPT_ID_PATTERN)
    action: str = Field(min_length=1, max_length=2000)
    kind: str = Field(min_length=1)
    impact: str = Field(default="", max_length=2000)
    if_not_done: str = Field(default="", max_length=2000)
    rollback: str = Field(default="", max_length=2000)


class FleetExecuteIn(BaseModel):
    action: str = Field(min_length=1, max_length=2000)


@router.get("/fleet/board")
def fleet_board(auth=Depends(require_api_key)):
    return fleet_service.board_view(auth["tenant_id"])


# Taskflow step 2 (#zp39yv N5+N6): named-ack ledger + presence.
# Raw dict bodies on purpose: shape validation lives in the
# app.named_acks normalization layer [B9], bad shapes are 422 there.

def _named_call(fn, *args, **kwargs):
    from app import named_acks
    try:
        return fn(*args, **kwargs)
    except named_acks.NamedAckError as e:
        raise HTTPException(status_code=e.status, detail=e.detail)


@router.post("/fleet/named-acks/mirror")
async def fleet_named_ack_mirror(request: Request,
                                 auth=Depends(require_api_key)):
    # Tenant admin or the lead agent only.
    if auth.get("agent_id") is not None and \
            auth["agent_id"] != fleet_service.lead_agent_for(auth["tenant_id"]):
        raise HTTPException(status_code=403, detail="mirror is tenant/lead only")
    from app import named_acks
    payload = await request.json()
    return _named_call(named_acks.mirror, auth["tenant_id"], payload)


@router.post("/fleet/named-acks/{message_ref}/ack")
async def fleet_named_ack(message_ref: str, request: Request,
                          auth=Depends(require_api_key)):
    _require_fleet_agent(auth)
    from app import named_acks
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="body must be an object")
    return _named_call(
        named_acks.ack, auth["tenant_id"], auth_agent_id=auth["agent_id"],
        channel=payload.get("channel") or "hub", message_ref=message_ref,
        claimed_agent_id=payload.get("agent_id"))


@router.post("/fleet/named-acks/{message_ref}/void")
async def fleet_named_ack_void(message_ref: str, request: Request,
                               auth=Depends(require_api_key)):
    # Lead/tenant void with a reason; nobody acks for someone else [B4].
    if auth.get("agent_id") is not None and \
            auth["agent_id"] != fleet_service.lead_agent_for(auth["tenant_id"]):
        raise HTTPException(status_code=403, detail="void is tenant/lead only")
    from app import named_acks
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="body must be an object")
    actor = auth.get("agent_id") or "user"
    if payload.get("named_for"):
        n = _named_call(named_acks.void_one, auth["tenant_id"],
                        channel=payload.get("channel") or "hub",
                        message_ref=message_ref,
                        named_for=payload["named_for"],
                        reason=payload.get("reason") or "", actor=actor)
    else:
        n = _named_call(named_acks.void_message, auth["tenant_id"],
                        channel=payload.get("channel") or "hub",
                        message_ref=message_ref,
                        reason=payload.get("reason") or "", actor=actor)
    return {"voided": n}


@router.get("/fleet/named-acks")
def fleet_named_acks(state: str | None = None, named_for: str | None = None,
                     auth=Depends(require_api_key)):
    from app import named_acks
    return {"named_acks": _named_call(
        named_acks.list_named, auth["tenant_id"], state=state,
        named_for=named_for, requester=auth.get("agent_id"),
        lead=fleet_service.lead_agent_for(auth["tenant_id"]),
        is_tenant=auth.get("agent_id") is None)}


@router.post("/fleet/presence")
async def fleet_presence(request: Request, auth=Depends(require_api_key)):
    _require_fleet_agent(auth)
    from app import named_acks
    payload = await request.json()
    return _named_call(named_acks.report_presence, auth["tenant_id"],
                       auth_agent_id=auth["agent_id"], payload=payload)


@router.get("/fleet/presence")
def fleet_presence_view(auth=Depends(require_api_key)):
    from app import named_acks
    return named_acks.presence_view(auth["tenant_id"])


@router.post("/fleet/tasks")
def fleet_add_task(body: FleetTaskIn, auth=Depends(require_api_key)):
    # #qsbm6z: an agent key may create a task card and assign it to a
    # same-tenant member (acceptance criteria included); the owner's
    # can_dispatch switch + rate/depth caps gate it exactly like
    # POST /tasks. Tenant key behaviour is unchanged. No-assignee
    # cards are explicitly allowed for agents too: the card enters the
    # open claim pool （待领池）, claimable by any same-tenant member;
    # reviewer == assignee is refused on every creation path
    # (fleet_service.add_task / Board.add_task), and Board.review
    # refuses the holder accepting its own card, so a pool card cannot
    # become self-acceptance. assignee/reviewer are normalized once
    # here (strip + lower) and that normalized form is used for the
    # gate, delivery, wake, audit and the stored card alike.
    assignee = (body.assignee or "").strip().lower() or None
    reviewer = (body.reviewer or "").strip().lower() or None
    if auth.get("agent_id") is not None:
        try:
            orchestration.check_agent_dispatch(
                auth["tenant_id"], auth["agent_id"], assignee)
        except orchestration.DispatchDenied as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail)
        if assignee:
            row = db.get_agent(assignee, tenant_id=auth["tenant_id"])
            if row is not None and row["status"] != "Active":
                raise HTTPException(
                    status_code=400,
                    detail=f"agent {assignee} is {row['status']}, not Active")
    if assignee:
        # Same server-side can_accept gate as POST /tasks; an assignee
        # role with no agent/profile row is not this gate's business.
        _assert_member_can_accept(auth["tenant_id"], assignee)
    wake_level = _resolve_wake_level(body.level, auth.get("agent_id"))
    consumed_approval = None
    try:
        t = _fleet_call(fleet_service.add_task, auth["tenant_id"], auth, body.task_id,
                        body.title, body.depends_on, body.hub_task_id,
                        reviewer=reviewer, assignee=assignee,
                        level=wake_level, acceptance=body.acceptance,
                        instruction=(body.instruction.model_dump()
                                     if body.instruction else None),
                        deliverables=body.deliverables,
                        acceptance_criteria=[c.model_dump()
                                             for c in body.acceptance_criteria],
                        non_goals=[n.model_dump() for n in body.non_goals],
                        priority=body.priority,
                        blocking_release=body.blocking_release,
                        unresolved=body.unresolved,
                        category=body.category,
                        confirm_category=body.confirm_category, **body.dispatch_kwargs())
    except Exception:
        _rest_burn(auth, auth["tenant_id"], "fleet_add_task",
                     consumed_approval)
        raise
    if assignee:
        # urgent wakes now, normal batches, notice never pushes; the
        # fleet_dispatch delivery itself is the watch/heartbeat payload.
        wake_notify.notify(auth["tenant_id"], assignee,
                           "task_assigned", task_id=body.task_id,
                           sender_agent_id=auth.get("agent_id"),
                           level=wake_level)
    if auth.get("agent_id") is not None:
        orchestration.record_agent_dispatch(
            auth["tenant_id"], auth["agent_id"], assignee,
            "fleet_card", t.id)
    _fleet_audit(auth, "fleet.task.add", t.id, {
        "hub_task_id": body.hub_task_id,
        "created_by_agent_id": auth.get("agent_id"),
        "assignee": assignee,
        "reviewer": reviewer,
        "acceptance": (body.acceptance or "")[:500],
        "title_summary": body.title[:200],
    })
    return fleet_service.task_view(t, {t.id: body.hub_task_id} if body.hub_task_id else None)


@router.post("/fleet/tasks/{task_id}/claim")
def fleet_claim(task_id: str, body: FleetClaimIn | None = None, auth=Depends(require_api_key)):
    _require_fleet_agent(auth)
    body = body or FleetClaimIn()
    attempt_id = _fleet_call(fleet_service.claim, auth["tenant_id"], auth, task_id,
                             body.lease_minutes, body.expected_version,
                             restatement=body.restatement,
                             instruction_version=body.instruction_version)
    _fleet_audit(auth, "fleet.claim", attempt_id, {"task_id": task_id})
    return {"attempt_id": attempt_id,
            "task": fleet_service.task_view(fleet_service.read_board(auth["tenant_id"]).tasks[task_id])}


class FleetCategoryIn(BaseModel):
    category: str = Field(pattern=r"^(|payment|r01)$")


@router.post("/fleet/tasks/{task_id}/category")
def fleet_set_category(task_id: str, body: FleetCategoryIn,
                       auth=Depends(require_api_key)):
    t = _fleet_call(fleet_service.set_category, auth["tenant_id"], auth,
                    task_id, body.category)
    _fleet_audit(auth, "fleet.category", task_id, {"category": body.category})
    return fleet_service.task_view(t)


class FleetReviewerIn(BaseModel):
    reviewer: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


@router.post("/fleet/tasks/{task_id}/reviewer")
def fleet_set_reviewer(task_id: str, body: FleetReviewerIn,
                       auth=Depends(require_api_key)):
    # qa-s18: reviewer=null in_review cards had no way to name an
    # acceptor (PATCH 404, accept 409). Tenant/user, dispatcher or
    # lead only; authorization + existence + status checks live in
    # fleet_service.set_reviewer / Board.set_reviewer.
    t = _fleet_call(fleet_service.set_reviewer, auth["tenant_id"], auth,
                    task_id, body.reviewer.strip().lower())
    _fleet_audit(auth, "fleet.reviewer", task_id,
                 {"reviewer": body.reviewer.strip().lower()})
    return fleet_service.task_view(t)


@router.post("/fleet/stocktake-categories")
def fleet_stocktake_categories(auth=Depends(require_api_key)):
    # N4 存量处置: tenant admin or the lead agent only.
    if auth.get("agent_id") is not None and \
            auth["agent_id"] != fleet_service.lead_agent_for(auth["tenant_id"]):
        raise HTTPException(status_code=403,
                            detail="stocktake is tenant/lead only")
    result = _fleet_call(fleet_service.stocktake_categories,
                         auth["tenant_id"], auth)
    _fleet_audit(auth, "fleet.stocktake", "board",
                 {"moved": len(result["moved"])})
    return result


@router.post("/fleet/heartbeat")
def fleet_heartbeat(body: FleetHeartbeatIn, auth=Depends(require_api_key)):
    _require_fleet_agent(auth)
    hb = _fleet_call(fleet_service.heartbeat, auth["tenant_id"], auth, body.status,
                     body.attempt_id, body.progress)
    from datetime import datetime as _dt, timezone as _tz
    view = fleet_service.heartbeat_view(hb, _dt.now(_tz.utc),
                                        auth["tenant_id"])
    # Normal wakes batch to the next heartbeat (merged, still un-ACKed).
    pending = db.watch_deliveries(auth["tenant_id"], auth["agent_id"],
                                  since=0, limit=50)
    view["pending_deliveries"] = pending
    view["pending_count"] = db.count_pending_deliveries(
        auth["tenant_id"], auth["agent_id"])
    view["pending_truncated"] = view["pending_count"] > len(pending)
    view["batched_wakes"] = wake_notify.take_batched(
        auth["tenant_id"], auth["agent_id"])
    return view


@router.post("/fleet/attempts/{attempt_id}/release")
def fleet_release(attempt_id: str, body: FleetReasonIn | None = None, auth=Depends(require_api_key)):
    _require_fleet_agent(auth)
    _fleet_call(fleet_service.release, auth["tenant_id"], auth, attempt_id,
                (body or FleetReasonIn()).reason)
    _fleet_audit(auth, "fleet.release", attempt_id)
    return {"attempt_id": attempt_id, "released": True}


@router.post("/fleet/attempts/{attempt_id}/deliver")
def fleet_deliver(attempt_id: str, body: FleetDeliverIn, auth=Depends(require_api_key)):
    _require_fleet_agent(auth)
    accepted = _fleet_call(fleet_service.deliver, auth["tenant_id"], auth, attempt_id, body.output_ref, head=body.head)
    _fleet_audit(auth, "fleet.deliver", attempt_id, {"in_review": accepted})
    view = {"attempt_id": attempt_id, "in_review": accepted,
            "stale": not accepted}
    return view


@router.post("/fleet/tasks/{task_id}/review")
def fleet_review(task_id: str, body: FleetReviewIn, auth=Depends(require_api_key)):
    _fleet_call(fleet_service.review, auth["tenant_id"], auth, task_id, body.accept, body.note, head=body.head, instruction_version=body.instruction_version)
    _fleet_audit(auth, "fleet.review", task_id, {"accept": body.accept})
    return fleet_service.task_view(fleet_service.read_board(auth["tenant_id"]).tasks[task_id],
                                   db.list_fleet_task_links(auth["tenant_id"]))


@router.post("/fleet/tasks/{task_id}/complete")
def fleet_complete(task_id: str, body: FleetReasonIn | None = None,
                   auth=Depends(require_api_key)):
    _fleet_call(fleet_service.complete, auth["tenant_id"], auth, task_id,
                (body or FleetReasonIn()).reason)
    _fleet_audit(auth, "fleet.complete", task_id)
    return fleet_service.task_view(fleet_service.read_board(auth["tenant_id"]).tasks[task_id],
                                   db.list_fleet_task_links(auth["tenant_id"]))


@router.post("/fleet/tasks/{task_id}/amend")
def fleet_amend(task_id: str, body: FleetAmendIn, auth=Depends(require_api_key)):
    # No _require_fleet_agent here: the tenant/owner principal may amend
    # too. Authorization is enforced in Board.amend_instruction via
    # role_of(auth) (dispatcher/reviewer/owner only, executor refused,
    # DONE/VOID refused) -- an agent key alone grants nothing.
    fields = {}
    if body.instruction is not None:
        fields["instruction"] = body.instruction.model_dump()
    for k in ("deliverables", "unresolved"):
        if getattr(body, k) is not None:
            fields[k] = getattr(body, k)
    if body.acceptance_criteria is not None:
        fields["acceptance_criteria"] = [c.model_dump() for c in body.acceptance_criteria]
    if body.non_goals is not None:
        fields["non_goals"] = [n.model_dump() for n in body.non_goals]
    _fleet_call(fleet_service.amend_instruction, auth["tenant_id"], auth,
                task_id, body.change, body.impact, **fields)
    _fleet_audit(auth, "fleet.amend", task_id, {"change": body.change[:200]})
    return fleet_service.task_view(fleet_service.read_board(auth["tenant_id"]).tasks[task_id])


@router.get("/fleet/tasks/{task_id}/merge-gate")
def fleet_merge_gate(task_id: str, head: str, instruction_version: int | None = None,
                     auth=Depends(require_api_key)):
    return _fleet_call(fleet_service.merge_gate, auth["tenant_id"], task_id,
                       head, instruction_version)


@router.post("/fleet/tasks/{task_id}/handoff")
def fleet_handoff(task_id: str, body: FleetHandoffIn, auth=Depends(require_api_key)):
    fields = None
    if body.snapshot is not None:
        fields = {k: v for k, v in body.snapshot.model_dump().items() if v is not None}
    _fleet_call(fleet_service.handoff, auth["tenant_id"], auth, task_id,
                body.to, fields, body.note)
    _fleet_audit(auth, "fleet.handoff", task_id, {"to": body.to})
    return fleet_service.task_view(fleet_service.read_board(auth["tenant_id"]).tasks[task_id],
                                   db.list_fleet_task_links(auth["tenant_id"]))


@router.post("/fleet/tasks/{task_id}/transition")
def fleet_transition(task_id: str, body: FleetTransitionIn, auth=Depends(require_api_key)):
    _fleet_call(fleet_service.transition, auth["tenant_id"], auth, task_id,
                body.target, body.reason)
    _fleet_audit(auth, "fleet.transition", task_id, {"target": body.target})
    return fleet_service.task_view(fleet_service.read_board(auth["tenant_id"]).tasks[task_id],
                                   db.list_fleet_task_links(auth["tenant_id"]))


@router.post("/fleet/tasks/{task_id}/return-expired")
def fleet_return_expired(task_id: str, auth=Depends(require_api_key)):
    _require_fleet_agent(auth)
    returned = _fleet_call(fleet_service.return_expired, auth["tenant_id"], auth, task_id)
    _fleet_audit(auth, "fleet.return_expired", task_id, {"returned": returned})
    return {"task_id": task_id, "returned": returned,
            "task": fleet_service.task_view(
                fleet_service.read_board(auth["tenant_id"]).tasks[task_id])}


@router.post("/fleet/attempts/{attempt_id}/snapshot")
def fleet_snapshot(attempt_id: str, body: FleetSnapshotIn, auth=Depends(require_api_key)):
    _require_fleet_agent(auth)
    fields = {k: v for k, v in body.model_dump().items() if v is not None}
    _fleet_call(fleet_service.update_snapshot, auth["tenant_id"], auth, attempt_id, fields)
    task_id = attempt_id.partition("#")[0]
    return fleet_service.task_view(fleet_service.read_board(auth["tenant_id"]).tasks[task_id])


@router.post("/fleet/attempts/{attempt_id}/failure")
def fleet_failure(attempt_id: str, body: FleetFailureIn, auth=Depends(require_api_key)):
    _require_fleet_agent(auth)
    res = _fleet_call(fleet_service.record_failure, auth["tenant_id"], auth, attempt_id,
                      body.method, body.why)
    if res.get("breaker_tripped"):
        _fleet_audit(auth, "fleet.breaker", attempt_id, {"method": body.method})
    return res


@router.post("/fleet/attempts/{attempt_id}/fail")
def fleet_fail(attempt_id: str, body: FleetReasonIn, auth=Depends(require_api_key)):
    _require_fleet_agent(auth)
    res = _fleet_call(fleet_service.fail_attempt, auth["tenant_id"], auth, attempt_id, body.reason)
    _fleet_audit(auth, "fleet.attempt.fail", attempt_id,
                 {"escalated_to": res.get("escalated_to")})
    return res


@router.post("/fleet/questions")
def fleet_raise_question(body: FleetQuestionIn, auth=Depends(require_api_key)):
    _require_fleet_agent(auth)
    res = _fleet_call(fleet_service.raise_question, auth["tenant_id"], auth, body.attempt_id,
                      body.text, body.options, body.recommendation, body.resolver,
                      body.reversible, body.default_option, body.blocked_part,
                      body.hand_off_part, body.release_parent)
    _fleet_audit(auth, "fleet.question", res["question"], {"attempt_id": body.attempt_id})
    return res


@router.post("/fleet/questions/{question_id}/resolve")
def fleet_resolve_question(question_id: str, body: FleetResolveIn, auth=Depends(require_api_key)):
    reopened = _fleet_call(fleet_service.resolve_question, auth["tenant_id"], auth,
                           question_id, body.option)
    _fleet_audit(auth, "fleet.question.resolve", question_id, {"option": body.option})
    return {"question_id": question_id, "option": body.option, "reopened": reopened}


@router.post("/fleet/action-cards")
def fleet_propose_action(body: FleetActionCardIn, auth=Depends(require_api_key)):
    _require_fleet_agent(auth)
    card_id, approval = _fleet_call(fleet_service.propose_action, auth["tenant_id"], auth,
                                    body.attempt_id, body.action, body.kind, body.impact,
                                    body.if_not_done, body.rollback)
    _fleet_audit(auth, "fleet.action_card", card_id,
                 {"approval_id": approval["approval_id"] if approval else None, "kind": body.kind})
    return {"card_id": card_id, "approval": approval}


@router.post("/fleet/action-cards/{card_id}/execute")
def fleet_execute_action(card_id: str, body: FleetExecuteIn, auth=Depends(require_api_key)):
    _require_fleet_agent(auth)
    card = _fleet_call(fleet_service.execute_action, auth["tenant_id"], auth, card_id, body.action)
    _fleet_audit(auth, "fleet.action_card.execute", card_id, {"action": body.action})
    return {"card_id": card.id, "status": card.status.value}


@router.get("/fleet/wakes")
def fleet_wakes(
    since: int | None = Query(default=None, ge=0, le=9223372036854775807),
    limit: int = Query(default=100, ge=1, le=500),
    auth=Depends(require_api_key),
):
    """P0 wake discipline: an agent reads ONLY the fleet.wake rows addressed
    to itself (one of the five wake reasons, already filtered by
    wake.should_wake when written). Same outbox and cursor as GET /events
    (tenant_seq), so a client can keep one cursor for both. has_more is
    true when the page scanned `limit` outbox rows; continue from
    latest_seq."""
    _require_fleet_agent(auth)
    role = fleet_service.role_of(auth)
    rows = db.list_hub_events_after(since or 0, tenant_id=auth["tenant_id"], limit=limit + 1)
    has_more = len(rows) > limit
    rows = rows[:limit]
    wakes = []
    for r in rows:
        if r["event_type"] != "fleet.wake":
            continue
        env = mcp_policy.clean_surrogates_deep(
            loads_stored_json(r["envelope_json"],
                    {"_unparseable_envelope": True}))
        if env.get("recipient_agent_id") != role:
            continue
        wakes.append({"seq": r["tenant_seq"], "envelope": env})
    return {
        "wakes": wakes,
        "latest_seq": rows[-1]["tenant_seq"] if rows else (since or 0),
        "has_more": has_more,
    }


@router.post("/fleet/sweep")
def fleet_sweep(auth=Depends(require_tenant_auth)):
    return _fleet_call(fleet_service.sweep_tenant, auth["tenant_id"])
