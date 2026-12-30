"""Shared file library routes (main.py split, move-only).

Moved verbatim from app/main.py: GET/POST /files,
POST /files/url, GET /files/{file_id},
GET /files/{file_id}/download, PATCH/DELETE /files/{file_id},
plus the WebMaterialIn model and the _file_call /
_require_file_project / _visible_file_row helpers (only used by
these routes). No behavior change; config/db/audit/shared_files
are imported under the same aliases main.py uses
(shared_file_service), so the existing monkeypatch surface keeps
affecting these routes. See docs/code-map.md.
"""
import hashlib

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app import config
from app import observability as audit
from app import shared_files as shared_file_service
from app import storage as db
from app.identity import require_api_key

router = APIRouter()


# --- Shared file library (app/shared_files.py) ---
#
# Tenant-scoped files both sides can use: the app with the tenant key,
# any Active agent with its agent key (require_api_key accepts both).
# Another tenant's file id is 404, never 403. Limits (single file
# 25 MiB, tenant 500 MiB / 1000 files, extension allowlist) are
# enforced here with Chinese errors; bytes live in the Hub data
# directory, metadata in the shared_files table.


def _file_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except shared_file_service.FileLibraryError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


def _require_file_project(auth, project_id):
    """Project materials: project must exist in tenant, agent callers
    must be members, archived projects are read-only for uploads."""
    if not project_id:
        return None
    proj = db.get_project(auth["tenant_id"], project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="project not found")
    agent_id = auth.get("agent_id")
    if agent_id is not None and agent_id not in proj["member_agent_ids"]:
        raise HTTPException(status_code=403,
                            detail="not a member of this project")
    return proj


def _visible_file_row(auth, file_id, for_delete=False, for_write=False):
    """One file row the caller may touch. Project materials keep their
    membership boundary on every sibling path (get/download/delete),
    not only upload/list: a non-member agent (incl. ex-member and
    cross-project) and an orphaned material (project deleted) are a
    404, same as a foreign tenant id, so existence does not leak.
    Archived projects are read-only: delete is 409 for member and
    owner alike. Plain tenant files stay tenant-shared."""
    row = _file_call(shared_file_service.get_file, auth["tenant_id"], file_id)
    project_id = row.get("project_id")
    if project_id:
        proj = db.get_project(auth["tenant_id"], project_id)
        agent_id = auth.get("agent_id")
        if agent_id is not None and (
                not proj or agent_id not in proj["member_agent_ids"]):
            raise HTTPException(
                status_code=404,
                detail="文件不存在或不属于当前租户")
        if (for_delete or for_write) and proj is not None \
                and proj.get("archived"):
            raise HTTPException(
                status_code=409,
                detail="project is archived and read-only; "
                       "unarchive before "
                       + ("deleting" if for_delete else "renaming"))
    return row


@router.get("/files")
def list_shared_files(project_id: str = Query(default=""),
                      auth=Depends(require_api_key)):
    """This tenant's files (newest first) + usage + the enforced limits,
    so clients render the real caps instead of hard-coding them.
    ?project_id= narrows to one project's materials."""
    _require_file_project(auth, project_id or None)
    agent_id = auth.get("agent_id")
    result = shared_file_service.list_files(
        auth["tenant_id"], project_id=project_id or None,
        agent_id=agent_id)
    if agent_id is not None and not project_id:
        # Unfiltered list for agents: plain tenant files plus materials
        # of projects the agent currently belongs to -- never other
        # projects' materials. Tenant/owner key sees all.
        member_cache = {}

        def _visible(meta):
            pid = meta.get("project_id")
            if not pid:
                return True
            if pid not in member_cache:
                proj = db.get_project(auth["tenant_id"], pid)
                member_cache[pid] = bool(
                    proj and agent_id in proj["member_agent_ids"])
            return member_cache[pid]

        result = {**result,
                  "files": [f for f in result["files"] if _visible(f)]}
    return result


@router.post("/files", status_code=201)
async def upload_shared_file(request: Request,
                             name: str = Query(default=""),
                             project_id: str = Query(default=""),
                             auth=Depends(require_api_key)):
    """Upload one file as the raw request body; the display name rides
    in ?name= and the declared type in Content-Type. The body streams
    to a temp file in the tenant directory with a hard byte counter --
    an over-limit upload is refused mid-stream (413, Chinese) and the
    temp bytes are removed, so nothing partial ever lands."""
    proj = _require_file_project(auth, project_id or None)
    if proj is not None and proj.get("archived"):
        raise HTTPException(
            status_code=409,
            detail="project is archived and read-only; unarchive before uploading")
    try:
        clean_name = shared_file_service.sanitize_filename(name)
        shared_file_service.check_extension(clean_name)
        declared = request.headers.get("content-length")
        shared_file_service.check_declared_size(
            int(declared) if declared and declared.isdigit() else None)
    except shared_file_service.FileLibraryError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)
    content_type = shared_file_service.normalize_content_type(
        request.headers.get("content-type"))
    temp_path = shared_file_service.new_upload_temp(auth["tenant_id"])
    size = 0
    digest = hashlib.sha256()
    try:
        with open(temp_path, "wb") as fh:
            async for chunk in request.stream():
                size += len(chunk)
                if size > config.FILE_MAX_BYTES:
                    raise shared_file_service.too_large(size)
                digest.update(chunk)
                fh.write(chunk)
    except shared_file_service.FileLibraryError as exc:
        temp_path.unlink(missing_ok=True)
        raise HTTPException(status_code=exc.status, detail=exc.message)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
    # Membership/archived rechecked at finalize: a long upload racing
    # a removal or archive must not land in the project.
    try:
        proj = _require_file_project(auth, project_id or None)
        if proj is not None and proj.get("archived"):
            raise HTTPException(
                status_code=409,
                detail="project is archived and read-only; "
                       "unarchive before uploading")
    except HTTPException:
        temp_path.unlink(missing_ok=True)
        raise
    meta = await run_in_threadpool(
        lambda: _file_call(
            shared_file_service.finalize_upload, auth, clean_name,
            content_type, temp_path, size, digest.hexdigest(),
            project_id=project_id or None))
    audit.record(auth["tenant_id"], "file.upload", meta["file_id"], {
        "tenant_id": auth["tenant_id"],
        "principal": audit.principal(auth),
        "name": meta["name"], "size": meta["size"],
        "content_type": meta["content_type"], "sha256": meta["sha256"],
        "project_id": meta.get("project_id"),
    })
    return meta


class WebMaterialIn(BaseModel):
    url: str = Field(..., min_length=1, max_length=2048)
    title: str = Field(default="", max_length=180)
    project_id: str = Field(default="", max_length=128)


@router.post("/files/url", status_code=201)
def create_web_material(body: WebMaterialIn,
                        auth=Depends(require_api_key)):
    """Add a web page as project material by URL. The Hub stores the
    link only and never fetches it (no SSRF); http/https, no embedded
    credentials, no local/private literal hosts."""
    proj = _require_file_project(auth, body.project_id or None)
    if proj is not None and proj.get("archived"):
        raise HTTPException(
            status_code=409,
            detail="project is archived and read-only; unarchive before uploading")
    meta = _file_call(shared_file_service.create_web_material, auth,
                      body.url, body.title, body.project_id or None)
    audit.record(auth["tenant_id"], "file.url", meta["file_id"], {
        "tenant_id": auth["tenant_id"],
        "principal": audit.principal(auth),
        "name": meta["name"], "project_id": meta.get("project_id"),
        "source_url": (meta.get("source_url") or "").split("?")[0].split("#")[0],
    })
    return meta


@router.get("/files/{file_id}")
def get_shared_file(file_id: str, auth=Depends(require_api_key)):
    return shared_file_service.public(_visible_file_row(auth, file_id))


@router.get("/files/{file_id}/download")
def download_shared_file(file_id: str, auth=Depends(require_api_key)):
    """Download by id only -- the display name never becomes a path.
    Always an attachment served as application/octet-stream with
    nosniff, whatever type was declared at upload."""
    _visible_file_row(auth, file_id)
    row, path = _file_call(
        shared_file_service.download_path, auth["tenant_id"], file_id)
    audit.record(auth["tenant_id"], "file.download", file_id, {
        "tenant_id": auth["tenant_id"],
        "principal": audit.principal(auth),
        "name": row["name"], "size": row["size"],
        "project_id": row.get("project_id"),
    })
    return FileResponse(
        path,
        media_type="application/octet-stream",
        filename=row["name"],
        headers={
            "X-Content-Type-Options": "nosniff",
            "ETag": f'"{row["sha256"]}"',
        },
    )


@router.patch("/files/{file_id}")
def rename_shared_file(file_id: str, body: dict = Body(...),
                       auth=Depends(require_api_key)):
    """Rename display metadata only. Same visibility boundary as
    get/download/delete: cross-tenant and non-member project
    materials are 404, archived project materials 409. A non-string
    name is 400 via sanitize_filename, never 422/500 (#472 pin)."""
    row = _visible_file_row(auth, file_id, for_write=True)
    meta = _file_call(
        shared_file_service.rename_file, auth["tenant_id"], file_id,
        body.get("name") if isinstance(body, dict) else "")
    audit.record(auth["tenant_id"], "file.rename", file_id, {
        "tenant_id": auth["tenant_id"],
        "principal": audit.principal(auth),
        "old_name": row["name"], "name": meta["name"],
        "project_id": meta.get("project_id"),
    })
    return meta


@router.delete("/files/{file_id}")
def delete_shared_file(file_id: str, auth=Depends(require_api_key)):
    _visible_file_row(auth, file_id, for_delete=True)
    meta = _file_call(
        shared_file_service.delete_file, auth["tenant_id"], file_id)
    audit.record(auth["tenant_id"], "file.delete", file_id, {
        "tenant_id": auth["tenant_id"],
        "principal": audit.principal(auth),
        "name": meta["name"], "size": meta["size"],
        "project_id": meta.get("project_id"),
    })
    return {"deleted": True, "file_id": file_id}
