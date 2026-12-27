"""Group message edit / recall-delete / pin (audit S1b, main.py routes).

- author edits own message: timeline text changes, states.edited set;
- non-author member edit/delete -> 403; non-member / cross-tenant -> 404;
- recall clears text + states.deleted=recall; delete mode recorded;
  repeat delete idempotent; editing a recalled message -> 409;
- pin/unpin a group message and a member reply entry; states.pinned
  follows; pinning an unknown id -> 404.

Run:  python -m pytest tests/test_group_message_marks.py -q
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
    db_path = tmp_path / "group_marks.db"
    monkeypatch.setenv("AI_FLEET_DB", f"sqlite:///{db_path}")
    monkeypatch.setenv("AI_FLEET_TENANT_API_KEYS",
                       json.dumps(hash_key_map(TENANT_KEYS)))
    monkeypatch.setenv("AI_FLEET_AGENT_API_KEYS",
                       json.dumps(hash_key_map(AGENT_KEYS)))
    import app.config as config

    config.DATABASE_PATH = str(db_path)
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
        admit_agent(c, "key-a", agent_id, account_ref=f"gm-{agent_id}")
    return c


def _chat_with_message(c):
    r = c.post("/group-chats", json={
        "name": "项目群", "agent_ids": ["g1", "g2"],
        "client_idempotency_key": "chat-1"}, headers=ADMIN)
    assert r.status_code == 200, r.text
    chat_id = r.json()["chat_id"]
    r = c.post(f"/group-chats/{chat_id}/messages", json={
        "text": "原始消息", "client_idempotency_key": "msg-1"}, headers=ADMIN)
    assert r.status_code == 200, r.text
    return chat_id, r.json()["group_message_id"]


def _states(c, chat_id, headers=ADMIN):
    r = c.get(f"/group-chats/{chat_id}/messages/states", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _timeline_texts(c, chat_id):
    r = c.get(f"/group-chats/{chat_id}/timeline", headers=ADMIN)
    assert r.status_code == 200, r.text
    return {e["entry_id"]: e.get("text") for e in r.json()["entries"]}


def test_edit_own_message_updates_timeline_and_states(client):
    chat_id, mid = _chat_with_message(client)
    r = client.post(f"/group-chats/{chat_id}/messages/{mid}/edit",
                    json={"text": "改后的消息"}, headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["text"] == "改后的消息" and r.json()["edited_at"]
    assert _timeline_texts(client, chat_id)[mid] == "改后的消息"
    assert mid in _states(client, chat_id)["edited"]
    # Empty / overlong edits are 400 and change nothing.
    for bad in ("", "  ", "x" * 4001):
        r = client.post(f"/group-chats/{chat_id}/messages/{mid}/edit",
                        json={"text": bad}, headers=ADMIN)
        assert r.status_code == 400, r.text
    assert _timeline_texts(client, chat_id)[mid] == "改后的消息"


def test_only_author_edits_or_deletes(client):
    chat_id, mid = _chat_with_message(client)
    # Member g1 did not write the owner's message.
    r = client.post(f"/group-chats/{chat_id}/messages/{mid}/edit",
                    json={"text": "篡改"}, headers=G1)
    assert r.status_code == 403, r.text
    r = client.post(f"/group-chats/{chat_id}/messages/{mid}/delete",
                    json={"mode": "recall"}, headers=G1)
    assert r.status_code == 403, r.text
    # Non-member agent and other tenant: 404, existence not leaked.
    for headers in (GX, ADMIN_B):
        r = client.post(f"/group-chats/{chat_id}/messages/{mid}/edit",
                        json={"text": "x"}, headers=headers)
        assert r.status_code == 404, r.text
        r = client.get(f"/group-chats/{chat_id}/messages/states",
                       headers=headers)
        assert r.status_code == 404, r.text
    # A member edits its own message; the owner cannot edit the member's.
    r = client.post(f"/group-chats/{chat_id}/messages", json={
        "text": "g1 的话", "client_idempotency_key": "msg-g1"}, headers=G1)
    assert r.status_code == 200, r.text
    g1_mid = r.json()["group_message_id"]
    r = client.post(f"/group-chats/{chat_id}/messages/{g1_mid}/edit",
                    json={"text": "g1 改的话"}, headers=G1)
    assert r.status_code == 200, r.text
    r = client.post(f"/group-chats/{chat_id}/messages/{g1_mid}/edit",
                    json={"text": "主人改"}, headers=ADMIN)
    assert r.status_code == 403, r.text


def test_recall_and_delete_modes(client):
    chat_id, mid = _chat_with_message(client)
    r = client.post(f"/group-chats/{chat_id}/messages/{mid}/delete",
                    json={"mode": "recall"}, headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["mode"] == "recall" and r.json()["stored"] is True
    assert _timeline_texts(client, chat_id)[mid] == ""
    assert _states(client, chat_id)["deleted"] == {mid: "recall"}
    # Repeat delete is idempotent; editing a recalled message is 409.
    r = client.post(f"/group-chats/{chat_id}/messages/{mid}/delete",
                    json={"mode": "delete"}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["stored"] is False
    assert r.json()["mode"] == "recall"
    r = client.post(f"/group-chats/{chat_id}/messages/{mid}/edit",
                    json={"text": "复活"}, headers=ADMIN)
    assert r.status_code == 409, r.text
    # Delete mode on a fresh message records mode=delete.
    r = client.post(f"/group-chats/{chat_id}/messages", json={
        "text": "第二条", "client_idempotency_key": "msg-2"}, headers=ADMIN)
    mid2 = r.json()["group_message_id"]
    r = client.post(f"/group-chats/{chat_id}/messages/{mid2}/delete",
                    json={"mode": "delete"}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["mode"] == "delete"
    assert _states(client, chat_id)["deleted"][mid2] == "delete"


def test_pin_unpin_message_and_reply(client):
    chat_id, mid = _chat_with_message(client)
    r = client.post(f"/group-chats/{chat_id}/messages/{mid}/pin",
                    headers=G2)  # any member may pin
    assert r.status_code == 200, r.text
    assert _states(client, chat_id)["pinned"] == [mid]
    # A member reply entry (task message) is pinnable too.
    tasks = [t for t in client.get("/tasks", headers=ADMIN).json()
             if t["group_id"] == chat_id and t["agent_id"] == "g1"]
    assert tasks
    task_id = tasks[0]["task_id"]
    r = client.post(f"/tasks/{task_id}/messages", json={
        "sender_agent_id": "g1", "recipient_agent_id": "console",
        "event_type": "task.report",
        "payload": {"text": "g1 的回复"},
        "idempotency_key": "reply-1"}, headers=G1)
    assert r.status_code in (200, 201), r.text
    entries = client.get(f"/group-chats/{chat_id}/timeline",
                         headers=ADMIN).json()["entries"]
    reply = next(e for e in entries if e["kind"] == "reply")
    r = client.post(
        f"/group-chats/{chat_id}/messages/{reply['entry_id']}/pin",
        headers=ADMIN)
    assert r.status_code == 200, r.text
    assert set(_states(client, chat_id)["pinned"]) == {mid,
                                                        reply["entry_id"]}
    r = client.post(f"/group-chats/{chat_id}/messages/{mid}/unpin",
                    headers=ADMIN)
    assert r.status_code == 200 and r.json()["pinned"] is False
    assert _states(client, chat_id)["pinned"] == [reply["entry_id"]]
    # Unknown id / non-member: 404.
    r = client.post(f"/group-chats/{chat_id}/messages/gm-nope/pin",
                    headers=ADMIN)
    assert r.status_code == 404, r.text
    r = client.post(f"/group-chats/{chat_id}/messages/{mid}/pin",
                    headers=GX)
    assert r.status_code == 404, r.text
