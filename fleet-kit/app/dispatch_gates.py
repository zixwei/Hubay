"""Shared dispatch gates (main.py split, move-only).

Extracted verbatim from app/main.py so routers can call them
without importing main; main.py re-exports
_assert_member_can_accept and _resolve_wake_level, so the
existing import/monkeypatch surface is unchanged.
"""
from fastapi import HTTPException

from app import storage as db


def _assert_member_can_accept(tenant_id, agent_id):
    """Member-state dispatch gate (suspended/pending), kept after
    ledger removal; quota gating is gone with the cost tables.
    Unknown agents are the caller's existence check."""
    if not agent_id:
        return
    row = db.get_agent(agent_id, tenant_id=tenant_id)
    if row is None:
        return
    reason = {"Suspended": "成员已停用", "Pending": "成员待批准",
              "Unconnected": "成员未连接"}.get(
        row.get("status"))
    if reason:
        raise HTTPException(
            status_code=400,
            detail=f"成员 {agent_id} 现在不能接活: {reason}")


def _resolve_wake_level(level, sender_agent_id):
    """Explicit level wins. Omitted (None): the owner/console dispatch
    identity wakes urgent (a person is waiting), an agent sender stays
    normal (batched) -- gap 3: console tasks/messages used to default
    to normal and never woke near_realtime members at once."""
    if level:
        return level
    return "urgent" if sender_agent_id in (None, "console") else "normal"
