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


from app.routers.tasks import *  # noqa
from app.routers.tasks import (  # noqa: F401
    _audit_task_create,
    _is_task_participant,
    _rest_confirm,
    _validate_task_project,
)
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
