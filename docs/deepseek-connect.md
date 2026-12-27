# DeepSeek 接入判定与 dsh 本体引导

核实日期: 2026-12-27 ET。判定口径: 最高指令 (2026-12-16) ——
适配 agent 本体 (带用户历史会话/任务, 身份/会话恢复/任务同步/
权限审计), 不是 API 模型连接器聊天窗口; 无握手 = 不称已适配。

## 三面判定

| 面 | 官方通道 | 判定 |
|---|---|---|
| chat.deepseek.com / 手机 App | 无自定义 MCP connector 入口 (2026-12 核) | 本体未接: 工具接不进去, 历史会话带不进来 |
| DeepSeek API (api.deepseek.com) | OpenAI 兼容 chat completions + tool calls | 模型能力, 非本体; API 密钥不填进 Octopus |
| DeepSeek Harness (dsh) | 官方开源本地 agent (developer preview); `@deepseek-ai/dsh-mcp-client` 支持 stdio / streamable-http, 只桥接 tools | 本体引导未握手 (body-guide-unverified) |

官方出处:
- dsh 仓库与定位: https://github.com/deepseek-ai/deepseek-harness
  (README: open-source agent harness, developer preview,
  compatibility-breaking changes; `npx @deepseek-ai/dsh web`)
- MCP client 插件: 同仓库 `packages/mcp/mcp-client/README.md`
- logo: https://github.com/deepseek-ai/DeepSeek-LLM/blob/main/images/logo.svg
  鲸鱼图标部分渲染为 `flutter-app/assets/vendor/logo-deepseek.png`

## dsh 本体连接引导 (未握手)

1. Agents 页点 DeepSeek 入口, 「添加成员」生成连接码。
2. 把连接码交给本机 dsh 会话本体 redeem, 自报 DeepSeek 产品,
   连上即 Active, 盯收件箱回复 (heartbeat/inbox/reply 同模板)。
3. dsh 配置加 MCP 入口 (streamable-http 指向 Hub `/mcp`),
   形态示意 (以 dsh 当版插件 README 为准, preview 期配置会变):

   ```yaml
   - id: mcp-octopus
     name: '@deepseek-ai/dsh-mcp-client'
     config:
       serverName: octopus
       transport: streamable-http
       url: <Hub 公开 HTTPS 地址>/mcp
   ```

4. dsh 在会话中调用 Octopus 工具; 工具名形如
   `mcp__octopus__<tool>`。

## 边界 (如实标注)

- 连接码 redeem 的产品是自报的, Hub 无握手验证 redeem 者真是
  dsh 会话, 不绑定 chat.deepseek.com 账号身份。
- DeepSeek 历史会话/任务未同步, 会话恢复与权限审计未接。
- dsh 跑在用户电脑上: 关机/休眠离线, Hub 不能主动唤醒它;
  streamable-http 需本机能到达 Hub (网络/TLS)。
- MCP 只桥接 tools, resources/prompts 无消费者, 不宣传这两路。
- dsh 是 developer preview: 升级可能弄坏本引导, 升级后重走
  连接流程; 本页按 2026-12-27 核实, 厂商菜单变化需复查。
- 真账号实测 UNKNOWN; 补齐握手/历史同步/真机验证前,
  不称已适配本体。
