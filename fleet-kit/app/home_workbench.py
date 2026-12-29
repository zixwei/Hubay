"""Home workbench backend (docs/home-workbench-state-source.md, #516).

Backend-first slice: the three-state home view is a pure read projection
of the single state source (fleet Task nine states + conclusion +
unresolved); no home_status field is stored and the client cannot write
the projection. Dispatch / list / detail / review reuse the existing
board state machine through app.fleet, so chat, board and home stay
different entrances to one state machine. The real home UI lands after
the preview passes; this module is the interface it will call.

Model note: LightVela deepseek-v4-pro-202606 second-read risks folded in
(idempotency must bind the payload, ETag must cover the whole payload,
If-Match must be compared server-side, 422 must list field-level
missing[]).
"""
from __future__ import annotations

import hashlib
import json

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from app import fleet as fleet_service
from app.identity import require_api_key

router = APIRouter(tags=["home-workbench"])

VIEWS = ("needs_me", "active", "done", "unknown")
VIEW_LABELS = {"needs_me": "待我定", "active": "进行中", "done": "已完成",
               "unknown": "未知"}
# The nine board states (RULES G-05). Anything else is not a state
# this surface may guess at: it lands in view=unknown (status-truth
# contract), never silently in active/进行中.
KNOWN_STATUSES = {"open", "pending_handoff", "claimed", "in_progress",
                  "blocked", "in_review", "done", "suspended", "void"}
_ACTIVE_RETURNED = {"open", "pending_handoff", "claimed", "in_progress", "blocked"}


def _norm(value):
    return value.strip().lower() if isinstance(value, str) and value.strip() else None


def _status(task) -> str:
    raw = task.get("status") if isinstance(task, dict) else getattr(task, "status", "")
    return str(getattr(raw, "value", raw) or "").strip().lower()


def _get(task, name, default=None):
    if isinstance(task, dict):
        return task.get(name, default)
    return getattr(task, name, default)


def _verdict(task) -> str:
    conclusion = _get(task, "conclusion")
    if conclusion is None:
        return ""
    verdict = conclusion.get("verdict") if isinstance(conclusion, dict) \
        else getattr(conclusion, "verdict", "")
    return str(verdict or "").strip().lower()


def derive_home_view(task, me, *, unresolved_resolvers=(), blocked_waiting=(),
                     resume_decider=None):
    """Three-state derivation, 10 rules in order, first hit wins (#516 s2).

    needs_me only when the current user personally must act; open /
    pending_handoff never auto-enter needs_me. Returns (view, reason).
    """
    me = _norm(me)
    status = _status(task)
    verdict = _verdict(task)
    if status not in KNOWN_STATUSES:
        return "unknown", "状态未知, 等最新报告"
    # 1-2: terminal
    if status == "done" and verdict == "accepted":
        return "done", "已完成, 点开看证据"
    if status == "void":
        return "done", "已作废"
    # 3-6: needs me
    resolvers = {_norm(r) for r in unresolved_resolvers if _norm(r)}
    unresolved = _get(task, "unresolved") or []
    if me and me in resolvers:
        first = str(unresolved[0])[:80] if unresolved else "未决项"
        return "needs_me", f"等你裁决: {first}"
    if status == "in_review" and me and _norm(_get(task, "reviewer")) == me:
        return "needs_me", "等你验收"
    waiting = {_norm(w) for w in blocked_waiting if _norm(w)}
    if status == "blocked" and me and me in waiting:
        return "needs_me", "卡住了, 等你处理"
    decider = _norm(resume_decider) or _norm(_get(task, "dispatcher"))
    if status == "suspended" and me and decider == me:
        return "needs_me", "已挂起, 等你定恢复或关闭"
    # 7-10: active
    if status == "done":
        if verdict == "returned":
            return "active", "已打回待重开"
        return "active", "已交付待验收确认"
    if verdict == "returned" and status in _ACTIVE_RETURNED:
        holder = _get(task, "holder") or _get(task, "assignee") or "负责人"
        suffix = ", 卡住了" if status == "blocked" else ""
        return "active", f"已打回, {holder}重做中{suffix}"
    if status == "suspended":
        return "active", f"已挂起, 等{decider or '决定人'}定恢复或关闭"
    holder = _get(task, "holder") or _get(task, "assignee")
    return "active", f"{holder}在做" if holder else "待接单"


def in_review_checklist(task, *, attempt_id=None, head=None,
                        test_evidence=None, conclusion_text=None):
    """Acceptance pre-checklist (#516 s3): missing[] of error codes.

    Checked before a home review accept; each missing item is a
    field-level code so the UI can tick items on the task row instead
    of making the reviewer dig through chat for evidence.
    """
    missing = []
    status = _status(task)
    if status not in ("claimed", "in_progress", "blocked", "in_review"):
        missing.append("IN_REVIEW_STATE_FORBIDDEN")
    current_attempt = _get(task, "current_attempt")
    if not current_attempt or (attempt_id and attempt_id != current_attempt):
        missing.append("IN_REVIEW_STALE_ATTEMPT")
    reviewer = _norm(_get(task, "reviewer"))
    holder = _norm(_get(task, "holder"))
    attempts = _get(task, "attempts") or []
    executor = None
    if attempts:
        last = attempts[-1]
        executor = _norm(last.get("role") if isinstance(last, dict)
                         else getattr(last, "role", None))
    if not reviewer:
        missing.append("IN_REVIEW_REVIEWER_REQUIRED")
    elif reviewer in (holder, executor):
        missing.append("SELF_ACCEPT_FORBIDDEN")
    criteria = _get(task, "acceptance_criteria") or []
    if not criteria or any(
            not isinstance(c, dict) or not str(c.get("text") or "").strip()
            or not str(c.get("check") or "").strip() for c in criteria):
        missing.append("IN_REVIEW_ACCEPTANCE_REQUIRED")
    deliverables = [d for d in (_get(task, "deliverables") or [])
                    if isinstance(d, str) and d.strip()]
    conclusion = _get(task, "conclusion")
    conclusion_head = ""
    if conclusion is not None:
        conclusion_head = str(
            conclusion.get("head") if isinstance(conclusion, dict)
            else getattr(conclusion, "head", "") or "").strip()
    if not deliverables and not conclusion_head:
        missing.append("IN_REVIEW_DELIVERABLE_REQUIRED")
    if conclusion_text is not None and not str(conclusion_text).strip():
        if "IN_REVIEW_DELIVERABLE_REQUIRED" not in missing:
            missing.append("IN_REVIEW_DELIVERABLE_REQUIRED")
    if not (str(head or "").strip() or conclusion_head):
        missing.append("IN_REVIEW_HEAD_REQUIRED")
    if _get(task, "unresolved"):
        missing.append("IN_REVIEW_UNRESOLVED_EXISTS")
    if test_evidence is not None and not str(test_evidence).strip():
        missing.append("IN_REVIEW_TEST_EVIDENCE_REQUIRED")
    return missing


def etag_for(payload) -> str:
    from app.status_truth import stable_for_etag
    canonical = json.dumps(stable_for_etag(payload),
                           ensure_ascii=False, sort_keys=True,
                           separators=(",", ":"), default=str)
    return '"' + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32] + '"'


def dispatch_task_id(tenant_id: str, idempotency_key: str) -> str:
    digest = hashlib.sha256(
        f"{tenant_id}\0{idempotency_key}".encode("utf-8")).hexdigest()
    return f"home-{digest[:16]}"


def _task_context(board, task):
    """Resolvers/waiting derived from questions + action cards on the board."""
    unresolved_resolvers, blocked_waiting = [], []
    for q in board.questions.values():
        if q.resolution:
            continue
        if (q.attempt_id or "").partition("#")[0] != task.id:
            continue
        if q.resolver:
            unresolved_resolvers.append(q.resolver)
            if task.snapshot.blocker == q.id:
                blocked_waiting.append(q.resolver)
    for card in board.cards.values():
        if str(getattr(card.status, "value", card.status)) != "pending":
            continue
        if (card.attempt_id or "").partition("#")[0] == task.id and card.confirmer:
            blocked_waiting.append(card.confirmer)
    return unresolved_resolvers, blocked_waiting


def home_task_view(board, task, me, tenant_id=None, now=None):
    from app.status_truth import truth_envelope
    resolvers, waiting = _task_context(board, task)
    view, reason = derive_home_view(
        task, me, unresolved_resolvers=resolvers, blocked_waiting=waiting)
    snapshot = task.snapshot
    progress = ""
    if snapshot.done:
        progress = str(snapshot.done[-1])[:120]
    elif snapshot.next_steps:
        progress = str(snapshot.next_steps[0])[:120]
    updated = snapshot.updated_at
    # Status-truth envelope: generation is the server task version,
    # scope is tenant+task (switching tenant never inherits this
    # card's state), as_of is the snapshot time. A missing as_of is
    # freshness=unknown -- the card still shows its board state,
    # but no surface may call it fresh or invent a time.
    truth = truth_envelope(
        state=task.status.value, as_of=updated, tenant_id=tenant_id,
        subject_type="task", subject_id=task.id,
        generation=task.version or None, source="board", now=now,
        stale_after_seconds=None)
    return {
        "task_id": task.id,
        "title": task.title,
        "view": view,
        "view_label": VIEW_LABELS[view],
        "reason": reason,
        "hidden_by_default": task.status.value == "void",
        "status": task.status.value,
        "holder": task.holder,
        "assignee": task.assignee,
        "reviewer": task.reviewer,
        "dispatcher": task.dispatcher,
        "progress": progress,
        "conclusion": ({"verdict": task.conclusion.verdict,
                        "head": task.conclusion.head,
                        "by": task.conclusion.by}
                       if task.conclusion else None),
        "version": task.version,
        # Acceptance zone (#516 s3): list cards carry the same
        # checklist verdict the detail/review paths enforce, so the
        # UI can tick missing items and hold one-click accept
        # before the click instead of only learning from a 422.
        # Non-review cards carry [] (checklist only gates accept).
        "checklist_missing": (in_review_checklist(task)
                              if task.status.value == "in_review" else []),
        "updated_at": updated.isoformat() if updated else None,
        "truth": truth,
    }


class HomeDispatchIn(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    assignee: str | None = Field(default=None, max_length=128)
    reviewer: str | None = Field(default=None, max_length=128)
    attachments: list[str] = Field(default_factory=list, max_length=20)


class HomeReviewIn(BaseModel):
    verdict: str = Field(pattern=r"^(accepted|returned)$")
    reason: str = Field(default="", max_length=2000)
    head: str | None = Field(default=None, max_length=128)
    test_evidence: str | None = Field(default=None, max_length=2000)


def _require_idempotency_key(key):
    if not key or not key.strip():
        raise HTTPException(status_code=422, detail={
            "code": "IDEMPOTENCY_KEY_REQUIRED",
            "missing": ["Idempotency-Key"]})
    return key.strip()


@router.post("/home/tasks", status_code=201)
def home_dispatch(body: HomeDispatchIn, request: Request,
                  auth=Depends(require_api_key),
                  idempotency_key: str | None = Header(default=None)):
    key = _require_idempotency_key(idempotency_key)
    tenant_id = auth["tenant_id"]
    task_id = dispatch_task_id(tenant_id, key)
    board = fleet_service.read_board(tenant_id)
    existing = board.tasks.get(task_id)
    if existing is not None:
        # Replay: same key returns the first result, never a second card.
        # A changed payload under the same key is a conflict, not a
        # silent second dispatch (LightVela second-read risk 2).
        if not existing.instruction.text.startswith(body.text.strip()):
            raise HTTPException(status_code=409, detail={
                "code": "IDEMPOTENCY_KEY_PAYLOAD_MISMATCH",
                "task_id": task_id})
        view = home_task_view(board, existing, fleet_service.role_of(auth), tenant_id)
        return JSONResponse(status_code=200, content={**view, "replayed": True})
    title = body.text.strip().splitlines()[0][:200]
    instruction_text = body.text.strip()
    if body.attachments:
        instruction_text += "\n附件: " + ", ".join(body.attachments)
    me = fleet_service.role_of(auth)
    instruction = ({"text": instruction_text, "kind": "original",
                    "source": "user"} if me in ("user", "owner") else
                   {"text": instruction_text, "kind": "relay", "source": me})
    try:
        # Six-field gate is all-or-none; home dispatch supplies the
        # default deliverable/criteria/non-goals so a one-line owner
        # dispatch still creates a checkable card (amendable later).
        task = fleet_service.add_task(
            tenant_id, auth, task_id, title,
            reviewer=body.reviewer, assignee=body.assignee,
            instruction=instruction,
            deliverables=["交付物链接/文件/截图"],
            acceptance_criteria=[{"text": "按派活要求完成",
                                  "check": "验收人核对交付物证据"}],
            non_goals=[{"text": "不做派活外事项",
                        "judge": "交付范围与派活一致"}])
    except fleet_service.FleetNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:  # FleetError/ValueError -> 422, never 500
        raise HTTPException(status_code=422, detail=str(exc))
    board = fleet_service.read_board(tenant_id)
    view = home_task_view(board, board.tasks.get(task_id, task),
                          fleet_service.role_of(auth), tenant_id)
    return {**view, "replayed": False}


@router.get("/home/tasks")
def home_list(request: Request, auth=Depends(require_api_key),
              view: str | None = Query(default=None),
              include_void: bool = Query(default=False),
              cursor: str | None = Query(default=None),
              limit: int = Query(default=50, ge=1, le=200)):
    if view is not None and view not in VIEWS:
        raise HTTPException(status_code=422, detail={
            "code": "HOME_VIEW_INVALID", "missing": ["view"]})
    board = fleet_service.read_board(auth["tenant_id"])
    me = fleet_service.role_of(auth)
    items = [home_task_view(board, t, me, auth["tenant_id"])
             for t in board.tasks.values()]
    if not include_void:
        items = [i for i in items if not i["hidden_by_default"]]
    if view:
        items = [i for i in items if i["view"] == view]
    # needs_me longest-waiting first (oldest updated_at first); the rest
    # newest first. task_id tiebreak keeps cursor paging stable.
    items.sort(key=lambda i: (i["updated_at"] or "", i["task_id"]),
               reverse=(view != "needs_me"))
    if cursor:
        ids = [i["task_id"] for i in items]
        if cursor in ids:
            items = items[ids.index(cursor) + 1:]
    page, rest = items[:limit], items[limit:]
    payload = {"view": view, "items": page,
               "next_cursor": page[-1]["task_id"] if rest and page else None,
               "counts": {v: sum(1 for i in items if i["view"] == v)
                          for v in VIEWS}}
    etag = etag_for(payload)
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag})
    return JSONResponse(content=payload, headers={"ETag": etag})


@router.get("/home/tasks/{task_id}")
def home_detail(task_id: str, request: Request, auth=Depends(require_api_key)):
    board = fleet_service.read_board(auth["tenant_id"])
    task = board.tasks.get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"unknown task {task_id}")
    me = fleet_service.role_of(auth)
    payload = {
        **home_task_view(board, task, me, auth["tenant_id"]),
        "deliverables": [d for d in task.deliverables if isinstance(d, str)],
        "acceptance_criteria": [dict(c) for c in task.acceptance_criteria
                                if isinstance(c, dict)],
        "unresolved": list(task.unresolved),
        "checklist_missing": in_review_checklist(task),
        "attempts": [{"attempt_id": a.id, "role": a.role,
                      "status": a.status.value} for a in task.attempts],
    }
    etag = etag_for(payload)
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag})
    return JSONResponse(content=payload, headers={"ETag": etag})


@router.post("/home/tasks/{task_id}/review")
def home_review(task_id: str, body: HomeReviewIn, request: Request,
                auth=Depends(require_api_key),
                idempotency_key: str | None = Header(default=None),
                if_match: str | None = Header(default=None)):
    _require_idempotency_key(idempotency_key)
    if body.verdict == "returned" and not body.reason.strip():
        raise HTTPException(status_code=422, detail={
            "code": "RETURN_REASON_REQUIRED", "missing": ["reason"]})
    tenant_id = auth["tenant_id"]
    board = fleet_service.read_board(tenant_id)
    task = board.tasks.get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"unknown task {task_id}")
    me = fleet_service.role_of(auth)
    # Idempotent replay: the same verdict already landed; return current
    # state instead of re-applying (board would reject a second review).
    if task.conclusion and task.conclusion.verdict == body.verdict and (
            (body.verdict == "accepted" and task.status.value == "done")
            or (body.verdict == "returned" and task.status.value != "in_review")):
        view = home_task_view(board, task, me, tenant_id)
        return {**view, "replayed": True}
    if if_match is not None and if_match.strip().strip('"') not in (
            str(task.version), etag_for(
                home_task_view(board, task, me, tenant_id)).strip('"')):
        raise HTTPException(status_code=409, detail={
            "code": "VERSION_CONFLICT", "version": task.version,
            "etag": etag_for(home_task_view(board, task, me, tenant_id))})
    if body.verdict == "accepted":
        missing = in_review_checklist(
            task, head=body.head, test_evidence=body.test_evidence)
        # Legacy cards delivered before the checklist existed may lack
        # criteria/deliverables/head; those stay reviewable on the fleet
        # path, but the home accept enforces the checklist (#516 s3).
        if missing:
            raise HTTPException(status_code=422, detail={
                "code": missing[0], "missing": missing})
    try:
        fleet_service.review(tenant_id, auth, task_id,
                             body.verdict == "accepted", body.reason,
                             head=body.head)
    except fleet_service.FleetNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        text = str(exc)
        status = 403 if "may complete" in text or "own task" in text else 409
        raise HTTPException(status_code=status, detail=text)
    board = fleet_service.read_board(tenant_id)
    view = home_task_view(board, board.tasks[task_id], me, tenant_id)
    return {**view, "replayed": False}
