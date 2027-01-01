
LAYERS = ("shared", "private", "ephemeral")
MAX_TITLE_CHARS = 200
MAX_CONTENT_CHARS = 100000
MAX_CATEGORY_CHARS = 64
MAX_SOURCE_CHARS = 500

# Narrow, high-confidence credential shapes. Deliberately conservative:
# a false refusal is recoverable (rephrase), a leaked key in a shared
# notebook is not.
_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
)


class MemoryError_(ValueError):
    """Refused memory operation; ``status`` is the HTTP status and the
    message is the user-facing Chinese detail."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def _now():
    return datetime.now(timezone.utc)


def _now_iso():
    return _now().isoformat()


def _parse_iso(value, field):
    """Optional ISO-8601 timestamp -> normalized UTC iso, or 400."""
    if value is None or value == "":
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise MemoryError_(400, f"{field} 时间格式不对, 请用 ISO 时间") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat()


def _check_secret_free(*texts):
    for text in texts:
        for pattern in _SECRET_PATTERNS:
            if pattern.search(text or ""):
                raise MemoryError_(
                    400,
                    "内容里像是有密钥, 密钥不要放进记忆库, 请放进密钥库")


def _clean(value, field, max_chars, required=False):
    if value is not None and not isinstance(value, str):
        raise MemoryError_(400, f"{field}格式不对")
    text = (value or "").strip()
    if required and not text:
        raise MemoryError_(400, f"{field}不能为空")
    if text and len(text) > max_chars:
        raise MemoryError_(400, f"{field}太长, 最多 {max_chars} 个字符")
    return text or ""


def _is_expired(row, now=None):
    if not row.get("valid_until"):
        return False
    try:
        until = datetime.fromisoformat(row["valid_until"])
    except ValueError:
        return False
    return until <= (now or _now())


def public(row):
    return {
        "memory_id": row["memory_id"],
        "layer": row["layer"],
        "owner_agent_id": row["owner_agent_id"],
        "category": row["category"],
        "title": row["title"],
        "content": row["content"],
        "source": row["source"],
        "author_kind": row["author_kind"],
        "author_agent_id": row["author_agent_id"],
        "important": bool(row["important"]),
        "status": row["status"],
        "task_id": row["task_id"],
        "verified_at": row["verified_at"],
        "valid_until": row["valid_until"],
        "expired": _is_expired(row),
        "confirmed_by": row["confirmed_by"],
        "confirmed_at": row["confirmed_at"],
        "version": row["version"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _visible(auth, row):
    """Layer isolation, hard-coded. Tenant (the user) sees everything in
    their own tenant; an agent sees shared-active rows plus its own
    private/ephemeral/pending rows."""
    if auth.get("agent_id") is None:
        return True
    me = auth["agent_id"]
    if row["layer"] == "shared" and row["status"] == "active":
        return True
    return row["owner_agent_id"] == me or row["author_agent_id"] == me


def _editable(auth, row):
    """Only the author (or the tenant) edits/deletes: another agent
    adds its own entry instead of silently rewriting someone else's."""
    if auth.get("agent_id") is None:
        return True
    return row["author_agent_id"] == auth["agent_id"]


def _get_visible(auth, memory_id):
    row = storage.get_memory(memory_id, auth["tenant_id"])
    if row is None or not _visible(auth, row):
        raise MemoryError_(404, "记忆不存在或不属于当前租户")
    return row


def _get_editable(auth, memory_id):
    row = _get_visible(auth, memory_id)
    if not _editable(auth, row):
        raise MemoryError_(403, "只能改自己写的记忆, 有不同意见请另写一条")
    return row


# --- Write journal (confirmation queue + undo chain) -----------------
#
# One memory_write_ops row per submit/decision. decision lifecycle:
# a shared-touching agent submit starts 'pending'; tenant confirm
# flips the whole pending streak (same group_id) to 'effective';
# tenant reject flips it to 'rejected' and restores the pre-streak
# state; tenant/private/ephemeral writes are 'effective' at once;
# undo flips its target (and streak) to 'undone'. confirm/reject/
# undo rows themselves are 'recorded' -- decisions are audited, not
# undo targets; undo always targets the latest effective mutation,
# which is what makes the chain order strict.

def _journal(auth, memory_id, kind, before, after, decision,
             group_id=None, undoes_op_id=None):
    return storage.insert_memory_op({
        "op_id": str(uuid.uuid4()),
        "tenant_id": auth["tenant_id"],
        "memory_id": memory_id,
        "kind": kind,
        "actor_kind": auth.get("auth_kind") or "tenant",
        "actor_agent_id": auth.get("agent_id"),
        "decision": decision,
        "group_id": group_id,
        "undoes_op_id": undoes_op_id,
        "undone_by_op_id": None,
        "before_json": (json.dumps(before, ensure_ascii=False)
                        if before is not None else None),
        "after_json": (json.dumps(after, ensure_ascii=False)
                       if after is not None else None),
        "created_at": _now_iso(),
    })


def _ops(auth, memory_id):
    return storage.list_memory_ops(memory_id, auth["tenant_id"])


def _pending_group(auth, memory_id, row):
    """Group id for a new pending submit: editing an already-pending
    entry joins its streak (one queue item); anything else starts a
    new streak."""
    if row is not None and row["status"] == "pending":
        for op in reversed(_ops(auth, memory_id)):
            if op["decision"] == "pending" and op["group_id"]:
                return op["group_id"]
    return str(uuid.uuid4())


def _streak_ops(ops, group_id):
    return [op for op in ops if group_id and op["group_id"] == group_id
            and op["kind"] in ("create", "update", "rollback",
                               "delete")]


def _snapshot_of(op, which):
    raw = op.get(f"{which}_json")
    return json.loads(raw) if raw else None


_RESTORE_FIELDS = (
    "layer", "owner_agent_id", "category", "title", "content",
    "source", "author_kind", "author_agent_id", "important",
    "status", "task_id", "verified_at", "valid_until",
    "confirmed_by", "confirmed_at",
)


def _restore(auth, memory_id, snapshot):
    """Put the entry back to ``snapshot`` (a full row dict), or remove
    it when snapshot is None (undo/reject of a create). Restoring
    over a live row snapshots the current version into revisions
    first and bumps the version, so history stays monotonic;
    resurrecting a deleted row reinserts it (and its revisions,
    carried in the delete journal) exactly as it was."""
    current = storage.get_memory(memory_id, auth["tenant_id"])
    if snapshot is None:
        if current is not None:
            storage.delete_memory(memory_id, auth["tenant_id"])
        return None
    revisions = snapshot.get("_revisions") or []
    if current is None:
        row = {k: snapshot[k] for k in (
            "memory_id", "tenant_id", *_RESTORE_FIELDS, "version",
            "created_at", "updated_at")}
        restored = storage.insert_memory(row)
        for rev in revisions:
            storage.insert_memory_revision(rev)
        return restored
    _snapshot(current, auth)
    fields = {k: snapshot[k] for k in _RESTORE_FIELDS}
    fields["version"] = current["version"] + 1
    fields["updated_at"] = _now_iso()
    return storage.update_memory_row(memory_id, auth["tenant_id"],
                                     fields)


def create(auth, body, _memory_id=None):
    # _memory_id is import-only (restoring an exported entry keeps its
    # identity so re-importing the same file stays idempotent); the
    # public create endpoint never passes it, so clients cannot pick
    # ids through POST /memories.
    if body.get("layer") is not None and not isinstance(body["layer"], str):
        raise MemoryError_(400, "层级只能是 shared / private / ephemeral")
    if body.get("task_id") is not None and not isinstance(body["task_id"], str):
        raise MemoryError_(400, "task_id 格式不对")
    layer = (body.get("layer") or "private").strip().lower()
    if layer not in LAYERS:
        raise MemoryError_(400, "层级只能是 shared / private / ephemeral")
    title = _clean(body.get("title"), "标题", MAX_TITLE_CHARS, required=True)
    content = _clean(body.get("content"), "内容", MAX_CONTENT_CHARS,
                     required=True)
    category = _clean(body.get("category"), "分类", MAX_CATEGORY_CHARS)
    source = _clean(body.get("source"), "来源", MAX_SOURCE_CHARS)
    task_id = (body.get("task_id") or "").strip() or None
    _check_secret_free(title, content, source, category, task_id or "")
    if layer == "ephemeral" and not task_id:
        raise MemoryError_(400, "临时层记忆要带 task_id, 任务结束才好归档")
    if layer != "ephemeral":
        task_id = None
    important = bool(body.get("important"))
    is_agent = auth.get("agent_id") is not None
    # Every agent write into the shared layer waits in the
    # confirmation queue; the user's own writes are confirmed by
    # definition, and private/ephemeral writes are the author's own
    # notebook, effective at once.
    pending = layer == "shared" and is_agent
    now = _now_iso()
    row = {
        "memory_id": _memory_id or str(uuid.uuid4()),
        "tenant_id": auth["tenant_id"],
        "layer": layer,
        "owner_agent_id": auth.get("agent_id"),
        "category": category,
        "title": title,
        "content": content,
        "source": source,
        "author_kind": auth.get("auth_kind") or "tenant",
        "author_agent_id": auth.get("agent_id"),
        "important": 1 if important else 0,
        "status": "pending" if pending else "active",
        "task_id": task_id,
        "verified_at": _parse_iso(body.get("verified_at"), "核实时间") or now,
        "valid_until": _parse_iso(body.get("valid_until"), "有效期"),
        "confirmed_by": None if pending else (
            None if is_agent else "tenant"),
        "confirmed_at": None if pending or is_agent else now,
        "version": 1,
        "created_at": now,
        "updated_at": now,
    }
    stored = storage.insert_memory(row)
    _journal(auth, stored["memory_id"], "create", None, stored,
             "pending" if pending else "effective",
             group_id=str(uuid.uuid4()) if pending else None)
    return public(stored)


def list_memories(auth, layer=None, category=None, query=None,
                  include_archived=False):
    rows = [r for r in storage.list_memories(auth["tenant_id"])
            if _visible(auth, r)]
    if layer:
        if layer not in LAYERS:
            raise MemoryError_(400, "层级只能是 shared / private / ephemeral")
        rows = [r for r in rows if r["layer"] == layer]
    if category:
        rows = [r for r in rows if r["category"] == category]
    if not include_archived:
        rows = [r for r in rows if r["status"] != "archived"]
    if query:
        needle = query.strip().lower()
        rows = [r for r in rows
                if needle in r["title"].lower()
                or needle in r["content"].lower()
                or needle in r["category"].lower()]
    now = _now()
    # Down-weight expired: still listed and marked, sorted last.
    rows.sort(key=lambda r: (_is_expired(r, now),))
    return {"memories": [public(r) for r in rows]}


def get(auth, memory_id):
    return public(_get_visible(auth, memory_id))


def _snapshot(row, auth):
    storage.insert_memory_revision({
        "memory_id": row["memory_id"],
        "tenant_id": row["tenant_id"],
        "version": row["version"],
        "layer": row["layer"],
        # Status at snapshot time: a pending-era version was never
        # confirmed and must stay hidden from other agents even after
        # a later version is confirmed (see revisions()).
        "status": row["status"],
        "category": row["category"],
        "title": row["title"],
        "content": row["content"],
        "source": row["source"],
        "editor_kind": auth.get("auth_kind") or "tenant",
        "editor_agent_id": auth.get("agent_id"),
        "valid_until": row["valid_until"],
        "created_at": _now_iso(),
    })


