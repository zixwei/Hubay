"""Task routes (main.py split, move-only).

Moved verbatim from app/main.py: the /tasks segment (32 routes
plus 3 /fleet/tasks/{id}/ledger|timeline|audit-page read
aliases) with Task*/BatchTaskIn/RelayTaskIn/StatusIn/
ReturnTaskIn/SessionEndedIn/MessageIn/ReceiptIn/
CreateArtifactRequest/UploadChunkRequest models and
_rest_confirm/_validate_task_project/_audit_task_create/
participant/timeline/audit-page/session/_advance_workflow
helpers (main.py re-exports models and helpers).
_CARDS_CONFIRM singleton was extracted to app/cards_runtime.py
(single source, main.py imports the same object). Services
imported under the same aliases main.py uses, so the existing
monkeypatch surface keeps affecting these routes.
See docs/code-map.md.
"""
import logging
from datetime import datetime, timedelta, timezone
import re
import uuid

from fastapi import APIRouter
from fastapi import Body, Depends, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

from app import api_adapter as adapter_service
from app import artifacts as artifact_service
from app import audit_page as audit_page_service
from app import auto_skill
from app import fleet as fleet_service
from app import group_chats as group_chat_service
from app import mcp_policy
from app import nexus_proof as nexus_service
from app import observability as audit
from app import orchestration
from app import policy_gate
from app import registry
from app import sandbox as sandbox_service
from app import storage as db
from app import timeline as timeline_service
from app import traffic as traffic_service
from app import wake_notify
from app import workflows as workflow_service
from app.cards_runtime import _CARDS_CONFIRM, _CARDS_HEALTH
from app.denial_flush import _flush_denials
from app.dispatch_gates import _assert_member_can_accept, _resolve_wake_level
from app.identity import require_agent_auth, require_api_key, require_task_auth, require_tenant_auth
from app.messaging.bus import bus
from app.messaging.envelope_schema import EnvelopeError
from app.rest_burn import _rest_burn
from app.task_lookup import _get_task_for_tenant

router = APIRouter()
logger = logging.getLogger("agent_fleet_hub")


def _rest_confirm(auth, tenant_id, tool, operation, target, reason,
                  approval_id):
    """CONFIRM gate for agent-credential REST variants (F3 parity with
    MCP): consume a granted approval bound to the exact payload and
    exact requester, or 403 with the pending approval id. Tenant and
    operator credentials are the human authority and are not gated
    here; callers only invoke this for agent credentials."""
    # #dr55ju: track this CONFIRM request (4h reminders, 24h timeout)
    # before the real gate. Tracking failure is fail-closed: a write
    # we cannot track for timeout/reminder does not proceed.
    try:
        _req = _CARDS_CONFIRM.confirm_gate(
            tenant_id=tenant_id, operation=operation, target=target,
            # approval_id excluded: pending and granted calls for the
            # same payload must resolve to the same tracked req.
            args={"tool": tool, "operation": operation, "target": target, "reason": reason, "requester": auth["agent_id"]},
            requester=auth["agent_id"], assignee=tenant_id,
            approval_id=approval_id)
        if approval_id:
            # R-01 fail-closed decide before the grant is consumed:
            # hook verifies the real approval row is granted to this
            # tenant/requester; rejection leaves the grant untouched.
            _decided = _CARDS_CONFIRM.decide_confirm(
                _req["req_id"], tenant_id)
            if _decided.get("state") != "confirmed":
                raise HTTPException(
                    status_code=403,
                    detail={"error": "r01_rejected",
                            "cards_req_id": _req["req_id"]})
    except HTTPException:
        raise
    except Exception:
        logger.exception("cards confirm_gate failed")
        raise HTTPException(status_code=403,
                            detail={"error": "cards_confirm_unavailable"})
    try:
        return policy_gate.enforce_confirm(
            tenant_id=tenant_id, requested_by=auth["agent_id"], tool=tool,
            operation=operation, target=target, reason=reason,
            approval_id=approval_id)
    except policy_gate.PolicyRefusal as exc:
        raise HTTPException(status_code=403, detail=exc.payload)




class TaskIn(BaseModel):
    agent_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    # T10: task class fixed at creation (REQUIRED / NON_ESSENTIAL). Default
    # REQUIRED so task bodies written before T10 keep working unchanged.
    task_class: str = "REQUIRED"
    work_kind: str | None = None
    project_id: str | None = None
    # #k0v13z (whitepaper v1.1 §7.3, design §2.2): atomic dispatch. When
    # body is set, the task body message (event_type task.body) is written
    # in the same transaction as the task, so there is never a task
    # without its body. Empty/omitted = previous behaviour exactly.
    body: str | None = None
    # #k0v13z (design §2.4): the dispatcher's stable retry key. A retry
    # with the same key in the same tenant (7 days) returns the original
    # task with stored=false instead of creating a duplicate. Use a NEW key
    # for a new dispatch (including re-dispatching a failed task).
    client_idempotency_key: str | None = Field(
        default=None, pattern=r"^[A-Za-z0-9._:-]{1,128}$"
    )
    # Realtime step 2 wake level: urgent wakes now, normal batches to
    # the assignee's next heartbeat / long-poll watch, notice is
    # ledger-only and never pushed. None (omitted) resolves by sender
    # in _resolve_wake_level: console/owner urgent, agent normal.
    level: str | None = Field(default=None,
                              pattern=r"^(urgent|normal|notice)$")
    # #qsbm6z: what the dispatcher will accept as done, stored on the
    # task and visible to the assignee; parent_task_id links a chain
    # dispatch (depth-capped) to the task it was dispatched from.
    acceptance_criteria: str = Field(default="", max_length=4000)
    parent_task_id: str | None = Field(default=None, max_length=128)
    # Granted CONFIRM approval id; required for agent-credential
    # urgent dispatch (policy tiers, docs/mcp-approval-tiers.md).
    approval_id: str | None = None


class BatchTaskIn(BaseModel):
    group_id: str | None = None
    tasks: list[TaskIn] = Field(min_length=1)
    approval_id: str | None = None


class RelayTaskIn(BaseModel):
    agent_id: str = Field(min_length=1)
    title: str | None = None
    task_class: str | None = None
    # None (omitted) resolves by sender in _resolve_wake_level:
    # owner/console urgent, agent normal (gap 3, same as TaskIn).
    level: str | None = Field(default=None,
                              pattern=r"^(urgent|normal|notice)$")
    approval_id: str | None = None


def _validate_task_project(
    tenant_id: str,
    project_id: str | None,
    assignee_agent_id: str,
    auth: dict,
) -> str | None:
    clean_project_id = (project_id or "").strip() or None
    if clean_project_id is None:
        return None
    proj = db.get_project(tenant_id, clean_project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="project not found")
    if proj.get("archived"):
        raise HTTPException(status_code=409, detail="project is archived and read-only")
    if (
        auth.get("auth_kind") == "agent"
        and auth.get("agent_id") not in proj["member_agent_ids"]
    ):
        raise HTTPException(status_code=403, detail="not a member of this project")
    if assignee_agent_id not in proj["member_agent_ids"]:
        raise HTTPException(
            status_code=403,
            detail="assignee agent is not a member of this project",
        )
    return clean_project_id


_OUTBOX_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")


@router.post("/tasks")
def create_task(body: TaskIn, request: Request,
                auth=Depends(require_task_auth)):
    # #3 thin-client B1: desktop offline-outbox replay is marked with
    # X-Octopus-Offline-Replay: 1. Only that entrance requires a canonical
    # UUIDv4 client_idempotency_key; internal derived keys are unaffected.
    # Tenant always comes from server auth, never the request body.
    offline_replay = request.headers.get("x-octopus-offline-replay") == "1"
    if offline_replay and not _OUTBOX_UUID_RE.match(
            body.client_idempotency_key or ""):
        raise HTTPException(status_code=400,
                            detail="outbox_key_must_be_uuid_v4")
    # #k0v13z dispatch contract (whitepaper v1.1 §7.3): POST /tasks IS the
    # async dispatch. A 200 means the dispatch was accepted and the task is
    # `submitted`; it returns right after validation + the create
    # transaction and never waits for (or triggers) the assignee's work.
    # Callers must NOT wait for a terminal state: progress messages,
    # completion and failure come back only as Channel C pushes
    # (task.message / task.status.changed, matched by task_id). The only
    # legal read afterwards is a single catch-up at a recovery point
    # (GET /events?since= or one GET /tasks/{id}), never a polling loop.
    # An agent credential may create tasks in its own tenant; that agent is
    # recorded as the creator (it may later cancel the task, nothing more).
    # #qsbm6z (supersedes Q2/P1-1b): same-tenant agents dispatch to each
    # other by default; the AI_FLEET_TASK_DELEGATION whitelist no longer
    # gates this. The gate is check_agent_dispatch below (owner
    # can_dispatch switch + rate limit + chain depth cap, with the
    # parent inferred server-side when parent_task_id is omitted).
    # Tenant and operator credentials are not subject to that gate. A
    # 403 here is recorded as request.denied by the exception handler
    # (no manual audit).
    # Operator (cross-tenant): the task lives in the assignee agent's tenant,
    # resolved with a global registry lookup; no agents live in "sys:operator".
    if auth.get("auth_kind") == "operator":
        agent = registry.get_agent(body.agent_id)
        if not agent:
            raise HTTPException(status_code=400, detail=f"agent {body.agent_id} not found")
        tenant_id = agent["tenant_id"]
    else:
        tenant_id = auth["tenant_id"]
    wake_level = _resolve_wake_level(body.level, auth.get("agent_id"))
    clean_project_id = _validate_task_project(tenant_id, body.project_id, body.agent_id, auth)
    dispatch_depth = 0
    effective_parent_id = body.parent_task_id
    if auth.get("auth_kind") == "agent":
        # #qsbm6z: same-tenant agents dispatch to each other by default
        # (issued key or env key alike); the owner's can_dispatch switch,
        # the rate limit and the chain depth cap are the gate. The gate
        # runs before the idempotency-key lookup below, so a replayed
        # key never bypasses a since-disabled can_dispatch.
        try:
            dispatch_depth, effective_parent_id = \
                orchestration.check_agent_dispatch(
                    tenant_id, auth.get("agent_id"), body.agent_id,
                    parent_task_id=body.parent_task_id)
        except orchestration.DispatchDenied as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail)
    # T10: over-budget refusal happens BEFORE any side effect (no task, no
    # message, no metering). The task id is generated here so the pause event
    # and the task (when created) share it; the 403 response header echoes
    # the trace id so callers can correlate the pause event.
    if body.task_class not in ("REQUIRED", "NON_ESSENTIAL"):
        raise HTTPException(status_code=400, detail="invalid task_class")
    task_id = str(uuid.uuid4())
    # #k0v13z (design §2.4): a retried dispatch (same tenant + same key)
    # returns the original task with stored=false -- after every gate
    # above has passed, so the gates are never bypassed. Lookup is scoped
    # to this tenant: another tenant's identical key is simply a new key.
    if body.client_idempotency_key:
        existing = orchestration.find_dispatched_task(
            tenant_id, body.client_idempotency_key
        )
        if existing is not None:
            # #3 B1: same key, different content on outbox replay is a
            # visible conflict (failure zone), never a silent drop/merge.
            if offline_replay and (
                    existing.get("agent_id") != body.agent_id
                    or existing.get("title") != body.title):
                raise HTTPException(
                    status_code=409, detail="outbox_key_content_conflict")
            task = dict(existing)
            task["stored"] = False
            _audit_task_create(tenant_id, task, body.agent_id, auth)
            return task
    # Server-side can_accept gate (quota window / suspended / pending):
    # the UI validator is only a hint, API/CLI dispatch is blocked here.
    # Idempotent retries returned above never reach this gate.
    _assert_member_can_accept(tenant_id, body.agent_id)
    consumed_approval = None
    # Auto-skill injection (#311) runs after the CONFIRM gate above so a
    # refused approval never triggers a Skillpedia search; the approval
    # payload binds the caller's original body/title, the injected block
    # is platform-generated from that bound text.
    augmented_body = auto_skill.augment_body(
        body.body or None, body.body or body.title)
    try:
        task = orchestration.create_task(
            tenant_id, body.agent_id, body.title,
            created_by_agent_id=auth.get("agent_id"),
            task_class=body.task_class,
            task_id=task_id,
            body=augmented_body,
            client_idempotency_key=body.client_idempotency_key,
            level=wake_level,
            acceptance_criteria=body.acceptance_criteria,
            parent_task_id=effective_parent_id,
            dispatch_depth=dispatch_depth,
            project_id=clean_project_id,
        )
    except ValueError as e:
        _rest_burn(auth, tenant_id, "send_task", consumed_approval)
        raise HTTPException(status_code=400, detail=str(e))
    if auth.get("auth_kind") == "agent" and task.get("stored", True):
        orchestration.record_agent_dispatch(
            tenant_id, auth.get("agent_id"), body.agent_id,
            "task", task["task_id"])
    _audit_task_create(tenant_id, task, body.agent_id, auth)
    if body.agent_id != auth.get("agent_id"):
        wake_notify.notify(tenant_id, body.agent_id, "task_assigned",
                           task_id=task["task_id"],
                           sender_agent_id=auth.get("agent_id"),
                           level=wake_level)
        adapter_service.maybe_auto_invoke(
            tenant_id, body.agent_id,
            reason="task_assigned",
            prompt=augmented_body or body.title,
            task_id=task["task_id"],
            sender_agent_id=auth.get("agent_id"),
            level=wake_level,
        )
    return task




def _audit_task_create(tenant_id, task, agent_id, auth):
    """One audit entry per dispatch call. A retry that folded into an
    existing task (stored=false) is audited as task.create.duplicate,
    mirroring message.duplicate."""
    stored = task.get("stored", True)
    detail = {
        "task_id": task["task_id"],
        "agent_id": agent_id,
        "created_by_agent_id": auth.get("agent_id"),
        "trace_id": task["trace_id"],
        # #qsbm6z: full dispatch audit -- who dispatched to whom, the
        # chain depth and a title summary (never the body).
        "dispatch_depth": task.get("dispatch_depth", 0),
        "parent_task_id": task.get("parent_task_id"),
        "project_id": task.get("project_id"),
        "acceptance_criteria": (task.get("acceptance_criteria") or "")[:500],
        "title_summary": (task.get("title") or "")[:200],
        "principal": audit.principal(auth),
    }
    if "stored" in task:
        detail["stored"] = stored
    audit.record(
        tenant_id,
        "task.create" if stored else "task.create.duplicate",
        task["task_id"],
        detail,
    )
    if stored:
        # The dispatch body (task.body) is a real message on the task;
        # without a message.send entry the T09 correlation check counts
        # it unattributed (found by the two-agent real-Hub demo). A
        # folded retry (stored=false) must not re-audit it.
        for msg in bus.list_for_task(task["task_id"]):
            if msg.get("event_type") != "task.body":
                continue
            audit.record(
                tenant_id,
                "message.send",
                task["task_id"],
                {
                    "task_id": task["task_id"],
                    "message_id": msg["message_id"],
                    "event_type": "task.body",
                    "sender_agent_id": msg.get("sender_agent_id"),
                    "recipient_agent_id": msg.get("recipient_agent_id"),
                    "trace_id": msg.get("trace_id"),
                    "correlation_id": msg.get("correlation_id"),
                    "stored": True,
                    "principal": audit.principal(auth),
                    "send_as_sender_agent_id": msg.get("sender_agent_id"),
                },
            )


@router.post("/tasks/batch")
def create_batch(body: BatchTaskIn, auth=Depends(require_task_auth)):
    group_id = body.group_id if body.group_id is not None else str(uuid.uuid4())
    # Phase 1: validate ALL subtasks first; create nothing on any failure.
    # Order per subtask mirrors single POST /tasks: resolve tenant,
    # dispatch gate (before existence), task_class, budget, then
    # existence + Active (same check as orchestration.create_task).
    resolved = []
    for subtask in body.tasks:
        if auth.get("auth_kind") == "operator":
            agent = registry.get_agent(subtask.agent_id)
            if not agent:
                raise HTTPException(status_code=400, detail=f"agent {subtask.agent_id} not found")
            tenant_id = agent["tenant_id"]
        else:
            tenant_id = auth["tenant_id"]
        clean_project_id = _validate_task_project(
            tenant_id, subtask.project_id, subtask.agent_id, auth
        )
        dispatch_depth = 0
        effective_parent_id = subtask.parent_task_id
        if auth.get("auth_kind") == "agent":
            try:
                dispatch_depth, effective_parent_id = \
                    orchestration.check_agent_dispatch(
                        tenant_id, auth.get("agent_id"), subtask.agent_id,
                        parent_task_id=subtask.parent_task_id,
                        extra_pending=len(resolved))
            except orchestration.DispatchDenied as exc:
                raise HTTPException(status_code=exc.status,
                                    detail=exc.detail)
        if subtask.task_class not in ("REQUIRED", "NON_ESSENTIAL"):
            raise HTTPException(status_code=400, detail="invalid task_class")
        task_id = str(uuid.uuid4())
        existing = orchestration.db.get_agent(subtask.agent_id, tenant_id=tenant_id)
        if not existing:
            raise HTTPException(status_code=400, detail=f"agent {subtask.agent_id} not found")
        if existing["status"] != "Active":
            raise HTTPException(
                status_code=400,
                detail=f"agent {subtask.agent_id} is {existing['status']}, not Active",
            )
        # Phase 1 also pre-checks per-subtask cost acceptance (phase 2
        # re-checks at creation), so a cost refusal lands before any
        # subtask is created and before a CONFIRM grant is consumed,
        # instead of mid-batch after earlier subtasks exist. A subtask
        # whose idempotency key already maps to a task creates nothing
        # in phase 2, so it needs no cost check.
        already = (
            orchestration.find_dispatched_task(
                tenant_id, subtask.client_idempotency_key)
            if subtask.client_idempotency_key else None)
        if already is None:
            _assert_member_can_accept(tenant_id, subtask.agent_id)
        resolved.append((tenant_id, subtask, task_id, dispatch_depth,
                         effective_parent_id, clean_project_id))
    consumed_approval = None
    # Phase 2: only now create all, in request order, one audit per subtask.
    # #k0v13z: each subtask may carry body / client_idempotency_key and is
    # dispatched atomically on its own (task + body in one transaction);
    # a subtask whose key already maps to a task in this tenant returns
    # that task with stored=false.
    created = []
    for tenant_id, subtask, task_id, dispatch_depth, effective_parent_id, clean_project_id in resolved:
        existing = None
        if subtask.client_idempotency_key:
            existing = orchestration.find_dispatched_task(
                tenant_id, subtask.client_idempotency_key
            )
        if existing is not None:
            task = dict(existing)
            task["stored"] = False
        else:
            try:
                _assert_member_can_accept(tenant_id, subtask.agent_id)
            except HTTPException:
                _rest_burn(auth, auth["tenant_id"], "send_task_batch",
                             consumed_approval)
                raise
            try:
                task = orchestration.create_task(
                    tenant_id, subtask.agent_id, subtask.title,
                    created_by_agent_id=auth.get("agent_id"),
                    task_class=subtask.task_class,
                    task_id=task_id,
                    group_id=group_id,
                    body=auto_skill.augment_body(subtask.body or None, subtask.body or subtask.title),
                    client_idempotency_key=subtask.client_idempotency_key,
                    level=_resolve_wake_level(subtask.level, auth.get("agent_id")),
                    acceptance_criteria=subtask.acceptance_criteria,
                    parent_task_id=effective_parent_id,
                    dispatch_depth=dispatch_depth,
                    project_id=clean_project_id,
                )
            except ValueError as e:
                _rest_burn(auth, auth["tenant_id"], "send_task_batch",
                             consumed_approval)
                raise HTTPException(status_code=400, detail=str(e))
        if auth.get("auth_kind") == "agent" and task.get("stored", True):
            orchestration.record_agent_dispatch(
                tenant_id, auth.get("agent_id"), subtask.agent_id,
                "task_batch", task["task_id"])
        _audit_task_create(tenant_id, task, subtask.agent_id, auth)
        if task.get("stored", True) and subtask.agent_id != auth.get("agent_id"):
            wake_notify.notify(tenant_id, subtask.agent_id, "task_assigned",
                               task_id=task["task_id"],
                               sender_agent_id=auth.get("agent_id"),
                               level=_resolve_wake_level(subtask.level, auth.get("agent_id")))
        created.append(task)
    return {"group_id": group_id, "tasks": created}


def _is_task_participant(task: dict, agent_id: str, messages=None) -> bool:
    """#qela9z/#axb1ea: an agent takes part in a task as its assignee,
    its creator, or the sender/recipient of one of its messages."""
    # Group chat tasks: current members only. Removed members lose
    # read/reply even as assignee or past message party; current
    # members may read and reply on any copy (Cue 403, 2026-12-20).
    if db.is_group_chat_task(task["task_id"]):
        return (agent_id == task["agent_id"]
                or db.is_group_chat_task_member(task["task_id"], agent_id))
    if agent_id in (task["agent_id"], task.get("created_by_agent_id")):
        return True
    if messages is None:
        messages = bus.list_for_task(task["task_id"])
    return any(
        agent_id in (m.get("sender_agent_id"), m.get("recipient_agent_id"))
        for m in messages
    )



def _participant_agent_ids(task: dict) -> list:
    """All parties of a task: assignee, creator, message sender/recipient.
    Clients use this to tell a true 1:1 from a shared task (ledger)."""
    ids = {task.get("agent_id"), task.get("created_by_agent_id")}
    for m in bus.list_for_task(task["task_id"]):
        ids.add(m.get("sender_agent_id"))
        ids.add(m.get("recipient_agent_id"))
    return sorted(i for i in ids if i)


def _with_participants(task: dict) -> dict:
    out = dict(task)
    out["participant_agent_ids"] = _participant_agent_ids(task)
    return out


def _with_participants_batch(tasks: list) -> list:
    """One grouped DISTINCT query for the whole page, not per task."""
    if not tasks:
        return tasks
    ids = [t["task_id"] for t in tasks
           if isinstance(t, dict)
           and isinstance(t.get("task_id"), str) and t.get("task_id")]
    parties = {tid: set() for tid in ids}
    if ids:
        marks = ",".join("?" * len(ids))
        with db.connect() as conn:
            rows = conn.execute(
                f"SELECT DISTINCT task_id, sender_agent_id,"
                f" recipient_agent_id FROM messages"
                f" WHERE task_id IN ({marks})", ids).fetchall()
        for row in rows:
            parties[row[0]].add(row[1])
            parties[row[0]].add(row[2])
    out = []
    for t in tasks:
        if not isinstance(t, dict) or not isinstance(
                t.get("task_id"), str) or not t.get("task_id"):
            out.append(t)
            continue
        item = dict(t)
        item.pop("_cursor", None)
        ids_set = parties.get(t.get("task_id"), set()) | {
            t.get("agent_id"), t.get("created_by_agent_id")}
        item["participant_agent_ids"] = sorted(i for i in ids_set if i)
        out.append(item)
    return out


def _assert_direct_console_send(task: dict, recipient_id: str) -> None:
    """409 when a console send would land in a shared task."""
    parties = set(_participant_agent_ids(task))
    parties.add(recipient_id)
    if not parties <= {"console", task["agent_id"]}:
        raise HTTPException(
            status_code=409,
            detail="task has third-party participants; "
                   "not a direct conversation",
        )

@router.get("/tasks")
def list_tasks(
    request: Request,
    group_id: str | None = None,
    project_id: str | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    before_task_id: str | None = None,
    updated_after: str | None = None,
    q: str | None = Query(default=None, max_length=200),
    auth=Depends(require_api_key),
):
    # #qela9z: tenant key sees its whole tenant; an agent credential
    # only sees tasks it participates in.
    clean_pid = (project_id or "").strip() or None
    if clean_pid is not None and auth.get("agent_id") is not None:
        proj = db.get_project(auth["tenant_id"], clean_pid)
        if not proj:
            raise HTTPException(status_code=404, detail="project not found")
        if auth["agent_id"] not in proj["member_agent_ids"]:
            raise HTTPException(status_code=403, detail="not a member of this project")
    # #jty691 D2/M2: incremental (updated_at,id) cursor, orthogonal
    # to before_task_id paging; duplicates/conflicts/malformed -> 422.
    # Deletions and visibility removals have no tombstone by design:
    # clients must full-reconcile periodically (daily / on reconnect).
    updated_cursor = None
    if updated_after is not None:
        if len(request.query_params.getlist("updated_after")) > 1:
            raise HTTPException(status_code=422,
                                detail="duplicate updated_after")
        if before_task_id is not None:
            raise HTTPException(
                status_code=422,
                detail="updated_after and before_task_id are exclusive")
        try:
            updated_cursor = traffic_service.parse_updated_cursor(
                updated_after)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
    try:
        tasks = orchestration.list_tasks(
            auth["tenant_id"], group_id=group_id,
            participant_agent_id=auth.get("agent_id"),
            project_id=clean_pid,
            limit=limit + 1 if updated_cursor else limit,
            before_task_id=before_task_id, with_cursor=True,
            updated_after=updated_cursor, query=(q or "").strip() or None,
        )
        total = orchestration.count_tasks_filtered(
            auth["tenant_id"], group_id=group_id,
            participant_agent_id=auth.get("agent_id"), project_id=clean_pid,
            query=(q or "").strip() or None)
        remaining = orchestration.count_tasks_filtered(
            auth["tenant_id"], group_id=group_id,
            participant_agent_id=auth.get("agent_id"), project_id=clean_pid,
            before_task_id=before_task_id, query=(q or "").strip() or None)
    except ValueError:
        raise HTTPException(status_code=422, detail="invalid cursor")
    if updated_cursor:
        has_more = len(tasks) > limit
        tasks = tasks[:limit]
        total = remaining = len(tasks) + (1 if has_more else 0)
        next_cursor = (traffic_service.encode_updated_cursor(
            tasks[-1].get("updated_at", ""), tasks[-1].get("task_id", ""))
            if tasks else "")
    else:
        has_more = remaining > len(tasks)
        next_cursor = tasks[0].get("_cursor", "") if has_more and tasks else ""
    for t in tasks:
        t.pop("_cursor", None)
    # Pagination contract in headers: body shape unchanged (bare list),
    # truncation is visible instead of silent.
    return JSONResponse(
        content=jsonable_encoder(_with_participants_batch(tasks)),
        headers={
            "X-Total-Count": str(total),
            "X-Has-More": "true" if has_more else "false",
            "X-Next-Cursor": next_cursor,
        })


@router.get("/tasks/counts")
def task_counts(auth=Depends(require_api_key)):
    # Latency fix: nav badge needs one number, not 200 task rows.
    # Registered before /tasks/{task_id} so "counts" is not an id.
    # Same visibility as GET /tasks (tenant whole, agent participant).
    return orchestration.count_active_tasks(
        auth["tenant_id"], participant_agent_id=auth.get("agent_id"))



@router.get("/tasks/{task_id}")
def get_task(task_id: str, auth=Depends(require_api_key)):
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    # #axb1ea: a non-participant agent gets the same 404 as an unknown
    # or cross-tenant id, so existence/title never leak.
    agent_id = auth.get("agent_id")
    if agent_id is not None and not _is_task_participant(task, agent_id):
        raise HTTPException(status_code=404, detail="task not found")
    return _with_participants(task)


# --- #wff3cu: task archive / delete (tenant credential only) ---

class TaskBatchIn(BaseModel):
    task_ids: list[str]


def _archive_one(task_id: str, tenant_id: str, archived: bool) -> bool:
    task = db.get_task(task_id)
    if not task or task["tenant_id"] != tenant_id:
        return False
    if bool(task.get("archived_at")) == archived:
        return True  # idempotent: no state change, no audit row
    db.set_task_archived(task_id, db.now_iso() if archived else None)
    audit.record(tenant_id, "task.archive" if archived else "task.unarchive",
                 task_id, {"title": task["title"], "status": task["status"]})
    return True


def _delete_one(task_id: str, tenant_id: str) -> bool:
    task = db.get_task(task_id)
    if not task or task["tenant_id"] != tenant_id:
        return False
    if not db.delete_task(task_id):
        return False
    audit.record(tenant_id, "task.delete", task_id,
                 {"title": task["title"], "status": task["status"],
                  "agent_id": task["agent_id"]})
    return True


@router.post("/tasks/{task_id}/archive")
def archive_task(task_id: str, auth=Depends(require_tenant_auth)):
    if not _archive_one(task_id, auth["tenant_id"], True):
        raise HTTPException(status_code=404, detail="task not found")
    return db.get_task(task_id)


@router.post("/tasks/{task_id}/unarchive")
def unarchive_task(task_id: str, auth=Depends(require_tenant_auth)):
    if not _archive_one(task_id, auth["tenant_id"], False):
        raise HTTPException(status_code=404, detail="task not found")
    return db.get_task(task_id)


@router.delete("/tasks/{task_id}")
def delete_task(task_id: str, auth=Depends(require_tenant_auth)):
    if not _delete_one(task_id, auth["tenant_id"]):
        raise HTTPException(status_code=404, detail="task not found")
    return {"deleted": task_id}


# --- Task edit / assign (audit S1 + section2 dedupe, #474 merge) ---
# One survivor each: PATCH /tasks/{id} (title/body/acceptance) and
# POST /tasks/{id}/assign (reassign semantics: status reset,
# ledger + delivery in one transaction). Permission is the stricter
# side: tenant (owner) key, or the agent who created the task. A
# participant who is not the creator (incl. the assignee) gets 403;
# a non-participant agent and any cross-tenant id get the same 404
# as GET /tasks/{id}, so existence never leaks. Archived or
# terminal (completed/failed/cancelled) tasks are 409.

class TaskPatchIn(BaseModel):
    title: str | None = Field(default=None, max_length=512)
    body: str | None = Field(default=None, max_length=20000)
    acceptance_criteria: str | None = Field(default=None, max_length=5000)


class TaskAssignIn(BaseModel):
    agent_id: str = Field(min_length=1)
    reason: str | None = Field(default=None, max_length=2000)
    level: str | None = Field(default=None,
                              pattern=r"^(urgent|normal|notice)$")


def _task_for_edit(auth, task_id: str) -> dict:
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    agent_id = auth.get("agent_id")
    if agent_id is not None:
        if not _is_task_participant(task, agent_id):
            raise HTTPException(status_code=404, detail="task not found")
        if task.get("created_by_agent_id") != agent_id:
            raise HTTPException(
                status_code=403,
                detail="only the owner or the task creator may edit "
                       "or reassign this task")
    if task.get("archived_at"):
        raise HTTPException(status_code=409, detail="task archived")
    if str(task["status"]).lower() in db.TERMINAL_TASK_STATUSES:
        raise HTTPException(
            status_code=409,
            detail=f"task is {task['status']} (terminal); completed "
                   "tasks move on via relay, terminal tasks cannot "
                   "be edited or reassigned")
    return task


@router.patch("/tasks/{task_id}")
def edit_task(task_id: str, body: TaskPatchIn,
              auth=Depends(require_api_key)):
    """Edit title/acceptance (row) and/or body (appended task.body
    message; original stays in history) of a non-terminal task."""
    task = _task_for_edit(auth, task_id)
    title = mcp_policy.clean_surrogates(body.title).strip() \
        if body.title is not None else None
    text = mcp_policy.clean_surrogates(body.body).strip() \
        if body.body is not None else None
    acceptance = mcp_policy.clean_surrogates(
        body.acceptance_criteria) \
        if body.acceptance_criteria is not None else None
    fields = {}
    if title:
        fields["title"] = title
    if acceptance is not None:
        fields["acceptance_criteria"] = acceptance
    if not fields and not text:
        raise HTTPException(
            status_code=400,
            detail="nothing to update: pass a non-empty title, "
                   "body or acceptance_criteria")
    changed = []
    if fields:
        updated, err = db.update_task_fields(
            auth["tenant_id"], task_id, fields)
        if err == "terminal":
            raise HTTPException(status_code=409,
                                detail="task became terminal")
        if updated is None:
            raise HTTPException(status_code=404, detail="task not found")
        task = updated
        changed.extend(sorted(fields))
    if text:
        sender = auth.get("agent_id") or "console"
        result = bus.send(
            tenant_id=auth["tenant_id"],
            sender_agent_id=sender,
            recipient_agent_id=task["agent_id"],
            task_id=task_id,
            event_type="task.body",
            payload={"text": text, "body_edited": True},
            trace_id=task.get("trace_id"),
            level=_resolve_wake_level(None, sender),
            credential_tenant_id=auth["tenant_id"],
            credential_agent_id=auth.get("agent_id"),
            allow_tenant_sender=auth.get("agent_id") is None,
        )
        changed.append("body")
        if result["stored"] and task["agent_id"] != sender:
            wake_notify.notify(
                auth["tenant_id"], task["agent_id"], "message",
                task_id=task_id, sender_agent_id=sender,
                level=_resolve_wake_level(None, sender))
            adapter_service.maybe_auto_invoke(
                auth["tenant_id"], task["agent_id"], reason="message",
                prompt=text, task_id=task_id, sender_agent_id=sender,
                level=_resolve_wake_level(None, sender))
    audit.record(auth["tenant_id"], "task.edit", task_id, {
        "task_id": task_id, "changed_fields": changed,
        "fields": changed,
        "principal": audit.principal(auth),
    })
    return _with_participants(db.get_task(task_id))


@router.post("/tasks/{task_id}/assign")
def assign_task(task_id: str, body: TaskAssignIn,
                auth=Depends(require_api_key)):
    """Move a non-terminal task to another Active agent in the same
    tenant: status resets to submitted, ledger + dispatch delivery
    land with the flip, the new assignee is woken. Completed tasks
    use relay instead (409 here)."""
    task = _task_for_edit(auth, task_id)
    new_agent_id = mcp_policy.clean_surrogates(body.agent_id).strip()
    agent = db.get_agent(new_agent_id, tenant_id=auth["tenant_id"])
    if not agent or agent.get("status") != "Active":
        raise HTTPException(
            status_code=400,
            detail="agent not found or not Active")
    _assert_member_can_accept(auth["tenant_id"], new_agent_id)
    if task.get("project_id"):
        proj = db.get_project(auth["tenant_id"], task["project_id"])
        if proj is not None and \
                new_agent_id not in proj["member_agent_ids"]:
            raise HTTPException(
                status_code=403,
                detail="new assignee is not a member of this "
                       "task's project")
    actor = auth.get("agent_id") or "console"
    level = _resolve_wake_level(body.level, actor)
    updated, previous = db.reassign_task(
        auth["tenant_id"], task_id, new_agent_id, actor=actor,
        reason=mcp_policy.clean_surrogates(body.reason) or "",
        level=level)
    if updated is None:
        if previous == "same_agent":
            raise HTTPException(
                status_code=400,
                detail="task is already assigned to this agent")
        if previous == "terminal":
            raise HTTPException(status_code=409,
                                detail="task became terminal")
        raise HTTPException(status_code=404, detail="task not found")
    audit.record(auth["tenant_id"], "task.assign", task_id, {
        "task_id": task_id, "from": previous, "to": new_agent_id,
        "from_agent_id": previous, "to_agent_id": new_agent_id,
        "principal": audit.principal(auth),
    })
    wake_notify.notify(auth["tenant_id"], new_agent_id, "task_assigned",
                       task_id=task_id, sender_agent_id=actor,
                       level=level)
    adapter_service.maybe_auto_invoke(
        auth["tenant_id"], new_agent_id, reason="task_assigned",
        prompt=f"Task reassigned to you: {updated['title']}",
        task_id=task_id, sender_agent_id=actor, level=level)
    return _with_participants(updated)


@router.post("/tasks/{task_id}/copy")
def copy_task(task_id: str, auth=Depends(require_tenant_auth)):
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    _assert_member_can_accept(auth["tenant_id"], task["agent_id"])
    body_text = None
    for message in db.list_messages(task_id):
        payload = message.get("payload")
        if message.get("event_type") == "task.body" \
                and isinstance(payload, dict) \
                and isinstance(payload.get("text"), str):
            body_text = payload["text"]
            break
    copied = orchestration.create_task(
        auth["tenant_id"], task["agent_id"], task["title"],
        body=body_text,
        task_class=task.get("task_class") or "REQUIRED",
        acceptance_criteria=task.get("acceptance_criteria") or "",
        project_id=task.get("project_id"))
    audit.record(auth["tenant_id"], "task.copy", copied["task_id"],
                 {"source_task_id": task_id, "principal": audit.principal(auth)})
    wake_notify.notify(auth["tenant_id"], task["agent_id"], "task_assigned",
                       task_id=copied["task_id"])
    return copied


@router.post("/tasks/{task_id}/retry")
def retry_task(task_id: str, auth=Depends(require_tenant_auth)):
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    if task.get("archived_at"):
        raise HTTPException(status_code=409, detail="task archived")
    if task.get("status") != "failed":
        raise HTTPException(status_code=409, detail="only failed tasks retry")
    _assert_member_can_accept(auth["tenant_id"], task["agent_id"])
    try:
        previous, updated = orchestration.transition(
            task_id, "submitted", reason="retry", acting_agent_id="console")
    except orchestration.TransitionConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    audit.record(auth["tenant_id"], "task.retry", task_id,
                 {"from": previous, "attempt_count": updated.get("attempt_count"),
                  "principal": audit.principal(auth)})
    wake_notify.notify(auth["tenant_id"], task["agent_id"], "task_assigned",
                       task_id=task_id)
    return updated


@router.post("/tasks/batch-archive")
def batch_archive_tasks(body: TaskBatchIn, archived: bool = True,
                        auth=Depends(require_tenant_auth)):
    done = [tid for tid in body.task_ids
            if _archive_one(tid, auth["tenant_id"], archived)]
    return {"archived" if archived else "unarchived": done,
            "skipped": [t for t in body.task_ids if t not in done]}


@router.post("/tasks/batch-delete")
def batch_delete_tasks(body: TaskBatchIn, auth=Depends(require_tenant_auth)):
    done = [tid for tid in body.task_ids
            if _delete_one(tid, auth["tenant_id"])]
    return {"deleted": done,
            "skipped": [t for t in body.task_ids if t not in done]}



# --- Realtime step 1: task ledger + delivery ACK ---

@router.get("/tasks/{task_id}/ledger")
def task_ledger(task_id: str, auth=Depends(require_api_key)):
    """The one chain for a hub task. Same visibility as GET /tasks/{id}:
    tenant sees its own, an agent only tasks it participates in."""
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    agent_id = auth.get("agent_id")
    if agent_id is not None and not _is_task_participant(task, agent_id):
        raise HTTPException(status_code=404, detail="task not found")
    return {"task_id": task_id,
            "ledger": db.list_task_ledger(auth["tenant_id"], task_id),
            "deliveries": db.list_deliveries(auth["tenant_id"],
                                             task_id=task_id)}


@router.get("/fleet/tasks/{task_id}/ledger")
def fleet_task_ledger(task_id: str, auth=Depends(require_api_key)):
    board = fleet_service.read_board(auth["tenant_id"])
    t = board.tasks.get(task_id)
    if t is None:
        raise HTTPException(status_code=404, detail="task not found")
    agent_id = auth.get("agent_id")
    if agent_id is not None:
        role = agent_id.strip().lower()
        parties = {t.dispatcher, t.reviewer, t.assignee, t.holder}
        parties.update(a.role for a in t.attempts)
        if role not in parties:
            raise HTTPException(status_code=404, detail="task not found")
    return {"task_id": task_id,
            "ledger": db.list_task_ledger(auth["tenant_id"], task_id),
            "deliveries": db.list_deliveries(auth["tenant_id"],
                                             task_id=task_id)}


def _strip_audit_chain_fields(rows):
    """Agent-bound audit rows without global chain fields: seq gaps
    count hidden entries exactly (B1-R5). Rows are already
    visibility-filtered, de-duplicated and seq-sorted by the caller;
    the builders' agent_view omits the derived latest_*/broken_at
    keys as the second line."""
    return [{k: v for k, v in row.items()
             if k not in ("seq", "prev_hash", "entry_hash")}
            for row in rows]



def _timeline_entry_key(e):
    """Merged-order key: (unparseable-last, at, ledger-before-heartbeat,
    source seq). Unique per entry; cursor carries it so a heartbeat
    page head is never a dead null cursor (B5')."""
    at = e.get("at")
    ts = timeline_service._parse_ts(at)
    is_hb = e.get("category") == "heartbeat"
    seq = (e.get("detail") or {}).get("heartbeat_seq") if is_hb else e.get("seq")
    return (1 if ts is None else 0, ts.timestamp() if ts else 0.0,
            1 if is_hb else 0, seq if isinstance(seq, int) else 0)


def _encode_timeline_cursor(e):
    import base64 as _b64
    import json as _json
    raw = _json.dumps([e.get("at"),
                       1 if e.get("category") == "heartbeat" else 0,
                       _timeline_entry_key(e)[3]],
                      separators=(",", ":")).encode()
    return "v1." + _b64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_timeline_cursor(cursor):
    import base64 as _b64
    import json as _json
    try:
        raw = _b64.urlsafe_b64decode(cursor[3:] + "=" * (-len(cursor[3:]) % 4))
        at, kind, seq = _json.loads(raw)
        if kind not in (0, 1) or not isinstance(seq, int) \
                or not -(2**63) <= seq < 2**63 \
                or not (at is None or isinstance(at, str)):
            raise ValueError
    except Exception:
        raise HTTPException(status_code=422, detail="invalid cursor") from None
    ts = timeline_service._parse_ts(at)
    return (1 if ts is None else 0, ts.timestamp() if ts else 0.0, kind, seq)


def _timeline_payload(tenant_id, task_id, fleet_task_obj=None,
                      agent_id=None, limit=200, before_seq=None):
    """Merge ledger + deliveries + fleet lease/attempts + heartbeat
    (current row and append-only history) + audit + cost for one task
    (Buildathon #b9f7g0). A hub task linked to a fleet task picks up
    the fleet side automatically; ledger, audit, cost and heartbeat
    history rows are gathered under both ids and de-duplicated.
    Agent callers (``agent_id`` given) get audit rows through the
    material-visibility filter and no chain fields: gathering by
    target alone exposed hidden material rows to a colliding fleet
    task id and global seq bracket-counted hidden events (B1-R5)."""
    board = fleet_service.read_board(tenant_id)
    # Only this task's link row, not the tenant's whole link table.
    fleet_task = None
    fleet_id = None
    if fleet_task_obj is not None:
        fleet_id = fleet_task_obj.id
        hub_id = db.get_fleet_task_link_for_fleet(tenant_id, fleet_id)
        links = {fleet_id: hub_id} if hub_id else {}
        fleet_task = fleet_service.task_view(fleet_task_obj, links)
    else:
        fid = db.get_fleet_task_link_for_hub(tenant_id, task_id)
        if fid and fid in board.tasks:
            fleet_id = fid
            fleet_task = fleet_service.task_view(
                board.tasks[fid], {fid: task_id})
    heartbeat = None
    holder = (fleet_task or {}).get("holder")
    if holder:
        hb = board.status_table.get(holder)
        if hb is not None:
            heartbeat = fleet_service.heartbeat_view(
                hb, fleet_service._utc_now(), tenant_id)
    targets = [task_id] + ([fleet_id] if fleet_id and fleet_id != task_id
                           else [])
    # Fleet ledger rows are written under the fleet task id, hub rows
    # under the hub id: a linked pair is one chain, merge both.
    ledger_rows = {}
    delivery_rows = {}
    for target in targets:
        for row in db.list_task_ledger(tenant_id, target):
            ledger_rows[row["seq"]] = row
        for row in db.list_deliveries(tenant_id, task_id=target):
            delivery_rows[row["delivery_id"]] = row
    audit_rows = {}
    for target in targets:
        for row in db.list_audit_for_target(tenant_id, target,
                                            agent_id=agent_id):
            audit_rows[row["seq"]] = row
    # Heartbeat history rows are keyed by the fleet task id (the beat's
    # attempt); gather under both ids like the ledger rows above.
    history_rows = {}
    for target in targets:
        for row in db.list_heartbeat_history(tenant_id, task_id=target):
            history_rows[row["seq"]] = row
    audit_sorted = sorted(audit_rows.values(), key=lambda r: r["seq"])
    if agent_id is not None:
        audit_sorted = _strip_audit_chain_fields(audit_sorted)
    payload = timeline_service.build_timeline(
        task_id=task_id,
        ledger=sorted(ledger_rows.values(), key=lambda r: r["seq"]),
        deliveries=list(delivery_rows.values()),
        fleet_task=fleet_task,
        heartbeat=heartbeat,
        heartbeat_history=sorted(history_rows.values(),
                                 key=lambda r: r["seq"]),
        audit_entries=audit_sorted,
        agent_view=agent_id is not None,
    )
    entries = payload.get("entries") or []
    total = len(entries)
    if before_seq is not None:
        if isinstance(before_seq, str) and before_seq.startswith("v1."):
            key = _decode_timeline_cursor(before_seq)
            entries = [e for e in entries if _timeline_entry_key(e) < key]
        else:  # legacy bare seq, exact match
            try:
                legacy = int(before_seq)
            except (TypeError, ValueError):
                raise HTTPException(status_code=422,
                                    detail="invalid cursor") from None
            if not -(2**63) <= legacy < 2**63:
                raise HTTPException(status_code=422, detail="invalid cursor")
            idx = next((i for i, e in enumerate(entries)
                        if e.get("seq") == legacy), None)
            if idx is None:
                raise HTTPException(status_code=422, detail="invalid cursor")
            entries = entries[:idx]
    remaining = len(entries)
    payload["entries"] = entries[-limit:] if remaining > limit else entries
    payload["total"] = total
    payload["has_more"] = remaining > len(payload["entries"])
    payload["next_cursor"] = (
        _encode_timeline_cursor(payload["entries"][0])
        if payload["has_more"] and payload["entries"] else None)
    return payload


@router.get("/tasks/{task_id}/timeline")
def task_timeline(task_id: str,
                  limit: int = Query(default=200, ge=1, le=500),
                  before_seq: str | None = Query(default=None),
                  auth=Depends(require_api_key)):
    """Dispatch timeline for a hub task (ledger chain + ACK + fleet
    lease/attempts + heartbeat + audit/cost summaries). Same
    visibility as GET /tasks/{id}/ledger."""
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    agent_id = auth.get("agent_id")
    if agent_id is not None and not _is_task_participant(task, agent_id):
        raise HTTPException(status_code=404, detail="task not found")
    return _timeline_payload(auth["tenant_id"], task_id,
                             agent_id=agent_id, limit=limit,
                             before_seq=before_seq)


@router.get("/fleet/tasks/{task_id}/timeline")
def fleet_task_timeline(task_id: str,
                        limit: int = Query(default=200, ge=1, le=500),
                        before_seq: str | None = Query(default=None),
                        auth=Depends(require_api_key)):
    """Dispatch timeline for a P0 fleet task. Same visibility as
    GET /fleet/tasks/{id}/ledger."""
    board = fleet_service.read_board(auth["tenant_id"])
    t = board.tasks.get(task_id)
    if t is None:
        raise HTTPException(status_code=404, detail="task not found")
    agent_id = auth.get("agent_id")
    if agent_id is not None:
        role = agent_id.strip().lower()
        parties = {t.dispatcher, t.reviewer, t.assignee, t.holder}
        parties.update(a.role for a in t.attempts)
        if role not in parties:
            raise HTTPException(status_code=404, detail="task not found")
    return _timeline_payload(auth["tenant_id"], task_id, fleet_task_obj=t,
                             agent_id=agent_id, limit=limit,
                             before_seq=before_seq)


def _audit_page_payload(auth, task_id, fleet_task_obj=None):
    """Result + audit page read model for one task (Buildathon
    #b9f7g0 attempt 4). Rows are gathered under both the hub and
    fleet ids of a linked pair, like _timeline_payload. The chain
    verdict follows the /audit/verify split: tenant keys get the
    whole-chain verdict reduced to ok/broken_at_seq; agent keys get
    a per-task-entry recomputation so an agent cannot trigger a
    full-chain scan through this page. Agent audit rows go through
    the material-visibility filter and carry no chain fields
    (B1-R5, same口径 as _timeline_payload)."""
    tenant_id = auth["tenant_id"]
    agent_id = auth.get("agent_id")
    fleet_id = fleet_task_obj.id if fleet_task_obj is not None else None
    if fleet_id is None:
        links = db.list_fleet_task_links(tenant_id)
        for fid, hid in links.items():
            if hid == task_id:
                fleet_id = fid
                break
    targets = [task_id] + ([fleet_id] if fleet_id and fleet_id != task_id
                           else [])
    ledger_rows = {}
    delivery_rows = {}
    audit_rows = {}
    for target in targets:
        for row in db.list_task_ledger(tenant_id, target):
            ledger_rows[row["seq"]] = row
        for row in db.list_deliveries(tenant_id, task_id=target):
            delivery_rows[row["delivery_id"]] = row
        for row in db.list_audit_for_target(tenant_id, target,
                                            agent_id=agent_id):
            audit_rows[row["seq"]] = row
    audit_sorted = [{
        **row,
        "hash_ok": audit.entry_hash_matches(row),
    } for row in sorted(audit_rows.values(), key=lambda r: r["seq"])]
    if agent_id is None:
        _flush_denials()
        verdict = audit.verify_chain()
        chain_result = {"ok": verdict["ok"]}
        if not verdict["ok"] and verdict.get("broken_at_seq") is not None:
            chain_result["broken_at_seq"] = verdict["broken_at_seq"]
        chain_scope = "tenant_chain"
    else:
        chain_result = audit.verify_task_entries(audit_sorted)
        chain_scope = "task_entries"
        # Hash recomputation needed the stored chain fields; the
        # agent-bound rows must not carry them out (B1-R5).
        audit_sorted = _strip_audit_chain_fields(audit_sorted)
    # Timeline read model contributes attempts, the full event export
    # (router events included) and the result snapshot. It re-gathers
    # the same rows; the overlap is deliberate so the two read models
    # can never disagree about linkage or visibility inputs.
    timeline = _timeline_payload(tenant_id, task_id, fleet_task_obj,
                                 agent_id=agent_id)
    return audit_page_service.build_audit_page(
        task_id=task_id,
        ledger=sorted(ledger_rows.values(), key=lambda r: r["seq"]),
        deliveries=list(delivery_rows.values()),
        audit_entries=audit_sorted,
        chain_result=chain_result,
        chain_scope=chain_scope,
        timeline=timeline,
        nexus=nexus_service.nexus_status(tenant_id),
        agent_view=agent_id is not None,
    )


@router.get("/tasks/{task_id}/audit-page")
def task_audit_page(task_id: str, auth=Depends(require_api_key)):
    """Result + audit page for a hub task. Same visibility as
    GET /tasks/{id}/timeline."""
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    agent_id = auth.get("agent_id")
    if agent_id is not None and not _is_task_participant(task, agent_id):
        raise HTTPException(status_code=404, detail="task not found")
    return _audit_page_payload(auth, task_id)


@router.get("/fleet/tasks/{task_id}/audit-page")
def fleet_task_audit_page(task_id: str, auth=Depends(require_api_key)):
    """Result + audit page for a P0 fleet task. Same visibility as
    GET /fleet/tasks/{id}/timeline."""
    board = fleet_service.read_board(auth["tenant_id"])
    t = board.tasks.get(task_id)
    if t is None:
        raise HTTPException(status_code=404, detail="task not found")
    agent_id = auth.get("agent_id")
    if agent_id is not None:
        role = agent_id.strip().lower()
        parties = {t.dispatcher, t.reviewer, t.assignee, t.holder}
        parties.update(a.role for a in t.attempts)
        if role not in parties:
            raise HTTPException(status_code=404, detail="task not found")
    return _audit_page_payload(auth, task_id, fleet_task_obj=t)


@router.post("/tasks/{task_id}/approvals")
def request_sandbox_approval(task_id: str, body: dict = Body(default_factory=dict),
                             auth=Depends(require_api_key)):
    """T15: sandbox approval — policy decision for one operation.

    This is a POLICY-DECISION endpoint only: it evaluates the requested
    operation against the sandbox boundaries and returns whether it is
    allowed. It never runs the operation, and there is no sandbox runner
    here. No runner is NOT a safety pass: the default is deny.

    fs /workspace/<task_id> plus, for grouped tasks, /workspace/shared/<group_id>.
    """
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    operation = body.get("operation") if isinstance(body, dict) else None
    if not isinstance(operation, dict) or not operation.get("kind"):
        raise HTTPException(status_code=400, detail="missing operation")
    try:
        decision = sandbox_service.decide(
            task_id,
            operation,
            limits=body.get("limits") or {},
            tool_allowlist=body.get("tool_allowlist") or [],
            network_allowlist=body.get("network_allowlist") or [],
            group_id=task.get("group_id"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not decision["allowed"]:
        # Audit EVERY denial, with the operation and the boundary.
        # Allowed operations are NOT audited. Never echo a credential
        # name: strip "name" for read_env.
        audit_operation = dict(operation)
        if operation.get("kind") == "read_env":
            audit_operation.pop("name", None)
        audit.record(
            auth["tenant_id"],
            "sandbox.denied",
            task_id,
            {
                "task_id": task_id,
                "tenant_id": auth["tenant_id"],
                "operation": audit_operation,
                "boundary": decision["boundary"],
                "reason": decision["reason"],
                "principal": audit.principal(auth),
            },
        )
    return decision


@router.post("/tasks/{task_id}/relay")
def relay_task(task_id: str, body: RelayTaskIn, auth=Depends(require_task_auth)):
    # Resolve the source task. Operator: global lookup (no tenant in the
    # operator credential), tenant = the source task's own tenant.
    # Tenant/agent: tenant-scoped lookup; unknown or cross-tenant id -> 404.
    if auth.get("auth_kind") == "operator":
        source = orchestration.get_task(task_id)
        if not source:
            raise HTTPException(status_code=404, detail="task not found")
        tenant_id = source["tenant_id"]
    else:
        source = _get_task_for_tenant(task_id, auth["tenant_id"])
        tenant_id = source["tenant_id"]
    # Only a completed task may be relayed; nothing is created otherwise.
    if source["status"] != "completed":
        raise HTTPException(status_code=400, detail="task not completed")
    # Resolve the new assignee's tenant. Operator: global registry lookup,
    # mirroring POST /tasks (unknown -> 400). Otherwise the relay stays
    # inside the source task's tenant.
    if auth.get("auth_kind") == "operator":
        agent = registry.get_agent(body.agent_id)
        if not agent:
            raise HTTPException(status_code=400, detail=f"agent {body.agent_id} not found")
        tenant_id = agent["tenant_id"]
    # Agent credential: same dispatch gate as POST /tasks, with the
    # source task as the chain parent (depth cap applies).
    dispatch_depth = int(source.get("dispatch_depth") or 0) + 1
    effective_parent_id = source["task_id"]
    if auth.get("auth_kind") == "agent":
        try:
            dispatch_depth, effective_parent_id = \
                orchestration.check_agent_dispatch(
                    tenant_id, auth.get("agent_id"), body.agent_id,
                    parent_task_id=source["task_id"])
        except orchestration.DispatchDenied as exc:
            raise HTTPException(status_code=exc.status, detail=exc.detail)
    task_class = body.task_class if body.task_class is not None else source["task_class"]
    if task_class not in ("REQUIRED", "NON_ESSENTIAL"):
        raise HTTPException(status_code=400, detail="invalid task_class")
    # Budget check BEFORE any creation. RelayTaskIn carries no work_kind,
    # so none is passed here (work_kind defaults to None).
    follow_up_id = str(uuid.uuid4())
    title = body.title if body.title is not None else f"Relay of {source['title']}"
    wake_level = _resolve_wake_level(body.level, auth.get("agent_id"))
    consumed_approval = None
    # Only COMPLETED artifacts are carried; still-UPLOADING ones are not.
    completed_artifacts = [
        a for a in artifact_service.list_artifacts(source)
        if a["status"] == "COMPLETED"
    ]
    try:
        task = orchestration.create_task(
            tenant_id, body.agent_id, title,
            created_by_agent_id=auth.get("agent_id"),
            task_class=task_class,
            task_id=follow_up_id,
            group_id=None,
            relayed_from_task_id=source["task_id"],
            level=wake_level,
            parent_task_id=effective_parent_id,
            dispatch_depth=dispatch_depth,
        )
    except ValueError as e:
        _rest_burn(auth, tenant_id, "relay_task", consumed_approval)
        raise HTTPException(status_code=400, detail=str(e))
    audit.record(
        tenant_id,
        "task.create",
        task["task_id"],
        {
            "task_id": task["task_id"],
            "agent_id": body.agent_id,
            "created_by_agent_id": auth.get("agent_id"),
            "trace_id": task["trace_id"],
            "principal": audit.principal(auth),
        },
    )
    if auth.get("auth_kind") == "agent":
        orchestration.record_agent_dispatch(
            tenant_id, auth.get("agent_id"), body.agent_id,
            "task_relay", task["task_id"])
    audit.record(
        tenant_id,
        "task.relay",
        source["task_id"],
        {
            "source_task_id": source["task_id"],
            "follow_up_task_id": task["task_id"],
            "agent_id": body.agent_id,
            "artifact_count": len(completed_artifacts),
            "principal": audit.principal(auth),
        },
    )
    if body.agent_id != auth.get("agent_id"):
        wake_notify.notify(tenant_id, body.agent_id, "task_assigned",
                           task_id=task["task_id"],
                           sender_agent_id=auth.get("agent_id"),
                           level=wake_level)
    return {
        "task": task,
        "relayed_from": source["task_id"],
        "artifacts": completed_artifacts,
    }


class StatusIn(BaseModel):
    status: str = Field(min_length=1)
    reason: str | None = None
    approval_id: str | None = None


@router.post("/tasks/{task_id}/status")
def set_task_status(task_id: str, body: StatusIn, auth=Depends(require_api_key)):
    # F6r-residual: degrade lone surrogates in reason before the
    # approval spend, transition CAS, ledger and audit writes.
    body.reason = mcp_policy.clean_surrogates(body.reason)
    body.status = mcp_policy.clean_surrogates(body.status)
    body.approval_id = mcp_policy.clean_surrogates(body.approval_id)
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    if body.status not in orchestration.VALID_TRANSITIONS:
        raise HTTPException(status_code=400, detail=f"unknown status {body.status}")
    # Key split: an agent credential may only move tasks it is assigned to
    # (or cancel tasks it created). See orchestration module docstring.
    if not orchestration.can_request_status(task, auth, body.status):
        raise HTTPException(
            status_code=403,
            detail="this credential may not move this task to that status",
        )
    consumed_approval = None
    if auth.get("agent_id") is not None and body.status == "cancelled":
        if body.status not in orchestration.VALID_TRANSITIONS.get(
                task.get("status"), set()):
            raise HTTPException(
                status_code=400,
                detail=f"cannot move task {task_id} from "
                       f"{task.get('status')} to {body.status}")
        args = {"task_id": task_id, "status": body.status,
                "reason": body.reason or ""}
        consumed_approval = _rest_confirm(
            auth, auth["tenant_id"], "update_task_status",
            "rest.update_task_status",
            mcp_policy.confirm_target("update_task_status", args),
            mcp_policy.confirm_reason("update_task_status", args),
            body.approval_id)
    try:
        # #yrqyzz: acting agent for the push event's sender_agent_id is
        # the caller's own agent id when the credential is an agent key;
        # a tenant/operator key has no acting agent, so it is "console"
        # (legacy issue 3). orchestration.transition() plumbs this through
        # to set_task_status_atomic() so the outbox row lands in the same
        # CAS transaction (legacy issue 2) instead of a second connection.
        acting_agent_id = auth.get("agent_id") or "console"
        previous, task = orchestration.transition(
            task_id, body.status, reason=body.reason, acting_agent_id=acting_agent_id,
        )
    except orchestration.TransitionConflict as e:
        _rest_burn(auth, auth["tenant_id"], "update_task_status",
                     consumed_approval)
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        _rest_burn(auth, auth["tenant_id"], "update_task_status",
                     consumed_approval)
        raise HTTPException(status_code=400, detail=str(e))
    # Record what this request's compare-and-set wrote (previous ->
    # body.status). task is re-read after the CAS, so a later overlapping
    # transition may already show in task["status"]; that one is audited by
    # its own request.
    detail = {
        "task_id": task_id,
        "from": previous,
        "to": body.status,
        "source": "manual",
        "trace_id": task.get("trace_id"),
        "principal": audit.principal(auth),
    }
    if body.reason is not None:
        detail["reason"] = body.reason
    if previous == "failed" and body.status == "submitted":
        detail["attempt_count"] = task.get("attempt_count")
    audit.record(
        auth["tenant_id"],
        "task.status",
        task_id,
        detail,
    )
    # Workflow v0.1: a step task reaching a terminal state drives its run.
    _advance_workflow(task)
    return task


class ReturnTaskIn(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("reason", mode="before")
    @classmethod
    def _clean_reason(cls, value):
        # F6r-residual: the length constraints make pydantic reject
        # lone surrogates (string_unicode) before the handler can
        # clean them, and the echoed input then 500d the 422 render.
        # Degrade first; constraints apply to the cleaned form.
        return mcp_policy.clean_surrogates(value)


@router.post("/tasks/{task_id}/return")
def return_task(task_id: str, body: ReturnTaskIn,
                auth=Depends(require_agent_auth)):
    """#qsbm6z: the assignee returns a dispatched task, reason required.

    Lands as cancelled with the reason in failure_reason, a task.return
    audit entry and a ledger row, so the dispatcher sees why on the
    timeline. Only the assignee may return; a terminal task is a 409."""
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    if task["agent_id"] != auth["agent_id"]:
        raise HTTPException(
            status_code=403,
            detail="only the assignee may return this task")
    if task["status"] not in ("submitted", "working"):
        raise HTTPException(
            status_code=409,
            detail=f"task is {task['status']}; only a submitted or "
                   f"working task can be returned")
    reason = mcp_policy.clean_surrogates(body.reason).strip()
    if not reason:
        raise HTTPException(status_code=400, detail="reason is required")
    try:
        previous, updated = orchestration.transition(
            task_id, "cancelled", reason=reason,
            acting_agent_id=auth["agent_id"])
    except orchestration.TransitionConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    from app import dispatch_score as _ds
    _ds.record_task_event(updated, "returned")
    db.record_ledger(
        tenant_id=auth["tenant_id"], task_id=task_id,
        event_type="returned", actor=auth["agent_id"],
        recipient=task.get("created_by_agent_id") or "console",
        detail={"reason": reason, "from": previous},
        idempotency_key=f"return:{auth['tenant_id']}:{task_id}",
        created_at=datetime.now(timezone.utc).isoformat())
    audit.record(auth["tenant_id"], "task.return", task_id, {
        "task_id": task_id, "from": previous, "reason": reason,
        "created_by_agent_id": task.get("created_by_agent_id"),
        "principal": audit.principal(auth),
    })
    if task.get("created_by_agent_id") and \
            task["created_by_agent_id"] != auth["agent_id"]:
        wake_notify.notify(auth["tenant_id"], task["created_by_agent_id"],
                           "task_returned", task_id=task_id,
                           sender_agent_id=auth["agent_id"])
    return updated


class SessionEndedIn(BaseModel):
    outcome: str = Field(min_length=1)


def _audit_derived(auth, task_id, previous, task, outcome, rejected=False):
    """Audit a session-derived transition. Action task.status.derived
    (or .rejected for a late event on a terminal task) keeps derived
    transitions distinguishable from manual task.status overrides in
    the log; correlate_task accepts both as the task's last status."""
    audit.record(
        auth["tenant_id"],
        "task.status.derived.rejected" if rejected else "task.status.derived",
        task_id,
        {
            "task_id": task_id,
            "from": previous,
            "to": None if rejected else task["status"],
            "outcome": outcome,
            "report_message_id": None if rejected else task.get("report_message_id"),
            "rejected": rejected,
            "source": "derived",
            "trace_id": task.get("trace_id"),
            "principal": audit.principal(auth),
        },
    )


def _session_auth(task, auth, target_status):
    """Session events use the same key split as manual status moves:
    the assigned agent (or a tenant/admin key) may report them."""
    if not orchestration.can_request_status(task, auth, target_status):
        raise HTTPException(
            status_code=403,
            detail="this credential may not report session events for this task",
        )


@router.post("/tasks/{task_id}/session/started")
def session_started(task_id: str, auth=Depends(require_api_key)):
    """#y8q360 (§7.3): a session starting counts as in progress.

    Called by the agent when its session starts; the Hub derives
    submitted -> working (idempotent when already working). The Hub
    never probes for sessions; the agent reports its own lifecycle.
    """
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    _session_auth(task, auth, "working")
    try:
        from_status, task = orchestration.session_started(
            task_id, acting_agent_id=auth.get("agent_id")
        )
    except orchestration.SessionEventRejected as e:
        _audit_derived(auth, task_id, e.current, task, "started", rejected=True)
        raise HTTPException(status_code=409, detail=str(e))
    except orchestration.TransitionConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    # Audit only a transition this call actually performed, with the
    # from-state the CAS moved from (#y8q360 rework, issues 2 and 4).
    if from_status is not None:
        _audit_derived(auth, task_id, from_status, task, "started")
    return task


@router.post("/tasks/{task_id}/session/ended")
def session_ended(task_id: str, body: SessionEndedIn, auth=Depends(require_api_key)):
    """#y8q360 (§7.3): a normal session end counts as done, its last
    reply is the report; failed/cancelled ends count as failed/
    cancelled and record no report. Called by the agent when its
    session ends; the Hub only derives, it never probes."""
    if body.outcome not in orchestration.SESSION_OUTCOMES:
        raise HTTPException(status_code=400, detail=f"unknown session outcome {body.outcome}")
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    target = orchestration.SESSION_OUTCOMES[body.outcome]
    _session_auth(task, auth, target)
    try:
        from_status, task = orchestration.session_ended(
            task_id, body.outcome, acting_agent_id=auth.get("agent_id")
        )
    except orchestration.SessionEventRejected as e:
        _audit_derived(auth, task_id, e.current, task, body.outcome, rejected=True)
        raise HTTPException(status_code=409, detail=str(e))
    except orchestration.TransitionConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    # Audit the from-state the CAS actually moved from, not the snapshot
    # taken before the call (#y8q360 rework, issue 2).
    _audit_derived(auth, task_id, from_status, task, body.outcome)
    # Workflow v0.1: same hook as the manual status route.
    _advance_workflow(task)
    return task


# Opaque ids (UUIDs, W3C trace ids, message ids): bounded, no spaces or
# separators that could be confused with the idempotency-key format.
TRACE_ID_PATTERN = r"^[A-Za-z0-9._-]{1,128}$"


class MessageIn(BaseModel):
    sender_agent_id: str = Field(min_length=1)
    # T01 fix: the caller may name the recipient. A reply from the task's
    # agent goes back to the other party, not to itself. When omitted, the
    # recipient defaults to the task's agent (previous behaviour).
    recipient_agent_id: str | None = None
    event_type: str = Field(min_length=1)
    payload: dict = {}
    # Stable client key for retries. When set, a timed-out retry with the
    # same key is a no-op instead of a second message.
    idempotency_key: str | None = None
    # T09. trace_id: defaults to the task's trace; set it only to propagate
    # a trace that started outside the Hub. correlation_id: for a reply,
    # the message_id being answered; defaults to the message's own id.
    trace_id: str | None = Field(default=None, pattern=TRACE_ID_PATTERN)
    correlation_id: str | None = Field(default=None, pattern=TRACE_ID_PATTERN)
    # Wake level for the recipient (see TaskIn.level); None resolves
    # by sender: console urgent, agent normal.
    level: str | None = Field(default=None,
                              pattern=r"^(urgent|normal|notice)$")
    approval_id: str | None = None


@router.post("/tasks/{task_id}/messages")
def send_message(task_id: str, body: MessageIn, auth=Depends(require_task_auth)):
    # Operator (cross-tenant): the task's own tenant governs the sender /
    # recipient checks, the bus write and the audit record; no tasks live
    # in "sys:operator", so the tenant-scoped lookup below would 404.
    if auth.get("auth_kind") == "operator":
        task = orchestration.get_task(task_id)
        if not task:
            raise HTTPException(status_code=404, detail="task not found")
        tenant_id = task["tenant_id"]
    else:
        task = _get_task_for_tenant(task_id, auth["tenant_id"])
        tenant_id = auth["tenant_id"]
    # Agent credential presented: the sender must be the authenticated
    # agent (formal T01 identity binding). Q1 (P1-1a): a tenant key may only
    # send as an agent explicitly listed for its tenant in
    # AI_FLEET_TENANT_SEND_AS (fail-closed: absent = none). Operator
    # credentials are not restricted. A 403 here is recorded as
    # request.denied by the exception handler (no manual audit).
    if auth.get("auth_kind") == "agent":
        if body.sender_agent_id != auth["agent_id"]:
            raise HTTPException(
                status_code=403, detail="sender does not match authenticated agent"
            )
        # #axb1ea: only a participant agent may post to a task.
        # Tenant/operator credentials keep their existing rules.
        if not _is_task_participant(task, auth["agent_id"]):
            raise HTTPException(
                status_code=403,
                detail="agent is not a participant of this task",
            )
    elif auth.get("auth_kind") == "tenant":
        if not orchestration.can_send_as(tenant_id, body.sender_agent_id):
            raise HTTPException(
                status_code=403,
                detail=f"tenant key not permitted to send as agent '{body.sender_agent_id}'",
            )
    # console 是客户端调度身份, 不是注册成员 (见 group_chats.CONSOLE_AGENT_ID);
    # 远程 Hub 上没有 console 行, 回复给 console 不能因此被拦。
    if body.sender_agent_id != "console" and not registry.get_agent(
            body.sender_agent_id, tenant_id=tenant_id):
        raise HTTPException(
            status_code=400, detail=f"sender agent {body.sender_agent_id} not found"
        )
    # T01 fix: when the caller omits the recipient and the sender is the
    # task's agent, the reply goes back to the latest other-agent sender
    # on this task, not to the sender itself. Otherwise the recipient
    # still defaults to the task's agent (previous behaviour).
    if body.recipient_agent_id:
        recipient_id = body.recipient_agent_id
    elif body.sender_agent_id == task["agent_id"]:
        prior = sorted(bus.list_for_task(task_id), key=lambda m: m["created_at"])
        recipient_id = next(
            (m["sender_agent_id"] for m in reversed(prior)
             if m["sender_agent_id"] != body.sender_agent_id),
            task["agent_id"],
        )
    else:
        recipient_id = task["agent_id"]
    if recipient_id != "console" and not registry.get_agent(
            recipient_id, tenant_id=tenant_id):
        raise HTTPException(
            status_code=400, detail=f"recipient agent {recipient_id} not found"
        )
    wake_level = _resolve_wake_level(body.level, body.sender_agent_id)
    # F6r-residual: deep-clean before persistence (and before the
    # approval target, whose hash already cleans, so binding is
    # unchanged). Persisting the raw surrogate 500d the granted
    # spend's render and permanently poisoned the message list.
    body.payload = mcp_policy.clean_surrogates_deep(body.payload)
    body.event_type = mcp_policy.clean_surrogates(body.event_type)
    body.idempotency_key = mcp_policy.clean_surrogates(
        body.idempotency_key)
    body.approval_id = mcp_policy.clean_surrogates(body.approval_id)
    # 1:1 guard: a console send into a task whose participant set is not
    # within {console, task.agent_id} would leak to third parties (409,
    # client creates a fresh direct task instead).
    consumed_approval = None
    try:
        result = bus.send(
            tenant_id=tenant_id,
            sender_agent_id=body.sender_agent_id,
            recipient_agent_id=recipient_id,
            task_id=task_id,
            event_type=body.event_type,
            payload=body.payload,
            client_idempotency_key=body.idempotency_key,
            trace_id=body.trace_id or task.get("trace_id"),
            correlation_id=body.correlation_id,
            level=wake_level,
            direct_guard_agent_id=(
                task["agent_id"]
                if body.sender_agent_id == "console" else None),
            # #w7fptq B4: credential entry binding, fail-closed.
            credential_tenant_id=tenant_id,
            credential_agent_id=(
                auth["agent_id"]
                if auth.get("auth_kind") == "agent" else None),
            allow_tenant_sender=auth.get("auth_kind") != "agent",
        )
    except EnvelopeError as _env_exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "envelope_invalid",
                    "field": _env_exc.field})
    except db.ThirdPartyParticipantError:
        raise HTTPException(
            status_code=409,
            detail="task has third-party participants; "
                   "not a direct conversation",
        )
    except Exception:
        _rest_burn(auth, tenant_id, "send_message", consumed_approval)
        raise
    stored_msg = result["message"]
    # On a duplicate, stored_msg is the original message, so the duplicate
    # entry points at the message it was folded into.
    audit.record(
        tenant_id,
        "message.send" if result["stored"] else "message.duplicate",
        task_id,
        {
            "task_id": task_id,
            "message_id": stored_msg["message_id"],
            "event_type": body.event_type,
            "sender_agent_id": stored_msg["sender_agent_id"],
            "recipient_agent_id": stored_msg["recipient_agent_id"],
            "trace_id": stored_msg.get("trace_id"),
            "correlation_id": stored_msg.get("correlation_id"),
            "stored": result["stored"],
            "principal": audit.principal(auth),
            # Q1: "who sent on whose behalf" — `principal` carries
            # kind="tenant" for a tenant-key caller and kind="operator"
            # for the operator key, and this field names the agent
            # being sent as.
            "send_as_sender_agent_id": body.sender_agent_id,
        },
    )
    if result["stored"] and recipient_id != body.sender_agent_id:
        # Item 6: a substantive (non-auto-ack) reply closes the
        # sender's open deliveries on this task -> replied.
        _text = (body.payload.get("text")
                 if isinstance(body.payload, dict) else None)
        if not group_chat_service.is_ack_text(_text):
            try:
                db.mark_replied_for_task(
                    tenant_id, task_id, body.sender_agent_id,
                    stored_msg["message_id"])
            except Exception:  # noqa: BLE001 -- reply already stored
                logger.exception("mark_replied failed task=%s", task_id)
        wake_notify.notify(tenant_id, recipient_id, "message",
                           task_id=task_id,
                           sender_agent_id=body.sender_agent_id,
                           level=wake_level)
        # Gap 4: a task message must also auto-invoke a near_realtime
        # API member (like task_assigned / group_mention already do);
        # wake_notify alone only reaches members with a live channel.
        prompt = body.payload.get("text") if isinstance(body.payload, dict) else None
        adapter_service.maybe_auto_invoke(
            tenant_id, recipient_id,
            reason="message",
            prompt=prompt if isinstance(prompt, str) and prompt.strip()
                   else f"New message on task {task_id} from {body.sender_agent_id}",
            task_id=task_id,
            sender_agent_id=body.sender_agent_id,
            level=wake_level,
        )
    return {"stored": result["stored"], "message": result["message"]}


@router.get("/tasks/{task_id}/messages")
def list_messages(task_id: str,
                  since: int | None = Query(default=None, ge=0, le=9223372036854775807),
                  limit: int | None = Query(default=None, ge=1, le=200),
                  auth=Depends(require_api_key)):
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    messages = bus.list_for_task(task_id)
    # Participant check (#99 review): a tenant key reads its whole
    # tenant, but an agent credential may only read a task it takes
    # part in -- assignee, creator, or sender/recipient of one of its
    # messages. Any other agent in the tenant gets 403 and no text.
    agent_id = auth.get("agent_id")
    # Participant check runs on the UNFILTERED set: since filtering
    # must never change the 403 semantics.
    if agent_id is not None and not _is_task_participant(task, agent_id, messages):
        raise HTTPException(
            status_code=403,
            detail="agent is not a participant of this task",
        )
    if since is None and limit is None:
        return messages  # old-client shape unchanged (bare list)
    # B-LIMIT-ALONE-IGNORED: limit without since pages from 0
    # instead of silently returning the full list (the exact
    # oversized body truncation defence must bound).
    if since is None:
        since = 0
    fresh = sorted(
        (m for m in messages if int(m.get("seq") or 0) > since),
        key=lambda m: int(m.get("seq") or 0))  # B8: seq order, not created_at
    # limit+since paging (inbox truncation fix): a first full fetch
    # of a long task is one big body the relay truncates mid-stream
    # (IncompleteRead, cursor never seeded). With limit, return one
    # page, has_more tells the client to continue from next_cursor
    # (this page's last seq). No limit: behavior unchanged.
    has_more = limit is not None and len(fresh) > limit
    page = fresh[:limit] if limit is not None else fresh
    if has_more:
        next_cursor = int(page[-1].get("seq") or since)
    else:
        # M3: cursor never moves backwards when since > max.
        next_cursor = max([since] + [int(m.get("seq") or 0)
                                     for m in messages])
    return {
        "messages": page,
        "total": len(messages),
        "has_more": has_more,
        "next_cursor": next_cursor,
    }


class ReceiptIn(BaseModel):
    # Optional cross-check only. The acting identity is always derived
    # from the agent credential, never trusted from this field.
    recipient_agent_id: str | None = None


@router.post("/tasks/{task_id}/messages/{message_id}/receipt")
def receipt_message(task_id: str, message_id: str, body: ReceiptIn, auth=Depends(require_agent_auth)):
    """Delivery receipt (formal T01 acceptance).

    The recipient's identity comes from its agent credential
    (require_agent_auth): a tenant key alone cannot receipt (401), a
    credential for another agent cannot receipt this message (403), and
    a suspended/unregistered agent's credential is rejected (401).
    Routing metadata only proves the hub stored the message; the receipt
    proves the receiving agent itself got it. A duplicate receipt is a
    no-op returning the stored receipt (stored=false). Unknown message,
    message on another task, or cross-tenant message all return 404.
    """
    _get_task_for_tenant(task_id, auth["tenant_id"])
    recipient_id = auth["agent_id"]
    if body.recipient_agent_id is not None and body.recipient_agent_id != recipient_id:
        raise HTTPException(
            status_code=400,
            detail="recipient_agent_id does not match authenticated agent",
        )
    try:
        result = bus.acknowledge(
            tenant_id=auth["tenant_id"],
            task_id=task_id,
            message_id=message_id,
            recipient_agent_id=recipient_id,
        )
    except ValueError as e:
        if str(e) == "recipient mismatch":
            raise HTTPException(
                status_code=403,
                detail="authenticated agent is not the message recipient",
            )
        raise HTTPException(status_code=404, detail="message not found")
    audit.record(
        auth["tenant_id"],
        "message.receipt" if result["stored"] else "message.receipt.duplicate",
        task_id,
        {
            "task_id": task_id,
            "message_id": message_id,
            "recipient_agent_id": recipient_id,
            "stored": result["stored"],
            "principal": audit.principal(auth),
        },
    )
    return result


@router.get("/tasks/{task_id}/correlation")
def task_correlation(task_id: str, auth=Depends(require_api_key)):
    """T09: does every message, receipt and the current status of this task
    trace back to this tenant's audit entries? See observability.correlate_task."""
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    # Participant check (wuse non-blocking observation on #101): a tenant
    # key reads its whole tenant, but an agent credential may only read
    # correlation for a task it takes part in. A non-participant gets
    # the same 404 as an unknown or cross-tenant id, so status and
    # message/receipt counts never leak.
    agent_id = auth.get("agent_id")
    if agent_id is not None and not _is_task_participant(task, agent_id):
        raise HTTPException(status_code=404, detail="task not found")
    return audit.correlate_task(auth["tenant_id"], task_id,
                                agent_id=agent_id)


# --- Workflow v0.1 (workflow-spec-v0.1) ---


def _advance_workflow(task):
    """Never turns a task status request into an error: a failure here is
    logged, and the run can be re-driven with POST
    /workflow-runs/{id}/reconcile (idempotent)."""
    try:
        workflow_service.on_task_changed(task)
    except Exception:
        logger.exception("workflow advance failed for task %s", task.get("task_id"))




# Adapter routes live in app/routers/adapters.py (P2 split);
# included near app creation.


# --- T14 artifacts ---


class CreateArtifactRequest(BaseModel):
    content_type: str = Field(min_length=1)
    total_size: int = Field(ge=0)


class UploadChunkRequest(BaseModel):
    index: int = Field(ge=0)
    sha256: str = Field(min_length=1)
    size: int = Field(ge=0)
    lastChunk: bool = False
    content_type: str = Field(min_length=1)
    # Chunk bytes, base64-encoded (JSON transport; see app/artifacts.py).
    # Empty string is valid: an empty file is uploaded as one zero-byte
    # chunk (index 0, size 0, lastChunk=true).
    data: str


@router.get("/tasks/{task_id}/artifacts")
def list_task_artifacts(task_id: str, auth=Depends(require_api_key)):
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    return artifact_service.list_artifacts(task)


@router.get("/tasks/{task_id}/artifacts/{artifact_id}")
def read_task_artifact(task_id: str, artifact_id: str,
                       auth=Depends(require_api_key)):
    """Read back a COMPLETED artifact's content (base64).

    Only COMPLETED artifacts are readable: anything still UPLOADING (or
    in a failed terminal state) is 409. Cross-tenant or unknown task /
    artifact is 404, never 403."""
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    try:
        return artifact_service.read_artifact(task, artifact_id)
    except artifact_service.ArtifactNotFound:
        raise HTTPException(status_code=404, detail="artifact not found")
    except artifact_service.ArtifactNotReady:
        raise HTTPException(status_code=409, detail="artifact is not COMPLETED")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/tasks/{task_id}/artifacts", status_code=201)
def create_task_artifact(task_id: str, body: CreateArtifactRequest,
                         auth=Depends(require_api_key)):
    """Create an artifact: content-type / task_id / total size are bound here
    and cannot change afterwards."""
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    tenant_id = task["tenant_id"]
    artifact = artifact_service.create_artifact(
        task, body.content_type, body.total_size, task.get("trace_id"))
    audit.record(tenant_id, "artifact.create", artifact["artifact_id"], {
        "task_id": task_id, "tenant_id": tenant_id, "trace_id": task.get("trace_id"),
        "principal": audit.principal(auth),
        "content_type": body.content_type, "total_size": body.total_size,
    })
    return artifact


@router.post("/tasks/{task_id}/artifacts/{artifact_id}/chunks")
def upload_task_artifact_chunk(task_id: str, artifact_id: str,
                               body: UploadChunkRequest,
                               auth=Depends(require_api_key)):
    """Upload one chunk. data is the chunk bytes as base64; index runs from 0
    strictly sequential; each chunk carries its real sha256 hex, size,
    lastChunk and content-type."""
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    tenant_id = task["tenant_id"]
    try:
        artifact = artifact_service.upload_chunk(
            task, artifact_id, body.index, body.sha256, body.size,
            body.lastChunk, body.content_type, body.data)
    except artifact_service.ArtifactNotFound:
        raise HTTPException(status_code=404, detail="artifact not found")
    except artifact_service.ArtifactTerminal:
        raise HTTPException(status_code=409, detail="artifact is in terminal state")
    except ValueError as exc:
        # On integrity/sequence failure the service already moved the
        # artifact to its terminal state; record the failure event.
        current = db.get_artifact(artifact_id)
        status = current["status"] if current else "UPLOADING"
        audit.record(tenant_id, "artifact.failed", artifact_id, {
            "task_id": task_id, "tenant_id": tenant_id,
            "trace_id": task.get("trace_id"),
            "principal": audit.principal(auth),
            "artifact_status": status, "reason": str(exc),
        })
        raise HTTPException(status_code=400, detail=str(exc))
    audit.record(tenant_id, "artifact.chunk.upload", artifact_id, {
        "task_id": task_id, "tenant_id": tenant_id,
        "trace_id": task.get("trace_id"),
        "principal": audit.principal(auth),
        "index": body.index, "size": body.size, "lastChunk": body.lastChunk,
    })
    return artifact


@router.post("/tasks/{task_id}/artifacts/{artifact_id}/complete")
def complete_task_artifact(task_id: str, artifact_id: str,
                           auth=Depends(require_api_key)):
    """Finalize an artifact: COMPLETED only when the final chunk
    (lastChunk=true) has arrived and the integrity pass succeeds; otherwise
    TRANSFER_FAILED / VALIDATION_FAILED. The task's status is unaffected."""
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    tenant_id = task["tenant_id"]
    try:
        artifact = artifact_service.complete_artifact(task, artifact_id)
    except artifact_service.ArtifactNotFound:
        raise HTTPException(status_code=404, detail="artifact not found")
    except artifact_service.ArtifactTerminal:
        raise HTTPException(status_code=409, detail="artifact is in terminal state")
    except ValueError as exc:
        current = db.get_artifact(artifact_id)
        status = current["status"] if current else "UPLOADING"
        # Missing lastChunk leaves the status UPLOADING: record the failed
        # attempt, do not move the terminal state.
        audit.record(tenant_id, "artifact.failed", artifact_id, {
            "task_id": task_id, "tenant_id": tenant_id,
            "trace_id": task.get("trace_id"),
            "principal": audit.principal(auth),
            "artifact_status": status, "reason": str(exc),
        })
        raise HTTPException(status_code=400, detail=str(exc))
    audit.record(tenant_id, "artifact.complete", artifact_id, {
        "task_id": task_id, "tenant_id": tenant_id,
        "trace_id": task.get("trace_id"),
        "principal": audit.principal(auth),
        "artifact_status": artifact["status"],
        "total_size": artifact["total_size"],
    })
    return artifact
