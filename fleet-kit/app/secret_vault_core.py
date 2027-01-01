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
