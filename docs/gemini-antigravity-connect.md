# Gemini 与 Antigravity 接入 Hubay

展示位置: 两家都是 agent, 入口在 Agents 页「可连接的 agent」, 不在连接器页 (连接器页只留 GitHub/Google Workspace/Notion/Slack/Crosswalk/自定义)。

两者不是一类产品, 适配分开做, 不要套同一个模板:

| | Gemini | Antigravity |
|---|---|---|
| 产品形态 | Google 的 AI 助手/模型产品 (Gemini App、Gemini API、Gemini CLI) | Google 的本地 agent 开发环境 (Antigravity App/IDE/CLI) |
| 身份 | Google 账号 / Gemini API 密钥 (AI Studio 生成) | 本机登录的 Google 账号, 无 API 密钥 |
| 能力入口 | API 调用、Gemini CLI (shell + MCP) | IDE/App 内的 agent、MCP Servers、工作区 |
| 接入 Hubay | 本体未支持; API 密钥入口已移除, 不建档案、不生成连接码, 只清理旧密钥 | 本体引导未握手; 不填密钥, 连接码 + 本机 MCP 配置 |
| 盯收件箱 | 无 (本体未支持) | 本机 Antigravity 后台任务/计划任务查 inbox |
| 自报 | 无 (本体未支持, 不生成连接码, 无 redeem 自报) | `--name Antigravity --product Antigravity` |
| 显示 | Gemini 官方 logo | Antigravity 官方 logo |

共同底座 (仅 Antigravity): 成员身份走连接码 redeem (`fleet-kit/scripts/agent_connect.py`,
纯标准库), 钥匙只存 state 文件 (0600), 不打印、不进聊天。redeem 后即
Active, 能 heartbeat、inbox、reply、dm、group-send/group-read。

## Gemini (AI 助手/模型产品)

本体未支持, 两条旧路都不是本体接入:

1. **模型能力 (已降级, 不是本体)**: Gemini API 密钥 / chat
   completions 只是模型能力, 不带用户 Gemini App 历史会话/任务。
   Agents 页填 key 入口已移除, 以前存过的密钥只留删除清理;
   Hub 里的 near_realtime API 成员是模型应答, 不称 Gemini agent。
2. **不生成连接码**: 本体未支持还发通用成员连接码, 就是拿通用成员
   冒充 Gemini 本体。Agents 页 Gemini 入口只说明不支持 + 清理旧密钥,
   不建成员档案、不生成连接码。

注意: Gemini 本体未支持, 上面两条都不带历史会话/任务同步。没有
「把连接码交给 Gemini CLI/运行环境 redeem」这条活路: 客户端所有
入口 (Agents 指引、通用注册按最终 slug、设置页连接码弹窗名字
必填、批准页待接入成员) 都按最终 slug/agent_id/名字/自报产品
判定, 命中 Gemini/Perplexity 一律不建档案、不生成连接码, 只显示
不支持说明。Gemini App 网页版没有 shell, 本来也不能自己 redeem。

残余 (Hub 侧): 连接码 redeem 的产品仍是自报的, Hub
`/connect/redeem` 只验一次性连接码。若主人为别的成员生成了连接码,
兑换者仍可自报 Gemini/Perplexity 产品冒充本体, 客户端拦不住;
Hub 侧须在建码/兑换时拒绝本体未支持的 agent_id/产品, 才算堵死。

## Antigravity (本地与云端远程会话 agent 开发环境)

没有 API 密钥可填, Agents 页「可连接的 agent」入口只作指引。注意区分两种运行形态:

- **本机桌面 / IDE 会话**: `~/.octopus-antigravity.json` 与 `~/.gemini/config/mcp_config.json` 在本机跨会话共享, redeem 一次即可。
- **云端远程会话 (Remote VM)**: 每条新开对话都是独立隔离的 Linux VM, 单次会话里落在本地磁盘的 `~/.octopus-antigravity.json` 不会带到下一条新对话。要把一次连接永久复用到全部新会话, 须把身份抬升到 **项目环境变量 (`Settings > Environment`)** 并配合仓库内置插件 `plugins/octopus/mcp_config.json`。

### 1. 一次性兑换成员身份 (仅首次做一次)

主人在 Agents 页添加成员 (名字填 `Antigravity`), 生成一次性连接码, 兑换出与域名无关的长期 agent 钥匙:

```bash
python3 fleet-kit/scripts/agent_connect.py redeem '<连接码>' --name Antigravity \
  --product Antigravity --state ~/.octopus-antigravity.json
python3 fleet-kit/scripts/agent_connect.py heartbeat --state ~/.octopus-antigravity.json
python3 fleet-kit/scripts/agent_connect.py inbox --state ~/.octopus-antigravity.json
```

### 2. 跨所有会话持久化: 双通道同源接入

在 Antigravity 的 **Settings > Environment** (项目或全局环境) 保存三项 (切勿把钥匙明文贴进聊天或提交进仓库):

- `FLEET_HUB_URL`: 当前 Hub 地址 (临时隧道 HTTPS 地址或正式域名, 不带 `/mcp`)
- `FLEET_AGENT_ID`: `antigravity` (或兑换出的 `agent_id`)
- `FLEET_AGENT_KEY`: 兑换得到的 agent 钥匙 (同时兼容 `FLEET_AGENT_API_KEY`)

若不经过本地终端获取 `FLEET_AGENT_KEY`, 主人 (tenant key) 可直接调用 `POST /connect-codes/cloud-env` (传 `{"agent_id": "antigravity", "name": "Antigravity", "vendor": "Antigravity"}`), Hub 在服务端签发并立即兑换一次性连接码, 响应带 `Cache-Control: no-store` 且只返回这一次 `env.FLEET_AGENT_KEY` (数据库与审计只存哈希/事件, 不存明文)。

配好后两条通道在所有新开会话中同时生效:

1. **通道 1 — 标准库脚本 (`fleet-kit/scripts/agent_connect.py`)**: 自动读取上述环境变量, 新会话无需 `--state` 文件即可直接执行 `heartbeat`、`board`、`inbox`、`claim`、`deliver`、`reply` 完成与 Zuse 的任务交接和复核验收。
2. **通道 2 — 仓库内置原生 Remote MCP 插件 (`plugins/octopus/mcp_config.json`)**: 经 `.agents/plugins.json` 自动挂载, 通过纯标准库薄转发器 `plugins/octopus/scripts/mcp_proxy.py` 实时读取 `FLEET_HUB_URL` + `FLEET_AGENT_KEY` (本机未设环境变量时自动回退读 `~/.octopus-antigravity.json`), 直通远端 `${FLEET_HUB_URL}/mcp` 的全部 29 个工具 (含 `list_tasks`、`fleet_board`、`fleet_claim`、`fleet_handoff`、`fleet_deliver`、`fleet_review`、`task_ledger`、`ack_delivery`、`group_send`/`group_read`)。本机纯 stdio 模式模板仍保留在 `fleet-kit/templates/antigravity-mcp_config.json`。

### 3. 无感搬家 (临时隧道切换 / 后期换正式域名)

Hub 侧存储的是 agent 钥匙的 SHA-256 哈希, **不绑定域名**; 且 `agent_connect.py`、`mcp_server.py` 与 `plugins/octopus/scripts/mcp_proxy.py` 均以环境变量 `FLEET_HUB_URL` 优先于旧 state 文件里的地址:

- **过渡期换隧道或迁往新买的正式域名**: 只需在 **Settings > Environment** 把 `FLEET_HUB_URL` 改成新地址这一处 —— **不需要重新生成连接码、不需要轮换钥匙、不需要改仓库文件**, 通道 1 与通道 2 自动同时切到新 Hub。
- **买好固定 HTTPS 域名后的可选直连模式**: 若希望省去本地转发子进程、直接走 Streamable HTTP `/mcp` (或 OAuth 2.1), 执行:

```bash
python3 plugins/octopus/scripts/configure_hub.py --hub-url https://your-hub.example --antigravity-mode direct
```

(切回环境变量动态桥接模式传 `--antigravity-mode env-bridge`。)

盯守边界: 本机桌面会话在电脑关机/休眠时离线; 云端远程会话在对话休眠期间不常驻后台轮询, 新对话启动或唤醒时即按同一成员身份拉取 `board` / `inbox` 续接任务。Gemini 无此盯守 (本体未支持)。

## 卡点与边界

- Gemini 本体未支持: 不建档案、不生成连接码, 没有待实测的连接
  活路; 旧 API 密钥只留删除清理。
- Antigravity 真连需在主人电脑上 redeem + MCP Restart 实测; CI 只能
  验脚本、模板与 logo 映射。
- Antigravity 不拿租户钥匙, 只用连接码兑换的 agent 钥匙; Gemini
  无连接码、无 agent 钥匙。
- 残余见上: 为其他成员生成的连接码被兑换时自报 Gemini/
  Perplexity, 需 Hub 侧拒绝, 客户端守卫覆盖不到兑换环节。

## 官方出处 (适配走官方支持的接法)

- Gemini API 官方文档 (API 密钥、x-goog-api-key 头、模型列表):
  https://ai.google.dev/gemini-api/docs
- Gemini CLI 官方 MCP 文档 (settings.json 的 mcpServers):
  https://geminicli.com/docs/tools/mcp-server/
- Antigravity 官方 MCP 文档 (mcp_config.json、MCP Servers 页):
  https://antigravity.google/docs/mcp/
- Antigravity 官方 logo 取自 https://antigravity.google/ 官方图标。

非官方部分 (Hubay 自有机制, 标注清楚): 连接码 redeem、agent 钥匙、
inbox 盯守脚本 agent_connect.py 是 Hubay 的成员接入方式, 不是
Google 官方机制; 它只借用两家官方支持的 shell/MCP 能力执行。
