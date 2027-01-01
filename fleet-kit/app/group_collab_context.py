# --- shared context ---------------------------------------------------------

def _context_view(chat_id, row):
    if row is None:
        return {"chat_id": chat_id, "version": 0, "entries": [],
                "updated_by": None, "updated_at": None}
    return {"chat_id": chat_id, "version": row["version"],
            "entries": loads_stored_json(row["entries_json"], [], _is_context_entry),
            "updated_by": row["updated_by"], "updated_at": row["updated_at"]}


def _fingerprint_view(tenant_id, chat_id, view):
    """Additive fingerprint manifest on a context view. Hashes only;
    entry text stays behind the same ACL as the view itself."""
    acl = fingerprint_service.acl_version(
        tenant_id, chat_id, gc._current_member_ids(chat_id))
    fingerprints = {
        e["entry_id"]: fingerprint_service.entry_fingerprint(
            tenant_id, chat_id, acl, e)
        for e in view["entries"]
        if isinstance(e.get("entry_id"), str) and e["entry_id"]}
    view["schema_version"] = fingerprint_service.SCHEMA_VERSION
    view["acl_version"] = acl
    view["fingerprints"] = fingerprints
    view["manifest_fingerprint"] = fingerprint_service.manifest_fingerprint(
        tenant_id, chat_id, acl, view["version"], fingerprints)
    return view


def get_shared_context(tenant_id, chat_id, auth):
    _chat(tenant_id, chat_id, auth)
    with db.connect() as conn:
        _ensure(conn)
        row = conn.execute(
            "SELECT * FROM group_shared_context WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        conn.commit()
    return _fingerprint_view(
        tenant_id, chat_id, _context_view(chat_id, dict(row) if row else None))


def sync_shared_context(tenant_id, chat_id, known, known_manifest,
                        known_version, known_acl_version, auth):
    """Incremental sync: ACL first (non-member / other tenant get the
    same 404, fingerprint hit or not), then a server-recomputed
    delta. See app/context_fingerprint.py for fallback rules."""
    _chat(tenant_id, chat_id, auth)
    with db.connect() as conn:
        _ensure(conn)
        row = conn.execute(
            "SELECT * FROM group_shared_context WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        conn.commit()
    view = _context_view(chat_id, dict(row) if row else None)
    # Membership is re-read after the context row so a removal landing
    # during the read changes the ACL version (full resync for the
    # remaining members) instead of blessing a stale cache.
    acl = fingerprint_service.acl_version(
        tenant_id, chat_id, gc._current_member_ids(chat_id))
    return fingerprint_service.sync_delta(
        tenant_id, chat_id, acl, view["version"], view["entries"], known,
        known_manifest=known_manifest, known_version=known_version,
        known_acl_version=known_acl_version)


def apply_context_op(tenant_id, chat_id, op, text, expected_version,
                     client_key, auth):
    """Returns (view, stored). Raises ValueError (400) /
    gc.GroupChatConflict (409: stale expected_version, caps)."""
    chat = _chat(tenant_id, chat_id, auth)
    if op not in ("append", "clear"):
        raise ValueError("op must be 'append' or 'clear'")
    if op == "append":
        if not isinstance(text, str) or not text.strip():
            raise ValueError(
                f"context text must be 1-{CONTEXT_TEXT_MAX_LENGTH} characters")
        if len(text) > CONTEXT_TEXT_MAX_LENGTH:
            raise ValueError(
                f"context text must be 1-{CONTEXT_TEXT_MAX_LENGTH} characters")
    if expected_version is not None and (
            not isinstance(expected_version, int) or expected_version < 0):
        raise ValueError("expected_version must be a non-negative integer")
    author = gc._acting_agent_id(auth)
    now = db.now_iso()
    with db.connect() as conn:
        _ensure(conn)
        conn.execute("BEGIN IMMEDIATE")
        seen = conn.execute(
            "SELECT result_version FROM group_shared_context_ops "
            "WHERE chat_id = ? AND client_idempotency_key = ?",
            (chat_id, client_key)).fetchone()
        row = conn.execute(
            "SELECT * FROM group_shared_context WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        current = dict(row) if row else None
        if seen is not None:
            conn.rollback()
            return _context_view(chat_id, current), False
        version = current["version"] if current else 0
        if expected_version is not None and expected_version != version:
            conn.rollback()
            raise gc.GroupChatConflict(
                f"shared context version conflict: expected "
                f"{expected_version}, current {version}")
        entries = (loads_stored_json(current["entries_json"], [], _is_context_entry)
                   if current else [])
        if op == "append":
            if len(entries) >= CONTEXT_MAX_ENTRIES:
                conn.rollback()
                raise gc.GroupChatConflict(
                    f"shared context is full ({CONTEXT_MAX_ENTRIES} entries); "
                    "clear it first")
            if sum(len(e["text"]) for e in entries) + len(text) > CONTEXT_MAX_CHARS:
                conn.rollback()
                raise gc.GroupChatConflict(
                    f"shared context exceeds {CONTEXT_MAX_CHARS} characters; "
                    "clear it first")
            entries.append({"entry_id": "ctx-" + str(uuid.uuid4()),
                            "text": text, "author_agent_id": author,
                            "created_at": now})
        else:
            entries = []
        new_version = version + 1
        conn.execute(
            "INSERT INTO group_shared_context "
            "(chat_id, tenant_id, version, entries_json, updated_by, updated_at) "
            "VALUES (?,?,?,?,?,?) ON CONFLICT(chat_id) DO UPDATE SET "
            "version = excluded.version, entries_json = excluded.entries_json, "
            "updated_by = excluded.updated_by, updated_at = excluded.updated_at",
            (chat_id, tenant_id, new_version, json.dumps(entries), author, now))
        conn.execute(
            "INSERT INTO group_shared_context_ops "
            "(chat_id, client_idempotency_key, op, result_version, created_at) "
            "VALUES (?,?,?,?,?)",
            (chat_id, client_key, op, new_version, now))
        envelope = gc._envelope(tenant_id, chat_id, "group.context.updated", {
            "chat_id": chat_id, "op": op, "version": new_version,
            "entries": len(entries), "author_agent_id": author,
        }, sender_agent_id=author)
        db.insert_hub_event(conn, tenant_id=tenant_id, task_id=chat_id,
                            event_type="group.context.updated",
                            envelope=envelope)
        conn.commit()
    audit.record(tenant_id, f"group.context.{op}", chat_id, {
        "chat_id": chat_id, "version": new_version,
        "principal": audit.principal(auth)})
    return get_shared_context(tenant_id, chat_id, auth), True


def _context_snapshot(chat_id):
    with db.connect() as conn:
        _ensure(conn)
        row = conn.execute(
            "SELECT * FROM group_shared_context WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        conn.commit()
    view = _context_view(chat_id, dict(row) if row else None)
    lines = [f"Shared context (version {view['version']}):"]
    if view["entries"]:
        lines += [f"- [{e.get('author_agent_id') or 'owner'}] {e['text']}"
                  for e in view["entries"][-20:]]
    else:
        lines.append("- (empty)")
    return "\n".join(lines)


