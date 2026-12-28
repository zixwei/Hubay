# Hubay 连接器 OAuth 引擎 + A类4家方案 (yuse, 2026-12-27 ET)

口径: secret 只在 Hub 后端, refresh 只在 Hub 后端续期, 不注册任何账号
(用户自带账号授权; client 注册由主人/muse 另行批准执行, 本方案不执行).
不 push, 不碰 secret 原文. A类定版 (muse 2026-12-27 ET):
Google Workspace / Gmail / YouTube / Notion. 密钥只 Hub 后端
refresh 续期, 相关文档改口径 (清单见第5节). 方案交 wuse 预审.

## 1. 现状定位 (仓 ~/workspace/hubay/repo, main 552bb7b)

引擎已存在, 不重造: `fleet-kit/app/oauth_hub.py` (777行, P3 #b3lnso)
- PROVIDERS = ("notion", "google"), _DEFAULTS 含 auth/token/revoke/scope
- confidential client: client_secret 只读 Hub env
  `OCTOPUS_OAUTH_<PROVIDER>_CLIENT_ID/CLIENT_SECRET/REDIRECT_URI`,
  不下发客户端, 不入日志
- state: 256-bit, 只存 hash, 10分钟, 一次性原子消费, 绑
  tenant+session hash+provider+redirect_uri+PKCE verifier hash
- token: AES-256-GCM envelope, AAD=tenant|provider|account, 整数
  key version, 主密钥只在 Hub env `OCTOPUS_OAUTH_MASTER_KEYS`;
  未知 key version = 重新授权, 不降级明文, 不试其他版本
- refresh: `refresh()` 单飞 (tenant+provider+account), journal 行
  先写后调 provider, token_version CAS 写回, transport 失败进
  recoverable `lost`, 旧 refresh token 永不重放, 新版本不被覆盖;
  lease 30s, 过期 mid-refresh -> needs_reauth
- paste_token 备路 (C5 定版): 短期 token 粘贴, 只读
  scope_policy, 24h TTL; 长期凭据只作高级备选入 Hub
  envelope; 客户端无 refresh/secret, 只 Hub 后端
- disconnect: 有 revoke_url 则先 revoke 再删行, 审计失败不挡删除
- 端点 (main.py): POST /oauth/{provider}/start (httponly session
  cookie, path=/oauth/), GET /oauth/{provider}/callback;
  /oauth/* 全响应 no-store/no-referrer; 回调不记 code/token/state
- 测试: fleet-kit/tests/test_p3_oauth_hub.py
- 计划文档: docs/oauth-hub-plan.md (72h 切换窗口, R-01 旧 secret
  轮换只计划不执行)

secret vault: `fleet-kit/app/secret_vault.py` (1444行) 是另一条线
(租户命名 secret + grant agents + expiry), OAuth token 不走 vault,
走 oauth_bindings envelope; 两者主密钥分离, 不合并.

连接器注册表: `fleet-kit/app/connectors.py` 只存 auth_method 名+
endpoint, 不存凭据, tenant-scoped enable/disable. OAuth 绑定状态
经 oauth_hub.list_bindings 暴露 (provider/account/origin/
scope_policy/expires, 无 token 原文).

冲突点已定版: 旧口径"密钥只存本机安全存储, 不发 Hub"作废,
统一改"secret 只 Hub 后端, refresh 只 Hub 后端续期, 客户端
不存令牌包/client_secret". 需改文档清单见第5节 (含行号).

## 2. 引擎设计 (在现有 oauth_hub 上扩展, 不新造)

新增 provider = 三处改动, 其余全复用:
1. PROVIDERS 元组加名; _DEFAULTS 加 auth_url/token_url/
   revoke_url/scope (官方出处见下表)
2. _resolve_account 加该 provider 的账号解析 (token 响应字段
   或一次 userinfo 调用, 只存稳定 account id, 不存邮箱原文
   除非 scope 已含且用户可见)
3. start() 特殊参数分支 (如 google access_type=offline+
   prompt=consent 才发 refresh_token; notion Basic auth 换 token
   已有 _exchange 特判)

通用护栏 (已有, 新 provider 自动继承):
- client_secret/refresh_token/access_token 永不下发客户端、
  永不进日志/审计原文, 审计只记 tenant/provider/account/action
- refresh 只在 Hub 后端: 客户端/agent 只调 Hub 内部
  get_token(write=False/True 按 scope_policy), 过期由 Hub
  refresh() 单飞续期; needs_reauth/lost 时回状态码让用户重绑,
  不自动重放旧 refresh token
- scope 最小化: 默认只读, 写权限单独 scope_policy 升级需重授权
- 多账号: (tenant, provider, account) 主键天然支持, 每账号
  独立 envelope/独立断开
- 断开: revoke (如有) + 删行 + tombstone 不回滚
- env 命名沿用 OCTOPUS_OAUTH_<PROVIDER>_* (改名 Hubay 后是否
  改前缀 HUBAY_ 需 muse 定; 改前缀 = 部署迁移, 建议双读一版)

缺口 (本次要补的代码, 待 muse 批准后做):
- refresh 定时预续期: 现为调用时被动 refresh; 加 Hub 后台
  扫描 expires_at < now+10min 的 binding 主动 refresh,
  失败标 needs_reauth 并通知, 不静默
- provider 健康探活: list_bindings 加 refresh_status 透出
  (已有字段, 确认 API 层透出)
- 逻辑 provider 拆分 (google_workspace/gmail/youtube) 与
  granted scope 回读校验, 见第3节

## 3. A类4家接入清单 (定版)

muse 定版: Google Workspace / Gmail / YouTube / Notion.
前三家同为 Google OAuth (accounts.google.com/o/oauth2/v2/auth,
oauth2.googleapis.com/token, revoke oauth2.googleapis.com/revoke),
区别只在 scope 集与账号解析; Notion 独立.
Slack/Zoom/Discord/Telegram/WhatsApp 不入 A类 (本轮不做).

| # | 家 | 状态 | scope 起步 (只读) | 账号解析 | refresh |
|---|---|---|---|---|---|
| 1 | Google Workspace | 引擎 google 已有, 扩 scope | openid email profile + drive.readonly + calendar.readonly (gmail 见下行单独绑) | id_token sub | 有, access_type=offline+prompt=consent |
| 2 | Gmail | 同上, 独立绑定 | openid email + gmail.readonly | sub (与 Workspace 同 sub 但独立 binding, 不共享 token) | 同上 |
| 3 | YouTube | 同上, 独立绑定; 客户端已有 youtube.readonly 定义 (third_party_connectors.dart:596-613) | openid email + youtube.readonly | sub + channels?mine=true 频道 id (youtube-channel:<id> 排他身份, 沿用现有命名空间) | 同上 |
| 4 | Notion | 引擎 notion 已有 | workspace 级无 scope, 用户选页 | workspace_id/bot_id | 长效 token 为主; 响应含 refresh 时 Hub 后端续期, 无则失效重绑 (实测 UNKNOWN) |

关键设计 (交 wuse 预审定):
- 现引擎主键 (tenant, provider, account), provider 只有
  notion/google, google 默认 scope 仅 openid email. 三家 Google
  若共用一个 google binding, scope 会并集放大且断开一家误伤
  另两家. 推荐: 逻辑 provider 拆 google_workspace/gmail/
  youtube, 共用 Google 端点与同一 Hub env client
  (OCTOPUS_OAUTH_GOOGLE_* 回退, 或各配一份指向同一 client),
  binding/envelope/refresh/断开各自独立. 备选: google binding
  加 connector 维度进主键+AAD, 改动面更大, 不推荐.
- start() 按逻辑 provider 注入 scope 集, scope_policy 只读
  起步, 写 scope 升级必须重授权; granted scope 回读校验
  (YouTube 客户端现有断言逻辑上移 Hub: 无 youtube.readonly
  不落 binding).
- client_secret 只 Hub env, 安装包 oauth_config.json 停注入
  三家 Google 与 Notion secret (Notion 已停, 见 oauth-hub-plan);
  redirect_uri 改 Hub /oauth/{provider}/callback, 不再
  loopback/localhost:53682; Google/Notion 控制台登记新
  redirect 属注册侧, 主人/muse 批准执行, 本方案不注册账号.
- refresh 只 Hub 后端: 客户端/agent 不持 refresh/access 原文,
  只调 Hub get_token; 过期 Hub 单飞 refresh (现有 journal+CAS),
  needs_reauth/lost 回状态让用户重绑, 旧 refresh 永不重放.
- 存量本机令牌包迁移: 不上传旧 refresh token 到 Hub (来源
  不可信+已随包分发 secret); 切换后用户在 Hub 流程重绑,
  本机旧包删除, 文档明示. 真账号验证 UNKNOWN 直到实测.

每家接入步骤 (不注册账号):
1. Hub env 配 client id/secret/redirect (secret 经安全通道
   入 env, 不进聊天/仓/日志/安装包)
2. 代码: PROVIDERS 扩逻辑 provider + _DEFAULTS scope +
   _resolve_account (YouTube 频道 id) + granted scope 校验
   + 单测 mock transport 沿用 test_p3_oauth_hub.py
3. 文档按第5节改口径, 与代码同 PR
4. wuse 预审/复核 -> muse 验收 -> 主会话 push/PR
5. 真账号全程 (授权->绑定->过期 refresh->断开 revoke)
   实测前标 UNKNOWN

## 4. 风险与 UNKNOWN
- Google 未验证 app: test user 上限 100 人, refresh_token
  7 天过期 (testing 状态),
  consent screen 验证+敏感 scope (gmail.readonly 属 restricted)
  审核属注册侧事项, 决定上线节奏
- 三家 Google 共用 client 时同意屏幕 scope 并集展示, 用户
  可能困惑; 拆 client 可隔离但注册成本 x3, 待 muse 定
- Notion refresh 有无以真账号响应为准, UNKNOWN
- env 前缀 OCTOPUS_ 改 HUBAY_ 与否未定 (建议双读一版)
- 存量用户重绑摩擦: 切换窗口+文案需 muse 定

## 5. 文档改口径清单 (仓内定位, 行号为当前分支)

统一新口径: secret/令牌包只 Hub 后端 envelope 存储,
refresh 只 Hub 后端续期, 客户端不存令牌包与 client_secret,
授权走 Hub /oauth/{provider}/start->callback.

| 文件:行 | 现口径 | 改法 |
|---|---|---|
| docs/connectors-mail.md:10-15,21,27-29 | Gmail loopback PKCE, 令牌包只存本机不发 Hub, 复用桌面客户端 | 改 Hub OAuth 流程, gmail 逻辑 provider 独立绑定, 删本机存储/桌面客户端表述 |
| docs/google-login.md:127-138 | Workspace loopback, refresh 令牌包只存本机不发 Hub, oauth_config.json google_workspace 段 CI 注入 secret | 改 Hub 流程+env; 注: 64-76 行 Google 登录本体 (token 丢弃不落盘) 与连接器是两条线, 不动, 只改 127 行起连接器段 |
| docs/notion-oauth.md:10-21,28-32 | localhost:53682 回调, 令牌包只存本机, client_secret 随包分发不视为机密, CI 注入 notion 段 | 改 Hub callback+env, 删随包分发取舍段 (oauth-hub-plan.md:13 已预告此改) |
| docs/connectors-batch1-comms.md:10-11 | 密钥只存本机安全存储不发 Hub (Slack/Discord/Zoom 等非 A类) | 加例外注: A类四家走 Hub 后端; 本文件五家维持本机口径或待 muse 定, 不擅自全改 |
| docs/oauth-hub-plan.md:9-19 | Notion 单家切换计划 | 扩为 A类四家切换: Google 三家停注入 secret/redirect 登记/存量重绑窗口 |
| docs/cloud-slim-p3-design-clauses.md:9,21 | provider 枚举 {notion, google} | 逻辑 provider 扩四家后同步枚举与 scope 条款 |

无 YouTube 专属文档 (grep docs/ 0 命中): 新增
docs/connectors-youtube.md 或并入 connectors-mail 同级,
写 youtube.readonly 只读+频道身份+Hub refresh 口径.
客户端文案 third_party_connectors.dart 中"本机保存令牌"类
表述随代码 PR 一并改, 本清单只列文档.

## 6. wuse 预审条件 C1-C8 落文档 (帖 #vpyqfw, PASS 带条件)

条件落文档前不写代码. 本节为逐条落点, 代码 PR 须对照本节验收.

- C1 secret 只 Hub: client_secret/refresh_token/access_token
  只在 Hub 后端 env/envelope, 永不下发客户端/安装包/日志/
  审计原文; 客户端只调 Hub get_token. 存量本机令牌不上传,
  切换重绑+删旧包. (落点: 第2节通用护栏, 第3节关键设计)
  扫描断言 (B-C1): CI 对新安装包/CI artifacts/oauth_config.json
  做内容扫描并断言不含 client_secret 与 refresh_token
  (字段名与已知 secret 值双扫, 命中即 CI 失败阻断发版),
  不是仅靠"不注入"约定; 扫描结果随发版证据留档.
- C2 回调 state/PKCE: state 256-bit 只存 hash, 10 分钟,
  一次性原子消费, 绑 tenant+session+provider+redirect_uri+
  PKCE verifier hash; callback 不记 code/token/state,
  /oauth/* no-store/no-referrer. 新逻辑 provider 继承不削弱.
  redirect_uri allowlist 逐字匹配 (B-C2): 只接受预登记
  allowlist 中的 redirect_uri, 全字符串逐字相等才放行,
  不做前缀/子域/通配匹配, 不匹配直接拒绝且不回显 code.
  Google 三家 PKCE 用 S256 (code_challenge_method=S256,
  不用 plain); Notion 无 PKCE, 只靠 state + Hub 后端
  client_secret 换 token, 文档/代码不宣称 Notion 支持 PKCE.
  反向代理回调日志脱敏: /oauth/*/callback 的 query string
  (code/state) 在代理与应用日志中一律脱敏/不记录,
  只记 provider/结果码/耗时.
- C3 refresh 轮换撤销: refresh 只 Hub 后端单飞, journal
  先写后调, token_version CAS, 旧 refresh 永不重放,
  轮换后旧 token 失效; disconnect 先 revoke (如有) 再删行
  +tombstone; needs_reauth/lost 回状态重绑不自动重放.
  Replay 检测 (B-C3): 已轮换/已消费的旧 refresh token
  再次出现 (replay) 触发整链撤销: 该 binding 全链 token
  立即撤销+删 envelope+标 needs_reauth+审计告警,
  不只拒本次请求. 断开验收含实测: 支持 revoke 的 provider
  断开后须实测旧 access/refresh token 已失效 (调 provider
  接口确认被拒) 才算断开完成, 不只 revoke 调用+删行+
  tombstone; 不支持 revoke 的 provider 明示 UNKNOWN 并
  以删 envelope+到期为准.
- C4 provider scope 分开: google_workspace/gmail/youtube
  逻辑 provider 独立 binding/envelope/refresh/断开, scope
  集不并集, 断开一家不误伤另两家; granted scope 回读校验,
  缺目标 scope 不落 binding.
- C5 填密钥保留备选 (定版 2026-12-27 ET): OAuth 为主路,
  填密钥只作高级备选 (advanced fallback), 默认收起不与
  OAuth 并列主推. 备选分两档: (a) 短期 token 粘贴:
  paste_token 只收短期 access token (只读 scope_policy,
  24h TTL), 到期即失效重粘, 不续期; (b) 长期凭据高级
  备选: 用户自带长期凭据仅在高级设置中填写, 只入 Hub
  后端 envelope 存储, 客户端不落盘、不回显原文.
  删客户端 refresh / 删 secret: 客户端删除 refresh_token
  持有与续期逻辑, 删除 client_secret 注入与持有
  (oauth_config.json/安装包/本机存储均不含 secret 与
  refresh, 见 C1 扫描断言); refresh 与 secret 只在
  Hub 后端 (env/envelope), 续期只 Hub 后端单飞执行,
  客户端只调 Hub get_token. 存量客户端 refresh/secret
  切换时删除不上传, 走 Hub 流程重绑 (见第3节).
  未配置态 (B-C5): Hub env 未配该 provider client 时,
  客户端连接按钮灰显不可点, 文案明示"未配置: 管理员尚未
  配置 <provider> OAuth, 暂不可连接", 不得可点后报错冒充
  可用. 粘贴令牌备路不得呈现为已连接: paste_token 状态
  单独标识"手动令牌 (24h 到期)", 长期凭据备选单独标识
  "高级备选凭据", 均不与 OAuth 已连接同图标/同文案,
  不计入已连接数.
- C6 scope 最小化: 默认只读起步 (drive/calendar/gmail/
  youtube readonly, Notion 用户选页), 写 scope 升级单独
  scope_policy 且必须重授权; 不预申请未用 scope.
  每 scope 用途 (B-C6):
  openid=身份主体 sub; email=账号标识展示;
  profile=名称/头像展示; drive.readonly=只读列/读 Drive 文件;
  calendar.readonly=只读读日历事件;
  gmail.readonly=只读搜/读邮件; youtube.readonly=只读读
  频道/播放列表; Notion 无 scope, 用户选页即授权范围.
  无对应功能的 scope 不申请, 新增 scope 先补本表用途.
  注册清单字段 (每 provider 一行, 注册侧维护):
  provider / client 类型 (web/confidential) / redirect_uri
  allowlist / 申请 scope 集 / 审核状态 (未提交/testing/
  已验证) / test user 名单上限与已用数 / secret 轮换日期.
  Google 未验证 app 上限明示: testing 状态 test user
  上限 100 人, 且 refresh_token 7 天过期 (见第4节);
  超上限/需长效 refresh 必须走 consent screen 验证
  (gmail.readonly 为 restricted scope 另需审核), 未验证
  前不得宣称可规模化上线.
- C7 审计: 授权/refresh/轮换/撤销/断开/失败全审计,
  只记 tenant/provider/account/action/result, 不记
  code/token/state/secret 原文; 审计失败不挡断开删除.
  Secret 切换审计 (B-C7): client_secret 切换/轮换本身
  入审计 (provider/新旧 key version/操作者/时间, 不记
  secret 原文). 切换窗口 72h: 窗口内新旧 secret 双读
  兼容存量 binding, 窗口结束旧 secret 立即作废;
  窗口外禁止回滚到旧 secret, 回滚需求只能新发 secret
  再走一轮 72h 窗口. (与 docs/oauth-hub-plan.md 72h
  切换口径一致, 本节为验收依据不只指针引用.)
- C8 文档 7 处对照: 第5节清单逐处改口径与代码同 PR,
  对照表为验收依据: connectors-mail, google-login
  连接器段, notion-oauth, connectors-batch1-comms 例外注,
  oauth-hub-plan 扩四家, cloud-slim-p3 枚举, 新增
  connectors-youtube. 漏一处不验收.

## 7. Clause -> test table (B-TEST, PR465)

| Clause | Mechanism | Named test (red when broken) |
|---|---|---|
| C1 secret Hub-only | env-only secret, CI config+artifact known-value scan incl. gmail/youtube values + UTF16 both alignments (offset 0 and 1, LE+BE), per-provider secret required in both scans (one unset provider fails explicitly, never vacuous), google login exception pinned, secret names scan-only | test_workflow_no_notion_secret_injection; test_b_c1_workflow_scan_gmail_youtube_utf16_no_vacuous; test_b_c1_r3_per_provider_secret_required_utf16_alignments |
| C2 state/PKCE/redirect | S256 Google, Notion no PKCE, verbatim redirect, one-time state | test_google_workspace_pkce_s256_offline_readonly; test_start_state_pkce_and_hash_only; test_redirect_mismatch_refused; test_state_replay_and_concurrent_consume_one_winner |
| C3 refresh rotation/replay/revoke | journal+CAS, replay whole-chain revoke + alert audit, consumed rows PK/lookup scoped tenant+provider+account (legacy refresh_hash-only PK migrated in ensure_schema), disconnect status, fallback never revoked | test_refresh_replay_whole_chain_revocation; test_b_c3_replay_audit_failure_not_swallowed; test_b_c3_disconnect_status_and_fallback_no_revoke; test_b_c3_disconnect_provider_5xx_reported; test_b_c3_same_token_consumed_then_replay_audited; test_b_c3_r3_consumed_scoped_no_cross_tenant_poison; test_b_c3_r3_consumed_legacy_pk_migrated |
| C4 logical providers | google_workspace/gmail/youtube/notion separate binding/scope/disconnect | test_gmail_independent_binding_same_sub; test_youtube_channel_identity |
| C5 fallback labelling | paste 24h manual_token, advanced_credential, neither counts connected; unconfigured greyed from Hub /oauth/providers; fill-key collapsed; notion/gmail/youtube Hub flow, no local secret/refresh | test_paste_and_advanced_not_connected; test_unconfigured_status_wording; test_b_wire_client_hub_flow_no_local_secret; flutter: 'Hub flow: grey state from /oauth/providers, gmail/youtube entries'; 'Hub flow signIn polls bindings, no local token bundle'; 'Hub flow signIn returns on same-account reauth version change'; 'Hub flow signIn returns on counts_as_connected transition' |
| C6 scope ceiling | pinned scope sets, env cannot widen, granted ceiling at bind+refresh for every provider; Notion explicit empty-scope rule (required=ceiling=empty set: missing/empty scope only pass, any granted scope refused at callback+refresh); Google-family refresh missing scope refused | test_b_c4c6_env_scope_cannot_widen; test_b_c4c6_granted_superset_refused; test_b_c4c6_refresh_scope_superset_refused; test_granted_scope_missing_no_binding; test_b_c4c6_refresh_no_scope_refused; test_b_c4c6_non_string_scope_refused; test_b_c4c6_env_urls_pinned; test_b_c4c6_r3_notion_empty_scope_rule; test_b_c4c6_r3_refresh_missing_scope_all_google |
| C7 audit + secret switch | audit hooks incl. replay/switch/rollback; 72h dual-read hash-only, window cannot be reset, begin check-then-insert atomic (BEGIN IMMEDIATE recheck), rollback records rolled_back_at consumed by provider_config/_exchange (old env secret active, new refused, missing old env = explicit 503 not fake success), old+new hash acceptance expires with window and is superseded by next switch, old-secret retry only on auth failure, env OCTOPUS_OAUTH_<P>_CLIENT_SECRET_OLD (shared Google fallback OCTOPUS_OAUTH_GOOGLE_CLIENT_SECRET_OLD) | test_b_c7_secret_switch_window; test_b_c7_switch_cannot_reset_and_accepted; test_b_c7_old_secret_retry_only_auth_failure; test_b_c3_replay_audit_failure_not_swallowed; test_b_c7_r3_rollback_state_consumed_by_exchange; test_b_c7_r3_begin_switch_atomic_and_supersedes |
| C8 docs 7 places | same-PR doc updates | test_b_c8_docs_seven_places_present |
| WIRE | advanced-credential + secret-switch routes, refresh_due scheduler loop; client signIn poll returns on new account OR token_version/updated_at change OR counts_as_connected false->true (same-account reauth updates binding + bumps version server-side, cross-tenant rebind still refused) | test_b_wire_routes_and_scheduler_registered; test_refresh_due_scan; test_b_wire_r3_same_account_reauth_bumps_version; test_cross_tenant_rebind_refused_same_tenant_reauth; flutter 'Hub flow signIn returns on same-account reauth version change'; flutter 'Hub flow signIn returns on counts_as_connected transition' |

Run evidence: `pytest tests/test_oauth_a_class.py
tests/test_p3_oauth_hub.py -q` -> 145 passed (2026-12-27 ET,
local venv; CI exact-head must also be green before merge).
Real-account flow remains UNKNOWN; no "connected" claim.
Client Hub flow (r2): notion/gmail/youtube/google-workspace
grey state from Hub /oauth/providers, sign-in via Hub start +
bindings poll, notion_oauth.dart carries no local secret or
refresh; legacy local bundles are not uploaded (section 1).
Same-token refresh is recorded consumed with still_current=1
while it remains stored, flipping to 0 on rotation away.

PR465 r3 blocker -> fix -> test (wuse r3):
| Blocker | Fix | Named test |
|---|---|---|
| B-TEST | count aligned to run evidence above (145, PR body must match); C5 row names concrete flutter tests; this table | full run evidence above |
| B-C4C6 | Notion ceiling/required pinned empty (explicit empty-scope rule), any notion scope refused callback+refresh; Google-family refresh missing scope refused | test_b_c4c6_r3_notion_empty_scope_rule; test_b_c4c6_r3_refresh_missing_scope_all_google |
| B-C7 | rollback rolled_back_at state consumed by provider_config/_exchange (explicit 503 if old env missing); begin atomic BEGIN IMMEDIATE recheck; old/new hash acceptance window-bound + superseded by next switch | test_b_c7_r3_rollback_state_consumed_by_exchange; test_b_c7_r3_begin_switch_atomic_and_supersedes |
| B-WIRE | signIn poll on binding version/updated_at/counts_as_connected change; same-tenant reauth bumps token_version | flutter 'Hub flow signIn returns on same-account reauth version change'; flutter 'Hub flow signIn returns on counts_as_connected transition'; test_b_wire_r3_same_account_reauth_bumps_version |
| B-C1 | per-provider secret required in both CI scans (explicit failure, no vacuous pass); UTF16 offset 0+1 LE+BE both scans | test_b_c1_r3_per_provider_secret_required_utf16_alignments |
| B-C3 | consumed PK/lookup scoped tenant+provider+account, legacy PK migrated | test_b_c3_r3_consumed_scoped_no_cross_tenant_poison; test_b_c3_r3_consumed_legacy_pk_migrated |

## 与登录身份的平面分界 (docs/login-identity-design.md)

本文是平面2 连接器授权 (Hub 代表用户读数据,
oauth_bindings envelope). 平面1 登录身份 (操作者是谁)
见 docs/login-identity-design.md, 后端已实现
(fleet-kit/app/login_identity.py, PR #486): identity
callback 只建 login_identity_bindings/session, 永不创建
connector binding; connector callback 只建
oauth_bindings, 永不签发 identity session. google_identity
是独立 client, 不复用本文 A 类连接器 client; 登录
session 不能取连接器 token, 连接器 token 不能建
session. 两平面撤销互不连坐.
