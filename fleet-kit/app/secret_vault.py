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

logger = logging.getLogger("agent_fleet_hub.secret_vault")

MASTER_KEY_ENV = "AI_FLEET_SECRET_MASTER_KEY"
MASTER_KEY_FILE_ENV = "AI_FLEET_SECRET_MASTER_KEY_FILE"
OLD_MASTER_KEYS_ENV = "AI_FLEET_SECRET_MASTER_KEYS_OLD"
MASTER_KEY_FILENAME = "secret-master.key"
# Root key default lives in its own directory, never the DB directory.
MASTER_KEY_DIRNAME = "keys"
# Per-tenant key derivation (muse定版 2026-12-29): HKDF-SHA256,
# ikm=root key bytes, salt=None, info prefix + tenant_id, length=32;
# new kid f"{tenant_id}:v{ver}", ver from 1.
TENANT_KEY_VERSION = 1
TENANT_KEY_INFO_PREFIX = b"hubay-secret-vault:v1:"

NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
VALUE_MAX_BYTES = 64 * 1024

# Owner-entered validity, in whole days. The cap keeps a typo (an
# extra zero, a millisecond value pasted in) from silently meaning
# "effectively forever" while the owner believes a timer is running.
VALIDITY_DAYS_MAX = 3650
# The three pre-expiry reminders, widest first: days before expires_at.
REMINDER_THRESHOLDS_DAYS = (7, 3, 1)
# put_secret sentinel: validity not mentioned -> keep the running
# timer. Distinct from None, which clears expiry (never expires).
VALIDITY_KEEP = object()

# Hub-internal secrets: written by the owner in the app, read only by
# Hub code itself (get_for_hub), never grantable to / readable by an
# agent. The wake-email SMTP account lives here as one JSON value --
# not in .env, not in any external vault.
WAKE_SMTP_SECRET_NAME = "octopus-wake-smtp"
# Firebase service-account JSON for FCM push (card D,
# app/fcm_sender.py): same Hub-only caliber -- owner-written in the
# app, read only by Hub code at send time, never grantable.
FCM_SERVICE_ACCOUNT_SECRET_NAME = "hubay-fcm-service-account"
# Quota-adapter pilot credentials (app/quota_adapters.py): same
# Hub-only caliber -- owner-written, read only by Hub code at fetch
# time, never grantable. xAI value is JSON {management_key, team_id}.
QUOTA_ADAPTER_SECRET_NAMES = frozenset({
    "hubay-quota-manus", "hubay-quota-deepseek", "hubay-quota-xai"})
HUB_ONLY_SECRETS = frozenset({
    WAKE_SMTP_SECRET_NAME, FCM_SERVICE_ACCOUNT_SECRET_NAME}
    | QUOTA_ADAPTER_SECRET_NAMES)

# Connector cloud-sync names (#342): connector.<esc cid>.<esc aid>
# is the credential, connector-tombstone.<...> the disconnect
# tombstone (present iff a tombstone is in force -- old clients
# treat presence as the tombstone), connector-cleared.<...> the
# clearedStamp waterline (present iff the pair state is known,
# including known-null for identities created after the backfill).
CONNECTOR_CREDENTIAL_PREFIX = "connector"
CONNECTOR_TOMBSTONE_PREFIX = "connector-tombstone"
CONNECTOR_CLEARED_PREFIX = "connector-cleared"
_CONNECTOR_KINDS = {
    CONNECTOR_CREDENTIAL_PREFIX: "credential",
    CONNECTOR_TOMBSTONE_PREFIX: "tombstone",
    CONNECTOR_CLEARED_PREFIX: "cleared",
}
_CONNECTOR_PREFIX_BY_KIND = {v: k for k, v in _CONNECTOR_KINDS.items()}
CLEARED_KINDS = frozenset({"real", "migrationFence"})
# Stamps are epoch milliseconds. The cap keeps a forged/huge stamp
# inside the exactly-representable JSON integer range every client
# (Dart int64, JS number) can compare without rounding.
STAMP_MAX = 2 ** 53 - 1
# secret_vault_meta key marking the one-time clearedStamp backfill
# done for a tenant (storage_patch.md). Stored outside the secrets
# table so it never appears in the owner's secret list and cannot
# be deleted/overwritten through the vault API.
BACKFILL_META_KEY = "connector_cleared_backfill_v1"
_IDENTITY_FIELDS = ("label", "stable_id", "identities")
_NONCE_BYTES = 12  # 96-bit, the AES-GCM standard nonce size

# Structured (JSON object) values, e.g. the wake-SMTP account: only
# these field names may ever be echoed to the management UI, and only
# when the value is a plain scalar. Everything else -- password-like
# names and unknown names alike -- is sensitive by default: never
# echoed, and carried over on a keep_sensitive_fields update when the
# form leaves it blank (#r9bsit).
NON_SENSITIVE_FIELDS = frozenset({
    "host", "hostname", "port", "username", "user", "account",
    "email", "from", "sender", "domain", "use_ssl", "use_tls",
    "hub_url", "region",
    # Connector cloud-sync metadata (#342): identity/version/
    # fingerprint of a connector credential, echoed so the app
    # can merge by (identity, version) without ever reading the
    # key back. None of these carry key material.
    "label", "stable_id", "identities", "connected_at",
    "base_url", "version", "fingerprint", "deleted",
    # Connector tombstone pair (#342): stamps/kind/known flag of
    # the (tombStamp, clearedStamp) pair, echoed by get_detail
    # (joined onto the credential detail server-side) so clients
    # can judge effTombStamp without reading any key material.
    "tomb_stamp", "cleared_stamp", "cleared_kind", "pair_known",
    "cred_stamp",
})
_SENSITIVE_MARKERS = (
    "password", "passwd", "pwd", "secret", "token", "api_key",
    "apikey", "private_key", "credential", "auth", "session",
    "cookie", "key",
)


def _is_sensitive_field(name: str) -> bool:
    lowered = name.lower()
    if lowered in NON_SENSITIVE_FIELDS:
        return False
    return any(marker in lowered for marker in _SENSITIVE_MARKERS)


def _parse_json_object(value: str) -> dict | None:
    try:
        data = json.loads(value)
    except (TypeError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


class VaultError(Exception):
    """A vault failure whose message is a fixed code, safe to surface.

    Messages never contain secret values or key material.
    """


def valid_secret_name(name) -> bool:
    return isinstance(name, str) and bool(NAME_PATTERN.match(name))


def _decode_key(raw: str) -> bytes | None:
    """base64url (padding optional) -> 32 key bytes, or None."""
    text = (raw or "").strip()
    if not text:
        return None
    try:
        key = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError):
        return None
    return key if len(key) == 32 else None


def _encode_key(key: bytes) -> str:
    return base64.urlsafe_b64encode(key).decode("ascii")


def key_id(key: bytes) -> str:
    """Fingerprint naming which master key encrypted a row. A truncated
    hash of the key: identifies it for rotation, reveals nothing usable."""
    return hashlib.sha256(key).hexdigest()[:16]


def _legacy_master_key_path() -> Path:
    return Path(config.DATABASE_PATH).parent / MASTER_KEY_FILENAME


def _separated_master_key_path() -> Path:
    return (Path(config.DATABASE_PATH).parent
            / MASTER_KEY_DIRNAME / MASTER_KEY_FILENAME)


def _master_key_path() -> Path:
    configured = os.environ.get(MASTER_KEY_FILE_ENV, "").strip()
    if configured:
        return Path(configured).expanduser()
    # Key/DB separation: the default root key lives in its own keys/
    # directory, never in the database file's directory. A legacy
    # key file next to the database is read (never generated) so a
    # pre-separation install keeps decrypting until the operator
    # moves it behind MASTER_KEY_FILE_ENV. When both exist,
    # current_master_key() verifies they agree (fail closed on
    # conflict) instead of silently orphaning one side's rows.
    separated = _separated_master_key_path()
    if not separated.exists() and _legacy_master_key_path().exists():
        logger.warning(
            "secret vault root key still in the database directory; "
            "move it to %s or set %s", separated, MASTER_KEY_FILE_ENV)
        return _legacy_master_key_path()
    return separated


def _tighten_keys_dir(path: Path) -> None:
    """A keys/ directory holding the root key is 0700 (posix),
    whether we created it or it pre-existed with wider modes.
    Only the dedicated keys/ directory is tightened -- an
    operator-chosen MASTER_KEY_FILE_ENV directory is theirs."""
    if os.name != "posix" or path.parent.name != MASTER_KEY_DIRNAME:
        return
    try:
        mode = path.parent.stat().st_mode & 0o777
    except OSError:
        return
    if mode != 0o700:
        logger.warning(
            "secret vault keys directory %s had mode %o; "
            "tightening to 0700", path.parent, mode)
        os.chmod(path.parent, 0o700)


def _load_or_create_key_file(path: Path) -> bytes:
    if path.exists():
        _tighten_keys_dir(path)
        try:
            raw = path.read_text(encoding="utf-8")
        except OSError:
            raise VaultError("secret_vault_unavailable") from None
        key = _decode_key(raw)
        if key is None:
            # Fail closed and never regenerate over an existing file:
            # a fresh key would silently orphan every stored secret.
            logger.error(
                "secret vault master key file %s is not a valid key; "
                "refusing to replace it", path)
            raise VaultError("secret_vault_unavailable")
        if os.name == "posix":
            mode = path.stat().st_mode & 0o777
            if mode & 0o077:
                # Tighten rather than refuse: the key is already on
                # disk; leaving it group/world-readable is worse.
                logger.warning(
                    "secret vault master key file %s had mode %o; "
                    "tightening to 0600", path, mode)
                os.chmod(path, 0o600)
        return key
    key = _secrets.token_bytes(32)
    if not path.parent.exists():
        path.parent.mkdir(parents=True, mode=0o700)
        if os.name == "posix" and path.parent.name == MASTER_KEY_DIRNAME:
            os.chmod(path.parent, 0o700)
    else:
        _tighten_keys_dir(path)
    # Publish atomically: write a private temp file, fsync, then hard
    # link it into place. A concurrent reader sees either no key file
    # or the complete one, never a half-written key; if another
    # process linked first, its key wins and ours is discarded.
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(_encode_key(key) + "\n")
            f.flush()
            os.fsync(f.fileno())
        if os.name == "posix":
            os.chmod(tmp, 0o600)
        try:
            os.link(tmp, path)
        except FileExistsError:
            return _load_or_create_key_file(path)
    except OSError:
        raise VaultError("secret_vault_unavailable") from None
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    logger.info("secret vault master key generated at %s (0600)", path)
    return key


def current_master_key() -> bytes:
    raw = os.environ.get(MASTER_KEY_ENV, "")
    if raw.strip():
        key = _decode_key(raw)
        if key is None:
            logger.error(
                "%s is set but is not a base64url 32-byte key; "
                "secret vault unavailable", MASTER_KEY_ENV)
            raise VaultError("secret_vault_unavailable")
        return key
    if not os.environ.get(MASTER_KEY_FILE_ENV, "").strip():
        separated = _separated_master_key_path()
        legacy = _legacy_master_key_path()
        if separated.exists() and legacy.exists():
            separated_key = _load_or_create_key_file(separated)
            legacy_key = _load_or_create_key_file(legacy)
            if not hmac.compare_digest(separated_key, legacy_key):
                # Both locations hold a root key and they differ:
                # picking either silently orphans rows encrypted
                # under the other. Fail closed until the operator
                # removes/moves one (or sets MASTER_KEY_FILE_ENV).
                logger.error(
                    "secret vault root key conflict: %s and legacy %s "
                    "hold different keys; refusing to pick one",
                    separated, legacy)
                raise VaultError("secret_vault_unavailable")
            return separated_key
    return _load_or_create_key_file(_master_key_path())


def _old_master_keys() -> list[bytes]:
    keys = []
    for part in os.environ.get(OLD_MASTER_KEYS_ENV, "").split(","):
        if part.strip():
            key = _decode_key(part)
            if key is None:
                logger.error(
                    "%s holds an entry that is not a base64url 32-byte "
                    "key; secret vault unavailable", OLD_MASTER_KEYS_ENV)
                raise VaultError("secret_vault_unavailable")
            keys.append(key)
    return keys


def _aad(tenant_id: str, name: str) -> bytes:
    return f"{tenant_id}\x00{name}".encode("utf-8")


def tenant_key_id(tenant_id: str, version: int = TENANT_KEY_VERSION) -> str:
    return f"{tenant_id}:v{version}"


def derive_tenant_key(root_key: bytes, tenant_id: str) -> bytes:
    return HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None,
        info=TENANT_KEY_INFO_PREFIX + tenant_id.encode("utf-8"),
    ).derive(root_key)


def _kid_candidates(keys: list[bytes], tenant_id: str, kid):
    """Decryption keys a stored kid authorizes, or None (fail
    closed). The kid is verified, never just shape-matched:
    - exactly tenant_key_id(tenant_id) -> HKDF-derived tenant key
      from each root candidate (current + old roots);
    - exactly key_id(root) for a candidate root -> that raw root
      only (pre-migration dual-read);
    - anything else (other tenant/version, garbage, non-string)
      authorizes nothing, so a DB rewrite of key_id cannot reroute
      decryption or downgrade a tenant row to the raw root."""
    if not isinstance(kid, str) or not kid:
        return None
    # compare_digest(str, str) raises TypeError on non-ASCII; a
    # stored kid is untrusted DB data, so compare encoded bytes
    # (surrogatepass also covers lone surrogates) and let any
    # non-matching kid fail closed as VaultError via _decrypt,
    # instead of crashing reads / aborting rotate migration.
    kid_bytes = kid.encode("utf-8", "surrogatepass")
    if hmac.compare_digest(
            kid_bytes,
            tenant_key_id(tenant_id).encode("utf-8", "surrogatepass")):
        return [derive_tenant_key(root, tenant_id) for root in keys]
    matching = [root for root in keys
                if hmac.compare_digest(
                    kid_bytes,
                    key_id(root).encode("utf-8", "surrogatepass"))]
    return matching or None


def _encrypt(root_key: bytes, tenant_id: str, name: str, value: str):
    """New writes always use the per-tenant derived key + tenant kid."""
    nonce = _secrets.token_bytes(_NONCE_BYTES)
    ciphertext = AESGCM(derive_tenant_key(root_key, tenant_id)).encrypt(
        nonce, value.encode("utf-8"), _aad(tenant_id, name))
    return (_encode_key(nonce), _encode_key(ciphertext),
            tenant_key_id(tenant_id))


def _decrypt(keys: list[bytes], tenant_id: str, name: str, row) -> str:
    try:
        nonce = base64.urlsafe_b64decode(
            row["nonce"] + "=" * (-len(row["nonce"]) % 4))
        ciphertext = base64.urlsafe_b64decode(
            row["ciphertext"] + "=" * (-len(row["ciphertext"]) % 4))
    except (binascii.Error, ValueError):
        raise VaultError("secret_decrypt_failed") from None
    # Dual-read with a verified kid (see _kid_candidates): exact
    # tenant kid derives, exact root fingerprint raw-reads with
    # that root only, everything else fails closed below.
    candidates = _kid_candidates(
        keys, tenant_id,
        row.get("key_id") if hasattr(row, "get") else None) or []
    for key in candidates:
        try:
            plaintext = AESGCM(key).decrypt(
                nonce, ciphertext, _aad(tenant_id, name))
        except InvalidTag:
            continue
        return plaintext.decode("utf-8")
    # Wrong/rotated-away master key or tampered row. Name only in logs.
    logger.error("secret vault cannot decrypt secret %r for tenant %r",
                 name, tenant_id)
    raise VaultError("secret_decrypt_failed")


def _parse_iso(text):
    """Stored ISO timestamp -> aware datetime, or None. A malformed
    stored value reads as no expiry for display, but _is_expired
    treats it as expired (fail closed) when a value is present."""
    if not isinstance(text, str) or not text:
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _is_expired(row, now=None) -> bool:
    expires_at = row.get("expires_at") if hasattr(row, "get") else None
    if not expires_at:
        return False
    parsed = _parse_iso(expires_at)
    if parsed is None:
        # A stored expiry we cannot parse must not become "never
        # expires": refuse reads until the owner saves it again.
        return True
    return (now or datetime.now(timezone.utc)) >= parsed


def _expiry_fields(row, now=None) -> dict:
    """Countdown fields for management/agent metadata. Never the value."""
    now = now or datetime.now(timezone.utc)
    expires_at = row.get("expires_at") if hasattr(row, "get") else None
    parsed = _parse_iso(expires_at)
    if not expires_at:
        return {"validity_days": None, "expires_at": None,
                "expired": False, "days_remaining": None,
                "next_reminder_at": None}
    expired = _is_expired(row, now)
    days_remaining = None
    next_reminder_at = None
    if parsed is not None:
        seconds = (parsed - now).total_seconds()
        # Ceiling in whole days: "1 day left" until the last day ends,
        # 0 once expired. Negative spans stay 0, never negative.
        days_remaining = math.ceil(seconds / 86400) if seconds > 0 else 0
        flags = {7: row.get("reminded_7d"), 3: row.get("reminded_3d"),
                 1: row.get("reminded_1d")}
        for threshold in REMINDER_THRESHOLDS_DAYS:
            if expired:
                # Expired secrets claim no reminders, so there is
                # no next reminder to advertise (a past timestamp
                # here would promise a claim that never happens).
                break
            if not flags.get(threshold):
                # First unclaimed reminder is next; a time in the
                # past means it is due now and the reminders
                # endpoint will claim it on the owner's next fetch.
                next_reminder_at = (
                    parsed - timedelta(days=threshold)).isoformat()
                break
    validity = row.get("validity_days") if hasattr(row, "get") else None
    return {"validity_days": validity, "expires_at": expires_at,
            "expired": expired, "days_remaining": days_remaining,
            "next_reminder_at": next_reminder_at}


def _parse_tags(raw) -> list:
    try:
        tags = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return []
    if not isinstance(tags, list):
        return []
    return [t for t in tags if isinstance(t, str)]


def _metadata(row, agent_ids) -> dict:
    """What management endpoints may show: never the value.
    Audit S3 fields ride along with old-row defaults (enabled)
    so pre-migration rows read sensibly."""
    get = row.get if hasattr(row, "get") else lambda k, d=None: d
    return {
        "name": row["name"],
        "agent_ids": sorted(agent_ids),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "note": get("note") or "",
        "tags": _parse_tags(get("tags")),
        "enabled": get("enabled") is None or bool(get("enabled")),
        "last_accessed_at": get("last_accessed_at"),
        "last_accessed_by": get("last_accessed_by"),
        **_expiry_fields(row),
    }


def _grant_view(grant, now=None) -> dict:
    expires_at = grant.get("expires_at")
    parsed = _parse_iso(expires_at)
    return {
        "agent_id": grant["agent_id"],
        "granted_at": grant.get("granted_at"),
        "expires_at": expires_at,
        # Unparseable stored expiry fails closed, like secret expiry.
        "expired": bool(expires_at) and (
            parsed is None
            or (now or datetime.now(timezone.utc)) >= parsed),
    }


def _metadata_full(tenant_id, row, grant_rows=None) -> dict:
    """_metadata + per-member grant detail (temporary expiry)."""
    if grant_rows is None:
        grant_rows = db.list_secret_grants_detailed(tenant_id, row["name"])
    meta = _metadata(row, [g["agent_id"] for g in grant_rows])
    now = datetime.now(timezone.utc)
    meta["grants"] = [_grant_view(g, now) for g in grant_rows]
    return meta


def _active_row(tenant_id, name):
    """Row iff it exists, else VaultError secret_not_found."""
    row = db.get_secret(tenant_id, name)
    if row is None:
        raise VaultError("secret_not_found")
    return row


def _validate_validity(validity_days):
    """Owner-entered validity -> (validity_days, expires_at) for
    storage, VALIDITY_KEEP when not mentioned, or VaultError.
    Only a plain int counts: bool is an int subclass and a float or
    numeric string is a client bug, both refused rather than guessed.
    None clears the timer (never expires)."""
    if validity_days is VALIDITY_KEEP:
        return db.SECRET_EXPIRY_KEEP
    if validity_days is None:
        return (None, None)
    if (isinstance(validity_days, bool)
            or not isinstance(validity_days, int)
            or not 1 <= validity_days <= VALIDITY_DAYS_MAX):
        raise VaultError("invalid_validity_days")
    expires = datetime.now(timezone.utc) + timedelta(days=validity_days)
    return (validity_days, expires.isoformat())


def set_expiry(tenant_id: str, name: str, validity_days) -> dict:
    """Set or clear the expiry timer without rewriting the value:
    renewing a key must not require re-typing it. validity_days is a
    positive int (restart countdown, re-arm reminders) or None
    (never expires). Returns metadata."""
    if not valid_secret_name(name):
        raise VaultError("invalid_secret_name")
    if _is_pair_record_name(name) and validity_days is not None:
        # Pair records never expire (see _pair_write_plan); clearing
        # a legacy timer (None) stays allowed.
        _counter("managed_expiry_reject", tenant_id, name)
        raise VaultError("managed_secret_expiry")
    if validity_days is VALIDITY_KEEP:
        raise VaultError("invalid_validity_days")
    validity, expires_at = _validate_validity(validity_days)
    if not db.update_secret_expiry(
            tenant_id, name, validity, expires_at, now_iso()):
        raise VaultError("secret_not_found")
    row = db.get_secret(tenant_id, name)
    return _metadata_full(tenant_id, row)


def due_expiry_reminders(tenant_id: str) -> list[dict]:
    """Claim and return the pre-expiry reminders now due for this
    tenant: at most three per secret per expiry (7d, 3d, 1d ahead).
    A validity shorter than a threshold makes that reminder due
    immediately, so a 2-day key still gets its three reminders (the
    7d and 3d ones on first fetch, the 1d one a day before expiry).
    Claiming is atomic in storage, so two owner clients fetching at
    once cannot both deliver the same reminder. Already-expired
    secrets claim nothing: the owner sees them as expired in the
    list, and a late "expiring soon" would be wrong."""
    now = datetime.now(timezone.utc)
    due = []
    for row in db.list_secrets(tenant_id):
        expires_at = row.get("expires_at")
        parsed = _parse_iso(expires_at)
        if parsed is None or now >= parsed:
            continue
        flags = {7: row.get("reminded_7d"), 3: row.get("reminded_3d"),
                 1: row.get("reminded_1d")}
        for threshold in REMINDER_THRESHOLDS_DAYS:
            if flags.get(threshold):
                continue
            if now >= parsed - timedelta(days=threshold):
                due.append((row["name"], threshold, expires_at))
    claimed = db.claim_secret_expiry_reminders(tenant_id, due)
    return [
        {"name": name, "threshold_days": threshold,
         "expires_at": expires_at,
         "days_remaining": _expiry_fields(
             {"expires_at": expires_at}, now)["days_remaining"]}
        for name, threshold, expires_at in claimed
    ]


def _validate_grant_agents(tenant_id: str, agent_ids) -> list[str]:
    """Dedupe + require every granted agent to exist in this tenant, so
    a typo cannot silently grant nobody (or, worse, a same-named agent
    in another tenant -- grants are tenant-scoped rows)."""
    unique = []
    for agent_id in agent_ids or []:
        if not isinstance(agent_id, str) or not agent_id:
            raise VaultError("invalid_agent_id")
        if agent_id not in unique:
            unique.append(agent_id)
    for agent_id in unique:
        if db.get_agent(agent_id, tenant_id) is None:
            raise VaultError("unknown_agent")
    return unique


def _merge_keep_sensitive_values(old_value: str, value: str) -> str:
    """Pure core of _merge_keep_sensitive over two plaintext values,
    so the connector-credential write can merge inside the storage
    transaction that also ensures the cleared marker (#342)."""
    new = _parse_json_object(value)
    if new is None:
        return value
    old = _parse_json_object(old_value)
    if old is None:
        return value
    merged = {k: v for k, v in old.items() if k not in new}
    for field, field_value in new.items():
        blank = field_value is None or field_value == ""
        if blank and field in old and (
                _is_sensitive_field(field)
                or field.lower() not in NON_SENSITIVE_FIELDS):
            merged[field] = old[field]
        else:
            merged[field] = field_value
    if new.get("username") == "" and not new.get("password"):
        if "password" in merged:
            merged["password"] = ""
    return json.dumps(merged, ensure_ascii=False)


def _merge_keep_sensitive(tenant_id: str, name: str, value: str) -> str:
    """#r9bsit: a structured update that leaves sensitive fields blank
    keeps the stored ones (change the account, not the password).
    Unknown stored fields are preserved too; an allowlisted
    non-sensitive field sent empty is an intentional clear. Clearing
    the username while leaving the password blank clears both, so a
    kept password never pairs with a blank account. No stored value,
    or either side not a JSON object: the new value stands as sent.
    A stored value that no longer decrypts fails closed -- the update
    is refused rather than silently dropping the kept password."""
    if _parse_json_object(value) is None:
        return value
    row = db.get_secret(tenant_id, name)
    if row is None:
        return value
    keys = [current_master_key(), *_old_master_keys()]
    return _merge_keep_sensitive_values(
        _decrypt(keys, tenant_id, name, row), value)


# --- Connector tombstone pair: server write-layer enforcement (#342) ---
# Dual records per identity (suffix = "<esc cid>.<esc aid>"):
#   connector.<suffix>            credential (owner value, unchanged)
#   connector-tombstone.<suffix>  present iff a tombstone is in force;
#                                 value {deleted:true, tomb_stamp,
#                                 label?, stable_id?, identities?,
#                                 version} with version == tomb_stamp
#                                 and updated_at == tomb_stamp, so old
#                                 clients (presence + updated_at)
#                                 and new clients (fields) agree.
#   connector-cleared.<suffix>    waterline; present iff the pair is
#                                 known; value {cleared_stamp,
#                                 cleared_kind, label?, stable_id?,
#                                 identities?}. Known-null
#                                 ({null, null}) is a real state:
#                                 identity created after backfill,
#                                 never disconnected. Both records
#                                 absent = pair unknown (legacy
#                                 disappearance / illegal delete):
#                                 clients fail closed on it.
# Every multi-row write below runs inside ONE storage transaction
# (db.transact_secrets, BEGIN IMMEDIATE; storage_patch.md): the read
# of the old pair, the monotonicity decision and all row writes /
# deletes commit or roll back together, across processes sharing
# the database file. The callback only does JSON + AES-GCM in this
# module; storage still only ever sees ciphertext.
# Pair records are server-managed metadata: grants are forced to []
# (like HUB_ONLY_SECRETS), expiry is forced off (an expiring
# waterline would silently un-know the pair), agents can never read
# them, and the cleared row cannot be deleted through the API.


def _parse_connector_name(name):
    """(kind, suffix) for connector cloud-sync names, else None.
    Shape only: exactly three dot segments, known prefix, non-empty
    escaped segments. The server never unescapes; siblings are built
    by swapping the prefix over the same suffix."""
    if not isinstance(name, str):
        return None
    parts = name.split(".")
    if len(parts) != 3 or not parts[1] or not parts[2]:
        return None
    kind = _CONNECTOR_KINDS.get(parts[0])
    if kind is None:
        return None
    return kind, parts[1] + "." + parts[2]


def _connector_sibling(suffix: str, kind: str) -> str:
    return _CONNECTOR_PREFIX_BY_KIND[kind] + "." + suffix


def _is_pair_record_name(name) -> bool:
    parsed = _parse_connector_name(name)
    return parsed is not None and parsed[0] in ("tombstone", "cleared")


def is_agent_write_protected_name(name) -> bool:
    """Names an agent principal may never write (lead included):
    HUB_ONLY_SECRETS (owner-written, Hub-read only) and every
    connector cloud-sync name -- credential, tombstone and cleared
    alike (owner app sync only; a lead write could overwrite a
    credential, self-grant it, or forge/clear a tombstone).
    Fail-closed on shape: any name whose first dot segment is a
    connector prefix (any case, any segment count) is protected,
    not only the exact three-segment records."""
    if not isinstance(name, str):
        return False
    lowered = name.strip().lower()
    if lowered in {n.lower() for n in HUB_ONLY_SECRETS}:
        return True
    return lowered.split(".", 1)[0] in _CONNECTOR_KINDS


def _now_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def _ms_to_iso(stamp_ms: int) -> str:
    return datetime.fromtimestamp(
        stamp_ms / 1000, tz=timezone.utc).isoformat()


def _iso_to_ms(text) -> int | None:
    parsed = _parse_iso(text)
    if parsed is None:
        return None
    return max(0, int(parsed.timestamp() * 1000))


def _valid_stamp(value) -> bool:
    return (isinstance(value, int) and not isinstance(value, bool)
            and 0 <= value <= STAMP_MAX)


def _counter(event: str, tenant_id: str, name: str) -> None:
    """One countable log line per enforcement event (#342): event,
    tenant and secret NAME only -- never a value, label, identity
    or stamp."""
    logger.info("cleared_stamp_counter event=%s tenant=%s name=%s count=1",
                event, tenant_id, name)


def _master_keys() -> list[bytes]:
    return [current_master_key(), *_old_master_keys()]


def _identity_fields(data) -> dict:
    """label/stable_id/identities subset of a structured value,
    normalized to the shapes clients already send: label/stable_id
    strings, identities one newline-joined string (the detail echo
    only carries scalars, so a list would be invisible). Empty or
    wrong-typed fields are dropped, never stored."""
    if not isinstance(data, dict):
        return {}
    out = {}
    for field in ("label", "stable_id"):
        value = data.get(field)
        if isinstance(value, str) and value:
            out[field] = value
    identities = data.get("identities")
    if isinstance(identities, list):
        identities = "\n".join(
            item for item in identities
            if isinstance(item, str) and item)
    if isinstance(identities, str) and identities:
        out["identities"] = identities
    return out


def _merge_identity(*datas) -> dict:
    """Identity fields, later sources overriding earlier ones field
    by field; a source that omits a field never erases it."""
    merged = {}
    for data in datas:
        merged.update(_identity_fields(data))
    return merged


def _parse_stored_object(keys, tenant_id, row):
    """Decrypt + JSON-parse a stored row. Returns (data, corrupt):
    data is the dict or None; corrupt True when the row cannot be
    decrypted or is not a JSON object."""
    try:
        value = _decrypt(keys, tenant_id, row["name"], row)
    except VaultError:
        return None, True
    data = _parse_json_object(value)
    return data, data is None


def _cleared_pair(data):
    """(cleared_stamp, cleared_kind) of a cleared record value, or
    None when the shape is invalid (stamp/kind inconsistent, bad
    types). Absent keys read as the known-null marker."""
    if not isinstance(data, dict):
        return None
    stamp = data.get("cleared_stamp")
    kind = data.get("cleared_kind")
    if stamp is None and kind is None:
        return None, None
    if _valid_stamp(stamp) and kind in CLEARED_KINDS:
        return stamp, kind
    return None


def _cleared_strict(keys, tenant_id, row):
    """(stamp, kind, data) of an existing cleared row. A corrupt
    waterline fails closed: no write may guess past it, because a
    guessed-lower waterline is exactly the resurrection hole."""
    data, corrupt = _parse_stored_object(keys, tenant_id, row)
    pair = None if corrupt else _cleared_pair(data)
    if pair is None:
        _counter("corrupt_cleared", tenant_id, row["name"])
        raise VaultError("secret_decrypt_failed")
    return pair[0], pair[1], data


def _tomb_stamp_of(data, row) -> int | None:
    """Tombstone stamp of an existing tombstone row: the stored
    field when valid, else the row updated_at (the legacy shape:
    old clients wrote no field and version was updated_at)."""
    if isinstance(data, dict) and _valid_stamp(data.get("tomb_stamp")):
        return data["tomb_stamp"]
    return _iso_to_ms(row["updated_at"]) if row is not None else None


def _write_plan(key, tenant_id, name, value, updated_at,
                grants=None, expiry=db.SECRET_EXPIRY_KEEP) -> dict:
    """One row write for db.transact_secrets. value is a dict (JSON
    encoded here) or a ready string (credential values pass through
    byte-identical). Encryption happens in this module, before the
    plan reaches storage."""
    if isinstance(value, dict):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    if len(value.encode("utf-8")) > VALUE_MAX_BYTES:
        raise VaultError("secret_value_too_large")
    nonce, ciphertext, kid = _encrypt(key, tenant_id, name, value)
    return {"name": name, "nonce": nonce, "ciphertext": ciphertext,
            "key_id": kid, "updated_at": updated_at,
            "agent_ids": grants, "expiry": expiry}


def _pair_write_plan(key, tenant_id, name, value, updated_at) -> dict:
    """Write plan for a server-managed pair record: zero grants,
    no expiry, whatever the caller asked for."""
    return _write_plan(key, tenant_id, name, value, updated_at,
                       grants=[], expiry=(None, None))


def _metadata_after(tenant_id, name, fallback_updated_at=None):
    """Metadata for a put response, re-read after commit (the same
    pattern as the plain put path). fallback covers the fold PUT,
    whose tombstone row is gone by design: the entry reports the
    name with the cleared record's timestamps and is not listed."""
    row = db.get_secret(tenant_id, name)
    if row is not None:
        return _metadata(row, db.list_secret_grants(tenant_id, name))
    return {"name": name, "agent_ids": [],
            "created_at": fallback_updated_at,
            "updated_at": fallback_updated_at, **_expiry_fields({})}


def _ensure_backfill(tenant_id: str) -> bool:
    """One-time clearedStamp backfill for a tenant (#342 C4), lazy
    on first connector-related access. Returns True when this call
    ran it.

    Scan + all writes + completion marker commit in ONE storage
    transaction (BEGIN IMMEDIATE), so a concurrent connector write
    either lands entirely before the scan (and is fenced/normalized
    by it) or blocks on the writer lock and then sees the marker.
    The marker is re-checked inside the transaction, so two racing
    first accesses run the backfill exactly once; the loser sees
    the marker and does nothing. backfillStamp is strictly above
    every existing row updated_at of the tenant, hence above every
    stamp a pre-backfill client could have observed for an identity
    that has no cleared record.

    Per identity: tombstone present -> cleared {tomb_stamp, real}
    (eff unchanged; the value a later fold would write, so fold
    after backfill is a no-op on the waterline) and the tombstone
    row normalized to the server shape; credential only -> cleared
    {backfillStamp, migrationFence}; cleared already present ->
    normalized in place, stamp/kind never lowered (real is never
    overwritten by a fence, a fence is never re-stamped). A corrupt
    cleared row aborts the whole backfill (no marker, connector
    access fails closed until repaired); a corrupt credential or
    tombstone value does not block fencing -- the name alone
    identifies the identity and updated_at carries the stamp."""
    if db.get_secret_vault_meta(tenant_id, BACKFILL_META_KEY) is not None:
        return False
    keys = _master_keys()

    def build(rows, meta):
        if BACKFILL_META_KEY in meta:
            return {"result": None}
        max_updated = max(
            (_iso_to_ms(row["updated_at"]) or 0 for row in rows),
            default=0)
        backfill_stamp = max(_now_ms(), max_updated + 1)
        slots = {}
        for row in rows:
            parsed = _parse_connector_name(row["name"])
            if parsed is None:
                continue
            kind, suffix = parsed
            slots.setdefault(suffix, {})[kind] = row
        writes = []
        counts = {"fence": 0, "real": 0, "normalized": 0}
        for suffix in sorted(slots):
            slot = slots[suffix]
            cred_row = slot.get("credential")
            tomb_row = slot.get("tombstone")
            cleared_row = slot.get("cleared")
            cred_data = tomb_data = cleared_data = None
            if cred_row is not None:
                cred_data, _ = _parse_stored_object(
                    keys, tenant_id, cred_row)
            tomb_stamp = None
            if tomb_row is not None:
                tomb_data, _ = _parse_stored_object(
                    keys, tenant_id, tomb_row)
                tomb_stamp = _tomb_stamp_of(tomb_data, tomb_row)
            cleared_stamp = cleared_kind = None
            if cleared_row is not None:
                cleared_stamp, cleared_kind, cleared_data = \
                    _cleared_strict(keys, tenant_id, cleared_row)
            identity = _merge_identity(cleared_data, cred_data, tomb_data)
            if tomb_row is not None:
                writes.append(_pair_write_plan(
                    keys[0], tenant_id, tomb_row["name"],
                    {"deleted": True, "tomb_stamp": tomb_stamp,
                     "version": tomb_stamp, **identity},
                    _ms_to_iso(tomb_stamp)))
                counts["normalized"] += 1
            if cleared_row is not None:
                writes.append(_pair_write_plan(
                    keys[0], tenant_id, cleared_row["name"],
                    {"cleared_stamp": cleared_stamp,
                     "cleared_kind": cleared_kind, **identity},
                    cleared_row["updated_at"]))
                counts["normalized"] += 1
            elif tomb_row is not None:
                writes.append(_pair_write_plan(
                    keys[0], tenant_id,
                    _connector_sibling(suffix, "cleared"),
                    {"cleared_stamp": tomb_stamp,
                     "cleared_kind": "real", **identity},
                    now_iso()))
                counts["real"] += 1
            elif cred_row is not None:
                writes.append(_pair_write_plan(
                    keys[0], tenant_id,
                    _connector_sibling(suffix, "cleared"),
                    {"cleared_stamp": backfill_stamp,
                     "cleared_kind": "migrationFence", **identity},
                    now_iso()))
                counts["fence"] += 1
        marker = json.dumps(
            {"backfill_stamp": backfill_stamp, "at": now_iso()},
            sort_keys=True)
        return {"writes": writes,
                "meta_writes": {BACKFILL_META_KEY: marker},
                "result": counts}

    counts = db.transact_secrets(tenant_id, None, build)
    if counts is None:
        return False
    for event, count in counts.items():
        for _ in range(count):
            _counter("backfill_" + event, tenant_id, BACKFILL_META_KEY)
    _counter("backfill_done", tenant_id, BACKFILL_META_KEY)
    return True


def _fold_tombstone(tenant_id, suffix, incoming=None,
                    require_tomb=False):
    """ClearTombstone as one server transaction: upsert the cleared
    record with cleared = max(old cleared, cleared tomb_stamp,
    incoming cleared_stamp), kind real, and delete the tombstone
    row -- atomically, so no observable state has the tombstone
    gone but the waterline not yet raised. Identity fields are
    preserved across the fold. Returns a result dict, or None when
    require_tomb and no tombstone row exists (nothing written) --
    except the migrationFence rescue (design v1.4 cell 9): with no
    tombstone row, a fence waterline whose credential row exists
    with updated_at at/above the fence stamp (explicit re-save
    pushed after backfill) folds to {same stamp, real} in the same
    transaction, eff unchanged, so auto-sync unblocks next round.
    A credential older than the fence never upgrades it."""
    cred_name = _connector_sibling(suffix, "credential")
    tomb_name = _connector_sibling(suffix, "tombstone")
    cleared_name = _connector_sibling(suffix, "cleared")
    keys = _master_keys()
    incoming_stamp = None
    if isinstance(incoming, dict) and "cleared_stamp" in incoming:
        incoming_stamp = incoming["cleared_stamp"]
        if incoming_stamp is not None and not _valid_stamp(incoming_stamp):
            raise VaultError("invalid_secret_value")

    def build(rows, meta):
        by_name = {row["name"]: row for row in rows}
        cred_row = by_name.get(cred_name)
        tomb_row = by_name.get(tomb_name)
        cleared_row = by_name.get(cleared_name)
        tomb_data = None
        tomb_stamp = None
        if tomb_row is not None:
            tomb_data, _ = _parse_stored_object(keys, tenant_id, tomb_row)
            tomb_stamp = _tomb_stamp_of(tomb_data, tomb_row)
        old_stamp = old_kind = None
        cleared_data = None
        if cleared_row is not None:
            old_stamp, old_kind, cleared_data = _cleared_strict(
                keys, tenant_id, cleared_row)
        cred_stamp = (_iso_to_ms(cred_row["updated_at"])
                      if cred_row is not None else None)
        fence_rescue = (
            old_kind == "migrationFence" and old_stamp is not None
            and cred_stamp is not None and cred_stamp >= old_stamp)
        if require_tomb and tomb_row is None and not fence_rescue:
            return {"result": None}
        stamps = [s for s in (old_stamp, tomb_stamp, incoming_stamp)
                  if s is not None]
        cleared_stamp = max(stamps) if stamps else None
        # kind becomes real only when a real tombstone stamp (or a
        # caller-asserted cleared stamp) is folded in, was real
        # already, or the fence rescue above proves the credential
        # was re-saved at/above the fence stamp. Carrying a lone
        # migrationFence stamp through a fold with an older (or no)
        # credential must not upgrade it to real: the fence only
        # proves ambiguity, real proves a disconnect/rescue.
        if tomb_stamp is not None or incoming_stamp is not None \
                or old_kind == "real" or fence_rescue:
            cleared_kind = "real" if cleared_stamp is not None else None
        else:
            cleared_kind = old_kind
        identity = _merge_identity(cleared_data, tomb_data, incoming)
        updated_at = now_iso()
        plan = {"writes": [_pair_write_plan(
                    keys[0], tenant_id, cleared_name,
                    {"cleared_stamp": cleared_stamp,
                     "cleared_kind": cleared_kind, **identity},
                    updated_at)],
                "result": {"folded": tomb_row is not None,
                           "cleared_stamp": cleared_stamp,
                           "updated_at": updated_at}}
        if tomb_row is not None:
            plan["deletes"] = [tomb_name]
        return plan

    result = db.transact_secrets(
        tenant_id, [cred_name, tomb_name, cleared_name], build)
    if result is not None:
        _counter("fold", tenant_id, tomb_name)
    return result


def _put_tombstone(tenant_id, name, suffix, data):
    """PUT connector-tombstone.*: deleted=true writes a server-
    stamped tombstone (stamp strictly above eff, so a new disconnect
    is never swallowed by the waterline); deleted=false is the fold.
    The cleared record is created as a known-null marker in the
    same transaction when absent, and its identity fields are kept
    in sync; its stamp/kind are never touched here."""
    if data.get("deleted") is False:
        result = _fold_tombstone(tenant_id, suffix, incoming=data)
        return (_metadata_after(tenant_id, name, result["updated_at"]),
                False)
    if data.get("deleted") is not True:
        raise VaultError("invalid_secret_value")
    cleared_name = _connector_sibling(suffix, "cleared")
    keys = _master_keys()

    def build(rows, meta):
        by_name = {row["name"]: row for row in rows}
        tomb_row = by_name.get(name)
        cleared_row = by_name.get(cleared_name)
        tomb_data = None
        old_tomb_stamp = None
        if tomb_row is not None:
            tomb_data, _ = _parse_stored_object(keys, tenant_id, tomb_row)
            old_tomb_stamp = _tomb_stamp_of(tomb_data, tomb_row)
        cleared_stamp = cleared_kind = None
        cleared_data = None
        if cleared_row is not None:
            cleared_stamp, cleared_kind, cleared_data = _cleared_strict(
                keys, tenant_id, cleared_row)
        eff = max([s for s in (old_tomb_stamp, cleared_stamp)
                   if s is not None], default=None)
        stamp = max(_now_ms(), eff + 1) if eff is not None else _now_ms()
        if stamp > STAMP_MAX:
            raise VaultError("secret_vault_unavailable")
        identity = _merge_identity(cleared_data, tomb_data, data)
        writes = [_pair_write_plan(
            keys[0], tenant_id, name,
            {"deleted": True, "tomb_stamp": stamp, "version": stamp,
             **identity},
            _ms_to_iso(stamp))]
        if cleared_row is None:
            writes.append(_pair_write_plan(
                keys[0], tenant_id, cleared_name,
                {"cleared_stamp": None, "cleared_kind": None,
                 **identity},
                now_iso()))
        elif identity and identity != _identity_fields(cleared_data):
            writes.append(_pair_write_plan(
                keys[0], tenant_id, cleared_name,
                {"cleared_stamp": cleared_stamp,
                 "cleared_kind": cleared_kind, **identity},
                now_iso()))
        return {"writes": writes,
                "result": {"created": tomb_row is None}}

    result = db.transact_secrets(tenant_id, [name, cleared_name], build)
    _counter("tombstone_write", tenant_id, name)
    return _metadata_after(tenant_id, name), result["created"]


def _put_cleared(tenant_id, name, suffix, data):
    """Direct PUT connector-cleared.* under monotonic enforcement:
    cleared_stamp never decreases, never returns to null, kind
    never regresses real -> migrationFence/null. A violating write
    is rejected whole (nothing written) and counted; identity-only
    updates at the same stamp/kind are allowed. Clients normally
    never write this record directly -- fold and backfill do -- so
    rejection (not clamping) surfaces stale writers instead of
    silently rewriting their intent."""
    stamp = data.get("cleared_stamp")
    kind = data.get("cleared_kind")
    if _cleared_pair(data) is None:
        raise VaultError("invalid_secret_value")
    tomb_name = _connector_sibling(suffix, "tombstone")
    keys = _master_keys()

    def build(rows, meta):
        by_name = {row["name"]: row for row in rows}
        cleared_row = by_name.get(name)
        tomb_row = by_name.get(tomb_name)
        old_stamp = old_kind = None
        cleared_data = tomb_data = None
        if cleared_row is not None:
            old_stamp, old_kind, cleared_data = _cleared_strict(
                keys, tenant_id, cleared_row)
        if tomb_row is not None:
            tomb_data, _ = _parse_stored_object(keys, tenant_id, tomb_row)
        regression = (
            (old_stamp is not None and (stamp is None or stamp < old_stamp))
            or (old_kind == "real" and kind != "real"))
        if regression:
            _counter("monotonic_reject", tenant_id, name)
            raise VaultError("cleared_stamp_regression")
        identity = _merge_identity(tomb_data, cleared_data, data)
        return {"writes": [_pair_write_plan(
                    keys[0], tenant_id, name,
                    {"cleared_stamp": stamp, "cleared_kind": kind,
                     **identity},
                    now_iso())],
                "result": {"created": cleared_row is None}}

    result = db.transact_secrets(tenant_id, [name, tomb_name], build)
    return _metadata_after(tenant_id, name), result["created"]


def _put_pair_record(tenant_id, name, kind, suffix, value,
                     agent_ids, validity_days):
    """PUT entry for tombstone/cleared records. Backfill runs first
    (a legacy identity must be fenced before any new pair state is
    written over it), then the record-specific transaction."""
    if validity_days is not VALIDITY_KEEP:
        _counter("managed_expiry_reject", tenant_id, name)
        raise VaultError("managed_secret_expiry")
    if agent_ids is not None:
        # Validated like a normal put, then forced to zero grants
        # in the write plan (pair records are never agent-readable).
        _validate_grant_agents(tenant_id, agent_ids)
    data = _parse_json_object(value)
    if data is None:
        raise VaultError("invalid_secret_value")
    _ensure_backfill(tenant_id)
    if kind == "tombstone":
        return _put_tombstone(tenant_id, name, suffix, data)
    return _put_cleared(tenant_id, name, suffix, data)


def _put_connector_credential(tenant_id, name, suffix, value, agent_ids,
                              keep_sensitive_fields, validity_days):
    """PUT connector.* credential: the credential row and the
    cleared marker commit in one transaction, so a credential can
    never exist with an unknown pair once backfill has run. An
    absent cleared record becomes known-null (new identity); an
    existing waterline is never overwritten, only its identity
    fields sync from the credential. Backfill runs before the
    write, so a legacy credential is fenced first and this write
    cannot race a known-null marker ahead of the fence."""
    expiry = _validate_validity(validity_days)
    grants = None
    if agent_ids is not None:
        grants = _validate_grant_agents(tenant_id, agent_ids)
    _ensure_backfill(tenant_id)
    cleared_name = _connector_sibling(suffix, "cleared")
    keys = _master_keys()

    def build(rows, meta):
        by_name = {row["name"]: row for row in rows}
        cred_row = by_name.get(name)
        cleared_row = by_name.get(cleared_name)
        final = value
        if keep_sensitive_fields and cred_row is not None:
            final = _merge_keep_sensitive_values(
                _decrypt(keys, tenant_id, name, cred_row), value)
        writes = [_write_plan(keys[0], tenant_id, name, final,
                              now_iso(), grants=grants, expiry=expiry)]
        identity = _identity_fields(_parse_json_object(final))
        if cleared_row is None:
            writes.append(_pair_write_plan(
                keys[0], tenant_id, cleared_name,
                {"cleared_stamp": None, "cleared_kind": None,
                 **identity},
                now_iso()))
        elif identity:
            stamp, kind, cleared_data = _cleared_strict(
                keys, tenant_id, cleared_row)
            merged = _merge_identity(cleared_data, identity)
            if merged != _identity_fields(cleared_data):
                writes.append(_pair_write_plan(
                    keys[0], tenant_id, cleared_name,
                    {"cleared_stamp": stamp, "cleared_kind": kind,
                     **merged},
                    now_iso()))
        return {"writes": writes,
                "result": {"created": cred_row is None,
                           "marker": cleared_row is None}}

    result = db.transact_secrets(tenant_id, [name, cleared_name], build)
    if result["marker"]:
        _counter("marker_create", tenant_id, cleared_name)
    return _metadata_after(tenant_id, name), result["created"]


def _pair_fields(tenant_id, tomb_row, cleared_row, keys,
                 cred_row=None) -> dict:
    """The pair as get_detail echoes it, from one snapshot read.
    pair_known is True iff a valid cleared record exists; a corrupt
    cleared record reads as unknown (fail closed) with a counter,
    never as known-null. cred_stamp is the credential row's
    updated_at in ms (server stamp clients compare against eff);
    None when no credential row is in the snapshot."""
    tomb_stamp = None
    if tomb_row is not None:
        tomb_data, _ = _parse_stored_object(keys, tenant_id, tomb_row)
        tomb_stamp = _tomb_stamp_of(tomb_data, tomb_row)
    cleared_stamp = cleared_kind = None
    pair_known = False
    if cleared_row is not None:
        data, corrupt = _parse_stored_object(keys, tenant_id, cleared_row)
        pair = None if corrupt else _cleared_pair(data)
        if pair is None:
            _counter("corrupt_cleared", tenant_id, cleared_row["name"])
        else:
            cleared_stamp, cleared_kind = pair
            pair_known = True
    return {"tomb_stamp": tomb_stamp,
            "cleared_stamp": cleared_stamp,
            "cleared_kind": cleared_kind,
            "pair_known": pair_known,
            "cred_stamp": (_iso_to_ms(cred_row["updated_at"])
                           if cred_row is not None else None)}


def put_secret(tenant_id: str, name: str, value: str,
               agent_ids=None,
               keep_sensitive_fields: bool = False,
               validity_days=VALIDITY_KEEP) -> tuple[dict, bool]:
    """Create or replace a secret. agent_ids=None keeps existing grants
    on replace (and grants nobody on create); a list replaces grants.
    keep_sensitive_fields merges a structured (JSON object) update
    over the stored value, carrying sensitive fields the form left
    blank (#r9bsit). validity_days is the owner-entered validity:
    VALIDITY_KEEP (not mentioned) keeps the running timer, None
    clears it, a positive int restarts the countdown from this write
    and re-arms the three reminders. Returns (metadata, created)."""
    if not valid_secret_name(name):
        raise VaultError("invalid_secret_name")
    if not isinstance(value, str) or not value:
        raise VaultError("invalid_secret_value")
    parsed = _parse_connector_name(name)
    if parsed is not None and parsed[0] in ("tombstone", "cleared"):
        return _put_pair_record(
            tenant_id, name, parsed[0], parsed[1], value,
            agent_ids, validity_days)
    if parsed is not None:
        return _put_connector_credential(
            tenant_id, name, parsed[1], value, agent_ids,
            keep_sensitive_fields, validity_days)
    if keep_sensitive_fields:
        value = _merge_keep_sensitive(tenant_id, name, value)
    if len(value.encode("utf-8")) > VALUE_MAX_BYTES:
        raise VaultError("secret_value_too_large")
    expiry = _validate_validity(validity_days)
    grants = None
    if agent_ids is not None:
        grants = _validate_grant_agents(tenant_id, agent_ids)
    if name in HUB_ONLY_SECRETS:
        # Hub-internal (e.g. wake SMTP): an agent grant would hand the
        # credential to that agent. Force zero grants on every write.
        grants = []
    nonce, ciphertext, kid = _encrypt(
        current_master_key(), tenant_id, name, value)
    now = now_iso()
    created = db.upsert_secret(
        tenant_id, name, nonce, ciphertext, kid, now,
        agent_ids=grants, expiry=expiry)
    row = db.get_secret(tenant_id, name)
    return _metadata_full(tenant_id, row), created


def get_detail(tenant_id: str, name: str) -> dict:
    """Redacted detail for the management UI (#r9bsit): clicking a
    saved item shows its contents again -- allowlisted non-sensitive
    fields of a structured value in plain text, sensitive and unknown
    fields never (only their names, so the UI can say "password is
    set, leave blank to keep"). A plain (non-JSON-object) value is
    sensitive as a whole: nothing is echoed. Raises VaultError
    ("secret_not_found") when absent."""
    if not valid_secret_name(name):
        raise VaultError("invalid_secret_name")
    parsed = _parse_connector_name(name)
    pair = None
    if parsed is not None:
        # Backfill first (a legacy identity is fenced before its
        # pair is judged), then credential + tombstone + cleared in
        # ONE snapshot statement: the echoed pair is a single
        # moment, never a torn read across a concurrent fold.
        _ensure_backfill(tenant_id)
        kind, suffix = parsed
        names = [name,
                 _connector_sibling(suffix, "tombstone"),
                 _connector_sibling(suffix, "cleared"),
                 _connector_sibling(suffix, "credential")]
        rows = {r["name"]: r
                for r in db.get_secrets_snapshot(tenant_id, names)}
        row = rows.get(name)
        if row is None:
            raise VaultError("secret_not_found")
        keys = _master_keys()
        pair = _pair_fields(
            tenant_id, rows.get(names[1]), rows.get(names[2]), keys,
            cred_row=rows.get(names[3]))
    else:
        row = db.get_secret(tenant_id, name)
        if row is None:
            raise VaultError("secret_not_found")
        keys = [current_master_key(), *_old_master_keys()]
    data = _parse_json_object(_decrypt(keys, tenant_id, name, row))
    detail = _metadata_full(tenant_id, row)
    if data is None:
        detail.update({"structured": False,
                       "fields": dict(pair) if pair else {},
                       "sensitive_field_names": [],
                       "password_set": True})
        return detail
    fields = {
        field: field_value
        for field, field_value in data.items()
        if field.lower() in NON_SENSITIVE_FIELDS
        and isinstance(field_value, (str, int, float, bool))
    }
    sensitive_names = sorted(
        field for field, field_value in data.items()
        if field.lower() not in NON_SENSITIVE_FIELDS
        and field_value not in (None, ""))
    if pair is not None:
        # Explicit nulls included: absent key would read as "field
        # missing" to clients, but known-null is a judged state.
        if parsed[0] == "credential":
            fields.update(pair)
        elif parsed[0] == "tombstone":
            fields.update({"deleted": True,
                           "tomb_stamp": pair["tomb_stamp"],
                           "pair_known": pair["pair_known"]})
        else:
            fields.update({"cleared_stamp": pair["cleared_stamp"],
                           "cleared_kind": pair["cleared_kind"],
                           "pair_known": pair["pair_known"]})
    detail.update({
        "structured": True,
        "fields": fields,
        "sensitive_field_names": sensitive_names,
        "password_set": any(
            _is_sensitive_field(field) for field in sensitive_names),
    })
    return detail


def list_secrets(tenant_id: str) -> list[dict]:
    rows = db.list_secrets(tenant_id)
    if any(_parse_connector_name(row["name"]) for row in rows):
        # Snapshot entry point: fence legacy identities before the
        # client judges the list, then re-list so this very response
        # already carries the cleared records. Tenants without any
        # connector record never trigger (and never seal) backfill.
        if _ensure_backfill(tenant_id):
            rows = db.list_secrets(tenant_id)
    grants = db.list_all_secret_grants_detailed(tenant_id)
    return [_metadata_full(tenant_id, row, grants.get(row["name"], []))
            for row in rows]


def delete_secret(tenant_id: str, name: str) -> bool:
    if not valid_secret_name(name):
        raise VaultError("invalid_secret_name")
    parsed = _parse_connector_name(name)
    if parsed is not None and parsed[0] == "cleared":
        # The waterline row is never deletable through the API:
        # deleting it would un-know the pair. Rejected with an
        # explicit code (not False/404, which would claim the
        # record does not exist).
        _counter("cleared_delete_reject", tenant_id, name)
        raise VaultError("managed_secret_delete_protected")
    if parsed is not None and parsed[0] == "tombstone":
        # Bare delete by an old client folds exactly like a new
        # client's ClearTombstone: waterline raised and tombstone
        # row deleted in one transaction. Absent tombstone keeps
        # the current False (-> 404) contract.
        _ensure_backfill(tenant_id)
        return _fold_tombstone(
            tenant_id, parsed[1], require_tomb=True) is not None
    if parsed is not None:
        # Credential delete: fence first, so deleting a legacy
        # credential leaves a migrationFence waterline behind
        # instead of an unknown pair.
        _ensure_backfill(tenant_id)
    # Hard delete (plain and credential alike): row + grants go.
    return db.delete_secret(tenant_id, name)


def rename_secret(tenant_id: str, name: str, new_name: str) -> dict:
    """Rename a saved secret, preserving value, grants and expiry.

    AAD binds tenant+name, so the value is decrypted under the old
    name and re-encrypted under the new one; the row+grants move is
    one storage transaction. Connector pair records and Hub-only
    secrets are managed names and refuse rename (their names are
    protocol, not labels). Renaming onto an existing name refuses
    instead of overwriting it."""
    if not valid_secret_name(name) or not valid_secret_name(new_name):
        raise VaultError("invalid_secret_name")
    if name == new_name:
        raise VaultError("invalid_secret_name")
    if (name in HUB_ONLY_SECRETS or new_name in HUB_ONLY_SECRETS
            or _parse_connector_name(name) is not None
            or _parse_connector_name(new_name) is not None):
        raise VaultError("managed_secret_rename_protected")
    row = db.get_secret(tenant_id, name)
    if row is None:
        raise VaultError("secret_not_found")
    if db.get_secret(tenant_id, new_name) is not None:
        raise VaultError("secret_name_exists")
    value = _decrypt(
        [current_master_key(), *_old_master_keys()], tenant_id, name, row)
    nonce, ciphertext, kid = _encrypt(
        current_master_key(), tenant_id, new_name, value)
    status = db.rename_secret(
        tenant_id, name, new_name, nonce, ciphertext, kid, now_iso())
    if status == "not_found":
        raise VaultError("secret_not_found")
    if status == "exists":
        raise VaultError("secret_name_exists")
    new_row = db.get_secret(tenant_id, new_name)
    return _metadata(new_row, db.list_secret_grants(tenant_id, new_name))


def set_grants(tenant_id: str, name: str, agent_ids) -> dict:
    if not valid_secret_name(name):
        raise VaultError("invalid_secret_name")
    if name in HUB_ONLY_SECRETS and agent_ids:
        raise VaultError("hub_only_secret")
    if _is_pair_record_name(name) and agent_ids:
        _counter("managed_grants_reject", tenant_id, name)
        raise VaultError("managed_secret")
    grants = _validate_grant_agents(tenant_id, agent_ids)
    if not db.set_secret_grants(tenant_id, name, grants, now_iso()):
        raise VaultError("secret_not_found")
    row = db.get_secret(tenant_id, name)
    return _metadata_full(tenant_id, row)


def _require_authenticated_requester(tenant_id, requester_tenant_id):
    """[B2] requester_tenant_id is the AUTHENTICATED caller's tenant
    (from the agent credential / auth context in main.py/api_adapter),
    never a client-supplied field and never defaulted to tenant_id:
    defaulting made the check a tautology. Missing/cross-tenant fails
    closed with the same VaultError as ungranted, no existence oracle,
    and list never leaks a raw PermissionError. Production callers
    (main.py/api_adapter, not in this file) MUST pass
    requester_tenant_id=auth tenant; omitting it now refuses."""
    try:
        check_tenant_access(tenant_id, requester_tenant_id)
    except PermissionError:
        raise VaultError("secret_not_granted") from None


def list_for_agent(tenant_id: str, agent_id: str, requester_tenant_id=None) -> list[dict]:
    """Names this agent may read. Ungranted secrets are invisible.
    Expired ones stay listed with expired=true so the agent can tell
    the owner to renew instead of failing blind; reading one is
    still refused exactly like an ungranted name.
    requester_tenant_id (authenticated caller tenant) is required in
    effect: missing/cross raises VaultError("secret_not_granted")."""
    _require_authenticated_requester(tenant_id, requester_tenant_id)
    now = datetime.now(timezone.utc)
    out = []
    for row in db.list_granted_secrets(tenant_id, agent_id):
        if (row["name"] in HUB_ONLY_SECRETS
                or _is_pair_record_name(row["name"])):
            continue
        grant = _grant_view(
            {"agent_id": agent_id,
             "expires_at": row.get("grant_expires_at")}, now)
        if grant["expired"]:
            # A lapsed temporary grant is no grant: invisible,
            # exactly like never granted.
            continue
        out.append({
            "name": row["name"], "updated_at": row["updated_at"],
            "enabled": row.get("enabled") is None
            or bool(row.get("enabled")),
            "grant_expires_at": grant["expires_at"],
            **_expiry_fields(row, now)})
    return out


def get_for_agent(tenant_id: str, agent_id: str, name: str, requester_tenant_id=None) -> str:
    """The one place plaintext leaves the vault. Raises VaultError
    ("secret_not_granted") for ungranted AND nonexistent names alike,
    so an agent cannot probe which secrets exist."""
    # [B2] Same fail-closed requester check as list; see
    # _require_authenticated_requester for the caller contract.
    _require_authenticated_requester(tenant_id, requester_tenant_id)
    if (not valid_secret_name(name) or name in HUB_ONLY_SECRETS
            or _is_pair_record_name(name)):
        raise VaultError("secret_not_granted")
    row = db.get_granted_secret(tenant_id, name, agent_id)
    grant_expired = _grant_view(
        {"agent_id": agent_id,
         "expires_at": row.get("grant_expires_at") if row else None}
    )["expired"]
    if (row is None or _is_expired(row) or grant_expired
            or not (row.get("enabled") is None or row.get("enabled"))):
        # Expired / disabled / lapsed-temp-grant reads
        # answer exactly like ungranted/nonexistent: no existence
        # oracle, and the key stops working the moment any of
        # those states lands.
        raise VaultError("secret_not_granted")
    keys = [current_master_key(), *_old_master_keys()]
    value = _decrypt(keys, tenant_id, name, row)
    db.touch_secret_access(tenant_id, name, agent_id, now_iso())
    return value


def get_for_hub(tenant_id: str, name: str) -> str | None:
    """Plaintext for Hub-internal use only (HUB_ONLY_SECRETS).

    Returns None when the owner has not stored it yet. Any other name
    is refused: this must never become a general owner read-back path.
    No audit row per read (wake delivery reads on every send); the
    write/delete of the secret is audited by the management endpoints.
    """
    if name not in HUB_ONLY_SECRETS:
        raise VaultError("hub_only_secret")
    row = db.get_secret(tenant_id, name)
    if (row is None or _is_expired(row)
            or not (row.get("enabled") is None or row.get("enabled"))):
        return None
    keys = [current_master_key(), *_old_master_keys()]
    return _decrypt(keys, tenant_id, name, row)


def rotate(tenant_id: str) -> dict:
    """Re-encrypt every row of this tenant under its per-tenant key
    derived from the current root key (decrypting tenant-kid rows via
    derivation and old-kid rows via the raw current + old roots).
    Rows that decrypt under neither are left untouched and reported
    by name."""
    current = current_master_key()
    keys = [current, *_old_master_keys()]
    rotated, failed = 0, []
    for row in db.list_secrets(tenant_id, with_ciphertext=True):
        try:
            value = _decrypt(keys, tenant_id, row["name"], row)
        except VaultError:
            failed.append(row["name"])
            continue
        nonce, ciphertext, kid = _encrypt(
            current, tenant_id, row["name"], value)
        rotated_at = (row["updated_at"]
                      if _parse_connector_name(row["name"]) is not None
                      else now_iso())
        if db.update_secret_ciphertext(
                tenant_id, row["name"], nonce, ciphertext, kid, rotated_at,
                expected_ciphertext=row["ciphertext"]):
            rotated += 1
        else:
            # Value changed under us; the newer write already used the
            # current key (or a later rotation will catch it).
            failed.append(row["name"])
    return {"rotated": rotated, "failed": sorted(failed)}


def old_kid_count(tenant_id: str | None = None) -> int:
    """Full-table scan: rows not yet on their tenant kid. Migration
    is complete only when this counts 0 (design acceptance)."""
    return sum(
        1 for row in db.list_secret_key_ids()
        if (tenant_id is None or row["tenant_id"] == tenant_id)
        and row["key_id"] != tenant_key_id(row["tenant_id"]))


def reencrypt_old_kids() -> dict:
    """Background migration: re-encrypt every tenant holding old-kid
    rows (via rotate) until the old-kid scan counts 0. Rows that
    fail to decrypt stay old and are reported by tenant+name."""
    before = old_kid_count()
    tenants = sorted({row["tenant_id"] for row in db.list_secret_key_ids()
                      if row["key_id"] != tenant_key_id(row["tenant_id"])})
    failed = []
    for tenant_id in tenants:
        result = rotate(tenant_id)
        failed.extend(f"{tenant_id}/{name}" for name in result["failed"])
    return {"old_kid_before": before, "old_kid_after": old_kid_count(),
            "tenants": tenants, "failed": sorted(failed)}

# --- Audit S3: metadata / enabled / temp grants / per-secret
# audit. Management-only (tenant key) service
# functions behind app/routers/audit_s3_secrets.py; agent reads
# enforce the same states in get_for_agent above.

NOTE_MAX_CHARS = 2000
TAGS_MAX = 20
TAG_MAX_CHARS = 32
# PATCH sentinel: field not mentioned -> leave it. Distinct from
# None, which clears note to "" / tags to [].
METADATA_KEEP = object()


def _validate_note(note):
    if note is METADATA_KEEP:
        return None
    if note is None:
        return ""
    if not isinstance(note, str) or len(note) > NOTE_MAX_CHARS:
        raise VaultError("invalid_metadata")
    return note


def _validate_tags(tags):
    if tags is METADATA_KEEP:
        return None
    if tags is None:
        return "[]"
    if not isinstance(tags, list) or len(tags) > TAGS_MAX:
        raise VaultError("invalid_metadata")
    cleaned = []
    for tag in tags:
        if not isinstance(tag, str):
            raise VaultError("invalid_metadata")
        tag = tag.strip()
        if (not tag or len(tag) > TAG_MAX_CHARS
                or any(ord(c) < 32 for c in tag)):
            raise VaultError("invalid_metadata")
        if tag not in cleaned:
            cleaned.append(tag)
    return json.dumps(cleaned, ensure_ascii=False)


def update_metadata(tenant_id: str, name: str,
                    note=METADATA_KEEP, tags=METADATA_KEEP) -> dict:
    """PATCH note/tags without touching value, grants or expiry."""
    if not valid_secret_name(name):
        raise VaultError("invalid_secret_name")
    if note is METADATA_KEEP and tags is METADATA_KEEP:
        raise VaultError("invalid_metadata")
    note_value = _validate_note(note)
    tags_json = _validate_tags(tags)
    if not db.update_secret_metadata(
            tenant_id, name, note_value, tags_json, now_iso()):
        raise VaultError("secret_not_found")
    return _metadata_full(tenant_id, db.get_secret(tenant_id, name))


def set_enabled(tenant_id: str, name: str, enabled) -> dict:
    """Disable/enable: disabled refuses agent + Hub reads exactly
    like expired, value/grants untouched."""
    if not valid_secret_name(name):
        raise VaultError("invalid_secret_name")
    if not isinstance(enabled, bool):
        raise VaultError("invalid_enabled")
    if not db.set_secret_enabled(tenant_id, name, enabled, now_iso()):
        raise VaultError("secret_not_found")
    return _metadata_full(tenant_id, db.get_secret(tenant_id, name))


def set_grant_expiry(tenant_id: str, name: str, agent_id,
                     expires_at) -> dict:
    """One member's temporary grant: add/retime that member only.
    expires_at is an ISO timestamp or None (permanent). A past
    timestamp is accepted and simply already lapsed."""
    if not valid_secret_name(name):
        raise VaultError("invalid_secret_name")
    if name in HUB_ONLY_SECRETS:
        raise VaultError("hub_only_secret")
    if _is_pair_record_name(name):
        _counter("managed_grants_reject", tenant_id, name)
        raise VaultError("managed_secret")
    _validate_grant_agents(tenant_id, [agent_id])
    if expires_at is not None:
        parsed = _parse_iso(expires_at) \
            if isinstance(expires_at, str) else None
        if parsed is None:
            raise VaultError("invalid_grant_expiry")
        expires_at = parsed.astimezone(timezone.utc).isoformat()
    if not db.set_secret_grant_expiry(
            tenant_id, name, agent_id, expires_at, now_iso()):
        raise VaultError("secret_not_found")
    return _metadata_full(tenant_id, db.get_secret(tenant_id, name))


def remove_grant(tenant_id: str, name: str, agent_id) -> dict:
    """Revoke one member, other grants untouched."""
    if not valid_secret_name(name):
        raise VaultError("invalid_secret_name")
    if not isinstance(agent_id, str) or not agent_id:
        raise VaultError("invalid_agent_id")
    _active_row(tenant_id, name)
    if not db.remove_secret_grant(tenant_id, name, agent_id):
        raise VaultError("secret_grant_not_found")
    return _metadata_full(tenant_id, db.get_secret(tenant_id, name))


def secret_audit(tenant_id: str, name: str, limit: int = 100) -> dict:
    """Per-secret audit trail (secret.* entries for this name,
    newest first) + last successful agent take. Works for deleted
    secrets while audit entries remain; a name with neither a row
    nor entries is secret_not_found."""
    if not valid_secret_name(name):
        raise VaultError("invalid_secret_name")
    limit = max(1, min(int(limit or 100), 500))
    row = db.get_secret(tenant_id, name)
    entries = [
        e for e in db.list_audit_for_target(actor=tenant_id, target=name)
        if str(e.get("action", "")).startswith("secret.")
    ]
    if row is None and not entries:
        raise VaultError("secret_not_found")
    access = [e for e in entries if e["action"] == "secret.access"]
    last_accessed_at = row.get("last_accessed_at") if row else None
    last_accessed_by = row.get("last_accessed_by") if row else None
    if last_accessed_at is None and access:
        last = access[-1]
        last_accessed_at = last["created_at"]
        last_accessed_by = (
            (last.get("detail") or {}).get("principal") or {}
        ).get("agent_id")
    return {
        "name": name,
        "last_accessed_at": last_accessed_at,
        "last_accessed_by": last_accessed_by,
        "access_count": len(access),
        "entries": [{
            "seq": e["seq"],
            "created_at": e["created_at"],
            "action": e["action"],
            "target": e["target"],
            "detail": e.get("detail") or {},
        } for e in reversed(entries[-limit:])],
    }
