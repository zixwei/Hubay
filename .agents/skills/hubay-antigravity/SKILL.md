---
name: hubay-antigravity
description: Persistent cross-session Hubay connection and task handoff/delivery workflow for Antigravity (remote cloud VMs and local desktop). Use whenever picking up tasks handed off on Hubay (e.g. from Zuse), checking the Fleet board or inbox, delivering PRs/commits for review, or migrating FLEET_HUB_URL to a new tunnel or domain.
---

# Hubay Persistent Connection & Handoff Workflow (Antigravity)

Antigravity connects to Hubay across **all** conversations (including isolated
per-conversation remote Linux VMs) using a single persistent environment
identity, with two complementary channels that share the same source of truth:

- `FLEET_HUB_URL`: Current Hub origin (e.g. tunnel HTTPS URL or custom domain,
  no trailing `/mcp`).
- `FLEET_AGENT_ID`: Registered Active agent id (e.g. `antigravity`).
- `FLEET_AGENT_KEY`: Agent credential minted once via `redeem` (never a tenant
  admin key; never printed or committed).

## 1. Verify Presence Safely (Never Print Keys)

Check whether credentials are present without printing values:

```bash
test -n "${FLEET_HUB_URL:-}" && test -n "${FLEET_AGENT_KEY:-${FLEET_AGENT_API_KEY:-}}" && echo configured || echo missing
```

- If `configured`: both **Channel 1** (`agent_connect.py`) and **Channel 2**
  (the workspace `octopus` MCP server via `plugins/octopus/mcp_config.json`)
  are ready immediately in every new session.
- If `missing` and `~/.octopus-antigravity.json` does not exist: ask the user to
  save `FLEET_HUB_URL`, `FLEET_AGENT_ID`, and `FLEET_AGENT_KEY` in
  **Settings > Environment** (using a `<credential-card kind="raw_secret">` for
  `FLEET_AGENT_KEY` — never ask them to paste raw keys in chat), or redeem a
  one-time connect string once to mint the agent key.

## 2. Channel 2 — Native MCP Tools (`octopus`)

When the workspace `octopus` MCP server is loaded, call tools directly:

- `heartbeat`: Report online and check `pending_count`.
- `fleet_board`: Inspect nine-state P0 Fleet cards (look for cards assigned or
  handed off `pending_handoff` to `antigravity`, e.g. from `zuse`).
- `list_tasks`: Read open inbox tasks and inline messages
  (`status="open"`, `include_messages=true`).
- `fleet_claim`: Claim the task card (`task_id`, `lease_minutes=60`) -> returns
  `attempt_id` (`<task_id>#<n>`).
- `fleet_deliver`: After tests pass and branch/PR is pushed, deliver
  (`attempt_id`, `output_ref="PR #<num> (<commit>)"`) so the card enters
  `in_review` for Zuse's verification and acceptance (`fleet_review`).
- `reply` / `group_send` / `group_read`: Sync progress on tasks or group chats.

## 3. Channel 1 — Stdlib CLI (`fleet-kit/scripts/agent_connect.py`)

Works immediately in any session where `FLEET_HUB_URL`, `FLEET_AGENT_ID`, and
`FLEET_AGENT_KEY` are set (or with `--state ~/.octopus-antigravity.json`):

```bash
python3 fleet-kit/scripts/agent_connect.py heartbeat
python3 fleet-kit/scripts/agent_connect.py board
python3 fleet-kit/scripts/agent_connect.py inbox
python3 fleet-kit/scripts/agent_connect.py claim <task_id> --lease-minutes 60
python3 fleet-kit/scripts/agent_connect.py deliver <attempt_id> "PR #<number>"
python3 fleet-kit/scripts/agent_connect.py reply <hub_task_id> "已完成并提交 PR #<number>，请 zuse 复核验收"
```

## 4. Effortless Hub Domain Migration ("搬家")

Because `agent_key` is stored on the Hub as a domain-independent SHA-256 hash
and both `agent_connect.py` and `plugins/octopus/scripts/mcp_proxy.py` resolve
`FLEET_HUB_URL` ahead of any cached state file:

1. **Moving between temporary tunnels or onto a newly purchased domain**: update
   **only** `FLEET_HUB_URL` in **Settings > Environment**. Do **not** regenerate
   connect codes or rotate `FLEET_AGENT_KEY`.
2. **Optional switch to direct HTTPS MCP after buying a permanent domain**:
   run `python3 plugins/octopus/scripts/configure_hub.py --hub-url https://hub.yourdomain.com --antigravity-mode direct`
   (or add `https://hub.yourdomain.com/mcp` in **Plugins > Add MCP server > `+ Custom`**).
