"""Cue webhook receiver contract (#slhdcp): the six PASS items, offline.

单任务隔离载荷 / 回复幂等 / ACK重试幂等 / 重启重放0动作 /
状态文件0600 / 离线验证32测试, plus 74 adversarial regression cases
for the wuse FAIL B1-B6 probes (malformed shapes fail closed, poison
state, two live instances, reentrant send, deep-nesting/timestamp
crash class), plus 52 cases for #toesi1 (poisoned state swapped in
after construction: 39 poison shapes x handle/ack/reply_once all
return bad_state with zero side effects, directory/FIFO/lock-path
swaps, mid-send poison, system-exported state round-trip), plus
12 cases for #326 wuse FAIL B1-B4 (delete/open-OSError races,
FIFO/directory swap at open, symlink chmod target, reply result
depth 61-64 boundary, MemoryError reload).
170 cases, no network.

Live wrong-signature rejection was verified separately 2026-12-17 ET
(#tyu0v0, evidence #o29muo, muse PASS: offline test-fixture probe
against the production webhook REJECTED `bad_signature` before any
Hub API/task/ACK, replay window +/-300s). This file stays offline
only and does not re-probe production.
"""
import hashlib
import hmac
import json
import os
import stat

import pytest

from app.wake_receiver import WakeReceiver


# --- Split parts (move-only, 2027-01-01, wuse) ---------------------
# Implementation lives in cue_webhook_receiver_test_part*.py beside this facade and
# is exec'd into this namespace in order: shared globals, private
# access and monkeypatching unchanged, import surface unchanged.
_PART_FILES = (
    "cue_webhook_receiver_test_part1.py",
    "cue_webhook_receiver_test_part2.py",
    "cue_webhook_receiver_test_part3.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
