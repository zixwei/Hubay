"""Status-truth contract (docs/status-truth-contract.md).

Borrowed from Pulse reported-figures (qunqin24/Pulse
Docs/decisions/reported-figures.md + Docs/refresh-and-data.md, read
2026-12-29): only report what the reporter actually reported;
estimates are labelled and insufficient input renders nothing (never
0); last-good cache is labelled stale with its as-of time; a failed
or missing report never masquerades as a fresh idle/0; scope
(tenant + subject) is never inherited across accounts; a server
generation stops an older pass overwriting a newer result.

This module is pure: it builds the truth envelope every status
surface (home three-state, member status) carries, and decides
whether a candidate envelope may replace the stored one. It stores
nothing and reads no clock except the ``now`` it is handed.

Model note: LightVela deepseek-v4-pro-202606 second-read (1698
tokens) risks folded in: counts include unknown, unknown sorts in
its own partition, legacy generation 0 is the lowest, ETag must not
hash age_seconds (see stable_for_etag).
"""
from __future__ import annotations

from datetime import datetime, timezone

FRESHNESS = ("reported", "stale", "unknown")
UNKNOWN_STATE = "unknown"
# A report timestamped further than this into the future is not
# trusted as fresh evidence (clock skew tolerance, server clock is
# the anchor; the reporter clock never decides freshness alone).
FUTURE_SKEW_SECONDS = 300


def _parse_as_of(value):
    """datetime | ISO str | None -> aware datetime | None. Total."""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str) and value.strip():
        try:
            dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _scope(tenant_id, subject_type, subject_id):
    tenant = str(tenant_id or "").strip()
    stype = str(subject_type or "").strip()
    sid = str(subject_id or "").strip()
    if not tenant or not stype or not sid:
        return None
    return {"tenant_id": tenant, "subject_type": stype, "subject_id": sid}


def truth_envelope(*, state, as_of, tenant_id, subject_type, subject_id,
                   generation=None, source="", now=None,
                   stale_after_seconds=None, reported=True):
    """Build one status-truth envelope.

    freshness:
    - "unknown": no usable report (missing/malformed state or time,
      future beyond skew, missing scope, or reported=False for a
      quarantined/malformed stored row). state is forced to
      "unknown"; the raw reported_state is kept for diagnosis but
      must never be rendered as the current state, idle, or 0.
    - "stale": a real last-good report older than
      stale_after_seconds. state keeps the reported value and as_of
      travels with it; renderers must show the as-of time.
    - "reported": a real report inside its freshness window.

    generation is the server sequence for this scope (task version,
    heartbeat generation). None / 0 means legacy pre-contract: it
    orders below every real generation and never overwrites one.
    """
    now_dt = _parse_as_of(now) or datetime.now(timezone.utc)
    scope = _scope(tenant_id, subject_type, subject_id)
    raw_state = str(state or "").strip().lower()
    as_of_dt = _parse_as_of(as_of)
    gen = generation if isinstance(generation, int) \
        and not isinstance(generation, bool) and generation > 0 else None
    age = None
    if as_of_dt is not None:
        age = int((now_dt - as_of_dt).total_seconds())
    # Missing scope does not falsify a real report (internal views
    # may lack tenant context); it only bars merging/inheriting
    # across surfaces -- accept_newer rejects a scopeless envelope.
    usable = bool(reported and raw_state
                  and raw_state != UNKNOWN_STATE and as_of_dt is not None
                  and age is not None and age >= -FUTURE_SKEW_SECONDS)
    if not usable:
        freshness = "unknown"
    elif stale_after_seconds is not None and age > stale_after_seconds:
        freshness = "stale"
    else:
        freshness = "reported"
    return {
        "state": raw_state if freshness != "unknown" else UNKNOWN_STATE,
        "reported_state": raw_state or None,
        "freshness": freshness,
        "as_of": as_of_dt.isoformat() if as_of_dt else None,
        "age_seconds": max(age, 0) if age is not None else None,
        "scope": scope,
        "generation": gen,
        "source": str(source or ""),
        "stale_after_seconds": stale_after_seconds,
    }


def accept_newer(old, new):
    """True iff envelope ``new`` may replace ``old``.

    Scope must match exactly: a different tenant/subject never
    inherits the previous scope's state (switching tenant starts at
    unknown, it does not carry the old tenant's last-good over).
    An unknown candidate never overwrites a known last-good. Higher
    server generation wins; legacy generation (None) is lowest;
    equal generation falls back to as_of, ties keep the old value
    so a replayed pass cannot flip the state.
    """
    if not isinstance(new, dict) or new.get("freshness") == "unknown":
        return False
    if not isinstance(old, dict) or old.get("freshness") == "unknown":
        return True
    if old.get("scope") != new.get("scope") or new.get("scope") is None:
        return False
    old_gen, new_gen = old.get("generation"), new.get("generation")
    if new_gen is not None or old_gen is not None:
        if (new_gen or 0) != (old_gen or 0):
            return (new_gen or 0) > (old_gen or 0)
    old_as_of = _parse_as_of(old.get("as_of"))
    new_as_of = _parse_as_of(new.get("as_of"))
    if new_as_of is None:
        return False
    if old_as_of is None:
        return True
    return new_as_of > old_as_of


def stable_for_etag(payload):
    """Copy of payload with volatile age_seconds stripped everywhere.

    age_seconds changes every second; hashing it into an ETag would
    defeat 304s (LightVela second-read). Generation + as_of + state
    + scope are the stable identity of a status.
    """
    if isinstance(payload, dict):
        return {k: stable_for_etag(v) for k, v in payload.items()
                if k != "age_seconds"}
    if isinstance(payload, list):
        return [stable_for_etag(v) for v in payload]
    return payload


def work_session_state(*, status, as_of, lease_expires, now=None,
                       stale_after_seconds=1800):
    """Work-session lease derivation (2026-12-30).

    A working/blocked report is busy only while its lease is live
    AND the report itself is inside the freshness window. Legacy
    rows with no lease fall back to the freshness window alone.
    Expiry / staleness / malformed evidence is "unknown", never
    "idle": only an explicit fresh idle/done report releases the
    session into idle/done. Keepalive (last_seen) is not an input
    on purpose -- a live watcher process proves nothing about
    whether the member is working.
    """
    now_dt = _parse_as_of(now) or datetime.now(timezone.utc)
    state = str(status or "").strip().lower()
    as_of_dt = _parse_as_of(as_of)
    if state not in ("working", "blocked", "idle", "done") \
            or as_of_dt is None:
        return UNKNOWN_STATE
    age = (now_dt - as_of_dt).total_seconds()
    if age < -FUTURE_SKEW_SECONDS:
        return UNKNOWN_STATE
    if state in ("idle", "done"):
        # Explicit release; a stale release with fresh keepalive is
        # handled by presence, but the session evidence itself is
        # only as good as its report time.
        return state if age <= stale_after_seconds else UNKNOWN_STATE
    lease_dt = _parse_as_of(lease_expires)
    if lease_dt is not None and lease_dt <= now_dt:
        return UNKNOWN_STATE
    if age > stale_after_seconds:
        return UNKNOWN_STATE
    return state
