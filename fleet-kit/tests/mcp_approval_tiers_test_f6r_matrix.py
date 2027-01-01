def test_f6r_residual_surrogate_variant_matrix(hub):
    # Sibling variants of F6r-residual: every envelope field, direct
    # bus/storage entry (remote-MCP recipient, republish), group-chat
    # text, MCP status reason, stored group poison. None may 500 or
    # persist a raw lone surrogate; degradation is U+FFFD, valid
    # pairs combine.
    lone, low, fffd = "\ud800", "\udc00", "\ufffd"
    pair = "\ud83d\ude00"  # valid pair -> U+1F600

    def raw_post(path, headers, payload):
        return hub.post(path, headers={**headers,
                                       "Content-Type": "application/json"},
                        content=json.dumps(payload).encode("utf-8"))

    # Envelope normalization: all string fields, not just payload.
    from app.messaging import build_envelope
    env = build_envelope(
        tenant_id=f"t{lone}", sender_agent_id=f"s{lone}",
        recipient_agent_id=f"r{low}", task_id=f"k{lone}",
        event_type=f"e{lone}", payload={"text": f"a{pair}b{lone}"},
        context_id=f"c{lone}", correlation_id=f"co{lone}",
        protocol=f"p{lone}", protocol_version=f"v{lone}",
        client_idempotency_key=f"i{lone}", trace_id=f"tr{lone}",
        level=f"normal{lone}")
    blob = json.dumps(env, ensure_ascii=False).encode("utf-8")
    assert fffd.encode("utf-8") in blob
    assert env["payload"]["text"] == "a\U0001f600b" + fffd
    for field in ("tenant_id", "sender_agent_id", "recipient_agent_id",
                  "task_id", "event_type", "context_id", "protocol",
                  "level"):
        assert lone not in env[field] and low not in env[field], field

    # Direct storage entry with a poisoned envelope (republish /
    # remote-MCP recipient shape): stored degraded, reads clean.
    r = hub.post("/tasks", headers=ADMIN, json={
        "agent_id": "muse", "title": "f6r variant host", "level": "normal"})
    assert r.status_code == 200, r.text
    task_id = r.json()["task_id"]
    poison = build_envelope(
        tenant_id="tenant-a", sender_agent_id="muse",
        recipient_agent_id="wuse", task_id=task_id,
        event_type="reply", payload={"text": "seed"})
    poison.update({
        "sender_agent_id": f"muse{lone}",
        "recipient_agent_id": f"wuse{low}",
        "event_type": f"reply{lone}",
        "payload": {"text": f"direct{lone}poison",
                    f"k{lone}": [f"v{low}"]},
        "idempotency_key": f"direct{lone}key",
    })
    assert storage.insert_message(poison) is True
    assert lone not in poison["sender_agent_id"]  # caller dict cleaned
    listed = storage.list_messages(task_id)
    texts = [m["payload"].get("text") for m in listed]
    assert f"direct{fffd}poison" in texts
    r = hub.get(f"/tasks/{task_id}/messages", headers=ADMIN)
    assert r.status_code == 200, r.text

    def raw_call(name, arguments):
        r = hub.post("/mcp", headers={**MUSE,
                                     "Content-Type": "application/json"},
                     content=json.dumps({
                         "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                         "params": {"name": name,
                                    "arguments": arguments}}).encode())
        assert r.status_code == 200, r.text
        result = r.json()["result"]
        return result["isError"], json.loads(result["content"][0]["text"])

    # Remote-MCP send_message: surrogate text/event/recipient.
    err, payload = raw_call("send_message", {
        "recipient_agent_id": f"wuse{lone}", "task_id": task_id,
        "text": f"mcp{lone}text", "event_type": f"reply{low}"})
    assert err is False, payload
    assert payload["data"]["message"]["payload"]["text"] == f"mcp{fffd}text"
    r = hub.get(f"/tasks/{task_id}/messages", headers=ADMIN)
    assert r.status_code == 200, r.text

    # Remote-MCP update_task_status: surrogate reason on cancel.
    r = hub.post("/tasks", headers=MUSE_REST, json={
        "agent_id": "muse", "title": "f6r variant mcp cancel"})
    assert r.status_code == 200, r.text
    mcp_cancel_id = r.json()["task_id"]
    err, payload = raw_call("update_task_status", {
        "task_id": mcp_cancel_id, "status": "cancelled",
        "reason": f"mcp{lone}stop"})
    # CONFIRM tier may refuse ungranted; either way never a codec error.
    if err:
        assert "surrogate" not in json.dumps(payload).lower(), payload
    else:
        assert payload["data"]["task"]["failure_reason"] == f"mcp{fffd}stop"

    # Failed (not just cancelled) status reason, tenant key.
    r = hub.post("/tasks", headers=ADMIN, json={
        "agent_id": "wuse", "title": "f6r variant failed",
        "level": "normal"})
    assert r.status_code == 200, r.text
    failed_id = r.json()["task_id"]
    r = raw_post(f"/tasks/{failed_id}/status", ADMIN, {
        "status": "working"})
    assert r.status_code == 200, r.text
    r = raw_post(f"/tasks/{failed_id}/status", ADMIN, {
        "status": "failed", "reason": f"boom{low}here"})
    assert r.status_code == 200, r.text
    assert r.json()["failure_reason"] == f"boom{fffd}here"

    # Group-chat message text + mention surrogate: stored degraded,
    # timeline/read paths stay 200. Stored poison row also tolerated.
    gc = hub.post("/group-chats", headers=ADMIN, json={
        "name": "f6r-room", "agent_ids": ["muse", "wuse"],
        "client_idempotency_key": "gc-f6r-1"})
    assert gc.status_code == 200, gc.text
    chat_id = gc.json()["chat_id"]
    r = raw_post(f"/group-chats/{chat_id}/messages", ADMIN, {
        "text": f"group{lone}hi", "mentions": ["wuse"],
        "client_idempotency_key": "gm-f6r-1"})
    assert r.status_code == 200, r.text
    assert r.json()["text"] == f"group{fffd}hi"
    # Pattern-constrained client key: typed 422, never 500.
    r = raw_post(f"/group-chats/{chat_id}/messages", ADMIN, {
        "text": "x", "mentions": ["wuse"],
        "client_idempotency_key": f"gm{lone}2"})
    assert r.status_code == 422, r.text
    # Stored poison in the JSON columns (mentions/deliveries carry
    # ASCII-escaped surrogates that json.loads revives) is tolerated.
    with storage.connect() as conn:
        conn.execute(
            "UPDATE group_messages SET mentions = ?, deliveries = ? "
            "WHERE chat_id = ?",
            (json.dumps([f"wuse{lone}"]),
             json.dumps([{"agent_id": f"wuse{low}",
                          "reason": f"old{lone}plan"}]),
             chat_id))
        conn.commit()
    rows = storage.list_group_messages(chat_id)
    blob = json.dumps(rows, ensure_ascii=False).encode("utf-8")
    assert fffd.encode("utf-8") in blob


def test_f6r_phase2_storage_boundary_variant_matrix(hub):
    # F6r-residual phase 2 (PR310 round 8): the task-creation storage
    # boundary was still raw -- MCP send_task surrogate title/body
    # crashed the sqlite bind AND burned the spent grant,
    # orchestration.create_task title/criteria crashed, group
    # create/rename name crashed, MCP post_blackboard crashed,
    # stored-poison reads 500d, audit detail crashed. One pool-layer
    # TEXT-bind sanitizer + tolerant text_factory must cover every
    # sibling: no codec error, no grant burn, degraded U+FFFD.
    lone, low, fffd = "\ud800", "\udc00", "\ufffd"

    def raw_post(path, headers, payload):
        return hub.post(path, headers={**headers,
                                       "Content-Type": "application/json"},
                        content=json.dumps(payload).encode("utf-8"))

    def raw_call(name, arguments, headers=None):
        r = hub.post("/mcp", headers={**(headers or MUSE),
                                      "Content-Type": "application/json"},
                     content=json.dumps({
                         "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                         "params": {"name": name,
                                    "arguments": arguments}}).encode())
        assert r.status_code == 200, r.text
        result = r.json()["result"]
        return result["isError"], json.loads(result["content"][0]["text"])

    # 1. MCP send_task urgent (ALLOW now), surrogate title/body/
    # criteria: executes once, task created degraded, no codec crash.
    args = {"agent_id": "wuse", "title": f"phase2{lone}task",
            "body": f"body{low}text", "level": "urgent",
            "acceptance_criteria": f"crit{lone}eria"}
    err, payload = raw_call("send_task", args)
    assert err is False, payload
    assert f"phase2{fffd}task" in _task_titles(hub)
    r = hub.get("/tasks", headers=ADMIN)
    assert r.status_code == 200, r.text
    created = [t for t in r.json() if t["title"] == f"phase2{fffd}task"]
    assert created and created[0]["acceptance_criteria"] == f"crit{fffd}eria"

    # 2. orchestration.create_task + direct storage.insert_task.
    from app import orchestration
    from app.messaging import now_iso
    task = orchestration.create_task(
        "tenant-a", "wuse", f"orch{lone}title",
        acceptance_criteria=f"orch{low}crit", body=f"orch{lone}body")
    assert task["title"] == f"orch{fffd}title"
    assert task["acceptance_criteria"] == f"orch{fffd}crit"
    tid, stored = storage.insert_task(
        f"direct{lone}id", "tenant-a", "wuse", f"direct{low}title",
        "submitted", now_iso(), now_iso(),
        acceptance_criteria=f"direct{lone}crit")
    assert stored is True
    got = storage.get_task(tid)
    assert got is not None and got["title"] == f"direct{fffd}title"
    assert got["acceptance_criteria"] == f"direct{fffd}crit"
    json.dumps(got, ensure_ascii=False).encode("utf-8")

    # 3. Group create + rename surrogate name.
    gc = raw_post("/group-chats", ADMIN, {
        "name": f"room{lone}one", "agent_ids": ["muse", "wuse"],
        "client_idempotency_key": "gc-phase2-1"})
    assert gc.status_code == 200, gc.text
    chat_id = gc.json()["chat_id"]
    assert gc.json()["name"] == f"room{fffd}one"
    rn = raw_post(f"/group-chats/{chat_id}/rename", ADMIN,
                  {"name": f"room{low}two"})
    assert rn.status_code == 200, rn.text
    assert rn.json()["name"] == f"room{fffd}two"
    r = hub.get("/group-chats", headers=ADMIN)
    assert r.status_code == 200, r.text
    assert f"room{fffd}two" in [c["name"] for c in r.json()]

    # 4. MCP post_blackboard surrogate content/title + REST sibling.
    err, payload = raw_call("post_blackboard", {
        "content": f"board{lone}fact", "title": f"bt{low}itle",
        "kind": "fact"})
    assert err is False, payload
    # REST sibling: pydantic-constrained fields answer a typed 422
    # (never a codec 500); MCP path above is the degraded-200 path.
    r = raw_post("/blackboard", ADMIN, {
        "content": f"rest{lone}board", "title": "phase2", "kind": "fact"})
    assert r.status_code in (200, 422), r.text
    r = hub.get("/blackboard", headers=ADMIN)
    assert r.status_code == 200, r.text
    contents = [p["content"] for p in r.json()["posts"]] \
        if isinstance(r.json(), dict) else [p["content"] for p in r.json()]
    assert f"board{fffd}fact" in contents

    # 5. Audit detail with surrogate hub_task_id/target/detail.
    from app import observability as audit
    entry = audit.record("tenant-a", "task.create", f"hub{lone}task",
                         {"hub_task_id": f"hub{low}task",
                          "note": f"audit{lone}note"})
    assert entry["target"] == f"hub{fffd}task"
    rows = storage.list_audit(limit=50, actor="tenant-a")
    blob = json.dumps(rows, ensure_ascii=False).encode("utf-8")
    assert f"hub{fffd}task".encode("utf-8") in blob

    # 6. Stored-poison reads: CESU-8 bytes in TEXT columns (the
    # pre-fix poison shape) degrade on every read path, never 500.
    poison = b"bad\xed\xa0\x80poison"
    with storage.connect() as conn:
        conn.execute("UPDATE tasks SET title = CAST(? AS TEXT), "
                     "failure_reason = CAST(? AS TEXT) WHERE task_id = ?",
                     (poison, poison, task["task_id"]))
        conn.execute("UPDATE group_chats SET name = CAST(? AS TEXT) "
                     "WHERE chat_id = ?", (poison, chat_id))
        conn.execute("UPDATE blackboard_posts SET content = "
                     "CAST(? AS TEXT) WHERE tenant_id = 'tenant-a'",
                     (poison,))
        conn.commit()
    got = storage.get_task(task["task_id"])
    assert got["title"] == f"bad{fffd}poison"
    assert got["failure_reason"] == f"bad{fffd}poison"
    assert storage.list_tasks(tenant_id="tenant-a")
    r = hub.get(f"/tasks/{task['task_id']}", headers=ADMIN)
    assert r.status_code == 200, r.text
    r = hub.get("/tasks", headers=ADMIN)
    assert r.status_code == 200, r.text
    assert storage.get_group_chat(chat_id)["name"] == f"bad{fffd}poison"
    assert storage.list_group_chats("tenant-a")
    r = hub.get("/group-chats", headers=ADMIN)
    assert r.status_code == 200, r.text
    r = hub.get(f"/group-chats/{chat_id}/timeline", headers=ADMIN)
    assert r.status_code == 200, r.text
    posts = storage.list_blackboard_posts("tenant-a")
    assert posts and all(p["content"] == f"bad{fffd}poison" for p in posts)
    r = hub.get("/blackboard", headers=ADMIN)
    assert r.status_code == 200, r.text


