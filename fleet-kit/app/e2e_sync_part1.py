
ENVELOPE_VERSION = 1
KDF_NAME = "pbkdf2-sha256"
# OWASP-recommended PBKDF2-HMAC-SHA256 iteration count. Stored per
# envelope (and authenticated via AAD) so it can rise over time.
KDF_ITERATIONS = 600_000
# Hard cap accepted from an untrusted envelope, checked before any
# key derivation so a forged iter cannot hang the client. Generous
# headroom over the current default for future increases.
KDF_ITERATIONS_MAX = 2_000_000
SALT_BYTES = 16
SALT_BYTES_MAX = 64
KEY_BYTES = 32  # AES-256
NONCE_BYTES = 12  # 96-bit GCM nonce
NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
PAYLOAD_MAX_BYTES = 1024 * 1024
# Whole-envelope JSON cap enforced by store get() paths: base64 of a
# max-size payload plus metadata fits comfortably inside 2 MiB.
ENVELOPE_MAX_BYTES = 2 * 1024 * 1024
_VERSION_MAX = 2**53 - 1
_TS_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_B64_PATTERN = re.compile(r"^[A-Za-z0-9_-]*$")
_ENVELOPE_FIELDS = frozenset({"v", "ns", "id", "ver", "ts", "kdf", "nonce", "ct"})
_KDF_FIELDS = frozenset({"name", "iter", "salt"})
_PUSH_ATTEMPTS = 3
PROPFIND_MAX_BYTES = 8 * 1024 * 1024
LIST_IDS_MAX = 50_000
_BLOB_NAME_MAX_BYTES = 255


class SyncError(Exception):
    """Base class for every e2e-sync failure."""


class IntegrityError(SyncError):
    """Authentication failed: wrong key, tampering, or AAD mismatch."""


class MalformedEnvelopeError(SyncError):
    """Envelope is missing fields or has undecodable values."""


class UnsupportedVersionError(SyncError):
    """Envelope version or KDF this client does not understand."""


class RecordNotFoundError(SyncError):
    """The blob store holds no envelope for the requested record."""


class StoreError(SyncError):
    """Transport failure talking to a blob store."""


def _is_int(value) -> bool:
    # bool is an int subclass; True/False are never valid counts here.
    return isinstance(value, int) and not isinstance(value, bool)


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64d(text, field: str, max_bytes: Optional[int] = None) -> bytes:
    """Decode canonical unpadded base64url, rejecting anything else."""
    if not isinstance(text, str):
        raise MalformedEnvelopeError(f"envelope field {field} is not text")
    if max_bytes is not None and len(text) > ((max_bytes + 2) // 3) * 4:
        raise MalformedEnvelopeError(f"envelope field {field} is too large")
    if len(text) % 4 == 1 or not _B64_PATTERN.match(text):
        raise MalformedEnvelopeError(f"envelope field {field} is not base64")
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError) as exc:
        raise MalformedEnvelopeError(f"envelope field {field} is not base64") from exc
    if _b64e(raw) != text:
        # Non-canonical: padding, or non-zero trailing bits.
        raise MalformedEnvelopeError(f"envelope field {field} is not canonical base64")
    if max_bytes is not None and len(raw) > max_bytes:
        raise MalformedEnvelopeError(f"envelope field {field} is too large")
    return raw


def _safe_repr(value) -> str:
    # Never embed an unbounded or hostile repr in an error message.
    if isinstance(value, str):
        return repr(value[:64]) + ("..." if len(value) > 64 else "")
    return f"<{type(value).__name__}>"


def _bounded_int(value: int) -> str:
    # Never interpolate a raw caller/remote int into an error string:
    # str(10**5000) itself raises ValueError (the 4300-digit int-string
    # limit), which would crash the rejection path untyped. Small
    # ints print as-is; giant ones are described by bit length only.
    if value.bit_length() <= 63:
        return str(value)
    return f"<{value.bit_length()}-bit integer>"


def _check_name(value, field: str) -> str:
    if not isinstance(value, str) or len(value) > 128 or not NAME_PATTERN.match(value):
        raise MalformedEnvelopeError(f"invalid {field}: {_safe_repr(value)}")
    return value


def _check_ts(value, field: str = "ts") -> str:
    if not isinstance(value, str) or not _TS_PATTERN.match(value):
        raise MalformedEnvelopeError(f"invalid {field}: {_safe_repr(value)}")
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise MalformedEnvelopeError(f"invalid {field}: {_safe_repr(value)}") from exc
    return value


def _check_passphrase(passphrase) -> str:
    if not isinstance(passphrase, str) or not passphrase:
        raise SyncError("passphrase must be a non-empty string")
    return passphrase


def _check_salt(salt) -> bytes:
    if isinstance(salt, (bytearray, memoryview)):
        salt = bytes(salt)
    if not isinstance(salt, bytes) or not SALT_BYTES <= len(salt) <= SALT_BYTES_MAX:
        raise SyncError(f"salt must be {SALT_BYTES}-{SALT_BYTES_MAX} bytes")
    return salt


def _check_iterations(iterations) -> int:
    if not _is_int(iterations) or iterations < 1:
        raise SyncError("iterations must be a positive integer")
    if iterations > KDF_ITERATIONS_MAX:
        raise UnsupportedVersionError(
            f"kdf iterations {_bounded_int(iterations)} exceed the supported cap {KDF_ITERATIONS_MAX}"
        )
    return iterations


def new_salt() -> bytes:
    return os.urandom(SALT_BYTES)


def derive_key(passphrase: str, salt: bytes, iterations: int = KDF_ITERATIONS) -> bytes:
    """Derive the 32-byte AES-256 key from the owner's passphrase."""
    _check_passphrase(passphrase)
    salt = _check_salt(salt)
    iterations = _check_iterations(iterations)
    try:
        return hashlib.pbkdf2_hmac(
            "sha256", passphrase.encode("utf-8"), salt, iterations, dklen=KEY_BYTES
        )
    except (ValueError, TypeError, OverflowError) as exc:
        raise SyncError("key derivation failed") from exc


def _validate_payload(payload, depth: int = 0) -> None:
    if depth > 100:
        raise SyncError("payload is nested too deeply")
    if isinstance(payload, dict):
        for key, value in payload.items():
            if not isinstance(key, str):
                raise SyncError("payload object keys must be strings")
            _validate_payload(key, depth + 1)
            _validate_payload(value, depth + 1)
    elif isinstance(payload, list):
        for value in payload:
            _validate_payload(value, depth + 1)
    elif isinstance(payload, float):
        if not math.isfinite(payload):
            raise SyncError("payload numbers must be finite")
    elif isinstance(payload, str):
        # Lone surrogates (e.g. from a "\ud800" JSON escape in
        # authenticated plaintext) cannot be re-encoded as UTF-8;
        # reject them on both sides so the contract is symmetric.
        try:
            payload.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise SyncError("payload strings must be valid Unicode") from exc
    elif payload is None or isinstance(payload, bool) or _is_int(payload):
        return
    else:
        raise SyncError(f"payload contains a non-JSON value: {type(payload).__name__}")


def _aad(meta: dict) -> bytes:
    # Canonical encoding of every metadata field, so any relay-side
    # edit to routing, version, timestamp, or KDF parameters breaks
    # authentication instead of silently taking effect.
    return json.dumps(meta, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _meta_of(envelope: dict) -> dict:
    return {k: envelope[k] for k in ("v", "ns", "id", "ver", "ts", "kdf")}


def _validate_envelope(envelope) -> tuple:
    """Schema-validate an untrusted envelope before any field is used.

    Returns (salt, nonce, ct) decoded. Raises MalformedEnvelopeError /
    UnsupportedVersionError; never derives a key or builds AAD.
    """
    if not isinstance(envelope, dict):
        raise MalformedEnvelopeError("envelope is not a JSON object")
    if set(envelope) != _ENVELOPE_FIELDS:
        raise MalformedEnvelopeError(
            f"envelope fields must be exactly {sorted(_ENVELOPE_FIELDS)}"
        )
    if not _is_int(envelope["v"]):
        raise MalformedEnvelopeError("envelope v is not an integer")
    if envelope["v"] != ENVELOPE_VERSION:
        raise UnsupportedVersionError(
            f"unsupported envelope version {_bounded_int(envelope['v'])}"
        )
    _check_name(envelope["ns"], "namespace")
    _check_name(envelope["id"], "record id")
    if not _is_int(envelope["ver"]) or not 1 <= envelope["ver"] <= _VERSION_MAX:
        raise MalformedEnvelopeError("envelope ver is not a positive integer")
    _check_ts(envelope["ts"])
    kdf = envelope["kdf"]
    if not isinstance(kdf, dict) or set(kdf) != _KDF_FIELDS:
        raise MalformedEnvelopeError("envelope kdf block must have exactly name/iter/salt")
    if not isinstance(kdf["name"], str):
        raise MalformedEnvelopeError("envelope kdf name is not text")
    if kdf["name"] != KDF_NAME:
        raise UnsupportedVersionError(f"unsupported kdf {_safe_repr(kdf['name'])}")
    if not _is_int(kdf["iter"]) or kdf["iter"] < 1:
        raise MalformedEnvelopeError("envelope kdf iter is not a positive integer")
    if kdf["iter"] > KDF_ITERATIONS_MAX:
        raise UnsupportedVersionError(
            f"kdf iterations {_bounded_int(kdf['iter'])} exceed the supported cap {KDF_ITERATIONS_MAX}"
        )
    salt = _b64d(kdf["salt"], "kdf.salt", max_bytes=SALT_BYTES_MAX)
    if len(salt) < SALT_BYTES:
        raise MalformedEnvelopeError("envelope kdf salt is too short")
    nonce = _b64d(envelope["nonce"], "nonce", max_bytes=NONCE_BYTES)
    if len(nonce) != NONCE_BYTES:
        raise MalformedEnvelopeError("envelope nonce has the wrong length")
    ct = _b64d(envelope["ct"], "ct", max_bytes=PAYLOAD_MAX_BYTES + 16)
    if len(ct) < 16:  # GCM tag alone is 16 bytes
        raise MalformedEnvelopeError("envelope ct is too short")
    return salt, nonce, ct


def encrypt_record(
    passphrase: str,
    namespace: str,
    record_id: str,
    payload: dict,
    version: int,
    salt: Optional[bytes] = None,
    iterations: int = KDF_ITERATIONS,
    updated_at: Optional[str] = None,
) -> dict:
    """Encrypt one payload dict into a version-1 envelope."""
    _check_passphrase(passphrase)
    _check_name(namespace, "namespace")
    _check_name(record_id, "record id")
    if not isinstance(payload, dict):
        raise SyncError("payload must be a JSON object (dict)")
    _validate_payload(payload)
    if not _is_int(version) or not 1 <= version <= _VERSION_MAX:
        raise SyncError("version must be a positive integer")
    iterations = _check_iterations(iterations)
    if updated_at is not None:
        _check_ts(updated_at, "updated_at")
    try:
        plaintext = json.dumps(
            payload, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
    except (TypeError, ValueError, RecursionError) as exc:
        raise SyncError("payload is not JSON-serializable") from exc
    if len(plaintext) > PAYLOAD_MAX_BYTES:
        raise SyncError("payload exceeds the 1 MiB sync limit")
    salt = new_salt() if salt is None else _check_salt(salt)
    meta = {
        "v": ENVELOPE_VERSION,
        "ns": namespace,
        "id": record_id,
        "ver": version,
        "ts": updated_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "kdf": {"name": KDF_NAME, "iter": iterations, "salt": _b64e(salt)},
    }
    nonce = os.urandom(NONCE_BYTES)
    key = derive_key(passphrase, salt, iterations)
    ct = AESGCM(key).encrypt(nonce, plaintext, _aad(meta))
    return {**meta, "nonce": _b64e(nonce), "ct": _b64e(ct)}


def decrypt_record(
    passphrase: str,
    envelope: dict,
    expect_namespace: Optional[str] = None,
    expect_record_id: Optional[str] = None,
) -> dict:
    """Decrypt an envelope back to its payload dict.

    Raises UnsupportedVersionError, MalformedEnvelopeError, or
    IntegrityError; never returns partial plaintext.
    """
    _check_passphrase(passphrase)
    salt, nonce, ct = _validate_envelope(envelope)
    if expect_namespace is not None:
        _check_name(expect_namespace, "namespace")
        if envelope["ns"] != expect_namespace:
            raise IntegrityError("envelope namespace does not match the requested record")
    if expect_record_id is not None:
        _check_name(expect_record_id, "record id")
        if envelope["id"] != expect_record_id:
            raise IntegrityError("envelope record id does not match the requested record")
    key = derive_key(passphrase, salt, envelope["kdf"]["iter"])
    try:
        plaintext = AESGCM(key).decrypt(nonce, ct, _aad(_meta_of(envelope)))
    except InvalidTag as exc:
        raise IntegrityError(
            "decryption failed: wrong passphrase or tampered envelope"
        ) from exc
    try:
        payload = json.loads(
            plaintext.decode("utf-8"), object_pairs_hook=_no_duplicate_keys
        )
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise IntegrityError("decrypted payload is not valid JSON") from exc
    if not isinstance(payload, dict):
        raise IntegrityError("decrypted payload is not a JSON object")
    try:
        _validate_payload(payload)
    except SyncError as exc:
        raise IntegrityError(f"decrypted payload is invalid: {exc}") from exc
    return payload


class BlobStore(Protocol):
    """Transport-agnostic envelope storage.

    Adapters move opaque envelope JSON only; none of them ever sees a
    passphrase, a key, or plaintext. Adapters may additionally offer
    compare_and_put(namespace, record_id, envelope, expected_ct) ->
    bool, an atomic conditional write used by SyncClient.push to
    avoid silently losing a concurrent write.
    """

    def put(self, namespace: str, record_id: str, envelope: dict) -> None: ...

    def get(self, namespace: str, record_id: str) -> dict: ...

    def list_ids(self, namespace: str) -> Iterable[str]: ...


