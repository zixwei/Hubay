# --- helpers ---------------------------------------------------------------


def _envelope(tenant_id, chat_id, event_type, payload, sender_agent_id=None):
    """Hub-initiated group event envelope: same build_envelope as every
    other event, recipient = "console", task_id column = chat_id. The
    sender is the acting member for agent-key writes, else "console"."""
    return build_envelope(
        tenant_id=tenant_id,
        sender_agent_id=sender_agent_id or CONSOLE_AGENT_ID,
        recipient_agent_id=CONSOLE_AGENT_ID,
        task_id=chat_id,
        event_type=event_type,
        payload=payload,
    )


def _derived_dispatch_key(chat_id, client_key, agent_id):
    """grp: + first 40 hex of sha256(chat_id|client key|agent_id): fits the
    existing ^[A-Za-z0-9._:-]{1,128}$ key format, and a retried group
    message maps every member to the same task (spec §3.2 step 3/5)."""
    digest = hashlib.sha256(f"{chat_id}|{client_key}|{agent_id}".encode("utf-8")).hexdigest()
    return "grp:" + digest[:40]


def _derived_handoff_key(chat_id, client_key):
    digest = hashlib.sha256(f"{chat_id}|handoff|{client_key}".encode("utf-8")).hexdigest()
    return "grph:" + digest[:40]


def _display_name(agent_id, agent=None):
    if agent is None:
        agent = db.get_agent(agent_id)
    if agent and agent.get("name"):
        return agent["name"]
    return agent_id


def _clean_name(name):
    if name is None:
        return ""
    # F6r phase 2: surrogate name must degrade, not crash the
    # insert_group_chat bind / echo render (create + rename).
    return clean_surrogates(name).strip()


def _default_name(member_ids):
    """Member names in join order, joined; clipped to NAME_MAX_LENGTH."""
    joined = clean_surrogates(
        "、".join(_display_name(a) for a in member_ids))
    return joined[:NAME_MAX_LENGTH] or "群聊"


def _check_name(name):
    if len(name) > NAME_MAX_LENGTH:
        raise ValueError(f"group chat name must be 1-{NAME_MAX_LENGTH} characters")


def _check_member_candidate(tenant_id, agent_id):
    """A member must be an existing, Active agent of THIS tenant and never
    the console dispatch identity. Unknown and other-tenant ids read the
    same ("not found"), so another tenant's agent ids are not confirmed."""
    if not isinstance(agent_id, str) or not agent_id:
        raise ValueError("agent_id must be a non-empty string")
    if agent_id == CONSOLE_AGENT_ID:
        raise ValueError("console is the client's dispatch identity and cannot be a member")
    agent = db.get_agent(agent_id, tenant_id=tenant_id)
    if not agent:
        raise ValueError(f"agent {agent_id} not found")
    if agent["status"] != "Active":
        raise ValueError(f"agent {agent_id} is {agent['status']}, not Active")
    return agent


def _acting_agent_id(auth):
    """The member behind an agent key, or None for the tenant key. The
    identity always comes from the credential, never from the body."""
    if auth and auth.get("auth_kind") == "agent":
        return auth.get("agent_id")
    return None


def _get_chat_or_404(tenant_id, chat_id, agent_id=None):
    """Unknown, deleted, other-tenant -- and, for an agent key, a chat the
    agent is not a current member of -- all read the same: 404."""
    chat = db.get_group_chat(chat_id)
    if not chat or chat["tenant_id"] != tenant_id or chat["status"] != "active":
        raise GroupChatNotFound(chat_id)
    if agent_id is not None and agent_id not in _current_member_ids(chat_id):
        raise GroupChatNotFound(chat_id)
    return chat


def _current_member_ids(chat_id):
    return [m["agent_id"] for m in db.list_group_chat_members(chat_id)
            if m["status"] == "member"]


def _message_text(payload):
    if isinstance(payload, dict):
        text = payload.get("text")
        if isinstance(text, str):
            return text
        return json.dumps(payload, ensure_ascii=False)
    return str(payload)


