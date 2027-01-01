from __future__ import annotations
import re
import os
import threading
import unicodedata
from dataclasses import fields as dc_fields, replace as dc_replace
from datetime import datetime, timezone, timedelta
from typing import Callable, Optional

from .constants import (LEASE_DEFAULT, LEASE_MAX, HEARTBEAT_MAX_GAP, WORK_SESSION_LEASE,
                        BREAKER_SAME_METHOD,
                        BREAKER_TASK_ATTEMPTS, SNAPSHOT_MAX_LINES, QUESTION_DEFAULT_AFTER,
                        QUESTION_EXPIRES_AFTER, HANDOFF_REMIND_AFTER, HANDOFF_CHECK_AFTER,
                        HANDOFF_REASSIGN_AFTER, TASK_CATEGORIES, PAYMENT_KEYWORDS,
                        R01_KEYWORDS, LEAD_ROLE, OWNER_ROLE, USER_ROLE,
                        OWNER_TASK_PROGRESS)
from .models import (AgentStatus, TaskStatus, TASK_STATUS_LABELS, TASK_TRANSITIONS,
                     AttemptStatus, ActionKind, CardStatus,
                     Attempt, Snapshot, Event, Task, Heartbeat, Question, ActionCard, Instruction, Conclusion,
                     clean_surrogates)


class FleetError(Exception):
    pass


# Blank-rendering glyphs whose Unicode category looks like content
# (Lo/So): hangul fillers and braille blank render as empty space.
# U+FFFD/U+FFFC included (F5r): a lone surrogate sanitizes to U+FFFD,
# and a field made only of replacement/object-replacement chars is
# content-free, so poisoned six fields stay gate-closed.
_BLANK_GLYPHS = frozenset("\u115f\u1160\u2800\u3164\uffa0\ufffd\ufffc")
# Categories that never carry content on their own: control, format,
# surrogate, private-use, unassigned, and combining marks (Mn/Mc/Me)
# with no base character. Punctuation, symbols and emoji still count.
_NON_CONTENT_CATS = frozenset(
    ("Cc", "Cf", "Cs", "Co", "Cn", "Mn", "Mc", "Me"))


def _visible(s) -> bool:
    """S-F4/F4r: text is visible only with at least one genuinely
    content-bearing character. Whitespace, format chars (U+200B ZWSP),
    control chars, blank glyphs, standalone combining marks and
    unassigned/private-use code points are all blank; a six-field card
    made only of those must not pass the completeness gate."""
    return isinstance(s, str) and any(
        not ch.isspace() and ch not in _BLANK_GLYPHS
        and unicodedata.category(ch) not in _NON_CONTENT_CATS
        for ch in s)


# Public alias: the commander validator (fleet-kit/app/review_flow.py)
# shares this exact blank predicate so blank-glyph-only text is refused
# at both entry points, not only when the card lands on the board.
visible_text = _visible

# Board stores instruction.source verbatim (no canonicalization layer
# here), so the stored form must already be canonical: lowercase ASCII
# alphanumeric segments joined by single - _ : separators (agent ids
# and the agent:<id> namespace keep working). Any variant spelling of
# user/owner (case, fullwidth, zero-width, dot/space separators,
# percent/base64/entity/escape encodings, confusables) contains a
# character outside this set, and separator-joined spellings
# (u_s_e_r) fold back to user/owner; both are refused, never stored
# as a visual impersonation of the owner.
_CANONICAL_SOURCE_RE = re.compile(r"[a-z0-9]+(?:[-_:][a-z0-9]+)*\Z")


def _canonical_source(source) -> bool:
    if not isinstance(source, str) \
            or not _CANONICAL_SOURCE_RE.fullmatch(source):
        return False
    folded = re.sub(r"[-_:]", "", source)
    return source in (USER_ROLE, OWNER_ROLE) \
        or folded not in (USER_ROLE, OWNER_ROLE)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def parse_attempt(attempt_id: str):
    attempt_id = clean_surrogates(attempt_id)
    task_id, _, k = attempt_id.partition("#")
    if not k.isdigit():
        raise FleetError(f"bad attempt id {attempt_id!r}, expected T-NNN#k")
    return task_id, int(k)



# --- Split parts (move-only, 2027-01-01) ---------------------------
# Board methods live in board_*.py part files beside this facade,
# grouped by domain as mixin classes, exec'd into this namespace
# in order (same pattern as secret_vault.py / quota_sync.py):
# shared globals, private-name access and monkeypatching of
# board.* / Board.* are unchanged, and the import surface
# `from octopus.fleet.board import Board, ...` is unchanged.
# Packaging: build_hub_payload.ps1 copies octopus/ recursively
# and keeps .py files, so the parts ship beside the facade.
# Part files are not importable alone.
_PART_FILES = (
    "board_core.py",
    "board_validate.py",
    "board_tasks.py",
    "board_claim.py",
    "board_review.py",
    "board_lifecycle.py",
    "board_questions.py",
    "board_render.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh


class Board(_BoardCoreMixin, _BoardValidateMixin, _BoardTasksMixin,
            _BoardClaimMixin, _BoardReviewMixin, _BoardLifecycleMixin,
            _BoardQuestionsMixin):
    """Single source of truth for the five P0 capabilities. All mutations take one
    lock; a persistent backend should use Task.version as compare-and-swap so that
    'two claim at once' resolves to the earliest writer."""
