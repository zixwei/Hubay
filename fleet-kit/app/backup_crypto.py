"""Backup encryption-at-rest + scheduling helpers (#c44bys).

Slice1 (PR #378) landed consistent backup + 0600 access control and
deferred encryption-at-rest and scheduling to this card
(app/backup.py header). Encryption is AES-256-GCM via the pinned
cryptography dependency; the key comes only from the
OCTOPUS_BACKUP_ENCRYPTION_KEY env var (base64, 32 bytes) and is
never logged or returned. A set-but-invalid key fails closed.
Scheduling here is the due-check + one scheduled run (create,
encrypt when a key is configured, prune expired); the daemon loop
that calls it on a timer is deployment wiring, not claimed here.
"""
from __future__ import annotations

import base64
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

ENV_KEY = "OCTOPUS_BACKUP_ENCRYPTION_KEY"
_MAGIC = b"HUBAY-BKP-ENC1\n"
_NONCE_LEN = 12


def load_key(env=None):
    """Return the 32-byte key, None when unset; raise when invalid."""
    raw = (env if env is not None else os.environ).get(ENV_KEY, "")
    if not raw:
        return None
    try:
        key = base64.b64decode(raw, validate=True)
    except Exception as exc:
        raise ValueError("backup_encryption_key_invalid") from exc
    if len(key) != 32:
        raise ValueError("backup_encryption_key_invalid")
    return key


def encrypt_bytes(data: bytes, key: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = os.urandom(_NONCE_LEN)
    return _MAGIC + nonce + AESGCM(key).encrypt(nonce, data, _MAGIC)


def decrypt_bytes(blob: bytes, key: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not blob.startswith(_MAGIC):
        raise ValueError("backup_not_encrypted")
    nonce = blob[len(_MAGIC):len(_MAGIC) + _NONCE_LEN]
    ct = blob[len(_MAGIC) + _NONCE_LEN:]
    return AESGCM(key).decrypt(nonce, ct, _MAGIC)


def encrypt_file(src, dest=None, *, key=None, env=None) -> Path:
    key = key if key is not None else load_key(env)
    if key is None:
        raise ValueError("backup_encryption_key_missing")
    src = Path(src)
    dest = Path(dest) if dest else src.with_suffix(src.suffix + ".enc")
    dest.write_bytes(encrypt_bytes(src.read_bytes(), key))
    try:
        os.chmod(dest, 0o600)
    except OSError:
        pass
    return dest


def decrypt_file(src, dest, *, key=None, env=None) -> Path:
    key = key if key is not None else load_key(env)
    if key is None:
        raise ValueError("backup_encryption_key_missing")
    dest = Path(dest)
    dest.write_bytes(decrypt_bytes(Path(src).read_bytes(), key))
    try:
        os.chmod(dest, 0o600)
    except OSError:
        pass
    return dest


def verify_encrypted_backup(enc_path, *, key=None, env=None,
                            now=None) -> dict:
    """Verify a .db.enc backup: decrypt to a temp file, run the
    full backup.verify_backup legs against the paired manifest,
    destroy the temp plaintext either way (B3 restore path:
    decrypt_file to a staging .db, then verify/restore as usual).
    """
    import tempfile
    from app import backup as backup_service
    key = key if key is not None else load_key(env)
    if key is None:
        return {"ok": False,
                "failures": ["backup_encrypted_key_required"]}
    manifest = backup_service._load_manifest(enc_path)
    if manifest is None:
        return {"ok": False, "failures": ["manifest_missing"]}
    fd, tmp = tempfile.mkstemp(prefix="hubay-enc-verify-",
                               suffix=".db")
    os.close(fd)
    try:
        decrypt_file(enc_path, tmp, key=key)
        return backup_service.verify_backup(
            tmp, manifest=manifest, now=now)
    except Exception as exc:
        return {"ok": False,
                "failures": [f"decrypt_failed:{exc.__class__.__name__}"]}
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def backup_due(last_run_at, interval_hours, now=None) -> bool:
    """True when no run yet or the interval has elapsed."""
    if interval_hours is None or interval_hours <= 0:
        return False
    if last_run_at is None:
        return True
    now = now or datetime.now(timezone.utc)
    if isinstance(last_run_at, str):
        last_run_at = datetime.fromisoformat(last_run_at)
    # Naive ISO is read as UTC (B3), never a TypeError.
    if last_run_at.tzinfo is None:
        last_run_at = last_run_at.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now - last_run_at >= timedelta(hours=interval_hours)


def run_scheduled_backup(src_path, dest_dir, *, now=None, env=None,
                         audit_cb=None) -> dict:
    """One scheduled run: consistent backup, encrypt when a key is
    configured (plaintext removed only after the encrypted copy is
    written), then prune expired backups. Returns metadata only."""
    from app import backup as backup_service
    # Key validated BEFORE any plaintext is created (B3): a bad key
    # fails closed with nothing on disk.
    key = load_key(env)
    now = now or datetime.now(timezone.utc)
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    dest = dest_dir / f"hubay-backup-{stamp}.db"
    manifest = backup_service.create_backup(src_path, dest, now=now)
    result = {"name": dest.name, "encrypted": False,
              "sha256": manifest["sha256"],
              "created_at": manifest["created_at"]}
    if key is not None:
        enc = encrypt_file(dest, key=key)
        # Manifest travels with the encrypted file under the same
        # stem so verify/restore tooling can pair them.
        man = backup_service.manifest_path(dest)
        if man.exists():
            man.replace(backup_service.manifest_path(enc))
        dest.unlink()
        result.update(name=enc.name, encrypted=True)
    pruned = backup_service.prune_expired_backups(
        dest_dir, now=now, audit_cb=audit_cb)
    result["pruned"] = pruned
    if audit_cb is not None:
        audit_cb({"action": "backup.scheduled_run", **result})
    return result
