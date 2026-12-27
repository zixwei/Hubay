# Notion 一键登录 (官方 OAuth)

主人 2026-12-13 定: 连接尽量走点击跳转网页授权登录。Notion 连接器
据此加「用 Notion 登录连接」, 粘贴 Internal Integration Secret 保留
为备路, 已粘贴连接的账号继续可用, 不强制迁移。

## Flow (A-class, Hub backend)

Notion is an A-class provider (docs/oauth-plan.md C1-C8):
authorization via Hub /oauth/notion/start -> callback with
verbatim redirect allowlist, state + Hub-side secret exchange
(Notion has no PKCE; never claimed). Secret and token envelope
live only in Hub backend env/storage; refresh only Hub-side.
The installer carries client_id only (CI scan-pinned, known
secret values scanned in config and artifacts). Legacy local
token bundles are not uploaded; rebind via the Hub flow.
Paste-token remains a read-only 24h fallback, never presented
as connected; long-term credentials are an advanced fallback
into the Hub envelope only.

Setup: create the public connection, register the Hub callback
redirect URI verbatim, and put client id/secret in Hub env
(OCTOPUS_OAUTH_NOTION_*), never in the installer.

## A-class final (2026-12-27 ET, docs/oauth-plan.md C1-C8)

本节 supersede 上文与之冲突的本机口径: secret/令牌包只 Hub
后端 env/envelope, refresh 只 Hub 后端续期, 客户端不存
令牌包/client_secret/refresh, 授权走 Hub
/oauth/{provider}/start -> callback (redirect allowlist
逐字匹配). 存量本机令牌不上传, 切换后 Hub 流程重绑+删旧包.
填密钥只作高级备选: 短期 token 粘贴只读 24h, 长期凭据
只入 Hub envelope, 均不呈现为已连接. 未配置时按钮灰显
明示未配置.
