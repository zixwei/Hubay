"""Shared memory library routes (main.py split, move-only).

Moved verbatim from app/main.py: the /memories prefix (15 routes:
GET/POST list/create, POST archive-task/import, GET export/detail,
PATCH/DELETE detail, POST confirm/reject/undo/archive/rollback,
GET ops/revisions) plus the _memory_call/_memory_audit helpers.
No behavior change; memory_store/observability/storage are imported
under the same aliases main.py uses (memory_service/audit/db), so
the existing monkeypatch surface keeps affecting these routes.
See docs/code-map.md.
"""
from fastapi import APIRouter, Body, Depends, HTTPException, Query

from app import memory_store as memory_service
from app import observability as audit
from app import storage as db
from app import tenant_isolation
from app.identity import require_api_key

router = APIRouter()


# --- Shared memory library (app/memory_store.py) ---
#
# Three layers (shared / private-default / ephemeral-per-task) with
# isolation hard-coded in the service: an agent reads the shared layer
# plus its own rows, another agent's private row is 404, and every
# agent write touching the shared layer waits as pending for the
# tenant to confirm or reject; effective writes undo in chain order
# from the write journal. The tenant key (the user in the app)
# manages every layer. Writes are signed + audited by
# id/layer/title/status/version/changed-field-names/op only --
# never content. Idempotent confirm/reject repeats change nothing
# and write no duplicate audit row.


def _memory_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except memory_service.MemoryError_ as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


def _memory_audit(auth, action, entry, changed_fields=None):
    detail = {
        "tenant_id": auth["tenant_id"],
        "principal": audit.principal(auth),
        "layer": entry.get("layer"), "title": entry.get("title"),
        "status": entry.get("status"), "version": entry.get("version"),
    }
    if changed_fields:
        detail["changed_fields"] = sorted(changed_fields)
    for key in ("op_id", "undone_op_id"):
        if entry.get(key):
            detail[key] = entry[key]
    audit.record(auth["tenant_id"], action, entry["memory_id"], detail)


@router.get("/memories")
def list_memories(layer: str = Query(default=""),
                  category: str = Query(default=""),
                  q: str = Query(default=""),
                  include_archived: bool = Query(default=False),
                  auth=Depends(require_api_key)):
    return _memory_call(
        memory_service.list_memories, auth,
        layer=layer or None, category=category or None, query=q or None,
        include_archived=include_archived)


@router.post("/memories", status_code=201)
def create_memory(body: dict = Body(...), auth=Depends(require_api_key)):
    entry = _memory_call(memory_service.create, auth, body)
    _memory_audit(auth, "memory.create", entry,
                  changed_fields=[k for k in body if k in (
                      "layer", "category", "title", "content", "source",
                      "important", "task_id", "verified_at",
                      "valid_until")])
    return entry


@router.post("/memories/archive-task")
def archive_task_memories(body: dict = Body(...),
                          auth=Depends(require_api_key)):
    task_id = str(body.get("task_id") or "").strip()
    if not task_id:
        raise HTTPException(status_code=400, detail="task_id 不能为空")
    result = _memory_call(memory_service.archive_task, auth, task_id,
                          destroy=bool(body.get("destroy")))
    audit.record(auth["tenant_id"], "memory.archive_task", task_id, {
        "tenant_id": auth["tenant_id"],
        "principal": audit.principal(auth), **result,
    })
    return result


@router.post("/memories/import")
def import_memories(body: dict = Body(...), auth=Depends(require_api_key)):
    # #a132nv restore/import matrix: the whole package is validated
    # before any write -- any tenant stamp naming another tenant, or
    # an unstamped entry whose memory_id belongs to another tenant,
    # is a unified 404 and nothing lands in the caller's tenant.
    try:
        tenant_isolation.check_import_package(
            tenant_isolation.context_from_auth(auth), body,
            db.memory_owner_tenant)
    except tenant_isolation.TenantIsolationError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail)
    result = _memory_call(memory_service.import_memories, auth, body)
    _memory_audit(auth, "memory.import", {
        "memory_id": "", "layer": str(body.get("layer") or "shared"),
        "title": f"import created={result['created']} "
                 f"updated={result['updated']} skipped={result['skipped']}",
        "status": "active", "version": 1})
    return result


@router.get("/memories/export")
def export_memories(layer: str = Query(default=""),
                    auth=Depends(require_api_key)):
    return _memory_call(memory_service.export_memories, auth,
                        layer=layer or None)


@router.get("/memories/{memory_id}")
def get_memory(memory_id: str, auth=Depends(require_api_key)):
    return _memory_call(memory_service.get, auth, memory_id)


@router.patch("/memories/{memory_id}")
def update_memory(memory_id: str, body: dict = Body(...),
                  auth=Depends(require_api_key)):
    entry = _memory_call(memory_service.update, auth, memory_id, body)
    _memory_audit(auth, "memory.update", entry,
                  changed_fields=[k for k in body if k in (
                      "layer", "category", "title", "content", "source",
                      "important", "task_id", "verified_at",
                      "valid_until")])
    return entry


@router.delete("/memories/{memory_id}")
def delete_memory(memory_id: str, auth=Depends(require_api_key)):
    entry = _memory_call(memory_service.get, auth, memory_id)
    result = _memory_call(memory_service.delete, auth, memory_id)
    _memory_audit(auth, "memory.delete", {**entry, **result})
    return result


@router.post("/memories/{memory_id}/confirm")
def confirm_memory(memory_id: str, auth=Depends(require_api_key)):
    entry = _memory_call(memory_service.confirm, auth, memory_id)
    if not entry.get("already_confirmed"):
        _memory_audit(auth, "memory.confirm", entry)
    return entry


@router.post("/memories/{memory_id}/reject")
def reject_memory(memory_id: str, auth=Depends(require_api_key)):
    entry = _memory_call(memory_service.reject, auth, memory_id)
    if not entry.get("already_rejected"):
        _memory_audit(auth, "memory.reject", entry)
    return entry


@router.post("/memories/{memory_id}/undo")
def undo_memory(memory_id: str, body: dict = Body(default={}),
                auth=Depends(require_api_key)):
    op_id = body.get("op_id") if isinstance(body, dict) else None
    if op_id is not None and not isinstance(op_id, str):
        raise HTTPException(status_code=400, detail="op_id 必须是字符串")
    before = _memory_call(memory_service.ops, auth, memory_id)
    result = _memory_call(memory_service.undo, auth, memory_id,
                          op_id=op_id or None)
    # Audit with the restored entry when there is one; undoing a
    # create removes the row, so fall back to the journal trace.
    entry = dict(result)
    if "layer" not in entry:
        last = before["ops"][-1] if before["ops"] else {}
        snap = last.get("after") or last.get("before") or {}
        entry.update({"layer": snap.get("layer"),
                      "title": snap.get("title"),
                      "status": "deleted", "version": snap.get("version")})
    _memory_audit(auth, "memory.undo", entry)
    return result


@router.get("/memories/{memory_id}/ops")
def memory_ops(memory_id: str, auth=Depends(require_api_key)):
    return _memory_call(memory_service.ops, auth, memory_id)


@router.post("/memories/{memory_id}/archive")
def archive_memory(memory_id: str, auth=Depends(require_api_key)):
    entry = _memory_call(memory_service.archive, auth, memory_id)
    _memory_audit(auth, "memory.archive", entry)
    return entry


@router.get("/memories/{memory_id}/revisions")
def memory_revisions(memory_id: str, auth=Depends(require_api_key)):
    return _memory_call(memory_service.revisions, auth, memory_id)


@router.post("/memories/{memory_id}/rollback")
def rollback_memory(memory_id: str, body: dict = Body(...),
                    auth=Depends(require_api_key)):
    version = body.get("version")
    if not isinstance(version, int):
        raise HTTPException(status_code=400, detail="version 必须是整数")
    entry = _memory_call(memory_service.rollback, auth, memory_id, version)
    _memory_audit(auth, "memory.rollback", entry)
    return entry
