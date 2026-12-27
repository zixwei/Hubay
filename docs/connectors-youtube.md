# YouTube 连接器 (A类, 2026-12-27 ET)

口径见 docs/oauth-plan.md C1-C8: secret 只 Hub 后端 env,
refresh 只 Hub 后端续期, 客户端不存令牌包/client_secret.
授权走 Hub /oauth/youtube/start -> callback, PKCE S256,
scope 只读起步 openid email + youtube.readonly, granted
scope 缺 youtube.readonly 不落 binding. 账号身份为
youtube-channel:<频道id> 排他命名空间 (Hub 后端以
channels?mine=true 解析). 与 Google Workspace/Gmail 独立
binding/envelope/断开, scope 不并集. 未配置时按钮灰显
明示未配置; 短期 token 粘贴/长期凭据高级备选不呈现为
已连接. 真账号全程实测前标 UNKNOWN.
