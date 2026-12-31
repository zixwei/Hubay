# Part of agent_connect.py (memory/identity/digest/adapter); exec'd into the facade
# namespace in order -- not importable standalone. Split
# move-only 2026-12-31; body below is verbatim original.
def cmd_memory_list(args) -> int:
    params = {}
    if args.layer:
        params["layer"] = args.layer
    if args.category:
        params["category"] = args.category
    if args.q:
        params["q"] = args.q
    if args.include_archived:
        params["include_archived"] = "true"
    path = "/memories"
    if params:
        path += "?" + urllib.parse.urlencode(params)
    status, data = request("GET", path)
    if status != 200 or args.json:
        return emit(status, data)
    entries = data.get("memories", []) if isinstance(data, dict) else []
    print(f"{len(entries)} memory entry(ies) visible to me")
    for entry in entries:
        marks = entry.get("layer", "?")
        if entry.get("status") != "active":
            marks += f"/{entry['status']}"
        if entry.get("expired"):
            marks += "/expired"
        print(f"[{marks}] {entry.get('title', '')} "
              f"({entry.get('memory_id', '')})")
    return 0


def cmd_memory_add(args) -> int:
    body = {"title": args.title, "content": args.content}
    for key, value in (("layer", args.layer), ("category", args.category),
                       ("source", args.source), ("task_id", args.task_id),
                       ("valid_until", args.valid_until)):
        if value:
            body[key] = value
    if args.important:
        body["important"] = True
    return emit(*request("POST", "/memories", body))


def cmd_memory_get(args) -> int:
    memory_id = urllib.parse.quote(args.memory_id, safe="")
    return emit(*request("GET", f"/memories/{memory_id}"))


def cmd_memory_update(args) -> int:
    body = {}
    for key, value in (("title", args.title), ("content", args.content),
                       ("category", args.category), ("source", args.source),
                       ("layer", args.layer),
                       ("valid_until", args.valid_until),
                       ("task_id", args.task_id)):
        if value is not None:
            body[key] = value
    if not body:
        print("agent_connect: nothing to update", file=sys.stderr)
        return 2
    memory_id = urllib.parse.quote(args.memory_id, safe="")
    return emit(*request("PATCH", f"/memories/{memory_id}", body))


def cmd_memory_delete(args) -> int:
    memory_id = urllib.parse.quote(args.memory_id, safe="")
    return emit(*request("DELETE", f"/memories/{memory_id}"))


def cmd_memory_revisions(args) -> int:
    memory_id = urllib.parse.quote(args.memory_id, safe="")
    return emit(*request("GET", f"/memories/{memory_id}/revisions"))


def cmd_memory_rollback(args) -> int:
    memory_id = urllib.parse.quote(args.memory_id, safe="")
    return emit(*request("POST", f"/memories/{memory_id}/rollback",
                         {"version": args.version}))


def cmd_memory_undo(args) -> int:
    memory_id = urllib.parse.quote(args.memory_id, safe="")
    body = {"op_id": args.op_id} if args.op_id else {}
    return emit(*request("POST", f"/memories/{memory_id}/undo", body))


def cmd_memory_ops(args) -> int:
    memory_id = urllib.parse.quote(args.memory_id, safe="")
    return emit(*request("GET", f"/memories/{memory_id}/ops"))


def cmd_memory_archive_task(args) -> int:
    return emit(*request("POST", "/memories/archive-task",
                         {"task_id": args.task_id,
                          "destroy": bool(args.destroy)}))


def _me():
    return urllib.parse.quote(AGENT_ID, safe="")


def cmd_identity(args) -> int:
    # Identity stored in the Hub + the packet an API instance is fed.
    return emit(*request("GET", f"/agents/{_me()}/hub-identity"))


def cmd_digest(args) -> int:
    # Daily-tier (web) batched summary; due flag + identity packet.
    return emit(*request("GET", f"/agents/{_me()}/digest"))


def cmd_digest_collect(args) -> int:
    # Claim the batch once (batched -> delivered).
    return emit(*request("POST", f"/agents/{_me()}/digest/collect"))


def cmd_adapter_result(args) -> int:
    run = urllib.parse.quote(args.run_id, safe="")
    return emit(*request("POST", f"/adapter/runs/{run}/result",
                         {"result": args.result}))


