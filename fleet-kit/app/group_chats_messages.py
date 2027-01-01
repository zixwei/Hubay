# --- messages --------------------------------------------------------------


@_invalidates_list
def send_message(tenant_id, chat_id, text, mentions, client_key, auth, level=None, allow_urgent=True, reply_to=None):
    """POST /group-chats/{id}/messages (spec §3.2; tenant key, or a
    member agent key -- non-members get 404, the sender is never a
    recipient).

    Phase 1 validates everything and writes nothing on any failure:
    chat exists; text 1-4000; mentions only current members (400); a
    recipient that is not Active is planned as skipped with its reason
    (never dropped silently); 0 deliverable recipients -> 409; budget for
    every deliverable member (403 budget_exceeded).

    Phase 2 writes the group_messages row WITH its delivery plan and the
    group.message event in one transaction, then delivers member by member
    (append to the member's open group task, or dispatch a new task with
    the derived key). The plan is persisted, so a retry with the same key
    after an interruption re-drives exactly the same plan: already
    delivered members resolve to the same task / message (derived keys),
    missing ones are delivered now. A retry never adds a group message, a
    task, a task body or a group.message event."""
    # F6r-residual: degrade before validation/persistence; the
    # approval target already hashes the cleaned form.
    text = clean_surrogates(text)
    mentions = clean_surrogates_deep(mentions)
    client_key = clean_surrogates(client_key)
    sender_agent_id = _acting_agent_id(auth)
    chat = _get_chat_or_404(tenant_id, chat_id, sender_agent_id)
    existing = db.get_group_message_by_key(chat_id, client_key)
    if existing is not None:
        deliveries = _deliver(chat, existing, auth)
        row = db.get_group_message(existing["group_message_id"])
        audit.record(tenant_id, "group.message.send.duplicate", chat_id, {
            "chat_id": chat_id, "group_message_id": row["group_message_id"],
            "stored": False, "principal": audit.principal(auth),
        })
        view = _message_view(row)
        view["deliveries"] = deliveries
        return view, False

    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"message text must be 1-{TEXT_MAX_LENGTH} characters")
    if len(text) > TEXT_MAX_LENGTH:
        raise ValueError(f"message text must be 1-{TEXT_MAX_LENGTH} characters")
    member_ids = _current_member_ids(chat_id)
    # Taskflow step 2: precise mentions as sent (before @all expansion)
    # are what books named-acks; the expanded list never does.
    precise_mentions = list(mentions or [])
    mention_ids = []
    for agent_id in mentions or []:
        if is_all_alias(agent_id):
            continue  # @all/@everyone/@全体: expanded below, not a member id
        if agent_id not in member_ids:
            raise ValueError(f"agent {agent_id} is not a member of this group chat")
        # The sender never receives its own message, @ itself included.
        if agent_id != sender_agent_id and agent_id not in mention_ids:
            mention_ids.append(agent_id)
    # @all (structured or in text) expands to every member except the
    # sender, merged with any explicit mentions; the stored mentions and
    # the budget loop below then count the expanded headcount.
    mention_all = has_all_mention(text, mentions)
    if mention_all:
        mention_ids = expand_all(member_ids, sender_agent_id, mention_ids)
    if mentions and not mention_ids and not mention_all:
        raise GroupChatConflict(
            "the only mentioned member is the sender; nobody to deliver to")
    recipients = mention_ids or [a for a in member_ids if a != sender_agent_id]

    group_message_id = GROUP_MESSAGE_ID_PREFIX + str(uuid.uuid4())
    # Wake level per recipient: @all is always urgent; otherwise an
    # explicit level wins, an @mention is urgent, and so is a plain
    # (no-@) message from the owner/console (sender None for the
    # tenant key, or "console") -- a person is waiting (gap 3). A
    # plain agent group message stays normal (batched to the next
    # heartbeat / long-poll watch).
    if level is not None:
        level = db.normalize_level(level)
    if mention_all:
        level = "urgent"
    owner_sent = sender_agent_id in (None, CONSOLE_AGENT_ID)
    if not allow_urgent:
        # Policy downgrade: unapproved mention/owner urgent dispatch
        # caps at normal (same effect as a normal dispatch). An
        # explicit notice level stays notice.
        if level == "urgent":
            level = "normal"

        def _plan_level(agent_id):
            return level or "normal"
    else:
        def _plan_level(agent_id):
            return level or ("urgent" if agent_id in mention_ids or owner_sent
                             else "normal")
    plan = []
    for agent_id in recipients:
        agent = db.get_agent(agent_id, tenant_id=tenant_id)
        if not agent or agent["status"] != "Active":
            status = agent["status"] if agent else "missing"
            plan.append({"agent_id": agent_id, "mode": MODE_SKIPPED,
                         "level": _plan_level(agent_id),
                         "reason": f"member is {status}, not Active"})
            continue
        open_task = db.find_open_group_chat_task(chat_id, agent_id)
        if open_task is not None:
            plan.append({"agent_id": agent_id, "mode": MODE_APPENDED,
                         "level": _plan_level(agent_id),
                         "task_id": open_task["task_id"]})
        else:
            plan.append({"agent_id": agent_id, "mode": MODE_DISPATCHED,
                         "level": _plan_level(agent_id),
                         "task_id": str(uuid.uuid4())})
    deliverable = [d for d in plan if d["mode"] != MODE_SKIPPED]
    if not deliverable:
        raise GroupChatConflict("no deliverable member in this group chat")
    row = {
        "group_message_id": group_message_id, "chat_id": chat_id,
        "tenant_id": tenant_id, "sender_agent_id": sender_agent_id,
        "text": text,
        "mentions": mention_ids or None, "client_idempotency_key": client_key,
        "deliveries": plan, "created_at": db.now_iso(),
    }
    envelope = _envelope(tenant_id, chat_id, "group.message", {
        "chat_id": chat_id, "group_message_id": group_message_id, "text": text,
        "sender_agent_id": sender_agent_id,
        "mentions": mention_ids or None, "deliveries": plan,
    }, sender_agent_id=sender_agent_id)
    stored_id, stored = db.insert_group_message(row, envelope)
    message = db.get_group_message(stored_id)
    # Audited as soon as the message row exists, so a send interrupted
    # during delivery is still on the record (the retry adds .duplicate).
    audit.record(tenant_id, "group.message.send" if stored else "group.message.send.duplicate",
                 chat_id, {
                     "chat_id": chat_id, "group_message_id": stored_id,
                     "sender_agent_id": message.get("sender_agent_id"),
                     "mentions": message["mentions"],
                     "planned_deliveries": [
                         {k: d.get(k) for k in ("agent_id", "mode", "task_id", "reason")}
                         for d in message["deliveries"]
                     ],
                     "stored": stored, "principal": audit.principal(auth),
                 })
    deliveries = _deliver(chat, message, auth)
    if stored:
        # Taskflow step 2 (#zp39yv N5): book precise mentions, and a
        # reply to a named post settles the replier's own row. Best
        # effort beside delivery: a booking failure is audited, never
        # rolls back the message.
        try:
            from app import named_acks
            named_acks.book_group_message(
                tenant_id, message_ref=stored_id,
                sender=sender_agent_id, text=text,
                structured_mentions=precise_mentions,
                member_ids=set(member_ids))
            if reply_to and sender_agent_id:
                try:
                    named_acks.ack(tenant_id, auth_agent_id=sender_agent_id,
                                   channel="hub", message_ref=reply_to,
                                   kind="reply")
                except named_acks.NamedAckError:
                    pass  # replying to a post that never named you
        except Exception:  # noqa: BLE001
            audit.record(tenant_id, "group.message.named_ack_failed",
                         chat_id, {"chat_id": chat_id,
                                   "group_message_id": stored_id})
    message = db.get_group_message(stored_id)
    view = _message_view(message)
    view["deliveries"] = deliveries
    return view, stored


def _deliver(chat, message, auth):
    """Execute (or re-drive) a stored delivery plan. Idempotent per member:
    dispatches resolve through the derived dispatch key, appends through the
    derived message key. A planned dispatch that can no longer be created
    (member suspended in between) is recorded as skipped with its reason."""
    tenant_id = chat["tenant_id"]
    chat_id = chat["chat_id"]
    plan = message["deliveries"]
    results = []
    changed = False
    for planned in plan:
        d = dict(planned)
        if d["mode"] == MODE_DISPATCHED:
            key = _derived_dispatch_key(chat_id, message["client_idempotency_key"], d["agent_id"])
            task = orchestration.find_dispatched_task(tenant_id, key)
            if task is None:
                try:
                    task = orchestration.create_task(
                        tenant_id, d["agent_id"],
                        _task_title(chat["name"], message["text"]),
                        created_by_agent_id=message.get("sender_agent_id"),
                        task_class=GROUP_TASK_CLASS,
                        task_id=d["task_id"],
                        group_id=chat_id,
                        body=render_dispatch_body(chat, message, d["agent_id"]),
                        client_idempotency_key=key,
                        level=d.get("level") or "normal",
                    )
                except ValueError as exc:
                    d = {"agent_id": d["agent_id"], "mode": MODE_SKIPPED, "reason": str(exc)}
                    changed = True
                    results.append(d)
                    continue
                _audit_dispatch(tenant_id, task, d["agent_id"], auth, chat_id,
                                message["group_message_id"])
            if task["task_id"] != d.get("task_id"):
                d["task_id"] = task["task_id"]
                changed = True
            db.insert_group_chat_task(chat_id, task["task_id"], d["agent_id"], "dispatch",
                                      message["group_message_id"], db.now_iso())
        elif d["mode"] == MODE_APPENDED:
            task = db.get_task(d["task_id"])
            result = bus.send(
                tenant_id=tenant_id,
                sender_agent_id=message.get("sender_agent_id") or CONSOLE_AGENT_ID,
                recipient_agent_id=d["agent_id"],
                task_id=d["task_id"],
                event_type="task.body",
                payload={"text": message["text"], "group_chat_id": chat_id,
                         "group_message_id": message["group_message_id"]},
                client_idempotency_key=f"grp:{message['group_message_id']}:{d['agent_id']}",
                trace_id=task.get("trace_id") if task else None,
                level=d.get("level") or "normal",
            )
            stored_msg = result["message"]
            audit.record(tenant_id, "message.send" if result["stored"] else "message.duplicate",
                         d["task_id"], {
                             "task_id": d["task_id"],
                             "message_id": stored_msg["message_id"],
                             "event_type": "task.body",
                             "sender_agent_id": stored_msg["sender_agent_id"],
                             "recipient_agent_id": stored_msg["recipient_agent_id"],
                             "trace_id": stored_msg.get("trace_id"),
                             "correlation_id": stored_msg.get("correlation_id"),
                             "stored": result["stored"],
                             "principal": audit.principal(auth),
                             "chat_id": chat_id,
                             "group_message_id": message["group_message_id"],
                         })
        results.append(d)
    if changed:
        db.update_group_message_deliveries(message["group_message_id"], results)
    return results


def _task_title(chat_name, text):
    head = " ".join(text.split())[:TITLE_TEXT_CHARS]
    return f"{chat_name} · {head}"


def _audit_dispatch(tenant_id, task, agent_id, auth, chat_id, group_message_id,
                    kind="dispatch", extra=None):
    stored = task.get("stored", True)
    detail = {
        "task_id": task["task_id"], "agent_id": agent_id,
        "created_by_agent_id": task.get("created_by_agent_id"),
        "trace_id": task["trace_id"],
        "principal": audit.principal(auth), "stored": stored,
        "chat_id": chat_id, "group_message_id": group_message_id, "kind": kind,
    }
    if extra:
        detail.update(extra)
    audit.record(tenant_id, "task.create" if stored else "task.create.duplicate",
                 task["task_id"], detail)


def render_dispatch_body(chat, message, agent_id):
    """Task body of a newly dispatched group task (spec §3.3 point 3):
    chat name + member list + the latest group record (owner messages and
    member replies, at most 20 entries / 8000 characters, oldest first,
    everything strictly before this message) + this message. The only thing
    shared between members is this group context -- never long-term memory."""
    chat_id = chat["chat_id"]
    members = [
        f"{_display_name(a)} ({a})" for a in _current_member_ids(chat_id)
    ]
    history = []
    for entry in _timeline_entries(chat)[0]:
        if entry["kind"] not in ("message", "reply"):
            continue
        if entry.get("group_message_id") == message["group_message_id"] and entry["kind"] == "message":
            continue
        if entry["created_at"] >= message["created_at"]:
            continue
        if entry["kind"] == "message":
            who = entry.get("sender_name") or "主人"
        else:
            who = entry["agent_name"]
        history.append(f"- {who}: {' '.join(entry['text'].split())}")
    picked, used = [], 0
    for line in reversed(history[-CONTEXT_MAX_ENTRIES:]):
        if used + len(line) > CONTEXT_MAX_CHARS:
            break
        picked.append(line)
        used += len(line)
    picked.reverse()
    lines = [
        f"[群聊] {chat['name']} ({chat_id})",
        "成员: " + "、".join(members),
        f"你是 {_display_name(agent_id)} ({agent_id}); 请在本任务上回复, 你的回复会显示在群里。",
    ]
    if message.get("mentions"):
        lines.append("本条消息 @: " + "、".join(_display_name(a) for a in message["mentions"]))
    lines.append("最近群记录 (从旧到新):" if picked else "最近群记录: 无")
    lines.extend(picked)
    lines.append("本条消息:")
    lines.append(message["text"])
    block = auto_skill.inject(message["text"])
    if block:
        lines.append(block)
    return "\n".join(lines)


