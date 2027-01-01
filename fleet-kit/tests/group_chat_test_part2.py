def test_three_members_one_message_three_tasks_idempotent(client):
    cid = _chat(client)["chat_id"]
    r = _send(client, cid)
    assert r.status_code == 200, r.text
    msg = r.json()
    assert msg["stored"] is True
    assert [d["mode"] for d in msg["deliveries"]] == ["dispatched"] * 3
    tasks = _group_tasks(client, cid)
    assert sorted(t["agent_id"] for t in tasks) == MEMBERS
    for t in tasks:
        assert t["group_id"] == cid and t["status"] == "submitted"
        body = _messages(client, t["task_id"])
        assert len(body) == 1 and body[0]["event_type"] == "task.body"
        assert body[0]["sender_agent_id"] == "console"
        text = body[0]["payload"]["text"]
        assert "大家好, 帮我看看这个方案" in text
        assert "项目群" in text and "G1 (g1)" in text and "G3 (g3)" in text
    counts = (len(client.get("/tasks", headers=ADMIN).json()),
              _count("SELECT COUNT(*) FROM group_messages"),
              _count("SELECT COUNT(*) FROM messages"),
              len(_events()))
    again = _send(client, cid)
    assert again.status_code == 200, again.text
    assert again.json()["stored"] is False
    assert again.json()["group_message_id"] == msg["group_message_id"]
    assert (len(client.get("/tasks", headers=ADMIN).json()),
            _count("SELECT COUNT(*) FROM group_messages"),
            _count("SELECT COUNT(*) FROM messages"),
            len(_events())) == counts
    gm = [e for e in _group_events() if e[0] == "group.message"]
    assert len(gm) == 1
    assert gm[0][1]["payload"]["group_message_id"] == msg["group_message_id"]


def test_interrupted_send_completes_on_retry_without_duplicates(client, monkeypatch):
    cid = _chat(client)["chat_id"]
    real = orchestration.create_task
    calls = {"n": 0}

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("injected crash during delivery")
        return real(*args, **kwargs)

    monkeypatch.setattr(orchestration, "create_task", flaky)
    with pytest.raises(RuntimeError):
        _send(client, cid)
    assert len(_group_tasks(client, cid)) == 1
    assert _count("SELECT COUNT(*) FROM group_messages") == 1
    monkeypatch.setattr(orchestration, "create_task", real)
    r = _send(client, cid)
    assert r.status_code == 200, r.text
    assert r.json()["stored"] is False
    tasks = _group_tasks(client, cid)
    assert sorted(t["agent_id"] for t in tasks) == MEMBERS
    assert _count("SELECT COUNT(*) FROM group_chat_tasks WHERE chat_id = ?", (cid,)) == 3
    for t in tasks:
        assert len(_messages(client, t["task_id"])) == 1
    assert len([e for e in _group_events() if e[0] == "group.message"]) == 1
    again = _send(client, cid)
    assert len(_group_tasks(client, cid)) == 3 and again.json()["stored"] is False


def test_open_group_task_gets_the_message_appended(client):
    cid = _chat(client)["chat_id"]
    first = _send(client, cid, key="m1").json()
    t1 = _task_of(first["deliveries"], "g1")["task_id"]
    assert client.post(f"/tasks/{t1}/session/started", headers=KEYS["g1"]).status_code == 200
    second = _send(client, cid, text="补充一句", key="m2", mentions=["g1"]).json()
    d = second["deliveries"]
    assert d == [{"agent_id": "g1", "mode": "appended", "level": "urgent",
                  "task_id": t1}]  # @mention defaults to urgent (step 2)
    assert len(_group_tasks(client, cid)) == 3
    bodies = [m for m in _messages(client, t1) if m["event_type"] == "task.body"]
    assert [b["payload"]["text"] for b in bodies][-1] == "补充一句"
    assert bodies[-1]["sender_agent_id"] == "console"


def test_mentions_only_reach_the_mentioned(client):
    cid = _chat(client)["chat_id"]
    r = _send(client, cid, mentions=["g2"])
    assert r.status_code == 200, r.text
    assert [d["agent_id"] for d in r.json()["deliveries"]] == ["g2"]
    assert [t["agent_id"] for t in _group_tasks(client, cid)] == ["g2"]
    before = (_count("SELECT COUNT(*) FROM group_messages"), len(_events()))
    assert _send(client, cid, key="m-x", mentions=["gx"]).status_code == 400
    assert (_count("SELECT COUNT(*) FROM group_messages"), len(_events())) == before


def test_text_limits(client):
    cid = _chat(client)["chat_id"]
    assert _send(client, cid, text="", key="e").status_code == 400
    assert _send(client, cid, text="x" * 4001, key="l").status_code == 400
    assert _send(client, cid, text="x" * 4000, key="ok").status_code == 200




def test_suspended_member_skipped_and_nobody_deliverable_409(client):
    cid = _chat(client)["chat_id"]
    assert client.post("/agents/g2/suspend", headers=ADMIN).status_code == 200
    r = _send(client, cid)
    assert r.status_code == 200, r.text
    skipped = _task_of(r.json()["deliveries"], "g2")
    assert skipped["mode"] == "skipped" and "Suspended" in skipped["reason"]
    assert sorted(t["agent_id"] for t in _group_tasks(client, cid)) == ["g1", "g3"]
    solo = _chat(client, members=["g3"], key="solo")["chat_id"]
    assert client.post("/agents/g3/suspend", headers=ADMIN).status_code == 200
    before = (_count("SELECT COUNT(*) FROM group_messages"), len(_events()),
              len(client.get("/tasks", headers=ADMIN).json()))
    assert _send(client, solo, key="nobody").status_code == 409
    assert (_count("SELECT COUNT(*) FROM group_messages"), len(_events()),
            len(client.get("/tasks", headers=ADMIN).json())) == before


# --- replies & timeline ----------------------------------------------------


def test_timeline_replies_attribution_and_exclusions(client):
    cid = _chat(client)["chat_id"]
    msg = _send(client, cid).json()
    t1 = _task_of(msg["deliveries"], "g1")["task_id"]
    t2 = _task_of(msg["deliveries"], "g2")["task_id"]
    tasks_before = len(client.get("/tasks", headers=ADMIN).json())
    _reply_and_complete(client, t1, "g1", "我先看第一部分")
    # Another agent posting on g1's group task: #axb1ea participant
    # gate rejects a non-participant with 403, and nothing reaches
    # the group timeline.
    r = client.post(f"/tasks/{t1}/messages", json={
        "sender_agent_id": "gx", "recipient_agent_id": "g1", "event_type": "note",
        "payload": {"text": "外人插话"},
    }, headers=KEYS["gx"])
    assert r.status_code == 403, r.text
    entries = _timeline(client, cid)
    kinds = [e["kind"] for e in entries]
    assert kinds == ["message", "reply"]
    owner, reply = entries
    assert owner["group_message_id"] == msg["group_message_id"]
    assert sorted(owner["awaiting_reply_agent_ids"]) == ["g2", "g3"]
    assert reply["agent_id"] == "g1" and reply["text"] == "我先看第一部分"
    assert reply["in_reply_to"] == msg["group_message_id"] and reply["task_id"] == t1
    texts = json.dumps(entries, ensure_ascii=False)
    assert "外人插话" not in texts
    assert "最近群记录" not in texts  # console body copies are not on the timeline
    # Replies never fan out: no task was created by them.
    assert len(client.get("/tasks", headers=ADMIN).json()) == tasks_before
    # A failed group task shows as a system row with its reason.
    h2 = KEYS["g2"]
    client.post(f"/tasks/{t2}/status", json={"status": "working"}, headers=h2)
    client.post(f"/tasks/{t2}/status", json={"status": "failed", "reason": "宿主超时"}, headers=h2)
    entries = _timeline(client, cid)
    system = [e for e in entries if e["kind"] == "system"]
    assert len(system) == 1 and system[0]["failure_reason"] == "宿主超时"
    # The next dispatched body carries the group context (replies included).
    nxt = _send(client, cid, text="第二轮", key="m2", mentions=["g1"]).json()
    t1b = _task_of(nxt["deliveries"], "g1")["task_id"]
    assert t1b != t1
    body = _messages(client, t1b)[0]["payload"]["text"]
    assert "G1: 我先看第一部分" in body and "主人: 大家好, 帮我看看这个方案" in body
    assert body.rstrip().endswith("第二轮")


def test_is_ack_text_exact_shapes_only():
    from app.group_chats import is_ack_text

    # The four shapes observed live 2026-12-20.
    assert is_ack_text("收到, muse 在线, 已接。实质处理随后跟上。— muse (自动ack)")
    assert is_ack_text("收到, xuse 在线, 处理中。")
    assert is_ack_text(
        "收到 2026-12-20 13:35:24 ET 群任务消息 gm-90098 (任务/群 gc-9cba6), "
        "muse 在线, 已接。实质处理随后跟上。— muse (自动ack)")
    assert is_ack_text("收到 guse 2026-12-20 13:35:26 ET ack entry gm-90098")
    # Substantive replies must never match, however they start.
    assert not is_ack_text("收到, 我先看第一部分, 结论是方案可行")
    assert not is_ack_text("收到请回复")
    assert not is_ack_text("收到, muse 在线, 已接。顺便补充一下我的看法")
    assert not is_ack_text(
        "收到, muse 在线, 已接。实质处理随后跟上。— muse (自动ack) 另外说一句")
    assert not is_ack_text("收到 guse 2026-12-20 13:35:26 ET ack entry gm-90098 请看")
    assert not is_ack_text("大家好, 以后我们在这里一起工作好吗?")
    assert not is_ack_text("")
    assert not is_ack_text(None)
    assert not is_ack_text("收到, muse 在线, 已接。" + "长" * 200)


def test_timeline_ack_is_status_not_reply(client):
    cid = _chat(client)["chat_id"]
    msg = _send(client, cid, text="大家好, 以后我们在这里一起工作好吗?").json()
    t1 = _task_of(msg["deliveries"], "g1")["task_id"]
    t2 = _task_of(msg["deliveries"], "g2")["task_id"]

    def post_reply(task_id, agent_id, text):
        r = client.post(f"/tasks/{task_id}/messages", json={
            "sender_agent_id": agent_id, "event_type": "reply",
            "payload": {"text": text},
        }, headers=KEYS[agent_id])
        assert r.status_code == 200, r.text

    # g1 auto-acks only; g2 acks then replies substantively.
    post_reply(t1, "g1", "收到, g1 在线, 已接。实质处理随后跟上。— g1 (自动ack)")
    post_reply(t2, "g2", "收到, g2 在线, 处理中。")
    entries = _timeline(client, cid)
    owner = next(e for e in entries if e["kind"] == "message")
    assert owner["is_ack"] is False
    assert sorted(owner["acked_agent_ids"]) == ["g1", "g2"]
    assert owner["awaiting_reply_agent_ids"] == ["g3"]
    ack_entries = [e for e in entries if e["kind"] == "reply"]
    assert len(ack_entries) == 2 and all(e["is_ack"] for e in ack_entries)

    post_reply(t2, "g2", "收到, 我的实质意见是先做 A 再做 B")
    # A second ack after the substantive reply changes nothing.
    post_reply(t2, "g2", "收到, g2 在线, 处理中。")
    entries = _timeline(client, cid)
    owner = next(e for e in entries if e["kind"] == "message")
    assert owner["acked_agent_ids"] == ["g1"]
    assert owner["awaiting_reply_agent_ids"] == ["g3"]
    substantive = [e for e in entries
                   if e["kind"] == "reply" and not e["is_ack"]]
    assert len(substantive) == 1 and "实质意见" in substantive[0]["text"]


def test_timeline_relayed_ack_message_has_no_awaiting_cycle(client):
    cid = _chat(client)["chat_id"]
    _send(client, cid, text="大家好", key="m1")
    relay = _send(
        client, cid, key="m2",
        text=("收到 2026-12-20 13:35:24 ET 群任务消息 gm-90098 "
              "(任务/群 gc-9cba6), muse 在线, 已接。实质处理随后跟上。"
              "— muse (自动ack)")).json()
    entries = _timeline(client, cid)
    ack_msg = next(e for e in entries
                   if e.get("group_message_id") == relay["group_message_id"])
    assert ack_msg["is_ack"] is True
    assert ack_msg["awaiting_reply_agent_ids"] == []
    assert ack_msg["acked_agent_ids"] == []
    # Chat list preview shows the status, not the ack body.
    chats = client.get("/group-chats", headers=ADMIN).json()
    preview = next(c for c in chats if c["chat_id"] == cid)["last_message_preview"]
    assert preview["text"] == "已接"


def test_removed_member_reply_still_shown(client):
    cid = _chat(client)["chat_id"]
    t3 = _task_of(_send(client, cid).json()["deliveries"], "g3")["task_id"]
    assert client.post(f"/group-chats/{cid}/members/g3/remove", headers=ADMIN).status_code == 200
    assert client.get(f"/tasks/{t3}", headers=ADMIN).json()["status"] == "submitted"
    _reply_and_complete(client, t3, "g3", "收尾")
    reply = [e for e in _timeline(client, cid) if e["kind"] == "reply"][0]
    assert reply["member_removed"] is True
    nxt = _send(client, cid, key="m2").json()
    assert "g3" not in [d["agent_id"] for d in nxt["deliveries"]]


# --- handoff ---------------------------------------------------------------


def test_handoff_rules(client):
    cid = _chat(client)["chat_id"]
    msg = _send(client, cid).json()
    t1 = _task_of(msg["deliveries"], "g1")["task_id"]

    def handoff(from_task, to, key="h1", note="请接着做"):
        return client.post(f"/group-chats/{cid}/handoffs", json={
            "from_task_id": from_task, "to_agent_id": to, "note": note,
            "client_idempotency_key": key,
        }, headers=ADMIN)

    assert handoff(t1, "g2").status_code == 400  # source not completed
    client.post(f"/tasks/{t1}/session/started", headers=KEYS["g1"])
    artifact_id = _upload(client, t1, b"draft v1", KEYS["g1"])
    client.post(f"/tasks/{t1}/messages", json={
        "sender_agent_id": "g1", "event_type": "reply", "payload": {"text": "初稿完成"},
    }, headers=KEYS["g1"])
    client.post(f"/tasks/{t1}/session/ended", json={"outcome": "normal"}, headers=KEYS["g1"])
    assert handoff(t1, "gx").status_code == 400   # not a member
    assert handoff(t1, "g1").status_code == 400   # same agent as the source
    r = handoff(t1, "g2")
    assert r.status_code == 200, r.text
    out = r.json()
    new = out["task"]
    assert new["group_id"] == cid and new["relayed_from_task_id"] == t1
    assert new["agent_id"] == "g2" and out["stored"] is True
    body = _messages(client, new["task_id"])[0]["payload"]["text"]
    assert "请接着做" in body and "初稿完成" in body and artifact_id in body
    again = handoff(t1, "g2")
    assert again.status_code == 200 and again.json()["task"]["task_id"] == new["task_id"]
    assert again.json()["stored"] is False
    assert len([e for e in _group_events() if e[0] == "group.handoff"]) == 1
    assert len([e for e in _events(types={"task.relayed"})]) == 1
    assert _count("SELECT COUNT(*) FROM tasks WHERE relayed_from_task_id = ?", (t1,)) == 1
    # The handoff task belongs to the chat (mapping kind=handoff).
    kinds = {m["task_id"]: m["kind"] for m in storage.list_group_chat_tasks(cid)}
    assert kinds[new["task_id"]] == "handoff"


# --- files -----------------------------------------------------------------


def test_files_only_mapped_completed_and_batch_tasks_ignored(client):
    cid = _chat(client)["chat_id"]
    t1 = _task_of(_send(client, cid).json()["deliveries"], "g1")["task_id"]
    client.post(f"/tasks/{t1}/session/started", headers=KEYS["g1"])
    good = _upload(client, t1, b"group file", KEYS["g1"])
    r = client.post(f"/tasks/{t1}/artifacts", json={"content_type": "text/plain",
                                                    "total_size": 5}, headers=KEYS["g1"])
    assert r.status_code == 201  # still UPLOADING: not listed
    # Somebody pushes a task into the chat's group_id through /tasks/batch.
    r = client.post("/tasks/batch", json={"group_id": cid, "tasks": [
        {"agent_id": "g2", "title": "伪装进群"}]}, headers=ADMIN)
    assert r.status_code == 200, r.text
    intruder = r.json()["tasks"][0]["task_id"]
    client.post(f"/tasks/{intruder}/session/started", headers=KEYS["g2"])
    _upload(client, intruder, b"not in the chat", KEYS["g2"])
    client.post(f"/tasks/{intruder}/messages", json={
        "sender_agent_id": "g2", "event_type": "reply", "payload": {"text": "我是混进来的"},
    }, headers=KEYS["g2"])
    files = client.get(f"/group-chats/{cid}/files", headers=ADMIN).json()
    assert [(f["artifact_id"], f["task_id"], f["agent_id"]) for f in files] == [(good, t1, "g1")]
    r = client.get(files[0]["link"], headers=ADMIN)
    assert r.status_code == 200
    assert r.json()["sha256"] == hashlib.sha256(b"group file").hexdigest()
    assert "我是混进来的" not in json.dumps(_timeline(client, cid), ensure_ascii=False)
    assert intruder not in client.get(f"/group-chats/{cid}", headers=ADMIN).json()["task_ids"]


# --- delete ----------------------------------------------------------------


def test_delete_soft_default_keeps_tasks_running(client):
    cid = _chat(client)["chat_id"]
    tasks = [d["task_id"] for d in _send(client, cid).json()["deliveries"]]
    r = client.post(f"/group-chats/{cid}/delete", json={}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["cancelled_task_ids"] == []
    assert client.get(f"/group-chats/{cid}", headers=ADMIN).status_code == 404
    assert client.get("/group-chats", headers=ADMIN).json() == []
    assert _send(client, cid, key="late").status_code == 404
    for tid in tasks:
        assert client.get(f"/tasks/{tid}", headers=ADMIN).json()["status"] == "submitted"
        assert len(_messages(client, tid)) == 1
    assert _count("SELECT COUNT(*) FROM group_messages WHERE chat_id = ?", (cid,)) == 1
    deleted = [e for e in _group_events() if e[0] == "group.deleted"]
    assert len(deleted) == 1 and deleted[0][1]["payload"]["cancelled_task_ids"] == []
    assert client.post(f"/group-chats/{cid}/delete", json={}, headers=ADMIN).status_code == 404


