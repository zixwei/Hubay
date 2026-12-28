# ChatGPT + Google 登录设计 (后端核心已实现, 未注册 client)

状态: 后端核心已实现 (fleet-kit/app/login_identity.py +
/auth/login/* 路由, PR #486), 未注册任何 OAuth client,
未配置时 start 503 login_provider_unconfigured. 注: 表名
login_identity_bindings (identity_bindings 已被订阅绑定
占用). wuse 预审 PASS C1-C8 (帖 #p3zt9y), 本文件按
**预审原编号**逐条落对照 (r1 编号错位已按 review
6530160441 修正). 不注册 OAuth client, 不申请 scope,
不改现有连接器行为. 真机登录一律 UNKNOWN 直到真实
账号实测.

适用: 用 ChatGPT (OpenAI) 账号或 Google 账号登录 Hubay
确认"你是谁". 不适用: 连接器数据授权 (Gmail/Drive/
Notion 等读数据), ChatGPT/Codex 作为成员接入, 订阅/
付费/plan 用量判定.

| 预审条 | 主题 | 本文件节 |
|---|---|---|
| C1 | 三平面分离, secret 只 Hub, token 不落存 | C1 |
| C2 | 桌面发起/Hub 回调事务绑定 | C2 |
| C3 | account key 与 id_token 验签 | C3 |
| C4 | tenant/角色/session 生命周期 | C4 |
| C5 | Google 身份与连接器分离 | C5 |
| C6 | 注册与部署拓扑 | C6 |
| C7 | scope/审计/日志 | C7 |
| C8 | 负例矩阵与文档对照 | C8 |

## C1 三平面分离 / secret 只 Hub / token 不落存

| 平面 | 回答的问题 | 凭据/表 | 不是什么 |
|---|---|---|---|
| 1 登录身份 | 操作者是谁 (owner/admin/member) | IdP id_token 验后即弃; `login_identity_bindings` 只存 hash; Hub 自发 session | 不是数据授权 |
| 2 连接器授权 | Hub 能代表谁读哪家数据 | `oauth_bindings` envelope (docs/oauth-plan.md) | 不是登录, 绑 Gmail 不等于以该 Google 账号登录/owner |
| 3 成员接入 | 哪个 agent 在干活 | agent key / MCP OAuth token (docs/chatgpt-codex-connect.md) | 不是主人登录, ChatGPT 成员 Active 不等于主人以 ChatGPT 登录 |

- 三平面凭据不互换: session 不能调连接器 get_token,
  连接器 access_token 不能建 session, agent key 不能
  登录成 owner. **身份不复用 oauth_bindings**: 登录
  只落 `login_identity_bindings`, 不读不写 connector
  envelope, 两表主密钥/撤销路径分离.
- 三平面撤销互不连坐, 只可联动提示: 退出登录只销
  session; 断连接器只删该 binding; 断成员只销 agent
  key/MCP token.
- UI 分开: "使用 Google/ChatGPT 登录" 与 "连接
  Gmail/ChatGPT 成员" 不共用按钮/状态/"已连接"计数.
- **plan-usage 隔离 (明示)**: 登录成功只证明身份,
  永不宣称 ChatGPT plan/订阅可用, 不读 plan 用量,
  不申请 plan/token 相关 scope; 未来 plan 接入另立
  设计+预审, 与登录成功状态互不推导.
- 登录 client_secret (如有) 只在 Hub 后端 env, 永不进
  客户端/安装包/oauth_config.json/日志/审计原文.
  与现有 google-login.md 本机口径冲突处实现 PR 同步
  改 (C8), CI 双扫不设登录例外.
- **token 不落存**: id/access/refresh token 验完即弃,
  不落盘/DB/envelope/客户端. 不申请 offline_access.
  只存 vendor, account_ref_hash (C3), 打码展示名/
  邮箱, tenant/角色/状态/时间; 不存 sub/完整邮箱作键.

## C2 桌面发起 / Hub 回调事务绑定

桌面发起、浏览器授权、Hub 回调是三个不同主体, 必须
证明完成回调的浏览器与发起桌面是同一事务, 且只有
发起桌面能拿到 session:

1. **intent 显式**: 事务 `intent=login|link` 钉死在
   服务端事务行, 回调不得改 intent.
   - `login`: 不要求已有 admin/owner session (否则
     首次登录死锁), 但要求下条桌面证明.
   - `link` (给已登录账号绑新身份): 必须已有有效
     authenticated session, 且 session 的 tenant/
     账号与事务绑定; 无 session 的 link 一律拒.
2. **initiating-desktop proof**: 桌面首次生成设备
   密钥对, 私钥只存本机安全存储; start 时桌面以
   私钥签名 Hub 下发的 challenge, Hub 只存公钥指纹
   hash + desktop_id hash 并绑进事务. 无有效签名
   不建事务. 设备私钥永不上传.
3. **bound browser-session cookie**: start 经 Hub
   HTTPS 域打开时, Hub 下发事务专属
   `HttpOnly; Secure; SameSite=Lax` cookie (随机值
   只存 hash, 绑事务+intent+provider). callback
   必须带同一 cookie 且 hash 匹配; **无 cookie/
   cookie 不匹配的 callback 一律拒** (防他人拿
   code 在自己浏览器完成, 即 other-party
   completion). cookie 随事务终结清除.
4. state 256-bit 只存 hash, 10 分钟, 一次性原子消费,
   绑 tenant 意图+provider+intent+desktop 指纹+
   redirect_uri+PKCE verifier hash; nonce 同等强度
   绑本次事务, id_token 回读校验, nonce 重放拒.
   authorization code + PKCE S256 (IdP 支持时;
   不支持须实现 PR 明示, 不宣称支持).
5. **one-time exchange code**: callback 成功后 Hub
   不直接发 session 给浏览器/URL, 只生成一次性
   exchange code: 256-bit, **只存 hash**, 60 秒过期,
   绑事务+initiating desktop 指纹+intent. 桌面凭
   exchange code + 设备私钥对 Hub challenge 的
   签名换 session (响应 body/header, 不进 URL).
   exchange code 原子消费: **重放拒, 其他桌面
   (签名指纹不符) 拒**, 过期拒. exchange code 不是
   session, 单独泄露不能登录.
6. **session 不进 URL**: Hub session 只走
   `HttpOnly; Secure; SameSite=Lax` cookie (web) 或
   Authorization header (桌面安全存储), 永不放
   query/fragment/深链/二维码/日志; 回调 URL 只带
   IdP 一次性 code/state, 换完作废. session 只存
   hash, 可撤销, 绝对+闲置过期.
7. 负例: login-CSRF (攻击者事务在受害者浏览器完成
   后受害者桌面被登录成攻击者) 由 cookie 绑定+
   exchange 绑桌面双挡; session-fixation (预置
   session/exchange 值) 由 Hub 服务端生成+原子
   消费挡; other-party completion 由无 cookie
   callback 拒挡. 三者均入 C8 pin.

## C3 account key / id_token 验 JWKS

- **account_ref_hash 规范式** (含 client_id 与无歧义
  编码, 禁裸拼接):
  `SHA-256("hubay-login-v1" || 0x00 || len(iss)||":"||iss
  || 0x00 || len(client_id)||":"||client_id || 0x00
  || len(sub)||":"||sub)`, len 为十进制字节长.
  同 sub 不同 iss/client 必不同 hash.
- 即使 token 经 TLS 直连 IdP, 也全验签名: 按 `kid`
  取 JWKS, alg 只接受 IdP 公布非对称 allowlist
  (拒 none/HS* 混淆); JWKS 缓存 TTL, kid 未命中只
  刷新一次再拒, 刷新失败 fail closed.
- claims: `iss` 逐字等于登记 issuer; `aud` 字符串或
  数组均须含本 client_id, **aud 多值时 `azp` 必填
  且等于本 client_id, aud 单值时 azp 若出现也须
  等于本 client_id**, 否则拒; `nonce` 等于本次值;
  `sub` 非空字符串.
- **时钟偏移界**: `MAX_CLOCK_SKEW_SECONDS = 60`
  (命名常量, 不得放大): 要求 `exp > now-60`,
  `iat <= now+60`, `nbf` (若有) `<= now+60`.
  过期/超界拒建 session.
- 任一失败不建 session/identity 行, 只审计结果码.
  email/profile 只展示, 永不作身份键;
  `email_verified` 为假时邮箱不作关联依据且展示
  打码 (C8 pin: 未验证邮箱不得关联已有账号).

## C4 tenant / 角色 / session 生命周期

- **未知 sub 不成 owner**: 首次 (iss,client,sub) 只建
  `pending` identity, 无 tenant/角色/数据. 授角色
  只有三路: (a) 已有 owner 在已登录 session 内
  批准/绑定; (b) 一次性邀请码 (hash 存, 短过期,
  绑 tenant+角色, 一次消费); (c) 全新 tenant 首装
  向导本机确认. 邮箱相同/订阅有效/连接器已绑均不
  自动授角色. 已解绑/被移除回 pending, 不自动恢复.
- **cross-tenant same sub**: 同一 (iss,client,sub) 在
  不同 tenant 是独立 identity 行, 角色/状态互不可
  见互不影响; 一 tenant 批准/解绑不泄漏到另一
  tenant, 查询不跨 tenant 返回存在性.
- **unlink/rebind**: 解绑须已登录 session + 重新认证
  (或 owner 操作), 解绑即销该身份全部 session 并
  回 pending; rebind 到另一账号/tenant 走 link
  intent (C2) 全流程, 不得凭旧 hash 直接改绑,
  不按邮箱自动合并 google/openai 两条 identity.
- **device/session list**: owner 可列自己全部
  session/设备 (desktop 指纹前缀, 创建/最近活动,
  provider, intent 来源), 可逐个/全部撤销; 撤销
  即时生效; 列表不含 session/exchange 原文.
  换设备/改绑身份销旧 session.

## C5 Google 身份与连接器分离

- **独立 client**: `google_identity` 使用独立 OAuth
  client (独立 client_id/secret/redirect/consent),
  与 #465 A 类连接器 client (Workspace/Gmail/
  YouTube) 分开注册分开配置. 不共用 client, 故
  scope/consent/事务类型天然隔离: 身份事务
  `type=identity` scope 只 openid/email/profile;
  连接器事务 `type=connector` 走 oauth-plan.
  若未来改共用 client, 须重走预审并证明三重隔离.
- **callback 不串话**: identity callback 只建
  identity/session, **永不创建 connector binding**;
  connector callback 只建 oauth_bindings,
  **永不签发 identity session**. 两 callback 路径/
  state 命名空间/事务表分离, 拿一边的 code/state
  打另一边一律拒 (C8 pin).
- google 与 openai 是两个独立逻辑 provider: 独立
  client/issuer/redirect allowlist/identity 行/解绑.
- **legacy 迁移/连续性**: 存量 `SHA-256(sub)` 行
  (google-login.md 现口径) 在该用户下次成功登录时
  迁移: Hub 同时算 legacy hash 与 C3 新 hash,
  legacy 命中且新 hash 无冲突行时, 原子 rekey 到
  新 hash, 保留 tenant/角色/订阅绑定/创建时间,
  legacy hash 留 tombstone 防重复认领, 此后只认
  新 hash, 不再写 legacy. 新旧各有一行冲突时不
  自动合并, 转 pending 由 owner 确认. 迁移窗口/
  截止在实现 PR 定并审计; 窗口后 legacy 行只可
  owner 手工处理, 不自动授角色. 存量 token 本就
  不落存, 无上传问题.

## C6 注册与部署拓扑

- **未配置 start 直接拒**: Hub env 未配该 provider
  client 时, 登录 start 接口直接拒绝 (503
  `login_provider_unconfigured`), 不建事务不下发
  cookie; 按钮灰显只是 UI 层, 不是唯一防线.
  本地模式/跳过登录照常, 登录不是本地使用前置.
- **exact callback**: 每环境 (dev/staging/prod)
  独立 client, redirect_uri 在 IdP 处逐字登记
  稳定域名 HTTPS 精确路径, allowlist 逐字匹配,
  不做前缀/子域/通配. **临时 sslip/IP 地址不得
  注册为 callback** (搬家换 IP 即失效且易被回收
  冒用); 无稳定域名时该 provider 保持未配置.
- **self-hosted/multi-Hub 拓扑**: 默认 per-instance
  client: 每个自托管 Hub 用自己注册的 client+
  secret, secret 只进该实例 env. **共享 confidential
  secret 永不随用户 Hub 安装包/镜像分发.**
  central broker (中央代理换 token) 是另一拓扑,
  须另立设计+预审 (broker 见到的 code/token/
  sub 边界, 租户隔离, 故障域), 本文件不预设采用.
  多 Hub 同一用户身份靠同一 IdP sub 各自建行
  (C4 cross-tenant 口径), 不跨 Hub 同步 session.
- **token-endpoint auth method 钉死**: 每 provider
  配置显式声明 `token_endpoint_auth_method`
  (`client_secret_basic` / `client_secret_post` /
  `none`+PKCE public client), 与 IdP 登记一致,
  运行时不自动降级/试探其他方法; 不匹配 fail
  closed. confidential client secret 只 Hub env.
- **waitlist/approval 状态明示**: ChatGPT 登录以
  OpenAI 官方 OIDC 正式开放且可注册为前提; 当前
  状态 UNKNOWN (未核实开放/审核要求), 未申请
  waitlist, 不注册不承诺时间. 未获 client 前
  provider 保持未配置 (start 拒), 不得用 ChatGPT
  网页 cookie/Codex 登录态/API key 冒充登录.

## C7 scope / 审计 / 日志

| scope | 用途 |
|---|---|
| openid | 身份主体 sub, 必需 |
| email | 打码展示, 非身份键 |
| profile | 名称/头像展示 |

不申请数据 scope (属平面2 单独授权), 不申请
offline_access/plan scope. 新增 scope 先补本表并
重走预审. granted scope 回读校验, 超集拒建 session.

- 审计: 登录成功/失败/pending/批准/拒绝/解绑/
  rebind/session 撤销/secret 切换/legacy rekey 全
  审计, 只记 tenant/provider/account_ref_hash 前缀/
  action/result/时间. secret 切换沿用 oauth-plan
  C7 双读窗口口径. 审计失败不挡解绑/撤销.
- **日志无原文**: callback/start/exchange 日志与
  代理日志 query 脱敏, 不记 code/state/nonce/
  token/secret/session/exchange 原文 (只记结果码
  与 hash 前缀); `/auth/*` no-store/no-referrer.

## C8 负例矩阵 / 文档对照

### 负例 pin 矩阵 (已落 tests/test_login_identity.py, 命名逐字)

| # | 负例 | 未来测试名 |
|---|---|---|
| 1 | state 重放 | test_login_state_replay_refused |
| 2 | nonce 重放/不匹配 | test_login_nonce_replay_refused |
| 3 | callback 无 cookie / cookie 不匹配 (other-party completion) | test_login_callback_without_cookie_refused |
| 4 | exchange code 重放 | test_login_exchange_replay_refused |
| 5 | 其他桌面换 session (指纹不符) | test_login_exchange_other_desktop_refused |
| 6 | login-CSRF / session-fixation | test_login_csrf_and_fixation_refused |
| 7 | link 无已登录 session | test_login_link_requires_session |
| 8 | aud 数组不含本 client / 多 aud 缺 azp / azp 不符 | test_id_token_aud_array_azp_refused |
| 9 | id_token 过期 (超 60s skew) | test_id_token_expired_refused |
| 10 | 坏签名/错 iss/nonce, JWKS 未知 kid | test_id_token_bad_signature_refused; test_jwks_unknown_kid_fail_closed |
| 11 | email 未验证关联已有账号 | test_unverified_email_no_association |
| 12 | cross-tenant 同 sub 串扰 | test_cross_tenant_same_sub_isolated |
| 13 | identity/connector callback 串话 | test_identity_connector_callback_crosstalk_refused |
| 14 | 未配置 provider start | test_login_unconfigured_start_refused |
| 15 | 未知 sub 成 owner / 邮箱相同授角色 | test_unknown_sub_pending_no_tenant; test_email_match_does_not_grant_owner |
| 16 | 日志含 code/state/token/secret/session/exchange | test_login_logs_no_code_state_token_secret |
| 17 | 三平面凭据互调 | test_login_session_cannot_get_connector_token; test_connector_token_cannot_create_session; test_agent_key_cannot_login_owner |
| 18 | token 落存 / secret 进客户端 | test_login_tokens_never_persisted; test_login_secret_not_in_client_artifacts |
| 19 | scope 超集 | test_login_scope_ceiling; test_login_granted_superset_refused |
| 20 | legacy rekey 冲突自动合并 | test_legacy_hash_rekey_conflict_pending |
| 21 | unlink 后旧 session 仍可用 | test_unlink_revokes_sessions |
| 22 | redirect_uri 不逐字匹配 | test_login_redirect_mismatch_refused |

### 文档对照清单 (实现 PR 同步, 漏一处不验收)

| 处 | 改什么 |
|---|---|
| docs/google-login.md | 本机换 token/不验签名/secret 进包/SHA-256(sub) 口径改本文 C1/C3/C5; 身份绑定段对齐 C4 |
| docs/chatgpt-codex-connect.md | 明示成员接入 (平面3) 不是 ChatGPT 登录 (平面1), 互链本文 |
| docs/oauth-plan.md | 平面2/平面1 分界 + identity 不复用 oauth_bindings 互链 |
| docs/connection-taxonomy.md | 登录身份归类与"已连接"计数排除登录 |
| 客户端文案 | 登录/连接按钮与未配置文案按 C1/C6 |

## 实现对照 (PR #486, wuse review 6530394895 八阻断)

- 桌面证明: POST /auth/login/challenge 下发一次性
  challenge (TTL 120s, 只存 hash, 绑 purpose/provider/
  intent, start 另绑 tenant, exchange 另绑 exchange
  code hash); start/exchange 验签后原子消费, 重放/
  过期/跨 purpose/provider/intent/tenant 一律拒.
- 批准: POST /auth/login/approve 与 GET
  /auth/login/pending 只认 tenant_admin session
  (auth_kind=session), tenant/agent key 与 member
  session 403; approve 只批未分配或本 tenant 的
  pending, role 只许 tenant_admin (tenant_member 在全 Hub member 授权落地前不可授, 否则 session 与 admin 等权 B-MEMBER-ADMIN-EQUIVALENT),
  跨 tenant pending 不可见不可批.
- link/exchange: exchange code 钉事务 tenant; link
  exchange 不发 session (linked/pending); login
  exchange 多 tenant approved 且未钉 tenant 拒
  ambiguous, 钉了选该 tenant, role 为空拒不默认
  admin. link 回调只动 session tenant 行, 别 tenant
  approved 行不动, 本 tenant 无行则新建 pending.
- legacy rekey: 只 google_identity, 单行才原子
  rekey 保 tenant/role, 多行/冲突转 pending 不合并,
  tombstone 先查, 窗口 env
  OCTOPUS_LOGIN_LEGACY_REKEY_UNTIL (epoch, 未设/过期
  不 rekey), ChatGPT 同 sub 不能认领 Google legacy.
- redirect_uri 逐字: https 稳定域名, 拒 IP literal/
  localhost/userinfo/fragment/query/非 443 端口,
  path 必须恰 /auth/login/{provider}/callback.
- 接线: emergency-stop 拒 challenge/start/callback/
  exchange/approve; /auth/login/* 全部响应 (含错误/
  中间件拒绝) 带 Cache-Control no-store +
  Referrer-Policy no-referrer, callback 结束清事务
  cookie; start 时 stale session 在 login intent
  忽略, link intent 拒. 审计走 observability,
  只记 provider/result/ref 前缀, 审计失败不挡主流程.
- 边界类型: 非字符串字段/非对象 claims/header/JWK
  变体一律 4xx 拒绝不 500; exp/iat 必填数值,
  JWKS 缓存 TTL 3600s.
- link/approve/pending 的 cookie 写走现有 session
  CSRF triple (Origin/Host + CSRF header), 不另开例外.
- 客户端文案: 现有 flutter 登录页是旧本机 Google
  流程, 尚无客户端代码调用 /auth/login/*, 故本 PR
  不改客户端文案; 客户端接入 PR 须按 C1/C6 分开
  "使用 Google/ChatGPT 登录" 与连接器/成员按钮,
  未配置 provider 灰显并明示未配置.

## UNKNOWN

- ChatGPT/OpenAI 官方登录开放/注册/审核/waitlist
  状态: 未核实, 未申请, 不注册不承诺.
- 真机 Google/ChatGPT 登录全流程: 未实测.
- central broker 拓扑: 未设计, 采用须另走预审.
