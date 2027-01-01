
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from conftest import admit_agent

import pytest
from fastapi.testclient import TestClient

from app import orchestration
from app import storage
from app.identity.keyhash import hash_key_map

TENANT_KEYS = {"key-a": "tenant-a", "key-b": "tenant-b"}
AGENT_KEYS = {
    "key-g1": {"agent_id": "g1", "tenant_id": "tenant-a"},
    "key-g2": {"agent_id": "g2", "tenant_id": "tenant-a"},
    "key-g3": {"agent_id": "g3", "tenant_id": "tenant-a"},
    "key-gx": {"agent_id": "gx", "tenant_id": "tenant-a"},
}
ADMIN = {"X-API-Key": "key-a"}
ADMIN_B = {"X-API-Key": "key-b"}
KEYS = {a: {"X-API-Key": f"key-{a}"} for a in ("g1", "g2", "g3", "gx")}
MEMBERS = ["g1", "g2", "g3"]


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    db_path = tmp_path / "group_chat.db"
    monkeypatch.setenv("AI_FLEET_DB", f"sqlite:///{db_path}")
    monkeypatch.setenv("AI_FLEET_TENANT_API_KEYS", json.dumps(hash_key_map(TENANT_KEYS)))
    monkeypatch.setenv("AI_FLEET_AGENT_API_KEYS", json.dumps(hash_key_map(AGENT_KEYS)))
    import app.config as config

    config.DATABASE_PATH = str(db_path)
    storage.init_db()
    yield db_path


def _register(c, agent_id, headers=ADMIN):
    if agent_id == "console":
        # Reserved system sender: seeded directly (F1r).
        from app.messaging import now_iso

        storage.insert_agent(agent_id, "tenant-a",
                             agent_id.upper(),
                             f"http://{agent_id}", [],
                             "Pending", now_iso())
        return
    r = c.post("/agents", json={"agent_id": agent_id, "name": agent_id.upper(),
                                "endpoint": f"http://{agent_id}"}, headers=headers)
    assert r.status_code == 200, r.text


@pytest.fixture
def client():
    from app.main import app

    c = TestClient(app)
    # console: the client's dispatch identity, seeded as an agent row the
    # way start_hub.py does, and Active -- it must still never be a member.
    for agent_id in ("console", "g1", "g2", "g3", "gx"):
        _register(c, agent_id)
        admit_agent(c, "key-a", agent_id, account_ref=f"gc-{agent_id}")
    _register(c, "gpending")  # stays Pending
    _register(c, "gb1", headers=ADMIN_B)
    admit_agent(c, "key-b", "gb1", account_ref="gc-gb1")
    return c


# --- helpers ---------------------------------------------------------------


def _events(tenant="tenant-a", types=None):
    rows = storage.list_hub_events_after(0, tenant_id=tenant, limit=100000)
    out = [(r["event_type"], json.loads(r["envelope_json"])) for r in rows]
    if types is not None:
        out = [e for e in out if e[0] in types]
    return out


def _group_events(tenant="tenant-a"):
    return [e for e in _events(tenant) if e[0].startswith("group.")]


def _count(sql, params=()):
    with storage.connect() as conn:
        return conn.execute(sql, params).fetchone()[0]


def _create(c, members=None, key="chat-key-1", name="项目群", headers=ADMIN):
    return c.post("/group-chats", json={
        "name": name, "agent_ids": MEMBERS if members is None else members,
        "client_idempotency_key": key,
    }, headers=headers)


def _chat(c, **kw):
    r = _create(c, **kw)
    assert r.status_code == 200, r.text
    return r.json()


def _send(c, chat_id, text="大家好, 帮我看看这个方案", key="msg-key-1", mentions=None,
          headers=ADMIN):
    body = {"text": text, "client_idempotency_key": key}
    if mentions is not None:
        body["mentions"] = mentions
    return c.post(f"/group-chats/{chat_id}/messages", json=body, headers=headers)


def _group_tasks(c, chat_id):
    return [t for t in c.get("/tasks", headers=ADMIN).json() if t["group_id"] == chat_id]


def _messages(c, task_id):
    r = c.get(f"/tasks/{task_id}/messages", headers=ADMIN)
    assert r.status_code == 200, r.text
    return r.json()


def _timeline(c, chat_id):
    r = c.get(f"/group-chats/{chat_id}/timeline", headers=ADMIN)
    assert r.status_code == 200, r.text
    return r.json()["entries"]


def _task_of(delivery_list, agent_id):
    return next(d for d in delivery_list if d["agent_id"] == agent_id)


def _reply_and_complete(c, task_id, agent_id, text):
    h = KEYS[agent_id]
    assert c.post(f"/tasks/{task_id}/session/started", headers=h).status_code == 200
    r = c.post(f"/tasks/{task_id}/messages", json={
        "sender_agent_id": agent_id, "event_type": "reply", "payload": {"text": text},
    }, headers=h)
    assert r.status_code == 200, r.text
    r = c.post(f"/tasks/{task_id}/session/ended", json={"outcome": "normal"}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _upload(c, task_id, data, headers):
    r = c.post(f"/tasks/{task_id}/artifacts",
               json={"content_type": "text/plain", "total_size": len(data)}, headers=headers)
    assert r.status_code == 201, r.text
    artifact_id = r.json()["artifact_id"]
    r = c.post(f"/tasks/{task_id}/artifacts/{artifact_id}/chunks", json={
        "index": 0, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data),
        "lastChunk": True, "content_type": "text/plain",
        "data": base64.b64encode(data).decode(),
    }, headers=headers)
    assert r.status_code == 200, r.text
    r = c.post(f"/tasks/{task_id}/artifacts/{artifact_id}/complete", headers=headers)
    assert r.status_code == 200, r.text
    return artifact_id




# --- migration -------------------------------------------------------------


def test_migration_adds_group_tables_to_an_existing_db(client):
    r = client.post("/tasks", json={"agent_id": "g1", "title": "迁移前的任务"}, headers=ADMIN)
    assert r.status_code == 200, r.text
    tid = r.json()["task_id"]
    with storage.connect() as conn:  # a database from before group chat v0.1
        for table in ("group_chats", "group_chat_members", "group_messages", "group_chat_tasks"):
            conn.execute(f"DROP TABLE {table}")
        conn.commit()
    storage.init_db()
    storage.init_db()  # idempotent
    with storage.connect() as conn:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"group_chats", "group_chat_members", "group_messages", "group_chat_tasks"} <= names
    assert client.get(f"/tasks/{tid}", headers=ADMIN).json()["title"] == "迁移前的任务"
    assert _create(client).status_code == 200


# --- create ----------------------------------------------------------------


@pytest.mark.parametrize("members", [
    [],                    # 0 members
    ["nobody"],            # unknown
    ["g1", "gpending"],    # not Active
    ["g1", "gb1"],         # another tenant's agent
    ["g1", "console"],     # the client's dispatch identity
])
def test_create_rejects_bad_members_and_writes_nothing(client, members):
    before = len(_events())
    r = _create(client, members=members)
    assert r.status_code == 400, r.text
    assert _count("SELECT COUNT(*) FROM group_chats") == 0
    assert _count("SELECT COUNT(*) FROM group_chat_members") == 0
    assert len(_events()) == before


def test_create_once_one_event_and_idempotent_retry(client):
    r = _create(client)
    assert r.status_code == 200, r.text
    chat = r.json()
    assert chat["stored"] is True
    assert chat["chat_id"].startswith("gc-")
    assert [m["agent_id"] for m in chat["members"]] == MEMBERS
    created = [e for e in _group_events() if e[0] == "group.created"]
    assert len(created) == 1
    env = created[0][1]
    assert env["task_id"] == chat["chat_id"]
    assert env["sender_agent_id"] == env["recipient_agent_id"] == "console"
    assert env["payload"] == {"chat_id": chat["chat_id"], "name": "项目群",
                              "members": MEMBERS, "pinned_at": None,
                              "created_by_agent_id": None}
    again = _create(client)
    assert again.status_code == 200, again.text
    assert again.json()["chat_id"] == chat["chat_id"]
    assert again.json()["stored"] is False
    assert len([e for e in _group_events() if e[0] == "group.created"]) == 1
    assert _count("SELECT COUNT(*) FROM group_chats") == 1


def test_create_default_name_and_limits(client):
    chat = _chat(client, name="", members=["g2", "g1"], key="k-default")
    assert chat["name"] == "G2、G1"  # member names in join order
    assert _create(client, name="x" * 65, key="k-long").status_code == 400
    assert _create(client, name="x" * 64, key="k-64").status_code == 200


# --- credentials -----------------------------------------------------------


def test_agent_key_management_403_and_cross_tenant_404(client):
    chat = _chat(client)
    cid = chat["chat_id"]
    agent = KEYS["g1"]
    calls = [
        ("post", "/group-chats", {"agent_ids": ["g1"], "client_idempotency_key": "x"}),
        ("get", "/group-chats", None),
        ("get", f"/group-chats/{cid}", None),
        ("post", f"/group-chats/{cid}/rename", {"name": "n"}),
        ("post", f"/group-chats/{cid}/pin", None),
        ("post", f"/group-chats/{cid}/unpin", None),
        ("post", f"/group-chats/{cid}/members", {"agent_id": "gx"}),
        ("post", f"/group-chats/{cid}/members/g1/remove", None),
        ("post", f"/group-chats/{cid}/delete", {}),
        ("post", f"/group-chats/{cid}/messages", {"text": "hi", "client_idempotency_key": "m"}),
        ("get", f"/group-chats/{cid}/timeline", None),
        ("get", f"/group-chats/{cid}/files", None),
        ("post", f"/group-chats/{cid}/handoffs", {"from_task_id": "t", "to_agent_id": "g2",
                                                   "client_idempotency_key": "h"}),
    ]
    # Management routes stay tenant-only even for a member agent.
    management = [c for c in calls if any(
        part in c[1] for part in ("/rename", "/pin", "/unpin", "/members",
                                  "/delete", "/files", "/handoffs"))]
    assert len(management) == 8
    for method, path, body in management:
        kwargs = {"headers": agent}
        if body is not None:
            kwargs["json"] = body
        r = getattr(client, method)(path, **kwargs)
        assert r.status_code == 403, (method, path, r.status_code, r.text)
    # Another tenant: 404 on every chat-scoped route, list does not show it.
    for method, path, body in calls[2:]:
        kwargs = {"headers": ADMIN_B}
        if body is not None:
            kwargs["json"] = body
        r = getattr(client, method)(path, **kwargs)
        assert r.status_code == 404, (method, path, r.status_code, r.text)
    assert client.get("/group-chats", headers=ADMIN_B).json() == []
    assert _group_events("tenant-b") == []
    # The agent-key catch-up cannot name a chat id (D16: not its task).
    r = client.get("/events", params={"tasks": cid}, headers=agent)
    assert r.status_code == 400


# --- rename / pin ----------------------------------------------------------


def test_rename_pin_unpin_events_and_second_client(client):
    from app.main import app

    cid = _chat(client)["chat_id"]
    other = TestClient(app)
    r = client.post(f"/group-chats/{cid}/rename", json={"name": "新名字"}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["name"] == "新名字"
    assert other.get(f"/group-chats/{cid}", headers=ADMIN).json()["name"] == "新名字"
    r = client.post(f"/group-chats/{cid}/pin", headers=ADMIN)
    assert r.status_code == 200 and r.json()["pinned_at"]
    assert other.get(f"/group-chats/{cid}", headers=ADMIN).json()["pinned_at"]
    assert client.post(f"/group-chats/{cid}/pin", headers=ADMIN).status_code == 200
    r = client.post(f"/group-chats/{cid}/unpin", headers=ADMIN)
    assert r.status_code == 200 and r.json()["pinned_at"] is None
    assert client.post(f"/group-chats/{cid}/unpin", headers=ADMIN).status_code == 200
    updated = [e[1]["payload"] for e in _group_events() if e[0] == "group.updated"]
    assert [u["changed"] for u in updated] == ["name", "pinned", "pinned"]
    assert updated[0]["name"] == "新名字"
    assert updated[1]["pinned_at"] and updated[2]["pinned_at"] is None


def test_list_orders_pinned_first_then_activity(client):
    a = _chat(client, key="k-a", name="A")["chat_id"]
    b = _chat(client, key="k-b", name="B")["chat_id"]
    c = _chat(client, key="k-c", name="C")["chat_id"]
    assert _send(client, a, key="m-a").status_code == 200
    client.post(f"/group-chats/{c}/pin", headers=ADMIN)
    order = [x["chat_id"] for x in client.get("/group-chats", headers=ADMIN).json()]
    assert order == [c, a, b]


# --- members ---------------------------------------------------------------


def test_member_rules(client):
    cid = _chat(client, members=["g1"])["chat_id"]
    r = client.post(f"/group-chats/{cid}/members/g1/remove", headers=ADMIN)
    assert r.status_code == 409
    assert [m["agent_id"] for m in client.get(f"/group-chats/{cid}", headers=ADMIN)
            .json()["members"]] == ["g1"]
    before = len(_group_events())
    r = client.post(f"/group-chats/{cid}/members", json={"agent_id": "g1"}, headers=ADMIN)
    assert r.status_code == 200
    assert len(_group_events()) == before  # repeated add: no-op, no event
    assert client.post(f"/group-chats/{cid}/members", json={"agent_id": "console"},
                       headers=ADMIN).status_code == 400
    assert client.post(f"/group-chats/{cid}/members", json={"agent_id": "gpending"},
                       headers=ADMIN).status_code == 400
    for agent_id in ("g2", "g3", "gx"):
        assert client.post(f"/group-chats/{cid}/members", json={"agent_id": agent_id},
                           headers=ADMIN).status_code == 200
    extra = [f"gm{i}" for i in range(5)]
    for agent_id in extra:
        _register(client, agent_id)
        admit_agent(client, "key-a", agent_id, account_ref=f"gc-{agent_id}")
    for agent_id in extra[:4]:
        assert client.post(f"/group-chats/{cid}/members", json={"agent_id": agent_id},
                           headers=ADMIN).status_code == 200
    assert len(client.get(f"/group-chats/{cid}", headers=ADMIN).json()["members"]) == 8
    r = client.post(f"/group-chats/{cid}/members", json={"agent_id": extra[4]}, headers=ADMIN)
    assert r.status_code == 409
    assert len(client.get(f"/group-chats/{cid}", headers=ADMIN).json()["members"]) == 8
    # Remove, then add back: only the status flips.
    assert client.post(f"/group-chats/{cid}/members/g2/remove", headers=ADMIN).status_code == 200
    chat = client.get(f"/group-chats/{cid}", headers=ADMIN).json()
    assert "g2" in [m["agent_id"] for m in chat["removed_members"]]
    assert client.post(f"/group-chats/{cid}/members", json={"agent_id": "g2"},
                       headers=ADMIN).status_code == 200
    assert _count("SELECT COUNT(*) FROM group_chat_members WHERE chat_id = ? AND agent_id = 'g2'",
                  (cid,)) == 1
    types = [e[0] for e in _group_events()]
    assert types.count("group.member.removed") == 1


# --- messages --------------------------------------------------------------


