"""Quota sync + smart switch: fresh quota lifts recommendation,
exhausted blocks, stale/unknown stay neutral and labelled."""
import json
import os
import random
import string
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from conftest import admit_agent

import pytest
from fastapi.testclient import TestClient

from app import config, dispatch_score, quota_sync, storage
from app.identity.keyhash import hash_key_map

TENANT_KEYS = {"key-a": "tenant-a", "key-b": "tenant-b"}
AGENT_KEYS = {"key-fast": {"agent_id": "fast", "tenant_id": "tenant-a"}}
ADMIN = {"X-API-Key": "key-a"}
ADMIN_B = {"X-API-Key": "key-b"}
AGENT = {"X-API-Key": "key-fast"}


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    db_path = tmp_path / "quota_sync.db"
    monkeypatch.setenv("AI_FLEET_DB", f"sqlite:///{db_path}")
    monkeypatch.setenv("AI_FLEET_TENANT_API_KEYS",
                       json.dumps(hash_key_map(TENANT_KEYS)))
    monkeypatch.setenv("AI_FLEET_AGENT_API_KEYS",
                       json.dumps(hash_key_map(AGENT_KEYS)))
    monkeypatch.setattr(config, "DATABASE_PATH", str(db_path))
    storage.init_db()
    yield


@pytest.fixture
def client():
    from app.main import app

    c = TestClient(app)
    for agent_id in ("fast", "slow"):
        r = c.post("/agents", json={"agent_id": agent_id,
                                    "name": agent_id,
                                    "endpoint": f"http://{agent_id}"},
                   headers=ADMIN)
        assert r.status_code == 200, r.text
        admit_agent(c, "key-a", agent_id, account_ref=f"qs-{agent_id}")
    return c


def _now():
    return datetime.now(timezone.utc)


def _row(agent_id, ratio, hours_ago=0, **kw):
    row = {"agent_id": agent_id, "account_ref": f"acc-{agent_id}",
           "provider": "example", "source": "official_api",
           "remaining_ratio": ratio,
           "observed_at": (_now() - timedelta(hours=hours_ago)).isoformat()}
    row.update(kw)
    return row


def _complete(client, agent_id, n=3):
    for _ in range(n):
        r = client.post("/tasks", json={"agent_id": agent_id,
                                        "title": "t"}, headers=ADMIN)
        tid = r.json()["task_id"]
        for status in ("working", "completed"):
            r = client.post(f"/tasks/{tid}/status",
                            json={"status": status}, headers=ADMIN)
            assert r.status_code == 200, r.text

# --- Split parts (move-only, 2026-12-31) ---------------------------
# The test bodies live in quota_sync_*.py part files beside this
# facade and are exec'd into this namespace in order, exactly like
# Dart part files (same pattern as fleet-kit/scripts/agent_connect.py):
# shared fixtures (fresh_db autouse / client), helpers (_row/_screen/
# _view_row/...), parametrize/xfail marks and every test nodeid under
# test_quota_sync.py are unchanged. Part files carry no test_ prefix,
# so pytest never collects them standalone; not importable alone.
_PART_FILES = (
    "quota_sync_core.py",
    "quota_sync_v261.py",
    "quota_sync_r30_r33.py",
    "quota_sync_r34_r36.py",
    "quota_sync_r37_split.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
