"""Board / file / task write routes (audit S1b integration, rework CI).

- PATCH/DELETE /blackboard/{id}: owner or author edits/deletes;
  other agent 403, cross-tenant 404, kind='rule' stays owner-only,
  empty patch 400, deleted post gone from GET /blackboard.
- PATCH /files/{id}: rename display metadata; cross-tenant 404,
  disallowed extension 400, web material keeps .url.
- PATCH /tasks/{id}: owner edits title (row) + body (appended
  task.body message); creator agent may edit, assignee 403,
  non-participant/cross-tenant 404, terminal 409, empty 400.
- POST /tasks/{id}/reassign: non-terminal moves to another Active
  agent (status resets to submitted, ledger row lands); same agent
  400, unknown agent 400, terminal 409, assignee 403,
  cross-tenant 404.

Run:  python -m pytest tests/test_board_file_task_writes.py -q
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from conftest import admit_agent

import pytest
from fastapi.testclient import TestClient

from app import storage
from app.identity.keyhash import hash_key_map

TENANT_KEYS = {"key-a": "tenant-a", "key-b": "tenant-b"}
AGENT_KEYS = {
    "key-g1": {"agent_id": "g1", "tenant_id": "tenant-a"},
    "key-g2": {"agent_id": "g2", "tenant_id": "tenant-a"},
    "key-gx": {"agent_id": "gx", "tenant_id": "tenant-a"},
}
ADMIN = {"X-API-Key": "key-a"}
ADMIN_B = {"X-API-Key": "key-b"}
G1 = {"X-API-Key": "key-g1"}
G2 = {"X-API-Key": "key-g2"}
GX = {"X-API-Key": "key-gx"}


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    db_path = tmp_path / "board_writes.db"
    monkeypatch.setenv("AI_FLEET_DB", f"sqlite:///{db_path}")
    monkeypatch.setenv("AI_FLEET_TENANT_API_KEYS",
                       json.dumps(hash_key_map(TENANT_KEYS)))
    monkeypatch.setenv("AI_FLEET_AGENT_API_KEYS",
                       json.dumps(hash_key_map(AGENT_KEYS)))
    monkeypatch.setenv("AI_FLEET_FILES_DIR", str(tmp_path / "files"))
    import app.config as config

    config.DATABASE_PATH = str(db_path)
    config.FILES_DIR = str(tmp_path / "files")
    storage.init_db()
    yield db_path


@pytest.fixture
def client():
    from app.main import app

    c = TestClient(app)
    for agent_id in ("g1", "g2", "gx"):
        r = c.post("/agents", json={"agent_id": agent_id,
                                    "name": agent_id.upper(),
                                    "endpoint": f"http://{agent_id}"},
                   headers=ADMIN)
        assert r.status_code == 200, r.text
        admit_agent(c, "key-a", agent_id, account_ref=f"bw-{agent_id}")
    return c


def _post(c, headers=ADMIN, **kw):
    body = {"title": "共识", "content": "原始内容", "kind": "fact"}
    body.update(kw)
    r = c.post("/blackboard", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["post_id"]


def _task(c, headers=ADMIN, agent_id="g1", title="原始任务"):
    r = c.post("/tasks", json={"agent_id": agent_id, "title": title,
                               "body": "原始正文"}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["task_id"]


# --- blackboard PATCH/DELETE ---

def test_blackboard_patch_owner_and_author(client):
    pid = _post(client)
    r = client.patch(f"/blackboard/{pid}",
                     json={"title": "新共识", "content": "新内容"},
                     headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "新共识"
    assert r.json()["content"] == "新内容"

    pid2 = _post(client, headers=G1, title="g1 的帖")
    r = client.patch(f"/blackboard/{pid2}",
                     json={"content": "g1 改的"}, headers=G1)
    assert r.status_code == 200, r.text
    assert r.json()["content"] == "g1 改的"
    # Owner may edit an agent's post too.
    r = client.patch(f"/blackboard/{pid2}",
                     json={"kind": "handoff_note"}, headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["kind"] == "handoff_note"


def test_blackboard_patch_delete_permissions(client):
    pid = _post(client, headers=G1)
    # Other agent: 403. Cross-tenant tenant key: 404 (no leak).
    assert client.patch(f"/blackboard/{pid}", json={"title": "x"},
                        headers=G2).status_code == 403
    assert client.patch(f"/blackboard/{pid}", json={"title": "x"},
                        headers=ADMIN_B).status_code == 404
    assert client.delete(f"/blackboard/{pid}",
                         headers=G2).status_code == 403
    assert client.delete(f"/blackboard/{pid}",
                         headers=ADMIN_B).status_code == 404
    # Empty patch / bad kind / agent promoting to rule: refused.
    assert client.patch(f"/blackboard/{pid}", json={},
                        headers=ADMIN).status_code == 400
    assert client.patch(f"/blackboard/{pid}", json={"kind": "nope"},
                        headers=ADMIN).status_code == 400
    assert client.patch(f"/blackboard/{pid}", json={"kind": "rule"},
                        headers=G1).status_code == 403
    assert client.patch(f"/blackboard/{pid}", json={"content": "  "},
                        headers=ADMIN).status_code == 400


def test_blackboard_delete_removes_post(client):
    pid = _post(client)
    r = client.delete(f"/blackboard/{pid}", headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json() == {"deleted": True, "post_id": pid}
    posts = client.get("/blackboard", headers=ADMIN).json()["posts"]
    assert all(p["post_id"] != pid for p in posts)
    assert client.delete(f"/blackboard/{pid}",
                         headers=ADMIN).status_code == 404


# --- files PATCH rename ---

def _upload(c, name="note.txt"):
    r = c.post(f"/files?name={name}", content=b"hello",
               headers={**ADMIN, "Content-Type": "text/plain"})
    assert r.status_code == 201, r.text
    return r.json()["file_id"]


def test_file_rename(client):
    fid = _upload(client)
    r = client.patch(f"/files/{fid}", json={"name": "renamed.md"},
                     headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "renamed.md"
    got = client.get(f"/files/{fid}", headers=ADMIN)
    assert got.json()["name"] == "renamed.md"
    # Bytes still download under the new name.
    dl = client.get(f"/files/{fid}/download", headers=ADMIN)
    assert dl.status_code == 200 and dl.content == b"hello"


def test_file_rename_permissions_and_validation(client):
    fid = _upload(client)
    assert client.patch(f"/files/{fid}", json={"name": "x.txt"},
                        headers=ADMIN_B).status_code == 404
    assert client.patch(f"/files/{fid}", json={"name": "evil.exe"},
                        headers=ADMIN).status_code == 400
    assert client.patch(f"/files/{fid}", json={"name": ".env"},
                        headers=ADMIN).status_code == 400
    assert client.patch("/files/nope", json={"name": "x.txt"},
                        headers=ADMIN).status_code == 404


def test_web_material_rename_keeps_url_suffix(client):
    r = client.post("/files/url",
                    json={"url": "https://example.com/a",
                          "title": "参考页"}, headers=ADMIN)
    assert r.status_code == 201, r.text
    fid = r.json()["file_id"]
    r = client.patch(f"/files/{fid}", json={"name": "新参考"},
                     headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "新参考.url"


# --- tasks PATCH edit ---

def test_task_patch_title_and_body(client):
    tid = _task(client)
    r = client.patch(f"/tasks/{tid}",
                     json={"title": "新标题", "body": "新正文"},
                     headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "新标题"
    msgs = client.get(f"/tasks/{tid}/messages", headers=ADMIN).json()
    bodies = [m for m in msgs if m["event_type"] == "task.body"]
    texts = [m["payload"]["text"] for m in bodies]
    assert texts == ["原始正文", "新正文"]


def test_task_patch_permissions(client):
    tid = _task(client)  # owner-created, assigned g1
    # Assignee may not rewrite its own instructions.
    assert client.patch(f"/tasks/{tid}", json={"title": "x"},
                        headers=G1).status_code == 403
    # Non-participant agent and cross-tenant: 404.
    assert client.patch(f"/tasks/{tid}", json={"title": "x"},
                        headers=GX).status_code == 404
    assert client.patch(f"/tasks/{tid}", json={"title": "x"},
                        headers=ADMIN_B).status_code == 404
    # Creator agent may edit its own dispatched task.
    tid2 = _task(client, headers=G2, agent_id="g1", title="g2 派的")
    r = client.patch(f"/tasks/{tid2}", json={"title": "g2 改的"},
                     headers=G2)
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "g2 改的"
    # Empty patch refused.
    assert client.patch(f"/tasks/{tid}", json={},
                        headers=ADMIN).status_code == 400


def test_task_patch_terminal_409(client):
    tid = _task(client)
    storage.set_task_status(tid, "completed", storage.now_iso())
    assert client.patch(f"/tasks/{tid}", json={"title": "x"},
                        headers=ADMIN).status_code == 409


# --- tasks POST reassign ---

def test_task_reassign_moves_and_resets(client):
    tid = _task(client)
    storage.set_task_status(tid, "working", storage.now_iso())
    r = client.post(f"/tasks/{tid}/reassign",
                    json={"agent_id": "g2", "reason": "g1 忙"},
                    headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["agent_id"] == "g2"
    assert r.json()["status"] == "submitted"
    ledger = client.get(f"/tasks/{tid}/ledger",
                        headers=ADMIN).json()["ledger"]
    reassignments = [e for e in ledger
                     if e["event_type"] == "reassigned"]
    assert len(reassignments) == 1
    assert reassignments[0]["detail"]["from_agent_id"] == "g1"
    assert reassignments[0]["detail"]["to_agent_id"] == "g2"


def test_task_reassign_refusals(client):
    tid = _task(client)
    assert client.post(f"/tasks/{tid}/reassign",
                       json={"agent_id": "g1"},
                       headers=ADMIN).status_code == 400
    assert client.post(f"/tasks/{tid}/reassign",
                       json={"agent_id": "nobody"},
                       headers=ADMIN).status_code == 400
    # Assignee cannot reassign its own task away.
    assert client.post(f"/tasks/{tid}/reassign",
                       json={"agent_id": "g2"},
                       headers=G1).status_code == 403
    assert client.post(f"/tasks/{tid}/reassign",
                       json={"agent_id": "g2"},
                       headers=GX).status_code == 404
    assert client.post(f"/tasks/{tid}/reassign",
                       json={"agent_id": "g2"},
                       headers=ADMIN_B).status_code == 404
    # Terminal: completed goes through relay, not reassign.
    storage.set_task_status(tid, "completed", storage.now_iso())
    assert client.post(f"/tasks/{tid}/reassign",
                       json={"agent_id": "g2"},
                       headers=ADMIN).status_code == 409
