"""Shared CONFIRM-grant burn helper (main.py split, move-only).

Extracted verbatim from app/main.py so routers can call it
without importing main; main.py re-exports _rest_burn, so the
existing import/monkeypatch surface is unchanged.
"""
from app import policy_gate


def _rest_burn(auth, tenant_id, tool, approval_id):
    # Post-consume handler failure: the grant stays spent (partial
    # effects may have landed; refunding would duplicate them on
    # retry). Arguments are validated before consumption.
    if approval_id:
        policy_gate.burn_confirm(
            tenant_id=tenant_id, tool=tool, approval_id=approval_id)
