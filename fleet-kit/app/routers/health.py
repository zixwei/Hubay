"""Health + bootstrap routes (main.py split, move-only).

Moved verbatim from app/main.py: GET /health + GET /bootstrap
(2 routes). _CARDS_HEALTH singleton was extracted to
app/cards_runtime.py (single source, main.py imports the same
object); _with_response_tier comes from routers.agents and
_with_participants_batch from routers.tasks, as main.py used
them. Services imported under the same aliases main.py uses,
so the existing monkeypatch surface keeps affecting these
routes. See docs/code-map.md.
"""
import logging
import os
import re

from fastapi import APIRouter
from fastapi import Body, Depends, HTTPException, Query, Request

from app import group_chats as group_chat_service
from app import orchestration
from app import registry
from app import room_ops as room_ops_service
from app import storage as db
from app.cards_runtime import _CARDS_CONFIRM, _CARDS_HEALTH
from app.identity import require_agent_auth, require_api_key, require_task_auth, require_tenant_auth
from app.observability import metrics as metrics_service
from app.routers.agents import _console_envelope, _with_response_tier
from app.routers.tasks import _with_participants_batch

router = APIRouter()
logger = logging.getLogger("agent_fleet_hub")


@router.get("/health")
async def health():
    # Additive deploy identity: rolling deploy injects the main sha;
    # absent (local dev) reports unknown, never another env value.
    payload = {"status": "ok", "service": "agent-fleet-hub",
               "version": "1.0.0-fleet-kit",
               "commit": (os.environ.get("OCTOPUS_COMMIT")
                          if re.fullmatch(r"[0-9a-f]{40}",
                                          os.environ.get("OCTOPUS_COMMIT") or "")
                          else "unknown"),
               "db_pool": db.pool_stats()}
    # #yahj8m: itemized checks from cached probes (no DB query on
    # this path beyond pool_stats); unknown probe = degraded check,
    # only a down check flips status. Public face: conclusions only.
    try:
        _pool = payload["db_pool"]
        metrics_service.PROBES.report(
            "db", "down" if (isinstance(_pool, dict)
                             and _pool.get("error")) else "ok")
        _checks = metrics_service.PROBES.snapshot()
        payload["checks"] = _checks
        if metrics_service.PROBES.overall(_checks) == "down":
            payload["status"] = "degraded"
    except Exception:
        logger.exception("health checks failed")
    # #e4rha2: feed the real health payload into alert grading/dedup.
    # Alerting must never take /health down.
    try:
        _CARDS_HEALTH.health_tick(dict(payload, db_ok=not (isinstance(payload["db_pool"], dict) and payload["db_pool"].get("error"))))
    except Exception:
        logger.exception("cards health_tick failed")
    return payload




# First-screen aggregate: one request instead of four (agents,
# group-chats, tasks, needs-you). Tenant auth only, same shapes
# as the individual endpoints.
@router.get("/bootstrap")
def bootstrap(
    tasks_limit: int = Query(200, ge=1, le=1000),
    needs_limit: int = Query(50, ge=1, le=200),
    tenant: dict = Depends(require_tenant_auth),
):
    # Partition isolation: one failing section must not 500 the
    # whole first screen. Failed section -> None + errors[section]
    # = exception class name only (no message leak). Client falls
    # back to the single endpoint for a None section.
    tenant_id = tenant["tenant_id"]
    agent_id = tenant.get("agent_id")
    errors: dict[str, str] = {}
    sections: dict[str, object] = {}
    builders = {
        "agents": lambda: [
            _with_response_tier(tenant_id, agent)
            for agent in registry.list_agents(tenant_id=tenant_id)
        ],
        "group_chats": lambda: group_chat_service.list_chats(
            tenant_id, agent_id),
        "tasks": lambda: _with_participants_batch(
            orchestration.list_tasks(tenant_id, limit=tasks_limit)),
        "needs_you": lambda: room_ops_service.needs_you(
            tenant_id, limit=needs_limit),
    }
    for name, build in builders.items():
        try:
            sections[name] = build()
        except Exception as exc:  # noqa: BLE001 - partition degrade
            sections[name] = None
            errors[name] = type(exc).__name__
    return {**sections, "errors": errors}
