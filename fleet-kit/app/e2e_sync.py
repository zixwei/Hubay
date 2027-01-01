"""End-to-end encrypted sync envelopes (docs/e2e-sync.md).

Idea borrowed at the concept level only (AES-256-GCM payloads that can
travel over a LAN share, a zero-knowledge relay, or WebDAV); this is an
original implementation for Octopus, no third-party code.

Model: a client encrypts a JSON dict payload under a key derived from
the owner's passphrase. Only the envelope below ever leaves the client,
so any relay, file share, or WebDAV server in the middle stores
ciphertext plus non-secret routing metadata and learns nothing about
the payload (zero knowledge). The passphrase and the derived key never
leave the client process.

Envelope (JSON object, version 1):
  v      envelope format version (int)
  ns     sync namespace, e.g. "fleet-memory" (routing metadata)
  id     record id inside the namespace (routing metadata)
  ver    monotonic per-record version counter (conflict resolution)
  ts     ISO-8601 UTC updated_at (conflict tie-break, audit)
  kdf    {name, iter, salt} key-derivation parameters; the salt is not
         secret, carrying it in the envelope lets any of the owner's
         devices derive the same key from the passphrase alone
  nonce  base64url 96-bit random nonce, fresh per encryption
  ct     base64url AES-256-GCM ciphertext including the auth tag

Every metadata field above (v, ns, id, ver, ts, kdf) is bound into the
GCM additional authenticated data. A relay therefore cannot move a
ciphertext to another record, replay it under a higher version, or
downgrade the KDF parameters without decryption failing. Plaintext is
never returned partially: any failure raises a typed SyncError.

The store is untrusted, so every envelope read back is schema-validated
(exact fields/types, size and KDF-iteration caps) before any field is
used for comparison, adoption, or AAD construction, and push()
authenticates (decrypts) the current envelope before adopting its
version or KDF parameters. push() never adopts an iteration count
below the client's own configured floor.

Conflict handling is last-writer-wins on (ver, ts, ct): push() reads
the current remote envelope and writes ver+1, pull_if_newer() only
accepts a remote envelope whose (ver, ts, ct) tuple is strictly
greater than the local one, so equal (ver, ts) divergent writes still
resolve deterministically by ciphertext. Stores that support
compare_and_put (Memory, LocalDir) make push() retry on a concurrent
write instead of silently losing one; other stores (WebDAV) get a
bounded verify-and-retry, which narrows but cannot fully close the
race window -- see docs/e2e-sync.md for the exact guarantee.
"""
import base64
import contextlib
import binascii
import hashlib
import json
import math
import os
import re
import secrets
import stat
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional, Protocol
from urllib.parse import urlparse

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


# --- Split parts (move-only, 2027-01-01, wuse) ---------------------
# Implementation lives in e2e_sync_part*.py beside this facade and
# is exec'd into this namespace in order: shared globals, private
# access and monkeypatching unchanged, import surface unchanged.
_PART_FILES = (
    "e2e_sync_part1.py",
    "e2e_sync_part2.py",
    "e2e_sync_part3.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
