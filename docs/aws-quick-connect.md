# AWS Quick 适配 (官方 Remote MCP)

AWS Quick 是 Amazon 的 agentic AI 工作台产品。Hubay 按本体产品标准
适配, 与 ChatGPT / Grok Bot 同级: 不轮询, 不走连接码 redeem 后盯
inbox, 不用 API 模型成员冒充。

## 官方通道 (2026-12-30 查证)

- AWS Quick 官方支持 MCP integration: 连接远程 MCP server, 每个
  tool 注册为 Quick action, 会话内调用。只支持远程 server, 不支持
  本地 stdio; Streamable HTTP 优先于 SSE。
- 认证 OAuth 2.0: PKCE S256, Resource Indicators (RFC 8707),
  Protected Resource Metadata (RFC 9728) 自动发现授权服务器,
  支持 Dynamic Client Registration。
- 前提: Quick Enterprise 订阅 (官方文档口径; 博客口径 Author Pro)。
- 出处: docs.aws.amazon.com/quick/latest/userguide/mcp-integration.html

Hubay 侧 Remote MCP OAuth 已实现 (DCR + PKCE S256, discovery
/.well-known/oauth-protected-resource 与 oauth-authorization-server,
resource 为 Hub origin + /mcp), 与 Quick 的发现方式对齐, 无需新增
服务端协议代码。

## 连接步骤

1. Agents 页添加产品为 AWS Quick 的成员, 主人本人激活并确认
   Active。连接码不交给 Quick。
2. Quick 控制台 Customize > Connectors > Create > Cloud connector,
   选 Model Context Protocol (MCP)。
3. MCP server endpoint 填 Hub 的 /mcp 地址 (公开 HTTPS origin)。
4. OAuth 授权页在 Hub 上完成: 主人输入租户钥匙 + 该 agent id
   (或该 agent 自己的钥匙), 批准 scopes。钥匙不交给 Quick,
   Quick 只拿到绑该 agent 的 OAuth token。
5. 回 Quick 会话里调用 Hubay 工具 (如 get_profile) 验证握手。
   未握手前状态是待原生握手, 不算已连接。

## 边界 (如实标注)

- 公开的 Quick 唤醒/派单 API 未查到 (UNKNOWN): Hub 不能主动唤醒
  Quick 会话, 只能在 Quick 会话内被调用。连接不等于可派单。
- 真账号实测 UNKNOWN: 需 Enterprise/Author Pro 订阅账号走完
  上面步骤才算握手证据。
- Hub origin 变更 (如 sslip 换正式域名) 后需改 endpoint 并重新
  OAuth 绑定。
