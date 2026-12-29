"""One-click tenant key rotation: new key works, old env key revoked,
agent keys cannot rotate, second rotation revokes the first new key."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from conftest import admit_agent

import pytest
from fastapi.testclient import TestClient

from app.identity.keyhash import hash_key_map

TENANT_KEYS = {"key-a": "tenant-a", "key-b": "tenant-b"}
AGENT_KEYS = {"key-worker": {"agent_id": "worker-a", "tenant_id": "tenant-a"}}
ADMIN = {"X-API-Key": "key-a"}
WORKER = {"X-API-Key": "key-worker"}


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    db_path = tmp_path / "rotate.db"
    monkeypatch.setenv("AI_FLEET_DB", f"sqlite:///{db_path}")
    monkeypatch.setenv("AI_FLEET_TENANT_API_KEYS", json.dumps(hash_key_map(TENANT_KEYS)))
    monkeypatch.setenv("AI_FLEET_AGENT_API_KEYS", json.dumps(hash_key_map(AGENT_KEYS)))
    import app.config as config

    config.DATABASE_PATH = str(db_path)
    from app import storage as db

    db.init_db()
    yield db_path


@pytest.fixture
def client():
    from app.main import app

    c = TestClient(app)
    r = c.post("/agents", json={"agent_id": "worker-a", "name": "w",
                                "endpoint": "http://w"}, headers=ADMIN)
    assert r.status_code == 200, r.text
    admit_agent(c, "key-a", "worker-a")
    return c


def test_rotate_revokes_old_and_new_works(client):
    r = client.post("/tenant-key/rotate", headers=ADMIN)
    assert r.status_code == 200, r.text
    new_key = r.json()["tenant_key"]
    assert len(new_key) >= 32 and new_key != "key-a"
    assert client.get("/agents", headers={"X-API-Key": new_key}).status_code == 200
    assert client.get("/agents", headers=ADMIN).status_code == 401
    # Other tenant untouched.
    assert client.get("/agents", headers={"X-API-Key": "key-b"}).status_code == 200
    # Second rotation revokes the first new key.
    r2 = client.post("/tenant-key/rotate", headers={"X-API-Key": new_key})
    assert r2.status_code == 200, r2.text
    newer = r2.json()["tenant_key"]
    assert client.get("/agents", headers={"X-API-Key": new_key}).status_code == 401
    assert client.get("/agents", headers={"X-API-Key": newer}).status_code == 200


def test_agent_key_cannot_rotate(client):
    assert client.post("/tenant-key/rotate", headers=WORKER).status_code == 403
    assert client.post("/tenant-key/rotate").status_code == 401
