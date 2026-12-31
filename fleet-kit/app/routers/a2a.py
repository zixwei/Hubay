"""A2A routes (main.py split, move-only).

Moved verbatim from app/main.py: GET /a2a/agents,
POST /a2a/dispatch, GET /a2a/tasks/{task_id}/result,
POST /a2a/push/{task_id} (4 routes). TaskIn/create_task come
from routers.tasks (the dispatch thin wrapper calls the same
create_task as POST /tasks); _console_envelope from
routers.agents. Services imported under the same aliases
main.py uses. See docs/code-map.md.
"""
import logging


from fastapi import APIRouter
from fastapi import Body, Depends, HTTPException, Query, Request

from app import a2a_push
from app import observability as audit
from app import registry
from app import storage as db
from app.identity import require_agent_auth, require_api_key, require_task_auth, require_tenant_auth
from app.messaging.bus import bus
from app.routers.agents import _console_envelope, _with_response_tier
from app.routers.tasks import TaskIn, create_task
from app.routers.tasks import _is_task_participant
from app.task_lookup import _get_task_for_tenant

router = APIRouter()
logger = logging.getLogger("agent_fleet_hub")


# --- A2A internal (2026-12-22): discovery / dispatch / result between
# agents already connected to this Hub. Internal only: no public
# .well-known card, no dispatch to external agents. Every surface is
# tenant-scoped from auth; cross-tenant and non-participant reads are
# the same 404 as an unknown id, so existence never leaks.

@router.get("/a2a/agents")
def a2a_discover_agents(capability: str | None = Query(default=None),
                        available: bool = Query(default=False),
                        auth=Depends(require_api_key)):
    """Internal discovery: tenant agents, optionally filtered by one
    exact capability tag, merged with Agent Card verification state
    and registry presence. ``dispatchable`` is the lifecycle gate the
    dispatch path enforces (Active only); presence (online/offline/
    lease_expired) is reported for choice, never as a dispatch gate --
    an offline Active agent still queues and can be woken.
    ``available=true`` keeps only dispatchable agents."""
    wanted = None
    if capability is not None:
        try:
            wanted = registry.validate_capabilities([capability])[0]
        except (ValueError, IndexError):
            raise HTTPException(status_code=400,
                                detail="invalid_capability")
    out = []
    for agent in registry.list_agents(tenant_id=auth["tenant_id"]):
        caps = agent.get("capabilities") or []
        if wanted is not None and wanted not in caps:
            continue
        dispatchable = agent.get("status") == "Active"
        if available and not dispatchable:
            continue
        stored = db.get_agent_card(agent["agent_id"])
        card = None
        if stored is not None and stored.get("tenant_id") == auth["tenant_id"]:
            card = {
                "verification_state": stored.get("verification_state"),
                "reason": stored.get("reason"),
            }
        out.append({
            "agent_id": agent["agent_id"],
            "name": agent.get("name"),
            "vendor": agent.get("vendor"),
            "product": agent.get("product"),
            "status": agent.get("status"),
            "capabilities": caps,
            "can_dispatch": bool(agent.get("can_dispatch", True)),
            "dispatchable": dispatchable,
            "presence": agent.get("presence") or "offline",
            "presence_state": agent.get("presence_state")
            or agent.get("presence") or "offline",
            "last_seen_at": agent.get("last_seen_at"),
            "card": card,
        })
    return {"agents": out}


@router.post("/a2a/dispatch")
def a2a_dispatch(body: TaskIn, request: Request,
                 auth=Depends(require_task_auth)):
    """Internal dispatch: thin wrapper over POST /tasks create_task,
    so can_dispatch / rate limit / chain depth / budget / idempotency
    gates are exactly the same and never bypassed."""
    task = create_task(body, request, auth)
    return {
        "task_id": task["task_id"],
        "agent_id": task.get("agent_id"),
        "created_by_agent_id": task.get("created_by_agent_id"),
        "status": task.get("status"),
        "correlation_id": task.get("trace_id"),
        "trace_id": task.get("trace_id"),
        "stored": task.get("stored", True),
        "task": task,
    }


@router.get("/a2a/tasks/{task_id}/result")
def a2a_task_result(task_id: str,
                    correlation_id: str | None = Query(default=None),
                    auth=Depends(require_api_key)):
    """Internal result: latest task.result message on the task,
    optionally pinned to one correlation_id. Tenant key reads its
    tenant; an agent credential only a task it participates in."""
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    messages = bus.list_for_task(task_id)
    agent_id = auth.get("agent_id")
    if agent_id is not None and not _is_task_participant(
            task, agent_id, messages):
        raise HTTPException(status_code=404, detail="task not found")
    results = [m for m in messages
               if m.get("event_type") == "task.result"
               and (correlation_id is None
                    or m.get("correlation_id") == correlation_id)]
    if not results:
        raise HTTPException(status_code=404, detail="result not found")
    latest = max(results, key=lambda m: m.get("created_at") or "")
    return {
        "task_id": task_id,
        "status": task.get("status"),
        "correlation_id": latest.get("correlation_id"),
        "result": latest,
    }


@router.post("/a2a/push/{task_id}", status_code=202)
def a2a_push_notification(
    task_id: str,
    request: Request,
    body: dict | None = Body(default=None),
):
    """Accept an A2A v1.0.1 TaskPushNotificationConfig push.

    Order (frozen spec):
    1. task missing -> 404, no side effects.
    2. no push config registered -> 400, no side effects; audited manually
       (the global denial handler only auto-audits 401/403/404/409/429).
    3. config tenant_id != task tenant_id -> 404, no side effects.
    4. Authorization header != config scheme/credential -> 401, no side effects.
    5. all pass -> 202 {"accepted": True}, audited as accepted.
    No X-API-Key dependency, no JWS check (a valid native A2A push must
    NOT be rejected for lacking JWS). The body is accepted and ignored.
    """
    task = db.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="task not found")
    tenant_id = task["tenant_id"]
    trace_id = task.get("trace_id")
    push_config = db.get_push_config(task_id)
    if push_config is None:
        audit.record(
            tenant_id,
            "a2a.push.rejected",
            task_id,
            {
                "task_id": task_id,
                "tenant_id": tenant_id,
                "trace_id": trace_id,
                "principal": "a2a-push:unregistered",
                "reason": "unregistered_push_config",
            },
        )
        raise HTTPException(
            status_code=400, detail="no push config registered for task"
        )
    if push_config["tenant_id"] != tenant_id:
        raise HTTPException(status_code=404, detail="task not found")
    authorization = request.headers.get("Authorization")
    accepted, status_code, reason = a2a_push.decide_push(authorization, push_config)
    if not accepted:
        raise HTTPException(status_code=status_code, detail=reason)
    audit.record(
        tenant_id,
        "a2a.push.accepted",
        task_id,
        {
            "task_id": task_id,
            "tenant_id": tenant_id,
            "trace_id": trace_id,
            "principal": f"a2a-push:{push_config['auth_scheme']}",
            "push_config_url": push_config["url"],
        },
    )
    # #yrqyzz: metadata-only outbox write, independent transaction (legacy
    # issue 2's named exception -- A2A acceptance has no business DB write
    # to ride along with; see app/events.py module docstring). No body, no
    # credential, no push_config_url in the payload, per design §1.3.
    db.insert_hub_event_standalone(
        tenant_id=tenant_id,
        task_id=task_id,
        event_type="task.a2a_push_received",
        envelope=_console_envelope(
            tenant_id=tenant_id,
            task_id=task_id,
            event_type="task.a2a_push_received",
            payload={
                "task_id": task_id,
                "auth_scheme": push_config["auth_scheme"],
                "accepted_at": db.now_iso(),
            },
        ),
    )
    return {"accepted": True}
