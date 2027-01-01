"""Room-level operations for the Octopus Hub (FastAPI + sqlite3).

This module adds four collaborative mechanisms for group-chat rooms. The
ideas are borrowed conceptually (no external code is included):

1. Needs-you unified queue (``needs_you``): a single, priority-sorted
   attention queue that merges pending approvals, undelivered
   deliveries, room finals awaiting acknowledgement, and agents with
   unread inbox traffic into one view, together with a live
   "working now" panel of open tasks.

2. Collaboration-room relay controls (``set_relay_policy``,
   ``check_run_allowed``, ``stop_run``): each room can cap how many
   relay rounds a collaboration run may take, can be stopped with a
   one-click room kill switch (stopping the run and flipping the room
   policy at once), and can seal a ``[FINAL]`` consensus statement
   (idempotent sealing, one-time acknowledgement, Markdown export).

3. Room goal strip + artifacts gallery (``set_goal``/``get_goal``,
   ``room_strip``): a short editable goal banner for the room plus a
   member-state strip (working / queued / blocked / idle) and a gallery
   of completed artifacts produced by the room's mapped tasks.

4. Delivery three-state send semantics
   (``send_state``/``with_send_state``/``resend_delivery``): deliveries
   are surfaced to operators as sending / accepted / failed, and failed
   deliveries can be re-armed with a compare-and-set update so retries
   are never duplicated.

All tables used here (``room_goals``, ``room_finals``,
``room_relay_policies``) are additive and created lazily with
``CREATE TABLE IF NOT EXISTS``; stopping a run also ensures the
``group_collab_runs`` / ``group_collab_steps`` tables exist so a stop on
a fresh room fails cleanly with a 404 instead of crashing.
"""

from app import storage as db
from app import group_chats as gc
from app import artifacts as artifact_service
import sqlite3

from app.messaging import clean_surrogates

import os

# --- Split parts (move-only, 2027-01-01, wuse) ---------------------
# Implementation lives in room_ops_part*.py beside this facade and
# is exec'd into this namespace in order: shared globals, private
# access and monkeypatching unchanged, import surface unchanged.
_PART_FILES = (
    "room_ops_part1.py",
    "room_ops_part2.py",
    "room_ops_part3.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
