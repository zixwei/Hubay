def test_f6r_surrogate_approval_payloads_never_500(hub):
    # F6r (PR310 round 6): a lone surrogate reaching payload_target's
    # strict UTF-8 encode crashed approval-gated REST calls with an
    # untyped 500. Cleaning inside payload_target (U+FFFD, matching
    # stored-state degradation) answers the typed 403 instead, and
    # clean-payload binding is unchanged.
    import hashlib

    lone = "\ud800"
    clean = {"title": "t", "deliverables": ["PR"]}
    canonical = json.dumps(clean, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":"))
    assert mcp_policy.payload_target("fleet", clean) == \
        "fleet:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    assert mcp_policy.payload_target("fleet", {"x": f"a{lone}b"}) == \
        mcp_policy.payload_target("fleet", {"x": "a\ufffdb"})
    assert mcp_policy.payload_target("fleet", {"x": f"a{lone}b"}) != \
        mcp_policy.payload_target("fleet", {"x": "a?b"})

    def raw_post(path, headers, payload):
        return hub.post(path, headers={**headers,
                                       "Content-Type": "application/json"},
                        content=json.dumps(payload).encode("utf-8"))

    six = {
        "instruction": {"text": "do it", "kind": "relay", "source": "muse"},
        "deliverables": ["PR"],
        "acceptance_criteria": [{"text": "CI", "check": "gh"}],
        "non_goals": [{"text": "no", "judge": "diff"}],
    }
    for i, poison in enumerate([
            {"deliverables": [f"PR{lone}"]},
            {"depends_on": [f"T-0{lone}"]},
            {"unresolved": [f"wait{lone}"]},
            {"hub_task_id": f"hub{lone}"}]):
        r = raw_post("/fleet/tasks", MUSE_REST, {
            "task_id": f"T-F6R-{i}", "title": "urgent fleet",
            "level": "urgent", **six, **poison})
        # Fleet dispatch is ALLOW now: never a surrogate 500.
        assert r.status_code != 500, r.text

    # Urgent send_message with surrogate payload text: 200, not 500.
    r = hub.post("/tasks", headers=ADMIN, json={
        "agent_id": "muse", "title": "f6r host", "level": "normal"})
    assert r.status_code == 200, r.text
    task_id = r.json()["task_id"]
    r = raw_post(f"/tasks/{task_id}/messages", MUSE_REST, {
        "sender_agent_id": "muse", "recipient_agent_id": "wuse",
        "event_type": "reply", "level": "urgent",
        "payload": {"text": f"hi{lone}there"}})
    assert r.status_code == 200, r.text

    # Agent cancel with surrogate reason: 403, not 500.
    r = hub.post("/tasks", headers=MUSE_REST, json={
        "agent_id": "wuse", "title": "f6r cancel host"})
    assert r.status_code == 200, r.text
    task_id = r.json()["task_id"]
    r = raw_post(f"/tasks/{task_id}/status", MUSE_REST, {
        "status": "cancelled", "reason": f"stop{lone}now"})
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["error"] == "approval_required"


def test_f6r_residual_granted_spends_surrogate_payloads(hub):
    # F6r-residual (PR310 round 7): the ungranted step answered 403,
    # but granted spends then persisted/returned the raw surrogate:
    # urgent send_message 500d and poisoned GET messages, agent and
    # tenant cancel 400d on the codec (grant burned, task unmoved),
    # return 500d. Cleaning at the persistence boundary must make
    # every granted spend execute, with binding unchanged (a mutated
    # spend is still refused and does not consume the grant).
    lone = "\ud800"
    fffd = "\ufffd"

    def raw_post(path, headers, payload):
        return hub.post(path, headers={**headers,
                                       "Content-Type": "application/json"},
                        content=json.dumps(payload).encode("utf-8"))

    # Urgent send_message: ALLOW now, direct 200, degraded, list 200.
    r = hub.post("/tasks", headers=ADMIN, json={
        "agent_id": "muse", "title": "f6r-residual host",
        "level": "normal"})
    assert r.status_code == 200, r.text
    task_id = r.json()["task_id"]
    msg = {"sender_agent_id": "muse", "recipient_agent_id": "wuse",
           "event_type": "reply", "level": "urgent",
           "payload": {"text": f"hi{lone}there",
                       "nested": {f"k{lone}": [f"v{lone}"]}}}
    r = raw_post(f"/tasks/{task_id}/messages", MUSE_REST, msg)
    assert r.status_code == 200, r.text
    assert r.json()["message"]["payload"]["text"] == f"hi{fffd}there"
    r = hub.get(f"/tasks/{task_id}/messages", headers=ADMIN)
    assert r.status_code == 200, r.text
    texts = [m["payload"].get("text") for m in r.json()]
    assert f"hi{fffd}there" in texts

    # Normal-level send with surrogate payload: 200 + list still 200.
    r = raw_post(f"/tasks/{task_id}/messages", MUSE_REST, {
        "sender_agent_id": "muse", "recipient_agent_id": "wuse",
        "event_type": "reply", "level": "normal",
        "payload": {"text": f"plain{lone}note"}})
    assert r.status_code == 200, r.text
    r = hub.get(f"/tasks/{task_id}/messages", headers=ADMIN)
    assert r.status_code == 200, r.text

    # Already-stored poison (pre-fix row) must not poison the list:
    # insert a raw surrogate payload row directly, then list.
    from app.messaging import build_envelope, now_iso
    env = build_envelope(
        tenant_id="tenant-a", sender_agent_id="muse",
        recipient_agent_id="wuse", task_id=task_id,
        event_type="reply", payload={"text": "seed"})
    with storage.connect() as conn:
        conn.execute(
            "INSERT INTO messages (idempotency_key, message_id, "
            "event_id, task_id, tenant_id, sender_agent_id, "
            "recipient_agent_id, event_type, payload, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (env["idempotency_key"] + ":poison", "poison-msg-1",
             env["event_id"], task_id, "tenant-a", "muse", "wuse",
             "reply", json.dumps({"text": f"old{lone}poison"}),
             now_iso()))
        conn.commit()
    r = hub.get(f"/tasks/{task_id}/messages", headers=ADMIN)
    assert r.status_code == 200, r.text
    texts = [m["payload"].get("text") for m in r.json()]
    assert f"old{fffd}poison" in texts

    # Agent cancel granted spend: 200 + cancelled (grant not burned
    # by a codec 400).
    r = hub.post("/tasks", headers=MUSE_REST, json={
        "agent_id": "wuse", "title": "f6r-residual cancel host"})
    assert r.status_code == 200, r.text
    cancel_id = r.json()["task_id"]
    r = raw_post(f"/tasks/{cancel_id}/status", MUSE_REST, {
        "status": "cancelled", "reason": f"stop{lone}now"})
    assert r.status_code == 403, r.text
    approval_id = r.json()["detail"]["approval_id"]
    _grant(hub, approval_id)
    r = raw_post(f"/tasks/{cancel_id}/status", MUSE_REST, {
        "status": "cancelled", "reason": f"stop{lone}now",
        "approval_id": approval_id})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled"
    assert r.json()["failure_reason"] == f"stop{fffd}now"
    assert _approval(hub, approval_id)["used"] == 1

    # Tenant cancel with surrogate reason: 200 + cancelled.
    r = hub.post("/tasks", headers=ADMIN, json={
        "agent_id": "wuse", "title": "f6r-residual tenant cancel",
        "level": "normal"})
    assert r.status_code == 200, r.text
    tenant_id = r.json()["task_id"]
    r = raw_post(f"/tasks/{tenant_id}/status", ADMIN, {
        "status": "cancelled", "reason": f"halt{lone}here"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled"
    assert r.json()["failure_reason"] == f"halt{fffd}here"

    # Return with surrogate reason: not 500, lands cancelled.
    r = hub.post("/tasks", headers=MUSE_REST, json={
        "agent_id": "wuse", "title": "f6r-residual return host"})
    assert r.status_code == 200, r.text
    return_id = r.json()["task_id"]
    r = raw_post(f"/tasks/{return_id}/return", WUSE_REST, {
        "reason": f"cannot{lone}do"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled"
    assert r.json()["failure_reason"] == f"cannot{fffd}do"

    # Constrained-field surrogates answer a typed 422, never a 500
    # from rendering the echoed validation input.
    r = raw_post(f"/tasks/{tenant_id}/status", ADMIN, {
        "status": f"cancelled{lone}", "reason": "x"})
    assert r.status_code == 422, r.text
    r = raw_post(f"/tasks/{task_id}/messages", MUSE_REST, {
        "sender_agent_id": "muse", "recipient_agent_id": "wuse",
        "event_type": f"reply{lone}", "level": "normal",
        "payload": {"text": "x"}})
    assert r.status_code == 422, r.text


