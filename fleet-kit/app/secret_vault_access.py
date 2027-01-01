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

