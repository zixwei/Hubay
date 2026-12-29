# Hubay 模块所有权边界表

状态: 定版候选 (2026-12-29 ET, wuse 起草, muse 复核验收后生效) · 证据等级: Code (按 main 文件树盘点) · 真机 UNKNOWN (本文不涉及真机行为)

## 这张表管什么

管三件事: 一块代码归谁改、改它时必须连带改什么、什么不许顺手改。
不管排期、不管人选: 表里只写角色 (总协调 / 代码负责人 / 复核 / 监督 / 执行成员),
现在谁担任哪个角色以规则库 ROSTER 为准, 换人不改本文。

三条总则:

1. **一处事实一处正文。** 同一行为只在一个模块实现, 其他模块调用它, 不复制一份改。
   发现两处实现同一规则时, 先立卡收敛到一处, 不在功能 PR 里顺手删另一处。
2. **跨界改动先说清。** 一个 PR 改到两个以上所有权区时, PR 正文逐区写明为什么必须同改;
   说不清的拆开。复核按区逐项判, 一区 FAIL 不连累已 PASS 的区重审。
3. **边界靠测试钉, 不靠自觉。** 每区列的契约测试是该区边界的执行者;
   改边界 (接口、状态机、格式) 必须同 PR 改钉, 只改实现不改钉视为未完成。
4. **定义与执行分开。** 配置契约 (有哪些项、什么格式) 归服务端区定义, 部署执行 (注入值、轮换证书) 归运维面;
   质量门禁归测试区定义, CI 只执行门禁不另设一套; 插件与扩展只走公开扩展点, 宿主不为单个插件开私有口。

## 所有权区总表

| 区 | 路径 | 归口角色 | 拥有 (改这里算本区) | 不拥有 (改了算跨界) |
|---|---|---|---|---|
| Hub 服务端 | `fleet-kit/app/` (114 文件) | 代码负责人 | 路由、状态机、存储、鉴权、审计的服务端实现 | 桌面 UI 文案与布局; 协议 schema 本身 |
| Hub 运维面 | `fleet-kit/` 根文件、`fleet-kit/scripts/`、`fleet-kit/templates/` | 代码负责人, 监督核部署 | Dockerfile、compose、部署/升级脚本、连接模板 | 业务逻辑 (脚本里不许长业务规则, 规则回 `app/`) |
| 服务端测试 | `fleet-kit/tests/` (190 文件) | 改哪区谁补钉, 复核判钉是否够 | 契约钉、回归钉、变体矩阵 | 用测试改产品行为 (钉与实现冲突先判谁错, 不默认改钉) |
| 桌面端 | `flutter-app/lib/` (73 文件) | 执行成员改, 复核验收 | 页面、组件、本地状态、API 客户端解析 | 服务端规则的第二份实现 (前端禁用不替代服务端校验) |
| 桌面平台层 | `flutter-app/windows/`、`flutter-app/assets/`、`flutter-app/tool/` | 代码负责人 | Windows runner、安装器、打包、生成表工具 | 业务页面逻辑; 生成表手改 (改生成器再重跑) |
| 浏览器扩展 | `chrome-extension/` (25 文件) | 执行成员 | 扩展 popup/background/存储与自有测试 | Hub 协议语义 (扩展只消费, 不定义) |
| 协议 | `docs/protocol/`、`fleet-kit/protocol/` | 总协调定版, 复核核对 | envelope/event/tool/model-routing schema 与 golden | 任一端的私有字段 (新字段先入协议再入实现) |
| 插件包 | `plugins/octopus/`、`.agents/` | 执行成员 | 插件 manifest、MCP 配置、插件技能 | Hub 服务端行为 (插件是客户端, 不带服务端逻辑) |
| 文档 | `docs/`、`fleet-kit-docs/`、根 `README.md`/`WHITEPAPER.md` | 改哪区谁同步, 总协调管地图 | 设计、规格、运维手册、文档地图 | 把未实现写成已实现; 历史证据改写成现状 |
| CI 与发布 | `.github/workflows/`、`update-manifest.json` | 代码负责人, 监督核发布 | 流水线、发布资产、更新清单 | 业务代码 (流水线里不许藏修复逻辑) |
| 遗留区 | `prototype/`、`octopus/`、根 `tests/` | 总协调管冻结, 无人主动改 | 只读参考与旧测试 | 新功能落遗留区; 遗留与现行双写同一规则; 迁移出遗留另立卡写明目标区 |

## 服务端内部分区 (fleet-kit/app/)

服务端是最大一块, 区内再分五组。跨组调用走组间接口, 不直接摸对方存储。

| 组 | 代表文件 | 拥有 | 边界钉 (示例) |
|---|---|---|---|
| 身份与租户 | `identity/`、`login_identity.py`、`oauth_hub.py`、`oauth_mcp.py`、`tenant_isolation.py`、`tenant_key_rotate.py`、`tenant_export_delete.py`、`device_limit.py` | 登录、租户隔离、密钥轮换、导出删除 | 租户隔离与轮换测试; 跨租户读必须拒 |
| 密钥与安全 | `secret_vault.py`、`secret_scan.py`、`ssrf_guard.py`、`security_headers.py`、`policy_gate.py`、`sandbox.py`、`mcp_policy.py` | 密钥存取、扫描、出站守卫、审批分级 | 格式白名单与守卫变体矩阵; 明文不落日志 |
| 任务与协作 | `fleet.py`、`home_workbench.py`、`review_flow.py`、`group_chats.py`、`group_collab.py`、`projects.py`、`workflows.py`、`approvals.py`、`confirm_engine.py` | 任务板、验收、群聊、审批状态机 | 状态迁移全起点覆盖; 自验收必须拒 |
| 消息与实时 | `messaging/`、`events.py`、`outbox.py`、`outbound.py`、`wake_notify.py`、`wake_receiver.py`、`delivery_wake.py`、`a2a_push.py`、`traffic.py` | 事件、投递、唤醒、流量治理 | 投递三态与迟到写退役; 拒绝不报故障 |
| 连接器与额度 | `connectors.py`、`connector_failover.py`、`quota_adapters.py`、`quota_sync.py`、`api_adapter.py`、`remote_mcp.py`、`native_agents.py`、`vendor_runners.py`、`skillpedia.py` | 第三方接入、故障转移、额度同步 | 未启用零读取; 额度数字原报/估算分开 |
| 存储与可观测 | `storage/`、`memory_store.py`、`shared_files.py`、`backup.py`、`observability/`、`audit_page.py`、`status_truth.py`、`ledger.py` | 持久化、备份、审计、状态真实性 | 备份可恢复证明; 状态不报假在线 |
| 路由装配 | `main.py`、`routers/`、`config.py`、`embedded_hub.py` (在 `fleet-kit/`) | 入口装配、配置、内嵌 Hub | 路由表与注册表一致; 新路由必登记 |

未列名的 `app/` 文件按职责归入最近一组; 归不进去说明职责不清, 先在 PR 里写明归组再改。

## 桌面端内部分区 (flutter-app/lib/)

| 组 | 路径 | 拥有 | 边界 |
|---|---|---|---|
| 核心 | `lib/core/` (40 文件) | API 客户端、本地存储、事件流、登录控制、额度显示模型 | 解析防御: 非对象/缺字段不崩、未知显未知不显 0 |
| 页面 | `lib/pages/` (19 文件) | 各页布局与交互 | 页面不自创服务端规则; 状态以服务端读回为准 |
| 组件与主题 | `lib/widgets/`、`lib/theme/`、`lib/main.dart` | 通用组件、主题、入口装配 | 组件不带业务状态机; 主题改动全页截图核 |

## 跨界改动对照 (常见组合)

| 改动 | 必须同改 | 不许顺手改 |
|---|---|---|
| 服务端接口字段增删 | 桌面 `api_client.dart` 解析 + 两端测试 + 协议或规格文档 | 无关页面重排 |
| 状态机迁移规则 | 服务端钉全起点 + 桌面状态文案 + 卡模板规格 | 历史卡数据回填 (另立卡) |
| 密钥/鉴权路径 | 守卫变体矩阵 + 日志脱敏核 + 轮换/吊销实测记录 | 顺手放宽其他入口 |
| 额度/计费数字 | 原报与估算标注 + 显示测试 | 把估算写成原报 |
| 发布版本 | bump + Release 资产 + manifest 三步分开核 | 在 bump PR 夹功能 |
| 文档状态行 | 文档地图 `docs/README.md` 同 PR 登记 | 改写历史证据结论 |

## 冲突与裁决

- 两区对同一行为说法不一致: 以协议与契约钉为准, 文档其次, 聊天记录不算。
- 同一功能两个 PR 版本: 只合一个幸存者, 落选线独有好部分嫁接后再关 (既有规矩, 本文只登记落点)。
- 本表与代码现状不一致: 立卡改表或改代码, 不静默按表宣称现状; 改表走 docs PR, 总协调验收。
- 新目录/新模块落地: 同 PR 在本表加一行归组, 没归组的新模块不进 main。

## 维护

- 盘点基准: main 文件树 (2026-12-29 ET, 784 文件)。目录增删后更新计数与归组, 不必逐文件追。
- 本文只登记边界, 不登记进度; 进度在任务板, 结论在 PR 与卡。
