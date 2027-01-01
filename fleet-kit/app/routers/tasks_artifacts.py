# --- tasks router split part (move-only, 2026-12-31): tasks_artifacts.py ---
# Verbatim segment of the former single-file routers/tasks.py
# (lines 1993-2142); exec'd into the facade namespace in order,
# not importable alone. See tasks.py facade + docs/code-map.md.
def _advance_workflow(task):
    """Never turns a task status request into an error: a failure here is
    logged, and the run can be re-driven with POST
    /workflow-runs/{id}/reconcile (idempotent)."""
    try:
        workflow_service.on_task_changed(task)
    except Exception:
        logger.exception("workflow advance failed for task %s", task.get("task_id"))




# Adapter routes live in app/routers/adapters.py (P2 split);
# included near app creation.


# --- T14 artifacts ---


class CreateArtifactRequest(BaseModel):
    content_type: str = Field(min_length=1)
    total_size: int = Field(ge=0)


class UploadChunkRequest(BaseModel):
    index: int = Field(ge=0)
    sha256: str = Field(min_length=1)
    size: int = Field(ge=0)
    lastChunk: bool = False
    content_type: str = Field(min_length=1)
    # Chunk bytes, base64-encoded (JSON transport; see app/artifacts.py).
    # Empty string is valid: an empty file is uploaded as one zero-byte
    # chunk (index 0, size 0, lastChunk=true).
    data: str


@router.get("/tasks/{task_id}/artifacts")
def list_task_artifacts(task_id: str, auth=Depends(require_api_key)):
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    return artifact_service.list_artifacts(task)


@router.get("/tasks/{task_id}/artifacts/{artifact_id}")
def read_task_artifact(task_id: str, artifact_id: str,
                       auth=Depends(require_api_key)):
    """Read back a COMPLETED artifact's content (base64).

    Only COMPLETED artifacts are readable: anything still UPLOADING (or
    in a failed terminal state) is 409. Cross-tenant or unknown task /
    artifact is 404, never 403."""
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    try:
        return artifact_service.read_artifact(task, artifact_id)
    except artifact_service.ArtifactNotFound:
        raise HTTPException(status_code=404, detail="artifact not found")
    except artifact_service.ArtifactNotReady:
        raise HTTPException(status_code=409, detail="artifact is not COMPLETED")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/tasks/{task_id}/artifacts", status_code=201)
def create_task_artifact(task_id: str, body: CreateArtifactRequest,
                         auth=Depends(require_api_key)):
    """Create an artifact: content-type / task_id / total size are bound here
    and cannot change afterwards."""
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    tenant_id = task["tenant_id"]
    artifact = artifact_service.create_artifact(
        task, body.content_type, body.total_size, task.get("trace_id"))
    audit.record(tenant_id, "artifact.create", artifact["artifact_id"], {
        "task_id": task_id, "tenant_id": tenant_id, "trace_id": task.get("trace_id"),
        "principal": audit.principal(auth),
        "content_type": body.content_type, "total_size": body.total_size,
    })
    return artifact


@router.post("/tasks/{task_id}/artifacts/{artifact_id}/chunks")
def upload_task_artifact_chunk(task_id: str, artifact_id: str,
                               body: UploadChunkRequest,
                               auth=Depends(require_api_key)):
    """Upload one chunk. data is the chunk bytes as base64; index runs from 0
    strictly sequential; each chunk carries its real sha256 hex, size,
    lastChunk and content-type."""
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    tenant_id = task["tenant_id"]
    try:
        artifact = artifact_service.upload_chunk(
            task, artifact_id, body.index, body.sha256, body.size,
            body.lastChunk, body.content_type, body.data)
    except artifact_service.ArtifactNotFound:
        raise HTTPException(status_code=404, detail="artifact not found")
    except artifact_service.ArtifactTerminal:
        raise HTTPException(status_code=409, detail="artifact is in terminal state")
    except ValueError as exc:
        # On integrity/sequence failure the service already moved the
        # artifact to its terminal state; record the failure event.
        current = db.get_artifact(artifact_id)
        status = current["status"] if current else "UPLOADING"
        audit.record(tenant_id, "artifact.failed", artifact_id, {
            "task_id": task_id, "tenant_id": tenant_id,
            "trace_id": task.get("trace_id"),
            "principal": audit.principal(auth),
            "artifact_status": status, "reason": str(exc),
        })
        raise HTTPException(status_code=400, detail=str(exc))
    audit.record(tenant_id, "artifact.chunk.upload", artifact_id, {
        "task_id": task_id, "tenant_id": tenant_id,
        "trace_id": task.get("trace_id"),
        "principal": audit.principal(auth),
        "index": body.index, "size": body.size, "lastChunk": body.lastChunk,
    })
    return artifact


@router.post("/tasks/{task_id}/artifacts/{artifact_id}/complete")
def complete_task_artifact(task_id: str, artifact_id: str,
                           auth=Depends(require_api_key)):
    """Finalize an artifact: COMPLETED only when the final chunk
    (lastChunk=true) has arrived and the integrity pass succeeds; otherwise
    TRANSFER_FAILED / VALIDATION_FAILED. The task's status is unaffected."""
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    tenant_id = task["tenant_id"]
    try:
        artifact = artifact_service.complete_artifact(task, artifact_id)
    except artifact_service.ArtifactNotFound:
        raise HTTPException(status_code=404, detail="artifact not found")
    except artifact_service.ArtifactTerminal:
        raise HTTPException(status_code=409, detail="artifact is in terminal state")
    except ValueError as exc:
        current = db.get_artifact(artifact_id)
        status = current["status"] if current else "UPLOADING"
        # Missing lastChunk leaves the status UPLOADING: record the failed
        # attempt, do not move the terminal state.
        audit.record(tenant_id, "artifact.failed", artifact_id, {
            "task_id": task_id, "tenant_id": tenant_id,
            "trace_id": task.get("trace_id"),
            "principal": audit.principal(auth),
            "artifact_status": status, "reason": str(exc),
        })
        raise HTTPException(status_code=400, detail=str(exc))
    audit.record(tenant_id, "artifact.complete", artifact_id, {
        "task_id": task_id, "tenant_id": tenant_id,
        "trace_id": task.get("trace_id"),
        "principal": audit.principal(auth),
        "artifact_status": artifact["status"],
        "total_size": artifact["total_size"],
    })
    return artifact
