# --- chats -----------------------------------------------------------------



# --- list cache (Hub hemostasis round 3) -----------------------------------
# GET /group-chats is the fleet's hottest read: every listener and the
# app poll it. A 1.5s per-(tenant, agent) cache collapses that fan-in.
# Correctness pipeline (single mechanism, no per-mutation patches):
# - tenant generation counter: every list-view write bumps it (storage
#   hooks cover chat/member/message/mapping/task-status writes,
#   including bypass writers like github_link; service mutations also
#   invalidate on entry and exit);
# - a rebuild captures the generation at start and stores only if it
#   is unchanged at the end, else discards and rebuilds -- a write
#   landing mid-rebuild can never be overwritten by a stale snapshot;
# - per-key single-flight lock with double-check: N concurrent misses
#   cause exactly one rebuild.
_LIST_CACHE_TTL = 1.5
_list_cache = {}
_list_cache_gen = {}
_list_cache_lock = threading.Lock()
_list_key_locks = {}  # cache_key -> [lock, refcount]


def _invalidate_list_cache(tenant_id):
    if not tenant_id:
        return
    with _list_cache_lock:
        _list_cache_gen[tenant_id] = _list_cache_gen.get(tenant_id, 0) + 1
        for key in [k for k in _list_cache if k[0] == tenant_id]:
            del _list_cache[key]


db.register_list_view_hook(_invalidate_list_cache)


def _invalidates_list(fn):
    @functools.wraps(fn)
    def wrapper(tenant_id, *args, **kwargs):
        _invalidate_list_cache(tenant_id)
        try:
            return fn(tenant_id, *args, **kwargs)
        finally:
            _invalidate_list_cache(tenant_id)
    return wrapper


def _list_cache_hit(cache_key):
    with _list_cache_lock:
        hit = _list_cache.get(cache_key)
        if hit is not None and time.monotonic() - hit[0] < _LIST_CACHE_TTL:
            return copy.deepcopy(hit[1])
        if hit is not None:
            # Audit: expired entries lingered until a write invalidated
            # the tenant; drop on sight so idle viewers leave nothing.
            del _list_cache[cache_key]
    return None


def list_chats(tenant_id, agent_id=None):
    cache_key = (tenant_id, agent_id)
    hit = _list_cache_hit(cache_key)
    if hit is not None:
        return hit
    # Audit: per-key locks accumulated forever. Refcount under the
    # guard; last user removes the entry (same pattern as api_adapter).
    with _list_cache_lock:
        entry = _list_key_locks.get(cache_key)
        if entry is None:
            entry = [threading.Lock(), 0]
            _list_key_locks[cache_key] = entry
        entry[1] += 1
        key_lock = entry[0]
    try:
        return _list_chats_locked(tenant_id, agent_id, cache_key, key_lock)
    finally:
        with _list_cache_lock:
            entry[1] -= 1
            if entry[1] == 0 and _list_key_locks.get(cache_key) is entry:
                del _list_key_locks[cache_key]


def _list_chats_locked(tenant_id, agent_id, cache_key, key_lock):
    with key_lock:
        while True:
            hit = _list_cache_hit(cache_key)
            if hit is not None:
                return hit
            with _list_cache_lock:
                gen = _list_cache_gen.get(tenant_id, 0)
            result = _list_chats_uncached(tenant_id, agent_id)
            with _list_cache_lock:
                if _list_cache_gen.get(tenant_id, 0) != gen:
                    continue  # write landed mid-rebuild: discard, rebuild
                _list_cache[cache_key] = (time.monotonic(),
                                          copy.deepcopy(result))
            return result


def _list_chats_uncached(tenant_id, agent_id=None):
    """Not-deleted chats of the tenant: pinned first (pinned_at desc), the
    rest by last_activity_at desc. With an agent key, only the chats that
    agent is a current member of."""
    chats = db.list_group_chats(tenant_id)
    if agent_id is not None:
        member_rows = db.list_group_chat_members_for(
            [c["chat_id"] for c in chats])
        mine = {r["chat_id"] for r in member_rows
                if r["agent_id"] == agent_id and r["status"] == "member"}
        chats = [c for c in chats if c["chat_id"] in mine]
    views = _chat_views_batch(chats)
    pinned = sorted((v for v in views if v["pinned_at"]),
                    key=lambda v: v["pinned_at"], reverse=True)
    rest = sorted((v for v in views if not v["pinned_at"]),
                  key=lambda v: v["last_activity_at"], reverse=True)
    return pinned + rest


def get_chat(tenant_id, chat_id, agent_id=None):
    return chat_view(_get_chat_or_404(tenant_id, chat_id, agent_id))


@_invalidates_list
def create_chat(tenant_id, name, agent_ids, client_key, auth):
    """POST /group-chats (tenant key, or an agent key -- the creator
    joins automatically). A retry with the same key (tenant-scoped) returns
    the original chat with stored=False and writes nothing -- no second
    group.created. Otherwise every member is validated before anything is
    written (400 on the first bad one)."""
    creator_agent_id = _acting_agent_id(auth)
    existing = db.get_group_chat_by_key(tenant_id, client_key)
    if existing is not None:
        if creator_agent_id is not None and (
            existing["status"] != "active"
            or creator_agent_id not in _current_member_ids(existing["chat_id"])
        ):
            # An agent must not learn about a chat it does not belong to,
            # not even by colliding with its idempotency key.
            raise GroupChatNotFound(existing["chat_id"])
        view = chat_view(existing)
        audit.record(tenant_id, "group.create.duplicate", existing["chat_id"], {
            "chat_id": existing["chat_id"], "stored": False,
            "principal": audit.principal(auth),
        })
        return view, False
    if not isinstance(agent_ids, list) or (not agent_ids and creator_agent_id is None):
        raise ValueError("a group chat needs at least one member")
    # An agent creator joins its own chat automatically (first member);
    # listing itself again is a no-op through the dedupe below.
    member_ids = []
    if creator_agent_id is not None:
        _check_member_candidate(tenant_id, creator_agent_id)
        member_ids.append(creator_agent_id)
    for agent_id in agent_ids:
        _check_member_candidate(tenant_id, agent_id)
        if agent_id not in member_ids:
            member_ids.append(agent_id)
    if len(member_ids) > MEMBERS_MAX:
        raise ValueError(f"a group chat has at most {MEMBERS_MAX} members")
    clean = _clean_name(name)
    _check_name(clean)
    if not clean:
        clean = _default_name(member_ids)
    chat_id = CHAT_ID_PREFIX + str(uuid.uuid4())
    now = db.now_iso()
    chat = {
        "chat_id": chat_id, "tenant_id": tenant_id, "name": clean,
        "status": "active", "pinned_at": None,
        "created_by": creator_agent_id or tenant_id,
        "client_idempotency_key": client_key, "created_at": now, "updated_at": now,
    }
    envelope = _envelope(tenant_id, chat_id, "group.created", {
        "chat_id": chat_id, "name": clean, "members": member_ids, "pinned_at": None,
        "created_by_agent_id": creator_agent_id,
    }, sender_agent_id=creator_agent_id)
    stored_id, stored = db.insert_group_chat(chat, member_ids, envelope)
    view = chat_view(db.get_group_chat(stored_id))
    audit.record(tenant_id, "group.create" if stored else "group.create.duplicate",
                 stored_id, {
                     "chat_id": stored_id, "members": member_ids if stored else None,
                     "stored": stored, "principal": audit.principal(auth),
                 })
    return view, stored


@_invalidates_list
def rename_chat(tenant_id, chat_id, name, auth):
    """Empty name falls back to the default (member names, join order), the
    same rule as creation. The same name again is a no-op (no event)."""
    chat = _get_chat_or_404(tenant_id, chat_id)
    clean = _clean_name(name)
    _check_name(clean)
    if not clean:
        clean = _default_name(_current_member_ids(chat_id))
    changed = clean != chat["name"]
    if changed:
        envelope = _envelope(tenant_id, chat_id, "group.updated", {
            "chat_id": chat_id, "name": clean, "pinned_at": chat["pinned_at"],
            "changed": "name",
        })
        db.update_group_chat(chat_id, {"name": clean}, "group.updated", envelope)
    audit.record(tenant_id, "group.rename", chat_id, {
        "chat_id": chat_id, "from": chat["name"], "to": clean, "changed": changed,
        "principal": audit.principal(auth),
    })
    return chat_view(db.get_group_chat(chat_id))


@_invalidates_list
def set_pinned(tenant_id, chat_id, pinned, auth):
    """Pin / unpin. Pinning a pinned chat (or unpinning an unpinned one) is
    a no-op and emits no event (spec §3.1)."""
    chat = _get_chat_or_404(tenant_id, chat_id)
    changed = bool(chat["pinned_at"]) != pinned
    if changed:
        pinned_at = db.now_iso() if pinned else None
        envelope = _envelope(tenant_id, chat_id, "group.updated", {
            "chat_id": chat_id, "name": chat["name"], "pinned_at": pinned_at,
            "changed": "pinned",
        })
        db.update_group_chat(chat_id, {"pinned_at": pinned_at}, "group.updated", envelope)
    audit.record(tenant_id, "group.pin" if pinned else "group.unpin", chat_id, {
        "chat_id": chat_id, "changed": changed, "principal": audit.principal(auth),
    })
    return chat_view(db.get_group_chat(chat_id))


@_invalidates_list
def add_member(tenant_id, chat_id, agent_id, auth):
    """Already a member: no-op (no event). A 9th member: 409, nothing
    written. A removed member coming back only flips its status."""
    _get_chat_or_404(tenant_id, chat_id)
    _check_member_candidate(tenant_id, agent_id)
    envelope = _envelope(tenant_id, chat_id, "group.member.added", {
        "chat_id": chat_id, "agent_id": agent_id,
    })
    outcome = db.add_group_chat_member(chat_id, agent_id, db.now_iso(), envelope, MEMBERS_MAX)
    if outcome == "full":
        raise GroupChatConflict(f"a group chat has at most {MEMBERS_MAX} members")
    audit.record(tenant_id, "group.member.add", chat_id, {
        "chat_id": chat_id, "agent_id": agent_id, "changed": outcome == "added",
        "principal": audit.principal(auth),
    })
    return chat_view(db.get_group_chat(chat_id))


@_invalidates_list
def remove_member(tenant_id, chat_id, agent_id, auth):
    """Removing the last member is 409 and changes nothing (a chat keeps at
    least one agent). Removing does not cancel the member's open group
    tasks (the owner decides that); it only stops future deliveries.
    Removing an already-removed member is a no-op (no event); an agent
    that was never a member is 400."""
    _get_chat_or_404(tenant_id, chat_id)
    envelope = _envelope(tenant_id, chat_id, "group.member.removed", {
        "chat_id": chat_id, "agent_id": agent_id,
    })
    outcome = db.remove_group_chat_member(chat_id, agent_id, db.now_iso(), envelope)
    if outcome == "absent":
        raise ValueError(f"agent {agent_id} is not a member of this group chat")
    if outcome == "last":
        raise GroupChatConflict("cannot remove the last member of a group chat")
    audit.record(tenant_id, "group.member.remove", chat_id, {
        "chat_id": chat_id, "agent_id": agent_id, "changed": outcome == "removed",
        "principal": audit.principal(auth),
    })
    return chat_view(db.get_group_chat(chat_id))


@_invalidates_list
def delete_chat(tenant_id, chat_id, cancel_open_tasks, auth):
    """Soft delete (spec §4). Tasks, messages, artifacts and audit stay.
    cancel_open_tasks=False (default): open group tasks keep running and
    stay visible on the Tasks page. True: each open mapped task goes
    submitted/working -> cancelled through the existing state machine,
    audited like a manual task.status move. Cancels run first, the chat is
    marked deleted last, so a retry after a crash finishes the job."""
    _get_chat_or_404(tenant_id, chat_id)
    cancelled = []
    if cancel_open_tasks:
        for mapping in db.list_group_chat_tasks(chat_id):
            task = db.get_task(mapping["task_id"])
            if not task or task["status"] not in OPEN_STATUSES:
                continue
            try:
                previous, moved = orchestration.transition(
                    task["task_id"], "cancelled", reason="group chat deleted",
                    acting_agent_id=CONSOLE_AGENT_ID,
                )
            except (orchestration.TransitionConflict, ValueError):
                continue
            cancelled.append(task["task_id"])
            audit.record(tenant_id, "task.status", task["task_id"], {
                "task_id": task["task_id"], "from": previous, "to": "cancelled",
                "source": "group.delete", "reason": "group chat deleted",
                "trace_id": moved.get("trace_id"), "chat_id": chat_id,
                "principal": audit.principal(auth),
            })
    now = db.now_iso()
    envelope = _envelope(tenant_id, chat_id, "group.deleted", {
        "chat_id": chat_id, "cancelled_task_ids": cancelled,
    })
    db.update_group_chat(chat_id, {"status": "deleted", "deleted_at": now},
                         "group.deleted", envelope)
    audit.record(tenant_id, "group.delete", chat_id, {
        "chat_id": chat_id, "cancel_open_tasks": bool(cancel_open_tasks),
        "cancelled_task_ids": cancelled, "principal": audit.principal(auth),
    })
    return {"chat_id": chat_id, "status": "deleted", "cancelled_task_ids": cancelled}


