# 状态真实性契约 (status-truth contract)

来源: Pulse (qunqin24/Pulse) `Docs/decisions/reported-figures.md` +
`Docs/refresh-and-data.md` (2026-12-29 读原文调研, muse 验收 PASS 后
主人批按推荐顺序第一件落地)。只借契约, 不借抓 cookie/未公开
endpoint, 不搬单机单用户假设。

## 1. 信封 schema (每个状态面都带)

```json
{
  "state": "working",
  "reported_state": "working",
  "freshness": "reported | stale | unknown",
  "as_of": "2026-12-29T18:00:00+00:00",
  "age_seconds": 42,
  "scope": {"tenant_id": "...", "subject_type": "member|task",
            "subject_id": "..."},
  "generation": 7,
  "source": "fleet-heartbeat | board",
  "stale_after_seconds": 1800
}
```

实现: `fleet-kit/app/status_truth.py` `truth_envelope()` (纯函数,
服务端时钟为锚, 报告方时钟不单独决定新鲜度)。

## 2. 三态口径

| freshness | 何时 | state 显示 | 禁止 |
|---|---|---|---|
| reported | 真报告且在新鲜窗内 | 报告值 | - |
| stale | 真报告但超 `stale_after_seconds` | 报告值 + 截至 `as_of` 时间 | 当现行状态显示; 绿点 |
| unknown | 无报告/坏状态/坏时间/未来超 5 分钟/坏行隔离 | 未知 | 显示空闲、0、离线、进行中; 进 active 排序 |

- 输入不足就不画, 不是画 0 (Pulse 原口径)。计数显式含 unknown
  单列, 总数 = 各态之和, 卡片与标题同源。
- 旧状态 (stale) 保留 last-good 带时间, 不删证据, 直到新证据覆盖。
- 凭据/报告失败不拿旧数冒充新鲜: 失败即 unknown 或 stale+时间。

## 3. scope 与 generation

- scope = tenant + subject_type + subject_id, 读写 key 全带 scope。
  换租户不继承: 新 scope 从 unknown 起, 不带旧租户 last-good。
- generation = 服务端序号 (任务 = task.version, 成员心跳 =
  Heartbeat.generation 服务端递增持久化)。旧 pass 不覆盖新结果:
  `accept_newer()` 只认同 scope + 更高 generation; legacy
  generation 缺失/0 为最低, 同 generation 按 as_of, 平局留旧。
- unknown 候选永不覆盖已知 last-good。

## 4. 落点

| 面 | 接线 |
|---|---|
| 首页三态 `/home/tasks` | 每卡 `truth` 信封 (generation=task.version, scope=tenant+task, as_of=snapshot.updated_at); 未知九态 -> `view=unknown` 不塞 active, counts 含 unknown; 前台未知卡单独提示区, 卡面显未知/截至时间; stale 卡面显"状态已过期 · 截至时间"不当现行状态, 刷新失败保留 last-good 列 + stale 横幅带上次成功时刻, 成员拉取失败明说未知/过期不静默清空, 旧加载后到不覆盖新结果 |
| 成员状态 `/agents` + board heartbeats | `status_truth` 信封 (generation=心跳 generation, scope=tenant+member); `presence_state`: 新鲜 online / 旧 stale / 无 unknown / 租约到期 lease_expired 保留; legacy `presence` online\|offline 保留兼容旧客户端, 新面只认信封 |
| 前台成员派生 | `AgentState.unknown`: 无新鲜证据不判空闲; 新鲜 idle/done 才空闲; 成员条绿点只给 reported 新鲜, 过期显截至时间 |

## 5. 兼容与缓存

- 旧客户端: legacy 字段保留, 但 unknown/stale 在旧视图不显示
  活跃、不显示 0 (前台默认 view=unknown, 不默认 active)。
- ETag 只哈希稳定字段: `age_seconds` 每秒变, 哈希前剥离
  (`stable_for_etag`), 否则 304 失效。
- 真机/真账号未验一律 UNKNOWN, 不靠信封宣称已通。

## 6. Work-session 租约 (2026-12-30)

拆文件/PR 等板外工作没有卡 attempt, 旧口径只靠人工 status file,
过期又被 watch 报 idle、keepalive 在线又把过期 working 判空闲,
于是干活显示空闲。现口径:

- 开始/续期: 派单到达 resident watch 自动忙 (通用标签
  「处理主人任务」, 不露内容); 领卡自动 working (既有); 每次
  被接受的 working 心跳续租。无 attempt 的 working 租约
  `WORK_SESSION_LEASE = 15 分钟` (`octopus/fleet/constants.py`),
  有 attempt 用卡租约。
- 释放: 只有显式新鲜 `idle`/`done` 报告释放为空闲/完成。
  status file 删除/过期不报 idle, 只停报。
- 超时: 租约到期或 working 报告超新鲜窗 (30 分钟) 一律
  `unknown`, 永不 idle。keepalive (`last_seen`) 只证 watch
  进程活着, 不续租、不清租、不把过期忙碌翻回在线/空闲。
- 派生单一源: `app/status_truth.py: work_session_state()`,
  `/agents` 行带 `work_session_state` +
  `work_session_lease_expires_at`, board heartbeats 同字段;
  卡 attempt 租约到期仍 `lease_expired` (可退回), 与
  work-session 过期 `unknown` 分开。前台 `deriveAgentState`
  同口径: 过期 working/租约降未知, 新鲜 idle 才空闲。
