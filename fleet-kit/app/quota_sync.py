"""External account quota sync + smart account switching.

Idea borrowed (not code) from multi-agent account managers: keep a
fresh remaining-quota snapshot per agent account and, all else equal,
prefer the account with the most quota left. Octopus only *syncs*
snapshots that the tenant obtained through an official or otherwise
authorized interface (official API, official dashboard export, an
authorized connector, or a manually verified reading). This module
never calls a provider, never reverse-engineers a private interface,
and never stores credentials.

Screening criterion (design v2.6.1 + split stop-loss
2026-12-20, PR #303): account_ref is a format allowlist -- a
lowercase slug (1-32 chars) or a canonical lowercase UUID --
plus a closed reserved-prefix refusal (sk-/rk- with total
length >= 24). provider/unit are a positive charset allowlist
(ASCII letters/digits/space/./_/-//(), provider <= 64 chars,
unit <= 32, empty legal), which structurally excludes every
operator and leet glyph, so the trailing-glyph / copula-value
/ padding / mixed-reading binding families are unreachable on
the write path and redacted on read; the binding layer below
is retained as defense in depth, with its remaining
mixed-reading escapes pinned by strict-xfail tests until the
follow-up completes per-glyph dual-reading alignment.
provider/unit also refuse strong
credential shapes (known vendor forms, PEM/JWT, URL-embedded
passwords, high-entropy opaque tokens, base64 decoding to such
material) or a credential subject bound to a value: explicit
assignment/copula binding refuses any non-empty token, while
adjacency/identifier-segment binding refuses only a structural
value shape (ASCII digit, symbol segment, alphanumeric mix, or
strong shape); a pure-letter token (any case, CJK/Cyrillic/
fullwidth included) is descriptive and passes adjacency. The
whole row is scanned only for credential-shaped keys, nesting
depth, and numeric bounds (key length, key count, serialized
bytes); extra-field values are not scanned, stored, echoed, or
logged -- persistence and responses use the five-field text
projection only. Known residuals: a 32-hex or pure-slug
account_ref is indistinguishable from an identifier/weak
password and passes; only the closed sk-/rk- long-prefix set is
refused. Screening matches on a normalized form (NFKD, format/
combining characters stripped, Cyrillic/Greek confusables and
leet spellings folded, bounded percent/entity/escape decoding
to a fixed point -- every decoding step strictly shrinks the
string, so it terminates; a single screened string is at most
128 chars, a constant bound, so row screening is linear), so
obfuscated spellings of a shape/binding do not slip past, while
author/monkey/keyboard/Auth0/tokenizer shapes still pass. A
non-conforming stored value found on read (direct-DB row) is
degraded and redacted, never echoed, never a 500.

Freshness rules (unknown stays unknown, never guessed):
- A snapshot older than the TTL (env OCTOPUS_QUOTA_TTL_HOURS, default
  24h, clamped to 1..720h) is stale: shown with its age, excluded
  from scoring/picking.
- A snapshot observed before its reset_at, read after that reset, is
  stale for the same reason: the quota reset, the new remainder is
  unknown until the next sync.
- No snapshot at all -> status "unknown", no bonus, no penalty.
- A fresh snapshot at zero -> "exhausted": the agent is moved out of
  the recommendation list into blocked_by_quota (smart switch away),
  still visible to the coordinator, who approves every dispatch.
- A stored row whose values fail validation on read (ratio not a
  finite number in [0, 1], bad amounts, unparseable timestamps) is
  fail-closed: status "unknown" with degraded=true and an error
  reason, never fresh/pickable/bonus-bearing, and never a 500.

Timestamp rules:
- observed_at/reset_at are ISO timestamps; an explicit offset is
  recommended. A naive or date-only timestamp is interpreted as UTC
  (documented, for compatibility with dashboard exports).
- An older observed_at never overwrites a newer snapshot, including
  under concurrent syncs (conditional upsert inside BEGIN IMMEDIATE).
  Equal observed_at: the later sync wins (last writer wins), so a
  corrected reading at the same instant can replace the first one.

Audit note: only the latest snapshot per account is retained, with
its source/observed_at/synced_at; there is no actor/history/
rejection log yet (recorded limitation, see PR #303 review M6).
"""
import base64
import binascii
import html
import json
import math
import os
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from urllib.parse import unquote

from app import storage as db


# --- Split parts (move-only, 2026-12-31) ---------------------------
# The implementation lives in quota_sync_*.py part files beside
# this facade and is exec'd into this namespace in order, exactly
# like Dart part files (same pattern as agent_connect.py): shared
# globals (_GUIDED_VOCAB_INDEX), lru_cache identity, private-name
# access and monkeypatching of quota_sync.best_by_agent are all
# unchanged, and the import surface `from app import quota_sync`
# is unchanged. Packaging: build_hub_payload.ps1 copies fleet-kit/
# app recursively and keeps .py files, so the parts ship beside
# the facade. Part files are not importable alone.
_PART_FILES = (
    "quota_sync_limits.py",
    "quota_sync_normalize.py",
    "quota_sync_variants.py",
    "quota_sync_shapes.py",
    "quota_sync_binding.py",
    "quota_sync_value.py",
    "quota_sync_write.py",
    "quota_sync_read.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
