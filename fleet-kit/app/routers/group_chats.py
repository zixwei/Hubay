"""Group-chat routes (main.py split, move-only).

Moved verbatim from app/main.py: the 34 /group-chats routes
(create/list/get/rename/pin/unpin/members/delete/messages/
timeline/files/message marks/edit/delete/pin/unpin/handoffs/
shared-context/collab-runs/goal/room-strip/final/relay-policy/
collab stop) plus GroupChatIn/GroupChatRenameIn/
GroupChatMemberIn/GroupChatDeleteIn/GroupMessageIn/
GroupHandoffIn/GroupMessageEditIn/GroupMessageDeleteIn/
GroupContextOpIn/GroupContextSyncIn/GroupCollabAssignmentIn/
GroupCollabRunIn/RoomGoalIn/RoomFinalIn/RoomRelayPolicyIn
models, GROUP_KEY_PATTERN and _group_call/_stored_task_body/
_group_marks_table/_group_message_checked/
_group_message_author_only/_group_mark_upsert/_group_mark_row/
_group_pin_checked/_collab_wake helpers (main.py re-exports the
models, pattern and _group_call). The one main.py helper this
segment called, _rest_burn, was extracted verbatim to
app/rest_burn.py (shared, main.py re-exports it); no behavior
change. Services are imported under the same aliases main.py
uses, so the existing monkeypatch surface keeps affecting
these routes. See docs/code-map.md.
"""
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, StrictBool, StrictInt

from app import api_adapter as adapter_service
from app import auto_skill
from app import group_chats as group_chat_service
from app import group_collab as group_collab_service
from app import observability as audit
from app import room_ops as room_ops_service
from app import storage as db
from app import wake_notify
from app.identity import require_api_key, require_tenant_auth
from app.rest_burn import _rest_burn

router = APIRouter()
logger = logging.getLogger("agent_fleet_hub")


# --- Group chat v0.1 (docs/group-chat-spec-v0.1.md) ---
#
# Create / list / get / messages / timeline take either key
# (require_api_key): an agent key acts as that member -- it creates chats
# it joins, sees only chats it belongs to, and posts as itself (never
# dispatched to itself). Rename / pin / members / delete / files /
# handoffs stay tenant-key only (require_tenant_auth: agent keys 403).
# The operator key is refused on all of them, like on every non-task
# route. Another tenant's chat id, and a chat an agent is not a member
# of, are 404, never 403. Validation and state errors map as:
# ValueError -> 400, GroupChatNotFound -> 404, GroupChatConflict -> 409,

GROUP_KEY_PATTERN = r"^[A-Za-z0-9._:-]{1,128}$"


class GroupChatIn(BaseModel):
    name: str | None = None
    # No min_length here: an empty member list is the spec's 400, not a 422.
    agent_ids: list[str] = Field(default_factory=list)
    client_idempotency_key: str = Field(pattern=GROUP_KEY_PATTERN)


class GroupChatRenameIn(BaseModel):
    name: str | None = None


class GroupChatMemberIn(BaseModel):
    agent_id: str = Field(min_length=1)


class GroupChatDeleteIn(BaseModel):
    cancel_open_tasks: bool = False


class GroupMessageIn(BaseModel):
    text: str
    mentions: list[str] | None = None
    client_idempotency_key: str = Field(pattern=GROUP_KEY_PATTERN)
    # None = per-recipient default (@mention urgent, plain normal).
    level: str | None = Field(default=None,
                              pattern=r"^(urgent|normal|notice)$")
    approval_id: str | None = None
    # Taskflow step 2: replying to a post that named you settles your
    # named-ack row (ack_kind=reply).
    reply_to: str | None = None


class GroupHandoffIn(BaseModel):
    from_task_id: str = Field(min_length=1)
    to_agent_id: str = Field(min_length=1)
    note: str | None = None
    client_idempotency_key: str = Field(pattern=GROUP_KEY_PATTERN)


def _group_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except group_chat_service.GroupChatNotFound:
        raise HTTPException(status_code=404, detail="group chat not found")
    except group_chat_service.GroupChatConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except group_chat_service.GroupChatInvalidCursor:
        raise HTTPException(status_code=422, detail="invalid cursor")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/group-chats")
def create_group_chat(body: GroupChatIn, auth=Depends(require_api_key)):
    chat, stored = _group_call(
        group_chat_service.create_chat, auth["tenant_id"], body.name,
        body.agent_ids, body.client_idempotency_key, auth,
    )
    return {**chat, "stored": stored}


@router.get("/group-chats")
def list_group_chats(auth=Depends(require_api_key)):
    return group_chat_service.list_chats(auth["tenant_id"], auth.get("agent_id"))


@router.get("/group-chats/{chat_id}")
def get_group_chat(chat_id: str, auth=Depends(require_api_key)):
    return _group_call(group_chat_service.get_chat, auth["tenant_id"], chat_id,
                       auth.get("agent_id"))


@router.post("/group-chats/{chat_id}/rename")
def rename_group_chat(chat_id: str, body: GroupChatRenameIn,
                      auth=Depends(require_tenant_auth)):
    return _group_call(group_chat_service.rename_chat, auth["tenant_id"], chat_id,
                       body.name, auth)


@router.post("/group-chats/{chat_id}/pin")
def pin_group_chat(chat_id: str, auth=Depends(require_tenant_auth)):
    return _group_call(group_chat_service.set_pinned, auth["tenant_id"], chat_id, True, auth)


@router.post("/group-chats/{chat_id}/unpin")
def unpin_group_chat(chat_id: str, auth=Depends(require_tenant_auth)):
    return _group_call(group_chat_service.set_pinned, auth["tenant_id"], chat_id, False, auth)


@router.post("/group-chats/{chat_id}/members")
def add_group_chat_member(chat_id: str, body: GroupChatMemberIn,
                          auth=Depends(require_tenant_auth)):
    return _group_call(group_chat_service.add_member, auth["tenant_id"], chat_id,
                       body.agent_id, auth)


@router.post("/group-chats/{chat_id}/members/{agent_id}/remove")
def remove_group_chat_member(chat_id: str, agent_id: str,
                             auth=Depends(require_tenant_auth)):
    return _group_call(group_chat_service.remove_member, auth["tenant_id"], chat_id,
                       agent_id, auth)


@router.post("/group-chats/{chat_id}/delete")
def delete_group_chat(chat_id: str, body: GroupChatDeleteIn | None = None,
                      auth=Depends(require_tenant_auth)):
    cancel = bool(body.cancel_open_tasks) if body is not None else False
    return _group_call(group_chat_service.delete_chat, auth["tenant_id"], chat_id,
                       cancel, auth)



def _stored_task_body(task_id, tenant_id):
    """Stored dispatch body text for a task, or None.

    B4-R2: the tasks table has no body column -- the body lives in the
    task.body message (payload text) written with the task. Reading
    get_task(...).get("body") always missed and silently fell back to
    the raw group text, so the woken agent never saw the auto-skill
    block or its danger warning. Tenant is verified so a task id from
    another tenant can never leak its body into a wake prompt.
    """
    task = db.get_task(task_id)
    if not task or task.get("tenant_id") != tenant_id:
        return None
    for msg in db.list_messages(task_id):
        if msg.get("event_type") != "task.body":
            continue
        payload = msg.get("payload")
        text = payload.get("text") if isinstance(payload, dict) else None
        if isinstance(text, str) and text:
            return text
    return None

@router.post("/group-chats/{chat_id}/messages")
def send_group_message(chat_id: str, body: GroupMessageIn,
                       auth=Depends(require_api_key)):
    # Owner decision 2026-12-19: internal messaging never needs
    # human approval, urgent and mentions included.
    allow_urgent = True
    downgrade = None
    consumed_approval = None
    try:
        message, stored = _group_call(
            group_chat_service.send_message, auth["tenant_id"], chat_id,
            body.text, body.mentions, body.client_idempotency_key, auth,
            body.level, allow_urgent, reply_to=body.reply_to,
        )
    except Exception:
        _rest_burn(auth, auth["tenant_id"], "group_send",
                     consumed_approval)
        raise
    if stored:
        # Wake each member the message was actually delivered to; an
        # @mention is its own reason so receivers can prioritize it.
        # A duplicate send (stored=False) wakes nobody again.
        mentions = set(message.get("mentions") or [])
        for delivery in message.get("deliveries") or []:
            if delivery.get("mode") == "skipped":
                continue
            wake_reason = (
                "group_mention" if delivery["agent_id"] in mentions
                else "group_message"
            )
            wake_level = delivery.get("level") or (
                "urgent" if delivery["agent_id"] in mentions else "normal"
            )
            wake_notify.notify(
                auth["tenant_id"], delivery["agent_id"],
                wake_reason,
                task_id=delivery.get("task_id"), group_chat_id=chat_id,
                sender_agent_id=message.get("sender_agent_id"),
                level=wake_level)
            # B4-R2: the invoked agent must see the same skill block +
            # danger warning as the delivered task. Dispatched mode:
            # prompt is the stored task body (same source, no re-search
            # divergence). Appended mode: raw text + injection block.
            if delivery.get("mode") == "dispatched" and delivery.get("task_id"):
                invoke_prompt = _stored_task_body(
                    delivery["task_id"], auth["tenant_id"])
                if invoke_prompt is None:
                    # Never silently wake with the raw text alone: the
                    # skill block + danger warning must still ride.
                    invoke_prompt = body.text + auto_skill.inject(body.text)
            else:
                invoke_prompt = body.text + auto_skill.inject(body.text)
            adapter_service.maybe_auto_invoke(
                auth["tenant_id"], delivery["agent_id"],
                reason=wake_reason,
                prompt=invoke_prompt,
                task_id=delivery.get("task_id"),
                sender_agent_id=message.get("sender_agent_id"),
                context=f"群聊 {chat_id} 消息 (发送者: {message.get('sender_agent_id') or '主人'})",
                level=wake_level,
            )
    result = {**message, "stored": stored}
    if downgrade:
        result.update(downgrade)
    return result


@router.get("/group-chats/{chat_id}/timeline")
def group_chat_timeline(
    chat_id: str,
    limit: int = Query(
        default=group_chat_service.TIMELINE_DEFAULT_LIMIT, ge=1,
        le=group_chat_service.TIMELINE_MAX_LIMIT,
    ),
    before_entry_id: str | None = None,
    auth=Depends(require_api_key),
):
    return _group_call(group_chat_service.timeline, auth["tenant_id"], chat_id, limit,
                       auth.get("agent_id"), before_entry_id)


@router.get("/group-chats/{chat_id}/files")
def group_chat_files(chat_id: str, auth=Depends(require_tenant_auth)):
    return _group_call(group_chat_service.files, auth["tenant_id"], chat_id)


# --- Group message edit / recall-delete / pin (audit S1b) ---
#
# group_messages has no edited/deleted/pinned columns and this slice may
# only touch main.py, so the marks live in a lazily created side table.
# Edit rewrites group_messages.text (the timeline reads it, so every
# client sees the new text; tasks already delivered keep the copy they
# were woken with). Recall/delete clears the text and records the mode:
# recall renders a tombstone, delete hides the entry. Pin accepts a
# group message id or a reply entry id visible on the timeline.
# Only the author edits/recalls/deletes (owner messages: sender None /
# "console", tenant key; member messages: that member's key). Any
# member (or the tenant key) may pin. Non-member / cross-tenant: 404.

class GroupMessageEditIn(BaseModel):
    text: str


class GroupMessageDeleteIn(BaseModel):
    mode: str = Field(default="recall", pattern=r"^(recall|delete)$")


def _group_marks_table(conn):
    conn.execute(
        "CREATE TABLE IF NOT EXISTS group_message_marks ("
        " chat_id TEXT NOT NULL, message_id TEXT NOT NULL,"
        " edited_at TEXT, deleted_at TEXT, delete_mode TEXT,"
        " pinned_at TEXT, PRIMARY KEY (chat_id, message_id))")


def _group_message_checked(chat_id, message_id, auth):
    """Chat visible to caller (404 otherwise) + the group message row
    inside it (404 if absent / another chat / another tenant)."""
    _group_call(group_chat_service.get_chat, auth["tenant_id"], chat_id,
                auth.get("agent_id"))
    row = db.get_group_message(message_id)
    if (row is None or row["chat_id"] != chat_id
            or row["tenant_id"] != auth["tenant_id"]):
        raise HTTPException(status_code=404, detail="group message not found")
    return row


def _group_message_author_only(row, auth):
    sender = row.get("sender_agent_id")
    agent_id = auth.get("agent_id")
    own = (sender in (None, "console") and agent_id in (None, "console")) \
        or (sender is not None and sender == agent_id)
    if not own:
        raise HTTPException(
            status_code=403,
            detail="only the author can edit or recall this message")


def _group_mark_upsert(chat_id, message_id, **cols):
    now = db.now_iso()
    with db.connect() as conn:
        _group_marks_table(conn)
        conn.execute(
            "INSERT OR IGNORE INTO group_message_marks"
            " (chat_id, message_id) VALUES (?, ?)", (chat_id, message_id))
        sets = ", ".join(f"{col} = ?" for col in cols)
        conn.execute(
            f"UPDATE group_message_marks SET {sets}"
            " WHERE chat_id = ? AND message_id = ?",
            (*cols.values(), chat_id, message_id))
    return now


def _group_mark_row(chat_id, message_id):
    with db.connect() as conn:
        _group_marks_table(conn)
        row = conn.execute(
            "SELECT * FROM group_message_marks"
            " WHERE chat_id = ? AND message_id = ?",
            (chat_id, message_id)).fetchone()
    return dict(row) if row else None


@router.get("/group-chats/{chat_id}/messages/states")
def group_message_states(chat_id: str, auth=Depends(require_api_key)):
    _group_call(group_chat_service.get_chat, auth["tenant_id"], chat_id,
                auth.get("agent_id"))
    with db.connect() as conn:
        _group_marks_table(conn)
        rows = conn.execute(
            "SELECT * FROM group_message_marks WHERE chat_id = ?"
            " ORDER BY pinned_at, message_id", (chat_id,)).fetchall()
    edited, deleted, pinned = {}, {}, []
    for r in rows:
        if r["edited_at"]:
            edited[r["message_id"]] = r["edited_at"]
        if r["deleted_at"]:
            deleted[r["message_id"]] = r["delete_mode"] or "recall"
        if r["pinned_at"]:
            pinned.append(r["message_id"])
    return {"chat_id": chat_id, "edited": edited,
            "deleted": deleted, "pinned": pinned}


@router.post("/group-chats/{chat_id}/messages/{message_id}/edit")
def edit_group_message(chat_id: str, message_id: str,
                       body: GroupMessageEditIn,
                       auth=Depends(require_api_key)):
    row = _group_message_checked(chat_id, message_id, auth)
    _group_message_author_only(row, auth)
    text = body.text.strip()
    if not text or len(body.text) > group_chat_service.TEXT_MAX_LENGTH:
        raise HTTPException(
            status_code=400,
            detail=f"message text must be 1-{group_chat_service.TEXT_MAX_LENGTH} characters")
    mark = _group_mark_row(chat_id, message_id)
    if mark and mark["deleted_at"]:
        raise HTTPException(status_code=409,
                            detail="message already recalled/deleted")
    with db.connect() as conn:
        conn.execute(
            "UPDATE group_messages SET text = ? WHERE group_message_id = ?",
            (body.text, message_id))
    now = db.now_iso()
    _group_mark_upsert(chat_id, message_id, edited_at=now)
    audit.record(auth["tenant_id"], "group.message.edit", chat_id, {
        "chat_id": chat_id, "group_message_id": message_id,
        "principal": audit.principal(auth)})
    return {"group_message_id": message_id, "chat_id": chat_id,
            "text": body.text, "edited_at": now}


@router.post("/group-chats/{chat_id}/messages/{message_id}/delete")
def delete_group_message(chat_id: str, message_id: str,
                         body: GroupMessageDeleteIn | None = None,
                         auth=Depends(require_api_key)):
    row = _group_message_checked(chat_id, message_id, auth)
    _group_message_author_only(row, auth)
    mode = body.mode if body is not None else "recall"
    mark = _group_mark_row(chat_id, message_id)
    if mark and mark["deleted_at"]:
        return {"group_message_id": message_id, "chat_id": chat_id,
                "deleted": True, "mode": mark["delete_mode"] or mode,
                "deleted_at": mark["deleted_at"], "stored": False}
    with db.connect() as conn:
        conn.execute(
            "UPDATE group_messages SET text = '' WHERE group_message_id = ?",
            (message_id,))
    now = db.now_iso()
    _group_mark_upsert(chat_id, message_id, deleted_at=now,
                       delete_mode=mode, pinned_at=None)
    audit.record(auth["tenant_id"], "group.message.delete", chat_id, {
        "chat_id": chat_id, "group_message_id": message_id, "mode": mode,
        "principal": audit.principal(auth)})
    return {"group_message_id": message_id, "chat_id": chat_id,
            "deleted": True, "mode": mode, "deleted_at": now,
            "stored": True}


def _group_pin_checked(chat_id, message_id, auth):
    """Pin target: a group message of this chat, or a reply entry on
    its timeline. Anything else is 404 (existence never leaked)."""
    _group_call(group_chat_service.get_chat, auth["tenant_id"], chat_id,
                auth.get("agent_id"))
    row = db.get_group_message(message_id)
    if row is not None:
        if row["chat_id"] != chat_id or row["tenant_id"] != auth["tenant_id"]:
            raise HTTPException(status_code=404,
                                detail="group message not found")
        return
    view = _group_call(group_chat_service.timeline, auth["tenant_id"],
                       chat_id, group_chat_service.TIMELINE_MAX_LIMIT,
                       auth.get("agent_id"))
    if not any(e.get("entry_id") == message_id for e in view["entries"]):
        raise HTTPException(status_code=404, detail="group message not found")


@router.post("/group-chats/{chat_id}/messages/{message_id}/pin")
def pin_group_message(chat_id: str, message_id: str,
                      auth=Depends(require_api_key)):
    _group_pin_checked(chat_id, message_id, auth)
    mark = _group_mark_row(chat_id, message_id)
    if mark and mark["deleted_at"]:
        raise HTTPException(status_code=409,
                            detail="message already recalled/deleted")
    now = db.now_iso()
    _group_mark_upsert(chat_id, message_id, pinned_at=now)
    audit.record(auth["tenant_id"], "group.message.pin", chat_id, {
        "chat_id": chat_id, "message_id": message_id,
        "principal": audit.principal(auth)})
    return {"message_id": message_id, "chat_id": chat_id,
            "pinned": True, "pinned_at": now}


@router.post("/group-chats/{chat_id}/messages/{message_id}/unpin")
def unpin_group_message(chat_id: str, message_id: str,
                        auth=Depends(require_api_key)):
    _group_pin_checked(chat_id, message_id, auth)
    _group_mark_upsert(chat_id, message_id, pinned_at=None)
    audit.record(auth["tenant_id"], "group.message.unpin", chat_id, {
        "chat_id": chat_id, "message_id": message_id,
        "principal": audit.principal(auth)})
    return {"message_id": message_id, "chat_id": chat_id, "pinned": False}


@router.post("/group-chats/{chat_id}/handoffs")
def create_group_handoff(chat_id: str, body: GroupHandoffIn,
                         auth=Depends(require_tenant_auth)):
    return _group_call(
        group_chat_service.handoff, auth["tenant_id"], chat_id, body.from_task_id,
        body.to_agent_id, body.note, body.client_idempotency_key, auth,
    )

class GroupContextOpIn(BaseModel):
    op: str
    text: str | None = None
    expected_version: int | None = None
    client_idempotency_key: str = Field(pattern=GROUP_KEY_PATTERN)


class GroupContextSyncIn(BaseModel):
    # Deliberately untyped: malformed cache state must reach the sync
    # service and fall back to a full sync, not die as a 422 that a
    # client could mistake for "nothing changed".
    known: object = None
    known_manifest_fingerprint: object = None
    known_version: object = None
    known_acl_version: object = None


class GroupCollabAssignmentIn(BaseModel):
    agent_id: str = Field(min_length=1)
    instruction: str | None = None
    # Commander template: six-field card + lease, and the structured
    # action for the guard. Deliberately untyped so malformed shapes
    # reach the service validators (400 with the missing field named)
    # instead of a bare 422.
    card: object = None
    action: object = None


class GroupCollabRunIn(BaseModel):
    mode: str
    goal: str
    participants: list[str] | None = None
    lead_reviewer: str | None = None
    chain: list[str] | None = None
    commander: str | None = None
    assignments: list[GroupCollabAssignmentIn] | None = None
    drafter: str | None = None
    reviewer: str | None = None
    finalizer: str | None = None
    client_idempotency_key: str = Field(pattern=GROUP_KEY_PATTERN)


def _collab_wake(chat_id, goal, dispatched, auth):
    # Wake failures never fail the dispatch/read that already committed
    # (M2): each channel is isolated per dispatched step, so one raising
    # wake cannot 500 the read or starve the remaining steps.
    for d in dispatched:
        try:
            wake_notify.notify(
                auth["tenant_id"], d["agent_id"], "group_collab",
                task_id=d["task_id"], group_chat_id=chat_id,
                sender_agent_id=auth.get("agent_id"), level="normal")
        except Exception:
            logger.exception("collab wake notify failed agent=%s task=%s",
                             d["agent_id"], d["task_id"])
        try:
            adapter_service.maybe_auto_invoke(
                auth["tenant_id"], d["agent_id"], reason="group_collab",
                prompt=goal, task_id=d["task_id"],
                sender_agent_id=auth.get("agent_id"),
                context=f"群聊 {chat_id} 协作任务 ({d['role']})",
                level="normal")
        except Exception:
            logger.exception("collab auto-invoke failed agent=%s task=%s",
                             d["agent_id"], d["task_id"])


@router.get("/group-chats/{chat_id}/shared-context")
def get_group_shared_context(chat_id: str, auth=Depends(require_api_key)):
    return _group_call(group_collab_service.get_shared_context,
                       auth["tenant_id"], chat_id, auth)


@router.post("/group-chats/{chat_id}/shared-context/ops")
def apply_group_context_op(chat_id: str, body: GroupContextOpIn,
                           auth=Depends(require_api_key)):
    view, stored = _group_call(
        group_collab_service.apply_context_op, auth["tenant_id"], chat_id,
        body.op, body.text, body.expected_version,
        body.client_idempotency_key, auth)
    return {**view, "stored": stored}


@router.post("/group-chats/{chat_id}/shared-context/sync")
def sync_group_shared_context(chat_id: str, body: GroupContextSyncIn,
                              auth=Depends(require_api_key)):
    return _group_call(
        group_collab_service.sync_shared_context, auth["tenant_id"], chat_id,
        body.known, body.known_manifest_fingerprint, body.known_version,
        body.known_acl_version, auth)


@router.post("/group-chats/{chat_id}/collab-runs")
def create_group_collab_run(chat_id: str, body: GroupCollabRunIn,
                            auth=Depends(require_api_key)):
    view, stored, dispatched = _group_call(
        group_collab_service.create_run, auth["tenant_id"], chat_id,
        body.mode, body.goal, body.participants, body.lead_reviewer,
        body.chain, body.commander,
        [a.model_dump() for a in body.assignments] if body.assignments else None,
        body.client_idempotency_key, auth,
        drafter=body.drafter, reviewer=body.reviewer,
        finalizer=body.finalizer)
    _collab_wake(chat_id, body.goal, dispatched, auth)
    return {**view, "stored": stored, "newly_dispatched": dispatched}


@router.get("/group-chats/{chat_id}/collab-runs")
def list_group_collab_runs(chat_id: str, auth=Depends(require_api_key)):
    view, wake = _group_call(group_collab_service.list_runs,
                             auth["tenant_id"], chat_id, auth)
    newly = []
    for goal, dispatched in wake:
        _collab_wake(chat_id, goal, dispatched, auth)
        newly.extend(dispatched)
    return {**view, "newly_dispatched": newly}


@router.get("/group-chats/{chat_id}/collab-runs/{run_id}")
def get_group_collab_run(chat_id: str, run_id: str,
                         auth=Depends(require_api_key)):
    view, dispatched = _group_call(
        group_collab_service.get_run, auth["tenant_id"], chat_id, run_id, auth)
    _collab_wake(chat_id, view["goal"], dispatched, auth)
    return {**view, "newly_dispatched": dispatched}


@router.post("/group-chats/{chat_id}/collab-runs/{run_id}/advance")
def advance_group_collab_run(chat_id: str, run_id: str,
                             auth=Depends(require_api_key)):
    view, dispatched = _group_call(
        group_collab_service.get_run, auth["tenant_id"], chat_id, run_id, auth)
    _collab_wake(chat_id, view["goal"], dispatched, auth)
    return {**view, "newly_dispatched": dispatched}


# --- Room ops (app/room_ops.py): needs-you queue, goal strip, [FINAL]
# seal, relay cap/stop, delivery three-state. Additive tables only. ---

class RoomGoalIn(BaseModel):
    goal: str


class RoomFinalIn(BaseModel):
    text: str


class RoomRelayPolicyIn(BaseModel):
    # bool listed first so JSON true stays a bool and the service can
    # reject it (400) instead of pydantic coercing it to a cap of 1.
    # stopped is StrictBool so "yes"/1/"true" are rejected (422)
    # instead of being coerced into a policy change; an explicit
    # null reaches the service, which rejects it the same way.
    # Both fields default to None and the route forwards
    # model_fields_set, so an omitted field keeps its current
    # value (partial update) instead of silently clearing it.
    max_rounds: bool | StrictInt | None = None
    stopped: StrictBool | None = None


@router.post("/group-chats/{chat_id}/goal")
def set_room_goal(chat_id: str, body: RoomGoalIn,
                  auth=Depends(require_api_key)):
    return _group_call(room_ops_service.set_goal, auth["tenant_id"],
                       chat_id, body.goal, auth)


@router.get("/group-chats/{chat_id}/room-strip")
def get_room_strip(chat_id: str, auth=Depends(require_api_key)):
    return _group_call(room_ops_service.room_strip, auth["tenant_id"],
                       chat_id, auth)


@router.post("/group-chats/{chat_id}/final")
def seal_room_final(chat_id: str, body: RoomFinalIn,
                    auth=Depends(require_api_key)):
    view, stored = _group_call(room_ops_service.seal_final,
                               auth["tenant_id"], chat_id, body.text, auth)
    audit.record(auth["tenant_id"], "group.final.seal", chat_id,
                 {"chat_id": chat_id, "stored": stored,
                  "principal": audit.principal(auth)})
    return {**view, "stored": stored}


@router.get("/group-chats/{chat_id}/final")
def get_room_final(chat_id: str, auth=Depends(require_api_key)):
    return _group_call(room_ops_service.get_final, auth["tenant_id"],
                       chat_id, auth)


@router.post("/group-chats/{chat_id}/final/ack")
def ack_room_final(chat_id: str, auth=Depends(require_tenant_auth)):
    view, stored = _group_call(room_ops_service.ack_final,
                               auth["tenant_id"], chat_id, auth)
    return {**view, "stored": stored}


@router.post("/group-chats/{chat_id}/final/unseal")
def unseal_room_final(chat_id: str, auth=Depends(require_tenant_auth)):
    unsealed = _group_call(room_ops_service.unseal_final,
                           auth["tenant_id"], chat_id, auth)
    audit.record(auth["tenant_id"], "group.final.unseal", chat_id,
                 {"chat_id": chat_id, "unsealed": unsealed,
                  "principal": audit.principal(auth)})
    return {"unsealed": unsealed}


@router.get("/group-chats/{chat_id}/final/export")
def export_room_final(chat_id: str, auth=Depends(require_api_key)):
    markdown = _group_call(room_ops_service.export_final_markdown,
                           auth["tenant_id"], chat_id, auth)
    return PlainTextResponse(markdown, media_type="text/markdown")


@router.post("/group-chats/{chat_id}/relay-policy")
def set_room_relay_policy(chat_id: str, body: RoomRelayPolicyIn,
                          auth=Depends(require_tenant_auth)):
    # bool is not a round cap: pydantic would coerce True to 1, so the
    # raw value is re-checked in room_ops -- here the typed field
    # already rejects non-int JSON (422) and the service rejects
    # bool/out-of-range for direct callers. model_fields_set drives
    # the partial update: omitted fields keep their current value.
    return _group_call(room_ops_service.set_relay_policy,
                       auth["tenant_id"], chat_id, body.max_rounds,
                       body.stopped, auth, set(body.model_fields_set))


@router.post("/group-chats/{chat_id}/collab-runs/{run_id}/stop")
def stop_group_collab_run(chat_id: str, run_id: str,
                          auth=Depends(require_tenant_auth)):
    view = _group_call(room_ops_service.stop_run, auth["tenant_id"],
                       chat_id, run_id, auth)
    audit.record(auth["tenant_id"], "group.collab.stop", chat_id,
                 {"chat_id": chat_id, "run_id": run_id,
                  "status": view["status"],
                  "principal": audit.principal(auth)})
    return view

