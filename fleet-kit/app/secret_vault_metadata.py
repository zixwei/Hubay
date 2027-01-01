

def _parse_iso(text):
    """Stored ISO timestamp -> aware datetime, or None. A malformed
    stored value reads as no expiry for display, but _is_expired
    treats it as expired (fail closed) when a value is present."""
    if not isinstance(text, str) or not text:
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _is_expired(row, now=None) -> bool:
    expires_at = row.get("expires_at") if hasattr(row, "get") else None
    if not expires_at:
        return False
    parsed = _parse_iso(expires_at)
    if parsed is None:
        # A stored expiry we cannot parse must not become "never
        # expires": refuse reads until the owner saves it again.
        return True
    return (now or datetime.now(timezone.utc)) >= parsed


def _expiry_fields(row, now=None) -> dict:
    """Countdown fields for management/agent metadata. Never the value."""
    now = now or datetime.now(timezone.utc)
    expires_at = row.get("expires_at") if hasattr(row, "get") else None
    parsed = _parse_iso(expires_at)
    if not expires_at:
        return {"validity_days": None, "expires_at": None,
                "expired": False, "days_remaining": None,
                "next_reminder_at": None}
    expired = _is_expired(row, now)
    days_remaining = None
    next_reminder_at = None
    if parsed is not None:
        seconds = (parsed - now).total_seconds()
        # Ceiling in whole days: "1 day left" until the last day ends,
        # 0 once expired. Negative spans stay 0, never negative.
        days_remaining = math.ceil(seconds / 86400) if seconds > 0 else 0
        flags = {7: row.get("reminded_7d"), 3: row.get("reminded_3d"),
                 1: row.get("reminded_1d")}
        for threshold in REMINDER_THRESHOLDS_DAYS:
            if expired:
                # Expired secrets claim no reminders, so there is
                # no next reminder to advertise (a past timestamp
                # here would promise a claim that never happens).
                break
            if not flags.get(threshold):
                # First unclaimed reminder is next; a time in the
                # past means it is due now and the reminders
                # endpoint will claim it on the owner's next fetch.
                next_reminder_at = (
                    parsed - timedelta(days=threshold)).isoformat()
                break
    validity = row.get("validity_days") if hasattr(row, "get") else None
    return {"validity_days": validity, "expires_at": expires_at,
            "expired": expired, "days_remaining": days_remaining,
            "next_reminder_at": next_reminder_at}


def _parse_tags(raw) -> list:
    try:
        tags = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return []
    if not isinstance(tags, list):
        return []
    return [t for t in tags if isinstance(t, str)]


def _metadata(row, agent_ids) -> dict:
    """What management endpoints may show: never the value.
    Audit S3 fields ride along with old-row defaults (enabled)
    so pre-migration rows read sensibly."""
    get = row.get if hasattr(row, "get") else lambda k, d=None: d
    return {
        "name": row["name"],
        "agent_ids": sorted(agent_ids),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "note": get("note") or "",
        "tags": _parse_tags(get("tags")),
        "enabled": get("enabled") is None or bool(get("enabled")),
        "last_accessed_at": get("last_accessed_at"),
        "last_accessed_by": get("last_accessed_by"),
        **_expiry_fields(row),
    }


def _grant_view(grant, now=None) -> dict:
    expires_at = grant.get("expires_at")
    parsed = _parse_iso(expires_at)
    return {
        "agent_id": grant["agent_id"],
        "granted_at": grant.get("granted_at"),
        "expires_at": expires_at,
        # Unparseable stored expiry fails closed, like secret expiry.
        "expired": bool(expires_at) and (
            parsed is None
            or (now or datetime.now(timezone.utc)) >= parsed),
    }


def _metadata_full(tenant_id, row, grant_rows=None) -> dict:
    """_metadata + per-member grant detail (temporary expiry)."""
    if grant_rows is None:
        grant_rows = db.list_secret_grants_detailed(tenant_id, row["name"])
    meta = _metadata(row, [g["agent_id"] for g in grant_rows])
    now = datetime.now(timezone.utc)
    meta["grants"] = [_grant_view(g, now) for g in grant_rows]
    return meta


def _active_row(tenant_id, name):
    """Row iff it exists, else VaultError secret_not_found."""
    row = db.get_secret(tenant_id, name)
    if row is None:
        raise VaultError("secret_not_found")
    return row


def _validate_validity(validity_days):
    """Owner-entered validity -> (validity_days, expires_at) for
    storage, VALIDITY_KEEP when not mentioned, or VaultError.
    Only a plain int counts: bool is an int subclass and a float or
    numeric string is a client bug, both refused rather than guessed.
    None clears the timer (never expires)."""
    if validity_days is VALIDITY_KEEP:
        return db.SECRET_EXPIRY_KEEP
    if validity_days is None:
        return (None, None)
    if (isinstance(validity_days, bool)
            or not isinstance(validity_days, int)
            or not 1 <= validity_days <= VALIDITY_DAYS_MAX):
        raise VaultError("invalid_validity_days")
    expires = datetime.now(timezone.utc) + timedelta(days=validity_days)
    return (validity_days, expires.isoformat())


def set_expiry(tenant_id: str, name: str, validity_days) -> dict:
    """Set or clear the expiry timer without rewriting the value:
    renewing a key must not require re-typing it. validity_days is a
    positive int (restart countdown, re-arm reminders) or None
    (never expires). Returns metadata."""
    if not valid_secret_name(name):
        raise VaultError("invalid_secret_name")
    if _is_pair_record_name(name) and validity_days is not None:
        # Pair records never expire (see _pair_write_plan); clearing
        # a legacy timer (None) stays allowed.
        _counter("managed_expiry_reject", tenant_id, name)
        raise VaultError("managed_secret_expiry")
    if validity_days is VALIDITY_KEEP:
        raise VaultError("invalid_validity_days")
    validity, expires_at = _validate_validity(validity_days)
    if not db.update_secret_expiry(
            tenant_id, name, validity, expires_at, now_iso()):
        raise VaultError("secret_not_found")
    row = db.get_secret(tenant_id, name)
    return _metadata_full(tenant_id, row)


def due_expiry_reminders(tenant_id: str) -> list[dict]:
    """Claim and return the pre-expiry reminders now due for this
    tenant: at most three per secret per expiry (7d, 3d, 1d ahead).
    A validity shorter than a threshold makes that reminder due
    immediately, so a 2-day key still gets its three reminders (the
    7d and 3d ones on first fetch, the 1d one a day before expiry).
    Claiming is atomic in storage, so two owner clients fetching at
    once cannot both deliver the same reminder. Already-expired
    secrets claim nothing: the owner sees them as expired in the
    list, and a late "expiring soon" would be wrong."""
    now = datetime.now(timezone.utc)
    due = []
    for row in db.list_secrets(tenant_id):
        expires_at = row.get("expires_at")
        parsed = _parse_iso(expires_at)
        if parsed is None or now >= parsed:
            continue
        flags = {7: row.get("reminded_7d"), 3: row.get("reminded_3d"),
                 1: row.get("reminded_1d")}
        for threshold in REMINDER_THRESHOLDS_DAYS:
            if flags.get(threshold):
                continue
            if now >= parsed - timedelta(days=threshold):
                due.append((row["name"], threshold, expires_at))
    claimed = db.claim_secret_expiry_reminders(tenant_id, due)
    return [
        {"name": name, "threshold_days": threshold,
         "expires_at": expires_at,
         "days_remaining": _expiry_fields(
             {"expires_at": expires_at}, now)["days_remaining"]}
        for name, threshold, expires_at in claimed
    ]


def _validate_grant_agents(tenant_id: str, agent_ids) -> list[str]:
    """Dedupe + require every granted agent to exist in this tenant, so
    a typo cannot silently grant nobody (or, worse, a same-named agent
    in another tenant -- grants are tenant-scoped rows)."""
    unique = []
    for agent_id in agent_ids or []:
        if not isinstance(agent_id, str) or not agent_id:
            raise VaultError("invalid_agent_id")
        if agent_id not in unique:
            unique.append(agent_id)
    for agent_id in unique:
        if db.get_agent(agent_id, tenant_id) is None:
            raise VaultError("unknown_agent")
    return unique


def _merge_keep_sensitive_values(old_value: str, value: str) -> str:
    """Pure core of _merge_keep_sensitive over two plaintext values,
    so the connector-credential write can merge inside the storage
    transaction that also ensures the cleared marker (#342)."""
    new = _parse_json_object(value)
    if new is None:
        return value
    old = _parse_json_object(old_value)
    if old is None:
        return value
    merged = {k: v for k, v in old.items() if k not in new}
    for field, field_value in new.items():
        blank = field_value is None or field_value == ""
        if blank and field in old and (
                _is_sensitive_field(field)
                or field.lower() not in NON_SENSITIVE_FIELDS):
            merged[field] = old[field]
        else:
            merged[field] = field_value
    if new.get("username") == "" and not new.get("password"):
        if "password" in merged:
            merged["password"] = ""
    return json.dumps(merged, ensure_ascii=False)


def _merge_keep_sensitive(tenant_id: str, name: str, value: str) -> str:
    """#r9bsit: a structured update that leaves sensitive fields blank
    keeps the stored ones (change the account, not the password).
    Unknown stored fields are preserved too; an allowlisted
    non-sensitive field sent empty is an intentional clear. Clearing
    the username while leaving the password blank clears both, so a
    kept password never pairs with a blank account. No stored value,
    or either side not a JSON object: the new value stands as sent.
    A stored value that no longer decrypts fails closed -- the update
    is refused rather than silently dropping the kept password."""
    if _parse_json_object(value) is None:
        return value
    row = db.get_secret(tenant_id, name)
    if row is None:
        return value
    keys = [current_master_key(), *_old_master_keys()]
    return _merge_keep_sensitive_values(
        _decrypt(keys, tenant_id, name, row), value)


