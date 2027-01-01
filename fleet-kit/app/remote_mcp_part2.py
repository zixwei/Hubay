TOOL_POLICIES = {
    "list_agents": ("octopus:read", True, False, True, False),
    "heartbeat": ("octopus:write", False, False, True, False),
    "send_task": ("octopus:dispatch", False, False, False, True),
    "get_task": ("octopus:read", True, False, True, False),
    "send_message": ("octopus:write", False, False, False, True),
    "reply": ("octopus:write", False, False, False, True),
    "update_task_status": ("octopus:write", False, True, False, False),
    "get_messages": ("octopus:read", True, False, True, False),
    "get_events": ("octopus:read", True, False, True, False),
    "list_deliveries": ("octopus:read", True, False, True, False),
    "list_approvals": ("octopus:read", True, False, True, False),
    "list_group_chats": ("octopus:read", True, False, True, False),
    "group_send": ("octopus:write", False, False, False, True),
    "group_read": ("octopus:read", True, False, True, False),
    "register_runner": ("octopus:write", False, False, True, False),
    "save_handoff": ("octopus:write", False, False, False, False),
    "get_handoff": ("octopus:read", True, False, True, False),
    "post_blackboard": ("octopus:write", False, False, False, True),
    "read_blackboard": ("octopus:read", True, False, True, False),
    "classroom_brief": ("octopus:read", True, False, True, False),
    "get_profile": ("octopus:read", True, False, True, False),
}

_OUTPUT_PROPERTIES = {
    "list_agents": {"agents": {"type": "array", "items": {"type": "object"}}},
    "get_task": {
        "task": {"type": "object"},
        "messages": {"type": "array", "items": {"type": "object"}},
    },
    "update_task_status": {
        "previous_status": {"type": "string"},
        "task": {"type": "object"},
        "changed": {"type": "boolean"},
    },
    "get_messages": {"messages": {"type": "array", "items": {"type": "object"}}},
    "get_events": {
        "events": {"type": "array", "items": {"type": "object"}},
        "latest_seq": {"type": "integer"},
    },
    "list_deliveries": {
        "deliveries": {"type": "array", "items": {"type": "object"}},
        "count": {"type": "integer"},
    },
    "list_approvals": {"approvals": {"type": "array", "items": {"type": "object"}}},
    "list_group_chats": {"group_chats": {"type": "array", "items": {"type": "object"}}},
    "get_handoff": {
        "latest": {"type": ["object", "null"]},
        "handoffs": {"type": "array", "items": {"type": "object"}},
    },
    "read_blackboard": {
        "posts": {"type": "array", "items": {"type": "object"}},
        "count": {"type": "integer"},
    },
    "get_profile": {
        "id": {"type": "string"},
        "name": {"type": "string"},
        "agent_id": {"type": "string"},
    },
}

TOOLS_SPEC.extend(remote_mcp_fleet.FLEET_TOOLS_SPEC)
TOOL_POLICIES.update(remote_mcp_fleet.FLEET_TOOL_POLICIES)
_OUTPUT_PROPERTIES.update(remote_mcp_fleet.FLEET_OUTPUT_PROPERTIES)

for _tool in TOOLS_SPEC:
    _scope, _read_only, _destructive, _idempotent, _open_world = TOOL_POLICIES[
        _tool["name"]
    ]
    _tool["annotations"] = {
        "title": _tool["name"].replace("_", " ").title(),
        "readOnlyHint": _read_only,
        "destructiveHint": _destructive,
        "idempotentHint": _idempotent,
        "openWorldHint": _open_world,
    }
    _tool.setdefault("_meta", {})["octopus/approvalTier"] = mcp_policy.base_tier(
        _tool["name"], read_only=_read_only, known=True)
    _tool["outputSchema"] = {
        "type": "object",
        "properties": _OUTPUT_PROPERTIES.get(_tool["name"], {}),
        "additionalProperties": True,
    }
    if _tool["name"] == "get_profile":
        _tool["outputSchema"]["required"] = ["id", "name", "agent_id"]



class PolicyDenied(Exception):
    """MCP policy refusal carrying a structured payload for the caller."""

    def __init__(self, payload: dict):
        super().__init__(payload.get("error", "policy_denied"))
        self.payload = payload


def _validate_confirm_args(name: str, args: dict, auth: dict) -> None:
    """Handler-equivalent validation run BEFORE any approval is
    consumed or requested, so an invalid call (unknown status spelling,
    missing title, non-member mention, ...) can neither burn a grant
    nor create a pending approval for an effect that cannot execute."""
    tenant_id = auth["tenant_id"]
    caller_agent = auth.get("agent_id")
    if name == "send_task":
        target = _s(args, "agent_id")
        title = _s(args, "title")
        _s(args, "body")
        level = _s(args, "level")
        _s(args, "acceptance_criteria")
        _s(args, "parent_task_id")
        if not target or not title:
            raise ValueError("agent_id and title are required")
        if level and level not in ("normal", "urgent", "notice"):
            raise ValueError("level must be normal, urgent, or notice")
    elif name == "update_task_status":
        task_id = _s(args, "task_id")
        status = _s(args, "status")
        _s(args, "reason")
        if not task_id or not status:
            raise ValueError("task_id and status are required")
        if status not in orchestrator.VALID_TRANSITIONS:
            raise ValueError(f"unknown status {status}")
        task = _task_for_caller(tenant_id, caller_agent, task_id)
        if not orchestrator.can_request_status(task, auth, status):
            raise HTTPException(
                status_code=403,
                detail="this credential may not move this task to that status",
            )
        if status not in orchestrator.VALID_TRANSITIONS.get(
                task.get("status"), set()):
            raise ValueError(
                f"cannot move task {task_id} from {task.get('status')} "
                f"to {status}")
    elif name == "post_blackboard":
        content = _s(args, "content")
        title = _s(args, "title")
        kind = _s(args, "kind", "fact") or "fact"
        _str_list(args, "mentions")
        pinned = _b(args, "pinned", False)
        task_id = _s(args, "task_id")
        _s(args, "client_idempotency_key")
        if not content:
            raise ValueError("content is required")
        if len(content) > blackboard_service.MAX_CONTENT_LEN:
            raise ValueError("content exceeds maximum length")
        if len(title) > blackboard_service.MAX_TITLE_LEN:
            raise ValueError("title exceeds maximum length")
        if kind not in blackboard_service.VALID_KINDS:
            raise ValueError(
                f"kind must be one of {', '.join(blackboard_service.VALID_KINDS)}")
        if task_id:
            ref = db.get_task(task_id)
            if ref is None or ref.get("tenant_id") != tenant_id:
                raise ValueError("referenced task not found")
        if pinned and db.count_pinned_blackboard_posts(tenant_id) >= \
                blackboard_service.MAX_PINNED_POSTS:
            raise ValueError("pinned blackboard post limit reached")
    elif name == "group_send":
        chat_id = _s(args, "chat_id")
        text = _s(args, "text")
        mentions = args.get("mentions") or []
        if not isinstance(mentions, list) or not all(
                isinstance(m, str) for m in mentions):
            raise ValueError("mentions must be a list of strings")
        if not chat_id or not text:
            raise ValueError("chat_id and text are required")
        try:
            group_chat_service._get_chat_or_404(
                tenant_id, chat_id, caller_agent)
            members = group_chat_service._current_member_ids(chat_id)
        except group_chat_service.GroupChatNotFound:
            raise ValueError("group chat not found")
        for mention in mentions:
            clean = mention.strip()
            if clean and clean.lower().lstrip("@") not in (
                    "all", "everyone", "全体", "所有人") and clean not in members:
                raise ValueError(
                    f"agent {clean} is not a member of this group chat")


def _enforce_mcp_policy(name: str, args: dict, auth: dict) -> dict:
    """Three-tier gate (app.mcp_policy) run before every tools/call.

    DENY and emergency-stop refusals never execute. Blocking CONFIRM
    variants (urgent send_task, cancel, pinned rule) need a granted,
    unused, unexpired approval bound to (operation, exact payload
    target, exact requester); the approval is consumed here, exactly
    once, after argument validation and before execution, and stays
    spent if the handler then fails (it may have landed a partial
    effect; refunding would duplicate it on retry). Internal
    communication (send/group/mention/urgent) is ALLOW and never
    reaches here; CONFIRM is only cancel / pinned rule. Returns the
    policy context for _call_tool.
    """
    ctx = {"consumed_approval_id": None, "downgrade": None,
           "mention_level": "urgent", "allow_urgent": True}
    policy = TOOL_POLICIES.get(name)
    read_only = bool(policy and policy[1])
    caller_agent = auth.get("agent_id")
    tier, operation, target = mcp_policy.classify(
        name, args, read_only=read_only, known=policy is not None,
        caller_agent=caller_agent)
    tenant_id = auth["tenant_id"]
    requested_by = caller_agent or tenant_id
    from app import observability as audit
    if tier == mcp_policy.DENY:
        reason = ("emergency_stop" if mcp_policy.emergency_stop_active()
                  and not read_only and policy is not None
                  and not mcp_policy.is_blacklisted(name)
                  else "blacklisted_or_unknown_tool")
        audit.record(tenant_id, "mcp.policy.deny", name, {
            "tool": name, "tier": tier, "reason": reason,
            "principal": {"kind": "agent" if caller_agent else "tenant",
                          "agent_id": caller_agent},
        })
        raise PolicyDenied({"error": "policy_denied", "tier": tier,
                            "tool": name, "reason": reason})
    if name == "post_blackboard" and caller_agent is not None and \
            (_s(args, "kind", "fact") or "fact") == "rule":
        # Pinned/unpinned rule posts are owner-only. Refuse at policy
        # time, before any pending approval exists, so an agent flow
        # can never dead-end at a downstream 403 with a burned grant.
        audit.record(tenant_id, "mcp.policy.deny", name, {
            "tool": name, "tier": mcp_policy.DENY,
            "reason": "owner_only_rule",
            "principal": {"kind": "agent", "agent_id": caller_agent},
        })
        raise PolicyDenied({"error": "policy_denied",
                            "tier": mcp_policy.DENY, "tool": name,
                            "reason": "owner_only_rule",
                            "detail": "only the owner may post kind='rule' "
                                      "blackboard entries"})
    if tier == mcp_policy.ALLOW:
        return ctx
    # CONFIRM: validate first so invalid calls burn nothing.
    _validate_confirm_args(name, args, auth)
    reason = mcp_policy.confirm_reason(name, args, caller_agent)
    try:
        ctx["consumed_approval_id"] = policy_gate.enforce_confirm(
            tenant_id=tenant_id, requested_by=requested_by, tool=name,
            operation=operation, target=target, reason=reason,
            approval_id=args.get("approval_id"))
    except policy_gate.PolicyRefusal as exc:
        raise PolicyDenied(exc.payload)
    return ctx

def _call_tool(name: str, args: dict, auth: dict, policy_ctx: dict | None = None) -> dict:
    policy_ctx = policy_ctx or {}
    tenant_id = auth["tenant_id"]
    caller_agent = auth.get("agent_id")

    if name == "get_profile":
        agent_id = _require_agent(auth)
        agent = registry.get_agent(agent_id, tenant_id=tenant_id) or {}
        return {
            "id": oauth_mcp.profile_id(tenant_id, agent_id),
            "name": agent.get("name") or agent_id,
            "agent_id": agent_id,
        }

    if name == "list_agents":
        return {"agents": db.list_agents(tenant_id=tenant_id)}

    if name == "heartbeat":
        agent_id = _require_agent(auth)
        res = dict(registry.heartbeat(tenant_id, agent_id))
        res["pending_deliveries"] = db.watch_deliveries(
            tenant_id, agent_id, since=0, limit=50
        )
        res["pending_count"] = db.count_pending_deliveries(tenant_id, agent_id)
        return res

    if name == "send_task":
        target = _s(args, "agent_id")
        title = _s(args, "title")
        body_text = _s(args, "body") or None
        level = _s(args, "level")
        if not target or not title:
            raise ValueError("agent_id and title are required")
        if level and level not in ("normal", "urgent", "notice"):
            raise ValueError("level must be normal, urgent, or notice")
        # Gap 3, same rule as REST _resolve_wake_level: an omitted
        # level resolves by sender -- tenant/operator (console)
        # urgent, an agent caller normal; explicit level wins.
        if not level:
            level = "urgent" if caller_agent in (None, "console") else "normal"
        # #qsbm6z: same dispatch gate as REST POST /tasks -- same-tenant
        # agents dispatch by default; can_dispatch / rate / depth caps
        # refuse with a clear detail. Tenant credentials dispatch as the
        # operator/console, never impersonating an agent.
        acceptance = _s(args, "acceptance_criteria")
        parent_task_id = _s(args, "parent_task_id") or None
        dispatch_depth = 0
        effective_parent_id = parent_task_id
        if caller_agent:
            try:
                dispatch_depth, effective_parent_id = \
                    orchestrator.check_agent_dispatch(
                        tenant_id, caller_agent, target,
                        parent_task_id=parent_task_id)
            except orchestrator.DispatchDenied as exc:
                raise HTTPException(status_code=exc.status,
                                    detail=exc.detail)
        task = orchestrator.create_task(
            tenant_id,
            target,
            title,
            created_by_agent_id=caller_agent,
            body=body_text,
            level=level,
            acceptance_criteria=acceptance,
            parent_task_id=effective_parent_id,
            dispatch_depth=dispatch_depth,
        )
        if caller_agent:
            orchestrator.record_agent_dispatch(
                tenant_id, caller_agent, target, "mcp_task",
                task["task_id"])
            from app import observability as audit
            audit.record(tenant_id, "task.create", task["task_id"], {
                "task_id": task["task_id"], "agent_id": target,
                "created_by_agent_id": caller_agent,
                "dispatch_depth": dispatch_depth,
                "parent_task_id": effective_parent_id,
                "acceptance_criteria": acceptance[:500],
                "title_summary": title[:200],
                "principal": {"kind": "agent", "agent_id": caller_agent},
            })
        if target != caller_agent:
            wake_notify.notify(
                tenant_id, target, "task_assigned",
                task_id=task["task_id"],
                sender_agent_id=caller_agent,
                level=level,
            )
            adapter_service.maybe_auto_invoke(
                tenant_id, target,
                reason="task_assigned",
                prompt=body_text or title,
                task_id=task["task_id"],
                sender_agent_id=caller_agent,
                level=level,
            )
        return task

    if name == "get_task":
        task_id = _s(args, "task_id")
        task = _task_for_caller(tenant_id, caller_agent, task_id)
        return {"task": task, "messages": bus.list_for_task(task_id)}

    if name == "send_message":
        agent_id = _require_agent(auth)
        recipient = _s(args, "recipient_agent_id")
        task_id = _s(args, "task_id")
        text = _s(args, "text")
        event_type = _s(args, "event_type", "message") or "message"
        if not recipient or not task_id or not text:
            raise ValueError("recipient_agent_id, task_id, and text are required")
        _task_for_caller(tenant_id, agent_id, task_id)
        return bus.send(
            tenant_id=tenant_id,
            sender_agent_id=agent_id,
            recipient_agent_id=recipient,
            task_id=task_id,
            event_type=event_type,
            payload={"text": text},
            client_idempotency_key=f"rmcp:{uuid.uuid4().hex}",
        )

    if name == "reply":
        agent_id = _require_agent(auth)
        task_id = _s(args, "task_id")
        text = _s(args, "text")
        if not task_id or not text:
            raise ValueError("task_id and text are required")
        task = _task_for_caller(tenant_id, agent_id, task_id)
        prior = sorted(bus.list_for_task(task_id), key=lambda m: m["created_at"])
        # console 是客户端调度身份, 不是注册成员 (与 REST POST /tasks/{id}/messages 一致):
        # 远程 Hub 上没有 console 行, 回复给 console 不应回退成 agent 自己。
        recipient = next(
            (
                m["sender_agent_id"]
                for m in reversed(prior)
                if m["sender_agent_id"] != agent_id
                and (
                    m["sender_agent_id"] == "console"
                    or db.get_agent(m["sender_agent_id"], tenant_id=tenant_id)
                )
            ),
            "console",
        )
        result = bus.send(
            tenant_id=tenant_id,
            sender_agent_id=agent_id,
            recipient_agent_id=recipient,
            task_id=task_id,
            event_type="reply",
            payload={"text": text},
            client_idempotency_key=f"rmcp-reply:{uuid.uuid4().hex}",
            trace_id=task.get("trace_id"),
        )
        if result["stored"] and recipient != agent_id:
            wake_notify.notify(
                tenant_id,
                recipient,
                "message",
                task_id=task_id,
                sender_agent_id=agent_id,
                level="normal",
            )
        return result

    if name == "update_task_status":
        task_id = _s(args, "task_id")
        status = _s(args, "status")
        reason = _s(args, "reason") or None
        if not task_id or not status:
            raise ValueError("task_id and status are required")
        if status not in orchestrator.VALID_TRANSITIONS:
            raise ValueError(f"unknown status {status}")
        task = _task_for_caller(tenant_id, caller_agent, task_id)
        if not orchestrator.can_request_status(task, auth, status):
            raise HTTPException(
                status_code=403,
                detail="this credential may not move this task to that status",
            )
        if status == "working" and task.get("status") == "working":
            return {"previous_status": "working", "task": task, "changed": False}
        acting_agent_id = caller_agent or "console"
        try:
            previous, updated = orchestrator.transition(
                task_id,
                status,
                reason=reason,
                acting_agent_id=acting_agent_id,
            )
        except orchestrator.TransitionConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        return {"previous_status": previous, "task": updated, "changed": True}

    if name == "get_messages":
        task_id = _s(args, "task_id")
        _task_for_caller(tenant_id, caller_agent, task_id)
        return {"messages": bus.list_for_task(task_id)}

    if name == "get_events":
        # Clamp both ends: SQLite binds signed 64-bit ints only, so an
        # after_seq above 2^63-1 would OverflowError into a 500
        # instead of a clean empty page (#306 B2-R2).
        after_seq = min(max(0, _i(args, "after_seq", 0)), 9223372036854775807)
        limit = max(1, min(_i(args, "limit", 50), 200))
        if caller_agent:
            # D16 boundary: an agent-bound credential (OAuth or agent key)
            # only sees events for tasks it participates in. Tenant
            # credentials keep whole-tenant visibility.
            task_ids = [
                t["task_id"]
                for t in db.list_tasks(
                    tenant_id=tenant_id,
                    participant_agent_id=caller_agent,
                    limit=None,
                )
            ]
            if not task_ids:
                return {"events": [], "latest_seq": after_seq}
            rows = db.list_hub_events_after(
                after_seq, tenant_id=tenant_id, tasks=task_ids, limit=limit
            )
        else:
            rows = db.list_hub_events_after(
                after_seq, tenant_id=tenant_id, limit=limit
            )
        events = [
            {
                "seq": r["tenant_seq"],
                "event_type": r["event_type"],
                "envelope": mcp_policy.clean_surrogates_deep(
                    loads_stored_json(r["envelope_json"],
                    {"_unparseable_envelope": True})),
            }
            for r in rows
        ]
        return {
            "events": events,
            "latest_seq": events[-1]["seq"] if events else after_seq,
        }

    if name == "list_deliveries":
        agent_id = _require_agent(auth)
        limit = max(1, min(_i(args, "limit", 50), 200))
        items = db.watch_deliveries(tenant_id, agent_id, since=0, limit=limit)
        return {"deliveries": items, "count": len(items)}

    if name == "list_approvals":
        status = (_s(args, "status") or "").strip().lower() or None
        rows = db.list_approvals(tenant_id=tenant_id)
        if caller_agent:
            rows = [
                r for r in rows
                if caller_agent in (r.get("requested_by"), r.get("reviewer_agent_id"))
            ]
        if status:
            rows = [r for r in rows if str(r.get("status") or "").lower() == status]
        return {"approvals": rows}

    if name == "list_group_chats":
        # 与 REST GET /group-chats 同路: 服务层按当前成员过滤并返回
        # chat_view 形状。原始行无 agent_ids 列 (成员在
        # group_chat_members 表), 按它过滤会让 agent 钥匙恒空 (#306 B2-R4)。
        return {
            "group_chats": group_chat_service.list_chats(
                tenant_id, caller_agent
            )
        }

    if name == "group_send":
        chat_id = _s(args, "chat_id")
        text = _s(args, "text")
        mentions = args.get("mentions") or []
        if not isinstance(mentions, list) or not all(
            isinstance(m, str) for m in mentions
        ):
            raise ValueError("mentions must be a list of strings")
        if not chat_id or not text:
            raise ValueError("chat_id and text are required")
        try:
            message, stored = group_chat_service.send_message(
                tenant_id,
                chat_id,
                text,
                mentions,
                f"rmcp-gc:{uuid.uuid4().hex}",
                auth,
                allow_urgent=policy_ctx.get("allow_urgent", True),
            )
        except group_chat_service.GroupChatNotFound:
            raise ValueError("group chat not found")
        except group_chat_service.GroupChatConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        if stored:
            mention_set = set(message.get("mentions") or mentions)
            for delivery in message.get("deliveries") or []:
                wake_reason = (
                    "group_mention"
                    if delivery["agent_id"] in mention_set
                    else "group_message"
                )
                wake_level = delivery.get("level") or (
                    "urgent" if delivery["agent_id"] in mention_set else "normal"
                )
                wake_notify.notify(
                    tenant_id,
                    delivery["agent_id"],
                    wake_reason,
                    task_id=delivery.get("task_id"),
                    group_chat_id=chat_id,
                    sender_agent_id=message.get("sender_agent_id"),
                    level=wake_level,
                )
                adapter_service.maybe_auto_invoke(
                    tenant_id,
                    delivery["agent_id"],
                    reason=wake_reason,
                    prompt=text,
                    task_id=delivery.get("task_id"),
                    sender_agent_id=message.get("sender_agent_id"),
                    context=f"群聊 {chat_id} 消息 (发送者: {message.get('sender_agent_id') or '主人'})",
                    level=wake_level,
                )
        result = {**message, "stored": stored}
        if policy_ctx.get("downgrade"):
            result.update(policy_ctx["downgrade"])
        return result

    if name == "group_read":
        chat_id = _s(args, "chat_id")
        limit = max(1, min(_i(args, "limit", 30), 200))
        return group_chat_service.timeline(
            tenant_id, chat_id, limit=limit, agent_id=caller_agent
        )

    if name == "register_runner":
        agent_id = _require_agent(auth)
        return runner_service.register_runner_record(
            tenant_id,
            agent_id,
            runner_id=args.get("runner_id"),
            device_name=args.get("device_name", ""),
            os_name=args.get("os_name", ""),
            workspace_path=args.get("workspace_path", ""),
            repo=args.get("repo", ""),
            branch=args.get("branch", ""),
            commit_sha=args.get("commit_sha", ""),
            takeover=_b(args, "takeover", True),
        )

    if name == "save_handoff":
        agent_id = _require_agent(auth)
        return runner_service.save_handoff_record(
            tenant_id,
            agent_id,
            task_id=_s(args, "task_id"),
            summary=args.get("summary", ""),
            next_steps=args.get("next_steps", ""),
            repo=args.get("repo", ""),
            branch=args.get("branch", ""),
            commit_sha=args.get("commit_sha", ""),
            runner_id=args.get("runner_id"),
            device_name=args.get("device_name", ""),
            artifacts=args.get("artifacts") or [],
        )

    if name == "get_handoff":
        task_id = _s(args, "task_id") or None
        limit = max(1, min(_i(args, "limit", 5), 50))
        if task_id:
            _task_for_caller(tenant_id, caller_agent, task_id)
            rows = db.list_task_handoffs(tenant_id, task_id=task_id, limit=limit)
        else:
            agent_id = _require_agent(auth)
            rows = db.list_task_handoffs(tenant_id, agent_id=agent_id, limit=limit)
        return {"latest": rows[0] if rows else None, "handoffs": rows}

    if name == "post_blackboard":
        author = caller_agent or "owner"
        result = blackboard_service.post_to_blackboard(
            tenant_id,
            author=author,
            content=_s(args, "content"),
            title=_s(args, "title"),
            kind=_s(args, "kind", "fact") or "fact",
            mentions=_str_list(args, "mentions"),
            pinned=_b(args, "pinned", False),
            task_id=_s(args, "task_id") or None,
            client_idempotency_key=_s(args, "client_idempotency_key") or None,
            mention_level=policy_ctx.get("mention_level", "urgent"),
        )
        if policy_ctx.get("downgrade"):
            result = {**result, **policy_ctx["downgrade"]}
        return result

    if name == "read_blackboard":
        limit = max(1, min(_i(args, "limit", 20), 100))
        pinned_only = _b(args, "pinned_only", False)
        posts = db.list_blackboard_posts(
            tenant_id,
            limit=limit,
            pinned_only=pinned_only,
            visible_agent_id=caller_agent,
        )
        return {"posts": posts, "count": len(posts)}

    if name == "classroom_brief":
        limit = max(1, min(_i(args, "limit", 12), 50))
        return blackboard_service.get_classroom_brief_data(
            tenant_id, limit=limit, visible_agent_id=caller_agent
        )

    fleet_result = remote_mcp_fleet.call_fleet_tool(name, args, auth)
    if fleet_result is not None:
        return fleet_result

    raise KeyError(f"unknown tool: {name}")


