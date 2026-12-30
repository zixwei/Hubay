"""Needs-you unified queue route (main.py split, move-only).

Moved verbatim from app/main.py: GET /needs-you, a 1-route prefix
(the smallest remaining handler in the PR1 inventory). No behavior
change; room_ops is imported under the same alias main.py uses, so
the existing monkeypatch surface (main.room_ops_service.needs_you)
keeps affecting this route.
"""
from fastapi import APIRouter, Depends, Query

from app import room_ops as room_ops_service
from app.identity import require_tenant_auth

router = APIRouter()


@router.get("/needs-you")
def needs_you(limit: int = Query(default=50, ge=1, le=200),
              auth=Depends(require_tenant_auth)):
    return room_ops_service.needs_you(auth["tenant_id"], limit=limit)
