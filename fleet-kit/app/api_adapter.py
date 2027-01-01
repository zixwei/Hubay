"""Realtime step 4 (0.1.68): API adapter + identity feeding + web batch.

Identity lives in the Hub, the execution body is swappable
(docs/api-adapter.md). A web GPT/Gemini session has no process the Hub
can wake, and an API call to the same vendor is not that web agent --
it is a fresh instance with none of its memory. So the identity
(memory summary, static capability table, permissions, task context,
shared + own memories) is stored in the Hub, queryable and editable
by the owner, and at execution time the Hub assembles an identity
packet and feeds it to the API instance it starts. The web session
and the API instance are two bodies of one agent.

Response tiers, honest by construction (shown on the Agents page):
  realtime       实时: the agent has its own process; push / long-poll
                 wake it elsewhere. Invoke here is refused, never faked.
  near_realtime  准实时: Hub calls an OpenAI-compatible chat-completions
                 endpoint synchronously with the identity packet as the
                 system prompt. This is an API model member, not the
                 ChatGPT product and not the Codex product runner. The key
                 comes from the secret vault (granted to that agent) or an
                 environment variable named in the config -- never
                 hard-coded, never echoed. Unconfigured means the run
                 fails saying so; the Hub never impersonates the agent.
                 Usage is measured by the Hub and recorded as hub_measured
                 cost; the result lands back in the task ledger. Budget
                 caps stop the call before it spends.
  daily          日询: manual fallback only for a web-only session.
                 Invocations are batched into a digest, claimed once at
                 the daily time or manually, results posted back per run.
                 This is not official ChatGPT/Codex adaptation and must
                 never be labelled as such.
"""
import ipaddress
import json
import math
import os
import re
import socket
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import logging

from app import connector_failover, native_agents, secret_vault, storage
from app.outbound import check_outbound_url
from app.messaging import loads_stored_json
from app.messaging.bus import bus


# --- Split parts (move-only, 2027-01-01, wuse) ---------------------
# Implementation lives in api_adapter_part*.py beside this facade and
# is exec'd into this namespace in order: shared globals, private
# access and monkeypatching unchanged, import surface unchanged.
_PART_FILES = (
    "api_adapter_part1.py",
    "api_adapter_part2.py",
    "api_adapter_part3.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
