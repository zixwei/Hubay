def _redeem_args(state, watch=False):
    return SimpleNamespace(
        connect_string="octopus-connect:v1:unused", hub="http://hub.test",
        name="xuse", product="Muse", state=str(state), watch=watch)


def _fake_hub(calls, heartbeat_status=200, tasks_status=200):
    def fake_request(method, path, body=None, hub=None, key=None, timeout=30):
        calls.append((method, path, key))
        if path == "/connect/redeem":
            return 200, {"agent_id": "xuse", "tenant_id": "t1",
                         "name": "xuse", "product": "Muse",
                         "agent_key": "oct_secret", "status": "Active"}
        if path == "/agents/xuse/heartbeat":
            return heartbeat_status, ({} if heartbeat_status == 200
                                      else {"detail": "boom"})
        if path.startswith("/tasks?"):
            return tasks_status, ([{"task_id": "t1", "agent_id": "xuse",
                                    "status": "submitted"}]
                                  if tasks_status == 200
                                  else {"detail": "down"})
        if path == "/group-chats":
            return 200, [{"chat_id": "g1"}]
        raise AssertionError(path)
    return fake_request


def test_redeem_auto_heartbeat_and_inbox_self_check(monkeypatch, capsys,
                                                    tmp_path):
    mod = _load()
    calls = []
    monkeypatch.setattr(mod, "request", _fake_hub(calls))
    monkeypatch.setattr(mod, "parse_connect_string",
                        lambda text: ("http://hub.test", "code1"))
    state = tmp_path / "state.json"
    assert mod.cmd_redeem(_redeem_args(state)) == 0
    out = capsys.readouterr().out
    assert "connected as xuse" in out
    assert "heartbeat 通了" in out
    assert "收件箱能读" in out and "1 个待处理任务" in out
    assert "oct_secret" not in out
    paths = [(m, p) for m, p, _k in calls]
    assert paths == [("POST", "/connect/redeem"),
                     ("POST", "/agents/xuse/heartbeat"),
                     ("GET", "/tasks?limit=10"), ("GET", "/group-chats")]
    # 自检用新领的钥匙, 不是环境/旧身份。
    assert calls[1][2] == "oct_secret"
    saved = json.loads(state.read_text())
    assert saved["agent_id"] == "xuse" and saved["product"] == "Muse"


def test_redeem_self_check_failure_never_rolls_back(monkeypatch, capsys,
                                                    tmp_path):
    mod = _load()
    calls = []
    monkeypatch.setattr(mod, "request",
                        _fake_hub(calls, heartbeat_status=503,
                                  tasks_status=500))
    monkeypatch.setattr(mod, "parse_connect_string",
                        lambda text: ("http://hub.test", "code1"))
    state = tmp_path / "state.json"
    # 自检全挂仍退出 0: redeem 已成功, 重试只会消耗一次性码。
    assert mod.cmd_redeem(_redeem_args(state)) == 0
    out = capsys.readouterr().out
    assert "heartbeat 没通" in out and "不要重新 redeem" in out
    assert "收件箱没读通" in out
    assert json.loads(state.read_text())["agent_key"] == "oct_secret"


def test_redeem_watch_enters_resident_watch_with_new_identity(
        monkeypatch, capsys, tmp_path):
    mod = _load()
    calls = []
    monkeypatch.setattr(mod, "request", _fake_hub(calls))
    monkeypatch.setattr(mod, "parse_connect_string",
                        lambda text: ("http://hub.test", "code1"))
    seen = {}

    def fake_watch(args):
        seen["args"] = args
        seen["identity"] = (mod.HUB_URL, mod.AGENT_ID, mod.AGENT_KEY)
        return 0

    monkeypatch.setattr(mod, "cmd_watch", fake_watch)
    state = tmp_path / "state.json"
    assert mod.cmd_redeem(_redeem_args(state, watch=True)) == 0
    assert seen["args"].loop is True and seen["args"].ack is True
    assert seen["identity"] == ("http://hub.test", "xuse", "oct_secret")


def _redeem_with_payload(monkeypatch, payload, status=200):
    mod = _load()
    calls = []

    def fake_request(method, path, body=None, hub=None, key=None, timeout=30):
        calls.append((method, path))
        if path == "/connect/redeem":
            return status, payload
        raise AssertionError(path)

    monkeypatch.setattr(mod, "request", fake_request)
    monkeypatch.setattr(mod, "parse_connect_string",
                        lambda text: ("http://hub.test", "code1"))
    return mod, calls


def test_redeem_bad_shape_200_fail_closed_no_state(monkeypatch, capsys,
                                                   tmp_path):
    good = {"agent_id": "xuse", "tenant_id": "t1", "name": "xuse",
            "product": "Muse", "agent_key": "oct_secret"}
    bad_payloads = [
        {k: v for k, v in good.items() if k != "agent_key"},
        ["not", "an", "object"],
        {"agent": dict(good)},
        dict(good, agent_id=123),
        dict(good, tenant_id=None),
        dict(good, agent_key=""),
        dict(good, agent_key="   "),
        dict(good, name={"x": 1}),
        dict(good, product=["Muse"]),
        "junk",
        None,
    ]
    for i, payload in enumerate(bad_payloads):
        mod, calls = _redeem_with_payload(monkeypatch, payload)
        state = tmp_path / f"state{i}.json"
        assert mod.cmd_redeem(_redeem_args(state)) == 1, payload
        assert not state.exists(), payload
        out = capsys.readouterr()
        assert "connected as" not in out.out, payload
        assert calls == [("POST", "/connect/redeem")], payload


def test_redeem_non200_non_dict_no_crash(monkeypatch, tmp_path):
    mod, _calls = _redeem_with_payload(monkeypatch, ["boom"], status=500)
    state = tmp_path / "state.json"
    assert mod.cmd_redeem(_redeem_args(state)) == 1
    assert not state.exists()


def test_redeem_self_check_degraded_200_not_reported_readable(
        monkeypatch, capsys, tmp_path):
    cases = [
        ({"tasks": []}, [{"chat_id": "g1"}]),
        ({"detail": "degraded"}, [{"chat_id": "g1"}]),
        (["junk"], [{"chat_id": "g1"}]),
        ([], {"chats": []}),
        ([], ["junk"]),
    ]
    for i, (tasks, chats) in enumerate(cases):
        mod = _load()

        def fake_request(method, path, body=None, hub=None, key=None,
                         timeout=30, _tasks=tasks, _chats=chats):
            if path == "/connect/redeem":
                return 200, {"agent_id": "xuse", "tenant_id": "t1",
                             "name": "xuse", "product": "Muse",
                             "agent_key": "oct_secret"}
            if path == "/agents/xuse/heartbeat":
                return 200, {}
            if path.startswith("/tasks?"):
                return 200, _tasks
            if path == "/group-chats":
                return 200, _chats
            raise AssertionError(path)

        monkeypatch.setattr(mod, "request", fake_request)
        monkeypatch.setattr(mod, "parse_connect_string",
                            lambda text: ("http://hub.test", "code1"))
        state = tmp_path / f"state{i}.json"
        # redeem 本身成功不回滚, 但降级 200 不得报「收件箱能读」。
        assert mod.cmd_redeem(_redeem_args(state)) == 0, (tasks, chats)
        out = capsys.readouterr().out
        assert "收件箱没读通" in out, (tasks, chats)
        assert "收件箱能读" not in out, (tasks, chats)
        assert json.loads(state.read_text())["agent_key"] == "oct_secret"


