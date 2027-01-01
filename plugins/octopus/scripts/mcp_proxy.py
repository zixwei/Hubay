#!/usr/bin/env python3
"""Stdlib-only stdio-to-Streamable-HTTP bridge for Octopus Remote MCP (/mcp).

Why this exists:
- Antigravity remote conversations run each session in a fresh VM, while static
  mcp_config.json URLs cannot expand environment variables at runtime.
- Before a permanent domain is purchased (or when migrating from a temporary
  tunnel URL to a bought domain), hardcoding the Hub URL in git-tracked files
  forces multi-file edits and OAuth re-consent on every move.

Resolution order on EVERY JSON-RPC request:
1. Environment variables: FLEET_HUB_URL and FLEET_AGENT_KEY (or FLEET_AGENT_API_KEY)
2. Local state file fallback: OCTOPUS_STATE_FILE, ~/.octopus-antigravity.json,
   or ~/.octopus-agent.json (fills only missing hub or key)

Because FLEET_HUB_URL wins over any saved state['hub'], migrating the Hub to a
new tunnel or permanent domain requires changing ONLY FLEET_HUB_URL in one
place -- the existing agent key keeps working with zero re-redeem.
"""
from __future__ import annotations

import gzip
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import TextIO

PROTOCOL_VERSION = "2025-03-26"
SUPPORTED_VERSIONS = {"2024-11-05", "2025-03-26", "2025-06-18"}
SERVER_INFO = {"name": "octopus-antigravity-bridge", "version": "1.0.0"}
DEFAULT_STATES = ("~/.octopus-antigravity.json", "~/.octopus-agent.json")

UNCONFIGURED_TOOL = {
    "name": "hubay_connection_status",
    "description": (
        "Check Hubay connection status when FLEET_HUB_URL or FLEET_AGENT_KEY "
        "is not configured yet in this Antigravity environment."
    ),
    "inputSchema": {"type": "object", "properties": {}},
}


def resolve_target() -> tuple[str, str]:
    """Return (hub_url, agent_key); empty strings mean unconfigured."""
    hub = os.environ.get("FLEET_HUB_URL", "").strip().rstrip("/")
    key = (
        os.environ.get("FLEET_AGENT_KEY", "").strip()
        or os.environ.get("FLEET_AGENT_API_KEY", "").strip()
    )
    if hub and key:
        return hub, key
    explicit = os.environ.get("OCTOPUS_STATE_FILE", "").strip()
    candidates = (
        (explicit,)
        if explicit
        else tuple(os.path.expanduser(p) for p in DEFAULT_STATES)
    )
    for path in candidates:
        if path and os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as fh:
                    data = json.load(fh)
                if isinstance(data, dict):
                    hub = hub or str(data.get("hub") or "").strip().rstrip("/")
                    key = key or str(data.get("agent_key") or "").strip()
                    if hub and key:
                        break
            except (OSError, ValueError):
                continue
    return hub, key


def _is_loopback(url: str) -> bool:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return host in ("", "localhost", "127.0.0.1", "::1")


def http_post_json(
    url: str, headers: dict[str, str], payload: dict, timeout: float = 30.0
) -> tuple[int, dict | None]:
    raw_body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    opener = (
        urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if _is_loopback(url)
        else urllib.request.build_opener()
    )
    req = urllib.request.Request(url, data=raw_body, method="POST", headers=headers)
    try:
        with opener.open(req, timeout=timeout) as resp:
            body = resp.read()
            if (getattr(resp, "headers", None) or {}).get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
            text = body.decode("utf-8") if body else ""
            return resp.status, (json.loads(text) if text.strip() else None)
    except urllib.error.HTTPError as exc:
        try:
            err_raw = exc.read().decode("utf-8", errors="replace")
            parsed = json.loads(err_raw) if err_raw.strip() else {"detail": f"HTTP {exc.code}"}
        except (OSError, ValueError):
            parsed = {"detail": f"HTTP {exc.code}"}
        return exc.code, parsed
    except (urllib.error.URLError, OSError, TimeoutError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        return 0, {"detail": str(reason)}


def _unconfigured_status_payload(hub: str, has_key: bool) -> dict:
    return {
        "ok": False,
        "configured": False,
        "hub_url": hub or None,
        "has_agent_key": has_key,
        "setup_hint": (
            "Set FLEET_HUB_URL, FLEET_AGENT_ID, and FLEET_AGENT_KEY in Antigravity "
            "Settings > Environment for cross-session persistence (or run "
            "agent_connect.py redeem '<connect-string>' --state ~/.octopus-antigravity.json)."
        ),
    }


def _local_fallback_rpc(msg: dict, hub: str, has_key: bool) -> dict | None:
    if "id" not in msg:
        return None
    req_id = msg.get("id")
    method = msg.get("method")
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "initialize":
        req_ver = params.get("protocolVersion")
        ver = req_ver if isinstance(req_ver, str) and req_ver in SUPPORTED_VERSIONS else PROTOCOL_VERSION
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": ver,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
                "instructions": (
                    "Octopus Hubay MCP bridge is installed but FLEET_HUB_URL / "
                    "FLEET_AGENT_KEY are not set yet. Call hubay_connection_status "
                    "for one-time setup instructions."
                ),
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": [UNCONFIGURED_TOOL]}}
    if method == "tools/call":
        info = _unconfigured_status_payload(hub, has_key)
        is_status_tool = params.get("name") == "hubay_connection_status"
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(info, ensure_ascii=False)}],
                "structuredContent": info,
                "isError": not is_status_tool,
            },
        }
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def handle_message(msg: dict) -> dict | None:
    hub, key = resolve_target()
    is_notification = "id" not in msg
    if not (hub and key):
        return _local_fallback_rpc(msg, hub, bool(key))

    endpoint = f"{hub}/mcp"
    headers = {
        "Authorization": f"Bearer {key}",
        "X-API-Key": key,
        "Content-Type": "application/json",
        "Accept-Encoding": "gzip",
        "serveo-skip-browser-warning": "true",
    }
    status, data = http_post_json(endpoint, headers, msg)
    if is_notification:
        return None
    req_id = msg.get("id")
    if status == 200 and isinstance(data, dict) and data.get("jsonrpc") == "2.0":
        return data
    detail = (
        data.get("detail")
        if isinstance(data, dict) and "detail" in data
        else f"HTTP {status}"
    )
    method = msg.get("method")
    if method in ("initialize", "ping") and status == 0:
        return _local_fallback_rpc(msg, hub, True)
    if method == "tools/list" and status == 0:
        return _local_fallback_rpc(msg, hub, True)
    if method == "tools/call":
        err_payload = {
            "ok": False,
            "error": (
                f"Cannot reach Hubay Remote MCP at {endpoint} ({detail}). "
                "If the Hub tunnel or domain moved, update FLEET_HUB_URL."
            ),
        }
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(err_payload, ensure_ascii=False)}],
                "structuredContent": err_payload,
                "isError": True,
            },
        }
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32000, "message": f"Hubay Remote MCP error at {endpoint}: {detail}"},
    }


def _iter_jsonrpc_messages(stdin: TextIO):
    """Read newline-delimited JSON-RPC (standard MCP stdio) or Content-Length frames."""
    while True:
        line = stdin.readline()
        if not line:
            return
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith("content-length:"):
            length = int(stripped.split(":", 1)[1].strip())
            while True:
                hdr = stdin.readline()
                if not hdr or not hdr.strip():
                    break
            body = stdin.read(length)
            if not body:
                return
            yield json.loads(body), True
        else:
            yield json.loads(stripped), False


def serve_stdio(stdin: TextIO | None = None, stdout: TextIO | None = None) -> int:
    in_stream = stdin if stdin is not None else sys.stdin
    out_stream = stdout if stdout is not None else sys.stdout
    for msg, framed in _iter_jsonrpc_messages(in_stream):
        if not isinstance(msg, dict):
            continue
        reply = handle_message(msg)
        if reply is None:
            continue
        encoded = json.dumps(reply, ensure_ascii=False)
        if framed:
            raw_len = len(encoded.encode("utf-8"))
            out_stream.write(f"Content-Length: {raw_len}\r\n\r\n{encoded}")
        else:
            out_stream.write(encoded + "\n")
        out_stream.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(serve_stdio())
