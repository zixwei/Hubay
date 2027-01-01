# Octopus plugin for ChatGPT, Codex, and Antigravity

This is a local/self-hosted plugin package. It is not published to an external
plugin directory by this repository change.

Layout:

- `plugin.json` and `mcp.json`: portable Agent Plugins package (ChatGPT/Codex).
- `.codex-plugin/plugin.json` and `.mcp.json`: Codex compatibility layout.
- `mcp_config.json` and `scripts/mcp_proxy.py`: Antigravity workspace plugin MCP
  configuration (registered via `.agents/plugins.json`). By default it runs a
  zero-dependency stdlib bridge that reads `FLEET_HUB_URL` and `FLEET_AGENT_KEY`
  from the environment (falling back to `~/.octopus-antigravity.json`), so
  migrating Hub tunnels or domains requires updating only `FLEET_HUB_URL`.
- `skills/octopus-fleet/SKILL.md`: session workflow.
- `skills/octopus-setup/SKILL.md`: onboarding workflow.
- `scripts/configure_hub.py`: replaces the placeholder Hub origin in MCP
  configuration (`--antigravity-mode direct` switches `mcp_config.json` to
  direct HTTPS `/mcp` once a permanent domain is purchased; `--antigravity-mode env-bridge`
  restores the dynamic `FLEET_HUB_URL` bridge). It writes public URLs only,
  never credentials.

Before installing for ChatGPT/Codex (or switching Antigravity to direct HTTPS),
set the Hub origin:

```bash
python3 scripts/configure_hub.py --hub-url https://your-hub.example
```

The Hub must set `AI_FLEET_HUB_PUBLIC_URL` to the same origin for OAuth 2.1
(authorization code + PKCE with Dynamic Client Registration). See
`docs/chatgpt-codex-connect.md` and `docs/gemini-antigravity-connect.md` in the
repository root for full setup and migration details.
