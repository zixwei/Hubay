# Hubay 文档地图

docs/ 全部 88 篇 Markdown 的分类索引。按读者任务分类, 状态以各篇原文状态行为准; 本图只标已知过期/待核项, 不替原文改状态。

入口外链: [WHITEPAPER.md](../WHITEPAPER.md) 总览 · [fleet-kit-docs/](../fleet-kit-docs/README.md) Fleet Kit 1.0 详解 (01-09) · [fleet-kit/README.md](../fleet-kit/README.md) 快速上手 · [fleet-kit/DEPLOY.md](../fleet-kit/DEPLOY.md) 部署 · [plugins/octopus/README.md](../plugins/octopus/README.md) 插件包。

## 1. 入门与总览

先读这组建立全局图景。

| 文档 | 标题 | 注意 |
|---|---|---|
| [ENVIRONMENT.md](ENVIRONMENT.md) | Stage 0 reference environment — frozen (plan v0.2.6 §23) | — |
| [architecture-multidevice.md](architecture-multidevice.md) | 多端互通版 Hubay 架构方案与分阶段改造清单 | — |
| [P0-FLEET.md](P0-FLEET.md) | P0 fleet coordination (`octopus/fleet`) | — |
| [decisions/2026-11-30-cross-platform.md](decisions/2026-11-30-cross-platform.md) | 跨平台架构决策 (2026-11-30) | — |

## 2. 连接 agent

把各家 agent 接上 Hubay: 先看统一模板, 再看各家差异。

| 文档 | 标题 | 注意 |
|---|---|---|
| [connect-agents.md](connect-agents.md) | 把 agent 连上 Hubay (多成员连接) | — |
| [connectable-agents.md](connectable-agents.md) | 可连接的 agent 接入 Hubay (统一模板与差异表) | — |
| [connection-taxonomy.md](connection-taxonomy.md) | Connection taxonomy (2026-12-18, owner decision) | — |
| [muse-connect.md](muse-connect.md) | Muse 连接 Hubay | — |
| [chatgpt-codex-connect.md](chatgpt-codex-connect.md) | ChatGPT 与 Codex 官方适配 | — |
| [grok-cursor-connect.md](grok-cursor-connect.md) | Grok / Grok Bot / Cursor 官方适配 | — |
| [aws-quick-connect.md](aws-quick-connect.md) | AWS Quick 官方适配 | — |
| [gemini-antigravity-connect.md](gemini-antigravity-connect.md) | Gemini 与 Antigravity 接入 Hubay | — |
| [gemini-bridge-runbook.md](gemini-bridge-runbook.md) | Hubay 云端 24/7 Gemini 桥接部署手册 | — |
| [agent-admin-scope.md](agent-admin-scope.md) | Agent admin scope: 舰队凭证执行租户管理员动作 | — |
| [deepseek-connect.md](deepseek-connect.md) | DeepSeek Harness 接入判定与 dsh 本体引导 | — |
| [hark-connect.md](hark-connect.md) | hark 接入 Hubay (远程 MCP) | — |
| [cue-connect.md](cue-connect.md) | Cue 与 Manus 接入 Hubay | — |
| [cue-octopus-webhook-verifier.md](cue-octopus-webhook-verifier.md) | Cue Hubay webhook 验签器 | — |
| [tunnel-connect.md](tunnel-connect.md) | 远程连接: 隧道连本地 Hub | — |
| [native-agent-audit.md](native-agent-audit.md) | 本体适配审计: ChatGPT / Codex / Grok / Grok Bot / Cursor | — |

## 3. 连接器、登录与账号

第三方服务连接器、OAuth 与登录身份。

| 文档 | 标题 | 注意 |
|---|---|---|
| [connectors-batch1-comms.md](connectors-batch1-comms.md) | 连接器第一批: 通讯 (2026-12-17 核查) | — |
| [connectors-mail.md](connectors-mail.md) | Gmail 邮箱连接器 | — |
| [connectors-youtube.md](connectors-youtube.md) | YouTube 连接器 (A类, 2026-12-27 ET) | — |
| [oauth-plan.md](oauth-plan.md) | Hubay 连接器 OAuth 引擎 + A类4家方案 (yuse, 2026-12-27 ET) | — |
| [oauth-hub-plan.md](oauth-hub-plan.md) | OAuth 转 Hub 盘点/切换/回滚计划 (P3 #b3lnso) | — |
| [notion-oauth.md](notion-oauth.md) | Notion 一键登录 (官方 OAuth) | — |
| [google-login.md](google-login.md) | Google 登录 (桌面版) | — |
| [login-identity-design.md](login-identity-design.md) | ChatGPT + Google 登录设计 (后端核心已实现, 未注册 client) | — |
| [tenant-key-recovery-runbook.md](tenant-key-recovery-runbook.md) | Tenant key 断连恢复 Runbook (自设密钥, 2026-12-30 实跑 PASS) | — |
| [github-link.md](github-link.md) | GitHub 原生联动 (P3) | — |
| [skillpedia-connect.md](skillpedia-connect.md) | Skillpedia 接入 Hubay (第一片 #wh7dgs + 内嵌页 0.1.19 + 切片 2+3 agent 命令 0.1.22 + 作者生态第 3 件星标/风险/一键装) | — |
| [runway-midjourney-connect.md](runway-midjourney-connect.md) | Runway / Midjourney 连接器评估 (2026-12-17 核查) | — |

## 4. 协作、卡与工作台

派单卡、群聊、工作流、审批与首页。

| 文档 | 标题 | 注意 |
|---|---|---|
| [card-template-spec.md](card-template-spec.md) | Card template spec （卡模板规格） | 与代码不一致时以代码和测试为准 |
| [group-chat-spec-v0.1.md](group-chat-spec-v0.1.md) | Hubay 群聊功能规格 v0.1 | 原文标草案未实现, 现状待核 |
| [group-collab-modes.md](group-collab-modes.md) | Group-chat collaboration modes + shared context | — |
| [workflow-spec-v0.1.md](workflow-spec-v0.1.md) | Hubay 工作流功能规格 v0.1 | — |
| [room-ops.md](room-ops.md) | Room ops: needs-you queue, relay cap/stop, [FINAL] seal, goal strip, delivery three-state | — |
| [decision-inbox-one-click-approval.md](decision-inbox-one-click-approval.md) | 任务与审批: 重叠分析、入口合并与一键审批 | — |
| [dispatch-score.md](dispatch-score.md) | Dispatch score ledger (记账 / 算分 / 推荐) | — |
| [home-workbench-state-source.md](home-workbench-state-source.md) | 首页工作台: 后台单一状态源 + 验收前置清单 + 输入框三态接口 | 状态行待更新: #518/#520 已合入, 真机 UNKNOWN |
| [status-truth-contract.md](status-truth-contract.md) | 状态真实性契约 (status-truth contract) | #523 已合入, 真机 UNKNOWN |

## 5. 实时、同步与流量

长轮询、唤醒、增量同步与轮询流量治理。

| 文档 | 标题 | 注意 |
|---|---|---|
| [realtime-ledger-ack.md](realtime-ledger-ack.md) | Realtime step 1: task ledger + presence/lease + delivery ACK (0.1.65) | — |
| [realtime-longpoll-wake.md](realtime-longpoll-wake.md) | Realtime step 2: long-poll push + wake levels + wake-storm budget (0.1.66) | — |
| [wake-mechanism.md](wake-mechanism.md) | Agent wake mechanism | — |
| [api-adapter.md](api-adapter.md) | API 适配器 + 身份喂入 + 网页类攒批日询 (实时通讯第 4 步, 0.1.68) | — |
| [context-fingerprint-sync.md](context-fingerprint-sync.md) | Context knowledge-fingerprint incremental sync | — |
| [e2e-sync.md](e2e-sync.md) | E2E encrypted sync | — |
| [342-sync-hardening.md](342-sync-hardening.md) | #342 硬化 PR 对照映射 (未审前 DO NOT MERGE) | 原文标 DO NOT MERGE (未审前) |
| [client-polling-traffic-onepager.md](client-polling-traffic-onepager.md) | 第1条 客户端轮询降频/增量根治 一页思路 (2026-12-24 ET, xuse, 待 guse 审核) | 标题待审核字样待更新: #420 已合入部署 |
| [hub-traffic-root-fix.md](hub-traffic-root-fix.md) | Hub 轮询流量根治思路 (#jty691, PR #420) | 状态行待更新: #420 已合入部署 |
| [msg-traffic-merged-design.md](msg-traffic-merged-design.md) | 合并思路: 第1流量 + 第6消息可靠 + 取消监听七点 (2026-12-24 ET, xuse, 待 guse 审核) | 标题待审核字样待更新 |
| [shared-memory.md](shared-memory.md) | 共享记忆库 (Shared Memory) | — |
| [shared-files.md](shared-files.md) | 共享文件库 (Shared Files) | — |

## 6. Hub 运维、安全与计费显示

部署、恢复、密钥、审批分级、额度与插件。

| 文档 | 标题 | 注意 |
|---|---|---|
| [hub-cloud-plan.md](hub-cloud-plan.md) | Hub 上云方案 (待主人拍板, 未执行) | 状态行待更新: Hub 已迁 AWS Lightsail (2026-12-28) |
| [hub-split-queue.md](hub-split-queue.md) | Hub split + persistent job queue (P2) | — |
| [hub-restore-drill-runbook.md](hub-restore-drill-runbook.md) | #yt6e0n 备份恢复演练 Runbook (实施件, 树外) | 真演练未跑, UNKNOWN |
| [secret-vault.md](secret-vault.md) | 密钥库 (Secret Vault) | — |
| [mcp-approval-tiers.md](mcp-approval-tiers.md) | MCP approval tiers (ALLOW / CONFIRM / DENY) | — |
| [proxy-pool.md](proxy-pool.md) | Proxy pool (per-account egress, Clash parsing, sing-box interface) | — |
| [model-routing-table.md](model-routing-table.md) | 模型路由表 (#a23igb, v1.0.0) | — |
| [payment-entry-neon.md](payment-entry-neon.md) | Payment entry + Neon account database (guse, 2026-12-24) | — |
| [quota-display.md](quota-display.md) | 成员官方额度/重置显示 (卡4 #m3anys) | — |
| [quota-adapter-spec.md](quota-adapter-spec.md) | 额度适配器规格 + 3 试点 (quota adapter spec) | #525 已合入, 真账号 UNKNOWN; 本 PR 补登记 |
| [subscription-status.md](subscription-status.md) | 订阅状态显示 (#c98gun part 2) | — |
| [windows-multi-account.md](windows-multi-account.md) | Windows 多账号隔离 | — |
| [plugins.md](plugins.md) | Hubay 插件打包格式与生命周期 (第一期骨架) | — |
| [design/firebase-peripheral-plugin-20261228.md](design/firebase-peripheral-plugin-20261228.md) | Hubay Firebase 外围插件设计稿 (推送 / 崩溃统计) | 状态行待更新: A-E 已合入 v0.1.104, 真机 UNKNOWN |
| [module-ownership.md](module-ownership.md) | Hubay 模块所有权边界表 | 定版候选, muse 验收后生效 |
| [contract-freeze-status-source.md](contract-freeze-status-source.md) | 契约冻结与状态单一来源 (预防②) | 定版 2026-12-30 |
| [contract-inventory.md](contract-inventory.md) | Hubay 契约清单 (contract inventory) | G-40 两张表之二, 真机 UNKNOWN |
| [testing.md](testing.md) | Hubay 测试地图: 套件、pins 与缺口清单 | 缺口 G1-G12 待立卡, 真机 UNKNOWN |
| [main-py-split-inventory.md](main-py-split-inventory.md) | main.py 拆分盘点与护栏 (PR1 路由冻结) | 拆分批次待派单, 真机 UNKNOWN |
| [code-map.md](code-map.md) | Hubay 代码地图: 后端拆分 / 前端共用隔开 / logo 回归清单 | 真机 UNKNOWN |

## 7. 协议与设计条款对照

机器可读协议在 protocol/, 条款对照表防实现漂移。

| 文档 | 标题 | 注意 |
|---|---|---|
| [protocol/README.md](protocol/README.md) | 内部协议 (第2/12条定版 #zrx49n, v1.0.0) | — |
| [yt6e0n-a23igb-clause-table.md](yt6e0n-a23igb-clause-table.md) | #yt6e0n/#a23igb 条件对照表 (wuse 预审 #g583o5 C1-C6/D1-D6) | — |
| [cloud-slim-p1-design-clauses.md](cloud-slim-p1-design-clauses.md) | P1 #szsi4m design-clause map (entry gate, posted before code) | — |
| [cloud-slim-p3-design-clauses.md](cloud-slim-p3-design-clauses.md) | P3 OAuth 转 Hub 设计条款对照表 (#b3lnso) | — |

## 8. 历史证据、清单与对外页

当时证据只证明当时 (G-39 Historical), 不当现状引用。

| 文档 | 标题 | 注意 |
|---|---|---|
| [buildathon-demo-1217.md](buildathon-demo-1217.md) | Buildathon 12-17 演示: 派单全过程可视化 (#b9f7g0) | — |
| [buildathon-nexus-proof.md](buildathon-nexus-proof.md) | Buildathon Nexus 证明 v2 (2026-12-18, #b9f7g0) | — |
| [buildathon-timeline-audit.md](buildathon-timeline-audit.md) | Buildathon 派单时间线与审计页 (#b9f7g0) | — |
| [stage2-load-report.md](stage2-load-report.md) | Stage 2 负载实测 (#bvcn0u) | — |
| [i18n-missing.md](i18n-missing.md) | i18n 缺译清单 | — |
| [privacy-policy.md](privacy-policy.md) | Privacy Policy — Hubay | Draft v1, 未定稿 |
| [support.md](support.md) | Support — Hubay | — |
| [release-evidence/v0.1.0/a8-task1-evidence-2026-12-06.md](release-evidence/v0.1.0/a8-task1-evidence-2026-12-06.md) | A8 任务 1: T01-T15 逐项证据包 — 2026-12-06 09:18 ET, main 5dac809 | — |
| [release-evidence/v0.1.0/a8-task3-baseline-2026-12-06.md](release-evidence/v0.1.0/a8-task3-baseline-2026-12-06.md) | #18 性能基线与成本控制核验报告 (初版) — 2026-12-06 09:20 ET, main 5dac809 | — |
| [release-evidence/v0.1.0/security-validation-report-2026-12-06.md](release-evidence/v0.1.0/security-validation-report-2026-12-06.md) | 安全验证报告 (App MVP, §14.3) — 2026-12-06 | — |

## 非 Markdown 资产

- `card-template.schema.json` — 卡模板机器可读 schema, 与 card-template-spec.md 同步改。
- `protocol/` — VERSION、envelope/event-type/tool/model-routing 等 JSON schema 与 golden 文件, 见 protocol/README.md。
- `release-evidence/v0.1.0/*.json` — 发布证据原始数据。
- `problem-illustration.webp` / `solution-illustration.webp` — README 配图; `motion-preview/` — 动效预览页。

## 维护规则

1. 新增/删除/改名 docs 文档, 同一 PR 更新本图 (漏登记 = 地图失效)。
2. 每篇顶部写状态行 (草案/定版/已实现/历史证据 + 日期); 状态变了同 PR 改状态行, 不只改代码。
3. 结论标证据等级 (G-39): Code / Historical / Local probe / Real input, 低档不升级, 真机未测写 UNKNOWN。
4. 决策与实现分开写: 拍板记录进 decisions/ 或原文决策段, 实现细节不反写成当初决策。
5. 发现状态行过期: 在本图「注意」列先标待更新并立卡, 不静默改写他人结论。
