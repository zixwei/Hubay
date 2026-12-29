# 首页工作台: 后台单一状态源 + 验收前置清单 + 输入框三态接口

状态: 设计定版待复核 (xuse 主建, 2026-12-29)。真界面首页在 guse 预览过 muse 验收后按本文实现; 预览未过不写真界面代码。
模型: LightVela deepseek-v4-pro-202606 实质二读起草 (5575 tokens), xuse 纠正三态派生口径后定版; muse FAIL 三态三处返工同模型二读 PASS (8107 tokens, 首试 reasoning 吃满改 max_tokens 后通)。

## 1. 单一状态源

| 项 | 定版 |
|---|---|
| 唯一真相 | Hub fleet Task 九态 (`octopus/fleet/models.py` TaskStatus) + conclusion + unresolved, 存 Hub DB 一处 |
| 废弃第二源 | Hub 任务 submitted/working/completed/failed/cancelled 生命周期只作 attempt 结果记录, 不再作卡状态; 读旧数据走 LEGACY_STATUS_MAP 一次迁移, 写路径只写九态 |
| 写入路径唯一 | 所有状态变更走 board 状态机 (TASK_TRANSITIONS 校验), 聊天/群聊/看板/首页都是同一状态机的不同入口, 不各自存状态 |
| 首页三态 | 纯读投影, 服务端派生, 客户端不可写, 不新增 home_status 字段 |
| 状态词 | 前台只说用户话 (待我定/进行中/已完成 + 卡在哪等谁), 九态黑话只在舰队二级入口 |

## 2. 三态派生规则 (用户视角: 要不要我动)

派生顺序自上而下, 命中即停。`me` = 当前登录用户。

| 序 | 条件 | 三态 | 前台文案 |
|---|---|---|---|
| 1 | status=done 且 conclusion.verdict=accepted | 已完成 | 已完成, 点开看证据 |
| 2 | status=void | 已完成 (默认隐藏, 筛选才显示) | 已作废 |
| 3 | unresolved 非空且裁决人=me | 待我定 | 等你裁决: <未决项一句话> |
| 4 | status=in_review 且 reviewer=me | 待我定 | 等你验收 |
| 5 | status=blocked 且卡点等待对象=me (含 R-01 操作卡待确认) | 待我定 | 卡在哪: <原因>, 等你<动作> |
| 6 | status=suspended 且恢复决定人=me | 待我定 | 已挂起, 等你定恢复或关闭 |
| 7 | status=done 且 conclusion.verdict 非 accepted (returned/delivered/空/无 conclusion) | 进行中 | 已交付待验收确认 (verdict=returned 时: 已打回待重开), 不算已完成 |
| 8 | conclusion.verdict=returned 且 status in (open/pending_handoff/claimed/in_progress/blocked) | 进行中 | 已打回, <负责人>重做中 (blocked 时附卡在哪等谁) |
| 9 | status=suspended 且恢复决定人非 me | 进行中 | 已挂起, 等<恢复决定人>定恢复或关闭 |
| 10 | 其余活跃态 (open/pending_handoff/claimed/in_progress/blocked/in_review 非 me 验收) | 进行中 | 谁在做 + 最新进展一句 |

注: open/pending_handoff 不自动进待我定, 只有需要主人本人动作时才进; 否则主人又成巡查员。序 3-6 待我定优先于序 7-10: blocked+returned 且等待对象=me 仍进待我定 (先要主人动作), in_review 带旧 returned verdict 按验收人归属 (序 4/10), suspended+returned 按恢复决定人归属 (序 6/9)。九态全覆盖: done 由序 1/7, void 由序 2, suspended 由序 6/9, 其余五态由序 3-5/8/10, 无无归属组合。

## 3. 验收前置清单 (进 in_review 前后端强制)

缺任一项拒绝进 in_review, 返回 422 + 错误码 + 缺项清单, 前端在任务条上逐项打勾展示, 不让验收人翻聊天找证据。

| # | 强制项 | 校验 | 错误码 |
|---|---|---|---|
| 1 | 状态前置 | claimed/in_progress/blocked 可进; done/void/open 不可 | IN_REVIEW_STATE_FORBIDDEN |
| 2 | 当前 attempt | 交付绑定当前 attempt 编号, 过期 attempt 交付只记参考不进审 | IN_REVIEW_STALE_ATTEMPT |
| 3 | 验收人 | reviewer 非空且 reviewer != 执行者 (含 lead=holder) | IN_REVIEW_REVIEWER_REQUIRED / SELF_ACCEPT_FORBIDDEN |
| 4 | 验收标准 | acceptance_criteria 非空, 每条含 text+check | IN_REVIEW_ACCEPTANCE_REQUIRED |
| 5 | 交付物证据 | deliverables 至少一项可打开链接/文件/截图, 结论一句话非空 | IN_REVIEW_DELIVERABLE_REQUIRED |
| 6 | exact head | 代码类交付绑定 head SHA, 验收结论只对该 head 有效 | IN_REVIEW_HEAD_REQUIRED |
| 7 | 未决项清零 | unresolved 为空 | IN_REVIEW_UNRESOLVED_EXISTS |
| 8 | 测试证据 | CI 结果或本地测试输出链接 (代码类); 非代码类写明核查方式 | IN_REVIEW_TEST_EVIDENCE_REQUIRED |

验收动作: 通过 -> done+accepted; 打回 -> open+returned, 理由必填, 原 attempt 保留可查。

## 4. 首页输入框三态接口契约

| 接口 | 契约 | 幂等/缓存 |
|---|---|---|
| POST /home/tasks 派活 | body: text 必填, assignee 可选 (空=总协调分派), attachments 可选; 返回 task_id + 三态 + 谁接了; 服务端建九态 open 卡并走既有唤醒 | Idempotency-Key 必填, 重复提交返回首次结果不建第二张卡 |
| GET /home/tasks?view=needs_me\|active\|done | 服务端按第 2 节派生; 每条: 一句话标题/负责人/最新进展一句/三态/九态/conclusion/updated_at; cursor 分页, 待我定按等待时长倒序 | ETag+If-None-Match 304, 配合 #jty691 缓存协商, 禁高频全量轮询 |
| POST /home/tasks/{id}/review 验收 | body: verdict=accepted\|returned, returned 时 reason 必填; 仅 reviewer 本人可调; 前置清单未齐返回 422 明细 | Idempotency-Key + If-Match(version), 冲突 409 返回当前 ETag |
| GET /home/tasks/{id} 详情 | 结论/证据链接/验收标准逐条 PASS-FAIL/attempt 记录, 验收区点开即看 | ETag 304 |

错误码统一: 401 未登录 / 403 非验收人 / 409 版本冲突或状态已变 / 422 前置清单缺项 (附 missing[]) / 429 限流 (带 Retry-After, 前端退避不重试刷量)。

## 5. 迁移与回滚

| 步 | 做法 |
|---|---|
| 迁移 | 旧 Hub 生命周期字段只读保留一版, 新写只写九态; LEGACY_STATUS_MAP 读时映射, 不批量改库 |
| 双读校验 | 上线首版首页三态与看板九态同源同查, 抽样对账不一致记日志不静默 |
| 回滚 | 首页入口可关 (feature flag), 关后回现有三栏, 状态数据无迁移不可逆项 |

## 6. 测试矩阵 (实现 PR 必须逐条附)

| 规则 | 测试名 |
|---|---|
| 三态派生 10 条序 | test_home_view_derivation_matrix |
| returned 活跃态命中序 8 不被序 10 吞 (open/blocked 非 me) | test_returned_active_hits_before_generic |
| done 非 accepted (returned/delivered/空) 进进行中不算已完成 | test_done_non_accepted_is_active |
| suspended 恢复决定人非 me 进进行中 | test_suspended_non_me_is_active |
| open 不进待我定 | test_open_task_not_needs_me |
| in_review reviewer=me 才待我定 | test_in_review_only_reviewer_needs_me |
| 前置清单 8 项逐项缺项 422 | test_in_review_checklist_missing_each |
| 执行者自验收拒绝 | test_self_accept_forbidden |
| 打回理由必填+returned 回进行中 | test_return_requires_reason |
| 派活幂等不建第二卡 | test_dispatch_idempotency_key |
| 三态列表 ETag 304 | test_home_list_etag_304 |
| 验收版本冲突 409 | test_review_if_match_conflict |
