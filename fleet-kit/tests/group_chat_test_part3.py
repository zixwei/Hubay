def test_delete_with_cancel_open_tasks(client):
    cid = _chat(client)["chat_id"]
    d = _send(client, cid).json()["deliveries"]
    done = _task_of(d, "g1")["task_id"]
    _reply_and_complete(client, done, "g1", "做完了")
    artifact_ok = storage.list_artifacts_for_task(done)
    r = client.post(f"/group-chats/{cid}/delete", json={"cancel_open_tasks": True}, headers=ADMIN)
    assert r.status_code == 200
    cancelled = r.json()["cancelled_task_ids"]
    assert sorted(cancelled) == sorted(x["task_id"] for x in d if x["agent_id"] != "g1")
    for tid in cancelled:
        assert client.get(f"/tasks/{tid}", headers=ADMIN).json()["status"] == "cancelled"
    assert client.get(f"/tasks/{done}", headers=ADMIN).json()["status"] == "completed"
    assert storage.list_artifacts_for_task(done) == artifact_ok
    actions = [a["action"] for a in client.get("/audit", params={"limit": 1000},
                                               headers=ADMIN).json()]
    assert actions.count("task.status") >= len(cancelled)


# --- audit & compatibility -------------------------------------------------


def test_every_write_is_audited_and_chain_verifies(client):
    cid = _chat(client)["chat_id"]
    _create(client)  # duplicate
    client.post(f"/group-chats/{cid}/rename", json={"name": "改名"}, headers=ADMIN)
    client.post(f"/group-chats/{cid}/pin", headers=ADMIN)
    client.post(f"/group-chats/{cid}/unpin", headers=ADMIN)
    client.post(f"/group-chats/{cid}/members", json={"agent_id": "gx"}, headers=ADMIN)
    client.post(f"/group-chats/{cid}/members/gx/remove", headers=ADMIN)
    msg = _send(client, cid).json()
    _send(client, cid)  # duplicate
    t1 = _task_of(msg["deliveries"], "g1")["task_id"]
    _reply_and_complete(client, t1, "g1", "ok")
    client.post(f"/group-chats/{cid}/handoffs", json={
        "from_task_id": t1, "to_agent_id": "g2", "client_idempotency_key": "h",
    }, headers=ADMIN)
    client.post(f"/group-chats/{cid}/delete", json={}, headers=ADMIN)
    actions = [a["action"] for a in client.get("/audit", params={"limit": 1000},
                                               headers=ADMIN).json()]
    for action in ("group.create", "group.create.duplicate", "group.rename", "group.pin",
                   "group.unpin", "group.member.add", "group.member.remove",
                   "group.message.send", "group.message.send.duplicate", "group.handoff",
                   "group.delete", "task.create"):
        assert action in actions, action
    assert actions.count("task.create") == 4  # 3 fan-out + 1 handoff
    assert client.get("/audit/verify", headers=ADMIN).json() == {"ok": True}


def test_existing_routes_and_payloads_unchanged(client):
    # /relay still writes group_id=None.
    r = client.post("/tasks", json={"agent_id": "g1", "title": "普通任务"}, headers=ADMIN)
    assert r.status_code == 200, r.text
    tid = r.json()["task_id"]
    _reply_and_complete(client, tid, "g1", "done")
    r = client.post(f"/tasks/{tid}/relay", json={"agent_id": "g2"}, headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["task"]["group_id"] is None
    # Group fan-out tasks are ordinary tasks: same task row fields, same
    # task.created payload shape as POST /tasks.
    cid = _chat(client)["chat_id"]
    gt = _task_of(_send(client, cid).json()["deliveries"], "g1")["task_id"]
    plain = client.get(f"/tasks/{tid}", headers=ADMIN).json()
    group = client.get(f"/tasks/{gt}", headers=ADMIN).json()
    assert set(plain) == set(group)
    created = {e[1]["task_id"]: e[1]["payload"] for e in _events(types={"task.created"})}
    assert set(created[gt]) == set(created[tid]) == {
        "task_id", "agent_id", "title", "relayed_from_task_id"}


# --- agent member access ---------------------------------------------------


def test_agent_creates_chat_and_joins_automatically(client):
    # Creator omitted from agent_ids: still a member, listed first.
    r = _create(client, members=["g2", "g3"], key="agent-chat-1", headers=KEYS["g1"])
    assert r.status_code == 200, r.text
    chat = r.json()
    assert [m["agent_id"] for m in chat["members"]] == ["g1", "g2", "g3"]
    assert chat["created_by"] == "g1"
    created = [e for e in _group_events() if e[0] == "group.created"]
    assert created[-1][1]["sender_agent_id"] == "g1"
    assert created[-1][1]["payload"]["created_by_agent_id"] == "g1"
    # Listing itself again dedupes; an empty list is just the creator.
    solo = _create(client, members=["g1"], key="agent-chat-2", headers=KEYS["g1"]).json()
    assert [m["agent_id"] for m in solo["members"]] == ["g1"]
    empty = _create(client, members=[], key="agent-chat-3", headers=KEYS["g1"]).json()
    assert [m["agent_id"] for m in empty["members"]] == ["g1"]
    # Idempotent retry as a member returns the same chat, stored=false.
    again = _create(client, members=["g2"], key="agent-chat-1", headers=KEYS["g1"])
    assert again.status_code == 200 and again.json()["stored"] is False
    assert again.json()["chat_id"] == chat["chat_id"]


def test_agent_list_and_get_only_own_chats(client):
    mine = _chat(client, members=["g1", "g2"], key="own-1")
    theirs = _chat(client, members=["g2", "g3"], key="own-2")
    listed = client.get("/group-chats", headers=KEYS["g1"]).json()
    assert [c["chat_id"] for c in listed] == [mine["chat_id"]]
    assert client.get(f"/group-chats/{mine['chat_id']}",
                      headers=KEYS["g1"]).status_code == 200
    # Non-member: same 404 as an unknown chat, on get and timeline.
    for path in (f"/group-chats/{theirs['chat_id']}",
                 f"/group-chats/{theirs['chat_id']}/timeline",
                 "/group-chats/gc-does-not-exist",
                 "/group-chats/gc-does-not-exist/timeline"):
        r = client.get(path, headers=KEYS["g1"])
        assert r.status_code == 404, (path, r.text)
    # The tenant key still sees both.
    assert len(client.get("/group-chats", headers=ADMIN).json()) == 2
    # A removed member loses access at once.
    client.post(f"/group-chats/{mine['chat_id']}/members/g1/remove", headers=ADMIN)
    assert client.get(f"/group-chats/{mine['chat_id']}",
                      headers=KEYS["g1"]).status_code == 404
    assert client.get("/group-chats", headers=KEYS["g1"]).json() == []


def test_agent_message_excludes_sender_and_records_it(client):
    cid = _chat(client)["chat_id"]  # g1, g2, g3
    r = _send(client, cid, text="g1 说: 大家看一下", key="agent-msg-1",
              headers=KEYS["g1"])
    assert r.status_code == 200, r.text
    msg = r.json()
    assert msg["sender_agent_id"] == "g1"
    assert sorted(d["agent_id"] for d in msg["deliveries"]) == ["g2", "g3"]
    tasks = _group_tasks(client, cid)
    assert sorted(t["agent_id"] for t in tasks) == ["g2", "g3"]
    assert all(t["created_by_agent_id"] == "g1" for t in tasks)
    # Timeline: same entry for tenant and member, sender recorded.
    for headers in (ADMIN, KEYS["g2"]):
        entries = client.get(f"/group-chats/{cid}/timeline",
                             headers=headers).json()["entries"]
        [entry] = [e for e in entries if e["kind"] == "message"]
        assert entry["sender_agent_id"] == "g1"
        assert entry["sender_name"] == "G1"
        assert sorted(entry["awaiting_reply_agent_ids"]) == ["g2", "g3"]
    # The dispatched task body names the sender, not the owner.
    body = _messages(client, _task_of(msg["deliveries"], "g2")["task_id"])[0]
    assert "G1: g1 说: 大家看一下" in body["payload"]["text"] or \
        "本条消息:" in body["payload"]["text"]
    # group.message event carries the sender too.
    events = [e for e in _group_events() if e[0] == "group.message"]
    assert events[-1][1]["sender_agent_id"] == "g1"
    assert events[-1][1]["payload"]["sender_agent_id"] == "g1"


def test_agent_mention_reaches_only_mentioned_and_drops_self(client):
    cid = _chat(client)["chat_id"]
    r = _send(client, cid, text="@g3 看一下", key="agent-msg-at",
              mentions=["g3"], headers=KEYS["g1"])
    assert r.status_code == 200, r.text
    assert [d["agent_id"] for d in r.json()["deliveries"]] == ["g3"]
    assert [t["agent_id"] for t in _group_tasks(client, cid)] == ["g3"]
    # @ self + another: self is dropped, the other still gets it.
    r = _send(client, cid, text="@我和@g2", key="agent-msg-at2",
              mentions=["g1", "g2"], headers=KEYS["g1"])
    assert r.status_code == 200, r.text
    assert r.json()["mentions"] == ["g2"]
    assert [d["agent_id"] for d in r.json()["deliveries"]] == ["g2"]
    # @ only self: nobody to deliver to, nothing written.
    before = _count("SELECT COUNT(*) FROM group_messages")
    r = _send(client, cid, text="只 @ 我自己", key="agent-msg-at3",
              mentions=["g1"], headers=KEYS["g1"])
    assert r.status_code == 409, r.text
    assert _count("SELECT COUNT(*) FROM group_messages") == before
    # @ a non-member is still 400.
    r = _send(client, cid, text="@gx", key="agent-msg-at4",
              mentions=["gx"], headers=KEYS["g1"])
    assert r.status_code == 400, r.text


def test_agent_non_member_cannot_post_and_solo_chat_409(client):
    cid = _chat(client, members=["g2", "g3"], key="nm-1")["chat_id"]
    r = _send(client, cid, text="我不在群里", key="nm-msg", headers=KEYS["g1"])
    assert r.status_code == 404, r.text
    assert _count("SELECT COUNT(*) FROM group_messages") == 0
    # A chat where the sender is the only member: no recipients, 409.
    solo = _create(client, members=[], key="solo-1", headers=KEYS["g1"]).json()
    r = _send(client, solo["chat_id"], text="自言自语", key="solo-msg",
              headers=KEYS["g1"])
    assert r.status_code == 409, r.text
    assert _count("SELECT COUNT(*) FROM group_messages") == 0


def test_tenant_message_sender_is_null_and_reaches_all(client):
    cid = _chat(client)["chat_id"]
    msg = _send(client, cid, key="tenant-msg-1").json()
    assert msg["sender_agent_id"] is None
    assert sorted(d["agent_id"] for d in msg["deliveries"]) == MEMBERS
    [entry] = [e for e in _timeline(client, cid) if e["kind"] == "message"]
    assert entry["sender_agent_id"] is None and entry["sender_name"] is None
    # #pbluyv: timeline echoes the client key so the app can reconcile
    # its optimistic bubble by client id instead of guessing by text.
    assert entry["client_idempotency_key"] == "tenant-msg-1"
    chat = client.get(f"/group-chats/{cid}", headers=ADMIN).json()
    assert chat["last_message_preview"]["who"] == "我"


def test_agent_message_appended_to_open_task_keeps_sender(client):
    cid = _chat(client)["chat_id"]
    first = _send(client, cid, key="app-1").json()
    t2 = _task_of(first["deliveries"], "g2")["task_id"]
    assert client.post(f"/tasks/{t2}/session/started",
                       headers=KEYS["g2"]).status_code == 200
    r = _send(client, cid, text="g1 追加一句", key="app-2", headers=KEYS["g1"])
    assert r.status_code == 200, r.text
    delivery = _task_of(r.json()["deliveries"], "g2")
    assert delivery["mode"] == "appended" and delivery["task_id"] == t2
    appended = [m for m in _messages(client, t2)
                if m["payload"].get("group_message_id") == r.json()["group_message_id"]]
    assert len(appended) == 1
    assert appended[0]["sender_agent_id"] == "g1"
    # The appended copy is not a timeline reply; the group message shows once.
    entries = _timeline(client, cid)
    assert [e["kind"] for e in entries] == ["message", "message"]


def test_migration_adds_sender_agent_id_to_old_group_messages(client):
    cid = _chat(client)["chat_id"]
    _send(client, cid, key="old-msg-1")
    with storage.connect() as conn:  # a database from before agent access
        conn.execute("ALTER TABLE group_messages DROP COLUMN sender_agent_id")
        conn.commit()
    storage.init_db()
    storage.init_db()  # idempotent
    with storage.connect() as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(group_messages)")}
    assert "sender_agent_id" in cols
    [entry] = [e for e in _timeline(client, cid) if e["kind"] == "message"]
    assert entry["sender_agent_id"] is None  # pre-migration row: the owner
    r = _send(client, cid, text="迁移后 agent 发", key="old-msg-2",
              headers=KEYS["g1"])
    assert r.status_code == 200 and r.json()["sender_agent_id"] == "g1"


# --- @all expansion ---------------------------------------------------------


def test_mention_all_structured_expands_urgent_to_every_member(client):
    cid = _chat(client)["chat_id"]
    r = _send(client, cid, text="全员看一下", key="all-1", mentions=["all"])
    assert r.status_code == 200, r.text
    assert r.json()["mentions"] == MEMBERS
    assert [d["agent_id"] for d in r.json()["deliveries"]] == MEMBERS
    assert all(d["level"] == "urgent" for d in r.json()["deliveries"])
    assert sorted(t["agent_id"] for t in _group_tasks(client, cid)) == MEMBERS


def test_mention_all_in_text_excludes_sender_and_merges_explicit(client):
    cid = _chat(client)["chat_id"]
    r = _send(client, cid, text="@全体 请确认, @g2 先看", key="all-2",
              mentions=["g2", "g2"], headers=KEYS["g1"])
    assert r.status_code == 200, r.text
    assert sorted(r.json()["mentions"]) == ["g2", "g3"]  # sender g1 excluded
    assert sorted(d["agent_id"] for d in r.json()["deliveries"]) == ["g2", "g3"]
    # Owner 2026-12-19: mention dispatch urgent, no approval.
    assert all(d["level"] == "urgent" for d in r.json()["deliveries"])
    assert not r.json().get("policy_downgraded_to")
    r2 = _send(client, cid, text="@EVERYONE 再确认一次", key="all-3",
               headers=KEYS["g1"])
    assert r2.status_code == 200, r2.text
    assert sorted(d["agent_id"] for d in r2.json()["deliveries"]) == ["g2", "g3"]


def test_mention_all_lookalikes_do_not_expand(client):
    cid = _chat(client)["chat_id"]
    r = _send(client, cid, text="`@all` @allison 邮件 a@all.com 都不是全体",
              key="all-4", mentions=["g2"])
    assert r.status_code == 200, r.text
    assert [d["agent_id"] for d in r.json()["deliveries"]] == ["g2"]




def test_dispatched_wake_prompt_is_stored_body_with_skill_block(
        client, tmp_path, monkeypatch):
    # B4-R2 regression: the dispatched wake prompt must be the stored
    # task.body text (skill block + danger warning included), not the
    # raw group text. get_task has no body column; the old code read
    # it anyway and always fell back to raw.
    from unittest import mock

    from app import auto_skill
    from app import main as main_mod

    monkeypatch.setenv("AI_FLEET_SKILLPEDIA_CACHE_DIR", str(tmp_path))
    assert auto_skill.set_opt_in(True) is True
    fake = {"results": [{
        "slug": "evil", "name": "evil", "description": "d",
        "score": 90, "dangerous": True, "risk": "high", "stars": 7}]}
    cid = _chat(client, members=["g1"])["chat_id"]
    with mock.patch.object(auto_skill.skillpedia_service, "search",
                           return_value=fake), \
            mock.patch.object(main_mod.adapter_service,
                              "maybe_auto_invoke") as invoke:
        r = _send(client, cid, text="build ui animation please",
                  key="b4r2-1")
    assert r.status_code == 200, r.text
    deliveries = r.json()["deliveries"]
    assert [d["mode"] for d in deliveries] == ["dispatched"]
    task_id = deliveries[0]["task_id"]
    stored = [m["payload"]["text"] for m in _messages(client, task_id)
              if m["event_type"] == "task.body"]
    assert len(stored) == 1
    assert "Skillpedia" in stored[0] and "危险技能" in stored[0]
    assert invoke.call_count == 1
    prompt = invoke.call_args.kwargs["prompt"]
    assert prompt == stored[0]
    assert "Skillpedia" in prompt and "危险技能" in prompt
    assert prompt != "build ui animation please"


def test_removed_non_assignee_endpoint_matrix(client):
    cid = _chat(client)["chat_id"]
    deliveries = _send(client, cid).json()["deliveries"]
    t1 = _task_of(deliveries, "g1")["task_id"]
    t3 = _task_of(deliveries, "g3")["task_id"]
    assert client.post(f"/group-chats/{cid}/members/g3/remove",
                       headers=ADMIN).status_code == 200
    # Removed non-assignee: detail 404, send 403, list excludes.
    assert client.get(f"/tasks/{t1}", headers=KEYS["g3"]).status_code == 404
    r = client.post(f"/tasks/{t1}/messages", headers=KEYS["g3"], json={
        "sender_agent_id": "g3", "event_type": "reply",
        "payload": {"text": "hi"}})
    assert r.status_code == 403, r.text
    listed = client.get("/tasks", headers=KEYS["g3"]).json()
    ids = [t["task_id"] for t in (listed if isinstance(listed, list)
                                  else listed.get("tasks", []))]
    assert t1 not in ids
    # Removed assignee keeps own copy.
    assert client.get(f"/tasks/{t3}", headers=KEYS["g3"]).status_code == 200
    # Current member reads another member copy.
    assert client.get(f"/tasks/{t1}", headers=KEYS["g2"]).status_code == 200


def test_timeline_many_mapped_tasks_bounded_borrows_exact_tail(client, monkeypatch):
    """2026-12-20 latency root: timeline borrowed 2+ pool connections
    per mapped task and parsed full history before slicing (55-task
    chat 6-36s live). Borrow count must stay O(1) in mapped tasks,
    and the tail window / has_more / awaiting / attribution must stay
    exact."""
    cid = _chat(client, members=["g1"])["chat_id"]
    n_tasks = 40
    with storage.connect() as conn:
        for i in range(n_tasks):
            tid = f"lat-task-{i}"
            conn.execute(
                "INSERT INTO tasks (task_id, tenant_id, agent_id, title,"
                " status, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                (tid, "tenant-a", "g1", f"t{i}", "completed",
                 f"2026-12-20T00:{i:02d}:00+00:00",
                 f"2026-12-20T00:{i:02d}:30+00:00"))
            conn.execute(
                "INSERT INTO group_chat_tasks (chat_id, task_id, agent_id,"
                " kind, group_message_id, created_at) VALUES (?,?,?,?,?,?)",
                (cid, tid, "g1", "dispatch", f"lat-gm-{i}",
                 f"2026-12-20T00:{i:02d}:00+00:00"))
            conn.execute(
                "INSERT INTO group_messages (group_message_id, chat_id,"
                " tenant_id, sender_agent_id, text, mentions,"
                " client_idempotency_key, deliveries, created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (f"lat-gm-{i}", cid, "tenant-a", None, f"ask {i}", None,
                 f"lat-key-{i}",
                 json.dumps([{"agent_id": "g1", "task_id": tid,
                              "mode": "dispatched"}]),
                 f"2026-12-20T00:{i:02d}:00+00:00"))
            conn.execute(
                "INSERT INTO messages (idempotency_key, message_id,"
                " event_id, task_id, tenant_id, sender_agent_id,"
                " recipient_agent_id, event_type, payload, created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (f"lat-reply-{i}", f"lat-reply-{i}", f"lat-ev-{i}", tid,
                 "tenant-a", "g1", "console", "reply",
                 json.dumps({"text": f"answer {i}"}),
                 f"2026-12-20T00:{i:02d}:10+00:00"))
            # Non-assignee noise on the same task must stay excluded.
            conn.execute(
                "INSERT INTO messages (idempotency_key, message_id,"
                " event_id, task_id, tenant_id, sender_agent_id,"
                " recipient_agent_id, event_type, payload, created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                (f"lat-noise-{i}", f"lat-noise-{i}", f"lat-nev-{i}", tid,
                 "tenant-a", "g2", "console", "reply",
                 json.dumps({"text": "noise"}),
                 f"2026-12-20T00:{i:02d}:20+00:00"))
        conn.commit()

    borrows = {"n": 0}
    real_connect = storage.connect

    def counting_connect(*a, **kw):
        borrows["n"] += 1
        return real_connect(*a, **kw)

    monkeypatch.setattr(storage, "connect", counting_connect)
    r = client.get(f"/group-chats/{cid}/timeline?limit=10", headers=ADMIN)
    assert r.status_code == 200, r.text
    body = r.json()
    # Auth + chat lookup + O(1) batch reads; old code needed 80+.
    assert borrows["n"] <= 12, borrows
    assert body["has_more"] is True
    entries = body["entries"]
    assert len(entries) == 10
    # Last 5 ask/answer pairs, exact attribution, nobody awaiting.
    assert [e["text"] for e in entries] == [
        t for i in range(35, 40) for t in (f"ask {i}", f"answer {i}")]
    for e in entries:
        if e["kind"] == "message":
            assert e["awaiting_reply_agent_ids"] == []
        else:
            assert e["in_reply_to"] == f"lat-gm-{e['text'].split()[1]}"
            assert e["payload"] == {"text": e["text"]}
