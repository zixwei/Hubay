"""Crash owner gate (card E, wuse B-PRIVACY-C2-OWNER).

crash_plugin_enabled is Hub-sourced, default OFF; the client
reads GET /crash/status and treats fetch failure as disabled.
"""
import json

import pytest
from fastapi.testclient import TestClient

from app import config
from app import storage as db
from app.identity.keyhash import hash_key_map
from app.main import app

TENANT = {"X-API-Key": "key-a"}


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    config.DATABASE_PATH = str(tmp_path / "fleet.db")
    db.init_db()
    monkeypatch.setenv("AI_FLEET_TENANT_API_KEYS", json.dumps(
        hash_key_map({"key-a": "tenant-a"})))
    monkeypatch.setattr(config, "CRASH_PLUGIN_ENABLED", False)
    yield


def test_crash_status_default_off_and_owner_switch(monkeypatch):
    with TestClient(app) as client:
        r = client.get("/crash/status", headers=TENANT)
        assert r.status_code == 200, r.text
        assert r.json() == {"enabled": False, "reporter": "sentry"}
        monkeypatch.setattr(config, "CRASH_PLUGIN_ENABLED", True)
        r = client.get("/crash/status", headers=TENANT)
        assert r.json()["enabled"] is True


def test_crash_status_requires_auth():
    with TestClient(app) as client:
        assert client.get("/crash/status").status_code in (401, 403)
