
router = APIRouter(tags=["remote-mcp"])

PROTOCOL_VERSION = "2025-03-26"
SERVER_INFO = {"name": "octopus-remote-mcp", "version": "1.0.0"}


def _bearer_token(request: Request) -> str | None:
    auth_hdr = request.headers.get("authorization") or ""
    if auth_hdr.lower().startswith("bearer "):
        return auth_hdr[7:].strip() or None
    return None


def _extract_api_key(request: Request) -> str | None:
    x_key = request.headers.get("x-api-key")
    if x_key:
        return x_key.strip()
    return _bearer_token(request)


def _unauthorized(request: Request, detail: str = "invalid or missing MCP credential"):
    return HTTPException(
        status_code=401,
        detail=detail,
        headers={"WWW-Authenticate": oauth_mcp.challenge_header(request)},
    )


def _authenticate(request: Request) -> dict:
    bearer = _bearer_token(request)
    if bearer and bearer.startswith(oauth_mcp.ACCESS_TOKEN_PREFIX):
        auth = oauth_mcp.authenticate_access_token(request, bearer)
        if auth is None:
            raise _unauthorized(request, "invalid, expired, or revoked OAuth access token")
        return auth
    presented = _extract_api_key(request)
    if not presented:
        raise _unauthorized(request)
    try:
        return require_api_key(request, x_api_key=presented)
    except HTTPException as exc:
        if exc.status_code == 401:
            raise _unauthorized(request, str(exc.detail)) from exc
        raise


def _require_agent(auth: dict) -> str:
    agent_id = auth.get("agent_id")
    if not agent_id:
        raise HTTPException(
            status_code=403,
            detail="agent credential required for this MCP tool",
        )
    return agent_id


def _s(args: dict, key: str, default: str = "") -> str:
    """String argument or a clean ValueError (never an AttributeError 500)."""
    val = args.get(key)
    if val is None:
        return default
    if not isinstance(val, str):
        raise ValueError(f"{key} must be a string")
    return val.strip()


def _i(args: dict, key: str, default: int) -> int:
    val = args.get(key, default)
    if val is None:
        return default
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"{key} must be an integer")
    return val


def _b(args: dict, key: str, default: bool = False) -> bool:
    val = args.get(key, default)
    if val is None:
        return default
    if not isinstance(val, bool):
        raise ValueError(f"{key} must be a boolean")
    return val


def _str_list(args: dict, key: str) -> list[str]:
    val = args.get(key)
    if val is None:
        return []
    if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
        raise ValueError(f"{key} must be a list of strings")
    return [x.strip() for x in val if x.strip()]


def _task_for_caller(tenant_id: str, caller_agent: str | None, task_id: str) -> dict:
    """Tenant-scoped task lookup; an agent credential only sees tasks it
    participates in (assignee or creator), same boundary as REST."""
    task = db.get_task(task_id)
    if not task or task.get("tenant_id") != tenant_id:
        raise ValueError("task not found")
    if caller_agent and caller_agent not in (
        task.get("agent_id"), task.get("created_by_agent_id")
    ):
        raise ValueError("task not found")
    return task


TOOLS_SPEC = [
    {
        "name": "list_agents",
        "description": "List all agents registered in this tenant and their current online status.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "heartbeat",
        "description": "Send a heartbeat for this agent and return pending deliveries count and items.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "send_task",
        "description": "Assign a task to another agent. Returns immediately with task_id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "description": "Target agent ID"},
                "title": {"type": "string", "description": "Task title"},
                "body": {"type": "string", "description": "Optional task description/instructions"},
                "level": {"type": "string", "enum": ["normal", "urgent", "notice"], "description": "Omitted resolves by sender: owner/console urgent, agent normal"},
                "acceptance_criteria": {"type": "string", "description": "What counts as done"},
                "parent_task_id": {"type": "string", "description": "Chain dispatch: task this was dispatched from"},
                "approval_id": {"type": "string", "description": "Granted human approval id; required when level=urgent (CONFIRM tier)"},
            },
            "required": ["agent_id", "title"],
        },
    },
    {
        "name": "get_task",
        "description": "Fetch full details and message history for a task by task_id.",
        "inputSchema": {
            "type": "object",
            "properties": {"task_id": {"type": "string"}},
            "required": ["task_id"],
        },
    },
    {
        "name": "send_message",
        "description": "Send a message to another agent on a task.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "recipient_agent_id": {"type": "string"},
                "task_id": {"type": "string"},
                "text": {"type": "string"},
                "event_type": {"type": "string", "default": "message"},
            },
            "required": ["recipient_agent_id", "task_id", "text"],
        },
    },
    {
        "name": "reply",
        "description": "Post a reply on a task back to the task sender or console.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "text": {"type": "string"},
            },
            "required": ["task_id", "text"],
        },
    },
    {
        "name": "update_task_status",
        "description": "Update a task's status (e.g. 'working' when starting to handle a message, or 'completed'/'failed').",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "status": {
                    "type": "string",
                    "enum": ["working", "completed", "failed", "cancelled"],
                },
                "reason": {"type": "string", "default": ""},
                    "approval_id": {"type": "string", "description": "Granted human approval id; required when status=cancelled (CONFIRM tier)"},
            },
            "required": ["task_id", "status"],
        },
    },
    {
        "name": "get_messages",
        "description": "List messages on a task.",
        "inputSchema": {
            "type": "object",
            "properties": {"task_id": {"type": "string"}},
            "required": ["task_id"],
        },
    },
    {
        "name": "get_events",
        "description": "Fetch Hub events after a cursor sequence number (non-blocking).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "after_seq": {"type": "integer", "default": 0},
                "limit": {"type": "integer", "default": 50},
            },
        },
    },
    {
        "name": "list_deliveries",
        "description": "List pending inbox deliveries addressed to this agent.",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "default": 50}},
        },
    },
    {
        "name": "list_approvals",
        "description": "List approval requests in this tenant.",
        "inputSchema": {
            "type": "object",
            "properties": {"status": {"type": "string", "default": "Pending"}},
        },
    },
    {
        "name": "list_group_chats",
        "description": "List group chats this agent belongs to.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "group_send",
        "description": "Send a message to a group chat (supports @mentions and auto-wakes near_realtime members).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "chat_id": {"type": "string"},
                "text": {"type": "string"},
                "mentions": {"type": "array", "items": {"type": "string"}},
                "approval_id": {"type": "string", "description": "Granted human approval id; required for urgent mention dispatch (CONFIRM tier), otherwise mentions downgrade to normal"},
            },
            "required": ["chat_id", "text"],
        },
    },
    {
        "name": "group_read",
        "description": "Read recent timeline entries of a group chat.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "chat_id": {"type": "string"},
                "limit": {"type": "integer", "default": 30},
            },
            "required": ["chat_id"],
        },
    },
    {
        "name": "register_runner",
        "description": "Register or switch the active physical device (Mac/Windows/Linux) for this agent and fetch the latest handoff snapshot.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "runner_id": {"type": "string", "description": "Stable device runner ID (auto-generated if omitted)"},
                "device_name": {"type": "string", "description": "Human-friendly device name, e.g. MacBook-Pro"},
                "os_name": {"type": "string", "description": "OS name, e.g. macOS / Windows / Linux"},
                "workspace_path": {"type": "string"},
                "repo": {"type": "string", "description": "Current GitHub repo, e.g. zixwei/Hubay"},
                "branch": {"type": "string", "description": "Current git branch"},
                "commit_sha": {"type": "string", "description": "Current git commit SHA"},
                "takeover": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "save_handoff",
        "description": "Save a structured task handoff snapshot (repo, branch, commit, summary, next_steps) so another device can continue seamlessly.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "summary": {"type": "string"},
                "next_steps": {"type": "string"},
                "repo": {"type": "string"},
                "branch": {"type": "string"},
                "commit_sha": {"type": "string"},
                "runner_id": {"type": "string"},
                "device_name": {"type": "string"},
                "artifacts": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["task_id", "summary"],
        },
    },
    {
        "name": "get_handoff",
        "description": "Fetch the latest handoff snapshot for a specific task_id or for this agent across tasks.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "limit": {"type": "integer", "default": 5},
            },
        },
    },
    {
        "name": "post_blackboard",
        "description": "Write a shared fact, rule, or @mention notice onto the classroom blackboard visible to all agents.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "content": {"type": "string"},
                "title": {"type": "string"},
                "kind": {"type": "string", "enum": ["fact", "task_notice", "rule", "handoff_note"], "default": "fact"},
                "mentions": {"type": "array", "items": {"type": "string"}},
                "pinned": {"type": "boolean", "default": False},
                "task_id": {"type": "string"},
                "client_idempotency_key": {"type": "string"},
                "approval_id": {"type": "string", "description": "Granted human approval id; required for a pinned rule (CONFIRM tier)"},
            },
            "required": ["content"],
        },
    },
    {
        "name": "read_blackboard",
        "description": "Read shared classroom blackboard facts, rules, and notices.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "default": 20},
                "pinned_only": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "classroom_brief",
        "description": "Get the full classroom brief (blackboard facts, active cross-agent tasks, and recent handoffs) when joining or resuming.",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "default": 12}},
        },
    },
    {
        "name": "get_profile",
        "description": "Return the stable opaque profile for the authenticated Octopus agent identity.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "_meta": {"openai/profile": True},
    },
]

# OAuth scope + MCP annotation policy for every tool. Legacy local agent-key
# authentication is not scope-limited; OAuth tokens are. A missing entry is a
# programming error and tools/call fails closed for OAuth callers.
