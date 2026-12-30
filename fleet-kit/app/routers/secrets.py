"""Secret vault routes (main.py split, move-only).

Moved verbatim from app/main.py: POST/GET /secrets,
GET /secrets/expiry/reminders, GET /secrets/{name},
POST /secrets/rotate, DELETE /secrets/{name},
PUT /secrets/{name}/rename, PUT /secrets/{name}/expiry,
PUT /secrets/{name}/grants, plus the SecretIn / SecretGrantsIn /
SecretExpiryIn / SecretRenameIn models and the _agent_id_list /
_is_lead_agent helpers (only used by these routes; main.py
re-exports them). No behavior change; db/audit/fleet_service/
vault_service are imported under the same aliases main.py uses,
so the existing monkeypatch surface keeps affecting these routes.
See docs/code-map.md.
"""
import json
import logging

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app import fleet as fleet_service
from app import observability as audit
from app import secret_vault as vault_service
from app import storage as db
from app.identity import require_api_key, require_tenant_auth
from app.vault_errors import _vault_http

logger = logging.getLogger("agent_fleet_hub")

router = APIRouter()


# Owner (tenant key) writes secrets and grants; only a granted agent,
# with its own agent credential, can read a value back. The tenant key
# never reads a sensitive value back; the detail endpoint echoes only
# allowlisted non-sensitive fields of a structured value (#r9bsit).
# Body fields are untyped on purpose: a pydantic
# 422 echoes the offending input, and a secret value must never be
# echoed in any response -- validation is manual and error details are
# fixed codes (app/secret_vault.py).

class SecretIn(BaseModel):
    name: object = None
    value: object = None
    # None = keep existing grants (create: grant nobody); a list
    # replaces the grant set.
    agent_ids: object = None
    # True = structured update: sensitive fields left blank keep the
    # stored values (#r9bsit). Only literal True counts.
    keep_sensitive_fields: object = None
    # Owner-entered validity in days. Absent = keep the running
    # expiry timer; null = never expires; a positive int restarts
    # the countdown from this write. model_fields_set tells absent
    # apart from explicit null.
    validity_days: object = None
    # Lead-agent overwrite guard: replacing an existing secret via an
    # agent credential requires literal True. Tenant admin unchanged.
    confirm_overwrite: object = None


class SecretGrantsIn(BaseModel):
    agent_ids: object = None


def _agent_id_list(raw):
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise HTTPException(status_code=400, detail="invalid_agent_id")
    return raw


def _is_lead_agent(auth) -> bool:
    """Lead determination (fail closed): the agent record's role /
    adapter permission is "lead", or the tenant's configured fleet
    lead. No record or indeterminate -> not lead."""
    agent_id = auth.get("agent_id")
    if not agent_id:
        return False
    try:
        record = db.get_agent(agent_id, tenant_id=auth["tenant_id"])
        if record is None or record.get("disconnected_at"):
            return False
        if str(record.get("role") or "").strip().lower() == "lead":
            return True
        adapter = db.get_agent_adapter(auth["tenant_id"], agent_id)
        if adapter:
            perms = adapter.get("permissions")
            if isinstance(perms, str):
                try:
                    perms = json.loads(perms)
                except ValueError:
                    perms = None
            if isinstance(perms, (list, tuple)) and any(
                    str(x).strip().lower() == "lead" for x in perms):
                return True
        return fleet_service.lead_agent_for(
            auth["tenant_id"]) == str(agent_id).strip().lower()
    except Exception:
        return False


@router.post("/secrets")
def put_secret(body: SecretIn, auth=Depends(require_api_key)):
    # Tenant admin writes as before. A lead agent (own credential) may
    # also write, with grants + audit; non-lead agents get 403.
    # Protected names (HUB_ONLY_SECRETS, connector credential /
    # tombstone / cleared) are tenant-admin only: every agent
    # principal gets 403, lead and confirm_overwrite included.
    if auth.get("agent_id") is not None:
        if vault_service.is_agent_write_protected_name(body.name):
            raise HTTPException(
                status_code=403,
                detail="protected secret name: "
                       "tenant admin credential required")
        if not _is_lead_agent(auth):
            raise HTTPException(status_code=403,
                                detail="lead credential required")
        if body.confirm_overwrite is not True and isinstance(
                body.name, str) and db.get_secret(
                    auth["tenant_id"], body.name,
                    with_ciphertext=False) is not None:
            raise HTTPException(
                status_code=409,
                detail="secret_overwrite_confirmation_required")
    elif auth.get("role") is not None and auth.get("role") != "tenant_admin":
        raise HTTPException(status_code=403,
                            detail="tenant admin credential required")
    try:
        meta, created = vault_service.put_secret(
            auth["tenant_id"], body.name, body.value,
            _agent_id_list(body.agent_ids),
            keep_sensitive_fields=body.keep_sensitive_fields is True,
            validity_days=(body.validity_days
                           if "validity_days" in body.model_fields_set
                           else vault_service.VALIDITY_KEEP))
    except vault_service.VaultError as exc:
        raise _vault_http(exc)
    audit.record(auth["tenant_id"],
                 "secret.create" if created else "secret.update",
                 meta["name"],
                 {"agent_ids": meta["agent_ids"],
                  "validity_days": meta["validity_days"],
                  "expires_at": meta["expires_at"],
                  "principal": audit.principal(auth)})
    return {**meta, "created": created}


@router.get("/secrets")
def list_secrets(auth=Depends(require_tenant_auth)):
    return vault_service.list_secrets(auth["tenant_id"])


@router.get("/secrets/expiry/reminders")
def secret_expiry_reminders(auth=Depends(require_tenant_auth)):
    # The three pre-expiry reminders (7d / 3d / 1d ahead), claimed
    # atomically so each is delivered at most once per expiry. The
    # path has two segments after /secrets so it can never shadow
    # GET /secrets/{name} for a legal secret name (names carry no
    # slash): a secret literally named "expiry-reminders" keeps its
    # detail route. The owner client fetches this on the secrets
    # page; claiming here is the delivery.
    reminders = vault_service.due_expiry_reminders(auth["tenant_id"])
    for reminder in reminders:
        try:
            audit.record(auth["tenant_id"], "secret.expiry_reminder",
                         reminder["name"],
                         {"threshold_days": reminder["threshold_days"],
                          "expires_at": reminder["expires_at"],
                          "principal": audit.principal(auth)})
        except Exception:
            # The claim already flipped the flag; failing the
            # request now would burn the reminder unseen. Deliver
            # it and log the audit loss instead.
            logger.exception(
                "failed to audit secret.expiry_reminder for %s",
                reminder["name"])
    return {"reminders": reminders}


@router.get("/secrets/{name}")
def get_secret_detail(name: str, auth=Depends(require_tenant_auth)):
    # #r9bsit: clicking a saved item shows its contents again --
    # non-sensitive fields only; a password is never sent back to the
    # management UI. Audited by name only, like every vault access.
    try:
        detail = vault_service.get_detail(auth["tenant_id"], name)
    except vault_service.VaultError as exc:
        raise _vault_http(exc)
    audit.record(auth["tenant_id"], "secret.detail_view", name,
                 {"principal": audit.principal(auth)})
    return JSONResponse(detail, headers={"Cache-Control": "no-store"})


@router.post("/secrets/rotate")
def rotate_secrets(auth=Depends(require_tenant_auth)):
    try:
        old_kid_before = vault_service.old_kid_count(auth["tenant_id"])
        result = vault_service.rotate(auth["tenant_id"])
        result = {**result,
                  "old_kid_before": old_kid_before,
                  "old_kid_after": vault_service.old_kid_count(
                      auth["tenant_id"])}
    except vault_service.VaultError as exc:
        raise _vault_http(exc)
    audit.record(auth["tenant_id"], "secret.rotate", auth["tenant_id"],
                 {"rotated": result["rotated"],
                  "failed": result["failed"],
                  "old_kid_before": result["old_kid_before"],
                  "old_kid_after": result["old_kid_after"],
                  "principal": audit.principal(auth)})
    return result


@router.delete("/secrets/{name}")
def delete_secret(name: str, auth=Depends(require_tenant_auth)):
    try:
        deleted = vault_service.delete_secret(auth["tenant_id"], name)
    except vault_service.VaultError as exc:
        raise _vault_http(exc)
    if not deleted:
        raise HTTPException(status_code=404, detail="secret_not_found")
    audit.record(auth["tenant_id"], "secret.delete", name,
                 {"principal": audit.principal(auth)})
    return {"name": name, "deleted": True}


class SecretExpiryIn(BaseModel):
    # Required in effect: a positive int restarts the countdown,
    # explicit null clears it. Absent is refused, so a client bug
    # cannot silently clear a timer the owner set.
    validity_days: object = None


class SecretRenameIn(BaseModel):
    new_name: object = None


@router.put("/secrets/{name}/rename")
def rename_secret(name: str, body: SecretRenameIn,
                  auth=Depends(require_tenant_auth)):
    try:
        meta = vault_service.rename_secret(
            auth["tenant_id"], name, body.new_name)
    except vault_service.VaultError as exc:
        raise _vault_http(exc)
    audit.record(auth["tenant_id"], "secret.rename", meta["name"],
                 {"old_name": name,
                  "principal": audit.principal(auth)})
    return meta


@router.put("/secrets/{name}/expiry")
def set_secret_expiry(name: str, body: SecretExpiryIn,
                      auth=Depends(require_tenant_auth)):
    if "validity_days" not in body.model_fields_set:
        raise HTTPException(status_code=400,
                            detail="invalid_validity_days")
    try:
        meta = vault_service.set_expiry(
            auth["tenant_id"], name, body.validity_days)
    except vault_service.VaultError as exc:
        raise _vault_http(exc)
    audit.record(auth["tenant_id"], "secret.expiry", name,
                 {"validity_days": meta["validity_days"],
                  "expires_at": meta["expires_at"],
                  "principal": audit.principal(auth)})
    return meta


@router.put("/secrets/{name}/grants")
def set_secret_grants(name: str, body: SecretGrantsIn,
                      auth=Depends(require_tenant_auth)):
    agent_ids = _agent_id_list(body.agent_ids)
    if agent_ids is None:
        raise HTTPException(status_code=400, detail="invalid_agent_id")
    try:
        meta = vault_service.set_grants(auth["tenant_id"], name, agent_ids)
    except vault_service.VaultError as exc:
        raise _vault_http(exc)
    audit.record(auth["tenant_id"], "secret.grants", name,
                 {"agent_ids": meta["agent_ids"],
                  "principal": audit.principal(auth)})
    return meta


# --- #c98gun subscription admission ---
# Body models live here, not next to ApprovalRequestBody: FastAPI resolves
