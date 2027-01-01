# --- tasks router split part (move-only, 2026-12-31): tasks_list.py ---
# Verbatim segment of the former single-file routers/tasks.py
# (lines 490-670); exec'd into the facade namespace in order,
# not importable alone. See tasks.py facade + docs/code-map.md.
def _is_task_participant(task: dict, agent_id: str, messages=None) -> bool:
    """#qela9z/#axb1ea: an agent takes part in a task as its assignee,
    its creator, or the sender/recipient of one of its messages."""
    # Group chat tasks: current members only. Removed members lose
    # read/reply even as assignee or past message party; current
    # members may read and reply on any copy (Cue 403, 2026-12-20).
    if db.is_group_chat_task(task["task_id"]):
        return (agent_id == task["agent_id"]
                or db.is_group_chat_task_member(task["task_id"], agent_id))
    if agent_id in (task["agent_id"], task.get("created_by_agent_id")):
        return True
    if messages is None:
        messages = bus.list_for_task(task["task_id"])
    return any(
        agent_id in (m.get("sender_agent_id"), m.get("recipient_agent_id"))
        for m in messages
    )



def _participant_agent_ids(task: dict) -> list:
    """All parties of a task: assignee, creator, message sender/recipient.
    Clients use this to tell a true 1:1 from a shared task (ledger)."""
    ids = {task.get("agent_id"), task.get("created_by_agent_id")}
    for m in bus.list_for_task(task["task_id"]):
        ids.add(m.get("sender_agent_id"))
        ids.add(m.get("recipient_agent_id"))
    return sorted(i for i in ids if i)


def _with_participants(task: dict) -> dict:
    out = dict(task)
    out["participant_agent_ids"] = _participant_agent_ids(task)
    return out


def _with_participants_batch(tasks: list) -> list:
    """One grouped DISTINCT query for the whole page, not per task."""
    if not tasks:
        return tasks
    ids = [t["task_id"] for t in tasks
           if isinstance(t, dict)
           and isinstance(t.get("task_id"), str) and t.get("task_id")]
    parties = {tid: set() for tid in ids}
    if ids:
        marks = ",".join("?" * len(ids))
        with db.connect() as conn:
            rows = conn.execute(
                f"SELECT DISTINCT task_id, sender_agent_id,"
                f" recipient_agent_id FROM messages"
                f" WHERE task_id IN ({marks})", ids).fetchall()
        for row in rows:
            parties[row[0]].add(row[1])
            parties[row[0]].add(row[2])
    out = []
    for t in tasks:
        if not isinstance(t, dict) or not isinstance(
                t.get("task_id"), str) or not t.get("task_id"):
            out.append(t)
            continue
        item = dict(t)
        item.pop("_cursor", None)
        ids_set = parties.get(t.get("task_id"), set()) | {
            t.get("agent_id"), t.get("created_by_agent_id")}
        item["participant_agent_ids"] = sorted(i for i in ids_set if i)
        out.append(item)
    return out


def _assert_direct_console_send(task: dict, recipient_id: str) -> None:
    """409 when a console send would land in a shared task."""
    parties = set(_participant_agent_ids(task))
    parties.add(recipient_id)
    if not parties <= {"console", task["agent_id"]}:
        raise HTTPException(
            status_code=409,
            detail="task has third-party participants; "
                   "not a direct conversation",
        )

@router.get("/tasks")
def list_tasks(
    request: Request,
    group_id: str | None = None,
    project_id: str | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    before_task_id: str | None = None,
    updated_after: str | None = None,
    q: str | None = Query(default=None, max_length=200),
    auth=Depends(require_api_key),
):
    # #qela9z: tenant key sees its whole tenant; an agent credential
    # only sees tasks it participates in.
    clean_pid = (project_id or "").strip() or None
    if clean_pid is not None and auth.get("agent_id") is not None:
        proj = db.get_project(auth["tenant_id"], clean_pid)
        if not proj:
            raise HTTPException(status_code=404, detail="project not found")
        if auth["agent_id"] not in proj["member_agent_ids"]:
            raise HTTPException(status_code=403, detail="not a member of this project")
    # #jty691 D2/M2: incremental (updated_at,id) cursor, orthogonal
    # to before_task_id paging; duplicates/conflicts/malformed -> 422.
    # Deletions and visibility removals have no tombstone by design:
    # clients must full-reconcile periodically (daily / on reconnect).
    updated_cursor = None
    if updated_after is not None:
        if len(request.query_params.getlist("updated_after")) > 1:
            raise HTTPException(status_code=422,
                                detail="duplicate updated_after")
        if before_task_id is not None:
            raise HTTPException(
                status_code=422,
                detail="updated_after and before_task_id are exclusive")
        try:
            updated_cursor = traffic_service.parse_updated_cursor(
                updated_after)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
    try:
        tasks = orchestration.list_tasks(
            auth["tenant_id"], group_id=group_id,
            participant_agent_id=auth.get("agent_id"),
            project_id=clean_pid,
            limit=limit + 1 if updated_cursor else limit,
            before_task_id=before_task_id, with_cursor=True,
            updated_after=updated_cursor, query=(q or "").strip() or None,
        )
        total = orchestration.count_tasks_filtered(
            auth["tenant_id"], group_id=group_id,
            participant_agent_id=auth.get("agent_id"), project_id=clean_pid,
            query=(q or "").strip() or None)
        remaining = orchestration.count_tasks_filtered(
            auth["tenant_id"], group_id=group_id,
            participant_agent_id=auth.get("agent_id"), project_id=clean_pid,
            before_task_id=before_task_id, query=(q or "").strip() or None)
    except ValueError:
        raise HTTPException(status_code=422, detail="invalid cursor")
    if updated_cursor:
        has_more = len(tasks) > limit
        tasks = tasks[:limit]
        total = remaining = len(tasks) + (1 if has_more else 0)
        next_cursor = (traffic_service.encode_updated_cursor(
            tasks[-1].get("updated_at", ""), tasks[-1].get("task_id", ""))
            if tasks else "")
    else:
        has_more = remaining > len(tasks)
        next_cursor = tasks[0].get("_cursor", "") if has_more and tasks else ""
    for t in tasks:
        t.pop("_cursor", None)
    # Pagination contract in headers: body shape unchanged (bare list),
    # truncation is visible instead of silent.
    return JSONResponse(
        content=jsonable_encoder(_with_participants_batch(tasks)),
        headers={
            "X-Total-Count": str(total),
            "X-Has-More": "true" if has_more else "false",
            "X-Next-Cursor": next_cursor,
        })


@router.get("/tasks/counts")
def task_counts(auth=Depends(require_api_key)):
    # Latency fix: nav badge needs one number, not 200 task rows.
    # Registered before /tasks/{task_id} so "counts" is not an id.
    # Same visibility as GET /tasks (tenant whole, agent participant).
    return orchestration.count_active_tasks(
        auth["tenant_id"], participant_agent_id=auth.get("agent_id"))



@router.get("/tasks/{task_id}")
def get_task(task_id: str, auth=Depends(require_api_key)):
    task = _get_task_for_tenant(task_id, auth["tenant_id"])
    # #axb1ea: a non-participant agent gets the same 404 as an unknown
    # or cross-tenant id, so existence/title never leak.
    agent_id = auth.get("agent_id")
    if agent_id is not None and not _is_task_participant(task, agent_id):
        raise HTTPException(status_code=404, detail="task not found")
    return _with_participants(task)


