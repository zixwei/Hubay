"""Native Remote MCP (Streamable HTTP JSON-RPC 2.0) endpoint for Octopus Hub.

ChatGPT and Codex connect here as MCP clients during a user session. They
are not generic Octopus members and do not poll an inbox to discover work.

Auth has two deliberately separate paths:

- ChatGPT/Codex plugin OAuth: `Authorization: Bearer <oct_at_...>` issued by
  app.oauth_mcp, bound to one tenant/agent/resource and enforced scopes.
- Local/self-hosted clients such as Codex config.toml: an existing Octopus
  agent key via `Authorization: Bearer <agent-key>` or `X-API-Key`, checked
  by identity.require_api_key. This legacy/local path is not presented as
  ChatGPT product authentication.
"""
from datetime import datetime, timezone
import json
import uuid

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from app import api_adapter as adapter_service
from app import blackboard as blackboard_service
from app import approvals as approvals_service
from app import group_chats as group_chat_service
from app import mcp_policy
from app import oauth_mcp
from app import policy_gate
from app import runners as runner_service
from app import storage as db
from app import wake_notify
from app.identity import require_api_key
from app.messaging import loads_stored_json
from app.messaging.bus import bus
from app import orchestration as orchestrator
from app import registry
from app import remote_mcp_fleet

import os

# --- Split parts (move-only, 2027-01-01, wuse) ---------------------
# Implementation lives in remote_mcp_part*.py beside this facade and
# is exec'd into this namespace in order (group_chats pattern):
# shared globals, private-name access and monkeypatching unchanged,
# import surface unchanged. Packaging copies fleet-kit/app
# recursively, parts ship beside facade.
_PART_FILES = (
    "remote_mcp_part1.py",
    "remote_mcp_part2.py",
    "remote_mcp_part3.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
