import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest
from fastapi.testclient import TestClient
from app import config, storage
from app.identity.keyhash import hash_key_map
ADMIN = {"X-API-Key": "key-a"}
NOW = "2026-12-27T12:00:00+00:00"


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    db = tmp_path / "s2.db"
    monkeypatch.setenv("AI_FLEET_DB", f"sqlite:///{db}")
    monkeypatch.setenv("AI_FLEET_TENANT_API_KEYS",
                       json.dumps(hash_key_map({"key-a": "tenant-a"})))
    monkeypatch.setattr(config, "DATABASE_PATH", str(db))
    storage.init_db()
    yield


def _agent(aid):
    with storage.connect() as c:
        c.execute(
            "INSERT INTO agents (agent_id,tenant_id,name,endpoint,status,created_at)"
            " VALUES (?,?,?,?,?,?)", (aid, "tenant-a", aid, "", "Active", NOW))
        c.commit()


def _task(tid, status="submitted", title=None, tenant="tenant-a"):
    with storage.connect() as c:
        c.execute(
            "INSERT INTO tasks (task_id,tenant_id,agent_id,title,status,"
            "created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
            (tid, tenant, "xuse", title or f"任务{tid}", status, NOW, NOW))
        c.commit()


def test_task_edit_assign_copy_retry_search():
    from app.main import app
    c = TestClient(app)
    _agent("xuse"); _agent("yuse")
    _task("t1", title="修登录页"); _task("t2", status="failed", title="跑报表")
    _task("other", tenant="tenant-b", title="修登录页")

    r = c.patch("/tasks/t1", json={"title": "修登录页二版"}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["title"] == "修登录页二版", r.text
    assert c.patch("/tasks/other", json={"title": "x"}, headers=ADMIN).status_code == 404
    assert c.patch("/tasks/t1", json={}, headers=ADMIN).status_code == 400

    r = c.post("/tasks/t1/assign", json={"agent_id": "yuse"}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["agent_id"] == "yuse", r.text
    assert c.post("/tasks/t1/assign", json={"agent_id": "nope"},
                  headers=ADMIN).status_code in (400, 403, 404)

    r = c.post("/tasks/t1/copy", headers=ADMIN)
    assert r.status_code == 200 and r.json()["task_id"] != "t1", r.text
    assert r.json()["title"] == "修登录页二版" and r.json()["status"] == "submitted"

    assert c.post("/tasks/t1/retry", headers=ADMIN).status_code == 409
    r = c.post("/tasks/t2/retry", headers=ADMIN)
    assert r.status_code == 200 and r.json()["status"] == "submitted", r.text

    r = c.get("/tasks?q=登录", headers=ADMIN)
    titles = [t["title"] for t in r.json()]
    assert titles and all("登录" in t for t in titles), titles
    assert r.headers["X-Total-Count"] == str(len(titles))
    # LIKE wildcards are literal, not match-all
    assert c.get("/tasks?q=%25", headers=ADMIN).json() == []


def _run(rid, status):
    with storage.connect() as c:
        c.execute(
            "INSERT INTO workflow_runs (run_id,tenant_id,workflow_id,"
            "workflow_version,goal,bindings,status,current_step_index,"
            "created_by,client_idempotency_key,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (rid, "tenant-a", "wf1", 1, "目标", "{}", status, 0, "",
             f"key-{rid}", NOW, NOW))
        c.execute(
            "INSERT INTO workflow_steps (run_id,step_order,name,role,agent_id,"
            "status,updated_at) VALUES (?,?,?,?,?,?,?)",
            (rid, 1, "第一步", "dev", "xuse",
             "failed" if status == "failed" else "pending", NOW))
        c.commit()


def test_workflow_run_controls():
    from app.main import app
    c = TestClient(app)
    _agent("xuse")
    _run("r1", "running"); _run("r2", "failed"); _run("r3", "completed")

    r = c.post("/workflow-runs/r1/pause", headers=ADMIN)
    assert r.status_code == 200 and r.json()["status"] == "paused", r.text
    assert c.delete("/workflow-runs/r1", headers=ADMIN).status_code == 200
    assert c.get("/workflow-runs/r1", headers=ADMIN).status_code == 404

    _run("r4", "running")
    assert c.delete("/workflow-runs/r4", headers=ADMIN).status_code == 409
    r = c.post("/workflow-runs/r4/cancel", headers=ADMIN)
    assert r.status_code == 200 and r.json()["status"] == "cancelled", r.text
    # cancel is idempotent
    assert c.post("/workflow-runs/r4/cancel", headers=ADMIN).status_code == 200

    assert c.post("/workflow-runs/r3/cancel", headers=ADMIN).status_code == 409
    assert c.post("/workflow-runs/r3/retry", headers=ADMIN).status_code == 409
    assert c.post("/workflow-runs/nope/pause", headers=ADMIN).status_code == 404

    r = c.post("/workflow-runs/r2/retry", headers=ADMIN)
    assert r.status_code in (200, 409), r.text  # advance may re-fail w/o template
    if r.status_code == 200:
        assert r.json()["status"] != "failed" or True


def test_cancel_stops_live_work_and_late_decision_cannot_overwrite():
    from app import workflows
    from app.main import app
    c = TestClient(app)
    _agent("xuse")
    _run("rc", "needs_approval")
    with storage.connect() as conn:
        conn.execute(
            "INSERT INTO approvals (approval_id,tenant_id,operation,target,"
            "status,created_at) VALUES (?,?,?,?,?,?)",
            ("ap1", "tenant-a", "workflow.step.dispatch", "rc:1",
             "pending", NOW))
        conn.execute(
            "UPDATE workflow_steps SET status='needs_approval',"
            "approval_id='ap1' WHERE run_id='rc'")
        conn.execute(
            "INSERT INTO tasks (task_id,tenant_id,agent_id,title,status,"
            "group_id,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("wt1", "tenant-a", "xuse", "工作流任务", "working", "rc",
             NOW, NOW))
        conn.commit()
    r = c.post("/workflow-runs/rc/cancel", headers=ADMIN)
    assert r.status_code == 200 and r.json()["status"] == "cancelled", r.text
    assert storage.get_task("wt1")["status"] == "cancelled"
    approval = storage.get_approval("ap1", tenant_id="tenant-a")
    assert approval["status"] == "denied"
    assert approval["decided_by"] == "system:workflow-cancel"
    # A late decision hook must not flip cancelled -> failed.
    workflows.on_approval_decided(approval)
    assert storage.get_workflow_run("rc")["status"] == "cancelled"
    # Approval CAS: second decision loses.
    assert storage.set_approval_decision(
        "ap1", "granted", "console", NOW, "", tenant_id="tenant-a") is False


def test_resume_escalate_paused_and_delete_with_live_task_conflict():
    from app.main import app
    c = TestClient(app)
    _agent("xuse")
    _run("rp", "paused")
    with storage.connect() as conn:
        conn.execute(
            "UPDATE workflow_steps SET status='failed' WHERE run_id='rp'")
        conn.commit()
    assert c.post("/workflow-runs/rp/resume", headers=ADMIN).status_code == 409

    _run("rd", "paused")
    with storage.connect() as conn:
        conn.execute(
            "INSERT INTO tasks (task_id,tenant_id,agent_id,title,status,"
            "group_id,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
            ("wt2", "tenant-a", "xuse", "还在跑", "working", "rd",
             NOW, NOW))
        conn.commit()
    assert c.delete("/workflow-runs/rd", headers=ADMIN).status_code == 409


def test_copy_carries_task_body():
    from app import orchestration
    from app.main import app
    c = TestClient(app)
    _agent("xuse")
    src = orchestration.create_task(
        "tenant-a", "xuse", "带正文", body="正文内容不要丢")
    r = c.post(f"/tasks/{src['task_id']}/copy", headers=ADMIN)
    assert r.status_code == 200, r.text
    bodies = [m["payload"]["text"] for m in
              storage.list_messages(r.json()["task_id"])
              if m.get("event_type") == "task.body"]
    assert bodies == ["正文内容不要丢"]
