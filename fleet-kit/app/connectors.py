"""Hub connector service layer for the audit-S3 routes.

The old generic registry entry points (manual register / enable /
disable) are removed; what remains is the service layer the
audit_s3_connectors router reuses: list/search, detail, patch,
delete and the SSRF-guarded health test. Connectors are
tenant-scoped. No credentials are stored -- only the auth_method
name and the endpoint, never a secret value.
"""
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
class ConnectorNotFound(ValueError):
    pass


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


# --- Audit S3: the 5 routed operations ---------------------------------

def delete_connector(tenant_id, connector_id):
    deleted = db.delete_connector(connector_id, tenant_id)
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


