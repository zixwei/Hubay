"""Bounded SQLite connection pool with backpressure (#tm1ktj).

Root cause this fixes: storage.connect() used to create a brand new
sqlite3 connection on every call, and the ~256 ``with connect() as conn``
call sites never close it (sqlite3's context manager only commits /
rolls back). Under burst load file descriptors accumulated until
sqlite opens started failing (pilot-d: fd 242->984 in 5s, HTTP 500
storm). This module keeps a small process-level pool per database
path; ``with`` exit / ``close()`` returns the connection to the pool
instead of leaking it.

Design (red-teamed 2026-12-16, see card #tm1ktj):
- Pool size 8, borrow wait 2s, bounded FIFO wait queue (16),
  busy_timeout 5s: total wait budget stays in single-digit seconds
  instead of the old unbounded fd growth / 30s lock waits.
- PoolExhausted is raised only at borrow time, before the borrower
  wrote anything, so the HTTP layer can map it to a retryable 503.
  Commit/rollback failures destroy the connection and propagate as
  errors (uncertain state is never silently retried).
- Nested borrows in one execution context (contextvars, not
  thread-local, so async tasks sharing a thread do not mix stacks)
  share the outer connection under SAVEPOINT semantics (inner
  rollback undoes only inner writes; see _ReentrantHandle) instead
  of taking a second slot; depth is capped (default 4).
- Returned wrappers are invalidated: using a connection or cursor
  after return raises PoolConnectionReturned instead of silently
  operating on a connection another borrower now owns.
- Rollback switch AI_FLEET_DB_POOL_ENABLED=0: every call creates a
  fresh connection but still really closes it on exit/close, so
  rolling back pooling does not reintroduce the fd leak. All pool
  parameters are snapshotted at process start; changing them needs
  a restart (no hot switching, no half-open pools).

Deployment constraint: the pool is per process. Total connections =
pool size x worker count; Hub runs a single worker by default. With
multiple workers, lower AI_FLEET_DB_POOL_SIZE so the total stays
<= ~16 (WAL allows one writer at a time anyway).
"""
import contextvars
import logging
import os
import random
import sqlite3
import threading
import time
import weakref
from collections import OrderedDict, deque
from pathlib import Path


# --- Split parts (move-only, 2027-01-01, wuse) ---------------------
# Implementation lives in pool_part*.py beside this facade and
# is exec'd into this namespace in order: shared globals, private
# access and monkeypatching unchanged, import surface unchanged.
_PART_FILES = (
    "pool_part1.py",
    "pool_part2.py",
    "pool_part3.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
