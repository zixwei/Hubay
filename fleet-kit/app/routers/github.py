"""GitHub linkage routes (main.py split, move-only).

Moved verbatim from app/main.py: POST/GET /github/locks,
POST /github/locks/{lock_id}/release and POST /github/pr-links,
plus the GithubLockIn/GithubPrLinkIn models and _github_call
helper. No behavior change; github_link is imported under the
same alias main.py uses (github_service), so the existing
monkeypatch surface keeps affecting these routes. See
docs/code-map.md.
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import github_link as github_service
from app.identity import require_api_key

router = APIRouter()


# --- P3 GitHub native linkage (app/github_link.py, docs/github-link.md) ---
# Webhook auth is GitHub's HMAC (X-Hub-Signature-256, env secret), not an
# API key. Locks/PR-links take the usual tenant/agent keys.

class GithubLockIn(BaseModel):
    repo: str = Field(min_length=3, max_length=200)
    branch: str = Field(default="", max_length=200)
    paths: list[str] = []
    note: str = Field(default="", max_length=500)
    ttl_minutes: int | None = Field(default=None, ge=1, le=24 * 60)


class GithubPrLinkIn(BaseModel):
    repo: str = Field(min_length=3, max_length=200)
    pr_number: int = Field(ge=1)
    fleet_task_id: str | None = Field(default=None, max_length=128)
    agent_id: str | None = Field(default=None, max_length=128)
    branch: str = Field(default="", max_length=200)


def _github_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except github_service.GithubLinkError as e:
        raise HTTPException(status_code=e.status, detail=e.detail)



@router.post("/github/locks")
def github_register_lock(body: GithubLockIn,
                         auth=Depends(require_api_key)):
    """Register my repo+branch+paths edit lock; overlapping live locks
    of other agents come back as conflicts (warn, never block). Agent
    keys lock as themselves; the tenant key must name no agent -- it
    locks as 'console' only for owner-side scripts."""
    agent_id = auth.get("agent_id") or "console"
    lock, conflicts = _github_call(
        github_service.register_lock, auth["tenant_id"], agent_id,
        body.repo, body.branch, body.paths, body.note, body.ttl_minutes)
    return {"lock": lock, "conflicts": conflicts,
            "conflict_warning": (
                "已有其他成员在改同一仓库/分支/路径, 先协调再动手"
                if conflicts else None)}


@router.get("/github/locks")
def github_list_locks(repo: str | None = None,
                      auth=Depends(require_api_key)):
    return {"locks": github_service.list_locks(auth["tenant_id"], repo=repo)}


@router.post("/github/locks/{lock_id}/release")
def github_release_lock(lock_id: str, auth=Depends(require_api_key)):
    lock = github_service.release_lock(
        auth["tenant_id"], lock_id, agent_id=auth.get("agent_id"))
    if lock is None:
        raise HTTPException(status_code=404, detail="lock not found")
    return {"lock": lock}


@router.post("/github/pr-links")
def github_link_pr(body: GithubPrLinkIn, auth=Depends(require_api_key)):
    """Link a PR to its fleet task / responsible agent so webhook
    events route and a merge can close the task."""
    link = _github_call(
        github_service.link_pr, auth["tenant_id"], body.repo,
        body.pr_number, body.fleet_task_id,
        body.agent_id or auth.get("agent_id"), body.branch)
    return {"link": link}
