
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from fastapi.testclient import TestClient

from conftest import admit_agent

from app import storage
from app.identity.keyhash import hash_key_map

TENANT_KEYS = {"key-a": "tenant-a", "key-b": "tenant-b"}
AGENT_KEYS = {
    f"key-{a}": {"agent_id": a, "tenant_id": "tenant-a"}
    for a in ("g1", "g2", "g3", "gx")
}
ADMIN = {"X-API-Key": "key-a"}
KEYS = {a: {"X-API-Key": f"key-{a}"} for a in ("g1", "g2", "g3", "gx")}


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    from app import config

    db_path = str(tmp_path / "fleet-test.db")
    monkeypatch.setenv("AI_FLEET_DB", db_path)
    monkeypatch.setenv(
        "AI_FLEET_TENANT_API_KEYS", json.dumps(hash_key_map(TENANT_KEYS))
    )
    monkeypatch.setenv(
        "AI_FLEET_AGENT_API_KEYS", json.dumps(hash_key_map(AGENT_KEYS))
    )
    monkeypatch.setattr(config, "DATABASE_PATH", db_path)
    storage.init_db()
    yield db_path


@pytest.fixture()
def client(fresh_db):
    from app.messaging import now_iso

    from app.main import app

    c = TestClient(app)
    storage.insert_agent(
        "console", "tenant-a", "CONSOLE", "http://console", [], "Pending", now_iso()
    )
    agents = ["console", "g1", "g2", "g3", "gx"]
    for a in ("g1", "g2", "g3", "gx"):
        r = c.post(
            "/agents",
            headers=ADMIN,
            json={
                "agent_id": a,
                "name": a,
                "endpoint": "http://" + a,
                "capabilities": [],
                "status": "Pending",
            },
        )
        assert r.status_code in (200, 201), r.text
    for a in agents:
        admit_agent(c, "key-a", agent_id=a, account_ref="room-" + a)
    r = c.post(
        "/group-chats",
        headers=ADMIN,
        json={
            "name": "room",
            "agent_ids": ["g1", "g2", "g3"],
            "client_idempotency_key": "chat-1",
        },
    )
    assert r.status_code in (200, 201), r.text
    c.chat_id = r.json()["chat_id"]
    return c


def _relay(c, key="r1", chain=("g1", "g2")):
    return c.post(
        f"/group-chats/{c.chat_id}/collab-runs",
        headers=ADMIN,
        json={
            "mode": "relay",
            "goal": "g",
            "chain": list(chain),
            "client_idempotency_key": key,
        },
    )


def _seed_delivery(delivery_id, status, recipient="g1", attempts=5):
    conn = storage.connect()
    now = storage.now_iso()
    acked = now if status == "acked" else None
    try:
        with conn:
            conn.execute(
                "INSERT INTO deliveries (delivery_id, tenant_id, task_id,"
                " recipient_agent_id, kind, ref_id, level, status, attempts,"
                " max_attempts, next_retry_at, last_attempt_at, acked_at,"
                " created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    delivery_id,
                    "tenant-a",
                    "task-x",
                    recipient,
                    "wake",
                    delivery_id,
                    "normal",
                    status,
                    attempts,
                    5,
                    None,
                    now,
                    acked,
                    now,
                    now,
                ),
            )
    finally:
        conn.close()


def _needs_you(c, headers=ADMIN):
    r = c.get("/needs-you", headers=headers)
    assert r.status_code == 200, r.text
    d = r.json()
    if isinstance(d, dict) and "items" in d:
        return d["items"]
    if isinstance(d, dict) and "needs" in d:
        return d["needs"]
    return d


def _member_states(strip):
    members = strip.get("members") or []
    out = {}
    for m in members:
        aid = m.get("agent_id") or m.get("id")
        out[aid] = m.get("state") or m.get("status")
    return out


def _row_id(row):
    return row.get("delivery_id") or row.get("id")


def test_needs_you_kinds_and_auth(client):
    c = client
    r = c.post(
        "/approvals",
        headers=ADMIN,
        json={"operation": "deploy", "target": "prod", "reason": "ship"},
    )
    assert r.status_code == 200, r.text
    _seed_delivery("d-fail", "undelivered")
    r = c.post(
        "/group-chats/%s/final" % c.chat_id,
        headers=ADMIN,
        json={"text": "[FINAL] done"},
    )
    assert r.status_code == 200, r.text
    items = _needs_you(c)
    kinds = [i.get("kind") for i in items]
    assert kinds == ["approval", "delivery_failed", "final"], json.dumps(items)
    assert kinds.count("approval") == 1
    assert kinds.count("delivery_failed") == 1
    assert kinds.count("final") == 1
    r = c.get("/needs-you", headers=KEYS["g1"])
    assert r.status_code in (401, 403), r.text


def test_goal_and_room_strip(client):
    c = client
    r = c.post(
        "/group-chats/%s/goal" % c.chat_id,
        headers=ADMIN,
        json={"goal": "ship v1"},
    )
    assert r.status_code == 200, r.text
    r = c.get("/group-chats/%s/room-strip" % c.chat_id, headers=ADMIN)
    assert r.status_code == 200, r.text
    strip = r.json()
    assert strip.get("goal") == "ship v1", r.text
    states = _member_states(strip)
    for a in ("g1", "g2", "g3"):
        assert states.get(a) == "idle", r.text
    assert strip.get("artifacts") == [], r.text
    r = c.post(
        "/group-chats/%s/goal" % c.chat_id, headers=ADMIN, json={"goal": ""}
    )
    assert r.status_code == 400, r.text
    r = c.get(
        "/group-chats/%s/room-strip" % c.chat_id, headers=KEYS["gx"]
    )
    assert r.status_code == 404, r.text


def test_final_seal_ack_unseal_export(client):
    c = client
    cid = c.chat_id
    r = c.post(
        "/group-chats/%s/final" % cid, headers=ADMIN, json={"text": "[FINAL] agreed"}
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert d.get("stored") is True, r.text
    assert d.get("text") == "agreed", r.text
    r = c.post(
        "/group-chats/%s/final" % cid, headers=ADMIN, json={"text": "[final] agreed"}
    )
    assert r.status_code == 200, r.text
    assert r.json().get("stored") is False, r.text
    r = c.post(
        "/group-chats/%s/final" % cid, headers=ADMIN, json={"text": "[FINAL] other"}
    )
    assert r.status_code == 409, r.text
    r = c.get("/group-chats/%s/final" % cid, headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json().get("text") == "agreed", r.text
    r = c.get("/group-chats/%s/final/export" % cid, headers=ADMIN)
    assert r.status_code == 200, r.text
    assert "agreed" in r.text, r.text
    assert "FINAL" in r.text, r.text
    r = c.post("/group-chats/%s/final/ack" % cid, headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json().get("stored") is True, r.text
    r = c.post("/group-chats/%s/final/ack" % cid, headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json().get("stored") is False, r.text
    items = _needs_you(c)
    kinds = [i.get("kind") for i in items]
    assert kinds.count("final") == 0, json.dumps(items)
    r = c.post("/group-chats/%s/final/unseal" % cid, headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json().get("unsealed") is True, r.text
    r = c.post(
        "/group-chats/%s/final" % cid, headers=ADMIN, json={"text": "new plan"}
    )
    assert r.status_code == 200, r.text
    assert r.json().get("stored") is True, r.text


def test_relay_policy_round_caps(client):
    c = client
    cid = c.chat_id

    def policy(payload):
        return c.post(
            "/group-chats/%s/relay-policy" % cid, headers=ADMIN, json=payload
        )

    r = policy({"max_rounds": 1, "stopped": False})
    assert r.status_code == 200, r.text
    r = _relay(c)
    assert r.status_code == 400, r.text
    r = policy({"max_rounds": 2, "stopped": False})
    assert r.status_code == 200, r.text
    r = _relay(c)
    assert r.status_code == 200, r.text
    assert r.json().get("run_id"), r.text
    r = policy({"max_rounds": 0, "stopped": False})
    assert r.status_code == 400, r.text
    r = policy({"max_rounds": 51, "stopped": False})
    assert r.status_code == 400, r.text
    r = policy({"max_rounds": True, "stopped": False})
    assert r.status_code in (400, 422), r.text


def test_stop_run_and_idempotent_retry(client):
    c = client
    r = _relay(c)
    assert r.status_code == 200, r.text
    run_id = r.json()["run_id"]
    r = c.post("/group-chats/%s/collab-runs/%s/stop" % (c.chat_id, run_id), headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json().get("status") == "stopped", r.text
    r = c.get("/group-chats/%s/collab-runs/%s" % (c.chat_id, run_id), headers=ADMIN)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d.get("status") == "stopped", r.text
    steps = d.get("steps") or []
    assert len(steps) >= 2, r.text
    assert not steps[1].get("task_id"), r.text
    r = _relay(c, key="r2")
    assert r.status_code == 409, r.text
    r = _relay(c, key="r1")
    assert r.status_code == 200, r.text
    assert r.json().get("stored") is False, r.text
    r = c.post(
        "/group-chats/%s/relay-policy" % c.chat_id,
        headers=ADMIN,
        json={"max_rounds": None, "stopped": False},
    )
    assert r.status_code == 200, r.text
    r = _relay(c, key="r3")
    assert r.status_code == 200, r.text
    r = c.post("/group-chats/%s/collab-runs/run-nope/stop" % c.chat_id, headers=ADMIN)
    assert r.status_code == 404, r.text


def test_deliveries_mine_resend_ack(client):
    c = client
    _seed_delivery("d-pend", "pending", attempts=1)
    _seed_delivery("d-fail2", "undelivered")
    _seed_delivery("d-ack", "acked")
    r = c.get("/deliveries/mine", headers=KEYS["g1"])
    assert r.status_code == 200, r.text
    rows = r.json()
    if isinstance(rows, dict):
        rows = rows.get("items") or rows.get("deliveries") or rows.get("rows") or []
    smap = {_row_id(row): row.get("send_state") for row in rows}
    assert smap.get("d-pend") == "sending", r.text
    assert smap.get("d-fail2") == "failed", r.text
    assert smap.get("d-ack") == "accepted", r.text
    r = c.post("/deliveries/d-fail2/resend", headers=ADMIN)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d.get("stored") is True, r.text
    dv = d.get("delivery") or {}
    assert dv.get("status") == "pending", r.text
    assert dv.get("send_state") == "sending", r.text
    assert dv.get("attempts") == 1, r.text
    r = c.post("/deliveries/d-fail2/resend", headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json().get("stored") is False, r.text
    r = c.post("/deliveries/d-ack/resend", headers=ADMIN)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d.get("stored") is False, r.text
    assert (d.get("delivery") or {}).get("send_state") == "accepted", r.text
    r = c.post("/deliveries/nope/resend", headers=ADMIN)
    assert r.status_code == 404, r.text
    r = c.post("/deliveries/d-pend/resend", headers=KEYS["g1"])
    assert r.status_code in (401, 403), r.text
    r = c.post("/deliveries/d-pend/ack", headers=KEYS["g1"])
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d.get("delivery") or {}).get("send_state") == "accepted", r.text


