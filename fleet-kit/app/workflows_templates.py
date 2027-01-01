TEMPLATES = (
    {
        "id": "pilot-research-produce",
        "name": "2 步试点：研究 -> 产出",
        "version": 1,
        "created_by": "builtin",
        "steps": [
            _step(
                1, "研究", "researcher", "user_input",
                "目标：{user_input}\n请围绕目标完成研究，整理成一份研究产物。",
                ["研究产物已上传到本任务", "研究结论覆盖目标中的每个要点"],
            ),
            _step(
                2, "产出", "producer", "previous_artifact",
                "目标：{user_input}\n上一步的研究产物：\n{previous_artifacts}\n"
                "请先读取上述产物，再基于它完成最终产出。",
                ["已读取上一步研究产物并以其为依据", "最终产物已上传到本任务"],
            ),
        ],
    },
    {
        "id": "comic-4step",
        "name": "4 步漫剧：剧本 -> 分镜 -> 视频 -> 配音",
        "version": 1,
        "created_by": "builtin",
        "steps": [
            _step(
                1, "剧本", "writer", "user_input",
                "目标：{user_input}\n请写出漫剧剧本。",
                ["剧本产物已上传到本任务", "剧本覆盖目标中的人物与情节"],
            ),
            _step(
                2, "分镜", "storyboard", "previous_artifact",
                "目标：{user_input}\n上一步的剧本产物：\n{previous_artifacts}\n"
                "请基于剧本产出分镜。",
                ["已读取上一步剧本产物并以其为依据", "分镜产物已上传到本任务"],
            ),
            _step(
                3, "视频", "video", "previous_artifact",
                "目标：{user_input}\n上一步的分镜产物：\n{previous_artifacts}\n"
                "请基于分镜生成视频。",
                ["已读取上一步分镜产物并以其为依据", "视频产物已上传到本任务"],
                paid=True,
            ),
            _step(
                4, "配音", "voice", "previous_artifact",
                "目标：{user_input}\n上一步的视频产物：\n{previous_artifacts}\n"
                "请为视频完成配音。",
                ["已读取上一步视频产物并以其为依据", "配音产物已上传到本任务"],
                paid=True,
            ),
        ],
    },
    {
        "id": "code-dev-3step",
        "name": "3 步代码开发：需求拆解 -> 编码 -> 测试",
        "version": 1,
        "created_by": "builtin",
        "steps": [
            _step(
                1, "需求拆解", "planner", "user_input",
                "目标：{user_input}\n请把需求拆成可执行的开发任务清单，写明验收标准。",
                ["任务清单产物已上传到本任务", "每个任务都写明验收标准"],
            ),
            _step(
                2, "编码", "coder", "previous_artifact",
                "目标：{user_input}\n上一步的任务清单产物：\n{previous_artifacts}\n"
                "请按清单完成编码，交付代码变更说明。",
                ["已读取上一步任务清单产物并以其为依据", "代码变更说明产物已上传到本任务"],
            ),
            _step(
                3, "测试", "tester", "previous_artifact",
                "目标：{user_input}\n上一步的代码变更产物：\n{previous_artifacts}\n"
                "请运行测试并整理测试报告，失败项写明原因。",
                ["已读取上一步代码变更产物并以其为依据", "测试报告产物已上传到本任务"],
            ),
        ],
    },
    {
        "id": "content-3step",
        "name": "3 步内容创作：选题大纲 -> 成稿 -> 配图",
        "version": 1,
        "created_by": "builtin",
        "steps": [
            _step(
                1, "选题大纲", "outliner", "user_input",
                "目标：{user_input}\n请定选题并写出内容大纲。",
                ["大纲产物已上传到本任务", "大纲覆盖目标中的主题与受众"],
            ),
            _step(
                2, "成稿", "author", "previous_artifact",
                "目标：{user_input}\n上一步的大纲产物：\n{previous_artifacts}\n"
                "请按大纲写成完整稿件。",
                ["已读取上一步大纲产物并以其为依据", "成稿产物已上传到本任务"],
            ),
            _step(
                3, "配图", "illustrator", "previous_artifact",
                "目标：{user_input}\n上一步的成稿产物：\n{previous_artifacts}\n"
                "请为稿件配图并说明每张图的位置。",
                ["已读取上一步成稿产物并以其为依据", "配图产物已上传到本任务"],
            ),
        ],
    },
    {
        "id": "data-research-3step",
        "name": "3 步数据调研：采集 -> 分析 -> 报告",
        "version": 1,
        "created_by": "builtin",
        "steps": [
            _step(
                1, "采集", "collector", "user_input",
                "目标：{user_input}\n请采集相关数据并注明来源与时间。",
                ["数据产物已上传到本任务", "每条数据都注明来源与时间"],
            ),
            _step(
                2, "分析", "analyst", "previous_artifact",
                "目标：{user_input}\n上一步的数据产物：\n{previous_artifacts}\n"
                "请分析数据，给出结论和依据。",
                ["已读取上一步数据产物并以其为依据", "分析产物已上传到本任务"],
            ),
            _step(
                3, "报告", "reporter", "previous_artifact",
                "目标：{user_input}\n上一步的分析产物：\n{previous_artifacts}\n"
                "请整理成调研报告，结论、依据、未知分开写。",
                ["已读取上一步分析产物并以其为依据", "报告产物已上传到本任务"],
            ),
        ],
    },
    {
        "id": "support-followup-3step",
        "name": "3 步客服跟进：问题归类 -> 回复草稿 -> 跟进确认",
        "version": 1,
        "created_by": "builtin",
        "steps": [
            _step(
                1, "问题归类", "triage", "user_input",
                "目标：{user_input}\n请把客户问题归类并标出紧急程度。",
                ["归类产物已上传到本任务", "每个问题都标了类别与紧急程度"],
            ),
            _step(
                2, "回复草稿", "drafter", "previous_artifact",
                "目标：{user_input}\n上一步的归类产物：\n{previous_artifacts}\n"
                "请逐条写回复草稿，只写草稿不直接发送。",
                ["已读取上一步归类产物并以其为依据", "回复草稿产物已上传到本任务"],
            ),
            _step(
                3, "跟进确认", "followup", "previous_artifact",
                "目标：{user_input}\n上一步的回复草稿产物：\n{previous_artifacts}\n"
                "请整理跟进清单：谁、跟进什么、何时确认。",
                ["已读取上一步回复草稿产物并以其为依据", "跟进清单产物已上传到本任务"],
            ),
        ],
    },
    {
        "id": "comic-full-7step",
        "name": "漫剧全流程：拆文 -> 资产 -> 剧本 -> 分镜 -> 提示词 -> 审查 -> 成片",
        "version": 1, "created_by": "builtin",
        "steps": [
            _step(1, "拆文", "analyst", "user_input",
                  "目标：{user_input}\n请拆解原文：人物、情节、冲突与可视化要点。",
                  ["拆文产物已上传到本任务", "人物与情节要点齐全"]),
            _step(2, "角色/场景/道具资产", "asset_designer", "previous_artifact",
                  "目标：{user_input}\n上一步拆文产物：\n{previous_artifacts}\n请产出角色、场景、道具资产清单与设定。",
                  ["已读取上一步拆文产物", "资产清单产物已上传到本任务"]),
            _step(3, "剧本", "writer", "previous_artifact",
                  "目标：{user_input}\n上一步资产产物：\n{previous_artifacts}\n请写出漫剧剧本。",
                  ["已读取上一步资产产物", "剧本产物已上传到本任务"]),
            _step(4, "分镜", "storyboard", "previous_artifact",
                  "目标：{user_input}\n上一步剧本产物：\n{previous_artifacts}\n请产出分镜表。",
                  ["已读取上一步剧本产物", "分镜产物已上传到本任务"]),
            _step(5, "图/视频提示词", "prompt_writer", "previous_artifact",
                  "目标：{user_input}\n上一步分镜产物：\n{previous_artifacts}\n请为每镜写图与视频生成提示词。",
                  ["已读取上一步分镜产物", "提示词产物已上传到本任务"]),
            _step(6, "审查", "editor", "previous_artifact",
                  "目标：{user_input}\n上一步提示词产物：\n{previous_artifacts}\n请审查一致性与合规，列出须改项。",
                  ["已读取上一步提示词产物", "审查结论产物已上传到本任务"]),
            _step(7, "成片", "video", "previous_artifact",
                  "目标：{user_input}\n上一步审查产物：\n{previous_artifacts}\n请按审查结论生成成片并说明文件位置。",
                  ["已读取上一步审查产物", "成片产物已上传到本任务"], paid=True),
        ],
    },
    {
        "id": "lead-parallel-3step",
        "name": "Lead 并行：拆任务 -> 多 worker 并行 -> 汇总复核",
        "version": 1, "created_by": "builtin",
        "steps": [
            _step(1, "拆任务", "lead", "user_input",
                  "目标：{user_input}\n请拆成可并行的子任务，写明每个子任务的负责人角色与验收标准。",
                  ["拆分产物已上传到本任务", "每个子任务都有验收标准"]),
            _step(2, "多 worker 并行", "worker", "previous_artifact",
                  "目标：{user_input}\n上一步拆分产物：\n{previous_artifacts}\n请组织多 worker 并行完成子任务并汇总各子任务产物。",
                  ["已读取上一步拆分产物", "并行结果汇总产物已上传到本任务"]),
            _step(3, "汇总复核", "lead", "previous_artifact",
                  "目标：{user_input}\n上一步并行结果产物：\n{previous_artifacts}\n请汇总并逐项对照验收标准复核。",
                  ["已读取上一步并行结果产物", "汇总复核产物已上传到本任务"]),
        ],
    },
    {
        "id": "business-branch-5step",
        "name": "业务分支自动化：触发 -> 查数据 -> AI 分诊 -> 护栏 -> 分渠道通知/指派",
        "version": 1, "created_by": "builtin",
        "steps": [
            _step(1, "触发", "trigger", "user_input",
                  "目标：{user_input}\n请确认触发条件与本次输入，整理成事件说明。",
                  ["事件说明产物已上传到本任务"]),
            _step(2, "查数据", "collector", "previous_artifact",
                  "目标：{user_input}\n上一步事件产物：\n{previous_artifacts}\n请查询相关数据并注明来源。",
                  ["已读取上一步事件产物", "数据产物已上传到本任务"]),
            _step(3, "AI 分诊", "triage", "previous_artifact",
                  "目标：{user_input}\n上一步数据产物：\n{previous_artifacts}\n请分诊：类别、紧急程度、建议分支。",
                  ["已读取上一步数据产物", "分诊产物已上传到本任务"]),
            _step(4, "护栏", "guardrail", "previous_artifact",
                  "目标：{user_input}\n上一步分诊产物：\n{previous_artifacts}\n请按护栏规则核查：付费、对外发送、删数据等动作须先审批，不得直接执行。",
                  ["已读取上一步分诊产物", "护栏核查产物已上传到本任务"]),
            _step(5, "分渠道通知/指派", "dispatcher", "previous_artifact",
                  "目标：{user_input}\n上一步护栏产物：\n{previous_artifacts}\n请按分支整理通知/指派清单，注明渠道与负责人；未经审批不直接对外发送。",
                  ["已读取上一步护栏产物", "通知/指派清单产物已上传到本任务"]),
        ],
    },
    {
        "id": "design-3step",
        "name": "设计：参考采集 -> 风格/VI -> UI 生成",
        "version": 1, "created_by": "builtin",
        "steps": [
            _step(1, "参考采集", "collector", "user_input",
                  "目标：{user_input}\n请采集设计参考并注明来源。",
                  ["参考产物已上传到本任务", "每条参考注明来源"]),
            _step(2, "风格/VI", "designer", "previous_artifact",
                  "目标：{user_input}\n上一步参考产物：\n{previous_artifacts}\n请定风格与 VI：配色、字体、版式规则。",
                  ["已读取上一步参考产物", "风格/VI 产物已上传到本任务"]),
            _step(3, "UI 生成", "ui_generator", "previous_artifact",
                  "目标：{user_input}\n上一步风格/VI 产物：\n{previous_artifacts}\n请按 VI 生成 UI 并说明每屏用途。",
                  ["已读取上一步风格/VI 产物", "UI 产物已上传到本任务"], paid=True),
        ],
    },
    {
        "id": "research-produce-review-3step",
        "name": "3 步研究产出复核：研究 -> 产出 -> 复核",
        "version": 1, "created_by": "builtin",
        "steps": [
            _step(1, "研究", "researcher", "user_input",
                  "目标：{user_input}\n请围绕目标完成研究，注明来源。",
                  ["研究产物已上传到本任务", "结论注明来源"]),
            _step(2, "产出", "producer", "previous_artifact",
                  "目标：{user_input}\n上一步研究产物：\n{previous_artifacts}\n请基于研究完成产出。",
                  ["已读取上一步研究产物", "产出产物已上传到本任务"]),
            _step(3, "复核", "checker", "previous_artifact",
                  "目标：{user_input}\n上一步产出产物：\n{previous_artifacts}\n请逐项复核产出与目标是否一致，列出问题。",
                  ["已读取上一步产出产物", "复核结论产物已上传到本任务"]),
        ],
    },
    {
        "id": "standard-video-5step",
        "name": "标准视频制作：定目标 -> 导演规划 -> 能力层并行 -> 审片反馈 -> 经验入记忆",
        "version": 1, "created_by": "builtin",
        "steps": [
            _step(1, "定目标/拍板", "owner_proxy", "user_input",
                  "目标：{user_input}\n请整理成明确的视频目标与拍板事项：受众、时长、风格、禁区。",
                  ["目标产物已上传到本任务", "拍板事项逐条列明"]),
            _step(2, "导演规划", "director", "previous_artifact",
                  "目标：{user_input}\n上一步目标产物：\n{previous_artifacts}\n开工先读记忆（偏好/规则/skill/账本），再拆任务、写提示词、派活；角色映射到已连接 agent，不绑死具体产品。",
                  ["已读取上一步目标产物", "规划与派活产物已上传到本任务"]),
            _step(3, "能力层并行干活", "crew", "previous_artifact",
                  "目标：{user_input}\n上一步规划产物：\n{previous_artifacts}\n画师/3D布景/演员/作曲/剪辑并行干活，汇总各工种产物。",
                  ["已读取上一步规划产物", "各工种产物汇总已上传到本任务"], paid=True),
            _step(4, "审片反馈", "editor", "previous_artifact",
                  "目标：{user_input}\n上一步能力层产物：\n{previous_artifacts}\n请审剧本/画面/声音/配乐并挑错，不合格项写明打回重做要求；最后一关是主人终审。",
                  ["已读取上一步能力层产物", "审片反馈产物已上传到本任务"]),
            _step(5, "经验写进记忆", "archivist", "previous_artifact",
                  "目标：{user_input}\n上一步审片产物：\n{previous_artifacts}\n请把可复用经验整理成记忆条目（偏好/规则/教训）。",
                  ["已读取上一步审片产物", "经验条目产物已上传到本任务"]),
        ],
    },
)

_TEMPLATES_BY_ID = {t["id"]: t for t in TEMPLATES}


def list_workflows(tenant_id=None):
    out = [_normalize_workflow(copy.deepcopy(t)) for t in TEMPLATES]
    if tenant_id:
        for row in db.list_workflow_templates(tenant_id):
            # Round 11 B3-R2: a stored template whose definition
            # snapshot is shape-poisoned is not listable/runnable;
            # skip it instead of handing consumers a crash shape.
            normalized = _normalize_workflow(_loads(row["definition"], None))
            if normalized is not None:
                out.append(normalized)
    return out


def get_workflow(workflow_id, tenant_id=None):
    template = _TEMPLATES_BY_ID.get(workflow_id)
    if template:
        return _normalize_workflow(copy.deepcopy(template))
    if tenant_id:
        row = db.get_workflow_template(tenant_id, workflow_id)
        if row:
            return _normalize_workflow(_loads(row["definition"], None))
    return None


_SLUG = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")


