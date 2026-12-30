"""Global search route (main.py split, move-only).

Moved verbatim from app/main.py: GET /search, a 1-route prefix
(the smallest remaining handler span). No behavior change;
search is imported under the same alias main.py uses
(search_service), so the existing monkeypatch surface keeps
affecting this route.
"""
from fastapi import APIRouter, Depends, HTTPException, Query

from app import search as search_service
from app.identity import require_api_key

router = APIRouter()


@router.get("/search")
def global_search(q: str = Query(default="", max_length=200),
                  types: str | None = Query(default=None),
                  limit: int = Query(default=search_service.DEFAULT_LIMIT,
                                     ge=1, le=search_service.MAX_LIMIT),
                  auth=Depends(require_api_key)):
    """Global search over tasks (title + body), task messages,
    group-chat messages and shared files by display name (type=file).
    A tenant key searches its whole tenant; an agent key only tasks it
    participates in and group chats it is a current member of, while
    files mirror GET /files (plain tenant files for both keys, project
    materials only for current members / the tenant key) -- the
    same isolation as the read routes, so a hit can never leak a title
    or snippet the caller could not open. Blank q returns no results;
    unknown types are a 400."""
    try:
        return search_service.global_search(
            auth["tenant_id"], auth.get("agent_id"), q,
            types=types, limit=limit,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
