# main.py 拆分盘点与护栏 (PR1)

证据等级: Local probe (fd277d3 实跑路由表收集 + 护栏测试, 见下)。
Real input UNKNOWN (未部署, 路由表为进程内收集)。

## 基线 (fd277d3, 2026-12-30)

`fleet-kit/app/main.py` 9,192 行, 持有 Hub 369 条路由中的 261 条
(其余 104 条已在 routers/ 与 app 内模块, 4 条 FastAPI 自带 docs)。
结构审计 (2026-12-29) 整改序第 1 项: 按路由前缀拆 `app/routers/`。
本 PR 只做盘点 + 护栏, 不搬任何 handler; 后续一前缀一 PR 机械搬运。

方法分布 (全表 369): POST 186 / GET 145 / DELETE 17 / PATCH 12 / PUT 9。
无重复 (method, path)。

### main.py 内 261 条按前缀

| 前缀 | 条数 | 前缀 | 条数 |
|---|---|---|---|
| fleet | 34 | workflow-runs | 8 |
| group-chats | 34 | files | 7 |
| tasks | 32 | ops | 6 |
| agents | 24 | workflows | 5 |
| memories | 15 | billing / a2a / github | 各 4 |
| auth | 12 | tenants / agent / nexus / events / approval-grants / webhooks / audit | 各 2 |
| oauth | 10 | csp-report / health / admin / import / tenant-key / bootstrap / connect-codes / connect / entitlement / internal / identity / search / needs-you | 各 1 |
| secrets / skills / deliveries | 各 9 | 合计 38 类前缀 | 261 |
| approvals | 8 | | |

### 已拆出 104 条 (先例, 照此形搬)

routers/: audit_s3_perms 16, adapters 10, dispatch_score 8, plugins 6,
push_tokens 5, audit_s3_connectors 5, audit_s3_secrets 5, inbox 3,
audit_s3_thirdparty 2 (共 60)。
app 内模块: runners 12, oauth_mcp 8, projects 7, blackboard 6, pwa 5,
home_workbench 4, remote_mcp 2 (共 44)。

## 护栏 (本 PR 落地)

1. 路由表冻结快照 `fleet-kit/tests/main_route_inventory.json`
   (369 条 "METHOD /path"), `test_main_route_inventory.py` 断言
   当前路由表与快照逐条相等。纯搬运零漂移; 真加/删路由必须同 PR
   重跑 `python scripts/route_inventory.py --write`, 让复核看见
   路由表 diff。收集器单一源 `app/route_inventory.py` (含 FastAPI
   0.163 懒加载 _IncludedRouter 递归), 脚本与测试共用, 不双写。
2. main.py 只许变小: 行数 ceiling 9,192、@app 路由 ceiling 261,
   测试断言不超。拆分 PR 同 PR 把 ceiling 降到新实际值, 永不调高。
   新路由一律进 `app/routers/`, 不再进 main.py。
3. 无重复 (method, path) 断言。

## 后续拆分批次建议 (一前缀一 PR, 派单定序)

先小而自包含练手感, 再啃大前缀; 每批: 搬 handler + 私有 helper
(共享 helper 先抽 `app/` 公共模块, 禁 routers 反向 import main),
快照零漂移, ceiling 下调, CI exact-head 绿, 独立复核。

1. memories 15 / skills 9 / deliveries 9 (中型, 耦合低)
2. auth 12 / oauth 10 / secrets 9 (注意 identity/secret_vault 边界)
3. approvals 8 / workflow-runs 8 / files 7 / ops 6 / workflows 5
4. agents 24
5. tasks 32 / fleet 34 / group-chats 34 (最大, 最后, 可再分片)
6. 长尾 1-4 条前缀随手收尾; main.py 终态只剩 app 装配 + middleware
   + include_router 注册。

风险: 导入环 (handler 用 main 内 helper/全局), 138 个测试文件
`from app.main import` 的导入面 (搬运后 main 仍导出 app, 不破),
路由注册顺序 (同路径通配顺序敏感处快照查不出, 靠既有测试 + 复核)。
