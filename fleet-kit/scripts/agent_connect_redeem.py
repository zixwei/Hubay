# Part of agent_connect.py (redeem/self-check/heartbeat); exec'd into the facade
# namespace in order -- not importable standalone. Split
# move-only 2026-12-31; body below is verbatim original.
def cmd_redeem(args) -> int:
    hub, code = parse_connect_string(args.connect_string)
    hub = (args.hub or hub or "").rstrip("/")
    if not hub:
        print("agent_connect: connect string has no hub URL; pass --hub",
              file=sys.stderr)
        return 2
    prev = {}
    if os.path.exists(args.state):
        try:
            prev = load_state(args.state)
        except (OSError, ValueError):
            prev = {}
    name = args.name or os.environ.get("OCTOPUS_AGENT_NAME") or prev.get("name", "")
    product = (args.product or os.environ.get("OCTOPUS_AGENT_PRODUCT")
               or prev.get("product", ""))
    status, data = request("POST", "/connect/redeem",
                           {"code": code, "display_name": name,
                            "product": product},
                           hub=hub, key="")
    if status != 200:
        detail = data.get("detail", data) if isinstance(data, dict) else data
        print(f"agent_connect: redeem failed: HTTP {status} "
              f"{detail}", file=sys.stderr)
        return 1
    # fail-closed 验形状再写 state: 200 坏形 (非对象/嵌套导出形/
    # 缺字段/坏型/空钥匙) 干净报错, 不崩溃、不写坏 state、不假连接。
    def _nonempty_str(v):
        return isinstance(v, str) and bool(v.strip())
    if (not isinstance(data, dict)
            or not _nonempty_str(data.get("agent_id"))
            or not _nonempty_str(data.get("tenant_id"))
            or not _nonempty_str(data.get("agent_key"))
            or ("name" in data and data["name"] is not None
                and not isinstance(data["name"], str))
            or ("product" in data and data["product"] is not None
                and not isinstance(data["product"], str))):
        print("agent_connect: redeem failed: Hub 返回形状不对 "
              "(缺 agent_id/tenant_id/agent_key 或字段坏型), "
              "没有保存连接。连接码可能已消耗, 请让主人重新生成。",
              file=sys.stderr)
        return 1
    agent_id = data["agent_id"].strip()
    save_state(args.state, {"hub": hub, "agent_id": agent_id,
                            "tenant_id": data["tenant_id"].strip(),
                            "name": data.get("name") or name,
                            "product": data.get("product") or product,
                            "agent_key": data["agent_key"]})
    label = data.get("name") or agent_id
    if data.get("product"):
        label += f" \u00b7 {data['product']}"
    print(f"connected as {label} (Active), state saved to {args.state}")
    # redeem 已成功、连接码已消耗: 自检只报状态, 失败绝不回滚、
    # 不改退出码, 免得上层重试 redeem 把一次性码再消耗一遍。
    _post_redeem_self_check(hub, agent_id, data["agent_key"],
                            args.state)
    if getattr(args, "watch", False):
        global HUB_URL, AGENT_ID, AGENT_KEY
        HUB_URL, AGENT_ID, AGENT_KEY = hub, agent_id, data["agent_key"]
        print("entering watch --loop --ack (Ctrl-C 退出, 连接不受影响)")
        try:
            return cmd_watch(argparse.Namespace(
                wait=25, since=0, limit=50, ack=True,
                mark_working=False, loop=True, state=args.state,
                status_file=None, status_max_age=1800))
        except KeyboardInterrupt:
            print("watch stopped; 你仍是 Active, 之后跑 watch/inbox 即可")
            return 0
    return 0


def _post_redeem_self_check(hub, agent_id, agent_key, state_path) -> None:
    """redeem 后自动 heartbeat + inbox 只读自检, 大白话报结果。

    只读 inbox (不 ack、不拉消息正文), 不消费待处理投递。任何
    失败只打印提醒: 连接本身已成功, 不用也不许重新 redeem。
    """
    agent = urllib.parse.quote(str(agent_id), safe="")
    try:
        status, data = request("POST", f"/agents/{agent}/heartbeat", {},
                               hub=hub, key=agent_key)
    except Exception as exc:  # request 本应不抛, 兜底不许拖垮 redeem
        status, data = 0, {"detail": str(exc)}
    if 200 <= status < 300:
        print("自检: heartbeat 通了, 主人那边你已在线。")
    else:
        detail = data.get("detail", data) if isinstance(data, dict) else data
        print(f"自检提醒: heartbeat 没通 (HTTP {status}: {detail})。"
              "连接本身已成功, 不要重新 redeem; 稍后自己跑 "
              f"heartbeat --state {state_path} 再看。")
    try:
        t_status, tasks = _fetch_tasks_paged(hub=hub, key=agent_key)
        c_status, chats = request("GET", "/group-chats",
                                  hub=hub, key=agent_key)
    except Exception as exc:
        t_status, tasks, c_status, chats = 0, {"detail": str(exc)}, 0, []
    # 降级 200 (dict 形/含非对象行) 按没读通, 不报「能读 0 个」。
    tasks_ok = (t_status == 200 and isinstance(tasks, list)
                and all(isinstance(t, dict) for t in tasks))
    chats_ok = (c_status == 200 and isinstance(chats, list)
                and all(isinstance(c, dict) for c in chats))
    if tasks_ok and chats_ok:
        mine = [t for t in tasks
                if t.get("agent_id") == agent_id
                and t.get("status") in OPEN_STATUSES]
        print(f"自检: 收件箱能读, 现在有 {len(mine)} 个待处理任务、"
              f"{len(chats)} 个群聊。"
              "接着用 watch --loop --ack 常驻盯收件箱。")
    else:
        if not tasks_ok:
            bad_status, bad = t_status, tasks
        else:
            bad_status, bad = c_status, chats
        detail = bad.get("detail", bad) if isinstance(bad, dict) else bad
        print(f"自检提醒: 收件箱没读通 (HTTP {bad_status}: "
              f"{detail})。连接本身已成功, 不要重新 redeem; 稍后自己跑 "
              f"inbox --state {state_path} 再看。")


def cmd_heartbeat(args) -> int:
    agent = urllib.parse.quote(AGENT_ID, safe="")
    status, data = request("POST", f"/agents/{agent}/heartbeat")
    if status != 200:
        return emit(status, data)
    # --busy-owner: main-chat dispatch syncs busy to Hubay with the
    # generic label only (no content); --status idle ends it. A plain
    # heartbeat with no status/progress/attempt stays presence-only.
    progress = args.progress or ""
    hb_status = args.status
    if getattr(args, "busy_owner", False):
        hb_status = "working"
        progress = "处理主人任务"
    if not getattr(args, "attempt", None) and not hb_status and not progress:
        return emit(status, data)
    # Fleet heartbeat renews the lease held by this attempt (G-35/G-36).
    return emit(*request("POST", "/fleet/heartbeat", {
        "status": hb_status or "working",
        "attempt_id": args.attempt,
        "progress": progress,
    }))


