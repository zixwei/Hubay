"""Group chat storage rows (storage split, move-only).

Moved verbatim from app/storage/__init__.py; names re-exported there so
callers/tests using storage.<name> are unchanged. connect/insert_hub_event/
now_iso/_sanitize_nonfinite stay in the package __init__ and are resolved
lazily so monkeypatching storage.<name> still takes effect.
"""
import json
import sqlite3

from app.messaging import (clean_surrogates, clean_surrogates_deep,
                           loads_stored_json)


def connect():
    from app.storage import connect as _connect
    return _connect()


def insert_hub_event(*args, **kwargs):
    from app.storage import insert_hub_event as _insert_hub_event
    return _insert_hub_event(*args, **kwargs)


def now_iso():
    from app.storage import now_iso as _now_iso
    return _now_iso()


def _sanitize_nonfinite(value):
    from app.storage import _sanitize_nonfinite as _sanitize
    return _sanitize(value)


# --- Group chat v0.1 (docs/group-chat-spec-v0.1.md) ---
#
# Every mutator writes its group.* outbox row with insert_hub_event on the
# SAME connection, before the one commit (design §1.4), and writes it only
# when the business row actually changed, so a no-op never emits an event.

GROUP_CHAT_COLUMNS = ("name", "status", "pinned_at", "deleted_at")


def _group_chat_row(row):
    # F6r phase 2 read tolerance (stored-poison name etc.).
    return clean_surrogates_deep(dict(row)) if row else None


def _group_message_row(row):
    if not row:
        return None
    d = dict(row)
    d.setdefault("sender_agent_id", None)
    d["mentions"] = loads_stored_json(d["mentions"], None, str)
    d["deliveries"] = loads_stored_json(d["deliveries"], [], dict)
    # Stored poison in JSON columns revives on loads; degrade on read.
    return clean_surrogates_deep(d)


# List-view write hooks: group_chats registers its cache invalidator
# here so EVERY storage write that can change the group list view
# (chat row, members, group messages, task mappings, reply messages)
# invalidates through one pipeline, including bypass writers such as
# github_link that insert group messages directly.
_list_view_hooks = []


def register_list_view_hook(fn):
    if fn not in _list_view_hooks:
        _list_view_hooks.append(fn)


def _notify_list_view_write(tenant_id):
    if not tenant_id:
        return
    for fn in list(_list_view_hooks):
        try:
            fn(tenant_id)
        except Exception:
            pass


def insert_group_chat(chat, member_ids, envelope):
    """Insert a chat, its members (join order = list order) and its
    group.created event in one transaction. Returns (chat_id, stored): a
    (tenant_id, client_idempotency_key) already taken writes nothing and
    returns the existing chat id with stored=False."""
    with connect() as conn:
        try:
            conn.execute(
                "INSERT INTO group_chats (chat_id, tenant_id, name, status, pinned_at, created_by, client_idempotency_key, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (chat["chat_id"], chat["tenant_id"], chat["name"], chat["status"],
                 chat["pinned_at"], chat["created_by"], chat["client_idempotency_key"],
                 chat["created_at"], chat["updated_at"]),
            )
        except sqlite3.IntegrityError:
            conn.rollback()
            row = conn.execute(
                "SELECT chat_id FROM group_chats WHERE tenant_id = ? AND client_idempotency_key = ?",
                (chat["tenant_id"], chat["client_idempotency_key"]),
            ).fetchone()
            if row is None:
                raise
            return row["chat_id"], False
        for agent_id in member_ids:
            conn.execute(
                "INSERT INTO group_chat_members (chat_id, agent_id, status, added_at) VALUES (?,?,?,?)",
                (chat["chat_id"], agent_id, "member", chat["created_at"]),
            )
        insert_hub_event(conn, tenant_id=chat["tenant_id"], task_id=chat["chat_id"],
                         event_type="group.created", envelope=envelope)
        conn.commit()
        _notify_list_view_write(chat["tenant_id"])
        return chat["chat_id"], True


def get_group_chat(chat_id):
    with connect() as conn:
        row = conn.execute("SELECT * FROM group_chats WHERE chat_id = ?", (chat_id,)).fetchone()
    return _group_chat_row(row)


def get_group_chat_by_key(tenant_id, client_idempotency_key):
    """Scoped by tenant first: another tenant's identical key is never found."""
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM group_chats WHERE tenant_id = ? AND client_idempotency_key = ?",
            (tenant_id, client_idempotency_key),
        ).fetchone()
    return _group_chat_row(row)


def list_group_chats(tenant_id):
    """Not-deleted chats of one tenant (ordering is done by the service)."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM group_chats WHERE tenant_id = ? AND status = 'active' ORDER BY created_at, rowid",
            (tenant_id,),
        ).fetchall()
    return [clean_surrogates_deep(dict(r)) for r in rows]


def update_group_chat(chat_id, changes, event_type, envelope):
    """UPDATE the given chat columns (fixed allowlist) + updated_at and write
    the event in the same transaction, only on an active chat. Returns True
    if the row moved."""
    for col in changes:
        if col not in GROUP_CHAT_COLUMNS:
            raise ValueError(f"column {col} not allowed for group_chats")
    sets = [f"{col} = ?" for col in changes] + ["updated_at = ?"]
    params = list(changes.values()) + [now_iso(), chat_id]
    with connect() as conn:
        cur = conn.execute(
            f"UPDATE group_chats SET {', '.join(sets)} WHERE chat_id = ? AND status = 'active'",
            tuple(params),
        )
        moved = cur.rowcount > 0
        if moved:
            row = conn.execute(
                "SELECT tenant_id FROM group_chats WHERE chat_id = ?", (chat_id,)
            ).fetchone()
            insert_hub_event(conn, tenant_id=row["tenant_id"], task_id=chat_id,
                             event_type=event_type, envelope=envelope)
        conn.commit()
        if moved:
            _notify_list_view_write(row["tenant_id"])
        return moved


def list_group_chat_members(chat_id):
    """Members and removed members, in join order."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM group_chat_members WHERE chat_id = ? ORDER BY added_at, rowid",
            (chat_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def add_group_chat_member(chat_id, agent_id, added_at, envelope, max_members):
    """Returns "added" (new or re-added; event written), "noop" (already a
    member; nothing written) or "full" (cap reached; nothing written). The
    count and the write share one transaction (BEGIN IMMEDIATE), so two
    concurrent adds cannot both pass the cap."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT status FROM group_chat_members WHERE chat_id = ? AND agent_id = ?",
            (chat_id, agent_id),
        ).fetchone()
        if row is not None and row["status"] == "member":
            conn.rollback()
            return "noop"
        count = conn.execute(
            "SELECT COUNT(*) AS n FROM group_chat_members WHERE chat_id = ? AND status = 'member'",
            (chat_id,),
        ).fetchone()["n"]
        if count >= max_members:
            conn.rollback()
            return "full"
        if row is None:
            conn.execute(
                "INSERT INTO group_chat_members (chat_id, agent_id, status, added_at) VALUES (?,?,?,?)",
                (chat_id, agent_id, "member", added_at),
            )
        else:
            # Coming back after a removal only flips the status (spec §2).
            conn.execute(
                "UPDATE group_chat_members SET status = 'member', added_at = ?, removed_at = NULL "
                "WHERE chat_id = ? AND agent_id = ?",
                (added_at, chat_id, agent_id),
            )
        conn.execute("UPDATE group_chats SET updated_at = ? WHERE chat_id = ?", (added_at, chat_id))
        tenant = conn.execute(
            "SELECT tenant_id FROM group_chats WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        insert_hub_event(conn, tenant_id=tenant["tenant_id"], task_id=chat_id,
                         event_type="group.member.added", envelope=envelope)
        conn.commit()
        _notify_list_view_write(tenant["tenant_id"])
        return "added"


def remove_group_chat_member(chat_id, agent_id, removed_at, envelope):
    """Returns "removed" (event written), "noop" (already removed),
    "absent" (never a member) or "last" (the only member left; nothing
    written -- a chat always keeps at least one agent)."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT status FROM group_chat_members WHERE chat_id = ? AND agent_id = ?",
            (chat_id, agent_id),
        ).fetchone()
        if row is None:
            conn.rollback()
            return "absent"
        if row["status"] != "member":
            conn.rollback()
            return "noop"
        count = conn.execute(
            "SELECT COUNT(*) AS n FROM group_chat_members WHERE chat_id = ? AND status = 'member'",
            (chat_id,),
        ).fetchone()["n"]
        if count <= 1:
            conn.rollback()
            return "last"
        conn.execute(
            "UPDATE group_chat_members SET status = 'removed', removed_at = ? "
            "WHERE chat_id = ? AND agent_id = ?",
            (removed_at, chat_id, agent_id),
        )
        conn.execute("UPDATE group_chats SET updated_at = ? WHERE chat_id = ?", (removed_at, chat_id))
        tenant = conn.execute(
            "SELECT tenant_id FROM group_chats WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        insert_hub_event(conn, tenant_id=tenant["tenant_id"], task_id=chat_id,
                         event_type="group.member.removed", envelope=envelope)
        conn.commit()
        _notify_list_view_write(tenant["tenant_id"])
        return "removed"


def insert_group_message(row, envelope):
    """Insert a group message (with its delivery plan) and its group.message
    event in one transaction. Returns (group_message_id, stored): a
    (chat_id, client_idempotency_key) already taken writes nothing."""
    row.update(clean_surrogates_deep(row))
    with connect() as conn:
        try:
            conn.execute(
                "INSERT INTO group_messages (group_message_id, chat_id, tenant_id, sender_agent_id, text, mentions, client_idempotency_key, deliveries, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (row["group_message_id"], row["chat_id"], row["tenant_id"],
                 row.get("sender_agent_id"), row["text"],
                 json.dumps(row["mentions"]) if row["mentions"] else None,
                 row["client_idempotency_key"], json.dumps(row["deliveries"]),
                 row["created_at"]),
            )
        except sqlite3.IntegrityError:
            conn.rollback()
            existing = conn.execute(
                "SELECT group_message_id FROM group_messages WHERE chat_id = ? AND client_idempotency_key = ?",
                (row["chat_id"], row["client_idempotency_key"]),
            ).fetchone()
            if existing is None:
                raise
            return existing["group_message_id"], False
        conn.execute("UPDATE group_chats SET updated_at = ? WHERE chat_id = ?",
                     (row["created_at"], row["chat_id"]))
        insert_hub_event(conn, tenant_id=row["tenant_id"], task_id=row["chat_id"],
                         event_type="group.message", envelope=envelope)
        conn.commit()
        _notify_list_view_write(row["tenant_id"])
        return row["group_message_id"], True


def get_group_message(group_message_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM group_messages WHERE group_message_id = ?", (group_message_id,)
        ).fetchone()
    return _group_message_row(row)


def get_group_message_by_key(chat_id, client_idempotency_key):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM group_messages WHERE chat_id = ? AND client_idempotency_key = ?",
            (clean_surrogates(chat_id),
             clean_surrogates(client_idempotency_key)),
        ).fetchone()
    return _group_message_row(row)


def list_group_messages(chat_id):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM group_messages WHERE chat_id = ? ORDER BY created_at, rowid",
            (chat_id,),
        ).fetchall()
    return [_group_message_row(r) for r in rows]


def update_group_message_deliveries(group_message_id, deliveries):
    """Record what a delivery run actually did (a planned dispatch that had
    to be skipped, or a task id resolved through the derived key)."""
    with connect() as conn:
        conn.execute(
            "UPDATE group_messages SET deliveries = ? WHERE group_message_id = ?",
            (json.dumps(clean_surrogates_deep(deliveries)),
             clean_surrogates(group_message_id)),
        )
        conn.commit()


def insert_group_chat_task(chat_id, task_id, agent_id, kind, group_message_id,
                           created_at, envelope=None):
    """Map a task to a chat (idempotent on (chat_id, task_id)). When an
    envelope is given (group.handoff), the event is written in the same
    transaction and only if the mapping row is new. Returns True if new."""
    with connect() as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO group_chat_tasks (chat_id, task_id, agent_id, kind, group_message_id, created_at) VALUES (?,?,?,?,?,?)",
            (chat_id, task_id, agent_id, kind, group_message_id, created_at),
        )
        inserted = cur.rowcount > 0
        if inserted and envelope is not None:
            tenant = conn.execute(
                "SELECT tenant_id FROM group_chats WHERE chat_id = ?", (chat_id,)
            ).fetchone()
            insert_hub_event(conn, tenant_id=tenant["tenant_id"], task_id=chat_id,
                             event_type=envelope["event_type"], envelope=envelope)
        if inserted:
            conn.execute("UPDATE group_chats SET updated_at = ? WHERE chat_id = ?",
                         (created_at, chat_id))
        tenant_id = None
        if inserted:
            trow = conn.execute(
                "SELECT tenant_id FROM group_chats WHERE chat_id = ?", (chat_id,)
            ).fetchone()
            tenant_id = trow["tenant_id"] if trow else None
        conn.commit()
        if inserted:
            _notify_list_view_write(tenant_id)
        return inserted


def get_group_chat_task(chat_id, task_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM group_chat_tasks WHERE chat_id = ? AND task_id = ?",
            (chat_id, task_id),
        ).fetchone()
    return dict(row) if row else None


def is_group_chat_task(task_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM group_chat_tasks WHERE task_id = ? LIMIT 1",
            (task_id,)).fetchone()
    return row is not None


def is_group_chat_task_member(task_id, agent_id):
    """True when task_id is mapped to a group chat (group_chat_tasks,
    the trusted mapping) and agent_id is a current member of it."""
    with connect() as conn:
        row = conn.execute(
            "SELECT 1 FROM group_chat_tasks gct "
            "JOIN group_chat_members gcm ON gcm.chat_id = gct.chat_id "
            "WHERE gct.task_id = ? AND gcm.agent_id = ? "
            "AND gcm.status = 'member' LIMIT 1",
            (task_id, agent_id),
        ).fetchone()
    return row is not None


def list_group_chat_tasks(chat_id):
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM group_chat_tasks WHERE chat_id = ? ORDER BY created_at, rowid",
            (chat_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def list_group_chat_members_for(chat_ids):
    if not chat_ids:
        return []
    ids = list(dict.fromkeys(chat_ids))
    rows = []
    with connect() as conn:
        for i in range(0, len(ids), 400):
            chunk = ids[i:i + 400]
            placeholders = ",".join("?" for _ in chunk)
            cur = conn.execute(
                f"SELECT rowid AS _rowid, * FROM group_chat_members "
                f"WHERE chat_id IN ({placeholders}) "
                f"ORDER BY added_at, rowid",
                chunk,
            )
            for row in cur.fetchall():
                rows.append(dict(row))
    rows.sort(
        key=lambda r: (
            r.get("added_at") is not None,
            r.get("added_at"),
            r["_rowid"],
        )
    )
    for r in rows:
        r.pop("_rowid", None)
    return rows


def list_group_chat_tasks_for(chat_ids):
    if not chat_ids:
        return []
    ids = list(dict.fromkeys(chat_ids))
    rows = []
    with connect() as conn:
        for i in range(0, len(ids), 400):
            chunk = ids[i:i + 400]
            placeholders = ",".join("?" for _ in chunk)
            cur = conn.execute(
                f"SELECT rowid AS _rowid, * FROM group_chat_tasks "
                f"WHERE chat_id IN ({placeholders}) "
                f"ORDER BY created_at, rowid",
                chunk,
            )
            for row in cur.fetchall():
                rows.append(dict(row))
    rows.sort(
        key=lambda r: (
            r.get("created_at") is not None,
            r.get("created_at"),
            r["_rowid"],
        )
    )
    for r in rows:
        r.pop("_rowid", None)
    return rows


def get_agents_for(agent_ids):
    if not agent_ids:
        return {}
    ids = list(dict.fromkeys(agent_ids))
    result = {}
    with connect() as conn:
        for i in range(0, len(ids), 400):
            chunk = ids[i:i + 400]
            placeholders = ",".join("?" for _ in chunk)
            cur = conn.execute(
                f"SELECT * FROM agents WHERE agent_id IN ({placeholders})",
                chunk,
            )
            for row in cur.fetchall():
                d = dict(row)
                result[d["agent_id"]] = d
    return result


def get_tasks_for(task_ids):
    if not task_ids:
        return {}
    ids = list(dict.fromkeys(task_ids))
    result = {}
    with connect() as conn:
        for i in range(0, len(ids), 400):
            chunk = ids[i:i + 400]
            placeholders = ",".join("?" for _ in chunk)
            cur = conn.execute(
                f"SELECT * FROM tasks WHERE task_id IN ({placeholders})",
                chunk,
            )
            for row in cur.fetchall():
                d = dict(row)
                result[d["task_id"]] = clean_surrogates_deep(d)
    return result


def list_assignee_reply_messages_for(task_ids):
    """Assignee replies for many tasks in O(1) pool borrows.

    The group timeline used to call list_messages(task) once per mapped
    task (plus get_task per mapping): a 55-task chat borrowed ~110+
    pool connections and parsed every payload + receipt per poll,
    taking 6-36s live (2026-12-20) and starving every other pane.
    This returns only the rows the timeline renders -- messages whose
    sender is the task's assignee -- grouped by task_id, payload parsed
    exactly as list_messages parses it, without receipts/meta (the
    timeline never reads them). Order per task: created_at, rowid.
    """
    if not task_ids:
        return {}
    ids = list(dict.fromkeys(task_ids))
    result = {}
    with connect() as conn:
        for i in range(0, len(ids), 400):
            chunk = ids[i:i + 400]
            placeholders = ",".join("?" for _ in chunk)
            cur = conn.execute(
                "SELECT m.task_id, m.message_id, m.created_at, "
                "m.sender_agent_id, m.event_type, m.payload "
                "FROM messages m JOIN tasks t ON t.task_id = m.task_id "
                f"WHERE m.task_id IN ({placeholders}) "
                "AND m.sender_agent_id = t.agent_id "
                "ORDER BY m.task_id, m.created_at, m.rowid",
                chunk,
            )
            for row in cur.fetchall():
                d = clean_surrogates_deep(dict(row))
                # Keep the raw payload text alongside the parsed form:
                # callers rendering only a tail window parse lazily via
                # parse_message_payload, so a long history does not pay
                # JSON parsing for entries outside the window.
                d["payload_raw"] = d.pop("payload")
                result.setdefault(d["task_id"], []).append(d)
    return result


def parse_message_payload(raw):
    """Payload parse identical to list_messages (poison-tolerant)."""
    return _sanitize_nonfinite(
        clean_surrogates_deep(loads_stored_json(
            raw, {"_unparseable_payload": True})))


def last_group_entries_for(chat_ids):
    if not chat_ids:
        return {}
    ids = list(dict.fromkeys(chat_ids))
    best = {}

    with connect() as conn:
        conn.execute("DROP TABLE IF EXISTS temp._last_entry_chat_ids")
        conn.execute(
            "CREATE TEMP TABLE _last_entry_chat_ids (chat_id PRIMARY KEY)"
        )
        conn.executemany(
            "INSERT OR IGNORE INTO _last_entry_chat_ids (chat_id) VALUES (?)",
            [(cid,) for cid in ids],
        )

        message_rows = conn.execute(
            """
            SELECT chat_id, created_at, sender_agent_id, text
            FROM (
                SELECT
                    gm.chat_id AS chat_id,
                    gm.created_at AS created_at,
                    gm.sender_agent_id AS sender_agent_id,
                    gm.text AS text,
                    ROW_NUMBER() OVER (
                        PARTITION BY gm.chat_id
                        ORDER BY gm.created_at DESC, gm.rowid DESC
                    ) AS rn
                FROM group_messages gm
                JOIN temp._last_entry_chat_ids ci
                  ON ci.chat_id = gm.chat_id
            )
            WHERE rn = 1
            """
        ).fetchall()

        for row in message_rows:
            d = dict(row)
            entry = {
                "kind": "message",
                "created_at": d["created_at"],
                "sender_agent_id": d["sender_agent_id"],
                "text": d["text"],
            }
            key = (
                d["created_at"] is not None,
                d["created_at"],
                0,
            )
            cid = d["chat_id"]
            prev = best.get(cid)
            if prev is None or key > prev[0]:
                best[cid] = (key, entry)

        reply_rows = conn.execute(
            """
            SELECT chat_id, created_at, agent_id, payload
            FROM (
                SELECT
                    gct.chat_id AS chat_id,
                    m.created_at AS created_at,
                    t.agent_id AS agent_id,
                    m.payload AS payload,
                    ROW_NUMBER() OVER (
                        PARTITION BY gct.chat_id
                        ORDER BY m.created_at DESC, gct.created_at DESC, gct.rowid DESC, m.rowid DESC
                    ) AS rn
                FROM messages m
                JOIN group_chat_tasks gct
                  ON gct.task_id = m.task_id
                JOIN tasks t
                  ON t.task_id = m.task_id
                JOIN temp._last_entry_chat_ids ci
                  ON ci.chat_id = gct.chat_id
                WHERE m.sender_agent_id = t.agent_id
            )
            WHERE rn = 1
            """
        ).fetchall()

        for row in reply_rows:
            d = dict(row)
            payload = _sanitize_nonfinite(clean_surrogates_deep(
                loads_stored_json(d["payload"], {"_unparseable_payload": True})))
            entry = {
                "kind": "reply",
                "created_at": d["created_at"],
                "agent_id": d["agent_id"],
                "payload": payload,
            }
            key = (
                d["created_at"] is not None,
                d["created_at"],
                1,
            )
            cid = d["chat_id"]
            prev = best.get(cid)
            if prev is None or key > prev[0]:
                best[cid] = (key, entry)

        system_rows = conn.execute(
            """
            SELECT chat_id, updated_at, agent_id, status
            FROM (
                SELECT
                    gct.chat_id AS chat_id,
                    t.updated_at AS updated_at,
                    t.agent_id AS agent_id,
                    t.status AS status,
                    ROW_NUMBER() OVER (
                        PARTITION BY gct.chat_id
                        ORDER BY t.updated_at DESC, gct.created_at DESC, gct.rowid DESC, t.rowid DESC
                    ) AS rn
                FROM tasks t
                JOIN group_chat_tasks gct
                  ON gct.task_id = t.task_id
                JOIN temp._last_entry_chat_ids ci
                  ON ci.chat_id = gct.chat_id
                WHERE t.status IN ('failed', 'cancelled')
            )
            WHERE rn = 1
            """
        ).fetchall()

        for row in system_rows:
            d = dict(row)
            entry = {
                "kind": "system",
                "created_at": d["updated_at"],
                "agent_id": d["agent_id"],
                "status": d["status"],
            }
            key = (
                d["updated_at"] is not None,
                d["updated_at"],
                2,
            )
            cid = d["chat_id"]
            prev = best.get(cid)
            if prev is None or key > prev[0]:
                best[cid] = (key, entry)

        conn.execute("DROP TABLE IF EXISTS temp._last_entry_chat_ids")
    return {cid: value[1] for cid, value in best.items()}


def find_open_group_chat_task(chat_id, agent_id):
    """The member's latest mapped task in this chat that is still
    submitted/working, or None (spec §3.2: append instead of dispatch)."""
    with connect() as conn:
        row = conn.execute(
            "SELECT t.* FROM group_chat_tasks g JOIN tasks t ON t.task_id = g.task_id "
            "WHERE g.chat_id = ? AND g.agent_id = ? AND t.agent_id = ? "
            "AND t.status IN ('submitted', 'working') "
            "ORDER BY t.created_at DESC, g.rowid DESC LIMIT 1",
            (chat_id, agent_id, agent_id),
        ).fetchone()
    return dict(row) if row else None


