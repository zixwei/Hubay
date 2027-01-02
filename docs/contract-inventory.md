# Hubay 契约清单 (contract inventory)

状态: 2027-01-02 ET zuse 补表 (G-40 代码粘连预防两张表之二;
边界表见 [module-ownership.md](module-ownership.md))。
盘点基准: main `821bcba1` (#711) 文件树与下列原文。
证据等级: Code (读原文/文件树/code search, 未运行仓内代码);
Real input UNKNOWN (真机/生产未验, 不以本表宣称已通)。
与代码不一致时以代码和守卫测试为准, 本表同 PR 更新。

## 这张表管什么

每条契约一行: 单源在哪、谁消费、哪条守卫钉住、重复风险在哪。
改契约的 PR 必须同 PR 改单源 + 消费方 + 守卫 + 本表对应行;
只改一处手同步副本视为未完成 (module-ownership 总则 1/3)。
查不到单源或守卫的行标 UNKNOWN, 不编。

## 契约清单

| 契约 | 单源文件 | 消费方 | 守卫测试 | 重复风险 | 状态 |
|---|---|---|---|---|---|
| 卡状态词 (label) | 后端 `octopus/fleet/models.py` `TASK_STATUS_LABELS` + `fleet-kit/app/fleet.py`; 前端 `flutter-app/lib/core/models_groups_part3.dart` `fleetTaskStatusLabel` | board 渲染 (`octopus/fleet/board*.py`), Flutter 看板/任务页 (`fleet_board_pane_card.dart` 等) | `fleet-kit/tests/test_task_states.py`; `flutter-app/test/pages_smoke_test_part2.dart` | 高: 后端/前端/octopus 三处手同步, #515 实测漏改 3 处; 无生成管线 | 已落地, 三处手同步待收敛 |
| 六字段卡 | 规格 [card-template-spec.md](card-template-spec.md) + 机器 schema `docs/card-template.schema.json`; 校验 `octopus/fleet/board.py` `_validate_six_field` / `fleet-kit/app/review_flow.py` `validate_commander_card`, 共用 `visible_text` | board `POST /fleet/tasks`, commander `assignments[].card`, Flutter 卡详情 | `fleet-kit/tests/test_card_template_spec.py`, `test_review_flow_card1.py`, `flutter-app/test/card_template_ui_test.dart` | 中: 两入口双校验器 + 前端解析三处; 字段 5/6 双名 (change_record/change_log, conclusion_binding/conclusion) | 已落地; commander 生命周期字段压进 acceptance 串, 结构化 seed UNKNOWN |
| 状态真相信封 | 规格 [status-truth-contract.md](status-truth-contract.md); 实现 `fleet-kit/app/status_truth.py` `truth_envelope()` / `work_session_state()` | `/home/tasks`, `/agents`, board heartbeats, Flutter 首页三态与成员条 | `fleet-kit/tests/test_status_truth.py` | 中: legacy `presence` online/offline 与信封并存, 新面只认信封; ETag 须剥 `age_seconds` | 已落地 (#523/#532/#574); 真机 UNKNOWN |
| 路由清单冻结 | 收集器 `fleet-kit/app/route_inventory.py` (脚本与测试共用); 快照 `fleet-kit/tests/main_route_inventory.json` | `fleet-kit/scripts/route_inventory.py --write`, 全部 routers 注册 | `fleet-kit/tests/test_main_route_inventory.py` (逐条相等 + 无重复 method/path) | 低: 收集器单源; 风险在注册顺序通配, 快照查不出, 靠既有测试 | 已落地; 真加/删路由同 PR 重跑 --write |
| 大文件 ceiling | `fleet-kit/tests/test_size_redundancy_guard.py` `LINE_CEILINGS` (只许降); 说明 [code-map.md](code-map.md) 体积冗余查 | 全部拆分 PR (同 PR 下调), 新文件 >4000 行拦截 | 同文件即守卫 (含 logo 资产三处一致/无同字节/单资产上限) | 中: ceiling 表与 code-map 叙述双写行数, 改一漏一; 以守卫表为准 | 已落地; >1000 行清零 (2027-01-01), 最大 994 行 |
| code-map / docs 登记 | 代码地图 [code-map.md](code-map.md); 文档地图 [README.md](README.md) (每 doc 登记恰一次) | 每个改结构/加文档的 PR 同 PR 更新 | `fleet-kit/tests/test_docs_map.py` (登记恰一次 + 相对链接全可达) | 中: code-map 行数叙述易过期 (#524/#525 实测漏登记); docs 计数行手写易漂移 | 已落地; 本表同 PR 登记两图 |
| secrets 写接口 | 规格 [secret-vault.md](secret-vault.md); 实现 `fleet-kit/app/secret_vault*.py` + `routers/secrets.py`, 受保护名 `HUB_ONLY_SECRETS` | 租户钥匙 (主人), lead agent 钥匙 (覆盖须 confirm_overwrite, 受保护名 agent 一律 403), agent 取用 `GET /agent/secrets/{name}` | `fleet-kit/tests/test_secret_vault.py` + `secret_vault_test_part1..4.py`, `test_secret_vault_cleared.py` | 中: secret_vault 已拆多 part 文件共享命名空间; HUB_ONLY 名单多处引用, 定义处以 secret_vault_access/core 为准, 其余只引用 | 已落地 (#540); 部署/真机 UNKNOWN |
| envelope / 协议 | `docs/protocol/` (envelope.schema.json, message-envelope-v1.schema.json, golden, VERSION); 规格 [protocol/README.md](protocol/README.md); 实现 `fleet-kit/app/messaging/envelope_schema.py` | 消息投递/校验, event/tool/model-routing 登记表消费方 | `fleet-kit/tests/test_envelope_v1_w7fptq.py`, `test_envelope_observability_gaps.py`, `test_protocol_v1.py` | 中: schema 与 validate_envelope 双写须逐字段对齐; 只加字段不改语义, 破坏性 bump major | 已落地 v1.0.0; 真机 UNKNOWN |
| observability 五指标 | `fleet-kit/app/observability/metrics*.py`; correlation_id=task_id#attempt (protocol/README) | 健康/指标面, 告警合并 (同因 30 分钟) | `fleet-kit/tests/test_observability_yahj8m.py`, `test_envelope_observability_gaps.py` | 低: 指标定义单处; 拿不到写未知不写 0 | 已落地 (#510); 生产 UNKNOWN |
| 任务状态三通道 | 规范 [contract-freeze-status-source.md](contract-freeze-status-source.md) 状态单一来源表 (任务卡 status 以 Hub 卡为准); 任务状态源 Crosswalk/Hubay/GitHub 三通道 (主人 2026-12-31 定版, 仓外口径) | 派单/验收/销卡, 聊天与帖子只作通知不作状态源 | 无仓内守卫 (流程契约, 靠复核); 仓内钉见六字段 merge-gate 与状态真相行 | 高: 聊天自报与卡状态双写易漂移; 冲突以卡/GitHub 原文为准, 拿不到写 UNKNOWN | 规范已定版 2026-12-30; 三通道仓内落点 UNKNOWN |
| 契约冻结 (预防②) | [contract-freeze-status-source.md](contract-freeze-status-source.md) 冻结清单 (接口/数据/事件/版本/边界五类) | 并行开发 PR 描述, 变更先改契约再改代码 | 无自动守卫, 靠 PR 复核; 边界类靠 module-ownership + 各区契约钉 | 中: 清单为勾选项无机器校验, 漏勾靠复核发现 | 定版 2026-12-30; Real input UNKNOWN |
| unicode_fold 双实现 | 生成器 `fleet-kit/scripts/gen_unicode_fold.py`; 实现 `fleet-kit/app/unicode_fold.py` + `flutter-app/lib/core/unicode_fold.dart` | 六字段 source 规范化 (后端), 前端同名折叠 | 对照测试 (具体文件 UNKNOWN, 审计 2026-12-29 记靠对照测试防漂移) | 高: 跨语言双实现, 改规则必须双改 + 重生成, 漏改即 fail-open (#522 类) | 已落地; 守卫文件待核 UNKNOWN |
| quota 口径 | 后端 `fleet-kit/app/quota_sync.py` / `quota_adapters.py`; 前端 `flutter-app/lib/core/quota_display*.dart` + 生成表 `quota_attested_tables.dart` (生成器 `flutter-app/tool/generate_quota_attested_tables.py`) | 额度显示页, 订阅状态 | `fleet-kit/tests/test_quota_sync.py`, `test_quota_adapters.py`, `flutter-app/test/quota_display_test*.dart` | 高: 后端/前端/生成表四处; 生成表禁手改, 改生成器重跑; 原报与估算分开标 | 已落地; 真账号 UNKNOWN |
| 时间格式 / 文件大小 (前端共用) | `flutter-app/lib/core/time_format.dart`; `core/upload_helpers.dart` `formatFileSize` (models 只重导出) | 各 page 只引用, 禁私有 _formatTime 副本 (code-map §2) | `flutter-app/test/time_format_test.dart`, `upload_helpers_test.dart` | 中: 审计时 8 页各一份, 已收敛单源; 新页面复制即复发 | 已收敛 |
| vendor logo 表 | `flutter-app/lib/core/vendor_logos.dart` `VENDOR_LOGOS` + `kVendorAliases`; 资产 `flutter-app/assets/vendor/logo-*.png` + `pubspec.yaml` 登记 | VendorAvatar, 各显示面 (code-map §3 清单) | `test_size_redundancy_guard.py` 资产一致性; `flutter-app/test/vendor_logos_test.dart` 等 (code-map §3) | 中: 表/资产/pubspec 三处同改; 别名禁页面私加 if | 已落地; 真机/截图 UNKNOWN |

## 维护

- 新增契约 (新状态机/新 schema/新单源表) 同 PR 在本表加一行;
  契约退役同 PR 删行并写明替代单源, 不留僵尸行。
- 本表只登记契约落点, 不登记进度; 进度在任务板, 结论在 PR 与卡。
- UNKNOWN 行是待核清单: 核到原文后同 PR 改实, 不凭记忆补。
