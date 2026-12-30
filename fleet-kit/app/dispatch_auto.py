"""Dispatch-entry automation: auto card+lease, derived status, alerts.

Three pieces, aligned with the neighbouring PRs and not redoing them:

- #573 (named acks) owns @all per-person ack checklists and the
  10m remind / 20m escalate ladder for group messages. This module
  only *reports* a pending-handoff card older than that same 10m
  mark as an alert row; it sends nothing and acks nothing.
- #574 (work-session lease) owns the member work-session state
  (``status_truth.work_session_state``: busy only on a live lease +
  fresh report, expiry/staleness is "unknown", never "idle").
  ``derive_member_state`` mirrors that contract for board rows so
  the board can derive a member state from card + lease + heartbeat
  even before/without a self-report; when #574 lands the two must
  agree (same inputs, same verdicts -- pinned by tests here).

What this module adds (the dispatch entry itself): an explicit
dispatch (``auto_claim=True``) naming an assignee claims the lease
in the same transaction, so the member never reads idle while
waiting for a manual claim. Ordinary card creation is NOT a
dispatch: without the explicit flag the card keeps the classic
pending_handoff / ACK / claim / void semantics untouched (the
a244105 default-on version broke 39 tests that way). Payment /
R-01 cards are never auto-claimed (G-36/G-37), and Board.claim
still enforces deps / unresolved / blocker rules, so a card that
cannot be claimed yet stays pending_handoff.

Pure: no storage, no clock except the ``now`` handed in.
"""
from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel, Field

UNKNOWN = "unknown"
# Same 10m mark as the #573 ack ladder / HANDOFF_REMIND_AFTER.
HANDOFF_ALERT_AFTER_SECONDS = 600
# Heartbeat freshness window, mirrors HEARTBEAT_MAX_GAP (30m) and
# #574's work_session_state stale_after_seconds default.
STALE_AFTER_SECONDS = 1800
FUTURE_SKEW_SECONDS = 300

_AUTO_CLAIM_CATEGORIES = ("", "ordinary")


def should_auto_claim(*, assignee, category="", auto_claim=False):
    """True iff a dispatch may auto-claim for ``assignee``.

    Explicit dispatch only: auto_claim must be opted into by the
    caller; ordinary creation (default) never claims. Payment/r01
    never auto-claim (the holder must claim personally after the
    R-01 gate) and no assignee means the open pool.
    """
    if not auto_claim or not str(assignee or "").strip():
        return False
    return str(category or "").strip().lower() in _AUTO_CLAIM_CATEGORIES


def _parse(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str) and value.strip():
        try:
            dt = datetime.fromisoformat(
                value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def derive_member_state(*, heartbeat_status=None, heartbeat_at=None,
                        lease_expires=None, held_attempt=None,
                        now=None, stale_after_seconds=STALE_AFTER_SECONDS):
    """Derive one member's state from card/lease/heartbeat evidence.

    Verdicts mirror #574 work_session_state: working/blocked only
    while the lease is live AND the report is fresh; expiry,
    staleness, malformed or missing evidence is "unknown", never
    "idle"; idle/done only from an explicit fresh report. A live
    lease with no heartbeat yet (the auto-claim window) derives
    "working" from the card itself -- that is the point of
    auto-claim: dispatch alone must not read as idle.
    """
    now_dt = _parse(now) or datetime.now(timezone.utc)
    state = str(heartbeat_status or "").strip().lower()
    hb_dt = _parse(heartbeat_at)
    lease_dt = _parse(lease_expires)
    lease_live = lease_dt is not None and lease_dt > now_dt
    if state in ("working", "blocked"):
        if hb_dt is None:
            return {"state": UNKNOWN, "source": "malformed-heartbeat",
                    "alert": True}
        age = (now_dt - hb_dt).total_seconds()
        if age < -FUTURE_SKEW_SECONDS or age > stale_after_seconds:
            return {"state": UNKNOWN, "source": "stale-heartbeat",
                    "alert": True}
        if lease_dt is not None and not lease_live:
            return {"state": UNKNOWN, "source": "lease-expired",
                    "alert": True}
        return {"state": state, "source": "heartbeat", "alert": False}
    if state in ("idle", "done"):
        if hb_dt is None:
            return {"state": UNKNOWN, "source": "malformed-heartbeat",
                    "alert": True}
        age = (now_dt - hb_dt).total_seconds()
        if age < -FUTURE_SKEW_SECONDS or age > stale_after_seconds:
            return {"state": UNKNOWN, "source": "stale-heartbeat",
                    "alert": True}
        if lease_live and held_attempt:
            # Explicit release report but a live lease is still held:
            # contradictory evidence, do not render idle.
            return {"state": UNKNOWN, "source": "lease-held",
                    "alert": True}
        return {"state": state, "source": "heartbeat", "alert": False}
    if lease_live and held_attempt:
        return {"state": "working", "source": "auto-lease",
                "alert": False}
    if lease_dt is not None and held_attempt:
        return {"state": UNKNOWN, "source": "lease-expired",
                "alert": True}
    return {"state": UNKNOWN, "source": "no-evidence", "alert": False}


def timeout_alerts(tasks, heartbeats, now=None):
    """Alert rows for timed-out work; state is always "unknown".

    ``tasks`` / ``heartbeats`` are board_view-shaped dicts. Kinds:
    lease_expired (holder + attempt + lease in the past),
    heartbeat_overdue (working/blocked report older than the
    freshness window), pending_handoff_overdue (named assignee,
    no claim within 10m -- reporting only; #573 owns reminding).
    Each row carries a stable dedupe_key so callers can alert once.
    """
    now_dt = _parse(now) or datetime.now(timezone.utc)
    alerts = []
    for t in tasks or []:
        status = str(t.get("status") or "").lower()
        lease_dt = _parse(t.get("lease_expires"))
        if (t.get("holder") and t.get("current_attempt")
                and lease_dt is not None and lease_dt <= now_dt
                and status in ("claimed", "in_progress", "blocked")):
            alerts.append({
                "kind": "lease_expired", "state": UNKNOWN,
                "task_id": t.get("task_id"), "role": t.get("holder"),
                "attempt_id": t.get("current_attempt"),
                "since": lease_dt.isoformat(),
                "dedupe_key": f"lease_expired:{t.get('current_attempt')}",
            })
        if status == "pending_handoff" and t.get("assignee"):
            handoff_dt = _parse(t.get("handoff_at"))
            if handoff_dt is not None and (
                    now_dt - handoff_dt).total_seconds() \
                    > HANDOFF_ALERT_AFTER_SECONDS:
                alerts.append({
                    "kind": "pending_handoff_overdue", "state": UNKNOWN,
                    "task_id": t.get("task_id"),
                    "role": t.get("assignee"), "attempt_id": None,
                    "since": handoff_dt.isoformat(),
                    "dedupe_key":
                        f"pending_handoff_overdue:{t.get('task_id')}",
                })
    for hb in heartbeats or []:
        state = str(hb.get("reported_status")
                    or hb.get("status") or "").lower()
        if state not in ("working", "blocked"):
            continue
        hb_dt = _parse(hb.get("at"))
        if hb_dt is None or (now_dt - hb_dt).total_seconds() \
                > STALE_AFTER_SECONDS:
            alerts.append({
                "kind": "heartbeat_overdue", "state": UNKNOWN,
                "task_id": (str(hb.get("attempt_id") or "")
                            .partition("#")[0] or None),
                "role": hb.get("role"),
                "attempt_id": hb.get("attempt_id"),
                "since": hb_dt.isoformat() if hb_dt else None,
                "dedupe_key":
                    f"heartbeat_overdue:{hb.get('role')}:"
                    f"{hb.get('attempt_id')}",
            })
    return alerts


class DispatchFields(BaseModel):
    """Explicit-dispatch request fields, mixed into FleetTaskIn.

    Lives here, not in main.py (line ceiling only shrinks).
    auto_claim defaults False: ordinary card creation keeps
    pending_handoff; only a caller explicitly dispatching sets it.
    """

    auto_claim: bool = False
    lease_minutes: int | None = Field(default=None, ge=1, le=240)

    def dispatch_kwargs(self):
        return {"auto_claim": self.auto_claim,
                "lease_minutes": self.lease_minutes}
