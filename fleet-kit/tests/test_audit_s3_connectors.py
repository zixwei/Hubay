"""Audit S3 Hub connector missing operations (5 items).

Router is mounted on a bare FastAPI app here (main.py wiring is done
by the main session); auth dependencies are overridden per tenant.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import config, connectors, storage
from app.identity import require_api_key, require_tenant_auth
from app.routers import audit_s3_connectors


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    db_path = tmp_path / "s3.db"
    monkeypatch.setattr(config, "DATABASE_PATH", str(db_path))
    storage.init_db()
    yield


def _client(tenant="t1"):
    app = FastAPI()
    app.include_router(audit_s3_connectors.router)
    auth = {"tenant_id": tenant, "agent_id": None,
            "auth_kind": "tenant"}
    app.dependency_overrides[require_api_key] = lambda: auth
    app.dependency_overrides[require_tenant_auth] = lambda: auth
    return TestClient(app)


def _seed(tenant="t1", cid="c1", vendor="Acme", endpoint="https://example.com"):
    # Generic registry register route is removed; seed rows directly.
    storage.insert_connector(
        cid, tenant, vendor, "REST", "1.0", "1.0", "0.1.0",
        "api-key", endpoint, "", "", "Pending", "2026-01-01T00:00:00Z")
    return connectors.get_connector(cid, tenant)


def test_search_filter_pagination():
    for i in range(5):
        _seed(cid=f"c{i}", vendor="Acme" if i % 2 else "Globex",
              endpoint=f"https://h{i}.example.com")
    storage.set_connector_status("c1", "Active", tenant_id="t1")
    _seed(tenant="t2", cid="other")
    client = _client()
    body = client.get("/connectors", params={"limit": 50}).json()
    assert body["total"] == 5 and len(body["connectors"]) == 5
    page = client.get("/connectors",
                      params={"limit": 2, "offset": 2}).json()
    assert page["total"] == 5 and len(page["connectors"]) == 2
    assert page["limit"] == 2 and page["offset"] == 2
    hit = client.get("/connectors", params={"q": "acme"}).json()
    assert hit["total"] == 2  # q is a case-insensitive substring match
    hit = client.get("/connectors", params={"vendor": "Globex"}).json()
    assert hit["total"] == 3
    hit = client.get("/connectors", params={"status": "Active"}).json()
    assert [c["connector_id"] for c in hit["connectors"]] == ["c1"]
    hit = client.get("/connectors", params={"q": "h3.example"}).json()
    assert [c["connector_id"] for c in hit["connectors"]] == ["c3"]
    assert client.get("/connectors",
                      params={"status": "Bogus"}).status_code == 400
    assert client.get("/connectors",
                      params={"limit": 0}).status_code == 422


def test_detail_has_created_at_and_cross_tenant_404():
    _seed()
    client = _client()
    body = client.get("/connectors/c1").json()
    assert body["created_at"]
    assert body["last_checked_at"] is None
    assert "vault_ref" not in body
    assert _client("t2").get("/connectors/c1").status_code == 404


def test_patch_edit_and_guards():
    _seed()
    client = _client()
    r = client.patch("/connectors/c1",
                     json={"vendor": "NewCo", "known_limits": "slow"})
    assert r.status_code == 200, r.text
    assert r.json()["vendor"] == "NewCo"
    assert r.json()["updated_at"]
    assert client.patch("/connectors/c1",
                        json={"status": "Active"}).status_code == 422
    assert client.patch("/connectors/c1",
                        json={"vendor": "  "}).status_code == 400
    assert client.patch("/connectors/c1", json={}).status_code == 400
    assert _client("t2").patch(
        "/connectors/c1", json={"vendor": "X"}).status_code == 404
    assert connectors.get_connector("c1", "t1")["vendor"] == "NewCo"


def test_delete():
    _seed()
    client = _client()
    assert _client("t2").delete("/connectors/c1").status_code == 404
    r = client.delete("/connectors/c1")
    assert r.status_code == 200 and r.json() == {
        "deleted": True, "connector_id": "c1"}
    assert client.get("/connectors/c1").status_code == 404
    assert client.delete("/connectors/c1").status_code == 404
    assert connectors.get_connector("c1", "t1") is None


def test_health_test_ssrf_blocked_persists_last_checked():
    _seed(endpoint="https://127.0.0.1")
    client = _client()
    r = client.post("/connectors/c1/test")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is False and body["error"]
    assert body["last_checked_at"]
    row = connectors.get_connector("c1", "t1")
    assert row["last_checked_at"] == body["last_checked_at"]
    assert row["last_check_status"] == "failed"
    assert row["last_check_error"] == body["error"]


def test_health_test_ok_via_probe(monkeypatch):
    _seed()
    monkeypatch.setattr(
        connectors, "_probe_endpoint",
        lambda endpoint, tenant_id: {"host": "example.com", "port": 443,
                                     "pinned_ip": "93.184.216.34"})
    body = _client().post("/connectors/c1/test").json()
    assert body["ok"] is True and body["host"] == "example.com"
    assert body["connector"]["last_check_status"] == "ok"
    assert _client("t2").post("/connectors/c1/test").status_code == 404
