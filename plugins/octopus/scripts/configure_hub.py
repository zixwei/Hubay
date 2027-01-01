#!/usr/bin/env python3
"""Point the self-hosted Octopus plugin at one Hub origin.

Only public URLs are written. Credentials and OAuth tokens are never read or
stored by this script.

For Antigravity:
- Default (env-bridge): plugins/octopus/mcp_config.json uses scripts/mcp_proxy.py
  so FLEET_HUB_URL is the single source of truth (ideal while using temporary
  tunnels or before moving to a permanent domain).
- Direct HTTPS (--antigravity-mode direct): points mcp_config.json straight at
  https://<hub>/mcp once a permanent HTTPS domain is in place.
"""
import argparse
import json
from pathlib import Path
from urllib.parse import urlparse

ANTIGRAVITY_ENV_BRIDGE_CONFIG = {
    "mcpServers": {
        "octopus": {
            "command": "python3",
            "args": [
                "-c",
                (
                    "import os, pathlib, runpy; "
                    "root = os.environ.get('PLUGIN_ROOT') or str(pathlib.Path('plugins/octopus').resolve()); "
                    "runpy.run_path(os.path.join(root, 'scripts', 'mcp_proxy.py'), run_name='__main__')"
                ),
            ],
        }
    }
}


def validate_hub_url(raw: str) -> str:
    value = raw.strip().rstrip("/")
    parsed = urlparse(value)
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise SystemExit("Hub URL must not contain credentials, query, or fragment")
    if parsed.path not in ("", "/"):
        raise SystemExit("Hub URL must be an origin with no path")
    loopback = (parsed.hostname or "").lower() in {"localhost", "127.0.0.1", "::1"}
    if parsed.scheme == "https" and parsed.hostname:
        return value
    if parsed.scheme == "http" and loopback:
        return value
    raise SystemExit("Hub URL must be HTTPS, or HTTP on loopback for local Codex")


def update_file(path: Path, hub_url: str) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    server = data["mcpServers"]["octopus"]
    server["url"] = f"{hub_url}/mcp"
    auth = server["extensions"]["com.openai"]["auth"]
    auth["authorizationUrl"] = f"{hub_url}/oauth/authorize"
    auth["tokenUrl"] = f"{hub_url}/oauth/token"
    auth["registrationUrl"] = f"{hub_url}/oauth/register"
    auth["resource"] = f"{hub_url}/mcp"
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def update_antigravity_config(path: Path, hub_url: str, mode: str) -> None:
    if mode == "keep":
        return
    if mode == "direct":
        data = {"mcpServers": {"octopus": {"url": f"{hub_url}/mcp"}}}
    else:
        data = ANTIGRAVITY_ENV_BRIDGE_CONFIG
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--hub-url", required=True, help="Hub origin, e.g. https://hub.example")
    parser.add_argument(
        "--antigravity-mode",
        choices=("keep", "env-bridge", "direct"),
        default="keep",
        help="Optional mode for Antigravity mcp_config.json (env-bridge or direct HTTPS)",
    )
    args = parser.parse_args()
    hub_url = validate_hub_url(args.hub_url)
    root = Path(__file__).resolve().parents[1]
    update_file(root / "mcp.json", hub_url)
    update_file(root / ".mcp.json", hub_url)
    update_antigravity_config(root / "mcp_config.json", hub_url, args.antigravity_mode)
    print(f"Octopus plugin MCP URL set to {hub_url}/mcp")


if __name__ == "__main__":
    main()
