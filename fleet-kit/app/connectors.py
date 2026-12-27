"""Module 2 - Fleet Control Plane (Connector Registry).

Connectors are tenant-scoped. Admin enable/disable requires the caller's tenant
to own the connector. No credentials are stored -- only the auth_method name,
the endpoint, and (audit S3 reauth) a secret-vault reference NAME
(vault_ref), never a secret value.
"""
import re
import time

from app import ssrf_guard
from app.messaging import now_iso
from app import storage as db

EDITABLE_FIELDS = (
    "vendor", "api_type", "protocol_version", "sdk_version",
    "connector_version", "auth_method", "endpoint", "test_evidence",
    "known_limits",
)
# Fields that must stay non-empty when edited/imported.
REQUIRED_FIELDS = (
    "connector_id", "vendor", "api_type", "protocol_version",
    "sdk_version", "connector_version", "auth_method", "endpoint",
)
STATUSES = ("Pending", "Active", "Disabled")
# A vault reference is a NAME in the secret vault, e.g. "github-pat" or
# "team/api_key.v2". Anything that looks like a credential value (spaces,
# '=', long opaque blobs) is refused so reauth can never smuggle a secret
# into the connectors table / export bundle.
_VAULT_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,127}$")


class ConnectorNotFound(ValueError):
    pass


def register_connector(tenant_id, connector_id, vendor, api_type, protocol_version, sdk_version, connector_version, auth_method, endpoint, test_evidence="", known_limits="", vault_ref="", status="Pending"):
    existing = db.get_connector(connector_id)
    if existing:
        raise ValueError(f"connector {connector_id} already registered")
    if status not in STATUSES:
        raise ValueError(f"invalid connector status {status!r}")
    created_at = now_iso()
    db.insert_connector(connector_id, tenant_id, vendor, api_type, protocol_version, sdk_version, connector_version, auth_method, endpoint, test_evidence, known_limits, status, created_at, vault_ref=vault_ref)
    return get_connector(connector_id, tenant_id)


def get_connector(connector_id, tenant_id=None):
    row = db.get_connector(connector_id, tenant_id=tenant_id)
    if not row:
        return None
    return row


def list_connectors(tenant_id=None):
    return db.list_connectors(tenant_id=tenant_id)


def _owned(tenant_id, connector_id):
    row = db.get_connector(connector_id, tenant_id=tenant_id)
    if not row:
        raise ConnectorNotFound(f"connector {connector_id} not found")
    return row


def enable_connector(tenant_id, connector_id):
    row = db.get_connector(connector_id, tenant_id=tenant_id)
    if not row:
        raise ValueError(f"connector {connector_id} not found")
    if row["status"] not in ("Pending", "Disabled"):
        raise ValueError(f"cannot move connector {connector_id} from {row['status']} to Active")
    if not db.set_connector_status(connector_id, "Active", tenant_id=tenant_id):
        raise ValueError(f"connector {connector_id} not found")
    return get_connector(connector_id, tenant_id)


def disable_connector(tenant_id, connector_id):
    row = db.get_connector(connector_id, tenant_id=tenant_id)
    if not row:
        raise ValueError(f"connector {connector_id} not found")
    if row["status"] not in ("Pending", "Active"):
        raise ValueError(f"cannot move connector {connector_id} from {row['status']} to Disabled")
    if not db.set_connector_status(connector_id, "Disabled", tenant_id=tenant_id):
        raise ValueError(f"connector {connector_id} not found")
    return get_connector(connector_id, tenant_id)


# --- Audit S3: the 8 missing operations ---------------------------------

def delete_connector(tenant_id, connector_id):
    deleted = db.delete_connector(connector_id, tenant_id, now_iso())
    if deleted is None:
        raise ConnectorNotFound(f"connector {connector_id} not found")
    return {"deleted": True, "connector_id": connector_id}


def update_connector(tenant_id, connector_id, fields):
    """PATCH: partial edit of EDITABLE_FIELDS only."""
    _owned(tenant_id, connector_id)
    unknown = sorted(set(fields or {}) - set(EDITABLE_FIELDS))
    if unknown:
        raise ValueError(f"fields not editable: {', '.join(unknown)}")
    clean = {}
    for key, value in (fields or {}).items():
        if not isinstance(value, str):
            raise ValueError(f"{key} must be a string")
        value = value.strip()
        if key in REQUIRED_FIELDS and not value:
            raise ValueError(f"{key} must not be empty")
        clean[key] = value
    if not clean:
        raise ValueError("no fields to update")
    row = db.update_connector(connector_id, tenant_id, clean, now_iso())
    if row is None:
        raise ConnectorNotFound(f"connector {connector_id} not found")
    return row


def _probe_endpoint(endpoint, tenant_id, timeout=5.0):
    """SSRF-guarded reachability probe: validate + DNS-check via
    ssrf_guard, then TCP/TLS-connect to the pinned IP. No HTTP request
    is sent, so probing has no side effect on the remote service."""
    target = ssrf_guard.resolve_and_validate(
        endpoint, tenant_id=tenant_id, purpose="connector")
    sock = ssrf_guard.connect_validated(target, timeout=timeout)
    try:
        return {"host": target.host, "port": target.port,
                "pinned_ip": target.pinned_ip}
    finally:
        sock.close()


def test_connector(tenant_id, connector_id, probe=None):
    """Health test: probe the endpoint through ssrf_guard and persist
    the outcome in last_checked_at / last_check_status / error.
    A failed probe is a result (ok=False), not an exception."""
    row = _owned(tenant_id, connector_id)
    checked_at = now_iso()
    started = time.monotonic()
    detail = {}
    try:
        detail = (probe or _probe_endpoint)(row["endpoint"], tenant_id) or {}
        ok, error = True, ""
    except ssrf_guard.SSRFRejected as exc:
        ok, error = False, exc.reason
    except Exception as exc:  # DNS/connect/TLS failures are probe results
        ok, error = False, f"{type(exc).__name__}: {exc}"[:300]
    latency_ms = round((time.monotonic() - started) * 1000, 1)
    updated = db.record_connector_check(
        connector_id, tenant_id, "ok" if ok else "failed", error, checked_at)
    if updated is None:
        raise ConnectorNotFound(f"connector {connector_id} not found")
    return {
        "connector_id": connector_id,
        "ok": ok,
        "status": "ok" if ok else "failed",
        "error": error,
        "latency_ms": latency_ms,
        "checked_at": checked_at,
        "last_checked_at": updated["last_checked_at"],
        "host": detail.get("host", ""),
        "port": detail.get("port"),
        "connector": updated,
    }


def search_connectors(tenant_id, q="", status="", vendor="", api_type="",
                      limit=50, offset=0):
    if status and status not in STATUSES:
        raise ValueError(
            f"status must be one of {', '.join(STATUSES)}")
    rows, total = db.search_connectors(
        tenant_id, q=(q or "").strip(), status=status or "",
        vendor=vendor or "", api_type=api_type or "",
        limit=limit, offset=offset)
    return {"connectors": rows, "total": total,
            "limit": limit, "offset": offset}


def connector_history(tenant_id, connector_id, limit=50, offset=0):
    _owned(tenant_id, connector_id)
    rows, total = db.list_connector_history(
        tenant_id, connector_id, limit=limit, offset=offset)
    return {"connector_id": connector_id, "history": rows,
            "total": total, "limit": limit, "offset": offset}


def validate_vault_ref(vault_ref):
    ref = (vault_ref or "").strip()
    if not ref:
        raise ValueError("vault_ref is required (a secret-vault name)")
    if not _VAULT_REF_RE.match(ref) or ".." in ref:
        raise ValueError(
            "vault_ref must be a secret-vault reference name "
            "(letters/digits/._/-, max 128), never a secret value")
    return ref


def reauth_connector(tenant_id, connector_id, vault_ref, auth_method=None):
    """Re-point a connector at a (new) secret-vault entry. Only the
    reference name is accepted/stored; the secret value stays in the
    vault. The named entry must exist in this tenant's vault."""
    _owned(tenant_id, connector_id)
    ref = validate_vault_ref(vault_ref)
    if db.get_secret(tenant_id, ref, with_ciphertext=False) is None:
        raise ValueError(f"vault entry {ref!r} not found in this tenant")
    fields = {"vault_ref": ref}
    if auth_method is not None:
        if not isinstance(auth_method, str) or not auth_method.strip():
            raise ValueError("auth_method must not be empty")
        fields["auth_method"] = auth_method.strip()
    row = db.update_connector(
        connector_id, tenant_id, fields, now_iso(), action="reauth",
        detail={"vault_ref": ref, "fields": sorted(fields)})
    if row is None:
        raise ConnectorNotFound(f"connector {connector_id} not found")
    return row


_EXPORT_FIELDS = (
    "connector_id", "vendor", "api_type", "protocol_version",
    "sdk_version", "connector_version", "auth_method", "endpoint",
    "test_evidence", "known_limits", "status", "vault_ref",
    "created_at", "updated_at", "last_checked_at", "last_check_status",
)


def export_connectors(tenant_id):
    """Portable bundle for this tenant. Contains config + vault_ref
    names only -- no secret values exist on connector rows."""
    rows = db.list_connectors(tenant_id=tenant_id)
    return {
        "version": 1,
        "exported_at": now_iso(),
        "connectors": [
            {k: row.get(k) for k in _EXPORT_FIELDS} for row in rows],
    }


def _validate_import_item(item, index):
    if not isinstance(item, dict):
        raise ValueError(f"connectors[{index}] must be an object")
    clean = {}
    for key in REQUIRED_FIELDS + ("test_evidence", "known_limits"):
        value = item.get(key, "")
        if not isinstance(value, str):
            raise ValueError(f"connectors[{index}].{key} must be a string")
        value = value.strip()
        if key in REQUIRED_FIELDS and not value:
            raise ValueError(f"connectors[{index}].{key} is required")
        clean[key] = value
    status = item.get("status") or "Pending"
    if status not in STATUSES:
        raise ValueError(f"connectors[{index}].status is invalid")
    clean["status"] = status
    vault_ref = item.get("vault_ref") or ""
    clean["vault_ref"] = validate_vault_ref(vault_ref) if vault_ref else ""
    return clean


def import_connectors(tenant_id, items, mode="skip"):
    """Import an export bundle (or bare list). mode=skip leaves
    existing connector_ids untouched; mode=upsert overwrites their
    editable fields. Every item is validated before any write, so a
    malformed bundle imports nothing."""
    if mode not in ("skip", "upsert"):
        raise ValueError("mode must be 'skip' or 'upsert'")
    if not isinstance(items, list):
        raise ValueError("connectors must be a list")
    if len(items) > 500:
        raise ValueError("at most 500 connectors per import")
    cleaned = [_validate_import_item(item, i)
               for i, item in enumerate(items)]
    ids = [c["connector_id"] for c in cleaned]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate connector_id in import bundle")
    created, updated, skipped = [], [], []
    for item in cleaned:
        existing = db.get_connector(item["connector_id"])
        if existing is not None and existing["tenant_id"] != tenant_id:
            # connector_id is globally unique; never hijack another
            # tenant's row, and do not confirm more than the clash.
            skipped.append(item["connector_id"])
            continue
        if existing is None:
            register_connector(
                tenant_id, item["connector_id"], item["vendor"],
                item["api_type"], item["protocol_version"],
                item["sdk_version"], item["connector_version"],
                item["auth_method"], item["endpoint"],
                item["test_evidence"], item["known_limits"],
                vault_ref=item["vault_ref"], status=item["status"])
            created.append(item["connector_id"])
        elif mode == "skip":
            skipped.append(item["connector_id"])
        else:
            fields = {k: item[k] for k in EDITABLE_FIELDS}
            fields["vault_ref"] = item["vault_ref"]
            fields["status"] = item["status"]
            db.update_connector(
                item["connector_id"], tenant_id, fields, now_iso(),
                action="imported", detail={"fields": sorted(fields)})
            updated.append(item["connector_id"])
    return {"created": created, "updated": updated, "skipped": skipped,
            "created_count": len(created), "updated_count": len(updated),
            "skipped_count": len(skipped)}
