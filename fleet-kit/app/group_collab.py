"""Group-chat collaboration modes + shared context (additive on v0.1).

Four modes, all built from ordinary single-agent tasks (never a
multi-agent task, POST /tasks unchanged):

- ``parallel``  -- every participant is dispatched at once; the run
  closes when all of them are terminal (completed only if all did).
- ``review``    -- executors run in parallel; when all are terminal the
  lead reviewer (never one of the executors, so nobody reviews their
  own work) is dispatched with every executor's outcome and closes
  the run.
- ``relay``     -- A2A chain: only the head is dispatched; each next
  member is dispatched (relayed_from_task_id set) when its predecessor
  completes. A failed/cancelled link fails the run, nothing further
  is dispatched.
- ``commander`` -- assignments are dispatched in parallel; when all
  are terminal the commander (never an assignee) is dispatched with
  every outcome to aggregate and close the run. Every assignment
  must carry a six-field task card + lease bound (review_flow.py);
  the card is created on the fleet board before dispatch, so a
  no-card dispatch is invalid, and a structured high-risk action
  needs R-01 user confirmation bound to its fingerprint.
- ``review_flow`` -- three stages in order: draft -> review ->
  finalize. Finalize is dispatched only after the review task
  completes; a failed/cancelled draft or review fails the run and
  finalize never dispatches (未过评审不得定稿). Reviewer is never
  the drafter and finalizer is never the reviewer.

Progression is reconcile-on-read: GET/advance re-checks step task
states and dispatches whatever became due. No hook into task
completion, so existing routes keep their exact behaviour; every
dispatch is idempotent through a derived client key, so reconciling
twice (or concurrently) never creates a second task for a step.

Shared context: one versioned entry list per chat. ``append``/``clear``
ops carry a client idempotency key (a retry returns the current state
with stored=false and changes nothing) and may carry
``expected_version`` (optimistic lock: a stale writer gets 409 with
the current version instead of silently overwriting). Every accepted
op bumps the version by exactly one and writes a
``group.context.updated`` outbox event in the same transaction.

Access mirrors group chat v0.1: tenant key, or a member agent key;
a non-member agent gets the same 404 as an unknown chat.
"""
import hashlib
import json
import logging
import os
import sqlite3
import threading
import uuid

from app.messaging import clean_surrogates, loads_stored_json
from app import context_fingerprint as fingerprint_service
from app import group_chats as gc
from app import observability as audit
from app import orchestration
from app import review_flow
from app import storage as db

# --- Split parts (move-only, 2026-12-31) ---------------------------
# The implementation lives in group_collab_*.py part files beside
# this facade and is exec'd into this namespace in order, exactly
# like Dart part files (same pattern as secret_vault.py): shared
# globals (e.g. _COMMANDER_CREATE_LOCK), private-name access and
# monkeypatching of group_collab.* are all unchanged, and the
# import surface `from app import group_collab` is unchanged.
# Packaging: build_hub_payload.ps1 copies fleet-kit/app
# recursively and keeps .py files, so the parts ship beside the
# facade. Part files are not importable alone.
_PART_FILES = (
    "group_collab_core.py",
    "group_collab_context.py",
    "group_collab_plan.py",
    "group_collab_commander.py",
    "group_collab_create.py",
    "group_collab_outcomes.py",
    "group_collab_dispatch.py",
    "group_collab_recover.py",
    "group_collab_reconcile.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
