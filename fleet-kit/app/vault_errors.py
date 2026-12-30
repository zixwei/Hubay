"""Vault error -> HTTP mapping (main.py split, move-only).

Moved verbatim from app/main.py so the /secrets routes still in
main.py and the /agent/secrets routes in routers/agent_secrets.py
share one definition. See docs/code-map.md.
"""
from fastapi import HTTPException

from app import secret_vault as vault_service


_VAULT_ERROR_STATUS = {
    "invalid_secret_name": 400,
    "invalid_secret_value": 400,
    "invalid_agent_id": 400,
    "invalid_validity_days": 400,
    "unknown_agent": 400,
    "secret_value_too_large": 413,
    "secret_not_found": 404,
    "secret_not_granted": 403,
    "hub_only_secret": 400,
    # #342 connector tombstone pair write layer: monotonicity and
    # managed-record protections are client errors, never 404s that
    # would pretend the waterline record does not exist.
    "cleared_stamp_regression": 409,
    "managed_secret": 400,
    "managed_secret_expiry": 400,
    "managed_secret_delete_protected": 409,
    "managed_secret_rename_protected": 409,
    "secret_name_exists": 409,
    "secret_vault_unavailable": 503,
    "secret_decrypt_failed": 503,
}


def _vault_http(exc: vault_service.VaultError) -> HTTPException:
    code = str(exc)
    return HTTPException(
        status_code=_VAULT_ERROR_STATUS.get(code, 400), detail=code)
