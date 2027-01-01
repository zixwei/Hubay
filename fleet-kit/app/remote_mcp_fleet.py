"""Inbox, delivery ACK, ledger, and nine-state Fleet tools for Remote MCP.

Extracted into a dedicated domain module so remote_mcp.py stays focused and
both Docker (COPY app ./app) and the Windows installer payload
(build_hub_payload.ps1 recursive fleet-kit\\app copy) package it automatically
with zero extra dependencies.
"""
from __future__ import annotations

from fastapi import HTTPException

from app import fleet as fleet_service
from app import ledger as ledger_service
from app import observability as audit
from app import orchestration as orchestrator
from app import room_ops as room_ops_service
from app import storage as db
from app.messaging.bus import bus
from app.observability import metrics as metrics_service
from octopus.fleet import FleetError

OPEN_TASK_STATUSES = ("submitted", "working")


def _s(args: dict, key: str, default: str = "") -> str:
    val = args.get(key)
    if val is None:
        return default
    if not isinstance(val, str):
        raise ValueError(f"{key} must be a string")
    return val.strip()


def _i(args: dict, key: str, default: int) -> int:
    val = args.get(key, default)
    if val is None:
        return default
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"{key} must be an integer")
    return val


def _b(args: dict, key: str, default: bool = False) -> bool:
    val = args.get(key, default)
    if val is None:
        return default
    if not isinstance(val, bool):
        raise ValueError(f"{key} must be a boolean")
    return val


def _str_list(args: dict, key: str) -> list[str]:
    val = args.get(key)
    if val is None:
        return []
    if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
        raise ValueError(f"{key} must be a list of strings")
    return [x.strip() for x in val if x.strip()]


def _require_agent(auth: dict) -> str:
    agent_id = auth.get("agent_id")
    if not agent_id:
        raise HTTPException(
            status_code=403,
            detail="agent credential required for this MCP tool",
        )
    return agent_id


def _is_task_participant(task: dict, agent_id: str, messages=None) -> bool:
    if db.is_group_chat_task(task["task_id"]):
        return (
            agent_id == task["agent_id"]
            or db.is_group_chat_task_member(task["task_id"], agent_id)
        )
    if agent_id in (task.get("agent_id"), task.get("created_by_agent_id")):
        return True
    if messages is None:
        messages = bus.list_for_task(task["task_id"])
    return any(
        agent_id in (m.get("sender_agent_id"), m.get("recipient_agent_id"))
        for m in messages
    )


def _fleet_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except fleet_service.FleetNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except fleet_service.FleetForbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (fleet_service.FleetConflict, FleetError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _fleet_audit(auth: dict, action: str, target: str, detail: dict | None = None) -> None:
    payload = {"principal": audit.principal(auth)}
    payload.update(detail or {})
    correlation_id = metrics_service.validate_correlation_id(
        target if isinstance(target, str) else None
    )
    if correlation_id is None:
        correlation_id = metrics_service.validate_correlation_id(
            payload.get("attempt_id")
        )
    if correlation_id is not None:
        payload.setdefault("correlation_id", correlation_id)
        metrics_service.bind_correlation_id(correlation_id)
    audit.record(auth["tenant_id"], action, target, payload)


FLEET_TOOLS_SPEC = [
    {
        "name": "list_tasks",
        "description": (
            "List tasks visible to the authenticated agent (inbox view) or tenant. "
            "Pass status='open' for submitted/working tasks, and include_messages=true "
            "to fetch recent task messages in one call."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "description": "Optional filter: 'open' (submitted+working) or an exact task status.",
                },
                "limit": {"type": "integer", "default": 50},
                "include_messages": {"type": "boolean", "default": False},
                "messages_limit": {"type": "integer", "default": 20},
                "query": {"type": "string"},
            },
        },
    },
    {
        "name": "ack_delivery",
        "description": "Idempotently ACK an inbox delivery addressed to the authenticated agent.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "delivery_id": {"type": "string"},
            },
            "required": ["delivery_id"],
        },
    },
    {
        "name": "task_ledger",
        "description": (
            "Read the full audit/delivery ledger chain for one Hub task or P0 Fleet card "
            "(set fleet=true for a P0 Fleet board card)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "fleet": {"type": "boolean", "default": False},
            },
            "required": ["task_id"],
        },
    },
    {
        "name": "fleet_board",
        "description": "Read the nine-state P0 Fleet coordination board (tasks, leases, handoff snapshots).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "fleet_claim",
        "description": "Claim an open or handed-off P0 Fleet task card as the authenticated agent.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "lease_minutes": {"type": "integer", "default": 60},
                "expected_version": {"type": "integer"},
                "restatement": {"type": "string"},
                "instruction_version": {"type": "integer"},
            },
            "required": ["task_id"],
        },
    },
    {
        "name": "fleet_handoff",
        "description": (
            "Hand off a P0 Fleet task card to a designated next agent (status -> pending_handoff) "
            "with a structured goal/acceptance/next_steps snapshot."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "to": {"type": "string"},
                "goal": {"type": "string"},
                "acceptance": {"type": "array", "items": {"type": "string"}},
                "next_steps": {"type": "array", "items": {"type": "string"}},
                "done": {"type": "array", "items": {"type": "string"}},
                "blocker": {"type": "string"},
                "note": {"type": "string"},
            },
            "required": ["task_id", "to", "goal", "acceptance", "next_steps"],
        },
    },
    {
        "name": "fleet_deliver",
        "description": "Deliver a claimed P0 Fleet attempt into review (status -> in_review).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "attempt_id": {"type": "string"},
                "output_ref": {"type": "string"},
                "head": {"type": "string"},
            },
            "required": ["attempt_id", "output_ref"],
        },
    },
    {
        "name": "fleet_review",
        "description": (
            "Accept or return an in_review P0 Fleet task card (dispatcher/reviewer only; "
            "executors cannot self-approve)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "accept": {"type": "boolean"},
                "note": {"type": "string"},
                "head": {"type": "string"},
                "instruction_version": {"type": "integer"},
            },
            "required": ["task_id", "accept"],
        },
    },
]

FLEET_TOOL_POLICIES = {
    "list_tasks": ("octopus:read", True, False, True, False),
    "ack_delivery": ("octopus:write", False, False, True, False),
    "task_ledger": ("octopus:read", True, False, True, False),
    "fleet_board": ("octopus:read", True, False, True, False),
    "fleet_claim": ("octopus:write", False, False, False, False),
    "fleet_handoff": ("octopus:write", False, False, False, False),
    "fleet_deliver": ("octopus:write", False, False, False, False),
    "fleet_review": ("octopus:write", False, False, False, False),
}

FLEET_OUTPUT_PROPERTIES = {
    "list_tasks": {
        "tasks": {"type": "array", "items": {"type": "object"}},
        "count": {"type": "integer"},
    },
    "ack_delivery": {
        "stored": {"type": "boolean"},
        "delivery": {"type": "object"},
    },
    "task_ledger": {
        "task_id": {"type": "string"},
        "ledger": {"type": "array", "items": {"type": "object"}},
        "deliveries": {"type": "array", "items": {"type": "object"}},
    },
    "fleet_board": {
        "tasks": {"type": "array", "items": {"type": "object"}},
    },
    "fleet_claim": {
        "attempt_id": {"type": "string"},
        "task": {"type": "object"},
    },
    "fleet_deliver": {
        "attempt_id": {"type": "string"},
        "in_review": {"type": "boolean"},
        "stale": {"type": "boolean"},
    },
}


def call_fleet_tool(name: str, args: dict, auth: dict) -> dict | None:
    """Execute one of the 8 inbox/Fleet tools, or return None if unhandled."""
    tenant_id = auth["tenant_id"]
    caller_agent = auth.get("agent_id")

    if name == "list_tasks":
        limit = max(1, min(_i(args, "limit", 50), 200))
        status_filter = _s(args, "status")
        include_messages = _b(args, "include_messages", False)
        msg_limit = max(1, min(_i(args, "messages_limit", 20), 100))
        query = _s(args, "query") or None
        # Status filter runs in SQL before LIMIT, so completed tasks
        # filling the newest page cannot crowd older open tasks out.
        statuses = (
            OPEN_TASK_STATUSES
            if status_filter == "open"
            else (status_filter,)
            if status_filter
            else None
        )
        rows = orchestrator.list_tasks(
            tenant_id,
            participant_agent_id=caller_agent,
            limit=limit,
            query=query,
            statuses=statuses,
        )
        items = []
        for row in rows:
            item = dict(row)
            item.pop("_cursor", None)
            if status_filter == "open" and item.get("status") not in OPEN_TASK_STATUSES:
                continue
            if status_filter and status_filter != "open" and item.get("status") != status_filter:
                continue
            if include_messages:
                msgs = bus.list_for_task(item["task_id"])
                item["messages"] = msgs[-msg_limit:]
            items.append(item)
        return {"tasks": items, "count": len(items)}

    if name == "ack_delivery":
        agent_id = _require_agent(auth)
        delivery_id = _s(args, "delivery_id")
        if not delivery_id:
            raise ValueError("delivery_id is required")
        try:
            delivery, first = ledger_service.ack(tenant_id, delivery_id, agent_id)
        except ValueError as exc:
            raise HTTPException(
                status_code=403,
                detail="authenticated agent is not the delivery recipient",
            ) from exc
        if delivery is None:
            raise HTTPException(status_code=404, detail="delivery not found")
        audit.record(
            tenant_id,
            "delivery.ack" if first else "delivery.ack.duplicate",
            delivery["task_id"],
            {
                "delivery_id": delivery_id,
                "stored": first,
                "principal": audit.principal(auth),
            },
        )
        return {
            "stored": first,
            "delivery": room_ops_service.with_send_state(delivery),
        }

    if name == "task_ledger":
        task_id = _s(args, "task_id")
        if not task_id:
            raise ValueError("task_id is required")
        is_fleet = _b(args, "fleet", False)
        if is_fleet:
            board = fleet_service.read_board(tenant_id)
            card = board.tasks.get(task_id)
            if card is None:
                raise HTTPException(status_code=404, detail="task not found")
            if caller_agent is not None:
                role = caller_agent.strip().lower()
                parties = {card.dispatcher, card.reviewer, card.assignee, card.holder}
                parties.update(a.role for a in card.attempts)
                if role not in parties:
                    raise HTTPException(status_code=404, detail="task not found")
        else:
            task = db.get_task(task_id)
            if not task or task.get("tenant_id") != tenant_id:
                raise HTTPException(status_code=404, detail="task not found")
            if caller_agent is not None and not _is_task_participant(task, caller_agent):
                raise HTTPException(status_code=404, detail="task not found")
        return {
            "task_id": task_id,
            "ledger": db.list_task_ledger(tenant_id, task_id),
            "deliveries": db.list_deliveries(tenant_id, task_id=task_id),
        }

    if name == "fleet_board":
        return fleet_service.board_view(tenant_id)

    if name == "fleet_claim":
        _require_agent(auth)
        task_id = _s(args, "task_id")
        if not task_id:
            raise ValueError("task_id is required")
        lease_minutes = _i(args, "lease_minutes", 60)
        expected_version = args.get("expected_version")
        if expected_version is not None:
            expected_version = _i(args, "expected_version", 0)
        restatement = _s(args, "restatement") or None
        instruction_version = args.get("instruction_version")
        if instruction_version is not None:
            instruction_version = _i(args, "instruction_version", 0)
        attempt_id = _fleet_call(
            fleet_service.claim,
            tenant_id,
            auth,
            task_id,
            lease_minutes,
            expected_version,
            restatement=restatement,
            instruction_version=instruction_version,
        )
        _fleet_audit(auth, "fleet.claim", attempt_id, {"task_id": task_id})
        return {
            "attempt_id": attempt_id,
            "task": fleet_service.task_view(
                fleet_service.read_board(tenant_id).tasks[task_id]
            ),
        }

    if name == "fleet_handoff":
        task_id = _s(args, "task_id")
        to_agent = _s(args, "to")
        goal = _s(args, "goal")
        acceptance = _str_list(args, "acceptance")
        next_steps = _str_list(args, "next_steps")
        done = _str_list(args, "done")
        blocker = _s(args, "blocker")
        note = _s(args, "note")
        if not task_id or not to_agent or not goal or not acceptance or not next_steps:
            raise ValueError(
                "task_id, to, goal, acceptance, and next_steps are required"
            )
        snapshot: dict = {
            "goal": goal,
            "acceptance": acceptance,
            "next_steps": next_steps,
        }
        if done:
            snapshot["done"] = done
        if blocker:
            snapshot["blocker"] = blocker
        _fleet_call(
            fleet_service.handoff,
            tenant_id,
            auth,
            task_id,
            to_agent,
            snapshot,
            note,
        )
        _fleet_audit(auth, "fleet.handoff", task_id, {"to": to_agent})
        return fleet_service.task_view(
            fleet_service.read_board(tenant_id).tasks[task_id],
            db.list_fleet_task_links(tenant_id),
        )

    if name == "fleet_deliver":
        _require_agent(auth)
        attempt_id = _s(args, "attempt_id")
        output_ref = _s(args, "output_ref")
        head = _s(args, "head") or None
        if not attempt_id or not output_ref:
            raise ValueError("attempt_id and output_ref are required")
        accepted = _fleet_call(
            fleet_service.deliver,
            tenant_id,
            auth,
            attempt_id,
            output_ref,
            head=head,
        )
        _fleet_audit(auth, "fleet.deliver", attempt_id, {"in_review": accepted})
        return {
            "attempt_id": attempt_id,
            "in_review": accepted,
            "stale": not accepted,
        }

    if name == "fleet_review":
        task_id = _s(args, "task_id")
        if not task_id:
            raise ValueError("task_id is required")
        if "accept" not in args or not isinstance(args.get("accept"), bool):
            raise ValueError("accept (boolean) is required")
        accept = args["accept"]
        note = _s(args, "note")
        head = _s(args, "head") or None
        instruction_version = args.get("instruction_version")
        if instruction_version is not None:
            instruction_version = _i(args, "instruction_version", 0)
        _fleet_call(
            fleet_service.review,
            tenant_id,
            auth,
            task_id,
            accept,
            note,
            head=head,
            instruction_version=instruction_version,
        )
        _fleet_audit(auth, "fleet.review", task_id, {"accept": accept})
        return fleet_service.task_view(
            fleet_service.read_board(tenant_id).tasks[task_id],
            db.list_fleet_task_links(tenant_id),
        )

    return None
