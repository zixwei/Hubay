"""Group chat v0.1 (docs/group-chat-spec-v0.1.md) -- Hub-side acceptance.

One test (or a small group) per bullet of spec §7 "Hub", plus the schema
migration (the four tables appear on an existing database):

- create: 0 members / unknown / non-Active / other-tenant / console -> 400
  with nothing written; a valid create -> 200 + exactly one group.created
  in the same transaction; same key -> same chat_id, stored=false, no
  second event;
- credentials: a member agent key may create/list/get/post/timeline
  (never dispatched to itself, @ reaches only the mentioned member), a
  non-member agent gets 404, management routes stay tenant-only (403);
  another tenant's chat_id is 404;
- rename / pin / unpin persist and emit one group.updated each; a repeated
  pin emits nothing; a second client sees the change at once;
- removing the last member 409 (members unchanged); a 9th member 409; a
  repeated add is a no-op;
- 3 members, 1 message -> 3 tasks with group_id = chat_id and a body with
  the text and the group context; a same-key retry changes no task /
  message / event count; an interrupted send completes on a same-key
  retry without duplicates;
- a member with a working group task gets the new message appended as
  task.body, no new task;
- mentions deliver only to the mentioned members; @ a non-member 400;
- over budget 403 budget_exceeded: 0 tasks, 0 group messages, 0 metering;
- a Suspended member is skipped with a reason, the rest are delivered;
  nobody deliverable 409 with nothing written;
- member replies appear on the timeline with the right attribution;
  another agent's message on a group task, and the console body copies,
  do not; a reply never creates a task (agents never trigger each other);
- handoff: source not completed 400; target not a member 400; a valid
  handoff has group_id = chat_id, relayed_from_task_id and a body listing
  the source's COMPLETED artifacts; same key idempotent; over budget 403;
- Files lists only COMPLETED artifacts of mapped tasks; tasks pushed into
  the chat's group_id through /tasks/batch appear neither on the timeline
  nor in Files;
- delete: soft (GET 404, gone from the list; tasks / messages / artifacts /
  audit stay); cancel_open_tasks=true cancels open group tasks, false
  leaves them; exactly one group.deleted;
- every write is audited and GET /audit/verify is ok;
- existing routes / fields / event payloads unchanged (/relay still writes
  group_id=None).

Run:  python -m pytest tests/test_group_chat.py -q
"""
import base64
import hashlib
import json
import os
import sys


# --- Split parts (move-only, 2027-01-01, wuse) ---------------------
# Implementation lives in group_chat_test_part*.py beside this facade and
# is exec'd into this namespace in order: shared globals, private
# access and monkeypatching unchanged, import surface unchanged.
_PART_FILES = (
    "group_chat_test_part1.py",
    "group_chat_test_part2.py",
    "group_chat_test_part3.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
