"""Nexus proof routes (main.py split, move-only).

Moved verbatim from app/main.py: GET /nexus/status and
POST /nexus/proof. No behavior change; nexus_proof, storage and
observability are imported under the same aliases main.py uses
(nexus_service, db, audit), so the existing monkeypatch surface
keeps affecting these routes. See docs/code-map.md.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException

from app import nexus_proof as nexus_service
from app import observability as audit
from app import storage as db
from app.identity import require_agent_auth, require_api_key

router = APIRouter()


@router.get("/nexus/status")
def nexus_status(auth=Depends(require_api_key)):
    """Nexus proof plug-in status (Buildathon #b9f7g0): enabled /
    configured / proof recorded. Never returns the key or base URL;
    configuration comes from env/vault only (app/nexus_proof.py).
    #fnhoki: reads this tenant's registered proof when one exists."""
    return nexus_service.nexus_status(auth["tenant_id"])


@router.post("/nexus/proof")
def register_nexus_proof(body: dict, auth=Depends(require_agent_auth)):
    """#fnhoki: a connected agent registers its Nexus proof record with
    its own agent key. Restricted fields only (time/host/HTTP status/
    latency/response hash/model/proof-file sha256); a key or response
    body is refused and never stored. Same proof hash re-registered is
    idempotent; the first registration enters the audit chain."""
    try:
        record = nexus_service.validate_registration(body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    now = datetime.now(timezone.utc).isoformat()
    row, stored = db.register_nexus_proof(
        auth["tenant_id"], record, auth["agent_id"], now)
    if stored:
        audit.record(auth["tenant_id"], "nexus.proof.registered",
                     record["proof_hash"], {
                         "proof_hash": record["proof_hash"],
                         "recorded_at": record["recorded_at"],
                         "status_code": record["status_code"],
                         "latency_ms": record["latency_ms"],
                         "model": record["model"],
                         "proof_size_bytes": record["proof_size_bytes"],
                         "source_agent_id": auth["agent_id"],
                         "principal": audit.principal(auth),
                     })
    return {
        "stored": stored,
        "proof_recorded": True,
        "proof_hash": row["proof_hash"],
        "proof_at": row["recorded_at"],
        "proof_source": "registered",
        "proof_source_agent": row["source_agent_id"],
        "proof_registered_at": row["registered_at"],
    }
