"""ChatGPT/Codex official adaptation: plugin, OAuth MCP, Codex runner.

These tests use fake OAuth clients and a fake Codex backend. They do not
prove a real ChatGPT/Codex account login; that remains UNKNOWN until the
owner verifies it on a real account/device.
"""
import base64
import hashlib
import json
import os
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse


# --- Split parts (move-only, 2027-01-01, wuse) ---------------------
# Implementation lives in chatgpt_codex_official_adapter_test_part*.py beside this facade and
# is exec'd into this namespace in order: shared globals, private
# access and monkeypatching unchanged, import surface unchanged.
_PART_FILES = (
    "chatgpt_codex_official_adapter_test_part1.py",
    "chatgpt_codex_official_adapter_test_part2.py",
    "chatgpt_codex_official_adapter_test_part3.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
