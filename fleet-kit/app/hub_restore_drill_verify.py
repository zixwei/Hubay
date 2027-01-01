#!/usr/bin/env python3
"""Pure-logic verdicts for the #yt6e0n isolated Hub restore drill.

No I/O, no network, no production access. Callers collect evidence
(counts, hashes, timestamps, scan results) and pass plain dicts/lists in;
this module only judges. Evidence must never contain secret values,
passwords or private keys (R-03) -- see find_forbidden_keys().

Verdict shape everywhere:
  {"status": "PASS"|"FAIL"|"UNKNOWN",
   "checks": [{"name": str, "status": ..., "detail": str}, ...],
   "evidence": {...counts/hashes/timestamps only...}}
Overall PASS requires every check PASS; any FAIL fails the whole drill.
"""
from __future__ import annotations

import posixpath
import random
import re
from datetime import datetime, timezone

import os

# --- Split parts (move-only, 2027-01-01, wuse) ---------------------
# Implementation lives in hub_restore_drill_verify_part*.py beside this facade and
# is exec'd into this namespace in order: shared globals, private
# access and monkeypatching unchanged, import surface unchanged.
_PART_FILES = (
    "hub_restore_drill_verify_part1.py",
    "hub_restore_drill_verify_part2.py",
    "hub_restore_drill_verify_part3.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
