# Part of quota_sync.py (row scan/ensure_table/validate/sync); exec'd into the facade
# namespace in order -- not importable standalone. Split
# move-only 2026-12-31; body below is verbatim original.
_MAX_KEY_LEN = 128
_MAX_ROW_KEYS = 512
_MAX_ROW_BYTES = 65536


def _scan_secrets(row):
    """Whole-row key scan (design v2.6.1 sections 1/4, N6):
    credential-shaped keys, nesting depth, and numeric bounds
    only -- no field value is scanned. Extra-field values are
    not stored, echoed, or logged (projection, section 5), so
    a strong shape in an extra field does not refuse the row.
    Returns a pinned rejection reason or None. Counting is one
    iterative pass, linear in the row; a reference cycle is a
    serialization failure, not deep nesting."""
    key_count = 0
    stack = [(row, 0, frozenset())]
    while stack:
        node, depth, ancestors = stack.pop()
        if depth > _MAX_SCAN_DEPTH:
            return "row nesting too deep"
        if isinstance(node, (dict, list, tuple)):
            if id(node) in ancestors:
                return "row not serializable"
            ancestors = ancestors | {id(node)}
        if isinstance(node, dict):
            for key, value in node.items():
                key_count += 1
                if key_count > _MAX_ROW_KEYS:
                    return "row has too many keys"
                if len(str(key)) > _MAX_KEY_LEN:
                    return "row key too long"
                if _secret_shaped_key(key):
                    return ("secret-shaped field refused: quota "
                            "sync never carries credentials")
                stack.append((value, depth + 1, ancestors))
        elif isinstance(node, (list, tuple)):
            for item in node:
                stack.append((item, depth + 1, ancestors))
    try:
        size = len(json.dumps(
            row, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError, RecursionError):
        return "row not serializable"
    if size > _MAX_ROW_BYTES:
        return "row too large"
    return None


def ensure_table(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS quota_snapshots (
            tenant_id TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            account_ref TEXT NOT NULL,
            provider TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL,
            remaining REAL,
            quota_limit REAL,
            remaining_ratio REAL NOT NULL,
            unit TEXT NOT NULL DEFAULT '',
            reset_at TEXT,
            observed_at TEXT NOT NULL,
            synced_at TEXT NOT NULL,
            PRIMARY KEY (tenant_id, agent_id, account_ref)
        )"""
    )


def _validate(row, tenant_id, now):
    """Return (fields, reason). Exactly one of the two is set.
    Pipeline order pinned (design v2.6.1 section 1): row shape
    and whole-row key scan, field type/normalization, missing,
    account_ref format + N1 prefix, provider/unit structure,
    then source/agent/numeric checks. Reasons are pinned text
    and never echo a refused value (section 5, N5)."""
    if not isinstance(row, dict):
        return None, "row must be an object"
    reason = _scan_secrets(row)
    if reason:
        return None, reason
    fields = {}
    for name in ("agent_id", "account_ref", "provider", "source", "unit"):
        value = row.get(name)
        if value is not None and not isinstance(value, str):
            return None, f"{name} must be a string"
        fields[name] = (value or "").strip()
        if len(fields[name]) > MAX_TEXT:
            return None, f"{name} too long"
    if not fields["agent_id"] or not fields["account_ref"]:
        return None, "missing agent_id/account_ref"
    if not _account_ref_shape_ok(fields["account_ref"]):
        return None, ("account_ref format invalid: use a "
                      "lowercase slug (a-z, 0-9, single hyphens "
                      "between segments, 1-32 chars, e.g. "
                      "claude-acc-01) or a canonical lowercase "
                      "UUID (8-4-4-4-12)")
    if _account_ref_reserved_prefix(fields["account_ref"]):
        return None, ("account_ref format invalid: reserved "
                      "credential-shaped prefix")
    for name in ("provider", "unit"):
        # Secret layer first (pinned reasons unchanged for
        # bound/strong shapes), then the split charset gate:
        # a binding-family escape is still format-refused.
        # Validation completes before any write, so a format
        # refusal leaves nothing stored.
        if _secret_shaped_value(fields[name]):
            return None, (f"secret-shaped value refused in {name}: "
                          "quota sync never carries credentials")
        if not _provider_unit_format_ok(name, fields[name]):
            return None, (
                f"{name} format invalid: use ASCII letters, "
                "digits, space, . _ - / ( ) only, at most "
                f"{_PROVIDER_UNIT_MAX[name]} chars")
    if fields["source"] not in SOURCES:
        return None, ("source not in allowlist; only "
                      "official/authorized quota interfaces "
                      "may sync")
    if db.get_agent(fields["agent_id"], tenant_id) is None:
        return None, "agent_id is not an agent of this tenant"
    remaining, limit, ratio = (row.get("remaining"), row.get("limit"),
                               row.get("remaining_ratio"))
    if ratio is not None:
        if not _amount_ok(ratio) or ratio > 1:
            return None, "remaining_ratio must be a number in [0, 1]"
        ratio = float(ratio)
    if remaining is not None and not _amount_ok(remaining):
        return None, "remaining must be a finite number >= 0"
    if limit is not None and (not _amount_ok(limit) or limit <= 0):
        return None, "limit must be a finite number > 0"
    if remaining is not None and limit is not None:
        if remaining > limit:
            return None, "remaining exceeds limit"
        derived = remaining / limit
        if ratio is not None and abs(ratio - derived) > 0.01:
            return None, "remaining_ratio disagrees with remaining/limit"
        ratio = derived
    if ratio is None:
        return None, ("need remaining_ratio, or remaining + limit; "
                      "unknown quota is not guessed")
    if (remaining is not None or limit is not None) and not fields["unit"]:
        return None, "unit required with remaining/limit amounts"
    observed = _parse_ts(row.get("observed_at"))
    if observed is None:
        return None, "observed_at must be an ISO timestamp"
    if observed > now + FUTURE_SKEW:
        return None, "observed_at is in the future"
    reset = None
    if row.get("reset_at") is not None:
        reset = _parse_ts(row.get("reset_at"))
        if reset is None:
            return None, "reset_at must be an ISO timestamp or null"
    fields.update({
        "remaining": float(remaining) if remaining is not None else None,
        "quota_limit": float(limit) if limit is not None else None,
        # Full precision: rounding to 6dp turned remaining=1 of
        # limit=1e15 into ratio 0.0 and a false "exhausted".
        "remaining_ratio": float(ratio),
        "observed_at": observed,
        "reset_at": reset,
    })
    return fields, None


def sync(tenant_id, rows, now=None):
    """Upsert quota snapshots. Tenant-admin only at the route layer:
    a snapshot moves dispatch ranking, so an agent key must never
    write its own (or a rival's) quota. Per-row rejection, never a
    500 for the batch; an older observed_at never overwrites a newer
    snapshot (out-of-order or concurrent syncs cannot rewind the
    truth); equal observed_at is last-writer-wins. `rows` must be a
    list: absent/non-list is a visible rejection, only an explicit
    empty list syncs zero rows. The result counts stale_synced:
    rows accepted but already stale at sync time (older than the
    TTL, or observed before a reset that has passed)."""
    now = now or _now()
    if not isinstance(rows, list):
        return {"synced": 0, "stale_ignored": 0, "stale_synced": 0,
                "rejected": [{"index": -1,
                              "reason": "rows must be a list"}]}
    if len(rows) > MAX_ROWS:
        return {"synced": 0, "stale_ignored": 0, "stale_synced": 0,
                "rejected": [{"index": -1,
                              "reason": f"at most {MAX_ROWS} rows"}]}
    # Validate before taking the write lock: validation reads agents
    # through a separate pooled connection.
    validated = []
    rejected = []
    for i, row in enumerate(rows):
        fields, reason = _validate(row, tenant_id, now)
        if reason:
            rejected.append({"index": i, "reason": reason})
        else:
            validated.append(fields)
    ttl = _ttl()
    synced = stale_ignored = stale_synced = 0
    with db.connect() as conn:
        # BEGIN IMMEDIATE serializes writers so the observed_at check
        # and the write are atomic; the conditional upsert below is
        # the second guard (julianday compares instants across
        # offsets for rows stored before UTC normalization; a NULL
        # julianday means the stored timestamp is unparseable and
        # this sync repairs the row).
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        try:
            ensure_table(conn)
            for fields in validated:
                existing = conn.execute(
                    "SELECT observed_at FROM quota_snapshots WHERE "
                    "tenant_id=? AND agent_id=? AND account_ref=?",
                    (tenant_id, fields["agent_id"],
                     fields["account_ref"])).fetchone()
                if existing:
                    prev = _parse_ts(existing[0])
                    if prev and fields["observed_at"] < prev:
                        stale_ignored += 1
                        continue
                cur = conn.execute(
                    "INSERT INTO quota_snapshots (tenant_id, agent_id,"
                    " account_ref, provider, source, remaining,"
                    " quota_limit, remaining_ratio, unit, reset_at,"
                    " observed_at, synced_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)"
                    " ON CONFLICT (tenant_id, agent_id, account_ref)"
                    " DO UPDATE SET provider=excluded.provider,"
                    " source=excluded.source,"
                    " remaining=excluded.remaining,"
                    " quota_limit=excluded.quota_limit,"
                    " remaining_ratio=excluded.remaining_ratio,"
                    " unit=excluded.unit, reset_at=excluded.reset_at,"
                    " observed_at=excluded.observed_at,"
                    " synced_at=excluded.synced_at"
                    " WHERE julianday(quota_snapshots.observed_at)"
                    " IS NULL"
                    " OR julianday(excluded.observed_at)"
                    " >= julianday(quota_snapshots.observed_at)",
                    (tenant_id, fields["agent_id"],
                     fields["account_ref"], fields["provider"],
                     fields["source"], fields["remaining"],
                     fields["quota_limit"], fields["remaining_ratio"],
                     fields["unit"],
                     _fmt_ts(fields["reset_at"])
                     if fields["reset_at"] else None,
                     _fmt_ts(fields["observed_at"]), _fmt_ts(now)),
                )
                if cur.rowcount:
                    synced += 1
                    if ((now - fields["observed_at"]) > ttl
                            or (fields["reset_at"]
                                and fields["observed_at"]
                                < fields["reset_at"] <= now)):
                        stale_synced += 1
                else:
                    stale_ignored += 1
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.isolation_level = ""
    return {"synced": synced, "stale_ignored": stale_ignored,
            "stale_synced": stale_synced, "rejected": rejected}


