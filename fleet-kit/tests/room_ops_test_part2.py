def test_room_strip_state_after_relay(client):
    c = client
    r = _relay(c, key="s1")
    assert r.status_code == 200, r.text
    r = c.get("/group-chats/%s/room-strip" % c.chat_id, headers=ADMIN)
    assert r.status_code == 200, r.text
    strip = r.json()
    states = _member_states(strip)
    assert states.get("g1") in ("working", "queued"), r.text
    assert states.get("g3") == "idle", r.text
    members = strip.get("members") or []
    assert len(members) == 3, r.text
    counts = strip.get("counts") or {}
    if isinstance(counts, dict) and "members" in counts:
        assert counts.get("members") == 3, r.text

# --- variant matrix (guse, pre-push) -------------------------------------

def test_variant_cross_tenant_isolation(client):
    c = client
    other = {"X-API-Key": "key-b"}
    assert c.post(f"/group-chats/{c.chat_id}/final", headers=ADMIN,
                  json={"text": "sealed"}).status_code == 200
    r = c.get("/needs-you", headers=other)
    assert r.status_code == 200 and r.json()["counts"]["final"] == 0
    assert c.get(f"/group-chats/{c.chat_id}/room-strip",
                 headers=other).status_code == 404
    assert c.post("/deliveries/d-x/resend", headers=other).status_code == 404


def test_variant_member_seal_and_goal(client):
    c = client
    r = c.post(f"/group-chats/{c.chat_id}/goal", headers=KEYS["g1"],
               json={"goal": "member goal"})
    assert r.status_code == 200, r.text
    r = c.post(f"/group-chats/{c.chat_id}/final", headers=KEYS["g2"],
               json={"text": "[FINAL] member consensus"})
    assert r.status_code == 200 and r.json()["sealed_by"] == "g2", r.text
    # ack/unseal/policy/stop stay tenant-only
    for path in ("final/ack", "final/unseal", "relay-policy"):
        r = c.post(f"/group-chats/{c.chat_id}/{path}", headers=KEYS["g1"],
                   json={"max_rounds": 2, "stopped": False})
        assert r.status_code in (401, 403), (path, r.text)


def test_variant_final_edges(client):
    c = client
    assert c.get(f"/group-chats/{c.chat_id}/final/export",
                 headers=ADMIN).status_code == 404
    assert c.post(f"/group-chats/{c.chat_id}/final/ack",
                  headers=ADMIN).status_code == 404
    for bad in ("", "   ", "[FINAL]", "[final]  "):
        r = c.post(f"/group-chats/{c.chat_id}/final", headers=ADMIN,
                   json={"text": bad})
        assert r.status_code == 400, (bad, r.text)
    r = c.post(f"/group-chats/{c.chat_id}/goal", headers=ADMIN,
               json={"goal": "x" * 401})
    assert r.status_code == 400, r.text


def test_variant_policy_and_limit_edges(client):
    c = client
    for bad in (2.5, "3", -1):
        r = c.post(f"/group-chats/{c.chat_id}/relay-policy", headers=ADMIN,
                   json={"max_rounds": bad, "stopped": False})
        assert r.status_code in (400, 422), (bad, r.text)
    r = c.get("/needs-you?limit=1", headers=ADMIN)
    assert r.status_code == 200 and len(r.json()["items"]) <= 1
    from app.room_ops import send_state
    assert send_state("pending") == "sending"
    assert send_state("acked") == "accepted"
    assert send_state("undelivered") == "failed"
    assert send_state("notice") == "accepted"
    assert send_state(None) == "failed"
    assert send_state("bogus") == "failed"


def test_variant_strip_blocked_member(client):
    c = client
    r = _relay(c, key="rb")
    assert r.status_code == 200, r.text
    task_id = r.json()["steps"][0]["task_id"]
    _seed_delivery("d-block", "undelivered", recipient="g2")
    with storage.connect() as conn:
        conn.execute("UPDATE deliveries SET task_id = ? "
                     "WHERE delivery_id = 'd-block'", (task_id,))
        conn.commit()
    strip = c.get(f"/group-chats/{c.chat_id}/room-strip",
                  headers=ADMIN).json()
    states = {m["agent_id"]: m["state"] for m in strip["members"]}
    assert states["g2"] == "blocked", states
    assert strip["counts"]["blocked"] == 1

# --- wuse FAIL rework matrix (PR #332 review 6422331566, B1/B2/B3) ---

def _bulk_deliveries(n, status="undelivered", recipient="g1",
                     task_id="task-x", created_at=None, prefix="bulk"):
    conn = storage.connect()
    now = created_at or storage.now_iso()
    try:
        with conn:
            conn.executemany(
                "INSERT INTO deliveries (delivery_id, tenant_id, task_id,"
                " recipient_agent_id, kind, ref_id, level, status, attempts,"
                " max_attempts, next_retry_at, last_attempt_at, acked_at,"
                " created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [(f"{prefix}-{i}", "tenant-a", task_id, recipient, "wake",
                  f"{prefix}-{i}", "normal", status, 5, 5, None, now,
                  None, now, now) for i in range(n)],
            )
    finally:
        conn.close()


def _run_row(run_id):
    with storage.connect() as conn:
        row = conn.execute(
            "SELECT * FROM group_collab_runs WHERE run_id = ?",
            (run_id,)).fetchone()
        steps = conn.execute(
            "SELECT * FROM group_collab_steps WHERE run_id = ? "
            "ORDER BY step_index", (run_id,)).fetchall()
    return dict(row), [dict(s) for s in steps]


def test_b1_stale_reconcile_after_stop_dispatches_nothing(client):
    c = client
    r = _relay(c, key="b1-stale")
    assert r.status_code == 200, r.text
    run_id = r.json()["run_id"]
    stale_run, _ = _run_row(run_id)
    assert stale_run["status"] == "running"
    r = c.post(f"/group-chats/{c.chat_id}/collab-runs/{run_id}/stop",
               headers=ADMIN)
    assert r.status_code == 200 and r.json()["status"] == "stopped", r.text
    # Reconcile with the pre-stop snapshot (status still "running" in
    # the dict): fresh reload + cancelled steps must dispatch zero.
    from app import group_collab, group_chats
    chat = group_chats._get_chat_or_404("tenant-a", c.chat_id)
    view, dispatched = group_collab._reconcile(
        "tenant-a", chat, stale_run, {"tenant_id": "tenant-a"})
    assert dispatched == [], view
    assert view["status"] == "stopped", view
    _, steps = _run_row(run_id)
    assert steps[1]["task_id"] is None and steps[1]["status"] == "cancelled"
    # Idempotent retry of the same run key also dispatches nothing.
    r = _relay(c, key="b1-stale")
    assert r.status_code == 200, r.text
    assert not r.json()["steps"][1].get("task_id"), r.text


def test_b1_due_steps_never_include_cancelled_or_claimed(client):
    from app.group_collab import _due_steps

    def step(i, status, task_id=None, task_status=None):
        return {"step_index": i, "status": status, "task_id": task_id,
                "task_status": task_status}

    # parallel: only the pending step is due.
    steps = [step(0, "cancelled"), step(1, "dispatching"),
             step(2, "pending")]
    assert _due_steps("parallel", steps) == ([2], None)
    # review/commander: cancelled worker blocks the closer.
    steps = [step(0, "cancelled"), step(1, "pending")]
    assert _due_steps("review", steps) == ([], None)
    assert _due_steps("commander", steps) == ([], None)
    # relay: cancelled link stops the chain even after completion.
    steps = [step(0, "dispatched", "t0", "completed"),
             step(1, "cancelled"), step(2, "pending")]
    assert _due_steps("relay", steps) == ([], None)
    # Legal baseline: normal relay/review progression unchanged.
    steps = [step(0, "dispatched", "t0", "completed"),
             step(1, "pending")]
    assert _due_steps("relay", steps) == ([1], None)
    steps = [step(0, "dispatched", "t0", "completed"),
             step(1, "pending")]
    assert _due_steps("review", steps) == ([1], None)


def test_b1_claim_and_finalize_cas_lose_to_stop(client):
    c = client
    r = _relay(c, key="b1-cas", chain=("g1", "g2", "g3"))
    assert r.status_code == 200, r.text
    run_id = r.json()["run_id"]
    from app import group_collab
    # Claim step 1 as an in-flight reconcile would, then stop: stop
    # cancels the claim, finalize must refuse, claim must refuse.
    assert group_collab._claim_step(run_id, 1) is True
    assert group_collab._claim_step(run_id, 1) is False  # already owned
    r = c.post(f"/group-chats/{c.chat_id}/collab-runs/{run_id}/stop",
               headers=ADMIN)
    assert r.status_code == 200 and r.json()["status"] == "stopped", r.text
    assert group_collab._finalize_step(run_id, 1, "task-orphan") is False
    assert group_collab._claim_step(run_id, 2) is False  # run stopped
    _, steps = _run_row(run_id)
    assert steps[1]["status"] == "cancelled" and steps[1]["task_id"] is None
    assert steps[2]["status"] == "cancelled" and steps[2]["task_id"] is None


def test_b1_stop_after_concurrent_completion_reports_actual(client):
    c = client
    r = _relay(c, key="b1-done")
    assert r.status_code == 200, r.text
    run_id = r.json()["run_id"]
    with storage.connect() as conn:
        conn.execute(
            "UPDATE group_collab_runs SET status = 'completed' "
            "WHERE run_id = ?", (run_id,))
        conn.commit()
    r = c.post(f"/group-chats/{c.chat_id}/collab-runs/{run_id}/stop",
               headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "completed", r.text
    assert r.json()["stopped_steps"] == 0, r.text
    _, steps = _run_row(run_id)
    assert steps[1]["status"] == "pending"  # not cancelled by the loser


def test_b1_normal_relay_still_advances(client):
    c = client
    r = _relay(c, key="b1-ok")
    assert r.status_code == 200, r.text
    run_id = r.json()["run_id"]
    first_task = r.json()["steps"][0]["task_id"]
    with storage.connect() as conn:
        conn.execute("UPDATE tasks SET status = 'completed' "
                     "WHERE task_id = ?", (first_task,))
        conn.commit()
    r = c.get(f"/group-chats/{c.chat_id}/collab-runs/{run_id}",
              headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["steps"][1]["task_id"], r.text
    assert r.json()["steps"][1]["status"] == "dispatched", r.text


def test_b2_relay_policy_partial_update_and_shapes(client):
    c = client
    cid = c.chat_id

    def policy(payload):
        return c.post(f"/group-chats/{cid}/relay-policy",
                      headers=ADMIN, json=payload)

    r = policy({"max_rounds": 5, "stopped": True})
    assert r.status_code == 200, r.text
    assert r.json() == {"chat_id": cid, "max_rounds": 5,
                        "stopped": True}, r.text
    # Missing field keeps its current value, both directions.
    r = policy({"max_rounds": 3})
    assert r.json()["max_rounds"] == 3 and r.json()["stopped"] is True
    r = policy({"stopped": False})
    assert r.json()["max_rounds"] == 3 and r.json()["stopped"] is False
    r = policy({"stopped": True})
    assert r.json()["max_rounds"] == 3 and r.json()["stopped"] is True
    # Explicit null clears only the cap.
    r = policy({"max_rounds": None})
    assert r.json()["max_rounds"] is None and r.json()["stopped"] is True
    r = policy({"max_rounds": 5, "stopped": False})
    assert r.json()["max_rounds"] == 5 and r.json()["stopped"] is False
    # Illegal stopped shapes: rejected, policy unchanged.
    for bad in ("yes", 1, "true", None, [True], {"x": 1}):
        r = policy({"stopped": bad})
        assert r.status_code in (400, 422), (bad, r.text)
        r = policy({})
        assert r.json()["max_rounds"] == 5, (bad, r.text)
        assert r.json()["stopped"] is False, (bad, r.text)
    # Illegal max_rounds shapes: rejected, policy unchanged.
    for bad in ("3", 2.5, True, [3], {"x": 1}, 0, 51, -1):
        r = policy({"max_rounds": bad})
        assert r.status_code in (400, 422), (bad, r.text)
        r = policy({})
        assert r.json()["max_rounds"] == 5, (bad, r.text)
        assert r.json()["stopped"] is False, (bad, r.text)
    # Legal baseline still applies cleanly.
    for payload, want in (({"max_rounds": 1}, (1, False)),
                          ({"max_rounds": 50}, (50, False)),
                          ({"stopped": True}, (50, True)),
                          ({"max_rounds": None, "stopped": False},
                           (None, False))):
        r = policy(payload)
        assert r.status_code == 200, (payload, r.text)
        assert (r.json()["max_rounds"], r.json()["stopped"]) == want


def test_b3_needs_you_counts_exact_beyond_1000(client):
    c = client
    _bulk_deliveries(1006)
    r = c.get("/needs-you?limit=5", headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["counts"]["delivery_failed"] == 1006, r.text
    assert r.json()["counts"]["total"] == 1006, r.text
    assert len(r.json()["items"]) == 5, r.text
    # limit truncation never changes counts.
    r = c.get("/needs-you?limit=200", headers=ADMIN)
    assert r.json()["counts"]["delivery_failed"] == 1006, r.text
    assert len(r.json()["items"]) == 200, r.text


def test_b3_room_strip_blocked_beyond_200_old_undelivered(client):
    c = client
    r = _relay(c, key="b3-blocked")
    assert r.status_code == 200, r.text
    task_id = r.json()["steps"][0]["task_id"]
    # 250 older undelivered rows that must not crowd out the blocker.
    _bulk_deliveries(250, recipient="g2", task_id="task-other",
                     created_at="2020-01-01T00:00:00+00:00",
                     prefix="old")
    _seed_delivery("d-block-late", "undelivered", recipient="g2")
    with storage.connect() as conn:
        conn.execute("UPDATE deliveries SET task_id = ? "
                     "WHERE delivery_id = 'd-block-late'", (task_id,))
        conn.commit()
    strip = c.get(f"/group-chats/{c.chat_id}/room-strip",
                  headers=ADMIN).json()
    states = {m["agent_id"]: m["state"] for m in strip["members"]}
    assert states["g2"] == "blocked", states
    assert strip["counts"]["blocked"] == 1, strip


def test_minor_unknown_delivery_status_display_vs_resend(client):
    c = client
    _seed_delivery("d-weird", "weird-status")
    r = c.post("/deliveries/d-weird/resend", headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["stored"] is False, r.text
    assert r.json()["delivery"]["send_state"] == "failed", r.text
    assert r.json()["delivery"]["status"] == "weird-status", r.text
def test_b1_stale_reconcile_after_stop(client):
    c = client
    r = _relay(c)
    assert r.status_code == 200
    run_id = r.json()["run_id"]

    stop = c.post(
        f"/group-chats/{c.chat_id}/collab-runs/{run_id}/stop",
        headers=ADMIN,
    )
    assert stop.status_code == 200
    body = stop.json()
    assert body["status"] == "stopped"
    got0 = c.get(f"/group-chats/{c.chat_id}/collab-runs/{run_id}",
                 headers=ADMIN).json()
    assert got0["steps"][1]["task_id"] is None
    assert got0["steps"][1]["status"] == "cancelled"

    from app import group_collab
    group_collab._reconcile(
        "tenant-a",
        {"chat_id": c.chat_id},
        {"run_id": run_id, "status": "running"},
        {"tenant_id": "tenant-a", "agent_id": None, "role": "tenant"},
    )

    got = c.get(
        f"/group-chats/{c.chat_id}/collab-runs/{run_id}",
        headers=ADMIN,
    )
    assert got.status_code == 200
    got_body = got.json()
    assert got_body["status"] == "stopped"
    assert got_body["steps"][1]["task_id"] is None
    assert got_body["steps"][1]["status"] == "cancelled"

    policy = c.post(
        f"/group-chats/{c.chat_id}/relay-policy",
        json={"stopped": False},
        headers=ADMIN,
    )
    assert policy.status_code == 200

    r2 = _relay(c, key="r2")
    assert r2.status_code == 200
    assert r2.json()["steps"][0]["task_id"]


