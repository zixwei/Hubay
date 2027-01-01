"""Runway/Midjourney strong-form + explicit-binding scan guard.

move-only 拆分自 test_runway_midjourney_connector.py 原 548-2481 行,
逐字搬移; 仅新增文件头 import。
"""
import base64
import functools
import html
import math
import os
import re
import unicodedata
from pathlib import Path
from urllib.parse import unquote, urlparse

from runway_midjourney_doc import (
    OFFICIAL_MCP_URL,
    _MU_CHARS,
    _decode_escapes,
    _normalize,
    _strict_json,
)


# --- Split parts (move-only, 2027-01-01) ---------------------------
# The scan engine lives in runway_midjourney_scan_*.py part files
# beside this facade and is exec'd into this namespace in order
# (same pattern as test_agent_connect.py): shared globals, caches
# and the import surface are unchanged. Part files carry no test_
# prefix, so pytest never collects them standalone; not importable
# alone.
_PART_FILES = (
    "runway_midjourney_scan_core.py",
    "runway_midjourney_scan_grammar.py",
    "runway_midjourney_scan_encoded.py",
    "runway_midjourney_scan_binding.py",
    "runway_midjourney_scan_views.py",
    "runway_midjourney_scan_schema.py",
    "runway_midjourney_scan_template.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
