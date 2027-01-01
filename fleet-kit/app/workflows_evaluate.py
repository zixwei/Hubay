def _render_body(run, workflow, steps, step, step_def, attempt):
    order = step["step_order"]
    previous = []
    if step_def.get("input_from") == "previous_artifact" and order > 1:
        previous = _loads(steps[order - 2]["artifacts"], [], _is_artifact)
    previous_text = "\n".join(
        f"- {a['link']} (sha256={a['sha256']}, {a['content_type']}, {a['total_size']} 字节)"
        for a in previous
    ) or "- （无）"
    fixed_text = step_def.get("fixed_text")
    values = {
        "user_input": run["goal"],
        "previous_artifacts": previous_text,
        "fixed_text": fixed_text if isinstance(fixed_text, str) else "",
    }
    # One pass, so text inside the goal is never re-expanded.
    prompt_template = step_def.get("prompt_template")
    text = _PLACEHOLDER.sub(lambda m: values[m.group(1)],
                            prompt_template if isinstance(prompt_template, str) else "")
    lines = [
        f"[工作流「{workflow.get('name')}」· run {run['run_id']} · 第 {order}/{len(steps)} 步"
        f"「{step['name']}」· 第 {attempt} 次"
        + (f"/{_max_attempts(step_def)}" if attempt <= _max_attempts(step_def)
           else "（人工重试）") + "]",
        "",
        text,
    ]
    if attempt > 1 and step["failure_reason"]:
        lines += [
            "",
            f"上次未通过的原因：{step['failure_reason']}",
            "本次必须针对上述原因做出修改后再交付；与上次完全相同的产物不会通过验收。",
        ]
    lines += [
        "",
        "---",
        "交付要求（Hub 按以下规则自动验收，不通过不会进入下一步）：",
        "1. 产物按 T14 分块上传到本任务，并完成到 COMPLETED。",
        "2. 结束前发送的最后一条消息，payload 里带 workflow_report：",
        '   {"artifacts": [{"artifact_id": "...", "sha256": "..."}],',
        '    "checklist": [{"item": "<下列条目原文>", "pass": true, "note": "..."}]}',
        "3. checklist 逐条给出结果：",
    ]
    acceptance = step_def.get("acceptance")
    checklist = _str_list(acceptance.get("checklist")) \
        if isinstance(acceptance, dict) else []
    lines += [f"   - {item}" for item in checklist]
    return "\n".join(lines)


def _evaluate(step, step_def, task):
    """Mechanical acceptance of a completed step task (spec §3)."""
    acceptance = step_def.get("acceptance") if isinstance(step_def, dict) else None
    acceptance = acceptance if isinstance(acceptance, dict) else {}
    problems = []
    payload = None
    if task.get("report_message_id"):
        message = db.get_message_by_id(task["report_message_id"])
        if (
            message
            and message.get("task_id") == task["task_id"]
            and message.get("sender_agent_id") == task["agent_id"]
        ):
            payload = message.get("payload")
    report = payload.get("workflow_report") if isinstance(payload, dict) else None
    if not isinstance(report, dict):
        problems.append("执行 Agent 的报告里没有 workflow_report")
        report = {}
    completed = {
        a["artifact_id"]: a for a in artifact_service.list_artifacts(task)
        if a["status"] == "COMPLETED"
    }
    actual = {}
    for artifact_id in completed:
        try:
            actual[artifact_id] = artifact_service.read_artifact(task, artifact_id)["sha256"]
        except ValueError as exc:
            problems.append(f"产物 {artifact_id} 读取失败：{exc}")
    declared = report.get("artifacts")
    verified = []
    for entry in declared if isinstance(declared, list) else []:
        artifact_id = entry.get("artifact_id") if isinstance(entry, dict) else None
        sha256 = entry.get("sha256") if isinstance(entry, dict) else None
        if artifact_id not in completed:
            problems.append(f"报告声明的产物 {artifact_id} 不在本任务或未 COMPLETED")
        elif artifact_id not in actual:
            continue  # read failure already reported above
        elif not isinstance(sha256, str) or sha256.lower() != actual[artifact_id]:
            problems.append(f"产物 {artifact_id} 的 sha256 与 Hub 重算值不一致")
        elif all(v["artifact_id"] != artifact_id for v in verified):
            meta = completed[artifact_id]
            verified.append({
                "task_id": task["task_id"],
                "artifact_id": artifact_id,
                "sha256": actual[artifact_id],
                "content_type": meta["content_type"],
                "total_size": meta["total_size"],
                "link": f"/tasks/{task['task_id']}/artifacts/{artifact_id}",
            })
    if acceptance.get("artifact_required") and not verified:
        problems.append("没有通过 sha256 核对的产物")
    reported = {}
    entries = report.get("checklist")
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict) and isinstance(entry.get("item"), str):
            reported[entry["item"]] = entry
    checklist = []
    for item in _str_list(acceptance.get("checklist")):
        entry = reported.get(item)
        passed = isinstance(entry, dict) and entry.get("pass") is True
        note = str(entry.get("note", ""))[:500] if isinstance(entry, dict) else "报告未给出该条结果"
        checklist.append({"item": item, "pass": passed, "note": note})
        if not passed:
            problems.append(f"checklist 未通过：{item}")
    # Round 11 B3-R1: inner list[str] normalization at the one
    # acceptance gate; sorted(previous) can no longer TypeError.
    previous = _loads_acceptance(step.get("acceptance"))["artifact_shas"]
    if (
        step["attempt"] > 1 and previous and verified
        and sorted(v["sha256"] for v in verified) == sorted(previous)
    ):
        problems.append("本次交付的产物与上次完全相同，未做修改（G-11）")
    return {
        "attempt": step["attempt"],
        "task_id": task["task_id"],
        "passed": not problems,
        "problems": problems,
        "checklist": checklist,
        "artifact_shas": sorted(actual.values()),
    }, verified


def _settle(run, workflow, step, step_def, task):
    """A step's current task reached a terminal state. Returns True when
    the run changed and should be driven again."""
    order = step["step_order"]
    expect = {"status": STEP_DISPATCHED, "current_task_id": task["task_id"]}
    if task["status"] == "completed":
        result, verified = _evaluate(step, step_def, task)
        if result["passed"] and _reviewer_role(step_def):
            # Mechanical acceptance is necessary, not sufficient: the
            # designated reviewer agent decides before the run moves on.
            return _request_review(run, step, step_def, task, result, verified)
        if result["passed"]:
            if not db.update_workflow_step(
                run["run_id"], order, expect=expect,
                changes={"status": STEP_PASSED, "acceptance": json.dumps(result),
                         "artifacts": json.dumps(verified), "failure_reason": None},
            ):
                return False
            audit.record(run["tenant_id"], "workflow.step.accepted", run["run_id"], {
                "run_id": run["run_id"], "step_order": order, "task_id": task["task_id"],
                "artifacts": [v["artifact_id"] for v in verified],
                "principal": ENGINE_PRINCIPAL,
            })
            return _advance_past(run, workflow, order)
        reason = "验收未通过：" + "；".join(result["problems"])
        # The task itself stays completed; the reason goes on its card.
        db.set_task_failure_reason(task["task_id"], reason)
        retryable = True
    elif task["status"] == "failed":
        reason = task.get("failure_reason") or "任务失败（执行 Agent 未给出原因）"
        if not task.get("failure_reason"):
            db.set_task_failure_reason(task["task_id"], reason)
        result = {"attempt": step["attempt"], "task_id": task["task_id"], "passed": False,
                  "problems": [reason], "checklist": [], "artifact_shas": []}
        retryable = True
    else:
        reason = "任务被取消"
        result = {"attempt": step["attempt"], "task_id": task["task_id"], "passed": False,
                  "problems": [reason], "checklist": [], "artifact_shas": []}
        retryable = False
    return _reject(run, step, step_def, expect, task["task_id"], reason, result, retryable)


