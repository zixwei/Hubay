"""Audit S3 Hub connector missing operations (8 items).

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
    return connectors.register_connector(
        tenant, cid, vendor, "REST", "1.0", "1.0", "0.1.0",
        "api-key", endpoint)


def test_search_filter_pagination():
    for i in range(5):
        _seed(cid=f"c{i}", vendor="Acme" if i % 2 else "Globex",
              endpoint=f"https://h{i}.example.com")
    connectors.enable_connector("t1", "c1")
    _seed(tenant="t2", cid="other")
    client = _client()
    body = client.get("/connectors").json()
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
    assert body["vault_ref"] == ""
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
    # History survives the delete (auditable), scoped to the tenant.
    rows, total = storage.list_connector_history("t1", "c1")
    assert rows[0]["action"] == "deleted" and total >= 2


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


def test_history_order_and_pagination():
    _seed()
    client = _client()
    client.patch("/connectors/c1", json={"vendor": "NewCo"})
    connectors.enable_connector("t1", "c1")
    body = client.get("/connectors/c1/history").json()
    actions = [h["action"] for h in body["history"]]
    assert actions == ["status_changed", "updated", "registered"]
    assert body["total"] == 3
    page = client.get("/connectors/c1/history",
                      params={"limit": 1, "offset": 1}).json()
    assert [h["action"] for h in page["history"]] == ["updated"]
    assert _client("t2").get(
        "/connectors/c1/history").status_code == 404


def test_reauth_vault_ref_only():
    _seed()
    storage.upsert_secret("t1", "my-key", "nonce", "cipher", "kid",
                          "2026-01-01T00:00:00Z")
    client = _client()
    r = client.post("/connectors/c1/reauth",
                    json={"vault_ref": "my-key", "auth_method": "bearer"})
    assert r.status_code == 200, r.text
    assert r.json()["vault_ref"] == "my-key"
    assert r.json()["auth_method"] == "bearer"
    # Missing vault entry, secret-looking value, and a raw secret field
    # are all refused; nothing is stored.
    assert client.post("/connectors/c1/reauth",
                       json={"vault_ref": "nope"}).status_code == 400
    assert client.post(
        "/connectors/c1/reauth",
        json={"vault_ref": "sk-live secret=value"}).status_code == 400
    assert client.post(
        "/connectors/c1/reauth",
        json={"vault_ref": "my-key", "secret": "x"}).status_code == 422
    assert connectors.get_connector("c1", "t1")["vault_ref"] == "my-key"


def test_export_import_roundtrip_skip_and_upsert():
    _seed()
    _seed(cid="c2", vendor="Globex")
    client = _client()
    bundle = client.get("/connectors/export").json()
    assert bundle["version"] == 1 and len(bundle["connectors"]) == 2
    assert all("tenant_id" not in c for c in bundle["connectors"])

    other = _client("t2")
    # c1/c2 ids are globally taken by t1: skipped, never hijacked.
    r = other.post("/connectors/import", json=bundle).json()
    assert r["created_count"] == 0 and r["skipped_count"] == 2

    client.delete("/connectors/c2")
    bundle["connectors"][0]["vendor"] = "Changed"
    r = client.post("/connectors/import", json=bundle).json()
    assert r["created"] == ["c2"] and r["skipped"] == ["c1"]
    assert connectors.get_connector("c1", "t1")["vendor"] == "Acme"
    r = client.post("/connectors/import",
                    json={**bundle, "mode": "upsert"}).json()
    assert r["updated_count"] == 2
    assert connectors.get_connector("c1", "t1")["vendor"] == "Changed"


def test_import_validates_before_writing():
    client = _client()
    bad = {"connectors": [
        {"connector_id": "ok1", "vendor": "V", "api_type": "REST",
         "protocol_version": "1", "sdk_version": "1",
         "connector_version": "1", "auth_method": "api-key",
         "endpoint": "https://example.com"},
        {"connector_id": "bad1", "vendor": ""},
    ]}
    assert client.post("/connectors/import", json=bad).status_code == 400
    assert connectors.get_connector("ok1", "t1") is None
    assert client.post("/connectors/import",
                       json={"connectors": [], "mode": "x"}
                       ).status_code == 400
