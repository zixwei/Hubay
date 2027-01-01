"""#yrqyzz Stage 1 (Hub side) tests. Modeled on
tests/test_s1c08_realtime_events.py's fresh_db/hash_key_map fixture
pattern. Covers the stream auth matrix (A1-A5), outbox rows for all 10
wired hooks (A6-A9's server-side half: task.message / task.status.changed /
task.a2a_push_received / agent.status.changed from part 1, plus
task.created / task.relayed / approval.requested / approval.decided /
artifact.completed / task.webhook_received from the follow-up patch),
duplicate-delivery no-op (A10), and the tasks-filter 400 (legacy issue 4).
A11-A14 (reconnect, long outage, replay overflow, backpressure under a
live Hub) are NOT exercised against a running Hub process by this file --
see "cannot self-verify" list in the patch notes; the backpressure *logic*
(queue-full disconnect) is still unit-tested directly against
app.events.Registry/_publish_to_subscribers without a network socket.
"""
import json

import pytest
from fastapi.testclient import TestClient

from app import config
from app import storage as db
from app.identity.keyhash import hash_key, hash_key_map
from app.main import app

import os

# --- Split parts (move-only, 2027-01-01, wuse) ---------------------
# Implementation lives in yrqyzz_events_stream_test_part*.py beside this facade and
# is exec'd into this namespace in order: shared globals, private
# access and monkeypatching unchanged, import surface unchanged.
_PART_FILES = (
    "yrqyzz_events_stream_test_part1.py",
    "yrqyzz_events_stream_test_part2.py",
    "yrqyzz_events_stream_test_part3.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
