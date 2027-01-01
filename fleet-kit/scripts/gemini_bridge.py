#!/usr/bin/env python3
"""24/7 Hubay <-> Gemini resident bridge (pure Python stdlib).

The bridge supervises ``agent_connect.py watch --loop`` without ``--ack``.
A delivery is ACKed only after a terminal outcome: a posted reply, a
self-message skip, a posted fallback notice, or a persisted dead-letter
record. Reply retries use a stable idempotency key derived from the
delivery ID, so an ambiguous timeout or a restart cannot create a second
Hubay reply for the same delivery.

Watch lines are delivery records, not messages. They do not carry a
trustworthy sender or reply state on the wire. For ``kind=message`` the
bridge binds history to the exact ``ref_id`` message. For other kinds it
uses the delivery ``created_at`` as an upper bound, excluding concurrent
messages that arrived after the triggering delivery.

Prompt and reply bodies travel on stdin, never in process argv. The CLI
and Antigravity CLI backends also run in Plan Mode from an empty dedicated
working directory unless the operator explicitly supplies another directory.
Antigravity CLI is the Google AI Pro/Ultra successor surface for Gemini;
its stream-json input keeps the full prompt off argv.
"""
from __future__ import annotations

import argparse
from collections import deque
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Sequence


# --- Split parts (move-only, 2027-01-01, wuse) ---------------------
# Implementation lives in gemini_bridge_part*.py beside this facade and
# is exec'd into this namespace in order: shared globals, private
# access and monkeypatching unchanged, import surface unchanged.
_PART_FILES = (
    "gemini_bridge_part1.py",
    "gemini_bridge_part2.py",
    "gemini_bridge_part3.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
