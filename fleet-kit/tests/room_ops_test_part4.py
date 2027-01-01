def test_b12_dispatched_unmapped_repaired(client):
    c = client
    data = _relay(c, key="r1", chain=("g1", "g2")).json()
    run_id = data["run_id"]
    t0 = data["steps"][0]["task_id"]

    with storage.connect() as conn:
        conn.execute("DELETE FROM group_chat_tasks WHERE task_id=?", (t0,))

    r = c.get(
        f"/group-chats/{c.chat_id}/collab-runs/{run_id}", headers=ADMIN
    )
    r.raise_for_status()

    with storage.connect() as conn:
        n = conn.execute(
            "SELECT COUNT(*) FROM group_chat_tasks WHERE task_id=?", (t0,)
        ).fetchone()[0]
    assert n == 1


def test_b13_finalize_loser_does_not_kill_bound_task(client):
    c = client
    from app import group_collab

    data = _relay(c, key="r1", chain=("g1", "g2")).json()
    run_id = data["run_id"]
    t0 = data["steps"][0]["task_id"]
    role0 = data["steps"][0]["role"]

    ok = group_collab._finalize_and_surface(
        "tenant-a",
        {"chat_id": c.chat_id, "name": "room"},
        {
            "run_id": run_id,
            "chat_id": c.chat_id,
            "mode": "relay",
            "goal": "g",
            "client_idempotency_key": "r1",
        },
        {"step_index": 0, "agent_id": "g1", "role": role0},
        t0,
        {"tenant_id": "tenant-a", "agent_id": None, "role": "tenant"},
        [],
    )
    assert ok is True

    with storage.connect() as conn:
        status = conn.execute(
            "SELECT status FROM tasks WHERE task_id=?", (t0,)
        ).fetchone()[0]
    assert status != "cancelled"


def test_b14_crash_then_stop_disposes_task(client):
    c = client
    from datetime import datetime, timezone
    from app import group_collab, orchestration

    data = _relay(c, key="rb14", chain=("g1", "g2")).json()
    run_id = data["run_id"]
    chat_id = c.chat_id
    step_key = group_collab._step_key(chat_id, "rb14", 1)
    task = orchestration.create_task(
        "tenant-a", "g2", "b14 task", client_idempotency_key=step_key
    )
    created = task["task_id"]

    now = datetime.now(timezone.utc).isoformat()
    with storage.connect() as conn:
        conn.execute(
            "UPDATE group_collab_steps SET status='dispatching', "
            "dispatch_claimed_at=? WHERE run_id=? AND step_index=1",
            (now, run_id),
        )

    r = c.post(
        f"/group-chats/{chat_id}/collab-runs/{run_id}/stop", headers=ADMIN
    )
    assert r.status_code == 200
    assert r.json()["status"] == "stopped"

    with storage.connect() as conn:
        tstatus = conn.execute(
            "SELECT status FROM tasks WHERE task_id=?", (created,)
        ).fetchone()[0]
    assert tstatus == "cancelled"

    rr = c.get(f"/group-chats/{chat_id}/collab-runs/{run_id}", headers=ADMIN)
    rr.raise_for_status()
    step1 = rr.json()["steps"][1]
    assert step1["status"] == "cancelled"
    assert step1["task_id"] is None


def test_b14_cancelled_marker_recovery_disposes(client):
    c = client
    from datetime import datetime, timedelta, timezone
    from app import group_collab, orchestration

    data = _relay(c, key="rb14b", chain=("g1", "g2")).json()
    run_id = data["run_id"]
    chat_id = c.chat_id
    step_key = group_collab._step_key(chat_id, "rb14b", 1)
    task = orchestration.create_task(
        "tenant-a", "g2", "b14b task", client_idempotency_key=step_key
    )
    created = task["task_id"]

    stale = (
        datetime.now(timezone.utc) - timedelta(seconds=3600)
    ).isoformat()
    with storage.connect() as conn:
        conn.execute(
            "UPDATE group_collab_steps SET status='cancelled', "
            "dispatch_claimed_at=? WHERE run_id=? AND step_index=1",
            (stale, run_id),
        )

    r = c.get(f"/group-chats/{chat_id}/collab-runs/{run_id}", headers=ADMIN)
    r.raise_for_status()

    with storage.connect() as conn:
        tstatus = conn.execute(
            "SELECT status FROM tasks WHERE task_id=?", (created,)
        ).fetchone()[0]
        stamp = conn.execute(
            "SELECT dispatch_claimed_at FROM group_collab_steps "
            "WHERE run_id=? AND step_index=1",
            (run_id,),
        ).fetchone()[0]
    assert tstatus == "cancelled"
    assert stamp is None


def test_b11_future_stamp_is_stale(client):
    c = client
    from datetime import datetime, timedelta, timezone

    data = _relay(c, key="rfut", chain=("g1", "g2")).json()
    run_id = data["run_id"]

    future = (
        datetime.now(timezone.utc) + timedelta(seconds=3600)
    ).isoformat()
    with storage.connect() as conn:
        conn.execute(
            "UPDATE group_collab_steps SET status='dispatching', "
            "dispatch_claimed_at=? WHERE run_id=? AND step_index=1",
            (future, run_id),
        )

    r = c.get(
        f"/group-chats/{c.chat_id}/collab-runs/{run_id}", headers=ADMIN
    )
    r.raise_for_status()
    step1 = r.json()["steps"][1]
    assert step1["status"] == "pending"
    assert step1["task_id"] is None
