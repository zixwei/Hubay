def put_secret(tenant_id: str, name: str, value: str,
               agent_ids=None,
               keep_sensitive_fields: bool = False,
               validity_days=VALIDITY_KEEP) -> tuple[dict, bool]:
    """Create or replace a secret. agent_ids=None keeps existing grants
    on replace (and grants nobody on create); a list replaces grants.
    keep_sensitive_fields merges a structured (JSON object) update
    over the stored value, carrying sensitive fields the form left
    blank (#r9bsit). validity_days is the owner-entered validity:
    VALIDITY_KEEP (not mentioned) keeps the running timer, None
    clears it, a positive int restarts the countdown from this write
    and re-arms the three reminders. Returns (metadata, created)."""
    if not valid_secret_name(name):
        raise VaultError("invalid_secret_name")
    if not isinstance(value, str) or not value:
        raise VaultError("invalid_secret_value")
    parsed = _parse_connector_name(name)
    if parsed is not None and parsed[0] in ("tombstone", "cleared"):
        return _put_pair_record(
            tenant_id, name, parsed[0], parsed[1], value,
            agent_ids, validity_days)
    if parsed is not None:
        return _put_connector_credential(
            tenant_id, name, parsed[1], value, agent_ids,
            keep_sensitive_fields, validity_days)
    if keep_sensitive_fields:
        value = _merge_keep_sensitive(tenant_id, name, value)
    if len(value.encode("utf-8")) > VALUE_MAX_BYTES:
        raise VaultError("secret_value_too_large")
    expiry = _validate_validity(validity_days)
    grants = None
    if agent_ids is not None:
        grants = _validate_grant_agents(tenant_id, agent_ids)
    if name in HUB_ONLY_SECRETS:
        # Hub-internal (e.g. wake SMTP): an agent grant would hand the
        # credential to that agent. Force zero grants on every write.
        grants = []
    nonce, ciphertext, kid = _encrypt(
        current_master_key(), tenant_id, name, value)
    now = now_iso()
    created = db.upsert_secret(
        tenant_id, name, nonce, ciphertext, kid, now,
        agent_ids=grants, expiry=expiry)
    row = db.get_secret(tenant_id, name)
    return _metadata_full(tenant_id, row), created


def get_detail(tenant_id: str, name: str) -> dict:
    """Redacted detail for the management UI (#r9bsit): clicking a
    saved item shows its contents again -- allowlisted non-sensitive
    fields of a structured value in plain text, sensitive and unknown
    fields never (only their names, so the UI can say "password is
    set, leave blank to keep"). A plain (non-JSON-object) value is
    sensitive as a whole: nothing is echoed. Raises VaultError
    ("secret_not_found") when absent."""
    if not valid_secret_name(name):
        raise VaultError("invalid_secret_name")
    parsed = _parse_connector_name(name)
    pair = None
    if parsed is not None:
        # Backfill first (a legacy identity is fenced before its
        # pair is judged), then credential + tombstone + cleared in
        # ONE snapshot statement: the echoed pair is a single
        # moment, never a torn read across a concurrent fold.
        _ensure_backfill(tenant_id)
        kind, suffix = parsed
        names = [name,
                 _connector_sibling(suffix, "tombstone"),
                 _connector_sibling(suffix, "cleared"),
                 _connector_sibling(suffix, "credential")]
        rows = {r["name"]: r
                for r in db.get_secrets_snapshot(tenant_id, names)}
        row = rows.get(name)
        if row is None:
            raise VaultError("secret_not_found")
        keys = _master_keys()
        pair = _pair_fields(
            tenant_id, rows.get(names[1]), rows.get(names[2]), keys,
            cred_row=rows.get(names[3]))
    else:
        row = db.get_secret(tenant_id, name)
        if row is None:
            raise VaultError("secret_not_found")
        keys = [current_master_key(), *_old_master_keys()]
    data = _parse_json_object(_decrypt(keys, tenant_id, name, row))
    detail = _metadata_full(tenant_id, row)
    if data is None:
        detail.update({"structured": False,
                       "fields": dict(pair) if pair else {},
                       "sensitive_field_names": [],
                       "password_set": True})
        return detail
    fields = {
        field: field_value
        for field, field_value in data.items()
        if field.lower() in NON_SENSITIVE_FIELDS
        and isinstance(field_value, (str, int, float, bool))
    }
    sensitive_names = sorted(
        field for field, field_value in data.items()
        if field.lower() not in NON_SENSITIVE_FIELDS
        and field_value not in (None, ""))
    if pair is not None:
        # Explicit nulls included: absent key would read as "field
        # missing" to clients, but known-null is a judged state.
        if parsed[0] == "credential":
            fields.update(pair)
        elif parsed[0] == "tombstone":
            fields.update({"deleted": True,
                           "tomb_stamp": pair["tomb_stamp"],
                           "pair_known": pair["pair_known"]})
        else:
            fields.update({"cleared_stamp": pair["cleared_stamp"],
                           "cleared_kind": pair["cleared_kind"],
                           "pair_known": pair["pair_known"]})
    detail.update({
        "structured": True,
        "fields": fields,
        "sensitive_field_names": sensitive_names,
        "password_set": any(
            _is_sensitive_field(field) for field in sensitive_names),
    })
    return detail


def list_secrets(tenant_id: str) -> list[dict]:
    rows = db.list_secrets(tenant_id)
    if any(_parse_connector_name(row["name"]) for row in rows):
        # Snapshot entry point: fence legacy identities before the
        # client judges the list, then re-list so this very response
        # already carries the cleared records. Tenants without any
        # connector record never trigger (and never seal) backfill.
        if _ensure_backfill(tenant_id):
            rows = db.list_secrets(tenant_id)
    grants = db.list_all_secret_grants_detailed(tenant_id)
    return [_metadata_full(tenant_id, row, grants.get(row["name"], []))
            for row in rows]


def delete_secret(tenant_id: str, name: str) -> bool:
    if not valid_secret_name(name):
        raise VaultError("invalid_secret_name")
    parsed = _parse_connector_name(name)
    if parsed is not None and parsed[0] == "cleared":
        # The waterline row is never deletable through the API:
        # deleting it would un-know the pair. Rejected with an
        # explicit code (not False/404, which would claim the
        # record does not exist).
        _counter("cleared_delete_reject", tenant_id, name)
        raise VaultError("managed_secret_delete_protected")
    if parsed is not None and parsed[0] == "tombstone":
        # Bare delete by an old client folds exactly like a new
        # client's ClearTombstone: waterline raised and tombstone
        # row deleted in one transaction. Absent tombstone keeps
        # the current False (-> 404) contract.
        _ensure_backfill(tenant_id)
        return _fold_tombstone(
            tenant_id, parsed[1], require_tomb=True) is not None
    if parsed is not None:
        # Credential delete: fence first, so deleting a legacy
        # credential leaves a migrationFence waterline behind
        # instead of an unknown pair.
        _ensure_backfill(tenant_id)
    # Hard delete (plain and credential alike): row + grants go.
    return db.delete_secret(tenant_id, name)


def rename_secret(tenant_id: str, name: str, new_name: str) -> dict:
    """Rename a saved secret, preserving value, grants and expiry.

    AAD binds tenant+name, so the value is decrypted under the old
    name and re-encrypted under the new one; the row+grants move is
    one storage transaction. Connector pair records and Hub-only
    secrets are managed names and refuse rename (their names are
    protocol, not labels). Renaming onto an existing name refuses
    instead of overwriting it."""
    if not valid_secret_name(name) or not valid_secret_name(new_name):
        raise VaultError("invalid_secret_name")
    if name == new_name:
        raise VaultError("invalid_secret_name")
    if (name in HUB_ONLY_SECRETS or new_name in HUB_ONLY_SECRETS
            or _parse_connector_name(name) is not None
            or _parse_connector_name(new_name) is not None):
        raise VaultError("managed_secret_rename_protected")
    row = db.get_secret(tenant_id, name)
    if row is None:
        raise VaultError("secret_not_found")
    if db.get_secret(tenant_id, new_name) is not None:
        raise VaultError("secret_name_exists")
    value = _decrypt(
        [current_master_key(), *_old_master_keys()], tenant_id, name, row)
    nonce, ciphertext, kid = _encrypt(
        current_master_key(), tenant_id, new_name, value)
    status = db.rename_secret(
        tenant_id, name, new_name, nonce, ciphertext, kid, now_iso())
    if status == "not_found":
        raise VaultError("secret_not_found")
    if status == "exists":
        raise VaultError("secret_name_exists")
    new_row = db.get_secret(tenant_id, new_name)
    return _metadata(new_row, db.list_secret_grants(tenant_id, new_name))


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


