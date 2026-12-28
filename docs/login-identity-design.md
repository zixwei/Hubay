# ChatGPT + Google 登录设计 (docs 对照, 未实现)

状态: 设计定版待实现. wuse 预审 PASS C1-C8 (帖 #p3zt9y),
本文件逐条落对照. **本 PR 只写文档: 不写代码, 不注册
OAuth client, 不申请 scope, 不改现有登录/连接器行为.**
实现 PR 须对照本文件验收, 真机登录一律 UNKNOWN 直到
真实账号实测.

适用: 用 ChatGPT (OpenAI) 账号或 Google 账号登录 Hubay
确认"你是谁". 不适用: 连接器数据授权 (Gmail/Drive/
Notion 等读数据), ChatGPT/Codex 作为成员接入, 订阅/
付费判定. 三者见下三平面, 不得互相冒充.

## 三平面分离 (总纲)

| 平面 | 回答的问题 | 凭据/表 | 不是什么 |
|---|---|---|---|
| 1 登录身份 | 操作者是谁 (owner/admin/member) | IdP id_token 验后即弃; `identity_bindings` 只存 hash; Hub 自发 session | 不是数据授权, 不给读邮件/Drive 的权利 |
| 2 连接器授权 | Hub 能代表谁读哪家数据 | `oauth_bindings` envelope (docs/oauth-plan.md C1-C8) | 不是登录, 绑了 Gmail 不等于以该 Google 账号登录, 更不等于 owner |
| 3 成员接入 | 哪个 agent 在干活 | agent key / MCP OAuth token (docs/chatgpt-codex-connect.md) | 不是主人登录, ChatGPT 成员 Active 不等于主人以 ChatGPT 账号登录 |

硬规则:

- 三平面凭据不互换: session 不能调连接器 get_token,
  连接器 access_token 不能建 session, agent key 不能
  登录成 owner.
- 三平面撤销互不连坐, 但可联动提示: 退出登录只销
  session; 断连接器只删该 binding; 断成员只销 agent
  key/MCP token. 任一撤销不得静默撤销另外两平面.
- UI 文案分开: "使用 Google/ChatGPT 登录" (平面1) 与
  "连接 Gmail/ChatGPT 成员" (平面2/3) 不共用按钮、
  图标状态与"已连接"计数.

## C1 secret 只 Hub / token 不落存

- 登录 client_secret (如有) 只在 Hub 后端 env, 永不进
  客户端/安装包/oauth_config.json/日志/审计原文.
  桌面 public client 场景沿用 PKCE, 不因"桌面密钥不
  算机密"把登录 secret 打进包; 与现有 google-login.md
  本机口径冲突处, 实现 PR 同步改该文档 (见 C8).
- **token 不落存**: id_token/access_token/refresh_token
  验完即弃, 不落盘、不入 DB、不进 envelope、不发给
  客户端保存. 登录不申请 offline_access, 不拿 refresh.
- 只存: `vendor` (google/openai), `account_ref_hash =
  SHA-256(iss + sub)`, 打码展示名/邮箱, 绑定 tenant/
  角色/状态/时间. 不存 sub 原文, 不存完整邮箱作键.
- CI 扫描断言沿用 oauth-plan C1: 安装包/artifacts/
  oauth_config.json 双扫字段名与已知 secret 值, 登录
  client 不设扫描例外 (现有 google login exception 在
  实现 PR 移除并 pin).

## C2 回调 state/PKCE/nonce, session 不进 URL

- authorization code + PKCE S256 (IdP 支持时; 不支持
  须在实现 PR 明示并只靠 state+后端 secret, 不宣称
  支持 PKCE), scope 只 `openid email profile`.
- state 256-bit 只存 hash, 10 分钟, 一次性原子消费,
  绑 tenant 意图+provider+redirect_uri+PKCE verifier
  hash; nonce 同等强度绑本次登录, id_token 回读校验.
- redirect_uri allowlist 逐字匹配, 不做前缀/子域/通配;
  callback 不记 code/token/state/nonce, 代理与应用
  日志 query 脱敏, `/auth/*` no-store/no-referrer.
- **session 不进 URL**: 登录成功后 Hub 自发 session 只
  走 `HttpOnly; Secure; SameSite=Lax` cookie (web) 或
  Authorization header (桌面安全存储), 永不放 query/
  fragment/深链/二维码/日志. 回调 URL 只带一次性 code/
  state, 换完即作废; 不得把 session 拼进重定向地址
  回客户端. session 只存 hash 于 Hub, 可撤销, 有绝对
  过期与闲置过期, 换设备/改绑身份销旧 session.

## C3 id_token 验 JWKS (不靠传输信任)

即使 token 经 TLS 直连 IdP 取得, 也必须全验, 不沿用
"直连可不验签名"口径:

- 签名: 按 header `kid` 取 IdP JWKS 验签, alg 只接受
  IdP 公布的非对称算法 allowlist (拒 none/HS* 混淆);
  JWKS 缓存带 TTL, kid 未命中只刷新一次再拒, 刷新
  失败 fail closed.
- claims: `iss` 逐字等于该 provider 登记 issuer,
  `aud` 含且只认本 client_id, `exp`/`iat` 在时钟偏移
  窗内, `nonce` 等于本次值, `sub` 非空字符串.
- 任一失败: 不建 session, 不落 identity 行, 只审计
  结果码 (C7). email/profile 只作展示, 永不作身份键,
  `email_verified` 为假时邮箱连展示都打码.

## C4 provider 分开, 身份不复用 oauth_bindings

- google 与 openai (ChatGPT) 是两个独立逻辑 provider:
  独立 client/issuer/redirect allowlist/identity 行/
  解绑, 一家解绑不误伤另一家; 同一人两家账号默认是
  两条 identity, 合并须已登录 owner 主动绑定, 不按
  邮箱自动合并.
- **身份不复用 oauth_bindings**: 登录身份只落
  `identity_bindings` (或其后继表), 不写、不读
  `oauth_bindings` envelope; 连接器 binding 的
  account/sub 不得用来推导登录身份或角色, 反之亦然.
  两表主密钥/撤销路径分离 (沿用 oauth-plan 第2节).
- ChatGPT 登录前提 UNKNOWN: 以 OpenAI 官方 OIDC
  ("Sign in with ChatGPT" 类) 正式开放且可注册 client
  为前提; 未开放/未注册前按钮灰显明示未配置 (C5),
  不得用 ChatGPT 网页 cookie、Codex 登录态、API key
  冒充 ChatGPT 登录. 本文件不注册、不承诺时间.

## C5 未知 sub 不成 owner / 未配置态

- **未知 sub 不成 owner**: 首次出现的 (iss, sub) 只建
  `pending` identity, 无 tenant、无角色、不能看任何
  数据. 成为 owner/admin/member 只有三条路: (a) 已有
  owner 在已登录 session 内批准/绑定; (b) 一次性邀请
  码 (hash 存, 短过期, 绑 tenant+角色, 一次消费);
  (c) 全新 tenant 首装向导中本机确认建 tenant.
  邮箱相同、订阅有效、连接器已绑, 都不自动授予角色.
- 已知 sub 但 tenant 已解绑/被移除: 回 pending, 不因
  历史绑定自动恢复角色.
- 未配置态: Hub env 未配该 provider client 时按钮灰显
  明示"未配置: 管理员尚未配置 <provider> 登录, 暂不可
  用", 不可点后报错冒充可用. 本地模式/跳过登录照常,
  登录不成为本地使用的前置条件.

## C6 scope 最小化

| scope | 用途 |
|---|---|
| openid | 身份主体 sub, 必需 |
| email | 打码展示, 非身份键 |
| profile | 名称/头像展示 |

不申请任何数据 scope (drive/gmail/calendar 等属平面2,
走连接器单独授权), 不申请 offline_access. 新增 scope
先补本表用途并重走 wuse 预审. granted scope 回读校验,
超集拒绝建 session.

## C7 审计

- 登录成功/失败/pending/批准/拒绝/解绑/session 撤销/
  secret 切换全审计: 只记 tenant/provider/account_
  ref_hash 前缀/action/result/时间, 不记 code/token/
  state/nonce/secret/session 原文.
- secret 切换沿用 oauth-plan C7: 72h 双读窗口, 窗口
  不可重置, 窗口外不回滚旧 secret; 切换本身入审计
  (key version, 不记原文). 审计失败不挡解绑/撤销.

## C8 文档对照清单 (实现 PR 同步, 漏一处不验收)

| 处 | 改什么 |
|---|---|
| docs/google-login.md | 本机换 token/不验签名/secret 进包口径改为本文 C1/C3; 身份绑定段对齐 C5 |
| docs/chatgpt-codex-connect.md | 明示成员接入 (平面3) 不是 ChatGPT 登录 (平面1), 互链本文 |
| docs/oauth-plan.md | 平面2 与平面1 分界一句 + identity 不复用 oauth_bindings 互链 |
| docs/connection-taxonomy.md | 登录身份归类与"已连接"计数排除登录 |
| 客户端文案 | 登录/连接按钮与未配置文案按 C4/C5 |

## Clause -> 未来 pin 对照 (实现 PR 落测试, 本 PR 无代码)

| Clause | 机制 | 未来测试名 (破则红) |
|---|---|---|
| 三平面 | session/连接器/agent 凭据互调全拒 | test_login_session_cannot_get_connector_token; test_connector_token_cannot_create_session; test_agent_key_cannot_login_owner |
| C1 | token 不落存, secret Hub-only, CI 双扫无例外 | test_login_tokens_never_persisted; test_login_secret_not_in_client_artifacts |
| C2 | state/nonce 一次性, redirect 逐字, session 不进 URL | test_login_state_replay_refused; test_login_redirect_mismatch_refused; test_session_never_in_url_or_logs |
| C3 | JWKS 验签 + claims 全验, fail closed | test_id_token_bad_signature_refused; test_id_token_wrong_aud_iss_nonce_refused; test_jwks_unknown_kid_fail_closed |
| C4 | provider 独立, 不复用 oauth_bindings | test_identity_not_in_oauth_bindings; test_google_unbind_keeps_openai_identity |
| C5 | 未知 sub pending 无角色, 邀请/批准才授角色 | test_unknown_sub_pending_no_tenant; test_email_match_does_not_grant_owner; test_invite_code_single_use_binds_role |
| C6 | scope 钉死 openid/email/profile, 超集拒 | test_login_scope_ceiling; test_login_granted_superset_refused |
| C7 | 审计全覆盖且无原文 | test_login_audit_no_token_or_session |
| C8 | 上表 5 处文档同 PR | test_login_docs_five_places_present |

## UNKNOWN

- ChatGPT/OpenAI 官方登录 (OIDC) 对第三方 client 的
  开放状态、注册与审核要求: 未核实, 不注册不承诺.
- 真机 Google/ChatGPT 登录全流程: 未实测, 实现 PR 后
  需主人真实账号验收.
- 现有 google-login 本机实现与本文 C1/C3 的迁移路径
  (存量本机记录如何转 Hub session): 实现 PR 定, 存量
  token 本来就不落存, 无上传问题.
