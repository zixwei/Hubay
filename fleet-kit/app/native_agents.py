"""Native-agent products: the agent itself, not an API model window.

最高指令 (2026-12-16): Octopus adapts the agent product itself --
the body that carries the user's own sessions and tasks -- with
identity binding, session recovery, task sync and permission audit.
A base_url/key/model chat-completions call is an API model member,
never ChatGPT/Codex/Grok/Grok Bot/Cursor, however it is labelled.
An entry with no handshake evidence is a fake entry: it must read
"待本体握手", never "已连接".

This module is the single registry of those five products. The
official channels themselves live in app.oauth_mcp / app.remote_mcp
(product session calls Octopus tools over MCP with an OAuth token
bound to one Active agent), app.codex_runner (official Codex
SDK/app-server, thread start/resume) and app.vendor_runners (xAI
Responses remote-MCP runner; Cursor Cloud Agents API runner).
"""
import re
import unicodedata
from datetime import datetime, timezone
from functools import lru_cache

from app.unicode_fold import UNICODE_FOLD_MAP

import os

# --- Split parts (move-only, 2027-01-01, wuse) ---------------------
# Implementation lives in native_agents_part*.py beside this facade and
# is exec'd into this namespace in order (group_chats pattern):
# shared globals, private-name access and monkeypatching unchanged,
# import surface unchanged. Packaging copies fleet-kit/app
# recursively, parts ship beside facade.
_PART_FILES = (
    "native_agents_part1.py",
    "native_agents_part2.py",
    "native_agents_part3.py",
    "native_agents_part4.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
