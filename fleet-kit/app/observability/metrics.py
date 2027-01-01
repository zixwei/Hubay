"""#yahj8m observability phase 1: metrics registry, health probes,
alert dedup, structured-log sanitize (wuse PASS conditions).

- Dual format: Prometheus text + JSON, operator-only endpoint.
- Label whitelist hard rule: route/method/status_class/event_type/
  channel/result/check/severity only, values normalized at the
  registry layer (whitelists + unknown/other buckets + distinct
  caps). tenant/agent/task/trace ids never labels.
- Alert dedup 30-minute window; P0 first alert never swallowed;
  severity escalation bypasses dedup; dedup commits only on sender
  success (failure retry is never deduped away); sender failure
  degrades health.
- External audit anchor is a later card (wuse decision); this module
  only reports in-chain probe state, never pretends anchoring exists.
- Log retention default 14 days rotation (deployment-side config).
  JsonLogFormatter is installed on the hub logger by main.py.
"""
from __future__ import annotations

import contextvars
import json
import logging
import math
import re
import threading
import time
import uuid

import os

# --- Split parts (move-only, 2027-01-01, wuse) ---------------------
# Implementation lives in metrics_part*.py beside this facade and
# is exec'd into this namespace in order: shared globals, private
# access and monkeypatching unchanged, import surface unchanged.
_PART_FILES = (
    "metrics_part1.py",
    "metrics_part2.py",
    "metrics_part3.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
