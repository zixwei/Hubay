def set_grants(tenant_id: str, name: str, agent_ids) -> dict:
    if not valid_secret_name(name):
        raise VaultError("invalid_secret_name")
    if name in HUB_ONLY_SECRETS and agent_ids:
        raise VaultError("hub_only_secret")
    if _is_pair_record_name(name) and agent_ids:
        _counter("managed_grants_reject", tenant_id, name)
        raise VaultError("managed_secret")
    grants = _validate_grant_agents(tenant_id, agent_ids)
    if not db.set_secret_grants(tenant_id, name, grants, now_iso()):
        raise VaultError("secret_not_found")
    row = db.get_secret(tenant_id, name)
    return _metadata_full(tenant_id, row)


def _require_authenticated_requester(tenant_id, requester_tenant_id):
    """[B2] requester_tenant_id is the AUTHENTICATED caller's tenant
    (from the agent credential / auth context in main.py/api_adapter),
    never a client-supplied field and never defaulted to tenant_id:
    defaulting made the check a tautology. Missing/cross-tenant fails
    closed with the same VaultError as ungranted, no existence oracle,
    and list never leaks a raw PermissionError. Production callers
    (main.py/api_adapter, not in this file) MUST pass
    requester_tenant_id=auth tenant; omitting it now refuses."""
    try:
        check_tenant_access(tenant_id, requester_tenant_id)
    except PermissionError:
        raise VaultError("secret_not_granted") from None


def list_for_agent(tenant_id: str, agent_id: str, requester_tenant_id=None) -> list[dict]:
    """Names this agent may read. Ungranted secrets are invisible.
    Expired ones stay listed with expired=true so the agent can tell
    the owner to renew instead of failing blind; reading one is
    still refused exactly like an ungranted name.
    requester_tenant_id (authenticated caller tenant) is required in
    effect: missing/cross raises VaultError("secret_not_granted")."""
    _require_authenticated_requester(tenant_id, requester_tenant_id)
    now = datetime.now(timezone.utc)
    out = []
    for row in db.list_granted_secrets(tenant_id, agent_id):
        if (row["name"] in HUB_ONLY_SECRETS
                or _is_pair_record_name(row["name"])):
            continue
        grant = _grant_view(
            {"agent_id": agent_id,
             "expires_at": row.get("grant_expires_at")}, now)
        if grant["expired"]:
            # A lapsed temporary grant is no grant: invisible,
            # exactly like never granted.
            continue
        out.append({
            "name": row["name"], "updated_at": row["updated_at"],
            "enabled": row.get("enabled") is None
            or bool(row.get("enabled")),
            "grant_expires_at": grant["expires_at"],
            **_expiry_fields(row, now)})
    return out


def get_for_agent(tenant_id: str, agent_id: str, name: str, requester_tenant_id=None) -> str:
    """The one place plaintext leaves the vault. Raises VaultError
    ("secret_not_granted") for ungranted AND nonexistent names alike,
    so an agent cannot probe which secrets exist."""
    # [B2] Same fail-closed requester check as list; see
    # _require_authenticated_requester for the caller contract.
    _require_authenticated_requester(tenant_id, requester_tenant_id)
    if (not valid_secret_name(name) or name in HUB_ONLY_SECRETS
            or _is_pair_record_name(name)):
        raise VaultError("secret_not_granted")
    row = db.get_granted_secret(tenant_id, name, agent_id)
    grant_expired = _grant_view(
        {"agent_id": agent_id,
         "expires_at": row.get("grant_expires_at") if row else None}
    )["expired"]
    if (row is None or _is_expired(row) or grant_expired
            or not (row.get("enabled") is None or row.get("enabled"))):
        # Expired / disabled / lapsed-temp-grant reads
        # answer exactly like ungranted/nonexistent: no existence
        # oracle, and the key stops working the moment any of
        # those states lands.
        raise VaultError("secret_not_granted")
    keys = [current_master_key(), *_old_master_keys()]
    value = _decrypt(keys, tenant_id, name, row)
    db.touch_secret_access(tenant_id, name, agent_id, now_iso())
    return value


def get_for_hub(tenant_id: str, name: str) -> str | None:
    """Plaintext for Hub-internal use only (HUB_ONLY_SECRETS).

    Returns None when the owner has not stored it yet. Any other name
    is refused: this must never become a general owner read-back path.
    No audit row per read (wake delivery reads on every send); the
    write/delete of the secret is audited by the management endpoints.
    """
    if name not in HUB_ONLY_SECRETS:
        raise VaultError("hub_only_secret")
    row = db.get_secret(tenant_id, name)
    if (row is None or _is_expired(row)
            or not (row.get("enabled") is None or row.get("enabled"))):
        return None
    keys = [current_master_key(), *_old_master_keys()]
    return _decrypt(keys, tenant_id, name, row)


def rotate(tenant_id: str) -> dict:
    """Re-encrypt every row of this tenant under its per-tenant key
    derived from the current root key (decrypting tenant-kid rows via
    derivation and old-kid rows via the raw current + old roots).
    Rows that decrypt under neither are left untouched and reported
    by name."""
    current = current_master_key()
    keys = [current, *_old_master_keys()]
    rotated, failed = 0, []
    for row in db.list_secrets(tenant_id, with_ciphertext=True):
        try:
            value = _decrypt(keys, tenant_id, row["name"], row)
        except VaultError:
            failed.append(row["name"])
            continue
        nonce, ciphertext, kid = _encrypt(
            current, tenant_id, row["name"], value)
        rotated_at = (row["updated_at"]
                      if _parse_connector_name(row["name"]) is not None
                      else now_iso())
        if db.update_secret_ciphertext(
                tenant_id, row["name"], nonce, ciphertext, kid, rotated_at,
                expected_ciphertext=row["ciphertext"]):
            rotated += 1
        else:
            # Value changed under us; the newer write already used the
            # current key (or a later rotation will catch it).
            failed.append(row["name"])
    return {"rotated": rotated, "failed": sorted(failed)}


def old_kid_count(tenant_id: str | None = None) -> int:
    """Full-table scan: rows not yet on their tenant kid. Migration
    is complete only when this counts 0 (design acceptance)."""
    return sum(
        1 for row in db.list_secret_key_ids()
        if (tenant_id is None or row["tenant_id"] == tenant_id)
        and row["key_id"] != tenant_key_id(row["tenant_id"]))


def reencrypt_old_kids() -> dict:
    """Background migration: re-encrypt every tenant holding old-kid
    rows (via rotate) until the old-kid scan counts 0. Rows that
    fail to decrypt stay old and are reported by tenant+name."""
    before = old_kid_count()
    tenants = sorted({row["tenant_id"] for row in db.list_secret_key_ids()
                      if row["key_id"] != tenant_key_id(row["tenant_id"])})
    failed = []
    for tenant_id in tenants:
        result = rotate(tenant_id)
        failed.extend(f"{tenant_id}/{name}" for name in result["failed"])
    return {"old_kid_before": before, "old_kid_after": old_kid_count(),
            "tenants": tenants, "failed": sorted(failed)}

# --- Audit S3: metadata / enabled / temp grants / per-secret
# audit. Management-only (tenant key) service
# functions behind app/routers/audit_s3_secrets.py; agent reads
# enforce the same states in get_for_agent above.

NOTE_MAX_CHARS = 2000
TAGS_MAX = 20
TAG_MAX_CHARS = 32
# PATCH sentinel: field not mentioned -> leave it. Distinct from
# None, which clears note to "" / tags to [].
METADATA_KEEP = object()


def _validate_note(note):
    if note is METADATA_KEEP:
        return None
    if note is None:
        return ""
    if not isinstance(note, str) or len(note) > NOTE_MAX_CHARS:
        raise VaultError("invalid_metadata")
    return note


def _validate_tags(tags):
    if tags is METADATA_KEEP:
        return None
    if tags is None:
        return "[]"
    if not isinstance(tags, list) or len(tags) > TAGS_MAX:
        raise VaultError("invalid_metadata")
    cleaned = []
    for tag in tags:
        if not isinstance(tag, str):
            raise VaultError("invalid_metadata")
        tag = tag.strip()
        if (not tag or len(tag) > TAG_MAX_CHARS
                or any(ord(c) < 32 for c in tag)):
            raise VaultError("invalid_metadata")
        if tag not in cleaned:
            cleaned.append(tag)
    return json.dumps(cleaned, ensure_ascii=False)


def update_metadata(tenant_id: str, name: str,
                    note=METADATA_KEEP, tags=METADATA_KEEP) -> dict:
    """PATCH note/tags without touching value, grants or expiry."""
    if not valid_secret_name(name):
        raise VaultError("invalid_secret_name")
    if note is METADATA_KEEP and tags is METADATA_KEEP:
        raise VaultError("invalid_metadata")
    note_value = _validate_note(note)
    tags_json = _validate_tags(tags)
    if not db.update_secret_metadata(
            tenant_id, name, note_value, tags_json, now_iso()):
        raise VaultError("secret_not_found")
    return _metadata_full(tenant_id, db.get_secret(tenant_id, name))


def set_enabled(tenant_id: str, name: str, enabled) -> dict:
    """Disable/enable: disabled refuses agent + Hub reads exactly
    like expired, value/grants untouched."""
    if not valid_secret_name(name):
        raise VaultError("invalid_secret_name")
    if not isinstance(enabled, bool):
        raise VaultError("invalid_enabled")
    if not db.set_secret_enabled(tenant_id, name, enabled, now_iso()):
        raise VaultError("secret_not_found")
    return _metadata_full(tenant_id, db.get_secret(tenant_id, name))


def set_grant_expiry(tenant_id: str, name: str, agent_id,
                     expires_at) -> dict:
    """One member's temporary grant: add/retime that member only.
    expires_at is an ISO timestamp or None (permanent). A past
    timestamp is accepted and simply already lapsed."""
    if not valid_secret_name(name):
        raise VaultError("invalid_secret_name")
    if name in HUB_ONLY_SECRETS:
        raise VaultError("hub_only_secret")
    if _is_pair_record_name(name):
        _counter("managed_grants_reject", tenant_id, name)
        raise VaultError("managed_secret")
    _validate_grant_agents(tenant_id, [agent_id])
    if expires_at is not None:
        parsed = _parse_iso(expires_at) \
            if isinstance(expires_at, str) else None
        if parsed is None:
            raise VaultError("invalid_grant_expiry")
        expires_at = parsed.astimezone(timezone.utc).isoformat()
    if not db.set_secret_grant_expiry(
            tenant_id, name, agent_id, expires_at, now_iso()):
        raise VaultError("secret_not_found")
    return _metadata_full(tenant_id, db.get_secret(tenant_id, name))


def remove_grant(tenant_id: str, name: str, agent_id) -> dict:
    """Revoke one member, other grants untouched."""
    if not valid_secret_name(name):
        raise VaultError("invalid_secret_name")
    if not isinstance(agent_id, str) or not agent_id:
        raise VaultError("invalid_agent_id")
    _active_row(tenant_id, name)
    if not db.remove_secret_grant(tenant_id, name, agent_id):
        raise VaultError("secret_grant_not_found")
    return _metadata_full(tenant_id, db.get_secret(tenant_id, name))


def secret_audit(tenant_id: str, name: str, limit: int = 100) -> dict:
    """Per-secret audit trail (secret.* entries for this name,
    newest first) + last successful agent take. Works for deleted
    secrets while audit entries remain; a name with neither a row
    nor entries is secret_not_found."""
    if not valid_secret_name(name):
        raise VaultError("invalid_secret_name")
    limit = max(1, min(int(limit or 100), 500))
    row = db.get_secret(tenant_id, name)
    entries = [
        e for e in db.list_audit_for_target(actor=tenant_id, target=name)
        if str(e.get("action", "")).startswith("secret.")
    ]
    if row is None and not entries:
        raise VaultError("secret_not_found")
    access = [e for e in entries if e["action"] == "secret.access"]
    last_accessed_at = row.get("last_accessed_at") if row else None
    last_accessed_by = row.get("last_accessed_by") if row else None
    if last_accessed_at is None and access:
        last = access[-1]
        last_accessed_at = last["created_at"]
        last_accessed_by = (
            (last.get("detail") or {}).get("principal") or {}
        ).get("agent_id")
    return {
        "name": name,
        "last_accessed_at": last_accessed_at,
        "last_accessed_by": last_accessed_by,
        "access_count": len(access),
        "entries": [{
            "seq": e["seq"],
            "created_at": e["created_at"],
            "action": e["action"],
            "target": e["target"],
            "detail": e.get("detail") or {},
        } for e in reversed(entries[-limit:])],
    }
