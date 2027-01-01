"""Shared memory library: the fleet's one notebook (docs/shared-memory.md).

Three layers, isolation hard-coded here (never left to clients):

  shared     project facts / decided decisions / handoff state / division
             of labour. Whole tenant reads. Writing here must be explicit
             (layer="shared"); nothing lands here by default.
  private    an agent's own memory and the user's private facts. The
             default layer. Only the owner agent reads it; another
             agent's private row is a 404, never a 403, so ids do not
             leak. The tenant key (the user in the app) manages all
             layers -- it is the user's own notebook.
  ephemeral  one task's working context (task_id set). Archived or
             destroyed when the task ends, so it never pollutes the
             long-term layers.

Anti-pollution: every write is signed (author kind + agent id) with a
source and a verified_at time; *every* agent write that touches the
shared layer (create, edit, layer move in or out, rollback, import,
deleting a confirmed shared entry)
lands as status="pending" in the confirmation queue and stays
invisible to other agents until the tenant confirms it; rejecting a
pending edit restores the pre-submit state instead of losing the
confirmed version, and rejecting a pending create marks it
status="rejected". The tenant's own writes are effective at once;
private/ephemeral agent writes never enter the queue. Every submit,
confirm, reject, delete and undo is journaled in memory_write_ops
(before/after snapshots, never exposed through the API), so an
effective write can be undone in strict chain order -- undoing a
create removes it, undoing an edit restores the pre-edit state,
undoing a delete resurrects the row with its revisions -- and the
journal (plus the hash-chained audit log in main) keeps the trace
after the undo. Every update also snapshots the prior version into
memory_revisions, and rollback restores it as a new version.
Anti-staleness: valid_until is optional; an expired row is marked
expired=true and sorted last (down-weighted), never silently deleted.
Privacy: secrets never enter the memory library -- content matching
obvious credential shapes is refused with a pointer to the secret
vault (app/secret_vault.py).
"""
import base64
import json
import re
import sqlite3
import uuid
from datetime import datetime, timezone

from app import storage

import os

# --- Split parts (move-only, 2027-01-01, wuse) ---------------------
# Implementation lives in memory_store_part*.py beside this facade and
# is exec'd into this namespace in order: shared globals, private
# access and monkeypatching unchanged, import surface unchanged.
_PART_FILES = (
    "memory_store_part1.py",
    "memory_store_part2.py",
    "memory_store_part3.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
