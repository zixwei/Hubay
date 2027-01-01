"""agent_connect.py inbox must keep the #91 read-message capability:
listing open tasks alone hides a DM's text, which lives in the task.body
message. Inbox fetches each open task's messages and surfaces the text.
It must also surface tasks I sent (created_by_agent_id == me) with their
messages, or the DM sender can never read the reply (#90 review)."""
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "agent_connect.py"

def _load():
    spec = importlib.util.spec_from_file_location("agent_connect", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

# --- Split parts (move-only, 2026-12-31) ---------------------------
# The test bodies live in agent_connect_test_*.py part files beside
# this facade and are exec'd into this namespace in order, exactly
# like Dart part files (same pattern as test_quota_sync.py): the
# shared _load helper, parametrize marks and every test nodeid
# under test_agent_connect.py are unchanged. Part files carry no
# test_ prefix and no _test.py suffix, so pytest never collects
# them standalone; not importable alone.
_PART_FILES = (
    "agent_connect_test_inbox_dm.py",
    "agent_connect_test_skills_install.py",
    "agent_connect_test_files.py",
    "agent_connect_test_request_retry.py",
    "agent_connect_test_redeem.py",
    "agent_connect_test_skills_sync.py",
    "agent_connect_test_etag_paging.py",
    "agent_connect_test_inbox_incremental.py",
    "agent_connect_test_auth_backoff.py",
)
_HERE = os.path.dirname(os.path.abspath(__file__))
for _part_name in _PART_FILES:
    _part_path = os.path.join(_HERE, _part_name)
    with open(_part_path, encoding="utf-8") as _fh:
        exec(compile(_fh.read(), _part_path, "exec"), globals())
del _part_name, _part_path, _fh
