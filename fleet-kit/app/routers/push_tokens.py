"""Push device-token routes (Firebase peripheral plugin, card C).

Authenticated, tenant-isolated registration for owner-device push
tokens. The user identity comes from the credential, never the
body: a tenant/session key is the owner (user_id "owner"), an agent
key is that agent. A body user_id that disagrees is refused.

Default OFF (push_plugin_enabled): registration is a no-op that
writes nothing and says so plainly; unregister/list/status still
answer so consent withdrawal can always delete a stored row and the
settings UI can show the honest disabled state. Tokens are never
echoed back, only a truncated hash.
"""
from fastapi import APIRouter, Body, Depends, HTTPException

from app import observability as audit
from app import config, push_sender
from app.identity import require_api_key

router = APIRouter()


def _user_id(auth, body=None) -> str:
    user_id = auth.get("agent_id") or "owner"
    if isinstance(body, dict) and body.get("user_id") is not None \
            and body["user_id"] != user_id:
        raise HTTPException(status_code=403,
                            detail="user_id must match the credential")
    return user_id


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except push_sender.PushError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


@router.get("/crash/status")
def crash_status(auth=Depends(require_api_key)):
    """Owner gate for crash reporting (card E): Hub-sourced
    crash_plugin_enabled, default false. The client must treat
    any fetch failure as disabled (fail-closed)."""
    return {"enabled": bool(getattr(config, "CRASH_PLUGIN_ENABLED",
                                     False)),
            "reporter": "sentry"}


@router.get("/push/status")
def push_status(auth=Depends(require_api_key)):
    # Card D: real FCM sender, fail-closed without a vault service
    # account. Only the configured boolean is exposed, never any
    # credential material.
    from app import fcm_sender
    return {"enabled": push_sender.enabled(), "sender": "fcm",
            "credential_configured": fcm_sender.credential_configured(
                auth["tenant_id"]),
            "platforms": sorted(push_sender.PLATFORMS)}


@router.post("/push/devices", status_code=201)
def register_push_device(body: dict = Body(...),
                         auth=Depends(require_api_key)):
    user_id = _user_id(auth, body)
    result = _call(push_sender.register_token, auth["tenant_id"],
                   user_id, body.get("device_id"), body.get("platform"),
                   body.get("token"), body.get("app_version") or "")
    if result.get("registered"):
        audit.record(auth["tenant_id"], "push.device_register",
                     result["device_id"], {
                         "principal": audit.principal(auth),
                         "platform": result["platform"],
                         "token_hash": result["token_hash"],
                         "evicted_device_id":
                             result["evicted_device_id"],
                     })
    return result


@router.get("/push/devices")
def list_push_devices(auth=Depends(require_api_key)):
    return {"enabled": push_sender.enabled(),
            "devices": push_sender.list_devices(auth["tenant_id"],
                                                _user_id(auth))}


@router.delete("/push/devices/{device_id}")
def unregister_push_device(device_id: str,
                           auth=Depends(require_api_key)):
    deleted = _call(push_sender.unregister_token, auth["tenant_id"],
                    _user_id(auth), device_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="device not found")
    audit.record(auth["tenant_id"], "push.device_unregister",
                 device_id, {"principal": audit.principal(auth)})
    return {"deleted": True, "device_id": device_id}
