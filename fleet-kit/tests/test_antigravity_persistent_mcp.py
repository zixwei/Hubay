"""Antigravity persistent cross-session Hubay connection & MCP Fleet parity.

Covers:
1. Remote MCP (/mcp) inbox & nine-state Fleet handoff/claim/deliver/review/ledger
   loop (Zuse hands off -> Antigravity claims & delivers -> Zuse reviews/accepts),
   plus delivery ACK, participant isolation, OAuth scope filtering, and emergency stop.
2. Embedded local MCP facade (fleet-kit/mcp_server.py) parity for the same tools
   plus FLEET_AGENT_KEY / state-file identity fallback.
"""
import json
import os
import pathlib
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from conftest import admit_agent

import pytest
from fastapi.testclient import TestClient

from app import config, storage
from app.identity.keyhash import hash_key_map
import mcp_server

ROOT = pathlib.Path(__file__).resolve().parents[2]
TENANT_KEYS = {"tkey-a": "tenant-a", "tkey-b": "tenant-b"}
AGENT_KEYS = {
    "zuse-key": {"agent_id": "zuse", "tenant_id": "tenant-a"},
    "anti-key": {"agent_id": "antigravity", "tenant_id": "tenant-a"},
    "bystander-key": {"agent_id": "bystander", "tenant_id": "tenant-a"},
    "other-key": {"agent_id": "other", "tenant_id": "tenant-b"},
}
ADMIN = {"X-API-Key": "tkey-a"}


def _unwrap(tool):
    return getattr(tool, "fn", tool)


class _TestClientAdapter:
    """Adapt TestClient to the httpx.Client surface mcp_server uses."""

    def __init__(self, client):
        self._client = client

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get(self, path, headers=None, params=None):
        return self._client.get(path, headers=headers, params=params)

    def post(self, path, headers=None, json=None):
        return self._client.post(path, headers=headers, json=json)


@pytest.fixture()
def hub(tmp_path, monkeypatch):
    db_path = tmp_path / "antigravity_mcp.db"
    monkeypatch.setenv("AI_FLEET_DB", f"sqlite:///{db_path}")
    monkeypatch.setenv(
        "AI_FLEET_TENANT_API_KEYS", json.dumps(hash_key_map(TENANT_KEYS))
    )
    monkeypatch.setenv(
        "AI_FLEET_AGENT_API_KEYS", json.dumps(hash_key_map(AGENT_KEYS))
    )
    monkeypatch.setattr(config, "DATABASE_PATH", str(db_path))
    monkeypatch.delenv("OCTOPUS_MCP_EMERGENCY_STOP", raising=False)
    storage.init_db()
    from app.main import app

    with TestClient(app) as client:
        for tkey, tid, agents in (
            (
                "tkey-a",
                "tenant-a",
                [
                    ("zuse", "Zuse", "Muse"),
                    ("antigravity", "Antigravity", "Antigravity"),
                    ("bystander", "Bystander", "Muse"),
                ],
            ),
            ("tkey-b", "tenant-b", [("other", "Other", "Muse")]),
        ):
            hdr = {"X-API-Key": tkey}
            for aid, name, product in agents:
                r = client.post(
                    "/agents",
                    headers=hdr,
                    json={"agent_id": aid, "name": name, "endpoint": f"http://{aid}"},
                )
                assert r.status_code == 200, r.text
                admit_agent(client, tkey, aid, account_ref=f"ref-{tid}-{aid}")
                with storage.connect() as conn:
                    conn.execute(
                        "UPDATE agents SET product = ? WHERE tenant_id = ? AND agent_id = ?",
                        (product, tid, aid),
                    )
                    conn.commit()
        yield client


def _mcp_rpc(client, method, params=None, key="anti-key", req_id=1):
    body = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if req_id is not None:
        body["id"] = req_id
    return client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {key}"},
        json=body,
    )


def _mcp_call(client, name, arguments=None, key="anti-key"):
    resp = _mcp_rpc(
        client,
        "tools/call",
        {"name": name, "arguments": arguments or {}},
        key=key,
    )
    assert resp.status_code == 200, resp.text
    result = resp.json()["result"]
    payload = json.loads(result["content"][0]["text"])
    return result.get("isError", False), payload


def test_remote_mcp_exposes_inbox_and_fleet_handoff_tools(hub):
    tools_r = _mcp_rpc(hub, "tools/list", key="anti-key")
    assert tools_r.status_code == 200, tools_r.text
    names = {t["name"] for t in tools_r.json()["result"]["tools"]}
    expected = {
        "list_tasks",
        "ack_delivery",
        "task_ledger",
        "fleet_board",
        "fleet_claim",
        "fleet_handoff",
        "fleet_deliver",
        "fleet_review",
    }
    assert expected.issubset(names), expected - names


def test_remote_mcp_list_tasks_ack_and_ledger_enforce_participant_scope(hub):
    mine = hub.post(
        "/tasks",
        headers=ADMIN,
        json={
            "agent_id": "antigravity",
            "title": "Fix cloud VM persistence",
            "body": "Ensure single FLEET_HUB_URL migration works",
        },
    )
    assert mine.status_code == 200, mine.text
    my_task_id = mine.json()["task_id"]

    private = hub.post(
        "/tasks",
        headers=ADMIN,
        json={
            "agent_id": "zuse",
            "title": "Zuse internal audit",
            "body": "Private to zuse",
        },
    )
    assert private.status_code == 200, private.text
    zuse_task_id = private.json()["task_id"]

    # Antigravity lists its open tasks with inline messages (one-call inbox).
    is_err, listed = _mcp_call(
        hub,
        "list_tasks",
        {"status": "open", "include_messages": True},
        key="anti-key",
    )
    assert is_err is False, listed
    tasks = listed["data"]["tasks"]
    ids = [t["task_id"] for t in tasks]
    assert my_task_id in ids
    assert zuse_task_id not in ids
    my_entry = next(t for t in tasks if t["task_id"] == my_task_id)
    assert any(
        "FLEET_HUB_URL" in str(m.get("payload") or "")
        for m in my_entry["messages"]
    )

    # Delivery ACK works for recipient and refuses bystander.
    _, delivs = _mcp_call(hub, "list_deliveries", key="anti-key")
    my_delivery = next(
        d for d in delivs["data"]["deliveries"] if d["task_id"] == my_task_id
    )
    err_bystander, _ = _mcp_call(
        hub,
        "ack_delivery",
        {"delivery_id": my_delivery["delivery_id"]},
        key="bystander-key",
    )
    assert err_bystander is True

    err_ack, acked = _mcp_call(
        hub,
        "ack_delivery",
        {"delivery_id": my_delivery["delivery_id"]},
        key="anti-key",
    )
    assert err_ack is False, acked
    assert acked["data"]["stored"] is True

    # Task ledger works for participant and hides non-participant task.
    err_ledger, ledger = _mcp_call(
        hub, "task_ledger", {"task_id": my_task_id}, key="anti-key"
    )
    assert err_ledger is False, ledger
    assert ledger["data"]["task_id"] == my_task_id
    assert len(ledger["data"]["deliveries"]) >= 1

    err_hidden, _ = _mcp_call(
        hub, "task_ledger", {"task_id": zuse_task_id}, key="anti-key"
    )
    assert err_hidden is True


def test_remote_mcp_zuse_handoff_antigravity_deliver_zuse_review_loop(hub):
    # Owner creates a fleet card initially assigned to zuse with zuse as reviewer
    # is forbidden (reviewer != assignee), so owner creates open card with reviewer=zuse,
    # zuse claims it, does initial scoping, and hands off to antigravity!
    created = hub.post(
        "/fleet/tasks",
        headers=ADMIN,
        json={
            "task_id": "T-AGY-1",
            "title": "Antigravity persistent Hubay connection",
            "reviewer": "zuse",
            "acceptance": "pytest + packaging guard green",
        },
    )
    assert created.status_code == 200, created.text

    # Zuse claims T-AGY-1, then hands it off to antigravity via Remote MCP.
    err, z_claim = _mcp_call(
        hub, "fleet_claim", {"task_id": "T-AGY-1"}, key="zuse-key"
    )
    assert err is False, z_claim

    err, handoff = _mcp_call(
        hub,
        "fleet_handoff",
        {
            "task_id": "T-AGY-1",
            "to": "antigravity",
            "goal": "Cross-session persistent Hubay connection + painless URL migration",
            "acceptance": ["Remote MCP has fleet tools", "Single FLEET_HUB_URL migration"],
            "next_steps": ["Implement remote_mcp_fleet.py", "Open PR for zuse review"],
            "done": ["Scoped task and acceptance criteria"],
            "note": "Handing off to Antigravity",
        },
        key="zuse-key",
    )
    assert err is False, handoff
    assert handoff["data"]["status"] == "pending_handoff"

    # Bystander cannot claim a task handed off specifically to antigravity.
    err_bystander, _ = _mcp_call(
        hub, "fleet_claim", {"task_id": "T-AGY-1"}, key="bystander-key"
    )
    assert err_bystander is True

    # Antigravity reads fleet_board, claims T-AGY-1, delivers PR ref.
    err_board, board = _mcp_call(hub, "fleet_board", key="anti-key")
    assert err_board is False, board
    cards = {t["task_id"]: t for t in board["data"]["tasks"]}
    assert cards["T-AGY-1"]["status"] == "pending_handoff"

    err_claim, claimed = _mcp_call(
        hub,
        "fleet_claim",
        {"task_id": "T-AGY-1", "lease_minutes": 60},
        key="anti-key",
    )
    assert err_claim is False, claimed
    attempt_id = claimed["data"]["attempt_id"]
    assert attempt_id.startswith("T-AGY-1#")

    err_deliver, delivered = _mcp_call(
        hub,
        "fleet_deliver",
        {"attempt_id": attempt_id, "output_ref": "PR #691"},
        key="anti-key",
    )
    assert err_deliver is False, delivered
    assert delivered["data"]["in_review"] is True

    # Antigravity cannot self-approve its own delivery.
    err_self, _ = _mcp_call(
        hub,
        "fleet_review",
        {"task_id": "T-AGY-1", "accept": True, "note": "self-approve attempt"},
        key="anti-key",
    )
    assert err_self is True

    # Zuse (designated reviewer) inspects fleet ledger and accepts the delivery!
    err_fledger, fledger = _mcp_call(
        hub,
        "task_ledger",
        {"task_id": "T-AGY-1", "fleet": True},
        key="zuse-key",
    )
    assert err_fledger is False, fledger
    assert fledger["data"]["task_id"] == "T-AGY-1"

    err_rev, reviewed = _mcp_call(
        hub,
        "fleet_review",
        {"task_id": "T-AGY-1", "accept": True, "note": "LGTM, verified tests + packaging"},
        key="zuse-key",
    )
    assert err_rev is False, reviewed
    assert reviewed["data"]["status"] == "done"

    # Emergency stop blocks write tools (fleet_claim) while keeping reads (fleet_board) open.
    os.environ["OCTOPUS_MCP_EMERGENCY_STOP"] = "1"
    try:
        err_read, _ = _mcp_call(hub, "fleet_board", key="anti-key")
        assert err_read is False
        err_write, denied = _mcp_call(
            hub, "fleet_claim", {"task_id": "T-AGY-1"}, key="anti-key"
        )
        assert err_write is True
        assert denied["reason"] == "emergency_stop"
    finally:
        os.environ.pop("OCTOPUS_MCP_EMERGENCY_STOP", None)


def test_embedded_mcp_server_fleet_parity_and_env_fallback(hub, tmp_path, monkeypatch):
    # Verify FLEET_AGENT_KEY (matching agent_connect.py) and state-file fallback work
    # when FLEET_AGENT_API_KEY is unset.
    state_file = tmp_path / "octopus-antigravity.json"
    state_file.write_text(
        json.dumps(
            {
                "hub": "https://old-tunnel.example",
                "agent_id": "antigravity",
                "agent_key": "anti-key",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.delenv("FLEET_AGENT_API_KEY", raising=False)
    monkeypatch.setenv("FLEET_HUB_URL", "https://migrated-domain.example")
    monkeypatch.setenv("OCTOPUS_STATE_FILE", str(state_file))
    monkeypatch.setattr(mcp_server, "AGENT_KEY", "")
    monkeypatch.setattr(mcp_server, "HUB_URL", "")
    monkeypatch.setattr(mcp_server, "_client", lambda: _TestClientAdapter(hub))

    created = hub.post(
        "/fleet/tasks",
        headers=ADMIN,
        json={
            "task_id": "T-AGY-LOCAL",
            "title": "Embedded facade fleet parity",
            "assignee": "antigravity",
            "reviewer": "zuse",
        },
    )
    assert created.status_code == 200, created.text

    board = json.loads(_unwrap(mcp_server.fleet_board)())
    assert board["ok"] is True, board
    assert any(t["task_id"] == "T-AGY-LOCAL" for t in board["data"]["tasks"])
    assert mcp_server._resolve_config() == ("https://migrated-domain.example", "anti-key")

    claim = json.loads(_unwrap(mcp_server.fleet_claim)("T-AGY-LOCAL"))
    assert claim["ok"] is True, claim
    attempt_id = claim["data"]["attempt_id"]

    deliver = json.loads(_unwrap(mcp_server.fleet_deliver)(attempt_id, "commit abc1234"))
    assert deliver["ok"] is True, deliver
    assert deliver["data"]["in_review"] is True


def test_antigravity_mcp_proxy_unconfigured_never_crashes(monkeypatch, tmp_path):
    import importlib.util
    import io

    proxy_path = ROOT / "plugins/octopus/scripts/mcp_proxy.py"
    assert proxy_path.is_file(), "missing plugins/octopus/scripts/mcp_proxy.py"
    spec = importlib.util.spec_from_file_location("octopus_mcp_proxy", proxy_path)
    proxy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(proxy)

    monkeypatch.delenv("FLEET_HUB_URL", raising=False)
    monkeypatch.delenv("FLEET_AGENT_KEY", raising=False)
    monkeypatch.delenv("FLEET_AGENT_API_KEY", raising=False)
    monkeypatch.setenv("OCTOPUS_STATE_FILE", str(tmp_path / "nonexistent.json"))

    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "hubay_connection_status", "arguments": {}}},
    ]
    stdin = io.StringIO("\n".join(json.dumps(r) for r in requests) + "\n")
    stdout = io.StringIO()
    rc = proxy.serve_stdio(stdin=stdin, stdout=stdout)
    assert rc == 0
    lines = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
    # Notification produces no response line; 3 requests -> 3 responses.
    assert [m["id"] for m in lines] == [1, 2, 3]
    assert lines[0]["result"]["protocolVersion"] == "2025-03-26"
    tool_names = [t["name"] for t in lines[1]["result"]["tools"]]
    assert "hubay_connection_status" in tool_names
    status_payload = json.loads(lines[2]["result"]["content"][0]["text"])
    assert status_payload["configured"] is False
    assert "FLEET_HUB_URL" in status_payload["setup_hint"]


def test_antigravity_mcp_proxy_forwards_and_migrates_hub_url_via_single_env(
    hub, monkeypatch, tmp_path
):
    import importlib.util
    import io

    proxy_path = ROOT / "plugins/octopus/scripts/mcp_proxy.py"
    spec = importlib.util.spec_from_file_location("octopus_mcp_proxy", proxy_path)
    proxy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(proxy)

    # State file still has old temporary tunnel URL, while FLEET_HUB_URL moved
    # to the new purchased domain -- same agent_key works without re-redeeming!
    state_file = tmp_path / "octopus-antigravity.json"
    state_file.write_text(
        json.dumps(
            {
                "hub": "https://expired-tunnel.trycloudflare.example",
                "agent_id": "antigravity",
                "agent_key": "anti-key",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("OCTOPUS_STATE_FILE", str(state_file))
    monkeypatch.delenv("FLEET_AGENT_KEY", raising=False)
    monkeypatch.delenv("FLEET_AGENT_API_KEY", raising=False)
    monkeypatch.setenv("FLEET_HUB_URL", "https://hub.future-domain.example")

    seen_urls = []

    def fake_post(url: str, headers: dict, payload: dict, timeout: float = 30.0):
        seen_urls.append(url)
        assert url.endswith("/mcp")
        resp = hub.post("/mcp", headers=headers, json=payload)
        return resp.status_code, (resp.json() if resp.content else None)

    monkeypatch.setattr(proxy, "http_post_json", fake_post)

    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "fleet_board", "arguments": {}}},
    ]
    stdin = io.StringIO("\n".join(json.dumps(r) for r in requests) + "\n")
    stdout = io.StringIO()
    assert proxy.serve_stdio(stdin=stdin, stdout=stdout) == 0
    assert all(u == "https://hub.future-domain.example/mcp" for u in seen_urls)

    # Migrate again to a second domain simply by updating FLEET_HUB_URL!
    monkeypatch.setenv("FLEET_HUB_URL", "https://hub-v2.future-domain.example/")
    seen_urls.clear()
    stdin2 = io.StringIO(
        json.dumps({"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "get_profile", "arguments": {}}})
        + "\n"
    )
    stdout2 = io.StringIO()
    assert proxy.serve_stdio(stdin=stdin2, stdout=stdout2) == 0
    assert seen_urls == ["https://hub-v2.future-domain.example/mcp"]
    profile_line = json.loads(stdout2.getvalue().strip())
    profile = json.loads(profile_line["result"]["content"][0]["text"])
    assert profile["data"]["agent_id"] == "antigravity"


def test_antigravity_workspace_plugin_and_configure_hub_modes(tmp_path):
    import shutil
    import subprocess

    plugins_json = json.loads((ROOT / ".agents/plugins.json").read_text(encoding="utf-8"))
    assert {"path": "plugins"} in plugins_json["entries"]

    mcp_cfg = json.loads((ROOT / "plugins/octopus/mcp_config.json").read_text(encoding="utf-8"))
    srv = mcp_cfg["mcpServers"]["octopus"]
    assert srv["command"] == "python3"
    assert "mcp_proxy.py" in " ".join(srv["args"])

    skill_path = ROOT / ".agents/skills/hubay-antigravity/SKILL.md"
    assert skill_path.is_file()
    skill_text = skill_path.read_text(encoding="utf-8")
    assert "name: hubay-antigravity" in skill_text
    assert "FLEET_HUB_URL" in skill_text

    # Test configure_hub.py --antigravity-mode direct & env-bridge on a temp copy
    pkg_copy = tmp_path / "octopus"
    shutil.copytree(ROOT / "plugins/octopus", pkg_copy)
    script = pkg_copy / "scripts/configure_hub.py"

    subprocess.run(
        [
            sys.executable,
            str(script),
            "--hub-url",
            "https://hub.bought-domain.example",
            "--antigravity-mode",
            "direct",
        ],
        check=True,
    )
    direct_cfg = json.loads((pkg_copy / "mcp_config.json").read_text(encoding="utf-8"))
    assert direct_cfg["mcpServers"]["octopus"] == {
        "url": "https://hub.bought-domain.example/mcp"
    }

    subprocess.run(
        [
            sys.executable,
            str(script),
            "--hub-url",
            "https://hub.bought-domain.example",
            "--antigravity-mode",
            "env-bridge",
        ],
        check=True,
    )
    bridge_cfg = json.loads((pkg_copy / "mcp_config.json").read_text(encoding="utf-8"))
    assert bridge_cfg["mcpServers"]["octopus"]["command"] == "python3"


def test_packaging_stdlib_prune_and_antigravity_docs():
    import ast
    import py_compile
    import re

    ps1 = (ROOT / "flutter-app/windows/build_hub_payload.ps1").read_text(encoding="utf-8")
    # Extract pruned stdlib top-level modules from build_hub_payload.ps1 step 5c.
    m = re.search(r"\$stdlibPrune\s*=\s*@\(\r?\n(.*?)\r?\n  \)", ps1, re.S)
    assert m, "could not locate $stdlibPrune in build_hub_payload.ps1"
    pruned = {
        tok.rstrip("/").removesuffix(".pyc")
        for tok in re.findall(r"'([^']+)'", m.group(1))
    }
    assert "lib2to3" in pruned and "antigravity" in pruned

    shipped_files = [
        ROOT / "fleet-kit/app/remote_mcp.py",
        ROOT / "fleet-kit/app/remote_mcp_part1.py",
        ROOT / "fleet-kit/app/remote_mcp_part2.py",
        ROOT / "fleet-kit/app/remote_mcp_part3.py",
        ROOT / "fleet-kit/app/remote_mcp_fleet.py",
        ROOT / "fleet-kit/mcp_server.py",
        ROOT / "plugins/octopus/scripts/mcp_proxy.py",
        ROOT / "plugins/octopus/scripts/configure_hub.py",
    ]
    for path in shipped_files:
        py_compile.compile(str(path), doraise=True)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        imported_tops = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported_tops.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                imported_tops.add(node.module.split(".")[0])
        forbidden = imported_tops & pruned
        assert not forbidden, f"{path} imports stdlib module pruned in Windows payload: {forbidden}"

    # Verify Windows payload copies fleet-kit\app recursively (picking up remote_mcp_fleet.py)
    # and Dockerfile copies app ./app, with zero requirements.lock churn.
    assert "Copy-Item -LiteralPath (Join-Path $RepoRoot 'fleet-kit\\app')" in ps1
    dockerfile = (ROOT / "fleet-kit/Dockerfile").read_text(encoding="utf-8")
    assert "COPY app ./app" in dockerfile

    # Verify docs/gemini-antigravity-connect.md documents cross-session persistence & URL migration.
    doc = (ROOT / "docs/gemini-antigravity-connect.md").read_text(encoding="utf-8")
    assert "FLEET_HUB_URL" in doc
    assert "FLEET_AGENT_KEY" in doc
    assert "plugins/octopus/mcp_config.json" in doc
    assert "搬家" in doc




def _load_proxy():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "octopus_mcp_proxy_b1", ROOT / "plugins/octopus/scripts/mcp_proxy.py"
    )
    proxy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(proxy)
    return proxy


@pytest.mark.parametrize(
    "first,second,env,expected",
    [
        # Empty first file must not truncate fallback to the second.
        ({}, {"hub": "https://h2.example", "agent_key": "k2"}, {},
         ("https://h2.example", "k2")),
        # Half-field first file: second fills only the missing field.
        ({"hub": "https://h1.example"}, {"hub": "https://h2.example", "agent_key": "k2"}, {},
         ("https://h1.example", "k2")),
        ({"agent_key": "k1"}, {"hub": "https://h2.example", "agent_key": "k2"}, {},
         ("https://h2.example", "k1")),
        # Env hub set, key only in second file.
        ({}, {"hub": "https://h2.example", "agent_key": "k2"},
         {"FLEET_HUB_URL": "https://env.example"},
         ("https://env.example", "k2")),
        # Env key set, hub only in second file.
        ({"agent_key": "k1"}, {"hub": "https://h2.example"},
         {"FLEET_AGENT_KEY": "env-key"},
         ("https://h2.example", "env-key")),
        # Complete first file wins; second never overrides.
        ({"hub": "https://h1.example", "agent_key": "k1"},
         {"hub": "https://h2.example", "agent_key": "k2"}, {},
         ("https://h1.example", "k1")),
        # Non-dict first file is skipped, second still read.
        (["not-a-dict"], {"hub": "https://h2.example", "agent_key": "k2"}, {},
         ("https://h2.example", "k2")),
    ],
)
def test_state_fallback_merges_past_empty_or_half_first_file(
    tmp_path, monkeypatch, first, second, env, expected
):
    first_file = tmp_path / "first.json"
    second_file = tmp_path / "second.json"
    first_file.write_text(json.dumps(first), encoding="utf-8")
    second_file.write_text(json.dumps(second), encoding="utf-8")
    for var in ("FLEET_HUB_URL", "FLEET_AGENT_KEY", "FLEET_AGENT_API_KEY",
                "OCTOPUS_STATE_FILE"):
        monkeypatch.delenv(var, raising=False)
    for var, value in env.items():
        monkeypatch.setenv(var, value)

    proxy = _load_proxy()
    monkeypatch.setattr(
        proxy, "DEFAULT_STATES", (str(first_file), str(second_file))
    )
    assert proxy.resolve_target() == expected

    monkeypatch.setattr(mcp_server, "HUB_URL", "")
    monkeypatch.setattr(mcp_server, "AGENT_KEY", "")
    monkeypatch.setattr(
        mcp_server,
        "_DEFAULT_STATE_CANDIDATES",
        (str(first_file), str(second_file)),
    )
    assert mcp_server._resolve_config() == expected


def test_state_fallback_skips_corrupt_first_file(tmp_path, monkeypatch):
    first_file = tmp_path / "first.json"
    second_file = tmp_path / "second.json"
    first_file.write_text("{not json", encoding="utf-8")
    second_file.write_text(
        json.dumps({"hub": "https://h2.example", "agent_key": "k2"}),
        encoding="utf-8",
    )
    for var in ("FLEET_HUB_URL", "FLEET_AGENT_KEY", "FLEET_AGENT_API_KEY",
                "OCTOPUS_STATE_FILE"):
        monkeypatch.delenv(var, raising=False)
    proxy = _load_proxy()
    monkeypatch.setattr(
        proxy, "DEFAULT_STATES", (str(first_file), str(second_file))
    )
    assert proxy.resolve_target() == ("https://h2.example", "k2")


def test_remote_mcp_list_tasks_open_not_crowded_out_by_completed(hub):
    # Older open task, then newer completed tasks filling the limit page:
    # status=open must still return the open task (filter before limit).
    mine = hub.post(
        "/tasks",
        headers=ADMIN,
        json={"agent_id": "antigravity", "title": "Older open inbox task"},
    )
    assert mine.status_code == 200, mine.text
    open_id = mine.json()["task_id"]
    with storage.connect() as conn:
        conn.execute(
            "UPDATE tasks SET created_at = '2027-01-01T00:00:00+00:00' "
            "WHERE task_id = ?",
            (open_id,),
        )
        conn.commit()
    for i in range(5):
        done = hub.post(
            "/tasks",
            headers=ADMIN,
            json={"agent_id": "antigravity", "title": f"Newer done {i}"},
        )
        assert done.status_code == 200, done.text
        with storage.connect() as conn:
            conn.execute(
                "UPDATE tasks SET status = 'completed', "
                "created_at = ? WHERE task_id = ?",
                (f"2027-01-01T01:0{i}:00+00:00", done.json()["task_id"]),
            )
            conn.commit()

    is_err, listed = _mcp_call(
        hub, "list_tasks", {"status": "open", "limit": 2}, key="anti-key"
    )
    assert is_err is False, listed
    ids = [t["task_id"] for t in listed["data"]["tasks"]]
    assert open_id in ids
    assert all(
        t["status"] in ("submitted", "working")
        for t in listed["data"]["tasks"]
    )

    # Exact-status filter also applies before limit.
    is_err, listed = _mcp_call(
        hub, "list_tasks", {"status": "completed", "limit": 2}, key="anti-key"
    )
    assert is_err is False, listed
    assert listed["data"]["count"] == 2
    assert all(
        t["status"] == "completed" for t in listed["data"]["tasks"]
    )
