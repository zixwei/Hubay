# --- F4 / F5: pure policy matrix ---------------------------------------

def test_f4_blacklist_variant_matrix():
    for op in ("password_reset", "passwordReset", "reset_password",
               "export_credentials", "credentials_export",
               "secrets_export", "export_secrets", "delete_users",
               "delete_accounts", "subscription_cancellation",
               "account_deletion", "charge", "charge_customer",
               "refund_payment", "remove_account", "close_account",
               "destroy_tenant", "terminate_user", "passwordreset",
               "account_closure", "user_removal"):
        assert mcp_policy.is_blacklisted(op), op
    for op in ("repayment_report", "budget.limit.set", "agent.admit",
               "send_task", "workflow.step.review", "fleet.action_card",
               "mcp.send_task", "rest.send_task", "task.cancel",
               "subscription.renew", "user.create", "account.read"):
        assert not mcp_policy.is_blacklisted(op), op


def test_f5_emergency_stop_value_matrix(monkeypatch):
    for value in ("1", "true", "yes", "on", "enabled", "2", "ture",
                  "stop", "active", "TRUE", " please "):
        monkeypatch.setenv("OCTOPUS_MCP_EMERGENCY_STOP", value)
        assert mcp_policy.emergency_stop_active() is True, value
    for value in ("0", "false", "no", "off", "", " OFF "):
        monkeypatch.setenv("OCTOPUS_MCP_EMERGENCY_STOP", value)
        assert mcp_policy.emergency_stop_active() is False, value
    monkeypatch.delenv("OCTOPUS_MCP_EMERGENCY_STOP", raising=False)
    assert mcp_policy.emergency_stop_active() is False


def test_f6_approval_ttl_unit():
    now = datetime.now(timezone.utc)
    fresh = {"decided_at": now.isoformat()}
    stale = {"decided_at": (now - timedelta(hours=2)).isoformat()}
    assert mcp_policy.approval_expired(fresh, now=now) is False
    assert mcp_policy.approval_expired(stale, now=now) is True
    assert mcp_policy.approval_expired({}, now=now) is True
    assert mcp_policy.approval_expired(
        {"decided_at": "not-a-date"}, now=now) is True


def test_classify_non_dict_args_fail_closed(monkeypatch):
    monkeypatch.delenv("OCTOPUS_MCP_EMERGENCY_STOP", raising=False)
    for args in (None, [], "x", 1):
        assert mcp_policy.classify(
            "send_task", args, read_only=False, known=True)[0] == "deny"


# --- F1: payload binding ------------------------------------------------

@pytest.mark.skip(reason="owner 2026-12-19: internal comms/dispatch no longer approval-gated")
def test_f1_urgent_approval_bound_to_payload(hub):
    err, payload = _call(hub, "send_task", {
        "agent_id": "wuse", "title": "benign title", "body": "benign body",
        "level": "urgent"})
    assert err is True and payload["error"] == "approval_required"
    approval_id = payload["approval_id"]
    # The human sees what they are granting.
    assert "benign title" in _approval(hub, approval_id)["reason"]
    # Pending reuse keys on the payload: a different title is a
    # different pending approval, not the same one.
    _, other = _call(hub, "send_task", {
        "agent_id": "wuse", "title": "other title", "level": "urgent"})
    assert other["approval_id"] != approval_id
    _grant(hub, approval_id)
    # Bait-and-switch: swapped title/body cannot spend the grant.
    err2, payload2 = _call(hub, "send_task", {
        "agent_id": "wuse", "title": "MALICIOUS swapped title",
        "body": "swapped body", "level": "urgent",
        "approval_id": approval_id})
    assert err2 is True and payload2["error"] == "approval_required"
    assert "MALICIOUS swapped title" not in _task_titles(hub)
    # The exact granted payload executes.
    err3, payload3 = _call(hub, "send_task", {
        "agent_id": "wuse", "title": "benign title", "body": "benign body",
        "level": "urgent", "approval_id": approval_id})
    assert err3 is False, payload3
    assert "benign title" in _task_titles(hub)


# --- F7: effective level -------------------------------------------------

@pytest.mark.skip(reason="owner 2026-12-19: internal comms/dispatch no longer approval-gated")
def test_f7_omitted_level_gated_for_tenant_and_console(hub):
    # Tenant caller, omitted level resolves urgent: CONFIRM, not ALLOW.
    err, payload = _call(hub, "send_task", {
        "agent_id": "wuse", "title": "implicit urgent"}, headers=TENANT_MCP)
    assert err is True and payload["error"] == "approval_required"
    assert "implicit urgent" not in _task_titles(hub)
    # Explicit normal from the same caller stays ALLOW.
    err2, _ = _call(hub, "send_task", {
        "agent_id": "wuse", "title": "explicit normal", "level": "normal"},
        headers=TENANT_MCP)
    assert err2 is False
    # Agent caller, omitted level resolves normal: ALLOW unchanged.
    err3, _ = _call(hub, "send_task", {
        "agent_id": "wuse", "title": "agent implicit normal"})
    assert err3 is False


# --- F6: exact requester + expiry ----------------------------------------

@pytest.mark.skip(reason="owner 2026-12-19: internal comms/dispatch no longer approval-gated")
def test_f6_tenant_requested_approval_not_spendable_by_agent(hub):
    err, payload = _call(hub, "send_task", {
        "agent_id": "wuse", "title": "tenant urgent", "level": "urgent"},
        headers=TENANT_MCP)
    assert err is True
    approval_id = payload["approval_id"]
    assert _approval(hub, approval_id)["requested_by"] == "tenant-a"
    _grant(hub, approval_id)
    for headers in (MUSE, WUSE):
        err2, payload2 = _call(hub, "send_task", {
            "agent_id": "wuse", "title": "tenant urgent",
            "level": "urgent", "approval_id": approval_id},
            headers=headers)
        assert err2 is True and payload2["error"] == "approval_required"
    assert "tenant urgent" not in _task_titles(hub)
    # The exact requester (tenant) can spend it.
    err3, _ = _call(hub, "send_task", {
        "agent_id": "wuse", "title": "tenant urgent", "level": "urgent",
        "approval_id": approval_id}, headers=TENANT_MCP)
    assert err3 is False


@pytest.mark.skip(reason="owner 2026-12-19: internal comms/dispatch no longer approval-gated")
def test_f6_expired_grant_refused(hub):
    _, payload = _call(hub, "send_task", {
        "agent_id": "wuse", "title": "stale urgent", "level": "urgent"})
    approval_id = payload["approval_id"]
    _grant(hub, approval_id)
    stale = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    with storage.connect() as conn:
        conn.execute("UPDATE approvals SET decided_at=? WHERE approval_id=?",
                     (stale, approval_id))
        conn.commit()
    err, payload2 = _call(hub, "send_task", {
        "agent_id": "wuse", "title": "stale urgent", "level": "urgent",
        "approval_id": approval_id})
    assert err is True and payload2["error"] == "approval_required"
    assert "stale urgent" not in _task_titles(hub)


# --- F2: mention downgrade ------------------------------------------------

@pytest.mark.skip(reason="owner 2026-12-19: internal comms/dispatch no longer approval-gated")
def test_f2_blackboard_mention_downgrades_unless_approved(hub):
    err, payload = _call(hub, "post_blackboard", {
        "content": "please look", "title": "notice", "kind": "fact",
        "mentions": ["wuse"]})
    assert err is False, payload
    data = payload["data"]
    assert data["policy_downgraded_to"] == "normal"
    assert data["dispatched_tasks"], data
    task_id = data["dispatched_tasks"][0]["task_id"]
    deliveries = [d for d in storage.watch_deliveries(
        "tenant-a", "wuse", since=0, limit=50)
        if d.get("task_id") == task_id]
    assert deliveries and all(d["level"] == "normal" for d in deliveries)
    # Grant the urgent variant; the identical post now dispatches urgent.
    _grant(hub, data["approval_id"])
    err2, payload2 = _call(hub, "post_blackboard", {
        "content": "please look", "title": "notice", "kind": "fact",
        "mentions": ["wuse"], "approval_id": data["approval_id"]})
    assert err2 is False, payload2
    assert "policy_downgraded_to" not in payload2["data"]
    task_id2 = payload2["data"]["dispatched_tasks"][0]["task_id"]
    deliveries2 = [d for d in storage.watch_deliveries(
        "tenant-a", "wuse", since=0, limit=50)
        if d.get("task_id") == task_id2]
    assert deliveries2 and all(d["level"] == "urgent" for d in deliveries2)


@pytest.mark.skip(reason="owner 2026-12-19: internal comms/dispatch no longer approval-gated")
def test_f2_group_mention_downgrades_unless_approved(hub):
    gc = hub.post("/group-chats", headers=ADMIN, json={
        "name": "policy-room", "agent_ids": ["muse", "wuse"],
        "client_idempotency_key": "gc-policy-1"})
    assert gc.status_code == 200, gc.text
    chat_id = gc.json()["chat_id"]
    err, payload = _call(hub, "group_send", {
        "chat_id": chat_id, "text": "hi there", "mentions": ["wuse"]})
    assert err is False, payload
    data = payload["data"]
    assert data["policy_downgraded_to"] == "normal"
    delivery = next(d for d in data["deliveries"]
                    if d["agent_id"] == "wuse")
    assert delivery["level"] == "normal"
    _grant(hub, data["approval_id"])
    err2, payload2 = _call(hub, "group_send", {
        "chat_id": chat_id, "text": "hi there", "mentions": ["wuse"],
        "approval_id": data["approval_id"]})
    assert err2 is False, payload2
    delivery2 = next(d for d in payload2["data"]["deliveries"]
                     if d["agent_id"] == "wuse")
    assert delivery2["level"] == "urgent"


# --- F3: REST parity -------------------------------------------------------

def test_f3_rest_agent_urgent_and_cancel_gated(hub):
    # Urgent dispatch is ALLOW (2026-12-19): no approval, lands now.
    r = hub.post("/tasks", headers=MUSE_REST, json={
        "agent_id": "wuse", "title": "rest urgent", "level": "urgent"})
    assert r.status_code == 200, r.text
    task_id = r.json()["task_id"]
    # Creator cancel via REST stays CONFIRM.
    r3 = hub.post(f"/tasks/{task_id}/status", headers=MUSE_REST,
                  json={"status": "cancelled"})
    assert r3.status_code == 403, r3.text
    cancel_approval = r3.json()["detail"]["approval_id"]
    assert hub.get(f"/tasks/{task_id}", headers=ADMIN).json()["status"] \
        != "cancelled"
    _grant(hub, cancel_approval)
    r4 = hub.post(f"/tasks/{task_id}/status", headers=MUSE_REST, json={
        "status": "cancelled", "approval_id": cancel_approval})
    assert r4.status_code == 200, r4.text
    assert r4.json()["status"] == "cancelled"
    # Normal agent dispatch and tenant urgent dispatch are unchanged.
    assert hub.post("/tasks", headers=MUSE_REST, json={
        "agent_id": "wuse", "title": "rest normal"}).status_code == 200
    assert hub.post("/tasks", headers=ADMIN, json={
        "agent_id": "wuse", "title": "owner urgent",
        "level": "urgent"}).status_code == 200


def test_f3_rest_blackboard_mention_urgent_no_approval(hub):
    r = hub.post("/blackboard", headers=MUSE_REST, json={
        "content": "rest mention", "title": "t", "kind": "fact",
        "mentions": ["wuse"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "policy_downgraded_to" not in body, body
    assert "approval_id" not in body, body
    assert body["dispatched_tasks"], body
    task = body["dispatched_tasks"][0]
    levels = [d["level"] for d in storage.watch_deliveries(
        "tenant-a", task["agent_id"], since=0, limit=50)
        if d.get("task_id") == task["task_id"]]
    assert levels and all(l == "urgent" for l in levels), levels


def test_f3_f5_emergency_stop_covers_rest_agent_writes(hub, monkeypatch):
    monkeypatch.setenv("OCTOPUS_MCP_EMERGENCY_STOP", "enabled")
    # MCP write denied, read allowed, tools/list shows deny.
    err, payload = _call(hub, "send_task", {
        "agent_id": "wuse", "title": "during stop"})
    assert err is True and payload["reason"] == "emergency_stop"
    err2, _ = _call(hub, "list_agents")
    assert err2 is False
    r = hub.post("/mcp", headers=MUSE, json={
        "jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
    tiers = {t["name"]: t["_meta"]["octopus/approvalTier"]
             for t in r.json()["result"]["tools"]}
    assert tiers["send_task"] == "deny"
    assert tiers["get_task"] == "allow"
    # REST agent write denied; agent read and tenant write still work.
    r2 = hub.post("/tasks", headers=MUSE_REST, json={
        "agent_id": "wuse", "title": "rest during stop"})
    assert r2.status_code == 403, r2.text
    assert r2.json()["detail"] == "emergency_stop"
    assert hub.get("/tasks", headers=MUSE_REST).status_code == 200
    assert hub.post("/tasks", headers=ADMIN, json={
        "agent_id": "wuse", "title": "owner during stop"}
    ).status_code == 200


# --- F4: approvals surface --------------------------------------------------

def test_f4_blacklisted_approvals_refused_and_ungrantable(hub):
    for op in ("password_reset", "export_credentials", "charge",
               "delete_users", "close_account"):
        r = hub.post("/approvals", headers=MUSE_REST,
                     json={"operation": op, "target": "x"})
        assert r.status_code == 403, (op, r.text)
        assert r.json()["detail"] == "operation_blacklisted"
    # Hand-made policy approvals are reserved (gate creates them).
    r = hub.post("/approvals", headers=MUSE_REST, json={
        "operation": "mcp.send_task", "target": "task:deadbeef"})
    assert r.status_code == 400, r.text
    # A pre-existing pending blacklisted row cannot be granted.
    storage.insert_approval(
        "blacklist-row-1", "tenant-a", "password_reset", "x", "muse",
        "seeded", "pending", datetime.now(timezone.utc).isoformat())
    r2 = hub.post("/approvals/blacklist-row-1/approve",
                  headers=ADMIN, json={})
    assert r2.status_code == 403, r2.text
    assert _approval(hub, "blacklist-row-1")["status"] == "pending"


# --- F8: blackboard binding, agent rule, no burned grants -------------------

def test_f8_pinned_rule_binding_and_agent_refusal(hub):
    # Agent rule post is refused at policy time; no pending is created.
    before = len(hub.get("/approvals", headers=ADMIN).json())
    err, payload = _call(hub, "post_blackboard", {
        "content": "agent rule", "title": "r", "kind": "rule",
        "pinned": True})
    assert err is True and payload["error"] == "policy_denied"
    assert payload["reason"] == "owner_only_rule"
    assert len(hub.get("/approvals", headers=ADMIN).json()) == before
    # Tenant pinned rule: CONFIRM bound to title+mentions+content.
    err2, payload2 = _call(hub, "post_blackboard", {
        "content": "fleet rule body", "title": "rule title",
        "kind": "rule", "pinned": True, "mentions": []},
        headers=TENANT_MCP)
    assert err2 is True and payload2["error"] == "approval_required"
    approval_id = payload2["approval_id"]
    assert "rule title" in _approval(hub, approval_id)["reason"]
    _grant(hub, approval_id)
    # Swapped mentions/title cannot spend it.
    err3, payload3 = _call(hub, "post_blackboard", {
        "content": "fleet rule body", "title": "swapped title",
        "kind": "rule", "pinned": True, "mentions": ["wuse"],
        "approval_id": approval_id}, headers=TENANT_MCP)
    assert err3 is True and payload3["error"] == "approval_required"
    # Exact payload executes and the grant is spent exactly once.
    err4, _ = _call(hub, "post_blackboard", {
        "content": "fleet rule body", "title": "rule title",
        "kind": "rule", "pinned": True, "mentions": [],
        "approval_id": approval_id}, headers=TENANT_MCP)
    assert err4 is False
    assert _approval(hub, approval_id)["used"] == 1


def test_f8_invalid_status_never_burns_grant(hub):
    # Normal task muse -> wuse; muse (creator) requests cancel approval.
    err, payload = _call(hub, "send_task", {
        "agent_id": "wuse", "title": "cancel me"})
    assert err is False, payload
    task_id = payload["data"]["task_id"]
    err2, payload2 = _call(hub, "update_task_status", {
        "task_id": task_id, "status": "cancelled"})
    assert err2 is True and payload2["error"] == "approval_required"
    approval_id = payload2["approval_id"]
    _grant(hub, approval_id)
    # Misspelled status is rejected by validation; grant stays unspent.
    err3, _ = _call(hub, "update_task_status", {
        "task_id": task_id, "status": "Cancelled",
        "approval_id": approval_id})
    assert err3 is True
    assert _approval(hub, approval_id)["used"] == 0
    # The exact granted cancel still executes afterwards.
    err4, _ = _call(hub, "update_task_status", {
        "task_id": task_id, "status": "cancelled",
        "approval_id": approval_id})
    assert err4 is False
    assert _approval(hub, approval_id)["used"] == 1


