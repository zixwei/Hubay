def test_webhook_received_written_once_not_on_duplicate(client):
    from app import storage as db_mod

    first = db_mod.insert_delivered_event("evt-1", "task-x", TENANT)
    second = db_mod.insert_delivered_event("evt-1", "task-x", TENANT)
    assert first is True
    assert second is False
    rows = [
        r for r in db.list_hub_events_after(0, tenant_id=TENANT)
        if r["event_type"] == "task.webhook_received"
    ]
    assert len(rows) == 1


def test_agent_status_changed_written_once_and_not_on_noop(client):
    _register_and_approve_worker(client)
    rows_after_approve = [
        r for r in db.list_hub_events_after(0, tenant_id=TENANT)
        if r["event_type"] == "agent.status.changed"
    ]
    assert len(rows_after_approve) == 1
    assert json.loads(rows_after_approve[0]["envelope_json"])["payload"] == {
        "agent_id": "worker-a", "from": "Pending", "to": "Active",
    }
    # Re-approving an already-Active agent must not fire a from==to event
    # (card check would 403 on a re-approve in some setups; here we call
    # the storage function directly to isolate the no-op guard itself).
    from app import storage as db_mod

    db_mod.set_agent_status("worker-a", "Active", tenant_id=TENANT)
    rows_after_noop = [
        r for r in db.list_hub_events_after(0, tenant_id=TENANT)
        if r["event_type"] == "agent.status.changed"
    ]
    assert len(rows_after_noop) == 1


def test_d9_live_fanout_uses_outbox_event_type_not_envelope_inner_type():
    # D9 (found by the live smoke test): a message envelope keeps its own
    # event_type ("note") so `data` stays field-identical to GET /messages
    # (design A6), but the SSE `event:` line must carry the outbox type
    # ("task.message") -- the live path previously published
    # envelope["event_type"], so subscribers filtering on "task.message"
    # never saw a message, while the replay path already used the row type.
    import asyncio

    from app import events as events_mod

    sub = events_mod.Subscriber(TENANT, None)
    events_mod.registry.add(sub)
    try:
        envelope = {
            "event_type": "note",
            "task_id": "t1",
            "payload": {"text": "hi"},
        }
        asyncio.run(
            events_mod._publish_to_subscribers(
                TENANT, "t1", 7, "task.message", envelope
            )
        )
        seq, event_type, got = sub.queue.get_nowait()
        assert (seq, event_type) == (7, "task.message")
        assert got is envelope
        frame = events_mod.sse_frame(event_type, got, event_id=seq)
        assert b"event: task.message\n" in frame
        assert b'"event_type": "note"' in frame
    finally:
        events_mod.registry.remove(sub)


def test_session_normal_end_writes_status_changed_in_report_transaction(client):
    # D6: a normal session end (session_ended -> complete_task_with_report)
    # must emit task.status.changed with from=working, to=completed.
    _register_and_approve_worker(client)
    task = client.post(
        "/tasks", json={"agent_id": "worker-a", "title": "t"},
        headers={"X-API-Key": TENANT_KEY},
    ).json()
    client.post(
        f"/tasks/{task['task_id']}/messages",
        json={
            "sender_agent_id": "worker-a",
            "recipient_agent_id": "worker-a",
            "event_type": "note",
            "payload": {"text": "done: here is the result"},
        },
        headers={"X-API-Key": AGENT_KEY},
    )
    r = client.post(
        f"/tasks/{task['task_id']}/session/started",
        headers={"X-API-Key": AGENT_KEY},
    )
    assert r.status_code == 200, r.text
    r = client.post(
        f"/tasks/{task['task_id']}/session/ended",
        json={"outcome": "normal"},
        headers={"X-API-Key": AGENT_KEY},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "completed"
    rows = [
        json.loads(row["envelope_json"])
        for row in db.list_hub_events_after(0, tenant_id=TENANT)
        if row["event_type"] == "task.status.changed"
    ]
    assert any(
        e["payload"]["from"] == "working"
        and e["payload"]["to"] == "completed"
        and e["payload"]["task_id"] == task["task_id"]
        for e in rows
    )



# --- Codex P2 regressions (PR #49 review, 2026-12-07 12:47 ET) ---


def test_codex_replay_race_event_during_replay_not_lost_nor_doubled(client):
    # Codex P2-1: replay rows were yielded before the Subscriber was
    # registered, so an event the forwarder processed mid-replay was lost
    # (in neither replay nor the live queue). Now the subscriber registers
    # first; an event published while replay is suspended lands in the
    # queue and is delivered after replay. A row that is BOTH replayed
    # and queued must appear exactly once (dedup by seq watermark).
    import asyncio

    from app import events as events_mod

    _register_and_approve_worker(client)
    task = client.post(
        "/tasks", json={"agent_id": "worker-a", "title": "t"},
        headers={"X-API-Key": TENANT_KEY},
    ).json()
    task_id = task["task_id"]

    def _post_msg(text):
        return client.post(
            f"/tasks/{task_id}/messages",
            json={
                "sender_agent_id": "worker-a",
                "recipient_agent_id": "worker-a",
                "event_type": "note",
                "payload": {"text": text},
            },
            headers={"X-API-Key": TENANT_KEY},
        ).json()["message"]["message_id"]

    msg_a = _post_msg("A")
    msg_b = _post_msg("B")
    rows = db.list_hub_events_after(0, tenant_id=TENANT)
    env_b = next(
        json.loads(r["envelope_json"])
        for r in rows
        if r["event_type"] == "task.message"
        and json.loads(r["envelope_json"])["message_id"] == msg_b
    )
    seq_b = next(
        r["tenant_seq"] for r in rows
        if r["event_type"] == "task.message"
        and json.loads(r["envelope_json"])["message_id"] == msg_b
    )
    # Replay cursor: after task.created (seq 1) -- replay returns A, B.
    created_seq = next(
        r["tenant_seq"] for r in rows if r["event_type"] == "task.created"
    )

    async def _drive():
        gen = events_mod.stream_response_body(TENANT, created_seq, None)
        try:
            frame_a = await gen.__anext__()
            # Forwarder publishes B while replay is suspended on frame A.
            await events_mod._publish_to_subscribers(
                TENANT, task_id, seq_b, "task.message", env_b
            )
            # A fabricated later event, also published mid-replay.
            env_c = dict(env_b)
            env_c["message_id"] = "msg-c-fabricated"
            await events_mod._publish_to_subscribers(
                TENANT, task_id, seq_b + 1, "task.message", env_c
            )
            frame_b = await asyncio.wait_for(gen.__anext__(), timeout=2)
            frame_c = await asyncio.wait_for(gen.__anext__(), timeout=2)
            return frame_a, frame_b, frame_c
        finally:
            await gen.aclose()

    frame_a, frame_b, frame_c = asyncio.run(_drive())

    def _data(frame):
        for line in frame.decode("utf-8").splitlines():
            if line.startswith("data: "):
                return json.loads(line[len("data: "):])
        raise AssertionError(f"no data line in {frame!r}")

    assert _data(frame_a)["message_id"] == msg_a
    assert _data(frame_b)["message_id"] == msg_b
    assert _data(frame_c)["message_id"] == "msg-c-fabricated"
    # B was both replayed and queued: exactly once across the stream.
    assert [_data(f)["message_id"] for f in (frame_a, frame_b, frame_c)].count(
        msg_b
    ) == 1


def test_codex_resync_when_tenant_has_no_retained_rows(client):
    # Codex P2-2: with all of a tenant's events purged, MIN(seq) is NULL
    # and the retention check returned False -- no replay, no resync, so
    # a reconnecting client kept stale state. A nonzero cursor with no
    # retained rows must resync; since=0 with no rows is empty replay.
    assert db.hub_event_seq_is_outside_retention(TENANT, 5) is True
    assert db.hub_event_seq_is_outside_retention(TENANT, 0) is False
    with client.stream(
        "GET", "/events/stream?since=5", headers={"X-API-Key": TENANT_KEY}
    ) as resp:
        assert resp.status_code == 200
        first_frame = ""
        for line in resp.iter_lines():
            first_frame += line + "\n"
            if line == "":
                break
    assert "event: resync" in first_frame


def test_codex_approval_target_scoped_to_approval_tenant(client):
    # Codex P2-3: approval-target resolution used unscoped get_task(), so
    # a target matching another tenant's task ID leaked that ID into this
    # tenant's stream. Cross-tenant targets must fall back to approval_id;
    # own-tenant targets still resolve.
    from app.storage import now_iso

    db.insert_task(
        "foreign-task", "other-tenant", "someone", "x", "submitted",
        now_iso(), now_iso(),
    )
    _register_and_approve_worker(client)
    own = client.post(
        "/tasks", json={"agent_id": "worker-a", "title": "t"},
        headers={"X-API-Key": TENANT_KEY},
    ).json()
    foreign = client.post(
        "/approvals",
        json={"operation": "op", "target": "foreign-task"},
        headers={"X-API-Key": TENANT_KEY},
    ).json()
    own_approval = client.post(
        "/approvals",
        json={"operation": "op", "target": own["task_id"]},
        headers={"X-API-Key": TENANT_KEY},
    ).json()
    client.post(
        f"/approvals/{foreign['approval_id']}/approve",
        json={"reason": "ok"}, headers={"X-API-Key": TENANT_KEY},
    )
    client.post(
        f"/approvals/{own_approval['approval_id']}/approve",
        json={"reason": "ok"}, headers={"X-API-Key": TENANT_KEY},
    )
    rows = [
        json.loads(r["envelope_json"])
        for r in db.list_hub_events_after(0, tenant_id=TENANT)
    ]
    requested = {e["payload"]["approval_id"]: e for e in rows if e["event_type"] == "approval.requested"}
    decided = {e["payload"]["approval_id"]: e for e in rows if e["event_type"] == "approval.decided"}
    assert requested[foreign["approval_id"]]["task_id"] == foreign["approval_id"]
    assert decided[foreign["approval_id"]]["task_id"] == foreign["approval_id"]
    assert requested[own_approval["approval_id"]]["task_id"] == own["task_id"]
    assert decided[own_approval["approval_id"]]["task_id"] == own["task_id"]


def test_codex_session_events_carry_acting_agent(client):
    # Codex P2-4: session/started and failed/cancelled session/ended called
    # transition() without acting_agent_id, so the task.status.changed
    # sender was "console" although an authenticated agent acted.
    _register_and_approve_worker(client)
    task = client.post(
        "/tasks", json={"agent_id": "worker-a", "title": "t"},
        headers={"X-API-Key": TENANT_KEY},
    ).json()
    r = client.post(
        f"/tasks/{task['task_id']}/session/started",
        headers={"X-API-Key": AGENT_KEY},
    )
    assert r.status_code == 200, r.text
    r = client.post(
        f"/tasks/{task['task_id']}/session/ended",
        json={"outcome": "failed"},
        headers={"X-API-Key": AGENT_KEY},
    )
    assert r.status_code == 200, r.text
    rows = [
        json.loads(row["envelope_json"])
        for row in db.list_hub_events_after(0, tenant_id=TENANT)
        if row["event_type"] == "task.status.changed"
    ]
    assert len(rows) == 2
    assert all(e["sender_agent_id"] == "worker-a" for e in rows)
    assert {e["payload"]["to"] for e in rows} == {"working", "failed"}
    # Normal end keeps the task's own agent as sender (D6 path).
    task2 = client.post(
        "/tasks", json={"agent_id": "worker-a", "title": "t2"},
        headers={"X-API-Key": TENANT_KEY},
    ).json()
    client.post(
        f"/tasks/{task2['task_id']}/session/started",
        headers={"X-API-Key": AGENT_KEY},
    )
    client.post(
        f"/tasks/{task2['task_id']}/session/ended",
        json={"outcome": "normal"},
        headers={"X-API-Key": AGENT_KEY},
    )
    rows2 = [
        json.loads(row["envelope_json"])
        for row in db.list_hub_events_after(0, tenant_id=TENANT)
        if row["event_type"] == "task.status.changed"
        and row["task_id"] == task2["task_id"]
    ]
    assert len(rows2) == 2
    assert all(e["sender_agent_id"] == "worker-a" for e in rows2)


def test_codex_events_catchup_limit_must_be_positive(client):
    # Codex P2-5: limit=-2 passed validation (only le=500) and sent
    # LIMIT -1 to SQLite (no row limit); rows[:-2] then returned nearly
    # all matching events instead of respecting the 500-event cap.
    assert client.get("/events?limit=-2", headers={"X-API-Key": TENANT_KEY}).status_code == 422
    assert client.get("/events?limit=0", headers={"X-API-Key": TENANT_KEY}).status_code == 422
    assert client.get("/events?limit=1", headers={"X-API-Key": TENANT_KEY}).status_code == 200


# --- Codex P2 regressions, round 2 (PR #49 re-review, 2026-12-07 20:56 ET) ---


def test_codex2_catchup_signals_expired_cursor(client):
    # Codex P2-1 (round 2): GET /events with a cursor older than the
    # 7-day retention window returned only the retained rows with no
    # signal, so a client could treat a partial page as a complete
    # catch-up and keep stale state. It must flag resync, like the
    # stream endpoint does.
    _register_and_approve_worker(client)
    task = client.post(
        "/tasks", json={"agent_id": "worker-a", "title": "t"},
        headers={"X-API-Key": TENANT_KEY},
    ).json()
    for text in ("m1", "m2", "m3"):
        client.post(
            f"/tasks/{task['task_id']}/messages",
            json={
                "sender_agent_id": "worker-a",
                "recipient_agent_id": "worker-a",
                "event_type": "note",
                "payload": {"text": text},
            },
            headers={"X-API-Key": TENANT_KEY},
        )
    # Purge the oldest retained rows by hand: the three admission events
    # (approval.requested, approval.decided, agent.status.changed) plus
    # task.created. (#c98gun: admission writes two approval events, so
    # the setup now starts at seq 4 instead of seq 1.)
    with db.connect() as conn:
        conn.execute(
            "DELETE FROM hub_events WHERE tenant_id = ? AND tenant_seq <= 4",
            (TENANT,),
        )
        conn.commit()
    r = client.get("/events?since=1", headers={"X-API-Key": TENANT_KEY})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["resync"] is True
    assert [e["seq"] for e in body["events"]] == [5, 6, 7]
    # since=0 is "from the beginning", not an expired cursor.
    assert client.get("/events?since=0", headers={"X-API-Key": TENANT_KEY}).json()["resync"] is False
    # No retained rows at all + nonzero cursor: also resync.
    db.purge_hub_events_older_than(0)
    body = client.get("/events?since=5", headers={"X-API-Key": TENANT_KEY}).json()
    assert body["resync"] is True
    assert body["events"] == []


