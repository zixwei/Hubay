"""Agent secret-read routes (main.py split, move-only).

Moved verbatim from app/main.py: GET /agent/secrets and
GET /agent/secrets/{name}. No behavior change; secret_vault and
observability are imported under the same aliases main.py uses
(vault_service, audit), so the existing monkeypatch surface keeps
affecting these routes. The shared vault error mapping lives in
app/vault_errors.py. See docs/code-map.md.
"""
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app import observability as audit
from app import secret_vault as vault_service
from app.identity import require_agent_auth
from app.vault_errors import _vault_http

router = APIRouter()


@router.get("/agent/secrets")
def list_agent_secrets(auth=Depends(require_agent_auth)):
    return vault_service.list_for_agent(auth["tenant_id"], auth["agent_id"], requester_tenant_id=auth["tenant_id"])


@router.get("/agent/secrets/{name}")
def get_agent_secret(name: str, auth=Depends(require_agent_auth)):
    try:
        value = vault_service.get_for_agent(
            auth["tenant_id"], auth["agent_id"], name, requester_tenant_id=auth["tenant_id"])
    except vault_service.VaultError as exc:
        # 403 for ungranted and nonexistent alike (no existence oracle);
        # the denial audit records who asked for which name.
        raise _vault_http(exc)
    # Audit who took which secret name, when (entry timestamp) -- never
    # the value. Recorded before the value is returned: if the audit
    # write fails, the read fails with it (fail closed).
    audit.record(auth["tenant_id"], "secret.access", name,
                 {"principal": audit.principal(auth)})
    return JSONResponse(
        {"name": name, "value": value},
        headers={"Cache-Control": "no-store"})
