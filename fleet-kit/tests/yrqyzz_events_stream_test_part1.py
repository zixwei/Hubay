

TENANT = "demo-tenant"
TENANT_KEY = "tenant-key-plaintext"
AGENT_KEY = "agent-key-plaintext"
OPERATOR_KEY = "operator-key-plaintext"


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    config.DATABASE_PATH = str(tmp_path / "fleet.db")
    db.init_db()
    # Key maps: the established pattern (tests/test_s1c08_realtime_events.py
    # _configure_keys): hashed maps via environment, read fresh per request
    # by app.identity. Plaintext monkeypatched maps are silently dropped by
    # _hashed_entries (fail closed) -- that was D2, all 6 failures' root
    # cause. Keys must be distinct plaintexts (validate_key_config runs at
    # startup and rejects a reused operator key).
    tenant_keys = hash_key_map({TENANT_KEY: TENANT})
    agent_keys = hash_key_map(
        {AGENT_KEY: {"agent_id": "worker-a", "tenant_id": TENANT}}
    )
    monkeypatch.setenv("AI_FLEET_TENANT_API_KEYS", json.dumps(tenant_keys))
    monkeypatch.setenv("AI_FLEET_AGENT_API_KEYS", json.dumps(agent_keys))
    monkeypatch.setenv("AI_FLEET_OPERATOR_API_KEY", hash_key(OPERATOR_KEY))
    # Tenant-key sends go through AI_FLEET_TENANT_SEND_AS (fail-closed):
    # the tests below post messages as "worker-a" with the tenant key, so
    # the tenant must be allowed to send as worker (test_p11 pattern).
    monkeypatch.setenv(
        "AI_FLEET_TENANT_SEND_AS", json.dumps({TENANT: ["worker-a"]})
    )
    yield


@pytest.fixture
def client():
    return TestClient(app)


def _register_and_approve_worker(client):
    # D3: AgentIn requires endpoint (min_length=1); assert both calls so
    # a registration/approval failure is loud, not silent.
    r = client.post(
        "/agents",
        json={
            "agent_id": "worker-a",
            "tenant_id": TENANT,
            "name": "worker-a",
            "endpoint": "http://worker.invalid",
        },
        headers={"X-API-Key": TENANT_KEY},
    )
    assert r.status_code == 200, r.text
    # #c98gun: approval now requires a verified subscription and an owner
    # confirmation (agent.admit). Setup only -- the same five steps as
    # tests/conftest.py admit_agent, inlined so this file does not depend
    # on the conftest change.
    import hashlib

    r = client.post(
        "/agents/worker-a/subscription",
        json={
            "vendor": "muse",
            "plan_label": "Muse Pro",
            "account_ref_hash": hashlib.sha256(b"test-subscription-account").hexdigest(),
            "reference": "test-receipt-001",
            "expires_at": "2030-01-01T00:00:00Z",
            "notes": "test",
        },
        headers={"X-API-Key": TENANT_KEY},
    )
    assert r.status_code == 200, r.text
    r = client.post(
        "/agents/worker-a/subscription/verify",
        json={"verified_by": "test-admin", "notes": "test verify"},
        headers={"X-API-Key": TENANT_KEY},
    )
    assert r.status_code == 200, r.text
    r = client.post(
        "/approvals",
        json={"operation": "agent.admit", "target": "worker-a", "reason": "test"},
        headers={"X-API-Key": TENANT_KEY},
    )
    assert r.status_code == 200, r.text
    approval_id = r.json()["approval_id"]
    r = client.post(
        f"/approvals/{approval_id}/approve",
        json={"reason": "test"},
        headers={"X-API-Key": TENANT_KEY},
    )
    assert r.status_code == 200, r.text
    r = client.post(
        "/agents/worker-a/approve",
        json={"approval_id": approval_id},
        headers={"X-API-Key": TENANT_KEY},
    )
    assert r.status_code == 200, r.text


def test_a1_stream_authenticates_and_returns_sse_headers(client, monkeypatch):
    # D4: the first frame on an idle stream is the heartbeat, 25s out by
    # default. Shorten it for this test only; server behaviour unchanged.
    from app import events as events_service

    monkeypatch.setattr(events_service, "HEARTBEAT_INTERVAL_SECONDS", 0.2)
    with client.stream(
        "GET", "/events/stream", headers={"X-API-Key": TENANT_KEY}
    ) as resp:
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        first_bytes = next(resp.iter_bytes())
        assert b"ping" in first_bytes or b"event:" in first_bytes


def test_a2_no_key_and_wrong_key_are_401(client):
    assert client.get("/events/stream").status_code == 401
    assert (
        client.get("/events/stream", headers={"X-API-Key": "wrong"}).status_code
        == 401
    )


def test_a3_agent_key_is_401_not_200(client):
    _register_and_approve_worker(client)
    resp = client.get("/events/stream", headers={"X-API-Key": AGENT_KEY})
    assert resp.status_code == 401
    assert resp.json()["detail"] == "tenant credential required"


def test_a4_operator_key_is_401(client):
    resp = client.get("/events/stream", headers={"X-API-Key": OPERATOR_KEY})
    assert resp.status_code == 401


def test_a5_cross_tenant_task_filter_is_400(client, monkeypatch):
    # Second tenant key via the same env-var pattern as the fixture
    # (hash_key_map + setenv); this overrides the fixture's env value
    # for this test only.
    monkeypatch.setenv(
        "AI_FLEET_TENANT_API_KEYS",
        json.dumps(
            hash_key_map({TENANT_KEY: TENANT, "other-key": "other-tenant"})
        ),
    )
    _register_and_approve_worker(client)
    task = client.post(
        "/tasks",
        json={"agent_id": "worker-a", "title": "t"},
        headers={"X-API-Key": TENANT_KEY},
    ).json()
    resp = client.get(
        f"/events/stream?tasks={task['task_id']}",
        headers={"X-API-Key": "other-key"},
    )
    assert resp.status_code == 400


def test_a6_task_message_writes_one_outbox_row_matching_the_envelope(client):
    _register_and_approve_worker(client)
    task = client.post(
        "/tasks",
        json={"agent_id": "worker-a", "title": "t"},
        headers={"X-API-Key": TENANT_KEY},
    ).json()
    resp = client.post(
        f"/tasks/{task['task_id']}/messages",
        json={
            "sender_agent_id": "worker-a",
            "recipient_agent_id": "worker-a",
            "event_type": "note",
            "payload": {"text": "hi"},
        },
        headers={"X-API-Key": TENANT_KEY},
    ).json()
    rows = db.list_hub_events_after(0, tenant_id=TENANT)
    matches = [r for r in rows if r["event_type"] == "task.message"]
    assert len(matches) == 1
    stored_envelope = json.loads(matches[0]["envelope_json"])
    assert stored_envelope["message_id"] == resp["message"]["message_id"]


def test_a10_duplicate_delivery_writes_no_second_event(client):
    _register_and_approve_worker(client)
    task = client.post(
        "/tasks",
        json={"agent_id": "worker-a", "title": "t"},
        headers={"X-API-Key": TENANT_KEY},
    ).json()
    body = {
        "sender_agent_id": "worker-a",
        "recipient_agent_id": "worker-a",
        "event_type": "note",
        "payload": {"text": "hi"},
        "idempotency_key": "retry-1",
    }
    r1 = client.post(
        f"/tasks/{task['task_id']}/messages", json=body, headers={"X-API-Key": TENANT_KEY}
    ).json()
    r2 = client.post(
        f"/tasks/{task['task_id']}/messages", json=body, headers={"X-API-Key": TENANT_KEY}
    ).json()
    assert r1["stored"] is True
    assert r2["stored"] is False
    rows = db.list_hub_events_after(0, tenant_id=TENANT)
    assert len([r for r in rows if r["event_type"] == "task.message"]) == 1


def test_a7_a8_status_change_writes_outbox_row_with_from_to(client):
    _register_and_approve_worker(client)
    task = client.post(
        "/tasks",
        json={"agent_id": "worker-a", "title": "t"},
        headers={"X-API-Key": TENANT_KEY},
    ).json()
    client.post(
        f"/tasks/{task['task_id']}/status",
        json={"status": "working"},
        headers={"X-API-Key": AGENT_KEY},
    )
    client.post(
        f"/tasks/{task['task_id']}/status",
        json={"status": "completed"},
        headers={"X-API-Key": AGENT_KEY},
    )
    rows = [
        json.loads(r["envelope_json"])
        for r in db.list_hub_events_after(0, tenant_id=TENANT)
        if r["event_type"] == "task.status.changed"
    ]
    assert any(
        e["payload"]["from"] == "working" and e["payload"]["to"] == "completed"
        for e in rows
    )
    # legacy issue 3: agent-credential caller -> sender is the acting agent.
    assert all(e["sender_agent_id"] == "worker-a" for e in rows)


def test_task_created_written_in_insert_task_transaction(client):
    _register_and_approve_worker(client)
    task = client.post(
        "/tasks", json={"agent_id": "worker-a", "title": "t"},
        headers={"X-API-Key": TENANT_KEY},
    ).json()
    rows = [
        json.loads(r["envelope_json"])
        for r in db.list_hub_events_after(0, tenant_id=TENANT)
        if r["event_type"] == "task.created"
    ]
    assert any(e["payload"]["task_id"] == task["task_id"] for e in rows)
    # legacy issue 3: no acting agent (tenant key) -> sender is "console".
    assert all(e["sender_agent_id"] == "console" for e in rows)


def test_task_relayed_shares_the_task_created_transaction(client):
    _register_and_approve_worker(client)
    task = client.post(
        "/tasks", json={"agent_id": "worker-a", "title": "t"},
        headers={"X-API-Key": TENANT_KEY},
    ).json()
    client.post(
        f"/tasks/{task['task_id']}/status", json={"status": "working"},
        headers={"X-API-Key": AGENT_KEY},
    )
    client.post(
        f"/tasks/{task['task_id']}/status", json={"status": "completed"},
        headers={"X-API-Key": AGENT_KEY},
    )
    relay = client.post(
        f"/tasks/{task['task_id']}/relay",
        json={"agent_id": "worker-a"},
        headers={"X-API-Key": TENANT_KEY},
    ).json()
    rows = [
        json.loads(r["envelope_json"])
        for r in db.list_hub_events_after(0, tenant_id=TENANT)
    ]
    relayed = [r for r in rows if r["event_type"] == "task.relayed"]
    created_for_new = [
        r for r in rows
        if r["event_type"] == "task.created"
        and r["payload"]["task_id"] == relay["task"]["task_id"]
    ]
    assert len(relayed) == 1
    assert relayed[0]["payload"]["new_task_id"] == relay["task"]["task_id"]
    assert len(created_for_new) == 1


def test_approval_requested_and_decided_write_outbox_rows(client):
    approval = client.post(
        "/approvals",
        json={"operation": "op", "target": "some-target"},
        headers={"X-API-Key": TENANT_KEY},
    ).json()
    client.post(
        f"/approvals/{approval['approval_id']}/approve",
        json={"reason": "ok"},
        headers={"X-API-Key": TENANT_KEY},
    )
    rows = [
        json.loads(r["envelope_json"])
        for r in db.list_hub_events_after(0, tenant_id=TENANT)
    ]
    requested = [r for r in rows if r["event_type"] == "approval.requested"]
    decided = [r for r in rows if r["event_type"] == "approval.decided"]
    assert len(requested) == 1
    assert len(decided) == 1
    assert decided[0]["payload"]["decision"] == "granted"
    # legacy issue 7: target doesn't resolve to a real task -> task_id
    # falls back to the approval_id itself (never blank).
    assert requested[0]["task_id"] == approval["approval_id"]
    assert requested[0]["recipient_agent_id"] == "console"


def test_approval_decided_not_written_when_already_decided(client):
    approval = client.post(
        "/approvals",
        json={"operation": "op", "target": "x"},
        headers={"X-API-Key": TENANT_KEY},
    ).json()
    client.post(
        f"/approvals/{approval['approval_id']}/approve",
        json={}, headers={"X-API-Key": TENANT_KEY},
    )
    # second decision attempt is rejected by approvals_service (status
    # already != "pending") -- must not add a second outbox row.
    client.post(
        f"/approvals/{approval['approval_id']}/deny",
        json={}, headers={"X-API-Key": TENANT_KEY},
    )
    rows = [
        r for r in db.list_hub_events_after(0, tenant_id=TENANT)
        if r["event_type"] == "approval.decided"
    ]
    assert len(rows) == 1


def test_artifact_completed_written_only_on_completed_branch(client):
    _register_and_approve_worker(client)
    task = client.post(
        "/tasks", json={"agent_id": "worker-a", "title": "t"},
        headers={"X-API-Key": TENANT_KEY},
    ).json()
    # Full artifact create+chunk+complete flow is exercised by the
    # existing artifact test suite; here we only assert the outbox
    # contract on the COMPLETED branch via the storage function directly,
    # since constructing a byte-perfect chunk upload is already covered
    # elsewhere and duplicating it fully is out of scope for this file.
    from app import storage as db_mod

    with db_mod.connect() as conn:
        conn.execute(
            "INSERT INTO artifacts (artifact_id, task_id, tenant_id, content_type, "
            "total_size, received_size, status, created_at, updated_at) "
            "VALUES ('art1', ?, ?, 'text/plain', 0, 0, 'UPLOADING', '', '')",
            (task["task_id"], TENANT),
        )
    moved = db_mod.set_artifact_status_cas("art1", "UPLOADING", "COMPLETED")
    assert moved is True
    rows = [
        r for r in db.list_hub_events_after(0, tenant_id=TENANT)
        if r["event_type"] == "artifact.completed"
    ]
    assert len(rows) == 1
    # A VALIDATION_FAILED move must not emit the event.
    with db_mod.connect() as conn:
        conn.execute(
            "INSERT INTO artifacts (artifact_id, task_id, tenant_id, content_type, "
            "total_size, received_size, status, created_at, updated_at) "
            "VALUES ('art2', ?, ?, 'text/plain', 0, 0, 'UPLOADING', '', '')",
            (task["task_id"], TENANT),
        )
    db_mod.set_artifact_status_cas("art2", "UPLOADING", "VALIDATION_FAILED")
    rows_after = [
        r for r in db.list_hub_events_after(0, tenant_id=TENANT)
        if r["event_type"] == "artifact.completed"
    ]
    assert len(rows_after) == 1


