def update(auth, memory_id, body):
    row = _get_editable(auth, memory_id)
    fields = {}
    if "title" in body:
        fields["title"] = _clean(body["title"], "标题", MAX_TITLE_CHARS,
                                 required=True)
    if "content" in body:
        fields["content"] = _clean(body["content"], "内容",
                                   MAX_CONTENT_CHARS, required=True)
    if "category" in body:
        fields["category"] = _clean(body["category"], "分类",
                                    MAX_CATEGORY_CHARS)
    if "source" in body:
        fields["source"] = _clean(body["source"], "来源", MAX_SOURCE_CHARS)
    if "valid_until" in body:
        fields["valid_until"] = _parse_iso(body["valid_until"], "有效期")
    if "important" in body:
        fields["important"] = 1 if body["important"] else 0
    if "verified_at" in body:
        fields["verified_at"] = (
            _parse_iso(body["verified_at"], "核实时间") or _now_iso())
    if "task_id" in body and body["task_id"] is not None \
            and not isinstance(body["task_id"], str):
        raise MemoryError_(400, "task_id 格式不对")
    if "layer" in body and body["layer"] is not None \
            and not isinstance(body["layer"], str):
        raise MemoryError_(400, "层级只能是 shared / private / ephemeral")
    if "layer" in body and body["layer"] != row["layer"]:
        # Moving private -> shared is the explicit share act; moving
        # shared -> private is the author retracting it. Either way it
        # must be spelled out, never a side effect.
        layer = (body["layer"] or "").strip().lower()
        if layer not in LAYERS:
            raise MemoryError_(400, "层级只能是 shared / private / ephemeral")
        if layer == "ephemeral" and not (body.get("task_id") or row["task_id"]):
            raise MemoryError_(400, "临时层记忆要带 task_id, 任务结束才好归档")
        fields["layer"] = layer
        fields["task_id"] = (
            (body.get("task_id") or row["task_id"]) if layer == "ephemeral"
            else None)
    _check_secret_free(fields.get("title", ""), fields.get("content", ""),
                       fields.get("source", ""), fields.get("category", ""),
                       fields.get("task_id") or body.get("task_id") or "")
    if not fields:
        return public(row)
    # Editing is writing: an agent's substantive change that touches
    # the shared layer -- editing a shared entry, moving private ->
    # shared, or retracting shared -> private -- goes back to
    # pending and loses its confirmation, so "confirm a harmless
    # version, then swap the content" (or quietly unshare it) cannot
    # bypass the user's confirmation. Rejecting the pending edit
    # restores the pre-submit state (see reject()).
    effective_layer = fields.get("layer", row["layer"])
    # Every agent-writable field must be in this tuple: a field that
    # can be written but is not compared here is a confirmation-queue
    # bypass (verified_at was exactly that, wuse FAIL 6416889574 B1).
    # fields values are already normalized (verified_at/valid_until
    # via _parse_iso to UTC iso, matching the stored form), so a
    # same-value patch stays a noop and does not queue.
    content_changed = any(
        key in fields and fields[key] != row[key]
        for key in ("title", "content", "source", "category", "layer",
                    "valid_until", "important", "verified_at"))
    is_agent = auth.get("agent_id") is not None
    pending = bool(
        is_agent and content_changed
        and (row["layer"] == "shared" or effective_layer == "shared"
             or row["status"] == "pending"))
    if pending:
        fields["status"] = "pending"
        fields["confirmed_by"] = None
        fields["confirmed_at"] = None
    elif (not is_agent and fields.get("important")
            and not row["important"] and row["status"] == "active"):
        fields["confirmed_by"] = "tenant"
        fields["confirmed_at"] = _now_iso()
    _snapshot(row, auth)
    fields["version"] = row["version"] + 1
    fields["updated_at"] = _now_iso()
    stored = storage.update_memory_row(memory_id, auth["tenant_id"],
                                       fields)
    # A tenant edit of a still-pending entry is recorded, not an
    # effective mutation of its own: the queue item it touched is
    # still awaiting the confirm/reject decision.
    _journal(auth, memory_id, "update", row, stored,
             "pending" if pending else
             ("effective" if content_changed
              and stored["status"] != "pending" else "recorded"),
             group_id=(_pending_group(auth, memory_id, row)
                       if pending else None))
    return public(stored)


def delete(auth, memory_id):
    """Delete, journaled with the full row + revisions so undo
    resurrects it exactly; the journal row itself is never deleted.
    An agent deleting its own *confirmed shared* entry is a
    shared-layer write like any other: it queues as a pending
    delete (entry hidden from other agents, tenant confirm deletes,
    reject restores it) instead of bypassing the confirmation gate.
    Tenant deletes, and agent deletes of private/ephemeral/pending/
    rejected own entries, are effective at once."""
    row = _get_editable(auth, memory_id)
    before = {**row, "_revisions": storage.list_memory_revisions(
        memory_id, auth["tenant_id"])}
    if (auth.get("agent_id") is not None and row["layer"] == "shared"
            and row["status"] == "active"):
        stored = storage.update_memory_row(
            memory_id, auth["tenant_id"], {
                "status": "pending", "confirmed_by": None,
                "confirmed_at": None,
                "version": row["version"] + 1,
                "updated_at": _now_iso()})
        op = _journal(auth, memory_id, "delete", before, stored,
                      "pending", group_id=str(uuid.uuid4()))
        return {"deleted": False, "pending": True,
                "memory_id": row["memory_id"], "status": "pending",
                "op_id": op["op_id"]}
    storage.delete_memory(memory_id, auth["tenant_id"])
    op = _journal(auth, memory_id, "delete", before, None, "effective")
    return {"deleted": True, "memory_id": row["memory_id"],
            "op_id": op["op_id"]}


def _tenant_only(auth, what):
    if auth.get("agent_id") is not None:
        raise MemoryError_(403, f"{what}只能由用户本人做")


def confirm(auth, memory_id):
    """Tenant confirms a pending shared write: the whole pending
    streak becomes effective and other agents can read it.
    Confirming an already-active entry is idempotent (no state
    change, no duplicate journal row)."""
    _tenant_only(auth, "确认共享记忆写入")
    row = _get_visible(auth, memory_id)
    if row["status"] == "active":
        return {**public(row), "already_confirmed": True}
    if row["status"] != "pending":
        raise MemoryError_(409, "这条记忆不在待确认状态")
    ops = _ops(auth, memory_id)
    group_id = next((op["group_id"] for op in reversed(ops)
                     if op["decision"] == "pending"), None)
    streak = _streak_ops(ops, group_id)
    # Confirming a pending delete actually deletes; confirming any
    # other pending write activates it.
    if any(op["kind"] == "delete" and op["decision"] == "pending"
           for op in streak):
        storage.delete_memory(memory_id, auth["tenant_id"])
        stored = None
    else:
        now = _now_iso()
        stored = storage.update_memory_row(memory_id, auth["tenant_id"], {
            "status": "active", "confirmed_by": "tenant",
            "confirmed_at": now, "updated_at": now,
        })
    for op in streak:
        if op["decision"] == "pending":
            storage.update_memory_op(op["op_id"], auth["tenant_id"],
                                     {"decision": "effective"})
    op = _journal(auth, memory_id, "confirm", row, stored, "recorded",
                  group_id=group_id)
    if stored is None:
        return {"deleted": True, "memory_id": memory_id,
                "status": "deleted", "op_id": op["op_id"]}
    return {**public(stored), "op_id": op["op_id"]}


def reject(auth, memory_id):
    """Tenant rejects a pending shared write: it never takes
    effect. A rejected create is marked status='rejected' (author
    and tenant still see it, other agents never did); a rejected
    edit/move/rollback restores the exact pre-submit state, so the
    previously confirmed version is not lost. Rejecting an
    already-rejected entry is idempotent."""
    _tenant_only(auth, "拒绝共享记忆写入")
    row = _get_visible(auth, memory_id)
    if row["status"] == "rejected":
        return {**public(row), "already_rejected": True}
    if row["status"] != "pending":
        raise MemoryError_(
            409, "这条记忆不在待确认状态, 已生效的写入请用撤销")
    ops = _ops(auth, memory_id)
    group_id = next((op["group_id"] for op in reversed(ops)
                     if op["decision"] == "pending"), None)
    streak = [op for op in _streak_ops(ops, group_id)
              if op["decision"] == "pending"]
    restore = _snapshot_of(streak[0], "before") if streak else None
    if restore is None:
        _snapshot(row, auth)
        stored = storage.update_memory_row(
            memory_id, auth["tenant_id"], {
                "status": "rejected", "confirmed_by": None,
                "confirmed_at": None,
                "version": row["version"] + 1,
                "updated_at": _now_iso()})
    else:
        stored = _restore(auth, memory_id, restore)
    for op in streak:
        storage.update_memory_op(op["op_id"], auth["tenant_id"],
                                 {"decision": "rejected"})
    op = _journal(auth, memory_id, "reject", row, stored, "recorded",
                  group_id=group_id)
    return {**public(stored), "op_id": op["op_id"]}


def _entry_author(auth, memory_id, row, ops):
    if row is not None:
        return row["author_agent_id"]
    for op in reversed(ops):
        for which in ("after", "before"):
            snap = _snapshot_of(op, which)
            if snap and "author_agent_id" in snap:
                return snap["author_agent_id"]
    return None


def undo(auth, memory_id, op_id=None):
    """Undo the latest effective write, restoring the exact
    pre-write state (create -> gone, edit/rollback -> prior state,
    delete -> resurrected with revisions). Chain order is strict:
    only the latest not-yet-undone effective mutation can be
    undone; naming an older op_id is a 409, and the next undo then
    targets the previous write. Confirm/reject decisions are not
    undo targets -- undo reverts the underlying write. The tenant
    may undo anything in the tenant; an agent may undo only its
    own writes to its own entries (never a tenant write, never
    someone else's entry). The journal and audit traces stay."""
    row = storage.get_memory(memory_id, auth["tenant_id"])
    ops = _ops(auth, memory_id)
    if row is None and not ops:
        raise MemoryError_(404, "记忆不存在或不属于当前租户")
    is_agent = auth.get("agent_id") is not None
    if is_agent:
        if row is not None and not _visible(auth, row):
            raise MemoryError_(404, "记忆不存在或不属于当前租户")
        author = _entry_author(auth, memory_id, row, ops)
        if author != auth["agent_id"]:
            if row is None:
                # Deleted entry: do not leak that it ever existed.
                raise MemoryError_(404, "记忆不存在或不属于当前租户")
            raise MemoryError_(403, "只能撤销自己写的记忆")
    if row is not None and row["status"] == "pending":
        raise MemoryError_(
            409, "有待确认的写入, 先确认或拒绝再撤销")
    targets = [op for op in ops
               if op["kind"] in ("create", "update", "rollback",
                                 "delete")
               and op["decision"] == "effective"
               and not op["undone_by_op_id"]]
    if not targets:
        raise MemoryError_(409, "没有可撤销的已生效写入")
    target = targets[-1]
    if op_id is not None and op_id != target["op_id"]:
        raise MemoryError_(
            409, "撤销必须按链顺序: 先撤销最近一次已生效写入")
    if is_agent and target["actor_agent_id"] != auth["agent_id"]:
        raise MemoryError_(403, "只能撤销自己提交的写入")
    # A confirmed pending streak undoes to the pre-streak state,
    # not to an intermediate pending version.
    streak = _streak_ops(ops, target["group_id"]) \
        if target["group_id"] else [target]
    restore = _snapshot_of(streak[0], "before")
    stored = _restore(auth, memory_id, restore)
    op = _journal(auth, memory_id, "undo", row, stored, "recorded",
                  group_id=target["group_id"],
                  undoes_op_id=target["op_id"])
    for item in streak:
        if item["decision"] == "effective":
            storage.update_memory_op(
                item["op_id"], auth["tenant_id"],
                {"decision": "undone", "undone_by_op_id": op["op_id"]})
    if stored is None:
        return {"deleted": True, "memory_id": memory_id,
                "op_id": op["op_id"], "undone_op_id": target["op_id"]}
    return {**public(stored), "op_id": op["op_id"],
            "undone_op_id": target["op_id"]}


def ops(auth, memory_id):
    """The write journal for one entry (submit/confirm/reject/
    delete/undo trace), tenant or author only, snapshots stripped
    to layer/status/version/title -- never content."""
    row = storage.get_memory(memory_id, auth["tenant_id"])
    journal = _ops(auth, memory_id)
    if row is None and not journal:
        raise MemoryError_(404, "记忆不存在或不属于当前租户")
    if auth.get("agent_id") is not None:
        if row is not None and not _visible(auth, row):
            raise MemoryError_(404, "记忆不存在或不属于当前租户")
        if _entry_author(auth, memory_id, row,
                         journal) != auth["agent_id"]:
            if row is None:
                raise MemoryError_(404, "记忆不存在或不属于当前租户")
            raise MemoryError_(403, "写入记录只有作者和用户能看")

    def brief(snap):
        if not snap:
            return None
        return {k: snap.get(k) for k in
                ("layer", "status", "version", "title")}

    return {"ops": [{
        "op_id": op["op_id"], "seq": op["seq"], "kind": op["kind"],
        "actor_kind": op["actor_kind"],
        "actor_agent_id": op["actor_agent_id"],
        "decision": op["decision"], "group_id": op["group_id"],
        "undoes_op_id": op["undoes_op_id"],
        "undone_by_op_id": op["undone_by_op_id"],
        "before": brief(_snapshot_of(op, "before")),
        "after": brief(_snapshot_of(op, "after")),
        "created_at": op["created_at"],
    } for op in journal]}


def archive(auth, memory_id):
    row = _get_editable(auth, memory_id)
    if row["layer"] != "ephemeral":
        raise MemoryError_(409, "只有临时层记忆可以归档")
    return public(storage.update_memory_row(memory_id, auth["tenant_id"], {
        "status": "archived", "updated_at": _now_iso(),
    }))


def archive_task(auth, task_id, destroy=False):
    """Task end: archive (default) or destroy its ephemeral context.
    An agent only touches its own rows; the tenant touches all."""
    rows = [r for r in storage.list_memories(auth["tenant_id"])
            if r["layer"] == "ephemeral" and r["task_id"] == task_id
            and _editable(auth, r) and r["status"] != "archived"]
    for row in rows:
        if destroy:
            storage.delete_memory(row["memory_id"], auth["tenant_id"])
        else:
            storage.update_memory_row(row["memory_id"], auth["tenant_id"], {
                "status": "archived", "updated_at": _now_iso()})
    return {"task_id": task_id, "destroyed" if destroy else "archived":
            len(rows)}


