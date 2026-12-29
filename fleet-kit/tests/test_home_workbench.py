"""Home workbench backend (#516 contract): derivation matrix, checklist,
dispatch idempotency, list ETag 304, review If-Match 409 / return reason.

Run: python -m pytest tests/test_home_workbench.py -q
"""
import itertools
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from fastapi.testclient import TestClient

from app.home_workbench import derive_home_view, in_review_checklist
from app.identity.keyhash import hash_key, hash_key_map

TENANT_KEYS = {"key-a": "tenant-a"}
AGENT_KEYS = {
    "key-coder": {"agent_id": "coder", "tenant_id": "tenant-a"},
    "key-reviewer": {"agent_id": "reviewer", "tenant_id": "tenant-a"},
}
ADMIN = {"X-API-Key": "key-a"}
CODER = {"X-API-Key": "key-coder"}
REVIEWER = {"X-API-Key": "key-reviewer"}


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    db_path = tmp_path / "fleet.db"
    monkeypatch.setenv("AI_FLEET_DB", f"sqlite:///{db_path}")
    monkeypatch.setenv("AI_FLEET_TENANT_API_KEYS",
                       json.dumps(hash_key_map(TENANT_KEYS)))
    monkeypatch.setenv("AI_FLEET_AGENT_API_KEYS",
                       json.dumps(hash_key_map(AGENT_KEYS)))
    monkeypatch.setenv("AI_FLEET_OPERATOR_API_KEY", hash_key("op-home-key"))
    import app.config as config
    config.DATABASE_PATH = str(db_path)
    from app import storage as db
    db.init_db()
    yield db_path


@pytest.fixture
def client():
    from app.main import app
    from conftest import admit_agent
    c = TestClient(app)
    for agent_id in ("coder", "reviewer"):
        r = c.post("/agents", json={"agent_id": agent_id, "name": agent_id,
                                    "endpoint": f"http://{agent_id}"},
                   headers=ADMIN)
        assert r.status_code == 200, r.text
        admit_agent(c, "key-a", agent_id, account_ref=f"home-sub-{agent_id}")
    return c


def _task(status, verdict="", **kw):
    base = {"status": status, "reviewer": "reviewer", "holder": "coder",
            "assignee": "coder", "dispatcher": "user", "unresolved": [],
            "conclusion": {"verdict": verdict, "head": "abc"} if verdict else None}
    base.update(kw)
    return base


def test_home_view_derivation_matrix():
    # Every nine-state x verdict x me-flag combo has a home.
    for status, verdict in itertools.product(
            ("open", "pending_handoff", "claimed", "in_progress", "blocked",
             "in_review", "done", "suspended", "void"),
            ("", "delivered", "accepted", "returned")):
        for me in ("user", "reviewer", "coder"):
            view, reason = derive_home_view(
                _task(status, verdict), me,
                unresolved_resolvers=["user"], blocked_waiting=["user"])
            assert view in ("needs_me", "active", "done") and reason


def test_returned_active_hits_before_generic():
    view, reason = derive_home_view(_task("open", "returned"), "user")
    assert view == "active" and "已打回" in reason
    view, _ = derive_home_view(_task("blocked", "returned"), "user")
    assert view == "active"


def test_done_non_accepted_is_active():
    for verdict in ("returned", "delivered", ""):
        view, _ = derive_home_view(_task("done", verdict), "user")
        assert view == "active"
    view, _ = derive_home_view(_task("done", "accepted"), "user")
    assert view == "done"


def test_suspended_non_me_is_active():
    view, _ = derive_home_view(_task("suspended"), "coder")
    assert view == "active"
    view, _ = derive_home_view(_task("suspended"), "user")
    assert view == "needs_me"


def test_open_task_not_needs_me():
    view, _ = derive_home_view(_task("open"), "user")
    assert view == "active"


def test_in_review_only_reviewer_needs_me():
    assert derive_home_view(_task("in_review"), "reviewer")[0] == "needs_me"
    assert derive_home_view(_task("in_review"), "user")[0] == "active"


def test_in_review_checklist_missing_each():
    bare = _task("open", reviewer=None, holder=None, conclusion=None,
                 acceptance_criteria=[], deliverables=[], unresolved=["q"],
                 current_attempt=None, attempts=[])
    missing = in_review_checklist(bare, test_evidence="")
    for code in ("IN_REVIEW_STATE_FORBIDDEN", "IN_REVIEW_STALE_ATTEMPT",
                 "IN_REVIEW_REVIEWER_REQUIRED", "IN_REVIEW_ACCEPTANCE_REQUIRED",
                 "IN_REVIEW_DELIVERABLE_REQUIRED", "IN_REVIEW_HEAD_REQUIRED",
                 "IN_REVIEW_UNRESOLVED_EXISTS",
                 "IN_REVIEW_TEST_EVIDENCE_REQUIRED"):
        assert code in missing


def test_self_accept_forbidden():
    task = _task("in_review", reviewer="coder", current_attempt="t#1",
                 attempts=[{"role": "coder"}],
                 acceptance_criteria=[{"text": "x", "check": "y"}],
                 deliverables=["link"])
    assert "SELF_ACCEPT_FORBIDDEN" in in_review_checklist(task)


def _dispatch(client, key="k1", text="做首页后端", **kw):
    return client.post("/home/tasks", headers={**ADMIN, "Idempotency-Key": key},
                       json={"text": text, **kw})


def test_dispatch_idempotency_key(client):
    first = _dispatch(client, assignee="coder", reviewer="reviewer")
    assert first.status_code == 201, first.text
    again = _dispatch(client, assignee="coder", reviewer="reviewer")
    assert again.status_code == 200 and again.json()["replayed"] is True
    assert again.json()["task_id"] == first.json()["task_id"]
    clash = _dispatch(client, text="另一件事")
    assert clash.status_code == 409
    missing_key = client.post("/home/tasks", headers=ADMIN,
                              json={"text": "x"})
    assert missing_key.status_code == 422


def test_home_list_etag_304(client):
    _dispatch(client)
    listed = client.get("/home/tasks?view=active", headers=ADMIN)
    assert listed.status_code == 200 and listed.json()["items"]
    etag = listed.headers["etag"]
    cached = client.get("/home/tasks?view=active",
                        headers={**ADMIN, "If-None-Match": etag})
    assert cached.status_code == 304


def _delivered_task(client):
    created = _dispatch(client, key="k-review", assignee="coder",
                        reviewer="reviewer")
    task_id = created.json()["task_id"]
    claim = client.post(f"/fleet/tasks/{task_id}/claim", headers=CODER,
                        json={"restatement": "做首页后端"})
    assert claim.status_code == 200, claim.text
    from urllib.parse import quote
    attempt = quote(claim.json()["attempt_id"], safe="")
    deliver = client.post(f"/fleet/attempts/{attempt}/deliver", headers=CODER,
                          json={"output_ref": "pr-link", "head": "abc123"})
    assert deliver.status_code == 200, deliver.text
    return task_id


def test_return_requires_reason(client):
    task_id = _delivered_task(client)
    no_reason = client.post(
        f"/home/tasks/{task_id}/review",
        headers={**REVIEWER, "Idempotency-Key": "r1"},
        json={"verdict": "returned"})
    assert no_reason.status_code == 422
    returned = client.post(
        f"/home/tasks/{task_id}/review",
        headers={**REVIEWER, "Idempotency-Key": "r2"},
        json={"verdict": "returned", "reason": "证据不够"})
    assert returned.status_code == 200, returned.text
    assert returned.json()["view"] == "active"


def test_review_if_match_conflict(client):
    task_id = _delivered_task(client)
    conflict = client.post(
        f"/home/tasks/{task_id}/review",
        headers={**REVIEWER, "Idempotency-Key": "r3", "If-Match": "99999"},
        json={"verdict": "accepted", "head": "abc123",
              "test_evidence": "pytest ok"})
    assert conflict.status_code == 409
    accepted = client.post(
        f"/home/tasks/{task_id}/review",
        headers={**REVIEWER, "Idempotency-Key": "r4"},
        json={"verdict": "accepted", "head": "abc123",
              "test_evidence": "pytest ok"})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["view"] == "done"
    replay = client.post(
        f"/home/tasks/{task_id}/review",
        headers={**REVIEWER, "Idempotency-Key": "r4"},
        json={"verdict": "accepted", "head": "abc123",
              "test_evidence": "pytest ok"})
    assert replay.status_code == 200 and replay.json()["replayed"] is True



def test_home_list_review_card_carries_checklist_missing(client):
    # Acceptance zone: an in_review card in the list payload carries
    # the same checklist_missing the detail path reports, so the UI
    # can hold one-click accept before the click (not only via 422).
    task_id = _delivered_task(client)
    listed = client.get("/home/tasks?view=active", headers=ADMIN)
    assert listed.status_code == 200, listed.text
    items = {i["task_id"]: i for i in listed.json()["items"]}
    assert items[task_id]["status"] == "in_review"
    detail = client.get(f"/home/tasks/{task_id}", headers=ADMIN)
    assert detail.status_code == 200, detail.text
    assert items[task_id]["checklist_missing"] == \
        detail.json()["checklist_missing"]
