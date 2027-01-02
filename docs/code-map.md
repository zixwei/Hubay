# Hubay 代码地图 (后端拆分 / 前端共用隔开 / logo 回归清单)

状态: 2026-12-31 ET 随 main.py 剩余前缀合并 PR 更新。证据等级:
Code (本 PR diff + 目录实测); Real input UNKNOWN (未部署, 真机未测)。
与代码不一致时以代码和测试为准, 本图同 PR 更新。

## 1. 后端: main.py 拆分现状

`fleet-kit/app/main.py` 只许变小 (ceiling 护栏见
[main-py-split-inventory.md](main-py-split-inventory.md)):
本 PR 后 1,508 行 / 0 条 @app 路由 (基线 9,192 / 261)。
move-only, 路由快照零漂移, ceiling 同 PR 下调。

已拆到 `fleet-kit/app/routers/` 的小前缀 (照此形继续搬):
csp_report, needs_you, admin, entitlement, search,
identity_bindings, tenant_key, internal, import_package,
connect_codes (POST /connect-codes + POST /connect/redeem 及模型,
main.py 仍重导出模型名), approval_grants (GET +
DELETE /approval-grants; POST/PATCH 早在 audit_s3_perms),
agent_secrets (GET /agent/secrets + GET /agent/secrets/{name};
共享 vault 错误映射抽到 app/vault_errors.py, main.py 重导出),
nexus (GET /nexus/status + POST /nexus/proof),
tenants (GET /tenants/me/export + DELETE /tenants/me),
events (GET /events/stream + GET /events 及
_resolve_event_cursor helper),
webhooks (POST /webhooks/platform + POST /webhooks/github
及 JWS 常量, main.py 仍重导出常量; 共享 _parse_iso_ts 抽到
app/iso_time.py, main.py 重导出),
github (POST/GET /github/locks +
POST /github/locks/{lock_id}/release + POST /github/pr-links
及模型/_github_call, main.py 仍重导出模型与 helper),
billing (GET /billing/plans +
POST /billing/checkout-session + POST /billing/webhook/stripe +
POST /billing/paypal/order 及 CheckoutIn 模型, main.py 仍重导出模型),
workflows (GET /workflows + GET /workflows/{workflow_id} +
POST /workflows/templates + DELETE /workflows/{workflow_id} +
POST /workflows/{workflow_id}/runs 及 WorkflowRunIn 模型,
main.py 仍重导出模型),
workflow-runs (并入 routers/workflows.py, GET 列表/详情 +
POST reconcile/cancel/pause/resume/retry + DELETE 及 _run_control
helper; _advance_workflow* 是任务/审批钩子非路由, 留 main.py),
files (GET/POST /files + POST /files/url +
GET /files/{file_id} + GET /files/{file_id}/download +
PATCH/DELETE /files/{file_id} 及 WebMaterialIn 模型与
_file_call/_require_file_project/_visible_file_row helper,
main.py 仍重导出模型与 helper),
memories (GET/POST /memories + POST archive-task/import +
GET export/详情 + PATCH/DELETE 详情 + POST confirm/reject/undo/
archive/rollback + GET ops/revisions 及 _memory_call/_memory_audit
helper),
skills (/skills 9 路由及 AutoSkillIn/SkillInstallIn 模型与
_agent_in_tenant_or_404 helper, main.py 仍重导出模型与 helper),
approvals (/approvals 8 路由及 ApprovalRequestBody/
ApprovalDecisionBody 模型、_decide_approval_route 与
_advance_fleet_action_card/_advance_workflow_approval 决策钩子,
main.py 仍重导出模型与 helper; _advance_workflow 任务钩子留
main.py),
fleet (P0 fleet 段 31 路由及 Fleet*In 模型、
FLEET_ID_PATTERN/ATTEMPT_ID_PATTERN 与
_fleet_call/_fleet_audit/_require_fleet_agent/_named_call
helper, main.py 仍重导出模型/pattern/helper; 共享
_assert_member_can_accept/_resolve_wake_level 抽到
app/dispatch_gates.py、_rest_burn 抽到 app/rest_burn.py,
main.py 重导出; 3 条 /fleet/tasks/{id}/ledger|timeline|
audit-page 读别名随 tasks 段留 main.py),
ops (/audit + /audit/verify + /ops/* 共 11 路由, 含 #kmbhva /ops/ssrf-allowlist 3 路由及
AUDIT_PAGE_MAX, main.py 仍重导出常量; 共享 denial_limiter /
_write_summaries / _flush_denials 抽到 app/denial_flush.py,
main.py 重导出, 同一共享对象),
deliveries (/deliveries 9 路由及 ReplyStateIn 模型与
_watch_batch helper, main.py 仍重导出模型/helper/watch_deliveries;
presence 测试 fake clock 改 patch routers.deliveries.time)。
secrets (/secrets 9 路由及 SecretIn/SecretGrantsIn/
SecretExpiryIn/SecretRenameIn 模型与 _agent_id_list/
_is_lead_agent helper, main.py 仍重导出模型与 helper),
agents ( /agents 24 路由及 Agent*In/Subscription*In 等
模型与 _with_response_tier/_console_envelope 等 helper,
main.py 仍重导出模型与 helper; /bootstrap 留 main.py 用重导出
的 _with_response_tier; 共享 _get_task_for_tenant 抽到
app/task_lookup.py, main.py 重导出)。
auth (/auth 12 路由, 浏览器 session 5 + 登录身份 7, 及
_session_response/_mint_session/_LOGIN_HEADERS/_login_* helper,
main.py 仍重导出 helper),
oauth (/oauth 10 路由及 OAuthStartIn/OAuthPasteIn/
OAuthSecretSwitchIn/OAuthSecretRollbackIn 模型、_OAUTH_NO_STORE
与 _oauth_http/_oauth_audit_hook helper, main.py 仍重导出模型与
helper; _oauth_refresh_loop 调度留 main.py),
group_chats (/group-chats 34 路由及 Group*/Room*In
模型、GROUP_KEY_PATTERN 与 _group_*/_stored_task_body/
_collab_wake helper, main.py 仍重导出模型/pattern/helper;
_rest_burn 已在 fleet 刀抽到 app/rest_burn.py),
health (GET /health + GET /bootstrap 2 路由; _CARDS_HEALTH
单例抽到 app/cards_runtime.py 单一源, main.py 导入同一对象),
tasks (/tasks 32 路由 + 3 条 /fleet/tasks/{id}/ledger|timeline|
audit-page 读别名及 Task*/MessageIn 等模型与
_rest_confirm/_participant_*/_timeline_*/_advance_workflow
等 helper, main.py 仍重导出模型与 helper; _CARDS_CONFIRM
同抽 app/cards_runtime.py; 2026-12-31 再拆: 门面 tasks.py
83 行留 imports/router/加载器, 八段 tasks_create 435/list
185/manage 319/timeline 289/dispatch 244/lifecycle 168/
messages 322/artifacts 154 按原序 exec 进门面命名空间,
路由注册顺序/路径与 monkeypatch 面不变),
a2a (/a2a 4 路由, TaskIn/create_task/_is_task_participant
取自 routers.tasks)。main.py @app 路由清零, 只剩 app 组装/
中间件/startup/异常处理。
更早已拆: adapters, plugins, push_tokens, inbox, dispatch_score,
audit_s3_* 四件。app 内模块: runners, oauth_mcp, projects,
blackboard, pwa, home_workbench, remote_mcp。

搬运规矩 (每刀都守):
- handler 原样搬, 只改 `@app.` -> `@router.`; 共享 helper 先抽
  `app/` 公共模块, 禁 routers 反向 import main。
- 依赖用与 main.py 相同的别名导入 (如 storage as db,
  observability as audit), 保住既有 monkeypatch 面。
- 路由快照 `fleet-kit/tests/main_route_inventory.json` 不改
  (零漂移); ceiling 降到新实际值, 永不调高。
- health / bootstrap 已随 tasks/a2a 合并 PR 搬完: _CARDS_*
  单例先抽 app/cards_runtime.py 单一源再搬, 不硬搬。

storage 拆分: `fleet-kit/app/storage/__init__.py`
只许变小, 现 1,783 行 (基线 9,321), move-only 多刀合并一 PR
move-only, 名字在 __init__ 原地重导出保 storage.<name>
调用方/测试不变, ceiling 同 PR 下调。已拆:
blackboard_projects (黑板+项目), workflows (
workflow run/template/step 行层及 WORKFLOW_*_COLUMNS,
connect/now_iso 懒解析经包取保 monkeypatch 面),
memories_tail (memories/adapters/runners/handoffs/
inbox 尾段逐字搬入 storage/memories_tail.py,
storage/__init__.py 9,154 -> 8,556 行),
secrets (secret vault 行层 24 函数 + 3 常量逐字搬入
storage/secrets.py, __init__ 重导出全部名字含
SECRET_EXPIRY_KEEP 哨兵同一对象, connect 懒解析经包取保
monkeypatch 面; storage/__init__.py 8,556 -> 7,985 行),
ledger_delivery (task ledger + delivery ACK 行层
37 名字含 WAKE_LEVELS/REPLY_* 常量逐字搬入
storage/ledger_delivery.py, __init__ 重导出全部名字,
connect/_iso_days_ago 懒解析经包取保 monkeypatch 面;
storage/__init__.py 7,985 -> 7,401 行)。
group_chats ( group chat 行层 30 函数 + GROUP_CHAT_COLUMNS/_list_view_hooks
逐字搬入 storage/group_chats.py, __init__ 原地重导出全部名字,
_list_view_hooks 同一对象; connect/insert_hub_event/now_iso/
_sanitize_nonfinite 懒解析经包取保 monkeypatch 面;
storage/__init__.py 7,401 -> 6,760 行)。
subscriptions (subscription admission 行层 20 函数 +
SUBSCRIPTION_FLIPPABLE_FROM), approvals (approval 行层 26 函数),
connectors (connector 行层 9 函数 + CONNECTOR_EDITABLE_COLUMNS),
identity (Google 登录 identity binding 行层及 IDENTITY_VENDORS),
artifacts (T14 artifact chunked upload 行层 6 函数),
agent_card (T13 Agent Card trust store + submitted cards 行层 7 函数),
push_webhook (push config/webhook key/delivered event 行层),
fleet_board (fleet board/heartbeat history/fleet action approval/
task link 行层及 HEARTBEAT_HISTORY_KEEP_PER_ROLE),
shared_files_rows (shared file library 行层, 与 app/shared_files.py
逻辑层分名), audit_rows (审计日志行层两段),
hub_events (hub event outbox 行层及 _iso_days_ago),
wake_channels (agent wake channel 行层),
connect_codes (tunnel connect codes + issued agent keys/dispatch log/
nexus proof/disconnect/cancel/revoke/redeem 行层) 合并
#615/#616/#617/#619/#620/#621/#622/#623/#624/#628/#629/#630/#631
十三刀逐字搬入各自 storage/<domain>.py, __init__ 重导出全部名字,
外部依赖懒解析经包取保 monkeypatch 面;
storage/__init__.py 6,760 -> 3,909 行。shared_memory/
api_adapter_rows/runners_handoff (#625/#626/#627) 已由
memories_tail (#612) 覆盖, 不重复搬。
agents_capabilities + task_core + messages + global_search (#639 合并:
agent/capabilities 行层 296 行 + task core/heartbeat 行层 902 行 +
task message/receipt 行层 269 行 + global search 行层 140 行逐字搬入
storage/agents_capabilities.py / task_core.py / messages.py /
global_search.py, __init__ 原地重导出全部名字, 外部名
connect/insert_hub_event/now_iso 等懒解析经包取保 monkeypatch 面,
insert_task 内部 body 写经包懒解析保 _insert_message_row patch 面;
storage/__init__.py 3,909 -> 2,370 行)。schema (init_db 627 行逐字搬入 storage/schema.py, __init__ 2,370 -> 1,783 行)。
schema SQL (SCHEMA 字面量逐字拆入 storage/schema_part{1,2,3}.py
各约 407 行, __init__ 拼接 byte-identical, __init__ 1,783 -> 582 行)。
main.py facade+parts (2027-01-01 wuse: app 组装后逐字拆
main_middleware/wiring/startup/handlers.py, exec 同命名空间,
main.py 1,508 -> 404 行)。
pwa index.html 拆 app.css/app1.js/app2.js (2027-01-01 wuse, 1305 -> 146 行, 路由/sw 同步)。
approvals_page_stuck_test.dart facade+parts (2027-01-01 wuse: register 分片逐字, 1660 -> 614 行)。
pages_smoke_test.dart facade+parts (2027-01-01 wuse: register 分片逐字, 1621 -> 792 行)。
connector_sync_pipeline_test.dart facade+parts (2027-01-01 wuse: register 分片逐字, 1499 -> 120 行)。
group_chat_test.dart facade+parts (2027-01-01 wuse: register 分片逐字, 1307 -> 519 行)。
data_pay_probes_test.dart facade+parts (2027-01-01 wuse: register 分片逐字, 1126 -> 61 行)。
account_profile_test.dart facade+parts (2027-01-01 wuse: register 分片逐字, 1051 -> 134 行)。
fleet_board_views_test.dart facade+parts (2027-01-01 wuse: register 分片逐字, 1014 -> 105 行)。
quota_display_test_matrix1.dart facade+parts (2027-01-01 wuse: register 分片逐字, 1423 -> 12 行)。
quota_display_test_matrix2.dart facade+parts (2027-01-01 wuse: register 分片逐字, 1250 -> 12 行)。
third_party_connectors_test_official.dart facade+parts (2027-01-01 wuse: register 分片逐字, 1405 -> 9 行)。
third_party_connectors_test_matrix.dart facade+parts (2027-01-01 wuse: register 分片逐字, 1323 -> 9 行)。
third_party_connectors_test_catalog.dart facade+parts (2027-01-01 wuse: register 分片逐字, 1304 -> 8 行)。
third_party_connectors_test_batches.dart facade+parts (2027-01-01 wuse: register 分片逐字, 1033 -> 8 行)。
main.dart facade+parts (2027-01-01 wuse: 逐字拆 part/extension, 1186 -> 66 行)。
task_detail_page.dart facade+parts (2027-01-01 wuse: 逐字拆 part/extension, 1358 -> 243 行)。
memory_page.dart facade+parts (2027-01-01 wuse: 逐字拆 part/extension, 1017 -> 496 行)。
skillpedia_page.dart facade+parts (2027-01-01 wuse: 逐字拆 part/extension, 1013 -> 16 行)。
data_pay_probes.dart facade+parts (2027-01-01 wuse: 逐字拆 part/extension, 1178 -> 11 行)。
models_groups.dart facade+parts (2027-01-01 wuse: 逐字拆 part/extension, 1169 -> 383 行)。
agents_page_dialogs.dart facade+parts (2027-01-01 wuse: 逐字拆 part/extension, 1149 -> 924 行)。
agents_page_conversation.dart facade+parts (2027-01-01 wuse: 逐字拆 part/extension, 1126 -> 578 行)。
main_shell.dart facade+parts (2027-01-01 wuse: 逐字拆 part/extension, 1265 -> 739 行)。
main_settings_panel.dart facade+parts (2027-01-01 wuse: 逐字拆 part/extension, 1185 -> 504 行)。
connectors_batch1_comms_corpus.py facade+parts (2027-01-01 wuse: 逐字拆 connectors_batch1_comms_corpus_part*.py, exec 同命名空间, 1728 -> 24 行)。
test_review_flow_card1.py facade+parts (2027-01-01 wuse: 逐字拆 review_flow_card1_test_part*.py, exec 同命名空间, 1626 -> 28 行)。
connectors_batch1_comms_core.py facade+parts (2027-01-01 wuse: 逐字拆 connectors_batch1_comms_core_part*.py, exec 同命名空间, 1222 -> 33 行)。
test_connectors_batch1_comms.py facade+parts (2027-01-01 wuse: 逐字拆 connectors_batch1_comms_test_part*.py, exec 同命名空间, 1209 -> 252 行)。
test_chatgpt_codex_official_adapter.py facade+parts (2027-01-01 wuse: 逐字拆 chatgpt_codex_official_adapter_test_part*.py, exec 同命名空间, 1110 -> 30 行)。
test_login_identity.py facade+parts (2027-01-01 wuse: 逐字拆 login_identity_test_part*.py, exec 同命名空间, 1043 -> 35 行)。
test_yrqyzz_events_stream.py facade+parts (2027-01-01 wuse: 逐字拆 yrqyzz_events_stream_test_part*.py, exec 同命名空间, 1020 -> 41 行)。
metrics.py facade+parts (2027-01-01 wuse: 逐字拆 metrics_part*.py, exec 同命名空间, 1152 -> 45 行)。
hub_restore_drill_verify.py facade+parts (2027-01-01 wuse: 逐字拆 hub_restore_drill_verify_part*.py, exec 同命名空间, 1135 -> 38 行)。
e2e_sync.py facade+parts (2027-01-01 wuse: 逐字拆 e2e_sync_part*.py, exec 同命名空间, 1094 -> 84 行)。
room_ops.py facade+parts (2027-01-01 wuse: 逐字拆 room_ops_part*.py, exec 同命名空间, 1078 -> 60 行)。
test_secret_vault.py facade+parts (2027-01-01 wuse: 逐字拆 secret_vault_test_part*.py, exec 同命名空间, 1316 -> 37 行)。
test_room_ops.py facade+parts (2027-01-01 wuse: 逐字拆 room_ops_test_part*.py, exec 同命名空间, 1275 -> 21 行)。
test_group_chat.py facade+parts (2027-01-01 wuse: 逐字拆 group_chat_test_part*.py, exec 同命名空间, 1165 -> 67 行)。
test_cue_webhook_receiver.py facade+parts (2027-01-01 wuse: 逐字拆 cue_webhook_receiver_test_part*.py, exec 同命名空间, 1151 -> 47 行)。
api_adapter.py facade+parts (2027-01-01 wuse: 逐字拆 api_adapter_part*.py, exec 同命名空间, 1278 -> 70 行)。
memory_store.py facade+parts (2027-01-01 wuse: 逐字拆 memory_store_part*.py, exec 同命名空间, 1189 -> 66 行)。
pool.py facade+parts (2027-01-01 wuse: 逐字拆 pool_part*.py, exec 同命名空间, 1251 -> 65 行)。
gemini_bridge.py facade+parts (2027-01-01 wuse: 逐字拆 gemini_bridge_part*.py, exec 同命名空间, 1219 -> 56 行)。
proxy_pool.py facade+parts (2027-01-01 wuse: 逐字拆 proxy_pool_part*.py, exec 同命名空间, 1193 -> 49 行)。
remote_mcp.py facade+parts (2027-01-01 wuse: 逐字拆 remote_mcp_part*.py, exec 同命名空间, 1291 -> 57 行)。
native_agents.py facade+parts (2027-01-01 wuse: 逐字拆 native_agents_part*.py, exec 同命名空间, 1381 -> 44 行)。
quota 生成表拆分 (2027-01-01 wuse): quota_attested_blob.dart
2018 行/215KB 由生成器 generate_quota_attested_tables.py 生成
quota_attested_blob{1,2,3}.dart (675/675/674, 拼接 byte-identical,
--check-blob diff=0); quota_fold_tables.dart 1039 行由生成器
generate_quota_fold_tables.py 生成 facade 21 + quota_fold_nfkd
475 + quota_fold_entities 568 (--check PASS, 条目逐字等价);
quota_display_tables.dart 1223 行 _stripRanges 逐字拆
quota_display_strip.dart 720, tables 余 505。>1000 行清零。
更早已拆: job_queue, pool, openai_adapter, vendor_adapter。

plugins 拆分: `fleet-kit/app/plugins.py` 3,029 行按域
move-only 拆为包 `fleet-kit/app/plugins/` (core 常量/
PluginError/helper 157 行, labels 凭据标签表 595 行,
strong 强形值判定 665 行, scan 扫描管线 812 行,
manifest 校验规范化 631 行, lifecycle 落库 247 行),
`__init__.py` 门面 165 行重导出全部 123 个原名 (含测试
用的 _EXACT_LABELS 等私有名), app.plugins 导入面不变,
ceiling 入 size guard 只许降。

测试巨文件拆分: `fleet-kit/tests/test_connectors_batch1_comms.py`
7,353 行 / 361KB (本 PR) 按域 move-only 拆小文件, 测试函数与
nodeid 留原文件不变 (1,209 行): connectors_batch1_comms_core
(常量/归一化/否定/编码通道/凭据与模板扫描, 1,222 行),
connectors_batch1_comms_polarity (极性/命题框架/主体-效应类,
门面 160 行重导出全部原名; 按域 move-only 拆 scrub 321 /
compose 730 / frame 901 / clause 290 / classes 508 行,
_HARMFUL/_HARMFUL_PREDICATE 在 classes 段尾原地加宽,
门面把最终并集命名空间注入各段模块保运行时全局查找),
connectors_batch1_comms_validate (concept/harmful 聚合与
validate(), 625 行), connectors_batch1_comms_corpus
(r10-r23 变异/合法语料, 1,728 行)。core 函数前向引用的
_WEAKENING/_scrub_*/_polarity_scrub/_credential_shape 由
polarity/validate 段尾注入 core 命名空间, 保原单文件
运行时全局查找; 五文件 ceiling 进
test_size_redundancy_guard 只许降。
`flutter-app/test/third_party_connectors_test.dart` 5,218 行
按域 move-only 拆 part 文件 (group 块逐字搬移, 测试名/顺序
不变): 主文件 182 行 (imports/共享假适配器/main 注册),
third_party_connectors_test_catalog (目录/连接/账号, 1,304 行)、
third_party_connectors_test_official (官方校验, 1,405 行)、
third_party_connectors_test_batches (第 5 批/logo, 1,033 行)、
third_party_connectors_test_matrix (第 3/6 批矩阵, 1,323 行);
五文件 ceiling 进 test_size_redundancy_guard 只许降。
`flutter-app/test/quota_display_test.dart` 4,516 行按域
move-only 拆 part 文件 (group 块逐字搬移, 测试名/顺序不变,
now/snap/one 闭包作参数传入 register 函数): 主文件 52 行
(imports/共享 fixture/main 注册), quota_display_test_core
(正常/不可信/多账号/B1-B4, 903 行)、quota_display_test_matrix1
(B5-B8, 1,423 行)、quota_display_test_matrix2 (B9-B12,
1,250 行)、quota_display_test_matrix3 (B13-B17/widget,
933 行); 五文件 ceiling 进 test_size_redundancy_guard 只许降。
`fleet-kit/tests/test_runway_midjourney_connector.py` 5,108 行
按域 move-only 拆: runway_midjourney_doc (常量/归一化/doc
pin/strict json, 447 行), runway_midjourney_scan 门面 (46 行,
只依赖 doc 模块) + 7 段 exec 进门面命名空间 (scan_core 158 行,
scan_grammar 365 行, scan_encoded 226 行, scan_binding 339 行,
scan_views 335 行, scan_schema 322 行, scan_template 189 行);
二拆 (2027-01-01) 测试体按 attempt 域逐字 exec 进门面命名空间
(nodeid 不变, 同 test_agent_connect 模式): 门面 109 行
(docstring/imports/分段加载器), runway_connector_test_
templates 237、matrix 342、attempt47 284、attempt48_49
405、attempt50_51 266、attempt52 310、attempt53_54 473、
split_pins 379 行; ceiling 进 test_size_redundancy_guard 只许降。
`flutter-app/lib/core/third_party_connectors_store.dart`
2,835 行按域 move-only 拆 part 文件 (单类方法逐字搬移,
静态改顶层同名函数, 公开 API 不变): 主文件 434 行
(模型/身份清洗/core 抽象类跨域声明/门面), store_local
(本机账号索引/残留, 246 行)、store_pending (待删队列/
意图登记与 _IntentEntry/_Cluster/_ExecOutcome, 616 行)、
store_cluster (身份聚类/复核, 464 行)、store_execute
(执行器/显式保存断开轮次, 506 行)、store_connect
(列表/连接入口, 355 行)、store_save (落盘/断开/读密钥,
406 行); 七文件 ceiling 进 test_size_redundancy_guard
只许降 (third_party_connectors.dart ceiling 85->91 仅
新增 6 条 part 指令)。
`flutter-app/lib/core/third_party_connectors_verify.dart`
2,491 行按域 move-only 拆 part 文件 (顶层函数逐字搬移,
同 library 私有名/公开 API 不变): verify 主段 161 行
(provider/label 清洗/token 规范), verify_comms_pay
(通讯/媒体/支付 label 与 data-pay 探针失败, 341 行)、
verify_collab (Dropbox/稳定 id/协作批, 290 行)、
verify_cloud (Salesforce/HubSpot/Vercel/Sentry/GCP/Azure/
AWS, 480 行)、verify_bundle (凭据包/SigV4, 152 行)、
verify_ai (Runway/ElevenLabs/Replicate/HF/Kling 与身份
helper, 189 行)、verify_dispatch (verifyThirdPartyKey
分发/Microsoft Graph, 884 行); 七文件 ceiling 进
test_size_redundancy_guard 只许降 (third_party_connectors
.dart ceiling 91->97 仅新增 6 条 part 指令)。
`fleet-kit/scripts/agent_connect.py` 2,596 行按域 move-only
拆 part 文件 (打包核查: build_hub_payload 只带 gen_keys.py,
本脚本是成员侧从仓库取的; 门面 238 行留 docstring/imports/
常量与分段加载器, 九段 core 314/auth_backoff 221 (#jty691
纯新增兄弟: 认证熔断+messages 分页, 旧段 ceiling 不动,
watch 464->460 改委托)/redeem 145/tasks 323/
watch 460/files 315/memory 123/skills 365/cli 362 逐字
exec 进门面命名空间, 共享全局与 monkeypatch 语义不变,
入口路径不变; 指令包已改下载 agent_connect.py 连同
agent_connect_*.py 分段到同一目录); 十文件 ceiling 进
test_size_redundancy_guard 只许降。
`fleet-kit/tests/test_quota_sync.py` 2,475 行按域 move-only
拆 part 文件 (门面 98 行留 imports/常量/fixture/共享 helper
与分段加载器, 五段 quota_sync_core 402/v261 640/r30_r33
442/r34_r36 425/r37_split 508 逐字 exec 进门面命名空间,
同 agent_connect 模式; part 无 test_ 前缀不被 pytest 独立
收集, 56 个测试 nodeid/顺序/parametrize/xfail 不变);
六文件 ceiling 进 test_size_redundancy_guard 只许降。
`flutter-app/test/connector_cloud_sync_test.dart` 2,435 行
按域 move-only 拆 part 文件 (test 块逐字搬移, 32 test
名/顺序不变, 无 group): 主文件 22 行 (imports/part 指令/
main 注册), connector_cloud_sync_test_support (共享假
存储/假 API/种子 helper, 527 行)、_basic (恢复/降级/轮换/
墓碑/身份基础族, 498 行)、_r3 (attempt3 R3 五族矩阵,
464 行)、_r4 (等戳/删除/交错矩阵, 342 行)、_r5_r6
(补推/意图矩阵, 611 行); 六文件 ceiling 进 test_size_redundancy_guard 只许降。
`fleet-kit/app/quota_sync.py` 2,323 行按域 move-only 拆 part
文件 (门面 121 行留 docstring/imports 与分段加载器, 八段
limits 156/normalize 325/variants 233/shapes 271/binding
517/value 211/write 267/read 273 逐字 exec 进门面命名空间,
同 agent_connect 模式, 共享全局/lru_cache/monkeypatch/导入面
不变; 打包核查: build_hub_payload 递归拷贝 fleet-kit/app 且
保留 .py, 分段随门面进 payload; deletion 回归测试改读门面+
分段拼接, 断言不变); 九文件 ceiling 进
test_size_redundancy_guard 只许降。
`fleet-kit/tests/test_plugins_entry_gate.py` 2,138 行按域
move-only 拆 part 文件 (门面 178 行留 docstring/imports/
共享 helper/env fixture 与分段加载器, 七段 rows1_19 242/
rows20_38 271/rows39_50_extra 385/boundary_limitations
118/wuse_a 413/wuse_b_l09 300/wuse_l10_c 267 逐字 exec
进门面命名空间, 同 test_quota_sync 模式; part 无 test_
前缀不被 pytest 独立收集, 90 个测试 nodeid/顺序不变;
gate2 m01 与 a12/l15 直读改读门面+分段拼接, 断言不变);
八文件 ceiling 进 test_size_redundancy_guard 只许降。
`fleet-kit/tests/test_agent_connect.py` 1,958 行按域
move-only 拆 part 文件 (门面 46 行留 docstring/imports/
_load 共享 helper 与分段加载器, 九段 inbox_dm 210/
skills_install 453/files 125/request_retry 126/redeem 178/
skills_sync 154/etag_paging 222/inbox_incremental 467/
auth_backoff 176 (#jty691 纯新增兄弟)
逐字 exec 进门面命名空间, 同 test_quota_sync 模式; part
无 test_ 前缀不被 pytest 独立收集, 71 个测试 nodeid/顺序/
parametrize 不变); 十文件 ceiling 进
test_size_redundancy_guard 只许降。
`fleet-kit/tests/test_mcp_approval_tiers_regressions.py` 1,697
行按域 move-only 拆 part 文件 (门面 116 行留
docstring/imports/常量/hub fixture/共享 helper 与分段
加载器, 五段 core 351/f6r_payloads 183/f6r_matrix 271/
f6r_blob_fleet 394/round11_12 405 逐字 exec 进门面
命名空间, 同 test_agent_connect 模式; part 无 test_
前缀不被 pytest 独立收集, 24 个测试 nodeid/顺序/skip
不变); 六文件 ceiling 进 test_size_redundancy_guard
只许降。
`fleet-kit/app/secret_vault.py` 1,889 行按域 move-only 拆 part
文件 (门面 133 行留 docstring/imports 与分段加载器, 七段
core 380/metadata 263/connector 336/pair_write 295/crud 218/
access 145/audit 144 逐字 exec 进门面命名空间, 同 quota_sync
模式, 共享全局/哨兵恒等/monkeypatch/导入面不变; 打包核查:
build_hub_payload 递归拷贝 fleet-kit/app 且保留 .py, 分段随
门面进 payload); 八文件 ceiling 进 test_size_redundancy_guard
只许降。
`fleet-kit/app/group_collab.py` 1,836 行按域 move-only 拆 part
文件 (门面 88 行留 docstring/imports 与分段加载器, 九段
core 97/context 166/plan 245/commander 186/create 172/
outcomes 240/dispatch 284/recover 125/reconcile 261 逐字 exec
进门面命名空间, 同 secret_vault 模式, 共享全局/monkeypatch/
导入面不变; 打包核查: build_hub_payload 递归拷贝 fleet-kit/app
且保留 .py, 分段随门面进 payload); 十文件 ceiling 进
test_size_redundancy_guard 只许降。
`flutter-app/lib/core/connector_sync_pipeline.dart` 1,844 行
按域 move-only 拆 part 文件 (主文件 13 行留文件头与 part 指令,
无 import; 八段 models 300/input 115/actions 179/helpers 223/
adjudicate 299/repush 260/no_intent 154/veto 318 逐字同库
part, 公开 API 不变); 九文件 ceiling 进
test_size_redundancy_guard 只许降。
`chrome-extension/popup.js` 1,799 行按域 move-only 拆 ES
模块 (popup.html 仍以 module 加载 popup.js 门面 208 行留
bind/init; popup-core 190 留 DOM/共享 state 对象/纯 helper,
原顶层 let 改 state.* 同一份读写; 域模块 agents 237/conv
168/upload 166/settings 173/update 151/palette 53/
connectors 44/tasks 129/approvals 175/realtime 167 逐字
加 export 与跨域 import, 函数声明循环导入求值冒烟通过);
十二文件 ceiling 进 test_size_redundancy_guard 只许降。
`octopus/fleet/board.py` 1,661 行按域 move-only 拆 part
文件 (门面 124 行留 imports/纯 helper 与分段加载器, Board
方法按域逐字进 mixin part core 162/validate 217/tasks 180/
claim 261/review 266/lifecycle 214/questions 233, 渲染函数
render 54, 逐字 exec 进门面命名空间, 同 secret_vault 模式,
Board 继承 mixin, 公开 API/monkeypatch 不变; 打包核查:
build_hub_payload 递归拷贝 octopus/ 且保留 .py, 分段随门面
进 payload); 九文件 ceiling 进 test_size_redundancy_guard
只许降。
`fleet-kit/app/workflows.py` 1,716 行按域 move-only 拆 part
文件 (门面 94 行留 docstring/imports 与分段加载器, 十段
core 78/templates 305/validate 93/helpers 200/public 136/
create 150/advance 185/evaluate 175/review 213/control 116
逐字 exec 进门面命名空间, 同 secret_vault 模式, 共享全局/
monkeypatch/导入面不变; 打包核查: build_hub_payload 递归
拷贝 fleet-kit/app 且保留 .py, 分段随门面进 payload);
十一文件 ceiling 进 test_size_redundancy_guard 只许降。
`fleet-kit/app/group_chats.py` 1,482 行按域 move-only 拆 part
文件 (门面 131 行留 docstring/imports/常量/异常与分段加载器,
七段 helpers 107/ack 59/views 228/chats 311/messages 316/
timeline 251/handoff 107 逐字 exec 进门面命名空间, 同
secret_vault 模式, 共享全局/list cache 锁/hook 注册/
monkeypatch/导入面不变; 打包核查: build_hub_payload 递归
拷贝 fleet-kit/app 且保留 .py, 分段随门面进 payload);
八文件 ceiling 进 test_size_redundancy_guard 只许降。
`fleet-kit/app/oauth_hub.py` 1,417 行按域 move-only 拆 part
文件 (门面 66 行留 docstring/imports 与分段加载器, 九段
core 207/keys 59/provider 202/flow 202/tokens 91/disconnect
68/refresh 280/switch 176/audit 94 逐字 exec 进门面命名空间,
同 secret_vault 模式, 共享全局 transport/monkeypatch/导入面
不变; 打包核查: build_hub_payload 递归拷贝 fleet-kit/app
且保留 .py, 分段随门面进 payload); 十文件 ceiling 进
test_size_redundancy_guard 只许降。

## 2. 前端: 共用与页面隔开

`flutter-app/lib/` 四层, 依赖只许向下, 共用代码不进页面文件:

| 层 | 目录 | 放什么 | 不放什么 |
|---|---|---|---|
| 入口 | `main.dart` | 装配, 路由, 顶层状态 | 业务逻辑, 页面细节 |
| 页面 | `pages/` | 单页 UI 与页内状态 (agents/tasks/approvals/secrets/workflows 等) | 跨页共用组件/工具 |
| 共用组件 | `widgets/` | 跨页组件 (app_top_bar, chat_bubble_row, fleet_board_pane, markdown_view 等) | 页面专属逻辑 |
| 共用核心 | `core/` | 模型, api_client, 状态, 连接器, vendor_logos 等无 UI 或弱 UI 共用 | 页面 import |
| 主题 | `theme/app_theme.dart` | 颜色/字阶/玻璃材质单一源 | 页内私设色值 |

隔开规矩 (2026-12-30 实测现状, 新代码照此守):
- `pages/` 不互引: 跨页要用的东西先抽到 `widgets/` 或 `core/`
  再用。存量待拆 (2026-12-30 实测, 逐刀清): group_chat_pane 引
  LocalSendState/newDispatchKey/taskStatusLabel; agents_page
  引 global_board_pane/group_chat_pane/project_dialog/
  task_detail_page。上传共用件 (MIME 表/uploadMimeFor/大小
  显示/上限分块) 已抽 `core/upload_helpers.dart`, files_page
  不再引 agents_page; 种子成员 kSeedAgentIds/isDisplayMember
  已抽 `core/seed_agents.dart` (agents_page 只重导出保 main
  调用方不变), approvals/tasks/task_detail/workflows 不再
  为它引 agents_page。
- `core/` / `widgets/` / `theme/` 不 import `pages/` (实测 0 处)。
- 同一概念只许一个定义处: 状态词, quota 显示, 文件大小
  显示 (core/upload_helpers.formatFileSize, models 只重导出),
  vendor logo 表都是单一源, 页面只引用不复制。本地厂商/角色
  映射与三栏宽度持久化单一源 `core/vendor_store.dart`
  (VendorStore/parsePaneWidths, vendor_logos re-export 保调用方
  import 不变), logo 表文件只管 logo。时间格式单一源
  `core/time_format.dart` (twoDigit/formatHourMinute/
  formatLocalDateTime[Seconds]/formatLocalDate/
  formatLocalMonthDayTime, null 文案由调用方传), 页面禁再写
  _formatTime/_fmtTime 私有副本。
- 巨文件只许变小: third_party_connectors.dart (已拆 part: defs/store/verify/custom)。
  agents_page.dart 已拆 part (2026-12-31): 主文件 336 行只留门面/core 抽象/
  字段与生命周期, 顶层 helper 进 agents_page_helpers.dart (116), 状态方法按域
  逐字进 agents_page_state_{data,scope,status,ops,menu,build,bars,contacts}.dart
  (216/308/366/292/317/179/229/462), 新逻辑进对应 part, 不回堆主文件。
  group_chat_pane.dart 已拆 part (dialogs/view/entry/actions,
  主文件只留常量/纯函数/行与头像), 新逻辑进对应 part。
  fleet_board_pane.dart 已拆 part (2026-12-31): 主文件 350 行只留
  门面/core 抽象/字段与生命周期, 状态方法按域逐字进
  fleet_board_pane_state_{toolbar,actions,status,columns}.dart
  (259/369/270/260), 卡/模板问答/未回抽屉进
  fleet_board_pane_{card,template_question,acks}.dart (295/218/322),
  新逻辑进对应 part, 不回堆主文件。
  approvals_page.dart 已拆 part (2026-12-31): 主文件 461 行只留
  门面/core 抽象/字段与生命周期/build, 状态方法按域逐字进
  approvals_page_{load,decide,grants,members,perms,dialogs,card}.dart
  (226/393/230/199/220/279/294), 新逻辑进对应 part, 不回堆主文件。
  tasks_page.dart 已拆 part (2026-12-31): 主文件 354 行只留
  third_party_connectors_section.dart 已拆 part (2026-12-31): 主文件
  273 行只留门面/core 抽象/字段与生命周期/build, 状态方法按域逐字进
  third_party_connectors_section_{connect,hub,ui,custom_ops}.dart
  (248/83/130/119), 卡/账号行/连接弹窗/自定义/Hub 行进
  third_party_connectors_section_{card,account,dialog,custom,hub_rows}.dart
  (188/104/297/341/255), 新逻辑进对应 part, 不回堆主文件。
  门面/core 抽象/字段与生命周期/build, 状态方法按域逐字进
  tasks_page_{load,questions,create,fleet,fleet_nav,actions,toolbar,sections}.dart
  (109/153/102/336/179/194/125/182), 列表项/新建对话框进
  tasks_page_{item,dialog}.dart (155/282), 新逻辑进对应 part,
  不回堆主文件。
  api_client.dart 已拆 part 文件 (core/api_client_models/core/agents/
  account/tasks/memories/fleet/groups/skills/helpers.dart; 主文件只留
  门面与公开静态常量, core 抽象类 + 域 mixin, 新接口进对应域 part)。
  secrets_page.dart 已拆 part (2026-12-31): 主文件 192 行只留
  门面/core 抽象/字段与生命周期/build, 状态方法按域逐字进
  secrets_page_{load,body,smtp_card,smtp_dialog,card,dialogs,
  grants_actions,temp_grants,audit}.dart
  (92/223/127/295/201/290/231/165/210), 新逻辑进对应 part,
  不回堆主文件。
  quota_display.dart 已拆 part 文件 (core/quota_display_fold/segment/stem/
  descriptive/binding/strip/tables.dart, 主文件只留公开 API 与解析门面),
  新逻辑进对应 part, 不回堆主文件、不把共用逻辑继续堆进页面。
  main.dart / models.dart 已拆 part 文件 (lib/main_*.dart /
  core/models_*.dart), 新代码进对应 part, 不回堆主文件。
  l10n_en.dart 已拆 part 文件 (core/l10n_en_1..4.dart, 主文件
  只 spread 合并 _kEnglishStrings1..4), 新译文进对应 part。

## 3. Logo 回归清单

单一源: `flutter-app/lib/core/vendor_logos.dart`
(VENDOR_LOGOS 表 + kVendorAliases 别名 + vendorKey();
VendorAvatar 组件在 widgets/vendor_avatar.dart, 本地存储在
core/vendor_store.dart, 两者由 vendor_logos re-export)。资产在 `flutter-app/assets/vendor/logo-*.png`,
逐个登记在 `flutter-app/pubspec.yaml`。应用自身 logo 在顶栏
(widgets/app_top_bar.dart), 与 vendor logo 是两回事, 不混。

改 logo 表 / 别名 / 资产 / VendorAvatar 时逐项核:
- [ ] 新 vendor: VENDOR_LOGOS 加键, 资产文件入
      assets/vendor/, pubspec.yaml 同步登记一行, 三处齐全。
- [ ] 别名: 产品自报名写法进 kVendorAliases, 不在页面里私加
      if 判断; 裸名与产品标不混 (如 deepseek 与
      deepseek-harness 是两个标)。
- [ ] 未知 vendor: 露中性占位, 不露首字母, 绝不挂错 logo。
- [ ] 显示面逐个看: Agents 列表/大圆, 会话头, 注册预览,
      聊天行 (widgets/chat_bubble_row.dart), 群聊
      (pages/group_chat_pane.dart), 任务详情, 密钥页,
      工作流页, 项目弹窗。
- [ ] 顶栏应用 logo + Hubay 字样 + 页标题同线 (app_top_bar)。
- [ ] 跑测试: flutter-app/test/vendor_logos_test.dart,
      chat_bubble_row_test.dart, agent_sort_test.dart,
      app_top_bar_test.dart, audit_a1_a5_test.dart。
- [ ] 真机/截图未验时标 UNKNOWN, 不以 CI 绿冒充 logo 已验。

体积冗余查 (机器护栏, fleet-kit/tests/test_size_redundancy_guard.py):
巨文件行数 ceiling 只许降不许升, 新文件超 4000 行拦截;
logo 资产表/文件/pubspec 三处一致, 每资产登记恰一次,
无同字节重复拷贝, 单资产不超 256KB。
契约清单: docs/contract-inventory.md (G-40 两张表之二, 每契约单源/消费方/守卫/重复风险一行, 改契约同 PR 改表)。
