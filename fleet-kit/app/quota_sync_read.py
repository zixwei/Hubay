# Part of quota_sync.py (stored view/snapshots/best/pick); exec'd into the facade
# namespace in order -- not importable standalone. Split
# move-only 2026-12-31; body below is verbatim original.
def _stored_number(value):
    """float(value) if it is a real finite number, else None. Stored
    rows can hold text/Inf/out-of-range values via direct DB writes;
    the read path must fail closed instead of trusting them."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (OverflowError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _stored_text(row, name, errors, noted=None):
    """Stored text as-is (read path never strips, ruling 5).
    None reads as empty; any other non-str stored value is
    non-conforming (N4): degraded + [redacted] + pinned note,
    the value itself is never stringified or echoed."""
    value = row[name]
    if value is None:
        return ""
    if not isinstance(value, str):
        errors.append(f"{name} not text")
        if noted is not None:
            noted.add(name)
        return "[redacted]"
    return value


def _view(row, now, ttl):
    errors = []
    noted = set()
    text = {name: _stored_text(row, name, errors, noted)
            for name in ("agent_id", "account_ref", "provider",
                         "source", "unit")}
    # Direct-DB rows can hold values the write path would now
    # refuse: fail closed and redact, never echo, never 500
    # (design v2.6.1 sections 1/6, N4). account_ref runs only
    # the format gate + N1; provider/unit run the structure
    # check; agent_id/source keep their structure checks with
    # the invalid note form. Empty account_ref/agent_id redact;
    # empty provider/unit are legal.
    def _redact(name, note):
        # Note by field, never by value equality: a stored
        # literal "[redacted]" that fails consistency must
        # still degrade (B-READ-R30 sentinel fail-open).
        if name not in noted:
            errors.append(f"{name} {note}")
            noted.add(name)
        text[name] = "[redacted]"

    if not _account_ref_format_ok(text["account_ref"]):
        _redact("account_ref", "invalid (redacted)")
    for name in ("provider", "unit"):
        # Redaction is output-only; the stored original is
        # judged, never the redacted text. Secret-shaped
        # keeps its pinned note; any other charset/length
        # non-conformance (split gate) redacts as invalid.
        if text[name] and _secret_shaped_value(text[name]):
            _redact(name, "secret-shaped (redacted)")
        elif not _provider_unit_format_ok(name, text[name]):
            _redact(name, "invalid (redacted)")
    if not text["agent_id"] or len(text["agent_id"]) > MAX_TEXT \
            or _secret_shaped_value(text["agent_id"]):
        _redact("agent_id", "invalid (redacted)")
    if text["source"] not in SOURCES:
        _redact("source", "invalid (redacted)")
    observed = _parse_ts(row["observed_at"])
    if observed is None:
        errors.append("observed_at unparseable")
    reset = None
    if row["reset_at"]:
        reset = _parse_ts(row["reset_at"])
        if reset is None:
            errors.append("reset_at unparseable")
    ratio = _stored_number(row["remaining_ratio"])
    if ratio is None or not 0.0 <= ratio <= 1.0:
        errors.append("remaining_ratio not a finite number in [0, 1]")
        ratio = None
    remaining = row["remaining"]
    if remaining is not None:
        remaining = _stored_number(remaining)
        if remaining is None or remaining < 0 \
                or remaining > MAX_AMOUNT:
            errors.append("remaining not a finite number >= 0")
            remaining = None
    limit = row["quota_limit"]
    if limit is not None:
        limit = _stored_number(limit)
        if limit is None or limit <= 0 or limit > MAX_AMOUNT:
            errors.append("limit not a finite number > 0")
            limit = None
    if remaining is not None and limit is not None:
        if remaining > limit:
            errors.append("remaining exceeds limit")
        elif ratio is not None \
                and abs(ratio - remaining / limit) > 0.01:
            errors.append("remaining_ratio disagrees with "
                          "remaining/limit")
    degraded = bool(errors)
    age_h = ((now - observed).total_seconds() / 3600.0
             if observed else None)
    fresh = (not degraded and observed is not None
             and (now - observed) <= ttl)
    if fresh and reset and observed < reset <= now:
        fresh = False  # reset passed since reading: remainder unknown
    if degraded:
        status = "unknown"  # fail closed: never fresh/pickable/bonus
    elif not fresh:
        status = "stale"
    elif remaining is not None:
        # Amounts are authoritative for exhaustion: a positive
        # remainder is not exhausted even if a legacy rounded ratio
        # reads 0.0, and a zero remainder is exhausted.
        status = "exhausted" if remaining == 0 else "fresh"
    elif ratio <= 0:
        status = "exhausted"
    else:
        status = "fresh"
    usable = status in ("fresh", "exhausted")
    # Displayed ratio must agree with the amounts: with a limit it
    # is derived (legacy rounded 0.0 with remaining=1/limit=1e15
    # shows the true tiny ratio); remaining=0 means ratio 0 even
    # without a limit (not the stored 0.5); a positive remainder
    # with stored ratio 0 and no limit to cross-check has unknown
    # magnitude, shown as null instead of a false 0.0.
    effective_ratio = ratio
    if not degraded and remaining is not None:
        if limit is not None:
            effective_ratio = remaining / limit
        elif remaining == 0:
            effective_ratio = 0.0
        elif ratio == 0:
            effective_ratio = None
    return {
        "agent_id": text["agent_id"],
        "account_ref": text["account_ref"],
        "provider": text["provider"],
        "source": text["source"],
        "status": status,
        "degraded": degraded,
        "error": "; ".join(errors) if errors else None,
        # Scoring/picking only ever see a usable ratio; a stale one
        # is shown separately and never silently ranked on, and a
        # degraded row exposes no ratio at all.
        "remaining_ratio": effective_ratio if usable else None,
        "last_remaining_ratio": (effective_ratio if not degraded
                                 else None),
        "remaining": remaining if usable else None,
        "limit": limit if not degraded else None,
        "unit": text["unit"],
        "reset_at": (row["reset_at"] if not degraded
                     and isinstance(row["reset_at"], str) else None),
        "observed_at": (row["observed_at"]
                        if observed is not None
                        and isinstance(row["observed_at"], str)
                        else None),
        "age_hours": round(age_h, 3) if age_h is not None else None,
    }


def snapshots(tenant_id, now=None):
    now = now or _now()
    ttl = _ttl()
    with db.connect() as conn:
        ensure_table(conn)
        cur = conn.execute(
            "SELECT * FROM quota_snapshots WHERE tenant_id=? "
            "ORDER BY agent_id, account_ref", (tenant_id,))
        rows = [dict(r) for r in cur.fetchall()]
    views = [_view(r, now, ttl) for r in rows]
    degraded_count = sum(1 for v in views if v["degraded"])
    return {"generated_at": now.isoformat(),
            "ttl_hours": ttl.total_seconds() / 3600.0,
            "degraded": degraded_count > 0,
            "degraded_count": degraded_count,
            "snapshots": views}


def _reset_instant(view):
    reset = _parse_ts(view.get("reset_at")) if view.get("reset_at") \
        else None
    return reset or datetime.max.replace(tzinfo=timezone.utc)


def _better(candidate, current):
    """Shared best/pick ordering: usable ratio first (highest wins),
    ties to the sooner reset instant (spend expiring quota first),
    then account_ref for determinism."""
    # Fresh beats exhausted/stale first: a fresh account whose
    # ratio magnitude is unknown (null, see _view) must still win
    # over an exhausted one instead of blocking the agent.
    if (candidate["status"] == "fresh") != (current["status"]
                                            == "fresh"):
        return candidate["status"] == "fresh"
    cand_ratio = candidate["remaining_ratio"]
    cur_ratio = current["remaining_ratio"]
    if (cand_ratio is None) != (cur_ratio is None):
        return cand_ratio is not None
    if cand_ratio is not None and cand_ratio != cur_ratio:
        return cand_ratio > cur_ratio
    cand_reset = _reset_instant(candidate)
    cur_reset = _reset_instant(current)
    if cand_reset != cur_reset:
        return cand_reset < cur_reset
    return candidate["account_ref"] < current["account_ref"]


class _BestByAgent(dict):
    """dict with degraded-row metadata for recommend's signal."""

    degraded_count = 0
    degraded_error = None


def best_by_agent(tenant_id, now=None):
    """agent_id -> its best account view: highest usable remaining
    ratio (ties: sooner reset, then account_ref -- same order as
    pick_account); an agent with only stale snapshots reports stale,
    with none reports nothing here (caller labels it unknown)."""
    snap = snapshots(tenant_id, now=now)
    best = _BestByAgent()
    best.degraded_count = snap["degraded_count"]
    if snap["degraded_count"]:
        bad = next(v for v in snap["snapshots"] if v["degraded"])
        best.degraded_error = bad["error"]
    for view in snap["snapshots"]:
        cur = best.get(view["agent_id"])
        if cur is None or _better(view, cur):
            best[view["agent_id"]] = view
    return best


def pick_account(tenant_id, agent_id=None, now=None):
    """Smart switch recommendation: the fresh account with the most
    quota left (optionally within one agent's accounts). Ties go to
    the sooner reset instant (spend expiring quota first), then ids
    for determinism. A nonexistent agent_id is reported distinctly
    (agent_exists=false) from an existing agent with no usable
    quota. Recommendation only; nothing is switched here."""
    agent_exists = None
    error = None
    if agent_id is not None:
        agent_exists = db.get_agent(agent_id, tenant_id) is not None
        if not agent_exists:
            error = "agent_id is not an agent of this tenant"
    snap = snapshots(tenant_id, now=now)
    views = [v for v in snap["snapshots"]
             if v["status"] in ("fresh", "exhausted")
             and (agent_id is None or v["agent_id"] == agent_id)]
    usable = [v for v in views if v["status"] == "fresh"]
    # Null ratio (fresh, magnitude unknown) ranks below any known
    # ratio but stays pickable; never crash sorting on it.
    usable.sort(key=lambda v: (
        -(v["remaining_ratio"]
          if v["remaining_ratio"] is not None else -1.0),
        _reset_instant(v), v["agent_id"], v["account_ref"]))
    return {
        "auto_switch": False,
        "agent_id": agent_id,
        "agent_exists": agent_exists,
        "error": error,
        "degraded": snap["degraded"],
        "degraded_count": snap["degraded_count"],
        "pick": usable[0] if usable else None,
        "candidates": usable,
        "exhausted": [v for v in views if v["status"] == "exhausted"],
        "note": "recommendation only; coordinator approval required "
                "before switching accounts",
    }
