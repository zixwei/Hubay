def test_b1_stop_completed_run_reports_real_status(client):
    c = client
    r = _relay(c)
    assert r.status_code == 200
    run_id = r.json()["run_id"]

    with storage.connect() as conn:
        conn.execute(
            "UPDATE group_collab_runs SET status='completed' WHERE run_id=?",
            (run_id,),
        )
        conn.commit()

    stop = c.post(
        f"/group-chats/{c.chat_id}/collab-runs/{run_id}/stop",
        headers=ADMIN,
    )
    assert stop.status_code == 200
    body = stop.json()
    assert body["status"] == "completed"
    got = c.get(f"/group-chats/{c.chat_id}/collab-runs/{run_id}",
                headers=ADMIN).json()
    assert got["steps"][1]["status"] != "cancelled"


def test_b2_partial_update_and_degraded_shapes(client):
    c = client
    url = f"/group-chats/{c.chat_id}/relay-policy"

    p = c.post(url, json={"max_rounds": 5, "stopped": True}, headers=ADMIN)
    assert p.status_code == 200
    b = p.json()
    assert b["max_rounds"] == 5
    assert b["stopped"] is True

    p = c.post(url, json={"max_rounds": 7}, headers=ADMIN)
    assert p.status_code == 200
    b = p.json()
    assert b["max_rounds"] == 7
    assert b["stopped"] is True

    p = c.post(url, json={"stopped": False}, headers=ADMIN)
    assert p.status_code == 200
    b = p.json()
    assert b["max_rounds"] == 7
    assert b["stopped"] is False

    p = c.post(url, json={"max_rounds": None}, headers=ADMIN)
    assert p.status_code == 200
    b = p.json()
    assert b["max_rounds"] is None
    assert b["stopped"] is False

    p = c.post(url, json={"max_rounds": 5, "stopped": True}, headers=ADMIN)
    assert p.status_code == 200
    b = p.json()
    assert b["max_rounds"] == 5
    assert b["stopped"] is True

    invalid_payloads = [
        {"stopped": "yes"},
        {"stopped": 1},
        {"stopped": "true"},
        {"stopped": None},
        {"max_rounds": "3"},
        {"max_rounds": 2.5},
        {"max_rounds": True},
        {"max_rounds": [5]},
        {"max_rounds": 0},
        {"max_rounds": 51},
    ]
    for payload in invalid_payloads:
        bad = c.post(url, json=payload, headers=ADMIN)
        assert bad.status_code in (400, 422)

        noop = c.post(url, json={}, headers=ADMIN)
        assert noop.status_code == 200
        nb = noop.json()
        assert nb["max_rounds"] == 5
        assert nb["stopped"] is True


def _bulk_undelivered(n, prefix, recipient, task_id):
    now = storage.now_iso()
    rows = [
        (
            f"{prefix}{i}",
            "tenant-a",
            task_id,
            recipient,
            "wake",
            f"{prefix}{i}",
            "normal",
            "undelivered",
            5,
            5,
            None,
            now,
            None,
            now,
            now,
        )
        for i in range(n)
    ]
    with storage.connect() as conn:
        conn.executemany(
            "INSERT INTO deliveries (delivery_id, tenant_id, task_id, recipient_agent_id,"
            " kind, ref_id, level, status, attempts, max_attempts, next_retry_at,"
            " last_attempt_at, acked_at, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )
        conn.commit()


def test_b3_needs_you_counts_exact_over_1000(client):
    c = client
    _bulk_undelivered(1006, "ny-", "g1", "task-x")
    r = c.get("/needs-you?limit=5", headers=ADMIN)
    assert r.status_code == 200
    body = r.json()
    counts = body["counts"]
    assert counts["delivery_failed"] == 1006
    assert len(body["items"]) <= 5
    assert counts["total"] >= 1006


def test_b3_strip_blocked_beyond_200_old(client):
    c = client
    r = _relay(c)
    mapped = r.json()["steps"][0]["task_id"]
    _bulk_undelivered(250, "st-", "g3", "task-unmapped")
    _bulk_undelivered(1, "blk-", "g2", mapped)
    resp = c.get(f"/group-chats/{c.chat_id}/room-strip", headers=ADMIN)
    assert resp.status_code == 200
    data = resp.json()
    states = {m["agent_id"]: m["state"] for m in data["members"]}
    assert states["g2"] == "blocked"
    assert data["counts"]["blocked"] >= 1


def test_b11_observer_settles_dispatching_step(client):
    c = client
    import time
    from datetime import datetime, timezone
    from threading import Thread

    data = _relay(c, key="r1", chain=("g1", "g2")).json()
    run_id = data["run_id"]
    t0 = data["steps"][0]["task_id"]

    now = datetime.now(timezone.utc).isoformat()
    with storage.connect() as conn:
        conn.execute(
            "UPDATE group_collab_steps SET status='dispatching', "
            "dispatch_claimed_at=? WHERE run_id=? AND step_index=1",
            (now, run_id),
        )

    def finish():
        time.sleep(0.3)
        with storage.connect() as conn:
            conn.execute(
                "UPDATE group_collab_steps SET status='dispatched', task_id=?, "
                "dispatch_claimed_at=NULL WHERE run_id=? AND step_index=1",
                (t0, run_id),
            )

    th = Thread(target=finish)
    th.start()
    r = c.get(
        f"/group-chats/{c.chat_id}/collab-runs/{run_id}", headers=ADMIN
    )
    r.raise_for_status()
    steps = r.json()["steps"]
    assert steps[1]["task_id"] == t0
    th.join()


# B-TEST-R3 matrix: the "new dispatching step appears after settle"
# family. Each shape claims a step only once the first settle round
# ends, inside the observer's re-read window; the observer must loop
# (re-read -> recompute settle set -> wait again) and return the same
# task_id the concurrent winner sees, never dispatching/task_id=None.
def _set_step(run_id, index, status, task_id="keep", stamp="keep"):
    sets = ["status=?"]
    params = [status]
    if task_id != "keep":
        sets.append("task_id=?")
        params.append(task_id)
    if stamp != "keep":
        sets.append("dispatch_claimed_at=?")
        params.append(stamp)
    with storage.connect() as conn:
        conn.execute(
            f"UPDATE group_collab_steps SET {', '.join(sets)} "
            "WHERE run_id=? AND step_index=?",
            (*params, run_id, index),
        )


def _claim_step(run_id, index):
    from datetime import datetime, timezone

    _set_step(run_id, index, "dispatching", task_id=None,
              stamp=datetime.now(timezone.utc).isoformat())


def _bind_step(run_id, index, task_id):
    _set_step(run_id, index, "dispatched", task_id=task_id, stamp=None)


def test_b11r3_relay_next_step_claimed_after_settle(client):
    # Relay shape: step2 is pending/not-due in the observer's initial
    # view; step1 binding (ending round one) and step2 being claimed
    # commit atomically, so the re-read window deterministically
    # contains step2 dispatching-unbound.
    c = client
    import time
    from threading import Thread

    data = _relay(c, key="rr3a", chain=("g1", "g2", "g3")).json()
    run_id = data["run_id"]
    t0 = data["steps"][0]["task_id"]
    _claim_step(run_id, 1)

    def interleave():
        time.sleep(0.3)
        with storage.connect() as conn:
            conn.execute(
                "UPDATE group_collab_steps SET status='dispatched', "
                "task_id=?, dispatch_claimed_at=NULL "
                "WHERE run_id=? AND step_index=1", (t0, run_id))
            conn.execute(
                "UPDATE group_collab_steps SET status='dispatching', "
                "task_id=NULL, dispatch_claimed_at=? "
                "WHERE run_id=? AND step_index=2",
                (storage.now_iso(), run_id))
        time.sleep(0.4)
        _bind_step(run_id, 2, t0)

    th = Thread(target=interleave)
    th.start()
    r = c.get(f"/group-chats/{c.chat_id}/collab-runs/{run_id}",
              headers=ADMIN)
    r.raise_for_status()
    steps = r.json()["steps"]
    assert steps[1]["task_id"] == t0
    assert steps[2]["status"] == "dispatched"
    assert steps[2]["task_id"] == t0
    th.join()


def test_b11r3_new_due_step_claimed_after_settle(client):
    # New-due shape: step1 only becomes due once step0 binds; a
    # concurrent reconcile claims it in the same commit that ends
    # the observer's first settle round.
    c = client
    import time
    from threading import Thread

    data = _relay(c, key="rr3b", chain=("g1", "g2")).json()
    run_id = data["run_id"]
    t0 = data["steps"][0]["task_id"]
    _claim_step(run_id, 0)

    def interleave():
        time.sleep(0.3)
        with storage.connect() as conn:
            conn.execute(
                "UPDATE group_collab_steps SET status='dispatched', "
                "task_id=?, dispatch_claimed_at=NULL "
                "WHERE run_id=? AND step_index=0", (t0, run_id))
            conn.execute(
                "UPDATE group_collab_steps SET status='dispatching', "
                "task_id=NULL, dispatch_claimed_at=? "
                "WHERE run_id=? AND step_index=1",
                (storage.now_iso(), run_id))
        time.sleep(0.4)
        _bind_step(run_id, 1, t0)

    th = Thread(target=interleave)
    th.start()
    r = c.get(f"/group-chats/{c.chat_id}/collab-runs/{run_id}",
              headers=ADMIN)
    r.raise_for_status()
    steps = r.json()["steps"]
    assert steps[0]["task_id"] == t0
    assert steps[1]["status"] == "dispatched"
    assert steps[1]["task_id"] == t0
    th.join()


def test_b11r3_released_then_reclaimed_after_settle(client, monkeypatch):
    # Released-then-reclaimed shape: recovery releases the claim
    # (settle round one ends clean), then a redispatch re-claims the
    # same step inside the re-read window. Injected at the settle
    # boundary so the interleave is deterministic, not timed.
    c = client
    import time
    from threading import Thread
    from app import group_collab

    data = _relay(c, key="rr3c", chain=("g1", "g2")).json()
    run_id = data["run_id"]
    t0 = data["steps"][0]["task_id"]
    _claim_step(run_id, 1)

    def release():
        time.sleep(0.2)
        _set_step(run_id, 1, "pending", task_id=None, stamp=None)

    original = group_collab._await_dispatch_settle
    injected = []

    def settle_then_reclaim(rid, indexes, deadline=None):
        ok = original(rid, indexes, deadline=deadline)
        if ok and not injected:
            injected.append(True)
            _claim_step(run_id, 1)
            Thread(target=lambda: (time.sleep(0.4),
                                   _bind_step(run_id, 1, t0))).start()
        return ok

    monkeypatch.setattr(
        group_collab, "_await_dispatch_settle", settle_then_reclaim)
    th = Thread(target=release)
    th.start()
    r = c.get(f"/group-chats/{c.chat_id}/collab-runs/{run_id}",
              headers=ADMIN)
    r.raise_for_status()
    steps = r.json()["steps"]
    assert injected, "settle boundary was never reached"
    assert steps[1]["status"] == "dispatched"
    assert steps[1]["task_id"] == t0
    th.join()


def test_b12_stale_claim_recovery_surfaces(client):
    c = client
    from datetime import datetime, timedelta, timezone
    from app import group_collab, orchestration

    data = _relay(c, key="rb12", chain=("g1", "g2")).json()
    run_id = data["run_id"]
    chat_id = c.chat_id
    step_key = group_collab._step_key(chat_id, "rb12", 1)
    task = orchestration.create_task(
        "tenant-a", "g2", "b12 task", client_idempotency_key=step_key
    )
    created = task["task_id"]

    stale = (
        datetime.now(timezone.utc) - timedelta(seconds=3600)
    ).isoformat()
    with storage.connect() as conn:
        conn.execute(
            "UPDATE group_collab_steps SET status='dispatching', "
            "dispatch_claimed_at=? WHERE run_id=? AND step_index=1",
            (stale, run_id),
        )
        conn.execute(
            "DELETE FROM group_chat_tasks WHERE task_id=?", (created,)
        )

    r = c.get(f"/group-chats/{chat_id}/collab-runs/{run_id}", headers=ADMIN)
    r.raise_for_status()
    steps = r.json()["steps"]
    assert steps[1]["task_id"] == created
    assert steps[1]["status"] == "dispatched"

    with storage.connect() as conn:
        rows = conn.execute(
            "SELECT task_id FROM group_chat_tasks WHERE task_id=?",
            (created,),
        ).fetchall()
    assert len(rows) == 1

    rs = c.get(f"/group-chats/{chat_id}/room-strip", headers=ADMIN)
    rs.raise_for_status()
    members = rs.json()["members"]
    g2 = [m for m in members if m["agent_id"] == "g2"][0]
    assert created in g2["open_task_ids"]

    r2 = c.get(f"/group-chats/{chat_id}/collab-runs/{run_id}", headers=ADMIN)
    r2.raise_for_status()
    assert r2.json()["steps"][1]["task_id"] == created
    with storage.connect() as conn:
        n = conn.execute(
            "SELECT COUNT(*) FROM group_chat_tasks WHERE task_id=?",
            (created,),
        ).fetchone()[0]
    assert n == 1


