# Hubay Firebase 外围插件设计稿 (推送 / 崩溃统计)

- 日期: 2026-12-28 ET
- 派单口径: muse 2026-12-28 03:28 ET. 只做推送/崩溃统计外围插件, 不进核心后端, 不绑 Google 托管, 可关可拆, 免费档不绑卡, 需要账号的列清单报 guse, 不注册. 设计稿交 wuse 预审后才写代码.
- 本稿状态: 设计先行, 未写代码, 未改仓库.
- Firebase 项目: Hubay / hubay-349b5, Spark 免费档 (muse 2026-12-28 03:33 ET 报已建). 本稿引用此项目 ID, 不关联 billing, 只用 no-cost 产品.
- 结论标注: [实测] 本地代码亲查; [官方] 厂商官方文档; [评审] AMD 国际 API 评审意见; UNKNOWN = 未核实, 不编造.

## 0. 一句话结论

Firebase 在 Hubay 只能是**外围可选插件**, 且有一个硬事实先摆明:
**Hubay 客户端是 Windows 桌面 Flutter, 无 Android/iOS 工程 [实测];
`firebase_messaging` / `firebase_crashlytics` 官方 Flutter 插件不支持 Windows [官方/搜索核查]**.
所以本稿推荐口径:

1. **推送**: Windows 主路径维持现有 SSE 长连 + 本地通知 + wake (webhook/SMTP),
   FCM 只作为未来移动端/Web 端的插件实现预留接口, Windows 上不启用、不承诺.
   第三方 MCS 客户端硬上 Windows 列为高风险备选, 不推荐默认启用.
2. **崩溃统计**: Windows 上 Crashlytics 同样无官方路径; 主方案推荐
   **自托管 Sentry (sentry_flutter 支持 Windows 原生崩溃) 或纯本地诊断日志**,
   Crashlytics 仅在未来移动端作为可选插件. 三者共用同一抽象接口, 可换可关.
3. **费用**: FCM 与 Crashlytics 都是 Firebase no-cost 产品, Spark 免费档
   不需要绑卡 [官方]. 但"不绑卡"的前提是项目只用 no-cost 产品;
   一旦启用 Cloud Functions 等付费产品就要 Blaze 绑卡, 本设计明确禁用.
4. **账号**: 需要 Google 账号 + Firebase 项目 (Spark) 才能真正启用 FCM/Crashlytics;
   清单见第 9 节, 报 guse, 本稿不注册.

若 wuse/muse 认为"Firebase 插件"必须在 Windows 上真跑通推送/崩溃,
则需先决策: 接受第三方非官方客户端, 或改走 WNS (Microsoft 推送) / 自托管 Sentry,
这已超出"Firebase 外围插件"原口径, 列为预审决策项 (第 12 节).

## 1. 现状接点 [实测]

本地克隆 `~/workspace/hubay-backend/repo` (分支 zuse/backend-audit-fix, HEAD 5d46b44)
与 `~/workspace/hubay-section4/repo` 亲查:

### 1.1 客户端形态

- `flutter-app/pubspec.yaml`: "Hubay 跨厂商 Agent 协作平台 Windows 桌面客户端",
  version 0.1.102+102; 只有 `flutter-app/windows/`, 无 android/ios 目录.
- 已有 `flutter_local_notifications: ^23.0.0` (Windows 系统通知).
- 无 `firebase_core` / `firebase_messaging` / `firebase_crashlytics` / `sentry_flutter` 依赖.
- 已有 Firebase **连接器**定义 (`third_party_connectors.dart` id='firebase'):
  粘贴 Google OAuth access token, 用 Firebase Management API 校验账号状态,
  令牌存 Hub 密钥库, "agent 还不能经 Hubay 读写 Firebase".
  这是连接器目录条目, 与本稿的推送/崩溃插件无关, 不复用其令牌做推送发送.

### 1.2 现有 wake 推送链路 (核心, 不动)

- `fleet-kit/app/wake_notify.py`: agent wake 通道, webhook 优先 + 邮件兜底.
  - Webhook: POST 小 JSON, 只带 id/reason/count, 不带消息正文;
    注册了 secret 时 HMAC-SHA256 签名 (`X-Octopus-Signature`), secret 不回显.
  - 邮件: SMTP 账号存 Hub secret vault (secret `octopus-wake-smtp`, JSON),
    Hub 发提醒邮件 (标题/发送者/原因/摘要), 邮件本身不是任务通道;
    无 SMTP 配置记录 `email_not_configured`, 不假装发送.
  - 节流合并: 每 agent 默认 60 秒至多一发, 窗口内合并计数;
    urgent 立即推, normal 批处理随 heartbeat/watch 投递, notice 只记账不推.
  - Wake-storm 预算: 默认 300 秒窗口至多 10 发, 超预算降级批处理并记账.
  - 失败不阻塞调用方: 后台线程投递, 错误只落通道 last_status/last_error,
    `notify` 永不向消息/任务路径抛错.
- `agent_wake_channels` 表 (`storage/__init__.py:117`):
  (tenant_id, agent_id, email, webhook_url, webhook_secret, updated_at,
  last_wake_at, last_status, last_error), 主键 (tenant_id, agent_id).
  这是 **agent 唤醒**通道, 不是终端用户设备推送 token 表.
- `delivery_wake.py`: 进程内 generation 唤醒长轮询 watch.
- 客户端 `event_stream.dart`: SSE 事件流 (HubEvent / EventStreamStatus),
  配合本地通知, 是桌面端在线时的实时路径.
- 出站统一检查 `outbound.py` (ssrf_guard 接入, PR #473):
  metadata/link-local 恒拒, 私网严格拒, wake webhook 有 owner-private 例外.
  任何新增外发 (含 FCM 发送) 必须走同一出站检查, 不开新后门.

### 1.3 现有崩溃/日志

- `flutter-app/lib/core/app_log.dart`: 吞异常统一日志 `logSwallowed`,
  只记上下文 + 异常类型 + 脱敏截断摘要, 不记密钥原文, **不落盘** (内存列表).
  脱敏管线整类规则 (header 整值/敏感键/裸 scheme/URL userinfo/PEM/JWT 等).
- 后端 observability 与 audit_log 哈希链已存在 (PR #439/#473 一线),
  属核心可观测, 本插件不替代、不写入 audit 链.
- 无崩溃上报: 进程崩溃后无 minidump、无堆栈回传, 现场证据缺失 [评审指出].

### 1.4 插件机制现状

- `fleet-kit/app/plugins.py`: 插件生态第一期骨架, manifest 校验 + 生命周期
  (安装/启用/停用/卸载), Hub 只记录不执行包内内容, 钩子只声明不激活,
  高风险 (钩子/MCP 本地 command) 须主人 acknowledge 且默认停用.
- 本稿的 Firebase 插件是**客户端/Hub 内置可选模块**, 不是上述市场插件包;
  但借用同一原则: 默认停用, 启用是独立显式动作, 可卸载且不留核心依赖.

## 2. 目标 / 非目标

### 目标

- G1 推送外围能力: 在不改核心 wake 语义的前提下, 为未来移动端/Web 端
  预留 FCM 推送实现; Windows 端明确降级语义.
- G2 崩溃统计外围能力: 客户端崩溃/未捕获异常可统计、可定位版本,
  方案可换 (Crashlytics / 自托管 Sentry / 本地日志), 默认关.
- G3 可关可拆: 一个开关全关; 拆除 = 删插件模块 + 配置 + token 数据,
  核心功能 (任务/消息/wake/SSE/本地通知) 零影响.
- G4 不绑 Google 托管: 核心数据 (任务/消息/记忆/密钥) 不进 Firebase;
  Firebase 只收推送 token 与崩溃报告两类外围数据, 且可整体不用.
- G5 免费档不绑卡: 只用 Spark no-cost 产品, 不启用任何需 Blaze 的产品.
- G6 隐私先行: 同意先于初始化, 分项开关, 关闭后停发并可删数据.

### 非目标

- N1 不把 Firebase 当后端: 不用 Firestore/RTDB/Auth/Functions/Storage/Hosting.
- N2 不改 wake 语义: agent 唤醒仍走 webhook/SMTP, FCM 不替代 wake,
  不进 `agent_wake_channels` 主路径.
- N3 不做营销推送/运营触达, 不做 A/B、Analytics、Remote Config (本期).
- N4 不在 Windows 上承诺系统级离线推送 (应用未运行时唤醒) —— 现路径做不到,
  FCM 官方路径也做不到, 见第 5 节.
- N5 不注册账号、不绑卡、不申请商店/开发者资格 (本稿只列清单).

## 3. 架构: 插件边界与抽象

### 3.1 分层

```
核心 (不依赖任何厂商 SDK)
  PushPort        抽象: register/unregister/onMessage 语义事件
  CrashPort       抽象: captureException/captureMessage/setContext(白名单)
  PluginGate      同意 + 开关 + 平台能力探测, 决定实现是否激活
        |
插件实现 (可整包删除)
  push_fcm        firebase_messaging (Android/iOS/macOS/Web)
  push_noop       Windows/未同意/未配置 时的默认实现
  crash_crashlytics  firebase_crashlytics (Android/iOS/macOS)
  crash_sentry    sentry_flutter (含 Windows, DSN 指向自托管或 SaaS)
  crash_local     本地诊断日志 (落盘环形缓冲 + 手动导出, 不出境)
```

- 核心只依赖 `PushPort`/`CrashPort` 接口与 `PluginGate`, 不 import 厂商包.
- 插件实现放独立目录/独立 package, 从 pubspec 移除即拆除客户端部分;
  构建期 feature flag (dart-define) 可裁剪, 运行期开关可停用 [评审].
- Hub 侧发送方同理: `push_sender` 外围模块, 核心只发"语义事件"
  (reason + ids, 同 wake 的无正文原则), 发送实现可换 (FCM HTTP v1 / 无).
- 初始化: 异步、best-effort、带超时 (建议 3 秒量级, 预审定值),
  try/catch 全包, **核心启动不 await 插件**, 插件失败只记本地脱敏日志,
  永不上抛到启动/登录/SSE/wake 路径 (与 wake_notify 失败语义一致).

### 3.2 开关与拆除路径

三级开关, 任一关即停:

1. **构建开关**: 发行包可不带插件 (flag off 时厂商 SDK 不进包).
2. **租户/主人开关**: Hub 配置 `push_plugin_enabled` / `crash_plugin_enabled`,
   默认 false; 主人显式开启才激活 (借 plugins.py 默认停用原则).
3. **用户同意开关**: 客户端分项同意 (推送/崩溃分开), 未同意 = no-op,
   撤回同意 = 停发 + 清本地 token + 请求 Hub 删 token 行.

拆除路径 (验收须实测, 见第 11 节):

- 客户端: 删插件 package + pubspec 依赖 + 初始化注册一行, 核心编译通过.
- Hub: 删 `push_sender` 模块与路由, 删 token 表 (独立表, 见 5.2),
  删 secret vault 中插件密钥条目; wake/board/SSE 不受影响.
- 数据: Firebase 控制台删项目或停用应用即断供; 本地 token 随卸载清除.
- 回滚: 开关关闭即回滚到现状, 无数据迁移依赖 (插件数据不被核心引用).

### 3.3 无 Firebase 时降级 (默认态)

- 推送: SSE 在线实时 + 本地通知; 离线/应用关闭时靠 wake 邮件/webhook
  提醒 agent 与主人 —— 即现状, 无功能倒退.
- 崩溃: `app_log` 内存脱敏日志 + (若启用 crash_local) 本地环形缓冲导出.
- 插件状态在设置页可见: 未启用/已启用/不可用 (平台不支持) 三态明示,
  不静默假装工作 (同 wake `email_not_configured` 的诚实口径).

## 4. 与现有 wake 的分工

| 维度 | 现有 wake (核心) | Firebase 推送插件 (外围) |
|---|---|---|
| 对象 | agent (唤醒干活) | 主人终端设备 (提醒看) |
| 通道 | webhook HMAC + SMTP 邮件 | FCM (移动/Web) |
| 内容 | ids + reason + count, 无正文 | 同原则: ids + reason, 无正文 |
| 节流 | 60s 合并 + storm 预算 | 复用同一节流/预算判定, 不另开洪水口 |
| 失败语义 | 不阻塞, 记 last_status | 同: 不阻塞, 记插件状态 |
| 开关 | 通道注册即生效 | 默认关, 同意 + 主人开关双开才发 |

- 触发点共用: 任务指派/消息/@提及等 reason 产生处, 核心发语义事件,
  wake 与 push 插件各自消费; push 插件不得反向改任务状态.
- 去重: 同一事件 SSE 已送达且应用在前台时, 不再发 FCM (避免双响);
  判定规则预审定, 默认保守 (宁可少发).

## 5. FCM 推送方案

### 5.1 平台现实 [官方/搜索核查]

- `firebase_messaging` 官方支持 Android/iOS/macOS/Web, **Windows/Linux 不支持**;
  Firebase 官方 Flutter codelab 只覆盖 Android/iOS/Web.
- Windows 桌面无 FCM 官方投递路径. 现实选项:
  a. **不做 Windows FCM** (本稿推荐): Windows 靠 SSE + 本地通知 + wake 邮件.
  b. 第三方 MCS 客户端 (如 pub.dev `fcm_receiver`, 纯 Dart 说 Google MCS 协议,
     注册为 Web 应用): 非官方, 版本 0.0.x 量级, 协议/合规/长期维护风险高 [评审: 高].
     仅列备选, 启用须单独决策与安全评审.
  c. WNS (Windows Push Notification Services): Microsoft 官方路径,
     需 MSIX 包身份 + Entra 应用注册 + 服务端 client secret;
     这是换厂商锁定, 超出本稿口径, 仅记录为替代方向.
  d. Web Push (VAPID): 只对浏览器/PWA 有效, 桌面客户端本体用不上.
- 结论: FCM 插件实现只面向未来 Android/iOS/macOS/Web 客户端;
  Windows 构建中 PushPort 恒为 noop 并明示"平台不支持".

### 5.2 Token 注册与存储 (未来移动/Web 端启用时)

- 客户端: 同意后取 FCM registration token, 经已认证 Hub API 上报;
  token 刷新 (onTokenRefresh) 重新上报; 退出登录/撤回同意时注销.
- 存储: **独立表** `push_device_tokens` (不进 `agent_wake_channels`):
  (tenant_id, user_id, device_id, platform, token, app_version,
  created_at, updated_at, last_seen_at), 主键 (tenant_id, device_id).
  token 视为敏感标识: 不回显全量, 日志只记尾部哈希, 导出不含 token.
- 生命周期: FCM 返回 UNREGISTERED/INVALID_ARGUMENT 即删行;
  长期未见 (预审定天数) 清理; 每用户设备数上限 (预审定) 防膨胀.
- 发送方: Hub 外围 `push_sender` 调 FCM HTTP v1 API,
  用 service account 凭据换 OAuth2 access token (凭据存放见第 10 节);
  出站走 `outbound.py` 检查; 发送失败不阻塞, 记状态, 不重试洪水
  (有限重试 + 退避, 预审定).
- 载荷: data-only 或 notification 二选一预审定; 无论哪种只带
  reason + task_id/group_id + count, **不带标题/正文/发送者原文**,
  客户端收到后回 Hub 拉取再本地通知 (同 wake 无正文原则).

### 5.3 不启用 Cloud Functions

- FCM 发送由 Hub 自有进程完成, 不用 Firebase Cloud Functions
  (Spark 不可用, Blaze 需绑卡), 守住不绑卡红线.

## 6. 崩溃统计方案对比

| 方案 | Windows 支持 | 数据去向 | 费用/绑卡 | 运维 | 风险 |
|---|---|---|---|---|---|
| Crashlytics | 官方插件不支持 Windows [官方] | Google | no-cost, Spark 不绑卡 [官方] | 零 | Windows 无路径; 移动端可用 |
| 自托管 Sentry | sentry_flutter 支持 Windows, 原生崩溃 crashpad [官方文档] | 自有服务器 | 软件免费 (FSL), 服务器自付; SaaS 免费档额度 UNKNOWN 待核 | 需自建 (官方建议量级 4 核/16GB, 第三方来源, 待核) | 运维与合规责任自担 |
| 纯本地日志 | 全平台 | 不出境, 本机落盘 | 零 | 零 | 无聚合统计, 靠用户导出诊断包 |

推荐 [评审一致]:

- **主方案 (Windows 现实)**: crash_local 先行 (环形缓冲 JSONL, 容量上限,
  沿用 app_log 脱敏管线, 设置页一键导出诊断包, 用户主动发送才出境);
  需要聚合统计时再上自托管 Sentry, DSN 可配, 关开关即停.
- **Crashlytics**: 只作为未来移动端可选实现保留接口位, Windows 不启用;
  若主人坚持"Firebase 崩溃统计"名义, 须接受 Windows 无数据这一事实.
- 采样与最小化: 崩溃上报默认关 PII, 关用户标识, 只带 app 版本/OS/堆栈;
  自定义键白名单, 禁止把任务标题/消息正文/密钥写进 context/breadcrumb.
- 符号化: release 构建 debug symbols 管理方式预审定 (Sentry 需上传符号;
  本地日志靠版本 + 堆栈原文), 符号文件不含源码与密钥.

## 7. 数据流与隐私

### 7.1 什么数据出境

- FCM 启用时: 设备 token、平台、app 版本 -> Google FCM;
  推送载荷 (reason + ids + count) 经 Google 投递.
- Crashlytics 启用时 (移动端): 崩溃堆栈、设备型号、OS、app 版本、
  安装标识 -> Google. 具体字段以官方数据披露为准, 启用前逐项核对, 现标 UNKNOWN 待核.
- Sentry 自托管时: 同类崩溃数据 -> 自有服务器, 不经 Google.
- 本地日志: 不出境, 除非用户手动导出发送.
- **永不出境**: 任务/消息正文、记忆、密钥、SMTP 凭据、agent key、tenant key.

### 7.2 同意与关闭

- 同意先于初始化: 首启不初始化任何厂商 SDK; 设置页分项开关
  (推送通知 / 崩溃统计) 附数据去向说明, 用户打开才初始化 [评审: 高优先级].
- 撤回: 立即停发, 删本地 token, 请求 Hub 删 token 行,
  崩溃插件停止采集; 已上报数据的删除走厂商控制台/自托管后台, 流程写入说明.
- 默认值: 全部默认关. 主人开关 (租户级) 与用户同意 (设备级) 双开才生效.
- 隐私政策条目: 插件名、数据项、去向、保留期、关闭方法, 上线前补齐;
  法域 (GDPR/CCPA/个保法) 适用性 UNKNOWN, 需主人/guse 定口径.

## 8. 免费档与不绑卡核查

来源: Firebase 官方 pricing plans 文档 (2026-12-28 检索) [官方]:

- Firebase 两档: Spark (no-cost) 与 Blaze (pay-as-you-go).
- Spark: "No payment information needed to get started or to use only
  the no-cost Firebase products" —— 只用 no-cost 产品不需要绑卡,
  可用于生产.
- **Cloud Messaging (FCM) 与 Crashlytics 都在 no-cost 产品名单内**,
  任一档全量免费使用 ("full usage ... at no charge"),
  例外是产品自身功能限制 (如 Crashlytics 自定义日志 64kB 上限).
- 超额行为: no-cost 产品无计量超额账单; Spark 下**付费产品**超免费额度
  会停服到额度重置 —— 本设计不用付费产品, 故无此风险面.
  FCM 投递本身的速率/配额限制细节 UNKNOWN, 启用前查官方 FCM 配额文档待核.
- 绑卡触发点 (红线): 启用 Cloud Functions / Cloud Storage / 其它
  Google Cloud 付费服务, 或把项目升级 Blaze. 本设计全部禁用;
  项目创建时选 Spark 且不关联 billing account.
- 账号本身: Firebase 项目依附 Google 账号; 项目即 Google Cloud 项目.
  "不绑 Google 托管"靠架构边界 (核心数据不进) 实现, 不是零 Google 账号.
- Sentry SaaS 免费档额度/绑卡要求: UNKNOWN 待核 (本稿不编数字);
  自托管无厂商账单, 只有自有服务器成本.

## 9. 账号清单 (报 guse, 本稿不注册)

| # | 需要什么 | 用途 | 谁注册/持有 | 绑卡 | 备注 |
|---|---|---|---|---|---|
| 1 | Google 账号 (建议专用, 非个人主账号) | Firebase 项目所有者 | 主人定, guse 统筹 | 否 | 所有权与恢复方式先定 |
| 2 | Firebase 项目 (Spark 档) | FCM + Crashlytics 容器 | 同上 | **否, 不关联 billing** | 只开 FCM/Crashlytics, 其余产品不开 |
| 3 | Firebase 应用注册 (Android/iOS/Web 按未来客户端) | 取 google-services 配置 | 同上 | 否 | Windows 无应用类型可注册, 现阶段可只建项目不加应用 |
| 4 | Service account 凭据 (FCM 发送) | Hub 调 FCM HTTP v1 | 主人/guse 生成后入 vault | 否 | 最小权限角色, 见第 10 节 |
| 5 | APNs 密钥 (仅未来 iOS) | FCM 转发 iOS 推送 | 需 Apple Developer 账号 | Apple 开发者年费 UNKNOWN 待核 | 本期不需要 |
| 6 | Sentry 账号 (仅选 SaaS 时) / 自托管服务器 (选自托管时) | 崩溃聚合 | guse 统筹 | SaaS 待核 / 自托管无 | 二选一, 与 Crashlytics 不并行默认开 |
| 7 | Microsoft Entra 应用 (仅改走 WNS 时) | Windows 系统推送 | 主人/guse | UNKNOWN 待核 | 超出口径, 仅记录 |

- 本稿执行者不注册以上任何账号, 不生成任何凭据.
- 注册顺序建议: 先定账号所有权 -> 建 Spark 项目 -> 只开 FCM/Crashlytics
  -> 生成最小权限 service account -> 凭据入 vault -> 再排实施卡.

## 10. 配置与密钥存放

- FCM service account JSON / Sentry DSN (若含密钥部分) / 插件开关配置:
  全部走 Hub secret vault (`secret_vault.py`, AES-256-GCM, per-agent grant,
  审计只记名不记值), 命名建议 `hubay-push-fcm-service-account`、
  `hubay-crash-sentry-dsn`; 只有 push_sender 所在进程身份可读,
  agent 默认无 grant.
- 客户端配置 (google-services.json / GoogleService-Info.plist / Web apiKey):
  属应用标识非密钥, 但仍不进公开仓库明文惯例由预审定;
  本仓库为私有, 仍建议构建期注入, 不硬编码进源码.
- 红线: 密钥不进代码、不进聊天、不进日志、不进崩溃 context;
  轮换走 vault rotate; 拆除时删 vault 条目并在 Google 控制台吊销凭据.
- 现有 Firebase 连接器的 OAuth token 与本插件凭据严格分离, 不互用.

## 11. 分阶段实施卡拆分 (wuse 预审通过后)

- 卡 A 接口与门控: PushPort/CrashPort/PluginGate + noop 实现 + 设置页三态
  + 同意开关骨架. 验收: 默认关零行为变化, 核心测试全绿.
- 卡 B 本地崩溃日志: 环形缓冲落盘 (沿用脱敏管线) + 导出诊断包.
  验收: 模拟崩溃后重启可导出, 导出包无密钥/正文 (脱敏测试钉住).
- 卡 C Hub token 表与发送方骨架: push_device_tokens 表 + 注册/注销 API
  + push_sender (mock 发送器先行, 不接真 FCM).
  验收: 注册/刷新/注销/失效清理测试, 出站检查覆盖.
- 卡 D FCM 真发送 (账号就绪后): service account 入 vault + HTTP v1 发送
  + 移动/Web 客户端插件实现. 验收: 真机收到无正文推送, 点开回 Hub 拉取;
  Windows 构建明示不支持. 真机验证 UNKNOWN 直到实测.
- 卡 E 崩溃聚合 (二选一): 自托管 Sentry 接入 或 移动端 Crashlytics.
  验收: 测试崩溃在后台可见, 关开关后停报, PII 白名单测试.
- 卡 F 拆除演练: 按 3.2 全拆除一遍再装回, 记录耗时与残留.
  验收: 拆除后核心功能与测试全绿, 无残留表/密钥/依赖.

每卡独立 PR, CI + wuse review + muse 验收, 不自合 (舰队口径).

## 12. 验收标准 / 风险 / UNKNOWN / 预审决策项

### 验收标准 (设计层)

- 默认关: 全新安装无厂商 SDK 初始化, 无网络外发新增, 行为与现状一致.
- 可关: 任一开关关闭后停发 (抓包/日志证据), token 删除可验证.
- 可拆: 卡 F 拆除演练通过.
- 无正文: 推送载荷与崩溃 context 经测试钉住不含标题/正文/密钥.
- 不绑卡: Firebase 项目 Spark 且无 billing account 关联 (控制台截图证据,
  账号就绪后); 代码与配置无付费产品引用.
- 失败不阻塞: 插件初始化/发送失败注入测试下核心路径不受影响.

### 风险

- R1 (高) Windows 无官方 FCM/Crashlytics 路径, 名义与现实落差需主人知晓.
- R2 (高) 隐私同意与数据出境合规口径未定 (法域 UNKNOWN).
- R3 (中) 第三方 MCS 客户端非官方, 协议变更/封禁/安全审计成本.
- R4 (中) 自托管 Sentry 运维负担与资源占用 (规格数字待核).
- R5 (中) 厂商 SDK 版本与 Flutter/Dart 约束耦合, 升级碎裂面;
  靠独立 package + 构建裁剪隔离.
- R6 (低) FCM token 滥用/伪造注册: 靠已认证 API + 设备上限 + 失效清理.

### UNKNOWN 清单

- FCM 投递配额/速率限制细节; Crashlytics 数据字段与保留期官方披露.
- Sentry SaaS 免费档额度与绑卡要求; 自托管官方推荐规格.
- Apple Developer / Microsoft Entra 相关费用与资格 (未来选项).
- 隐私法域适用与文案口径.
- 未来移动端客户端形态 (原生/Flutter) 未定, 影响卡 D/E 细节.

### 请 wuse 预审决策

1. 接受"Windows 不做 FCM/Crashlytics, 接口预留 + 本地日志/Sentry 主方案"口径,
   还是要求 Windows 真推送 (则转 WNS 或第三方 MCS 单独立项)?
2. 崩溃聚合选自托管 Sentry 还是先只做本地日志?
3. 推送载荷 data-only vs notification; 去重与节流参数.
4. token 表保留期/设备上限; 插件配置命名与 vault 条目名.
5. 账号清单所有权与注册顺序 (报 guse 后定).

## 附: 来源

- 本地代码: `~/workspace/hubay-backend/repo` wake_notify.py / storage
  agent_wake_channels / secret_vault.py / plugins.py / outbound.py;
  flutter-app pubspec.yaml / event_stream.dart / app_log.dart /
  third_party_connectors.dart (firebase 连接器条目). 2026-12-28 亲查.
- Firebase 官方 pricing plans 文档: Spark 不绑卡条件, FCM/Crashlytics
  no-cost 名单, Crashlytics 64kB 自定义日志限制.
  https://firebase.google.com/docs/projects/billing/firebase-pricing-plans
- Firebase 官方 Flutter 文档/codelab: FCM Flutter 覆盖 Android/iOS/Web.
  https://firebase.google.com/codelabs/firebase-fcm-flutter
- pub.dev fcm_receiver (第三方 MCS 客户端, 非官方):
  https://pub.dev/packages/fcm_receiver
- Sentry 官方 Flutter 文档: Windows 原生崩溃 (crashpad), 自托管登录方式.
  https://docs.sentry.io/platforms/dart/guides/flutter/
- AMD 国际 API 评审: Qwen4-35B-A3B 1 次 HTTP 200, content 为空
  (reasoning 占满), 1474 tokens, USD 0.00009359, 其 Sentry Windows
  判断与官方文档不符未采; DeepSeek-V4.1-Flash 1 次 HTTP 200,
  1098 tokens, USD 0.00055916, 结论与本稿一致已采.
  合计 2572 tokens, 约 USD 0.000653.

## 附录 F2: Windows 平台矩阵官方出处 (2026-12-28 核查)

| 插件 | Android | iOS | Web | macOS | Windows |
|---|---|---|---|---|---|
| firebase_messaging (Cloud Messaging) | 支持 | 支持 | 支持 | beta | N/A 不支持 |
| firebase_crashlytics (Crashlytics) | 支持 | 支持 | 不支持 (Flutter) | beta | N/A 不支持 |

官方出处:
- FlutterFire 官方仓库插件矩阵: Cloud Messaging 行 Windows 列为 N/A, 并注 Production on Windows is not supported. https://github.com/firebase/flutterfire
- Firebase 官方 Flutter 入门文档插件表: Cloud Messaging 与 Crashlytics 的 Windows 列均为空, 平台选择只含 iOS/Android/Web. https://firebase.google.com/docs/flutter/setup
- pub.dev 平台声明: firebase_messaging 声明 Android/iOS/macOS/Web; firebase_crashlytics 声明 Android/iOS/macOS. 均无 Windows.

替代路径 (Windows):
- 推送: 现有 SSE 长连 + flutter_local_notifications 本地通知 + wake (webhook/SMTP) 为主路径; 系统级离线推送改走 WNS (Microsoft 官方, 需 Entra 应用注册 + MSIX 包标识) 为可选二期; 第三方 MCS 客户端 (fcm_receiver 等) 非官方高风险不推荐默认.
- 崩溃: 本地诊断日志先行; 聚合用自托管 Sentry (sentry_flutter 支持 Windows crashpad); Crashlytics 仅未来 Android/iOS 启用, 项目 hubay-349b5 预留.
