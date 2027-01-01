def _fold_tombstone(tenant_id, suffix, incoming=None,
                    require_tomb=False):
    """ClearTombstone as one server transaction: upsert the cleared
    record with cleared = max(old cleared, cleared tomb_stamp,
    incoming cleared_stamp), kind real, and delete the tombstone
    row -- atomically, so no observable state has the tombstone
    gone but the waterline not yet raised. Identity fields are
    preserved across the fold. Returns a result dict, or None when
    require_tomb and no tombstone row exists (nothing written) --
    except the migrationFence rescue (design v1.4 cell 9): with no
    tombstone row, a fence waterline whose credential row exists
    with updated_at at/above the fence stamp (explicit re-save
    pushed after backfill) folds to {same stamp, real} in the same
    transaction, eff unchanged, so auto-sync unblocks next round.
    A credential older than the fence never upgrades it."""
    cred_name = _connector_sibling(suffix, "credential")
    tomb_name = _connector_sibling(suffix, "tombstone")
    cleared_name = _connector_sibling(suffix, "cleared")
    keys = _master_keys()
    incoming_stamp = None
    if isinstance(incoming, dict) and "cleared_stamp" in incoming:
        incoming_stamp = incoming["cleared_stamp"]
        if incoming_stamp is not None and not _valid_stamp(incoming_stamp):
            raise VaultError("invalid_secret_value")

    def build(rows, meta):
        by_name = {row["name"]: row for row in rows}
        cred_row = by_name.get(cred_name)
        tomb_row = by_name.get(tomb_name)
        cleared_row = by_name.get(cleared_name)
        tomb_data = None
        tomb_stamp = None
        if tomb_row is not None:
            tomb_data, _ = _parse_stored_object(keys, tenant_id, tomb_row)
            tomb_stamp = _tomb_stamp_of(tomb_data, tomb_row)
        old_stamp = old_kind = None
        cleared_data = None
        if cleared_row is not None:
            old_stamp, old_kind, cleared_data = _cleared_strict(
                keys, tenant_id, cleared_row)
        cred_stamp = (_iso_to_ms(cred_row["updated_at"])
                      if cred_row is not None else None)
        fence_rescue = (
            old_kind == "migrationFence" and old_stamp is not None
            and cred_stamp is not None and cred_stamp >= old_stamp)
        if require_tomb and tomb_row is None and not fence_rescue:
            return {"result": None}
        stamps = [s for s in (old_stamp, tomb_stamp, incoming_stamp)
                  if s is not None]
        cleared_stamp = max(stamps) if stamps else None
        # kind becomes real only when a real tombstone stamp (or a
        # caller-asserted cleared stamp) is folded in, was real
        # already, or the fence rescue above proves the credential
        # was re-saved at/above the fence stamp. Carrying a lone
        # migrationFence stamp through a fold with an older (or no)
        # credential must not upgrade it to real: the fence only
        # proves ambiguity, real proves a disconnect/rescue.
        if tomb_stamp is not None or incoming_stamp is not None \
                or old_kind == "real" or fence_rescue:
            cleared_kind = "real" if cleared_stamp is not None else None
        else:
            cleared_kind = old_kind
        identity = _merge_identity(cleared_data, tomb_data, incoming)
        updated_at = now_iso()
        plan = {"writes": [_pair_write_plan(
                    keys[0], tenant_id, cleared_name,
                    {"cleared_stamp": cleared_stamp,
                     "cleared_kind": cleared_kind, **identity},
                    updated_at)],
                "result": {"folded": tomb_row is not None,
                           "cleared_stamp": cleared_stamp,
                           "updated_at": updated_at}}
        if tomb_row is not None:
            plan["deletes"] = [tomb_name]
        return plan

    result = db.transact_secrets(
        tenant_id, [cred_name, tomb_name, cleared_name], build)
    if result is not None:
        _counter("fold", tenant_id, tomb_name)
    return result


def _put_tombstone(tenant_id, name, suffix, data):
    """PUT connector-tombstone.*: deleted=true writes a server-
    stamped tombstone (stamp strictly above eff, so a new disconnect
    is never swallowed by the waterline); deleted=false is the fold.
    The cleared record is created as a known-null marker in the
    same transaction when absent, and its identity fields are kept
    in sync; its stamp/kind are never touched here."""
    if data.get("deleted") is False:
        result = _fold_tombstone(tenant_id, suffix, incoming=data)
        return (_metadata_after(tenant_id, name, result["updated_at"]),
                False)
    if data.get("deleted") is not True:
        raise VaultError("invalid_secret_value")
    cleared_name = _connector_sibling(suffix, "cleared")
    keys = _master_keys()

    def build(rows, meta):
        by_name = {row["name"]: row for row in rows}
        tomb_row = by_name.get(name)
        cleared_row = by_name.get(cleared_name)
        tomb_data = None
        old_tomb_stamp = None
        if tomb_row is not None:
            tomb_data, _ = _parse_stored_object(keys, tenant_id, tomb_row)
            old_tomb_stamp = _tomb_stamp_of(tomb_data, tomb_row)
        cleared_stamp = cleared_kind = None
        cleared_data = None
        if cleared_row is not None:
            cleared_stamp, cleared_kind, cleared_data = _cleared_strict(
                keys, tenant_id, cleared_row)
        eff = max([s for s in (old_tomb_stamp, cleared_stamp)
                   if s is not None], default=None)
        stamp = max(_now_ms(), eff + 1) if eff is not None else _now_ms()
        if stamp > STAMP_MAX:
            raise VaultError("secret_vault_unavailable")
        identity = _merge_identity(cleared_data, tomb_data, data)
        writes = [_pair_write_plan(
            keys[0], tenant_id, name,
            {"deleted": True, "tomb_stamp": stamp, "version": stamp,
             **identity},
            _ms_to_iso(stamp))]
        if cleared_row is None:
            writes.append(_pair_write_plan(
                keys[0], tenant_id, cleared_name,
                {"cleared_stamp": None, "cleared_kind": None,
                 **identity},
                now_iso()))
        elif identity and identity != _identity_fields(cleared_data):
            writes.append(_pair_write_plan(
                keys[0], tenant_id, cleared_name,
                {"cleared_stamp": cleared_stamp,
                 "cleared_kind": cleared_kind, **identity},
                now_iso()))
        return {"writes": writes,
                "result": {"created": tomb_row is None}}

    result = db.transact_secrets(tenant_id, [name, cleared_name], build)
    _counter("tombstone_write", tenant_id, name)
    return _metadata_after(tenant_id, name), result["created"]


def _put_cleared(tenant_id, name, suffix, data):
    """Direct PUT connector-cleared.* under monotonic enforcement:
    cleared_stamp never decreases, never returns to null, kind
    never regresses real -> migrationFence/null. A violating write
    is rejected whole (nothing written) and counted; identity-only
    updates at the same stamp/kind are allowed. Clients normally
    never write this record directly -- fold and backfill do -- so
    rejection (not clamping) surfaces stale writers instead of
    silently rewriting their intent."""
    stamp = data.get("cleared_stamp")
    kind = data.get("cleared_kind")
    if _cleared_pair(data) is None:
        raise VaultError("invalid_secret_value")
    tomb_name = _connector_sibling(suffix, "tombstone")
    keys = _master_keys()

    def build(rows, meta):
        by_name = {row["name"]: row for row in rows}
        cleared_row = by_name.get(name)
        tomb_row = by_name.get(tomb_name)
        old_stamp = old_kind = None
        cleared_data = tomb_data = None
        if cleared_row is not None:
            old_stamp, old_kind, cleared_data = _cleared_strict(
                keys, tenant_id, cleared_row)
        if tomb_row is not None:
            tomb_data, _ = _parse_stored_object(keys, tenant_id, tomb_row)
        regression = (
            (old_stamp is not None and (stamp is None or stamp < old_stamp))
            or (old_kind == "real" and kind != "real"))
        if regression:
            _counter("monotonic_reject", tenant_id, name)
            raise VaultError("cleared_stamp_regression")
        identity = _merge_identity(tomb_data, cleared_data, data)
        return {"writes": [_pair_write_plan(
                    keys[0], tenant_id, name,
                    {"cleared_stamp": stamp, "cleared_kind": kind,
                     **identity},
                    now_iso())],
                "result": {"created": cleared_row is None}}

    result = db.transact_secrets(tenant_id, [name, tomb_name], build)
    return _metadata_after(tenant_id, name), result["created"]


def _put_pair_record(tenant_id, name, kind, suffix, value,
                     agent_ids, validity_days):
    """PUT entry for tombstone/cleared records. Backfill runs first
    (a legacy identity must be fenced before any new pair state is
    written over it), then the record-specific transaction."""
    if validity_days is not VALIDITY_KEEP:
        _counter("managed_expiry_reject", tenant_id, name)
        raise VaultError("managed_secret_expiry")
    if agent_ids is not None:
        # Validated like a normal put, then forced to zero grants
        # in the write plan (pair records are never agent-readable).
        _validate_grant_agents(tenant_id, agent_ids)
    data = _parse_json_object(value)
    if data is None:
        raise VaultError("invalid_secret_value")
    _ensure_backfill(tenant_id)
    if kind == "tombstone":
        return _put_tombstone(tenant_id, name, suffix, data)
    return _put_cleared(tenant_id, name, suffix, data)


def _put_connector_credential(tenant_id, name, suffix, value, agent_ids,
                              keep_sensitive_fields, validity_days):
    """PUT connector.* credential: the credential row and the
    cleared marker commit in one transaction, so a credential can
    never exist with an unknown pair once backfill has run. An
    absent cleared record becomes known-null (new identity); an
    existing waterline is never overwritten, only its identity
    fields sync from the credential. Backfill runs before the
    write, so a legacy credential is fenced first and this write
    cannot race a known-null marker ahead of the fence."""
    expiry = _validate_validity(validity_days)
    grants = None
    if agent_ids is not None:
        grants = _validate_grant_agents(tenant_id, agent_ids)
    _ensure_backfill(tenant_id)
    cleared_name = _connector_sibling(suffix, "cleared")
    keys = _master_keys()

    def build(rows, meta):
        by_name = {row["name"]: row for row in rows}
        cred_row = by_name.get(name)
        cleared_row = by_name.get(cleared_name)
        final = value
        if keep_sensitive_fields and cred_row is not None:
            final = _merge_keep_sensitive_values(
                _decrypt(keys, tenant_id, name, cred_row), value)
        writes = [_write_plan(keys[0], tenant_id, name, final,
                              now_iso(), grants=grants, expiry=expiry)]
        identity = _identity_fields(_parse_json_object(final))
        if cleared_row is None:
            writes.append(_pair_write_plan(
                keys[0], tenant_id, cleared_name,
                {"cleared_stamp": None, "cleared_kind": None,
                 **identity},
                now_iso()))
        elif identity:
            stamp, kind, cleared_data = _cleared_strict(
                keys, tenant_id, cleared_row)
            merged = _merge_identity(cleared_data, identity)
            if merged != _identity_fields(cleared_data):
                writes.append(_pair_write_plan(
                    keys[0], tenant_id, cleared_name,
                    {"cleared_stamp": stamp, "cleared_kind": kind,
                     **merged},
                    now_iso()))
        return {"writes": writes,
                "result": {"created": cred_row is None,
                           "marker": cleared_row is None}}

    result = db.transact_secrets(tenant_id, [name, cleared_name], build)
    if result["marker"]:
        _counter("marker_create", tenant_id, cleared_name)
    return _metadata_after(tenant_id, name), result["created"]


def _pair_fields(tenant_id, tomb_row, cleared_row, keys,
                 cred_row=None) -> dict:
    """The pair as get_detail echoes it, from one snapshot read.
    pair_known is True iff a valid cleared record exists; a corrupt
    cleared record reads as unknown (fail closed) with a counter,
    never as known-null. cred_stamp is the credential row's
    updated_at in ms (server stamp clients compare against eff);
    None when no credential row is in the snapshot."""
    tomb_stamp = None
    if tomb_row is not None:
        tomb_data, _ = _parse_stored_object(keys, tenant_id, tomb_row)
        tomb_stamp = _tomb_stamp_of(tomb_data, tomb_row)
    cleared_stamp = cleared_kind = None
    pair_known = False
    if cleared_row is not None:
        data, corrupt = _parse_stored_object(keys, tenant_id, cleared_row)
        pair = None if corrupt else _cleared_pair(data)
        if pair is None:
            _counter("corrupt_cleared", tenant_id, cleared_row["name"])
        else:
            cleared_stamp, cleared_kind = pair
            pair_known = True
    return {"tomb_stamp": tomb_stamp,
            "cleared_stamp": cleared_stamp,
            "cleared_kind": cleared_kind,
            "pair_known": pair_known,
            "cred_stamp": (_iso_to_ms(cred_row["updated_at"])
                           if cred_row is not None else None)}


