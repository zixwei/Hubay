# 额度适配器规格 + 3 试点 (quota adapter spec)

来源: Pulse (qunqin24/Pulse) ProviderProfile 声明式注册 +
reported-figures (2026-12-29 读原文调研, muse 验收 PASS, 主人批
按推荐顺序第二件)。只借声明契约, 不借抓 cookie/session/未公开
endpoint, 不搬单机单用户假设。实现: `fleet-kit/app/quota_adapters.py`,
测试: `fleet-kit/tests/test_quota_adapters.py`。真账号未测 UNKNOWN。

## 1. 声明门 (缺一不接入)

每服务一声明 `AdapterDeclaration`, 以下缺一/不合法即拒绝注册
(`validate_declaration` 逐项点名, `register` 抛错):

| 字段 | 口径 |
|---|---|
| `service` | 小写 slug, 注册表键 |
| `credential_source` | Hub vault 保留名 (HUB_ONLY_SECRETS), 凭据只走 vault, 不落明文/日志/URL, agent 不可读不可授权 |
| `credential_kind` | 封闭枚举 `api_key / management_key / oauth_token` |
| `access` | `read_only / read_write`; 额度适配器一律 read_only |
| `egress_domains` | 精确主机名清单, https only |
| `endpoint` | https URL 模板, 主机必须在 egress 清单内 |
| `failure_states` | 封闭枚举子集 (见第 3 节) |
| `figure_kind` | `reported` (服务商原报) 或 `estimated` (估算, 必须标注) |
| `source_grade` | `official_api / official_dashboard_export / authorized_connector / manual_verified / estimated / unknown` |
| `unit` / `reset_semantics` | remaining 单位与 reset_at 含义 (无重置写明 none) |
| `official_docs` | 官方文档 URL, 字段口径以此为准 |

## 2. 统一读数

每条 reading 必带: `remaining` (十进制字符串, 精确不浮点) /
`unit` / `reset_at` (ISO 或 null) / `fetched_at` (服务端抓取
时间) / `source_grade`, 外加 `service / status
(ok|exhausted|unknown) / figure_kind / failure_state / detail`
(detail 只放非敏感分项)。未知时 `remaining=null, status=unknown,
source_grade=unknown`, 永不显 0 冒充。估算只出现在 burn/ETA,
标 `figure_kind=estimated`, 不与原报 remaining 混。

## 3. 失败态 (封闭枚举)

`missing_credential` (vault 无凭据) / `missing_team_id` (xAI 缺
team_id) / `unauthorized` (401/403) / `rate_limited` (429) /
`provider_error` (其他非 200) / `network_error` (连接失败/重定向
拒绝) / `malformed_response` (200 但形状不对) / `unknown`。
失败一律 unknown 读数, 不拿旧数冒充新鲜, 不编数。出网走
`outbound.check_outbound_url` + `open_no_redirect`: 重定向即失败,
凭据永不跟到第二 origin。

## 4. Burn rate + ETA (估算, 标注)

`assess_burn(samples, remaining)`: 样本为调用方给的历史
`{fetched_at, remaining}` (上限 200), 消耗区间速率做 EWMA
(alpha 0.5/区间), 分 trailing 1h / 24h 两窗报
`burn_rate_1h_per_hour / burn_rate_24h_per_hour`; 充值/重置区间
(remaining 上升) 排除, 不算负消耗, reset 后新周期样本不与旧
周期混算 (上升区间即周期切换证据, EWMA 只吃切换后消耗区间);
样本不足速率/ETA 为 null
(未知, 不是 0)。ETA 优先 24h 速率: `eta_hours / eta_at`;
`recommend_switch=true` 当已耗尽或 ETA <= 24h, 只提示换替补,
不自动切号, 不重建额度账本, 不持久化样本。

## 5. 三试点 (官方只读接口, guse 评估)

| 服务 | 官方接口 | 凭据 (vault 保留名) | remaining 口径 | reset_at |
|---|---|---|---|---|
| Manus | GET `https://api.manus.ai/v2/usage.availableCredits` | API key, 头 `x-manus-api-key`, `hubay-quota-manus` | `total_credits` 权威可花余额 (credits), 分项进 detail | `next_refresh_time` 优先, 否则 `current_period_end` (Unix 秒字符串, "0"=无) |
| DeepSeek | GET `https://api.deepseek.com/user/balance` | API key Bearer, `hubay-quota-deepseek` | `balance_infos[]` 逐币种一条读数, `total_balance` 字符串, unit=CNY/USD 不合并; `is_available=false` 或 <=0 为 exhausted | null (预付无重置) |
| xAI | GET `https://management-api.x.ai/v1/billing/teams/{team_id}/prepaid/balance` | management key Bearer (与推理 key 分开) + team_id, vault 值 JSON `{management_key, team_id}`, `hubay-quota-xai` | `total.val` USD cents 账本符号 (PURCHASE 负/SPEND 正), remaining USD = `-total.val/100`; `changes[]` 不求和不重建账本 | null (预付无重置) |

官方出处 (2026-12-29 读原文):
Manus https://open.manus.im/docs/v2/usage.availableCredits ;
DeepSeek https://api-docs.deepseek.com/api/get-user-balance/ ;
xAI https://docs.grok.com/developers/rest-api-reference/management/billing
(xAI total 示例: 充值 -1000 -> total.val=-1000 -> remaining $10.00)。
没有 management key/team_id 时 xAI 标 UNKNOWN
(missing_credential/missing_team_id), 不编。真账号实测 UNKNOWN,
不靠声明宣称已通。

## 6. 接口

- `GET /dispatch/quota/adapters` (tenant): 声明清单 + configured
  (vault 是否已存, 只报名字不报值)。
- `POST /dispatch/quota/adapters/refresh` (tenant-admin, cookie
  矩阵已登记): body 可选 `{services: [...], history: {service:
  [samples]}}`; 返回 `{readings, burn, declarations}`。不持久化,
  不写 quota_sync 快照 (那条通路口径不变), 不发版门槛内。
