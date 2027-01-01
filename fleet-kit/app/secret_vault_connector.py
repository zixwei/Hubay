# --- Connector tombstone pair: server write-layer enforcement (#342) ---
# Dual records per identity (suffix = "<esc cid>.<esc aid>"):
#   connector.<suffix>            credential (owner value, unchanged)
#   connector-tombstone.<suffix>  present iff a tombstone is in force;
#                                 value {deleted:true, tomb_stamp,
#                                 label?, stable_id?, identities?,
#                                 version} with version == tomb_stamp
#                                 and updated_at == tomb_stamp, so old
#                                 clients (presence + updated_at)
#                                 and new clients (fields) agree.
#   connector-cleared.<suffix>    waterline; present iff the pair is
#                                 known; value {cleared_stamp,
#                                 cleared_kind, label?, stable_id?,
#                                 identities?}. Known-null
#                                 ({null, null}) is a real state:
#                                 identity created after backfill,
#                                 never disconnected. Both records
#                                 absent = pair unknown (legacy
#                                 disappearance / illegal delete):
#                                 clients fail closed on it.
# Every multi-row write below runs inside ONE storage transaction
# (db.transact_secrets, BEGIN IMMEDIATE; storage_patch.md): the read
# of the old pair, the monotonicity decision and all row writes /
# deletes commit or roll back together, across processes sharing
# the database file. The callback only does JSON + AES-GCM in this
# module; storage still only ever sees ciphertext.
# Pair records are server-managed metadata: grants are forced to []
# (like HUB_ONLY_SECRETS), expiry is forced off (an expiring
# waterline would silently un-know the pair), agents can never read
# them, and the cleared row cannot be deleted through the API.


def _parse_connector_name(name):
    """(kind, suffix) for connector cloud-sync names, else None.
    Shape only: exactly three dot segments, known prefix, non-empty
    escaped segments. The server never unescapes; siblings are built
    by swapping the prefix over the same suffix."""
    if not isinstance(name, str):
        return None
    parts = name.split(".")
    if len(parts) != 3 or not parts[1] or not parts[2]:
        return None
    kind = _CONNECTOR_KINDS.get(parts[0])
    if kind is None:
        return None
    return kind, parts[1] + "." + parts[2]


def _connector_sibling(suffix: str, kind: str) -> str:
    return _CONNECTOR_PREFIX_BY_KIND[kind] + "." + suffix


def _is_pair_record_name(name) -> bool:
    parsed = _parse_connector_name(name)
    return parsed is not None and parsed[0] in ("tombstone", "cleared")


def is_agent_write_protected_name(name) -> bool:
    """Names an agent principal may never write (lead included):
    HUB_ONLY_SECRETS (owner-written, Hub-read only) and every
    connector cloud-sync name -- credential, tombstone and cleared
    alike (owner app sync only; a lead write could overwrite a
    credential, self-grant it, or forge/clear a tombstone).
    Fail-closed on shape: any name whose first dot segment is a
    connector prefix (any case, any segment count) is protected,
    not only the exact three-segment records."""
    if not isinstance(name, str):
        return False
    lowered = name.strip().lower()
    if lowered in {n.lower() for n in HUB_ONLY_SECRETS}:
        return True
    return lowered.split(".", 1)[0] in _CONNECTOR_KINDS


def _now_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def _ms_to_iso(stamp_ms: int) -> str:
    return datetime.fromtimestamp(
        stamp_ms / 1000, tz=timezone.utc).isoformat()


def _iso_to_ms(text) -> int | None:
    parsed = _parse_iso(text)
    if parsed is None:
        return None
    return max(0, int(parsed.timestamp() * 1000))


def _valid_stamp(value) -> bool:
    return (isinstance(value, int) and not isinstance(value, bool)
            and 0 <= value <= STAMP_MAX)


def _counter(event: str, tenant_id: str, name: str) -> None:
    """One countable log line per enforcement event (#342): event,
    tenant and secret NAME only -- never a value, label, identity
    or stamp."""
    logger.info("cleared_stamp_counter event=%s tenant=%s name=%s count=1",
                event, tenant_id, name)


def _master_keys() -> list[bytes]:
    return [current_master_key(), *_old_master_keys()]


def _identity_fields(data) -> dict:
    """label/stable_id/identities subset of a structured value,
    normalized to the shapes clients already send: label/stable_id
    strings, identities one newline-joined string (the detail echo
    only carries scalars, so a list would be invisible). Empty or
    wrong-typed fields are dropped, never stored."""
    if not isinstance(data, dict):
        return {}
    out = {}
    for field in ("label", "stable_id"):
        value = data.get(field)
        if isinstance(value, str) and value:
            out[field] = value
    identities = data.get("identities")
    if isinstance(identities, list):
        identities = "\n".join(
            item for item in identities
            if isinstance(item, str) and item)
    if isinstance(identities, str) and identities:
        out["identities"] = identities
    return out


def _merge_identity(*datas) -> dict:
    """Identity fields, later sources overriding earlier ones field
    by field; a source that omits a field never erases it."""
    merged = {}
    for data in datas:
        merged.update(_identity_fields(data))
    return merged


def _parse_stored_object(keys, tenant_id, row):
    """Decrypt + JSON-parse a stored row. Returns (data, corrupt):
    data is the dict or None; corrupt True when the row cannot be
    decrypted or is not a JSON object."""
    try:
        value = _decrypt(keys, tenant_id, row["name"], row)
    except VaultError:
        return None, True
    data = _parse_json_object(value)
    return data, data is None


def _cleared_pair(data):
    """(cleared_stamp, cleared_kind) of a cleared record value, or
    None when the shape is invalid (stamp/kind inconsistent, bad
    types). Absent keys read as the known-null marker."""
    if not isinstance(data, dict):
        return None
    stamp = data.get("cleared_stamp")
    kind = data.get("cleared_kind")
    if stamp is None and kind is None:
        return None, None
    if _valid_stamp(stamp) and kind in CLEARED_KINDS:
        return stamp, kind
    return None


def _cleared_strict(keys, tenant_id, row):
    """(stamp, kind, data) of an existing cleared row. A corrupt
    waterline fails closed: no write may guess past it, because a
    guessed-lower waterline is exactly the resurrection hole."""
    data, corrupt = _parse_stored_object(keys, tenant_id, row)
    pair = None if corrupt else _cleared_pair(data)
    if pair is None:
        _counter("corrupt_cleared", tenant_id, row["name"])
        raise VaultError("secret_decrypt_failed")
    return pair[0], pair[1], data


def _tomb_stamp_of(data, row) -> int | None:
    """Tombstone stamp of an existing tombstone row: the stored
    field when valid, else the row updated_at (the legacy shape:
    old clients wrote no field and version was updated_at)."""
    if isinstance(data, dict) and _valid_stamp(data.get("tomb_stamp")):
        return data["tomb_stamp"]
    return _iso_to_ms(row["updated_at"]) if row is not None else None


def _write_plan(key, tenant_id, name, value, updated_at,
                grants=None, expiry=db.SECRET_EXPIRY_KEEP) -> dict:
    """One row write for db.transact_secrets. value is a dict (JSON
    encoded here) or a ready string (credential values pass through
    byte-identical). Encryption happens in this module, before the
    plan reaches storage."""
    if isinstance(value, dict):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    if len(value.encode("utf-8")) > VALUE_MAX_BYTES:
        raise VaultError("secret_value_too_large")
    nonce, ciphertext, kid = _encrypt(key, tenant_id, name, value)
    return {"name": name, "nonce": nonce, "ciphertext": ciphertext,
            "key_id": kid, "updated_at": updated_at,
            "agent_ids": grants, "expiry": expiry}


def _pair_write_plan(key, tenant_id, name, value, updated_at) -> dict:
    """Write plan for a server-managed pair record: zero grants,
    no expiry, whatever the caller asked for."""
    return _write_plan(key, tenant_id, name, value, updated_at,
                       grants=[], expiry=(None, None))


def _metadata_after(tenant_id, name, fallback_updated_at=None):
    """Metadata for a put response, re-read after commit (the same
    pattern as the plain put path). fallback covers the fold PUT,
    whose tombstone row is gone by design: the entry reports the
    name with the cleared record's timestamps and is not listed."""
    row = db.get_secret(tenant_id, name)
    if row is not None:
        return _metadata(row, db.list_secret_grants(tenant_id, name))
    return {"name": name, "agent_ids": [],
            "created_at": fallback_updated_at,
            "updated_at": fallback_updated_at, **_expiry_fields({})}


def _ensure_backfill(tenant_id: str) -> bool:
    """One-time clearedStamp backfill for a tenant (#342 C4), lazy
    on first connector-related access. Returns True when this call
    ran it.

    Scan + all writes + completion marker commit in ONE storage
    transaction (BEGIN IMMEDIATE), so a concurrent connector write
    either lands entirely before the scan (and is fenced/normalized
    by it) or blocks on the writer lock and then sees the marker.
    The marker is re-checked inside the transaction, so two racing
    first accesses run the backfill exactly once; the loser sees
    the marker and does nothing. backfillStamp is strictly above
    every existing row updated_at of the tenant, hence above every
    stamp a pre-backfill client could have observed for an identity
    that has no cleared record.

    Per identity: tombstone present -> cleared {tomb_stamp, real}
    (eff unchanged; the value a later fold would write, so fold
    after backfill is a no-op on the waterline) and the tombstone
    row normalized to the server shape; credential only -> cleared
    {backfillStamp, migrationFence}; cleared already present ->
    normalized in place, stamp/kind never lowered (real is never
    overwritten by a fence, a fence is never re-stamped). A corrupt
    cleared row aborts the whole backfill (no marker, connector
    access fails closed until repaired); a corrupt credential or
    tombstone value does not block fencing -- the name alone
    identifies the identity and updated_at carries the stamp."""
    if db.get_secret_vault_meta(tenant_id, BACKFILL_META_KEY) is not None:
        return False
    keys = _master_keys()

    def build(rows, meta):
        if BACKFILL_META_KEY in meta:
            return {"result": None}
        max_updated = max(
            (_iso_to_ms(row["updated_at"]) or 0 for row in rows),
            default=0)
        backfill_stamp = max(_now_ms(), max_updated + 1)
        slots = {}
        for row in rows:
            parsed = _parse_connector_name(row["name"])
            if parsed is None:
                continue
            kind, suffix = parsed
            slots.setdefault(suffix, {})[kind] = row
        writes = []
        counts = {"fence": 0, "real": 0, "normalized": 0}
        for suffix in sorted(slots):
            slot = slots[suffix]
            cred_row = slot.get("credential")
            tomb_row = slot.get("tombstone")
            cleared_row = slot.get("cleared")
            cred_data = tomb_data = cleared_data = None
            if cred_row is not None:
                cred_data, _ = _parse_stored_object(
                    keys, tenant_id, cred_row)
            tomb_stamp = None
            if tomb_row is not None:
                tomb_data, _ = _parse_stored_object(
                    keys, tenant_id, tomb_row)
                tomb_stamp = _tomb_stamp_of(tomb_data, tomb_row)
            cleared_stamp = cleared_kind = None
            if cleared_row is not None:
                cleared_stamp, cleared_kind, cleared_data = \
                    _cleared_strict(keys, tenant_id, cleared_row)
            identity = _merge_identity(cleared_data, cred_data, tomb_data)
            if tomb_row is not None:
                writes.append(_pair_write_plan(
                    keys[0], tenant_id, tomb_row["name"],
                    {"deleted": True, "tomb_stamp": tomb_stamp,
                     "version": tomb_stamp, **identity},
                    _ms_to_iso(tomb_stamp)))
                counts["normalized"] += 1
            if cleared_row is not None:
                writes.append(_pair_write_plan(
                    keys[0], tenant_id, cleared_row["name"],
                    {"cleared_stamp": cleared_stamp,
                     "cleared_kind": cleared_kind, **identity},
                    cleared_row["updated_at"]))
                counts["normalized"] += 1
            elif tomb_row is not None:
                writes.append(_pair_write_plan(
                    keys[0], tenant_id,
                    _connector_sibling(suffix, "cleared"),
                    {"cleared_stamp": tomb_stamp,
                     "cleared_kind": "real", **identity},
                    now_iso()))
                counts["real"] += 1
            elif cred_row is not None:
                writes.append(_pair_write_plan(
                    keys[0], tenant_id,
                    _connector_sibling(suffix, "cleared"),
                    {"cleared_stamp": backfill_stamp,
                     "cleared_kind": "migrationFence", **identity},
                    now_iso()))
                counts["fence"] += 1
        marker = json.dumps(
            {"backfill_stamp": backfill_stamp, "at": now_iso()},
            sort_keys=True)
        return {"writes": writes,
                "meta_writes": {BACKFILL_META_KEY: marker},
                "result": counts}

    counts = db.transact_secrets(tenant_id, None, build)
    if counts is None:
        return False
    for event, count in counts.items():
        for _ in range(count):
            _counter("backfill_" + event, tenant_id, BACKFILL_META_KEY)
    _counter("backfill_done", tenant_id, BACKFILL_META_KEY)
    return True


