"""Tunnel connect-code routes (main.py split, move-only).

Moved verbatim from app/main.py: POST /connect-codes and
POST /connect/redeem, with their request models. No behavior
change; registry, tenant_isolation, identity, storage and
observability are imported under the same aliases main.py uses
(db, audit), so the existing monkeypatch surface keeps affecting
these routes. See docs/tunnel-connect.md and docs/code-map.md.
"""
import re
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from app import _p0_path  # noqa: F401  (repo-root octopus package on sys.path)
from app import identity
from app import observability as audit
from app import registry
from app import storage as db
from app import tenant_isolation
from app.identity import require_tenant_auth
from octopus.fleet.constants import RESERVED_AGENT_IDS

router = APIRouter()


# --- Tunnel connect codes (docs/tunnel-connect.md) ---
# The owner (tenant key, from the app) issues a one-time, short-lived
# code; the external agent redeems it over the tunnel for its own agent
# key and is Active immediately. The tenant key itself never leaves the
# owner's machine. Only hashes of code and issued key are stored.

class ConnectCodeIn(BaseModel):
    # Both optional: leave blank and the agent self-reports its name
    # (and product) when it redeems; the owner's prefill wins if given.
    agent_id: str = Field(default="", max_length=64)
    name: str = Field(default="", max_length=128)
    vendor: str = Field(default="", max_length=64)
    capabilities: list[str] = []
    # #a132nv: scopes the issued agent key will be bound to; None =
    # default explicit set (all but admin). Out-of-enum is refused
    # at creation, never silently widened.
    scopes: list[str] | None = None
    ttl_minutes: int = Field(default=15, ge=1, le=60)


class ConnectRedeemIn(BaseModel):
    code: str = Field(min_length=1, max_length=256)
    # Self-reported identity: display_name is the name the user gave
    # this agent (e.g. xuse), product the agent product (e.g. Muse).
    display_name: str = Field(default="", max_length=128)
    product: str = Field(default="", max_length=64)


@router.post("/connect-codes")
def create_connect_code(body: ConnectCodeIn, auth=Depends(require_tenant_auth)):
    agent_id = body.agent_id.strip().lower()
    if agent_id:
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", agent_id):
            raise HTTPException(status_code=400, detail="invalid_agent_id")
        if agent_id in RESERVED_AGENT_IDS:
            raise HTTPException(status_code=400, detail="reserved_agent_id")
        existing = db.get_agent(agent_id)
        if existing is not None and existing["tenant_id"] != auth["tenant_id"]:
            raise HTTPException(status_code=409, detail="agent_id_taken")
        if (existing is not None
                and existing.get("status") not in ("Active", "Unconnected")):
            # Minting for a Pending/Suspended prefilled member used to
            # succeed here, then redeem always failed 401 AND revoked
            # every unused code (storage redeem branch): the owner saw
            # a fresh code that could never work. Refuse at mint time
            # with the reason, mint nothing, revoke nothing. Pending
            # first-connect goes cancel-pending -> Unconnected -> code;
            # Suspended must pass owner re-approval first.
            raise HTTPException(
                status_code=409,
                detail=(
                    "agent_not_approved: 成员当前状态 "
                    f"{existing.get('status')}, 连接码兑换会被拒绝; "
                    "请先批准该成员再生成连接码 "
                    "(Pending 可先取消连接再重新生成, "
                    "Suspended 需重新批准)"))
    try:
        body.capabilities = registry.validate_capabilities(body.capabilities)
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid_capability")
    try:
        scopes = (tenant_isolation.validate_scopes(body.scopes)
                  if body.scopes is not None
                  else tenant_isolation.DEFAULT_AGENT_SCOPES)
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid_scope")
    if auth.get("auth_kind") == "agent" and "admin" in scopes:
        # Admin scope is owner-granted only; an admin agent must not
        # mint a connect code that propagates it to a new key.
        raise HTTPException(status_code=403,
                            detail="admin_scope_grant_forbidden")
    code = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(minutes=body.ttl_minutes)
    db.create_connect_code(
        identity.keyhash.hash_key(code), auth["tenant_id"], agent_id,
        body.name.strip(), body.vendor.strip(), body.capabilities,
        expires.isoformat(), now.isoformat(), scopes=scopes,
    )
    audit.record(auth["tenant_id"], "connect_code.create", agent_id,
                 {"ttl_minutes": body.ttl_minutes,
                  "principal": audit.principal(auth)})
    return {"code": code, "agent_id": agent_id,
            "expires_at": expires.isoformat()}


@router.post("/connect/redeem")
def redeem_connect_code(body: ConnectRedeemIn):
    # No API key: the one-time code (256-bit, <=60 min, single use) is
    # the credential. Unknown / used / expired / revoked outcomes are
    # intentionally indistinguishable so redemption does not leak code state.
    agent_key = "oct_" + secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    outcome, row = db.redeem_connect_code(
        identity.keyhash.hash_key(body.code.strip()),
        identity.keyhash.hash_key(agent_key, identity._pepper()),
        now.isoformat(), now,
        display_name=body.display_name, product=body.product,
    )
    if outcome == "agent_conflict":
        # Self-reported name collides with an existing agent (or the
        # owner-prefilled id belongs to another tenant). The code is
        # NOT spent: retry with a different name, or have the owner
        # prefill the existing agent_id to reconnect/rotate it.
        raise HTTPException(status_code=409, detail="agent_id_taken")
    if outcome == "invalid_name":
        raise HTTPException(status_code=400,
                            detail="invalid_display_name_or_product")
    if outcome != "ok":
        raise HTTPException(status_code=401, detail="invalid_connect_code")
    audit.record(row["tenant_id"], "connect_code.redeem", row["agent_id"],
                 {"principal": {"kind": "connect_code"}})
    return {"agent_id": row["agent_id"], "tenant_id": row["tenant_id"],
            "name": row["name"], "vendor": row["vendor"],
            "product": row.get("product", ""),
            "agent_key": agent_key, "status": "Active"}


@router.post("/connect-codes/cloud-env")
def issue_cloud_env_key(
    body: ConnectCodeIn,
    response: Response,
    auth=Depends(require_tenant_auth),
):
    # Owner-only one-shot issuance for remote cloud environments (e.g.
    # Settings > Environment) where a local terminal is not involved.
    # Mints and immediately redeems a connect code server-side so only
    # the peppered key hash is ever persisted on the Hub.
    if not body.agent_id.strip():
        raise HTTPException(status_code=400, detail="invalid_agent_id")
    minted = create_connect_code(body, auth)
    agent_key = "oct_" + secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    outcome, row = db.redeem_connect_code(
        identity.keyhash.hash_key(minted["code"]),
        identity.keyhash.hash_key(agent_key, identity._pepper()),
        now.isoformat(), now,
        display_name=body.name.strip(), product=body.vendor.strip(),
    )
    if outcome != "ok":
        raise HTTPException(status_code=409, detail=outcome)
    audit.record(row["tenant_id"], "connect_code.cloud_env_issue",
                 row["agent_id"], {"principal": audit.principal(auth)})
    response.headers["Cache-Control"] = "no-store"
    return {
        "agent_id": row["agent_id"],
        "tenant_id": row["tenant_id"],
        "name": row["name"],
        "vendor": row["vendor"],
        "product": row.get("product", ""),
        "agent_key": agent_key,
        "status": "Active",
        "env": {
            "FLEET_AGENT_ID": row["agent_id"],
            "FLEET_AGENT_KEY": agent_key,
        },
    }

