"""Ops/audit routes (main.py split, move-only).

Moved verbatim from app/main.py: /audit + /audit/verify + the
/ops/* prefix (8 routes total) plus AUDIT_PAGE_MAX (re-exported
by main.py). Same aliases as main.py (observability as audit,
traffic as traffic_service, observability.metrics as
metrics_service) so monkeypatch surface is unchanged; the only
main-global dependency, _flush_denials, was extracted verbatim
to app/denial_flush.py first. See docs/code-map.md.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse

from app import config
from app import observability as audit
from app import traffic as traffic_service
from app.denial_flush import _flush_denials
from app.identity import (require_api_key, require_operator_auth,
                          require_tenant_auth)
from app.observability import metrics as metrics_service

router = APIRouter()


AUDIT_PAGE_MAX = 1000


@router.get("/audit")
def list_audit(
    limit: int = Query(100, ge=1, le=AUDIT_PAGE_MAX),
    auth=Depends(require_api_key),
):
    # T08: audit entries are scoped to the caller's tenant (actor is the
    # tenant id). The chain itself is still verified whole in /audit/verify.
    _flush_denials()  # summaries of closed denial windows show up right away
    # Project-material membership boundary applies to audit too: a
    # non-member agent must not learn a hidden material's id/name/size
    # -- or, via short limit windows and seq gaps, the count/timing of
    # hidden file.* events. The storage query filters before LIMIT
    # and strips chain fields for agent keys; the tenant key still
    # sees the whole log with the chain.
    return audit.list_audit(limit, actor=auth["tenant_id"],
                            agent_id=auth.get("agent_id"))


@router.get("/audit/verify")
def verify_audit(auth=Depends(require_tenant_auth)):
    """Tenant admin view: is the (platform-wide) audit chain intact?

    Only {"ok": bool}. The chain spans every tenant, so counts, sequence
    numbers and hashes would reveal other tenants' activity volume; they are
    on the operator endpoint. Agent keys get 403: each call scans the whole
    log, which an agent must not be able to trigger at will.
    """
    _flush_denials()
    return {"ok": audit.verify_chain()["ok"]}


@router.get("/ops/audit/verify")
def ops_verify_audit(
    after_seq: int = Query(0, ge=0),
    anchor_hash: str | None = None,
    auth=Depends(require_operator_auth),
):
    """Operator view: full result (checked, head_seq, head_hash or
    broken_at_seq). Whole chain by default; for an incremental check pass
    after_seq plus the head_hash kept from an earlier run (never read back
    from the log). Keep checkpoints where the Hub cannot write."""
    _flush_denials()
    try:
        return audit.verify_chain(after_seq=after_seq, anchor_hash=anchor_hash)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/ops/envelope")
def ops_envelope(auth=Depends(require_operator_auth)):
    """#w7fptq B4: envelope counters (dead-letter, unknown
    field/version/event_type, payload soft-cap size buckets for
    stock p99 measurement), operator only."""
    from app.messaging.envelope_schema import counters_snapshot
    return counters_snapshot()


@router.get("/ops/metrics")
def ops_metrics(format: str = Query("prometheus"),
                auth=Depends(require_operator_auth)):
    """#yahj8m O1: operator metrics, dual format (wuse PASS).
    Label whitelist enforced in registry; no tenant/agent/task
    labels. Rendering reads process memory only, no DB query."""
    metrics_service.sync_envelope_counters()
    if format == "json":
        snap = metrics_service.REGISTRY.snapshot()
        snap["checks"] = metrics_service.PROBES.snapshot()
        return snap
    if format != "prometheus":
        raise HTTPException(status_code=400,
                            detail="format=prometheus|json")
    return PlainTextResponse(
        metrics_service.REGISTRY.render_prometheus(),
        media_type="text/plain; version=0.0.4")


@router.post("/ops/backup")
def ops_backup(auth=Depends(require_operator_auth)):
    """Operator-only consistent SQLite backup (2026-12-27 backend
    audit fix: backup.py existed with no callable entry).

    Uses the SQLite online backup API via app.backup.create_backup
    (never a bare copy of the live WAL file), then verifies sha256
    + integrity + FK + audit chain before reporting success. The
    destination is server-configured (AI_FLEET_BACKUP_DIR or
    backups/ beside the DB); callers cannot supply a path, and the
    response carries metadata only, no filesystem path. Restore is
    deliberately not an endpoint: no automatic overwrite of the
    live database."""
    from pathlib import Path as _Path

    from app import backup as backup_service

    src = _Path(config.DATABASE_PATH)
    dest_dir = _Path(config.BACKUP_DIR) if config.BACKUP_DIR \
        else src.parent / "backups"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = dest_dir / f"hubay-backup-{stamp}.db"
    try:
        manifest = backup_service.create_backup(src, dest)
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"backup failed: {exc.__class__.__name__}") from exc
    audit.record("sys:operator", "ops.backup", dest.name, {
        "sha256": manifest["sha256"],
        "tables": len(manifest["tables"]),
        "rows": sum(manifest["counts"].values()),
    })
    return {
        "ok": True,
        "name": dest.name,
        "created_at": manifest["created_at"],
        "sha256": manifest["sha256"],
        "integrity": manifest["integrity"],
        "fk": manifest["fk"],
        "audit_verify_ok": bool(
            (manifest.get("audit_verify") or {}).get("ok")),
        "tables": len(manifest["tables"]),
        "rows": sum(manifest["counts"].values()),
        "schema_version": manifest["schema_version"],
    }


@router.get("/ops/traffic")
def ops_traffic(auth=Depends(require_operator_auth)):
    """#jty691 D7/M6: per-route polling traffic counters (operator).
    Counting window = process uptime; restart resets. Removal gate
    for the temporary 64KB/s cap is in docs/06-realtime-and-limits.md.
    """
    return traffic_service.COUNTERS.snapshot()


@router.get("/ops/audit")
def ops_list_audit(
    limit: int = Query(100, ge=1, le=AUDIT_PAGE_MAX),
    actor: str | None = None,
    auth=Depends(require_operator_auth),
):
    """Operator view of the audit log across tenants, newest first. Optional
    actor filter, e.g. sys:unauthenticated for refused unauthenticated
    requests, which no tenant can read."""
    _flush_denials()
    return audit.list_audit(limit, actor=actor)



def _allowlist_body(body, *, need_expires):
    """Per-field validation for /ops/ssrf-allowlist (B5): wrong
    types are 400 with the field name, never a 500 from int()/str()
    coercion of lists/dicts/numbers."""
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="body_must_be_object")
    out = {}
    for field in ("tenant_id", "purpose", "scheme", "host"):
        value = body.get(field)
        if not isinstance(value, str) or not value.strip():
            raise HTTPException(status_code=400,
                                detail=f"{field}_required_string")
        out[field] = value.strip()
    port = body.get("port")
    if isinstance(port, bool) or not isinstance(port, int) \
            or not 1 <= port <= 65535:
        raise HTTPException(status_code=400, detail="port_required_int")
    out["port"] = port
    if need_expires:
        raw = body.get("expires_at")
        if not isinstance(raw, str) or not raw.strip():
            raise HTTPException(status_code=400,
                                detail="expires_at_required_iso")
        try:
            expires = datetime.fromisoformat(raw.strip())
        except ValueError:
            raise HTTPException(status_code=400,
                                detail="expires_at_required_iso")
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        out["expires_at"] = expires
    return out


@router.get("/ops/ssrf-allowlist")
def ops_ssrf_allowlist_list(tenant_id: str | None = None,
                            auth=Depends(require_operator_auth)):
    """Operator view of persisted SSRF allowlist entries (#kmbhva)."""
    from app import ssrf_allowlist_store as store
    from app import storage as db
    with db.connect() as conn:
        entries = store.list_entries(conn, tenant_id)
    return {"entries": [store.entry_view(e) for e in entries]}


@router.post("/ops/ssrf-allowlist")
def ops_ssrf_allowlist_add(body: dict,
                           auth=Depends(require_operator_auth)):
    """Add/replace one allowlist binding (#kmbhva). Operator auth is
    the system-admin role; guard rules (expiry <=90d, metadata
    refused, audit-before-effect) stay in app.ssrf_guard."""
    from app import ssrf_allowlist_store as store
    from app import ssrf_guard
    from app import storage as db
    fields = _allowlist_body(body, need_expires=True)
    def _audit(event):
        audit.record("sys:operator", event["action"],
                     event.get("host") or "", event)
    try:
        with db.connect() as conn:
            entry = store.add_entry(
                conn, tenant_id=fields["tenant_id"],
                purpose=fields["purpose"], scheme=fields["scheme"],
                host=fields["host"], port=fields["port"],
                expires_at=fields["expires_at"],
                actor_role="system_admin", actor="sys:operator",
                audit_cb=_audit)
    except ssrf_guard.SSRFRejected as exc:
        raise HTTPException(status_code=400, detail=exc.reason)
    return {"ok": True, "entry": store.entry_view(entry)}


@router.delete("/ops/ssrf-allowlist")
def ops_ssrf_allowlist_delete(body: dict,
                              auth=Depends(require_operator_auth)):
    """Remove one allowlist binding (#kmbhva), audited first."""
    from app import ssrf_allowlist_store as store
    from app import ssrf_guard
    from app import storage as db
    fields = _allowlist_body(body, need_expires=False)
    def _audit(event):
        audit.record("sys:operator", event["action"],
                     event.get("host") or "", event)
    try:
        with db.connect() as conn:
            removed = store.delete_entry(
                conn, tenant_id=fields["tenant_id"],
                purpose=fields["purpose"], scheme=fields["scheme"],
                host=fields["host"], port=fields["port"],
                actor="sys:operator", audit_cb=_audit)
    except ssrf_guard.SSRFRejected as exc:
        raise HTTPException(status_code=400, detail=exc.reason)
    return {"ok": True, "removed": removed}
