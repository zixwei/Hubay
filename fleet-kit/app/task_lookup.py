"""Shared task lookup (main.py split, move-only).

_get_task_for_tenant was extracted verbatim from app/main.py so
routers that need the tenant-visibility check (agents isolated
wake today, tasks segment next) share one definition instead of
importing main. main.py re-exports it; no behavior change.
See docs/code-map.md.
"""
from fastapi import HTTPException

from app import orchestration


def _get_task_for_tenant(task_id: str, tenant_id: str) -> dict:
    """Object-level authorization (T08 fix): a task is visible only to the
    tenant that owns it. A cross-tenant id returns 404, never 403, so the
    response does not leak whether the task exists."""
    task = orchestration.get_task(task_id)
    if not task or task["tenant_id"] != tenant_id:
        raise HTTPException(status_code=404, detail="task not found")
    return task

