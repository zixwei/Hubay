"""Global search storage rows (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. External names
(connect) stay in / are re-exported by the package
__init__ and are resolved lazily so monkeypatching storage.<name>
still takes effect.
"""


def connect(*args, **kwargs):
    from app.storage import connect as _impl
    return _impl(*args, **kwargs)


# --- Global search (GET /search) -------------------------------------------
#
# Read-only LIKE search across tasks (title + task.body text), task
# messages and group-chat messages. Isolation mirrors the read routes:
# tenant key = whole tenant; agent key = tasks it participates in
# (assignee / creator / message sender or recipient, same rule as
# list_tasks) and group chats it is a current member of. Deleted group
# chats (status != 'active') never surface. Message text is read from
# the payload's text-like fields only, so a query never matches JSON
# keys or ids inside the payload. LIKE wildcards in the query are
# escaped by the caller (app.search) and matched literally with
# ESCAPE '\'; Chinese substrings match as-is.

def _message_text_expr(alias):
    parts = []
    for field in ("text", "body", "summary", "message"):
        extract = f"json_extract({alias}.payload, '$.{field}')"
        parts.append(f"CASE WHEN typeof({extract}) = 'text' THEN {extract} END")
    return (f"CASE WHEN json_valid({alias}.payload) "
            f"THEN COALESCE({', '.join(parts)}) END")


def _task_participant_clause(alias):
    # Group-mapped tasks: current members only (removed members lose
    # access except own assigned copy); other tasks: assignee,
    # creator, or message party. 6 placeholders, same agent id.
    return (
        f"(({alias}.agent_id = ? AND EXISTS (SELECT 1 FROM group_chat_tasks gct0"
        f" WHERE gct0.task_id = {alias}.task_id))"
        f" OR (EXISTS (SELECT 1 FROM group_chat_tasks gct"
        f" JOIN group_chat_members gcm ON gcm.chat_id = gct.chat_id"
        f" WHERE gct.task_id = {alias}.task_id AND gcm.agent_id = ?"
        " AND gcm.status = 'member'))"
        f" OR (NOT EXISTS (SELECT 1 FROM group_chat_tasks gct2"
        f" WHERE gct2.task_id = {alias}.task_id)"
        f" AND ({alias}.agent_id = ? OR {alias}.created_by_agent_id = ?"
        f" OR EXISTS (SELECT 1 FROM messages pm"
        f" WHERE pm.task_id = {alias}.task_id"
        " AND (pm.sender_agent_id = ? OR pm.recipient_agent_id = ?)))))"
    )


def search_tasks(tenant_id, pattern, participant_agent_id=None, limit=20):
    """Tasks whose title or task.body text matches `pattern` (a LIKE
    pattern with ESCAPE '\\'). body_text is the earliest body, or the
    earliest matching body when the match is in a later appended body,
    so the snippet can show the hit."""
    text = _message_text_expr("m")
    conditions = [
        "t.tenant_id = ?",
        # A group message fans out to one dispatch task per member with
        # the message text in title + body; those copies are searched
        # once as group_message, not once per member as tasks. Handoff
        # tasks are real work and stay. Replies on dispatch tasks still
        # surface under task_message.
        "NOT EXISTS (SELECT 1 FROM group_chat_tasks gct"
        " WHERE gct.task_id = t.task_id AND gct.kind = 'dispatch')",
        "(t.title LIKE ? ESCAPE '\\' OR EXISTS ("
        "SELECT 1 FROM messages m WHERE m.task_id = t.task_id"
        " AND m.tenant_id = t.tenant_id AND m.event_type = 'task.body'"
        f" AND {text} LIKE ? ESCAPE '\\'))",
    ]
    params = [pattern, tenant_id, pattern, pattern]
    if participant_agent_id is not None:
        conditions.append(_task_participant_clause("t"))
        params.extend([participant_agent_id] * 6)
    params.append(limit)
    with connect() as conn:
        rows = conn.execute(
            "SELECT t.task_id, t.title, t.status, t.agent_id,"
            " t.created_by_agent_id, t.created_at, t.updated_at,"
            f" (SELECT {text} FROM messages m"
            "  WHERE m.task_id = t.task_id AND m.tenant_id = t.tenant_id"
            "  AND m.event_type = 'task.body'"
            f"  ORDER BY ({text} LIKE ? ESCAPE '\\') DESC,"
            "  m.created_at, m.rowid LIMIT 1) AS body_text"
            f" FROM tasks t WHERE {' AND '.join(conditions)}"
            " ORDER BY t.updated_at DESC, t.rowid DESC LIMIT ?",
            tuple(params),
        ).fetchall()
    return [dict(r) for r in rows]

def search_task_messages(tenant_id, pattern, participant_agent_id=None,
                         limit=20):
    """Task messages (task.body excluded: the body is searched as part
    of its task, so it never shows up twice) whose text matches."""
    text = _message_text_expr("m")
    conditions = [
        "m.tenant_id = ?",
        "t.tenant_id = ?",
        "m.event_type != 'task.body'",
        f"{text} LIKE ? ESCAPE '\\'",
    ]
    params = [tenant_id, tenant_id, pattern]
    if participant_agent_id is not None:
        conditions.append(_task_participant_clause("t"))
        params.extend([participant_agent_id] * 6)
    params.append(limit)
    with connect() as conn:
        rows = conn.execute(
            "SELECT m.message_id, m.task_id, m.event_type,"
            " m.sender_agent_id, m.recipient_agent_id, m.created_at,"
            f" {text} AS text, t.title AS task_title, t.status AS task_status"
            " FROM messages m JOIN tasks t ON t.task_id = m.task_id"
            f" WHERE {' AND '.join(conditions)}"
            " ORDER BY m.created_at DESC, m.rowid DESC LIMIT ?",
            tuple(params),
        ).fetchall()
    return [dict(r) for r in rows]


def search_group_messages(tenant_id, pattern, member_agent_id=None,
                          limit=20):
    """Group-chat messages in active chats of this tenant; an agent key
    only sees chats it is a current member of (same rule as list/get)."""
    conditions = [
        "gm.tenant_id = ?",
        "gc.tenant_id = ?",
        "gc.status = 'active'",
        "gm.text LIKE ? ESCAPE '\\'",
    ]
    params = [tenant_id, tenant_id, pattern]
    if member_agent_id is not None:
        conditions.append(
            "EXISTS (SELECT 1 FROM group_chat_members gcm"
            " WHERE gcm.chat_id = gm.chat_id AND gcm.agent_id = ?"
            " AND gcm.status = 'member')"
        )
        params.append(member_agent_id)
    params.append(limit)
    with connect() as conn:
        rows = conn.execute(
            "SELECT gm.group_message_id, gm.chat_id, gm.sender_agent_id,"
            " gm.text, gm.created_at, gc.name AS chat_name"
            " FROM group_messages gm"
            " JOIN group_chats gc ON gc.chat_id = gm.chat_id"
            f" WHERE {' AND '.join(conditions)}"
            " ORDER BY gm.created_at DESC, gm.rowid DESC LIMIT ?",
            tuple(params),
        ).fetchall()
    return [dict(r) for r in rows]
