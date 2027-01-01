"""Secret vault: owner-managed secrets, per-agent grants (docs/secret-vault.md).

The owner (tenant key) writes a secret once; only agents the owner
explicitly granted may read it back, with their own agent credential.
The tenant key itself can never read a sensitive value back --
management endpoints return names, timestamps and grants, and the
detail endpoint additionally echoes only allowlisted non-sensitive
fields of a structured (JSON object) value (host, username, port,
...), never a password/token/unknown field (#r9bsit). Updating a
structured value with keep_sensitive_fields carries the stored
sensitive fields over when the form leaves them blank, so changing
the account does not mean re-typing the password.

Encryption: AES-256-GCM (cryptography library), a fresh 96-bit random
nonce per write, and the tenant id + secret name as additional
authenticated data, so a ciphertext row copied to another tenant or
name does not decrypt. Each tenant encrypts under its own key,
HKDF-SHA256(root key, salt=None,
info=b"hubay-secret-vault:v1:" + tenant_id, length=32), stored
key_id f"{tenant_id}:v1" (key-per-tenant design, muse定版
2026-12-29). Rows written before that carry the old key_id (a
truncated SHA-256 fingerprint of the root key) and dual-read under
the raw root/old keys; every new write uses the tenant key, and
rotate/reencrypt_old_kids re-encrypts old rows until the old-kid
full-table scan counts 0. Plaintext never reaches the database, the
audit log, or any log line; error details are fixed codes that
never echo input.

Master key (32 bytes, base64url), first match wins:
  1. AI_FLEET_SECRET_MASTER_KEY (environment; the deployment owns it)
  2. AI_FLEET_SECRET_MASTER_KEY_FILE (path to a key file)
  3. keys/secret-master.key under the Hub database directory -- a
     directory separate from the database file itself, generated on
     first use with 0600 permissions. A legacy secret-master.key
     sitting next to the database (pre-separation installs) is still
     read so existing secrets are not orphaned; new keys are never
     generated there. If both files exist and hold different keys
     the vault fails closed (never silently picks one and orphans
     the other's rows); identical copies are fine. Operators
     should move it to an env-specified independent directory
     (option 2).
An existing but unreadable/invalid key file fails closed: it is never
regenerated over, because that would orphan every stored secret.
AI_FLEET_SECRET_MASTER_KEYS_OLD (comma-separated, decrypt-only) holds
previous master keys during rotation; POST /secrets/rotate re-encrypts
every row under the current key and reports the tenant's old-kid
count before/after. Hub startup runs the full-table old-kid
migration (reencrypt_old_kids) and logs before/after counts plus
any failed tenant/name, so the scan=0 acceptance is reachable in
production, not only from tests. See docs/secret-vault.md for the
threat model and the rotation procedure.

Audit: every create/update/delete/grant change/rotation and every
successful agent read records who, when and which secret NAME via the
hash-chained audit log. Values are never audited. A refused read is a
403, which the denial audit in app.main records the same way.

Connector tombstone pair (#342): connector.<cid>.<aid> credentials
have two server-managed sibling records. connector-tombstone.<cid>.
<aid> exists iff a disconnect tombstone is present (old clients read
presence as the tombstone, version = updated_at); connector-cleared.
<cid>.<aid> is the clearedStamp waterline record whose existence
means the pair is known (both absent = unknown, fail closed). This
write layer enforces the pair invariants for every client version:
tombstone stamps are server-assigned and strictly above the pair's
effective stamp, clearing a tombstone folds its stamp into the
waterline in the same storage transaction that deletes the tombstone
row, the waterline never decreases / returns to null / regresses
real -> migrationFence, and the waterline row cannot be deleted.
A one-time per-tenant backfill (lazy, on first connector-related
access) fences pre-existing credentials that have no waterline
record. See server_notes.md / storage_patch.md in the #342 draft.

Expiry: the owner may enter a validity in days when saving a secret;
the Hub stores expires_at = write time + validity and counts down
from there. Three reminders fire before expiry -- 7, 3 and 1 day(s)
ahead, each at most once per expiry (persisted flags, claimed
atomically when the owner client fetches them). An expired secret is
refused to agents with the same 403 as an ungranted one; the owner
still sees it listed as expired and can renew it only by setting a
new validity (PUT expiry, or saving with validity_days). Omitting
the validity on a later write keeps the running timer -- including
an already-expired one, so a value-only update does not recover it;
sending null clears it (never expires).
"""
import base64
import binascii
import hashlib
import hmac
import json
import logging
import math
import os
import re
import secrets as _secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app import config
from app import storage as db
from app.hub_upgrade_integration import check_tenant_access
from app.messaging import now_iso

# --- Split parts (move-only, 2026-12-31) ---------------------------
# The implementation lives in secret_vault_*.py part files beside
# this facade and is exec'd into this namespace in order, exactly
# like Dart part files (same pattern as quota_sync.py): shared
# globals, sentinel identity (VALIDITY_KEEP / METADATA_KEEP),
# private-name access and monkeypatching of secret_vault.* are all
# unchanged, and the import surface `from app import secret_vault`
# is unchanged. Packaging: build_hub_payload.ps1 copies fleet-kit/
# app recursively and keeps .py files, so the parts ship beside
# the facade. Part files are not importable alone.
_PART_FILES = (
    "secret_vault_core.py",
    "secret_vault_metadata.py",
    "secret_vault_connector.py",
    "secret_vault_pair_write.py",
    "secret_vault_crud.py",
    "secret_vault_access.py",
    "secret_vault_audit.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
