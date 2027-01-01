def test_codex2_catchup_preserves_outbox_type(client):
    # Codex P2-2 (round 2): catch-up returned bare envelopes, whose
    # event_type is the inner message type ("note"), so REST consumers
    # could not dispatch an event as "task.message" the way SSE
    # consumers can from the `event:` line. Each item now carries the
    # outbox type (and its tenant_seq) alongside the envelope.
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
            "payload": {"text": "hi"},
        },
        headers={"X-API-Key": TENANT_KEY},
    )
    items = client.get("/events", headers={"X-API-Key": TENANT_KEY}).json()["events"]
    assert [(i["event_type"], i["seq"]) for i in items] == [
        ("approval.requested", 1),
        ("approval.decided", 2),
        ("agent.status.changed", 3),
        ("task.created", 4),
        ("task.message", 5),
    ]
    assert items[4]["envelope"]["event_type"] == "note"


def test_codex2_tenant_cursors_are_dense_per_tenant(client):
    # Codex P2-3 (round 2): seq was a database-global AUTOINCREMENT
    # exposed as the SSE `id:`, so a tenant could read gaps between its
    # own event IDs and infer other tenants' event volume and timing.
    # The client-facing cursor is now tenant_seq, dense per tenant.
    from app.storage import now_iso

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
            "payload": {"text": "first"},
        },
        headers={"X-API-Key": TENANT_KEY},
    )
    # An event in another tenant lands between this tenant's events in
    # global seq order, but must not move this tenant's cursor.
    db.insert_task(
        "foreign-task", "other-tenant", "someone", "x", "submitted",
        now_iso(), now_iso(),
    )
    client.post(
        f"/tasks/{task['task_id']}/messages",
        json={
            "sender_agent_id": "worker-a",
            "recipient_agent_id": "worker-a",
            "event_type": "note",
            "payload": {"text": "second"},
        },
        headers={"X-API-Key": TENANT_KEY},
    )
    body = client.get("/events", headers={"X-API-Key": TENANT_KEY}).json()
    assert [e["seq"] for e in body["events"]] == [1, 2, 3, 4, 5, 6]
    assert body["latest_seq"] == 6
    assert all(e["envelope"]["tenant_id"] == TENANT for e in body["events"])
    # SSE ids are the same dense per-tenant cursors.
    with client.stream(
        "GET", "/events/stream?since=0", headers={"X-API-Key": TENANT_KEY}
    ) as resp:
        assert resp.status_code == 200
        ids = []
        for line in resp.iter_lines():
            if line.startswith("id: "):
                ids.append(int(line[len("id: "):]))
            if len(ids) == 6:
                break
    assert ids == [1, 2, 3, 4, 5, 6]


def test_codex2_forwarder_survives_transient_storage_error(client, monkeypatch):
    # Codex P2-4 (round 2): a transient SQLite error (e.g. a lock
    # outlasting connect()'s timeout) exited forwarder_loop and nothing
    # restarted it, leaving live streams heartbeating but event-starved
    # until the Hub restarted. The loop must log, back off, and retry
    # from the same cursor (re-delivery is within at-least-once).
    import asyncio
    import sqlite3

    from app import events as events_mod

    calls = {"n": 0}
    real_list = db.list_hub_events_after

    def _flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise sqlite3.OperationalError("database is locked")
        return []

    monkeypatch.setattr(db, "list_hub_events_after", _flaky)
    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(
            asyncio.wait_for(events_mod.forwarder_loop(), timeout=2.5)
        )
    assert calls["n"] >= 2
    monkeypatch.setattr(db, "list_hub_events_after", real_list)


# --- Codex P2 regressions, round 3 (PR #49 re-review, 2026-12-07 21:14 ET) ---


def test_codex3_tenant_cursor_survives_purge(client):
    # Codex P2-1 (round 3): when the retention purge removed every row
    # for a tenant, MAX(tenant_seq)+1 restarted that tenant's cursor at
    # 1, so a client reconnecting with an older cursor missed the new
    # events (no resync signalled, replay and live both skipped them).
    # The counter now lives in tenant_cursors, which purges never touch.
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
            "payload": {"text": "before purge"},
        },
        headers={"X-API-Key": TENANT_KEY},
    )
    db.purge_hub_events_older_than(0)
    client.post(
        f"/tasks/{task['task_id']}/messages",
        json={
            "sender_agent_id": "worker-a",
            "recipient_agent_id": "worker-a",
            "event_type": "note",
            "payload": {"text": "after purge"},
        },
        headers={"X-API-Key": TENANT_KEY},
    )
    body = client.get("/events", headers={"X-API-Key": TENANT_KEY}).json()
    assert [e["seq"] for e in body["events"]] == [6]
    # A client at cursor 5 replays the new event normally (no resync
    # needed: nothing was skipped); a cursor ahead of latest resyncs.
    assert client.get("/events?since=5", headers={"X-API-Key": TENANT_KEY}).json()["resync"] is False
    assert client.get("/events?since=999", headers={"X-API-Key": TENANT_KEY}).json()["resync"] is True
    assert db.hub_event_seq_is_outside_retention(TENANT, 999) is True


def test_codex3_tenant_seq_allocation_is_serialized():
    # Codex P2-2 (round 3): two concurrent writers could both read the
    # same MAX(tenant_seq) before either inserted and commit duplicate
    # cursors. Allocation is now a single atomic upsert on
    # tenant_cursors; 40 concurrent inserts must come out dense 1..40
    # with no duplicates and no IntegrityError.
    import threading

    from app.storage import now_iso

    errors = []

    def _insert_batch(n):
        try:
            with db.connect() as conn:
                for i in range(5):
                    db.insert_hub_event(
                        conn, tenant_id=TENANT, task_id="t",
                        event_type="task.message",
                        envelope={
                            "idempotency_key": f"race-{n}-{i}",
                            "created_at": now_iso(),
                        },
                    )
                conn.commit()
        except Exception as exc:  # noqa: BLE001 -- collected, asserted below
            errors.append(exc)

    threads = [threading.Thread(target=_insert_batch, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    seqs = sorted(r["tenant_seq"] for r in db.list_hub_events_after(0, tenant_id=TENANT))
    assert seqs == list(range(1, 41))


def test_codex3_agent_status_events_chain_under_races(client):
    # Codex P2-3 (round 3): overlapping approve/suspend could both read
    # the same `from` status before either wrote, so the later event
    # reported a stale `from` (or none at all). The status change is now
    # a CAS with a bounded retry, so the emitted events must always form
    # one valid chain whatever the interleaving: each event's `from` is
    # the previous event's `to`, no event has from == to, and the final
    # agent status equals the last event's `to`.
    import threading

    _register_and_approve_worker(client)
    results = []
    barrier = threading.Barrier(4)

    def _race(target):
        barrier.wait(timeout=10)
        results.append(
            db.set_agent_status("worker-a", target, tenant_id=TENANT)
        )

    for _round in range(10):
        threads = [
            threading.Thread(target=_race, args=(t,))
            for t in ("Active", "Suspended", "Active", "Suspended")
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    assert results and all(results)
    rows = [
        json.loads(r["envelope_json"])
        for r in db.list_hub_events_after(0, tenant_id=TENANT)
        if r["event_type"] == "agent.status.changed"
    ]
    assert rows[0]["payload"] == {"agent_id": "worker-a", "from": "Pending", "to": "Active"}
    for prev, cur in zip(rows, rows[1:]):
        assert cur["payload"]["from"] == prev["payload"]["to"]
        assert cur["payload"]["from"] != cur["payload"]["to"]
    assert db.get_agent("worker-a", tenant_id=TENANT)["status"] == rows[-1]["payload"]["to"]
