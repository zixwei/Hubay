"""Group chat v0.1 (docs/group-chat-spec-v0.1.md).

A group chat is a conversation container the tenant owner fills with
members (existing, Active agents of the same tenant). It is not a task and
not an agent: the chat has no main chat of its own (spec §6), and every
reply or handoff inside it is an ordinary single-agent task whose main chat
is the member that took it (whitepaper §1 unchanged).

Hub model (spec §3.2): one group message is fanned out, per recipient
member, into an ordinary task through the existing primitives -- never a
"multi-agent task", and POST /tasks and the tasks table are unchanged:

- dispatch: orchestration.create_task with group_id = chat_id, a dispatch
  key derived from (chat_id, client key, agent_id) and the rendered group
  context as the task body (§3.3); a member that already has an open
  (submitted/working) task in this chat gets the message appended to that
  task as task.body instead (same rule as the single-chat pane);
- budget: budgets.check_allowed_or_raise for every deliverable member
  BEFORE anything is written (403 budget_exceeded, nothing stored);
- push: every group write lands its group.* outbox row in the same SQLite
  transaction (storage.insert_hub_event), envelope from build_envelope with
  sender/recipient "console" and task_id = chat_id (the agent.status.changed
  precedent of a non-task id in hub_events.task_id);
- audit: one entry per write route; dispatched tasks keep the existing
  task.create audit.

The chat timeline and Files rely ONLY on the group_chat_tasks mapping
table, never on tasks.group_id: anyone can create tasks with an arbitrary
group_id through /tasks/batch, and those must not leak into a chat.

Member access (agent keys): a member agent may create a chat (it joins
automatically), list/read the chats it belongs to, read their timelines
and post group messages; a non-member agent gets the same 404 as an
unknown chat, so existence is never leaked. Rename/pin/members/delete/
handoff/files stay tenant-key only (enforced in app/main.py). An
agent-sent message records sender_agent_id, never dispatches to the
sender itself (mentions of the sender are dropped too), and otherwise
fans out exactly like an owner's: @ one member reaches only that member,
no @ reaches every other member. A member reply on its own task still
creates nothing.
Long-term memory is not shared (principle 3): the only shared thing is the
group context rendered into a newly dispatched task's body.
"""
import base64
import copy
import functools
import hashlib
import json
import os
import re
import threading
import time
import uuid

from app import artifacts as artifact_service
from app import auto_skill
from app import observability as audit
from app import orchestration
from app import storage as db
from app.mentions import expand_all, has_all_mention, is_all_alias
from app.messaging import build_envelope, clean_surrogates, clean_surrogates_deep
from app.messaging.bus import bus

# Limits (spec §2, [Q定] 3).
NAME_MAX_LENGTH = 64
MEMBERS_MAX = 8
TEXT_MAX_LENGTH = 4000  # same as the workflow goal limit
CONTEXT_MAX_ENTRIES = 20
CONTEXT_MAX_CHARS = 8000
TITLE_TEXT_CHARS = 20
TIMELINE_DEFAULT_LIMIT = 100
TIMELINE_MAX_LIMIT = 500

CHAT_ID_PREFIX = "gc-"
GROUP_MESSAGE_ID_PREFIX = "gm-"
# The client's dispatch identity (start_hub.py seeds it as an agent row and
# puts it on the send-as list); it can never be a group member.
CONSOLE_AGENT_ID = "console"

# NON_ESSENTIAL so budgets.check_allowed_or_raise actually applies: REQUIRED
# work is always allowed by T10 (same choice as workflow steps).
GROUP_TASK_CLASS = "NON_ESSENTIAL"

OPEN_STATUSES = ("submitted", "working")
SYSTEM_ROW_STATUSES = ("failed", "cancelled")

MODE_DISPATCHED = "dispatched"
MODE_APPENDED = "appended"
MODE_SKIPPED = "skipped"


class GroupChatNotFound(LookupError):
    """Unknown, deleted or other-tenant chat: HTTP 404 (existence never leaked)."""


class GroupChatInvalidCursor(ValueError):
    pass


class GroupChatConflict(Exception):
    """A state conflict the caller can see (8-member cap, last member,
    nothing deliverable): HTTP 409, nothing written."""



# --- Split parts (move-only, 2027-01-01) ---------------------------
# The implementation lives in group_chats_*.py part files beside
# this facade and is exec'd into this namespace in order, exactly
# like Dart part files (same pattern as secret_vault.py): shared
# globals (list cache dicts/locks), the db.register_list_view_hook
# registration, private-name access and monkeypatching of
# group_chats.* are all unchanged, and the import surface
# `from app import group_chats` is unchanged. Packaging:
# build_hub_payload.ps1 copies fleet-kit/app recursively and keeps
# .py files, so the parts ship beside the facade. Part files are
# not importable alone.
_PART_FILES = (
    "group_chats_helpers.py",
    "group_chats_ack.py",
    "group_chats_views.py",
    "group_chats_chats.py",
    "group_chats_messages.py",
    "group_chats_timeline.py",
    "group_chats_handoff.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
