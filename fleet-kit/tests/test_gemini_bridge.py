"""Unit tests for fleet-kit/scripts/gemini_bridge.py."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPTS_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "scripts")
)
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import gemini_bridge  # noqa: E402


class _FakeHttpResponse:
    def __init__(self, body: dict) -> None:
        self._raw = json.dumps(body).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> "_FakeHttpResponse":
        return self

    def __exit__(self, *_exc: object) -> None:
        return None


def _event(**overrides):
    event = {
        "cursor": 10,
        "delivery_id": "dlv-1",
        "tenant_id": "demo-tenant",
        "task_id": "t-1",
        "recipient_agent_id": "gemi-worker",
        "kind": "message",
        "ref_id": "msg-1",
        "level": "normal",
        "status": "pending",
        "attempts": 1,
        "created_at": "2027-01-01T00:00:10+00:00",
        "updated_at": "2027-01-01T00:00:10+00:00",
    }
    event.update(overrides)
    return event


def _message(**overrides):
    message = {
        "message_id": "msg-1",
        "created_at": "2027-01-01T00:00:10+00:00",
        "seq": 1,
        "sender_agent_id": "muse",
        "recipient_agent_id": "gemi-worker",
        "event_type": "reply",
        "text": "please answer",
    }
    message.update(overrides)
    return message


class GeminiBridgeTest(unittest.TestCase):
    def test_select_uses_real_watch_shape_and_dedupes(self) -> None:
        seen = gemini_bridge.BoundedSeenSet(maxlen=10)
        events = [
            _event(),
            _event(delivery_id="dlv-2", ref_id="msg-2"),
            {"task_id": "missing-delivery"},
            {"delivery_id": "missing-task"},
        ]
        selected = gemini_bridge.select_actionable_events(
            events, "gemi-worker", seen
        )
        self.assertEqual([e["delivery_id"] for e in selected], ["dlv-2"])
        self.assertEqual(selected[0]["_superseded_delivery_ids"], ["dlv-1"])
        self.assertEqual(
            gemini_bridge.select_actionable_events(events, "", seen), []
        )
        # Selection alone must not mark seen: only terminal ACKed
        # deliveries dedupe, non-terminal ones stay redeliverable.
        self.assertEqual(
            [
                e["delivery_id"]
                for e in gemini_bridge.select_actionable_events(
                    [_event(delivery_id="dlv-2")], "gemi-worker", seen
                )
            ],
            ["dlv-2"],
        )
        seen.add_if_new("dlv-2")
        self.assertEqual(
            gemini_bridge.select_actionable_events(
                [_event(delivery_id="dlv-2")], "gemi-worker", seen
            ),
            [],
        )

    def test_bind_message_stops_at_trigger_and_excludes_concurrent(self) -> None:
        bound, error = gemini_bridge.bind_trigger_messages(
            _event(),
            [
                _message(message_id="msg-0", text="before"),
                _message(),
                _message(
                    message_id="msg-2",
                    sender_agent_id="wuse",
                    text="concurrent later",
                ),
            ],
        )
        self.assertEqual(error, "")
        self.assertEqual(
            [m["message_id"] for m in bound], ["msg-0", "msg-1"]
        )

    def test_bind_dispatch_uses_delivery_time_upper_bound(self) -> None:
        event = _event(kind="dispatch", ref_id="t-1")
        bound, error = gemini_bridge.bind_trigger_messages(
            event,
            [
                _message(
                    message_id="msg-0",
                    created_at="2027-01-01T00:00:09+00:00",
                ),
                _message(),
                _message(
                    message_id="msg-2",
                    created_at="2027-01-01T00:00:13+00:00",
                    sender_agent_id="wuse",
                ),
            ],
        )
        self.assertEqual(error, "")
        self.assertEqual(
            [m["message_id"] for m in bound], ["msg-0", "msg-1"]
        )

    def test_bind_dispatch_includes_task_body_just_after_delivery(self) -> None:
        # Production shape: dispatch delivery created_at is ~0.1ms before
        # the task.body message it announces.
        event = _event(
            kind="dispatch",
            ref_id="t-1",
            created_at="2027-01-01T00:00:10.000000+00:00",
        )
        bound, error = gemini_bridge.bind_trigger_messages(
            event,
            [_message(created_at="2027-01-01T00:00:10.000100+00:00")],
        )
        self.assertEqual(error, "")
        self.assertEqual([m["message_id"] for m in bound], ["msg-1"])

    def test_bind_failures_are_explicit(self) -> None:
        cases = [
            (_event(), [], "empty_history"),
            (_event(ref_id=""), [_message()], "missing_ref_id"),
            (_event(ref_id="nope"), [_message()], "trigger_message_not_found"),
            (
                _event(kind="dispatch", created_at="bad"),
                [_message()],
                "missing_delivery_time",
            ),
            (
                _event(kind="dispatch"),
                [_message(created_at=None)],
                "message_time_missing",
            ),
        ]
        for event, messages, expected in cases:
            with self.subTest(expected=expected):
                bound, error = gemini_bridge.bind_trigger_messages(
                    event, messages
                )
                self.assertEqual(bound, [])
                self.assertEqual(error, expected)

    def test_build_prompt_keeps_head_sender_and_latest_under_truncation(self) -> None:
        messages = [
            _message(
                message_id=f"msg-{i}",
                sender_agent_id="muse",
                text=f"history {i} " + ("x" * 2000),
            )
            for i in range(30)
        ]
        messages.append(
            _message(
                message_id="msg-final",
                sender_agent_id="wuse",
                text="FINAL INSTRUCTION " + ("y" * 2000),
            )
        )
        prompt = gemini_bridge.build_prompt(
            "t-42",
            _event(kind="message", ref_id="msg-final"),
            messages,
            system_prompt="SYSTEM HEAD",
            max_history=50,
            max_chars=3000,
            trigger_sender="wuse",
        )
        self.assertLessEqual(len(prompt), 3000)
        self.assertTrue(prompt.startswith("SYSTEM HEAD"))
        self.assertIn("Task ID: t-42", prompt)
        self.assertIn("Trigger: message from wuse", prompt)
        self.assertIn("FINAL INSTRUCTION", prompt)

    def test_build_prompt_rejects_max_chars_below_fixed_head(self) -> None:
        with self.assertRaisesRegex(ValueError, "fixed prompt head"):
            gemini_bridge.build_prompt(
                "t-1",
                _event(),
                [_message()],
                system_prompt="SYSTEM HEAD",
                max_chars=20,
                trigger_sender="muse",
            )

    def test_call_gemini_cli_prompt_on_stdin_not_argv_plan_mode(self) -> None:
        captured: dict = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = cmd
            captured["input"] = kwargs.get("input")
            captured["cwd"] = kwargs.get("cwd")
            return subprocess.CompletedProcess(
                cmd, 0, stdout="收到，正在看。\n", stderr=""
            )

        os.makedirs("/tmp/empty-bridge-cwd", exist_ok=True)
        secret_prompt = "hello hubay secret-context"
        out = gemini_bridge.call_gemini_cli(
            secret_prompt,
            gemini_bin="gemini",
            model="gemini-3.6-flash",
            cwd="/tmp/empty-bridge-cwd",
            runner=fake_run,
        )
        self.assertEqual(out, "收到，正在看。")
        self.assertEqual(captured["input"], secret_prompt)
        self.assertNotIn(secret_prompt, captured["cmd"])
        self.assertEqual(
            captured["cmd"],
            [
                "gemini",
                "-m",
                "gemini-3.6-flash",
                "--approval-mode",
                "plan",
                "-p",
                gemini_bridge.CLI_HEADLESS_INSTRUCTION,
            ],
        )
        self.assertTrue(captured["cwd"].startswith("/tmp/empty-bridge-cwd/"))
        self.assertNotEqual(captured["cwd"], "/tmp/empty-bridge-cwd")

    def test_call_antigravity_cli_prompt_on_stdin_stream_json(self) -> None:
        captured: dict = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = cmd
            captured["input"] = kwargs.get("input")
            captured["cwd"] = kwargs.get("cwd")
            captured["env"] = kwargs.get("env") or {}
            stdout = "\n".join(
                [
                    json.dumps({"event": "init", "init": {}}),
                    json.dumps(
                        {
                            "event": "result",
                            "result": {
                                "status": "SUCCESS",
                                "response": "agy 回复 OK\n",
                            },
                        }
                    ),
                ]
            )
            return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")

        os.makedirs("/tmp/empty-bridge-cwd", exist_ok=True)
        secret_prompt = "hello hubay agy-secret-context"
        out = gemini_bridge.call_antigravity_cli(
            secret_prompt,
            agy_bin="/home/ubuntu/.local/bin/agy",
            cwd="/tmp/empty-bridge-cwd",
            timeout=60,
            runner=fake_run,
        )
        self.assertEqual(out, "agy 回复 OK")
        self.assertNotIn(secret_prompt, captured["cmd"])
        self.assertNotIn("--mode=plan", captured["cmd"])
        self.assertIn("--sandbox", captured["cmd"])
        self.assertIn("stream-json", captured["cmd"])
        payload = json.loads(captured["input"])
        self.assertEqual(payload["event"], "user")
        self.assertIn(secret_prompt, payload["message"]["content"])
        self.assertTrue(captured["cwd"].startswith("/tmp/empty-bridge-cwd/"))
        self.assertIn("SSH_CONNECTION", captured["env"])

    def test_run_agent_connect_state_after_subcommand(self) -> None:
        captured: dict = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = cmd
            return subprocess.CompletedProcess(cmd, 0, stdout="{}", stderr="")

        rc, _data = gemini_bridge.run_agent_connect(
            "/fake/agent_connect.py",
            "/fake/state.json",
            ["reply", "t-1", "--text-stdin"],
            input_text="hi",
            runner=fake_run,
        )
        self.assertEqual(rc, 0)
        self.assertEqual(
            captured["cmd"][1:],
            [
                "/fake/agent_connect.py",
                "reply",
                "--state",
                "/fake/state.json",
                "t-1",
                "--text-stdin",
            ],
        )

    def test_call_gemini_api_uses_header_key_and_parses_candidates(self) -> None:
        captured: dict = {}

        def fake_open(req, timeout=0):
            captured["url"] = req.full_url
            captured["key"] = req.get_header("X-goog-api-key")
            return _FakeHttpResponse(
                {"candidates": [{"content": {"parts": [{"text": "API 回复 OK"}]}}]}
            )

        out = gemini_bridge.call_gemini_api(
            "test prompt",
            api_key="secret-test-key",
            model="gemini-3.6-flash",
            opener=fake_open,
        )
        self.assertEqual(out, "API 回复 OK")
        self.assertIn("/models/gemini-3.6-flash:generateContent", captured["url"])
        self.assertEqual(captured["key"], "secret-test-key")

    def test_run_agent_connect_converts_timeout_and_missing_file(self) -> None:
        def timeout_run(cmd, **kwargs):
            raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

        def missing_run(cmd, **kwargs):
            raise FileNotFoundError(cmd[1])

        self.assertEqual(
            gemini_bridge.run_agent_connect(
                "/fake/agent_connect.py",
                "/fake/state.json",
                ["messages", "t-1"],
                runner=timeout_run,
            ),
            (124, {"error": "agent_connect_timeout"}),
        )
        self.assertEqual(
            gemini_bridge.run_agent_connect(
                "/fake/agent_connect.py",
                "/fake/state.json",
                ["messages", "t-1"],
                runner=missing_run,
            ),
            (127, {"error": "agent_connect_not_found"}),
        )

    def _process(self, fake_run, generate_fn=lambda prompt: "在的，已收到！", **kw):
        return gemini_bridge.process_batch(
            {"events": kw.pop("events", [_event()])},
            self_agent_id=kw.pop("self_agent_id", "gemi-worker"),
            seen=kw.pop("seen", gemini_bridge.BoundedSeenSet()),
            agent_connect_path="/fake/agent_connect.py",
            state_path="/fake/state.json",
            generate_fn=generate_fn,
            sleep_fn=lambda _seconds: None,
            runner=fake_run,
            **kw,
        )

    def test_process_batch_reply_stdin_stable_key_then_ack(self) -> None:
        calls: list[tuple[list[str], str | None]] = []
        prompts: list[str] = []

        def fake_run(cmd, **kwargs):
            calls.append((cmd, kwargs.get("input")))
            if "messages" in cmd:
                body = json.dumps(
                    {"task_id": "t-1", "messages": [_message()]}
                )
                return subprocess.CompletedProcess(cmd, 0, stdout=body, stderr="")
            return subprocess.CompletedProcess(
                cmd, 0, stdout='{"ok": true}', stderr=""
            )

        def generate(prompt: str) -> str:
            prompts.append(prompt)
            return "在的，已收到！"

        count = self._process(fake_run, generate)
        self.assertEqual(count, 1)
        self.assertIn("Trigger: message from muse", prompts[0])
        self.assertEqual(
            [cmd[2] for cmd, _ in calls],
            ["messages", "reply", "ack"],
        )
        reply_cmd, reply_input = calls[1]
        self.assertEqual(reply_input, "在的，已收到！")
        self.assertNotIn("在的，已收到！", reply_cmd)
        self.assertIn("--text-stdin", reply_cmd)
        self.assertIn("--idempotency-key", reply_cmd)
        self.assertEqual(reply_cmd[reply_cmd.index("--recipient") + 1], "muse")
        self.assertEqual(calls[2][0][-1], "dlv-1")

    def test_process_batch_self_last_acks_without_generation(self) -> None:
        calls: list[list[str]] = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            if "messages" in cmd:
                body = json.dumps(
                    {
                        "task_id": "t-1",
                        "messages": [
                            _message(sender_agent_id="gemi-worker")
                        ],
                    }
                )
                return subprocess.CompletedProcess(cmd, 0, stdout=body, stderr="")
            return subprocess.CompletedProcess(cmd, 0, stdout="{}", stderr="")

        count = self._process(
            fake_run,
            generate_fn=lambda prompt: self.fail("must not generate"),
        )
        self.assertEqual(count, 0)
        self.assertEqual(
            [cmd[2] for cmd in calls],
            ["messages", "ack"],
        )

    def test_process_batch_dispatch_self_last_still_generates(self) -> None:
        calls: list[tuple[list[str], str | None]] = []
        prompts: list[str] = []

        def fake_run(cmd, **kwargs):
            calls.append((cmd, kwargs.get("input")))
            if "messages" in cmd:
                body = json.dumps(
                    {
                        "task_id": "t-1",
                        "messages": [
                            _message(
                                message_id="msg-0",
                                sender_agent_id="alice",
                                text="do the task",
                            ),
                            _message(sender_agent_id="gemi-worker"),
                        ],
                    }
                )
                return subprocess.CompletedProcess(
                    cmd, 0, stdout=body, stderr=""
                )
            return subprocess.CompletedProcess(cmd, 0, stdout="{}", stderr="")

        def generate(prompt: str) -> str:
            prompts.append(prompt)
            return "working on it"

        count = self._process(
            fake_run,
            generate,
            events=[_event(kind="dispatch", ref_id="t-1")],
        )
        self.assertEqual(count, 1)
        self.assertIn("Trigger: dispatch\n", prompts[0])
        self.assertEqual(
            [cmd[2] for cmd, _ in calls], ["messages", "reply", "ack"]
        )
        reply_cmd = calls[1][0]
        self.assertEqual(reply_cmd[reply_cmd.index("--recipient") + 1], "alice")

    def test_process_batch_dead_letter_unwritable_redelivers(self) -> None:
        commands: list[str] = []
        seen = gemini_bridge.BoundedSeenSet()
        state = {"fail": True}
        with tempfile.TemporaryDirectory() as tmp:
            def fake_run(cmd, **kwargs):
                command = cmd[2]
                commands.append(command)
                if command == "messages":
                    body = json.dumps(
                        {"task_id": "t-1", "messages": [_message()]}
                    )
                    return subprocess.CompletedProcess(
                        cmd, 0, stdout=body, stderr=""
                    )
                if command == "reply" and state["fail"]:
                    return subprocess.CompletedProcess(
                        cmd, 1, stdout="", stderr="down"
                    )
                return subprocess.CompletedProcess(
                    cmd, 0, stdout="{}", stderr=""
                )

            def generate(prompt: str) -> str:
                if state["fail"]:
                    raise RuntimeError("boom")
                return "recovered"

            # dead_letter_path is a directory: append fails, no ACK,
            # and the delivery must not enter seen.
            count = self._process(
                fake_run, generate, seen=seen, dead_letter_path=tmp
            )
            self.assertEqual(count, 0)
            self.assertNotIn("ack", commands)
            self.assertNotIn("dlv-1", seen)
            state["fail"] = False
            count = self._process(
                fake_run, generate, seen=seen, dead_letter_path=tmp
            )
            self.assertEqual(count, 1)
            self.assertIn("ack", commands)
            self.assertIn("dlv-1", seen)

    def test_process_batch_ack_failure_redelivers(self) -> None:
        commands: list[str] = []
        reply_keys: list[str] = []
        seen = gemini_bridge.BoundedSeenSet()
        state = {"ack_fail": True}

        def fake_run(cmd, **kwargs):
            command = cmd[2]
            commands.append(command)
            if command == "messages":
                body = json.dumps(
                    {"task_id": "t-1", "messages": [_message()]}
                )
                return subprocess.CompletedProcess(
                    cmd, 0, stdout=body, stderr=""
                )
            if command == "reply":
                reply_keys.append(cmd[cmd.index("--idempotency-key") + 1])
                return subprocess.CompletedProcess(
                    cmd, 0, stdout="{}", stderr=""
                )
            if command == "ack" and state["ack_fail"]:
                return subprocess.CompletedProcess(
                    cmd, 1, stdout="", stderr="down"
                )
            return subprocess.CompletedProcess(cmd, 0, stdout="{}", stderr="")

        count = self._process(fake_run, seen=seen)
        self.assertEqual(count, 1)
        self.assertNotIn("dlv-1", seen)
        state["ack_fail"] = False
        count = self._process(fake_run, seen=seen)
        self.assertEqual(count, 1)
        self.assertIn("dlv-1", seen)
        self.assertEqual(len(set(reply_keys)), 1)
        self.assertEqual(commands.count("ack"), 2)

    def test_process_batch_unknown_self_never_acks_or_replies(self) -> None:
        calls: list[list[str]] = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout="{}", stderr="")

        count = self._process(fake_run, self_agent_id="")
        self.assertEqual(count, 0)
        self.assertEqual(calls, [])

    def test_process_batch_empty_history_posts_fallback_then_ack(self) -> None:
        calls: list[tuple[list[str], str | None]] = []

        def fake_run(cmd, **kwargs):
            calls.append((cmd, kwargs.get("input")))
            if "messages" in cmd:
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout=json.dumps({"task_id": "t-1", "messages": []}),
                    stderr="",
                )
            return subprocess.CompletedProcess(cmd, 0, stdout="{}", stderr="")

        count = self._process(fake_run)
        self.assertEqual(count, 1)
        self.assertEqual(calls[1][1], gemini_bridge.FALLBACK_REPLY)
        self.assertEqual(
            [cmd[2] for cmd, _ in calls],
            ["messages", "reply", "ack"],
        )

    def test_process_batch_messages_timeout_retries_then_fallback(self) -> None:
        commands: list[str] = []

        def fake_run(cmd, **kwargs):
            command = cmd[2]
            commands.append(command)
            if command == "messages":
                raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])
            return subprocess.CompletedProcess(cmd, 0, stdout="{}", stderr="")

        count = self._process(fake_run)
        self.assertEqual(count, 1)
        self.assertEqual(commands, ["messages"] * 3 + ["reply", "ack"])

    def test_process_batch_generation_failure_fallback_default(self) -> None:
        commands: list[str] = []

        def fake_run(cmd, **kwargs):
            command = cmd[2]
            commands.append(command)
            if command == "messages":
                body = json.dumps(
                    {"task_id": "t-1", "messages": [_message()]}
                )
                return subprocess.CompletedProcess(cmd, 0, stdout=body, stderr="")
            return subprocess.CompletedProcess(cmd, 0, stdout="{}", stderr="")

        def fail_generate(prompt: str) -> str:
            raise TimeoutError("model timeout")

        count = self._process(fake_run, fail_generate)
        self.assertEqual(count, 1)
        self.assertEqual(commands, ["messages", "reply", "ack"])
        self.assertTrue(gemini_bridge.parse_args([]).reply_on_error)
        self.assertFalse(
            gemini_bridge.parse_args(["--no-reply-on-error"]).reply_on_error
        )

    def test_process_batch_fallback_timeout_dead_letters_then_acks(self) -> None:
        commands: list[str] = []
        with tempfile.TemporaryDirectory() as tmp:
            dead_letter = os.path.join(tmp, "dead.jsonl")

            def fake_run(cmd, **kwargs):
                command = cmd[2]
                commands.append(command)
                if command == "messages":
                    body = json.dumps(
                        {"task_id": "t-1", "messages": [_message()]}
                    )
                    return subprocess.CompletedProcess(
                        cmd, 0, stdout=body, stderr=""
                    )
                if command == "reply":
                    raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])
                return subprocess.CompletedProcess(
                    cmd, 0, stdout="{}", stderr=""
                )

            count = self._process(
                fake_run,
                generate_fn=lambda prompt: (_ for _ in ()).throw(
                    RuntimeError("boom")
                ),
                dead_letter_path=dead_letter,
            )
            self.assertEqual(count, 0)
            self.assertEqual(
                commands, ["messages"] + ["reply"] * 3 + ["ack"]
            )
            with open(dead_letter, encoding="utf-8") as fh:
                record = json.loads(fh.readline())
            self.assertEqual(record["delivery_id"], "dlv-1")
            self.assertEqual(record["stage"], "generate")
            self.assertEqual(os.stat(dead_letter).st_mode & 0o777, 0o600)

    def test_process_batch_normal_reply_timeout_no_second_fallback(self) -> None:
        commands: list[str] = []
        reply_keys: list[str] = []
        with tempfile.TemporaryDirectory() as tmp:
            dead_letter = os.path.join(tmp, "dead.jsonl")

            def fake_run(cmd, **kwargs):
                command = cmd[2]
                commands.append(command)
                if command == "messages":
                    body = json.dumps(
                        {"task_id": "t-1", "messages": [_message()]}
                    )
                    return subprocess.CompletedProcess(
                        cmd, 0, stdout=body, stderr=""
                    )
                if command == "reply":
                    reply_keys.append(cmd[cmd.index("--idempotency-key") + 1])
                    raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])
                return subprocess.CompletedProcess(
                    cmd, 0, stdout="{}", stderr=""
                )

            count = self._process(
                fake_run, dead_letter_path=dead_letter
            )
            self.assertEqual(count, 0)
            self.assertEqual(
                commands, ["messages"] + ["reply"] * 3 + ["ack"]
            )
            self.assertEqual(len(set(reply_keys)), 1)
            with open(dead_letter, encoding="utf-8") as fh:
                record = json.loads(fh.readline())
            self.assertEqual(record["stage"], "reply")


if __name__ == "__main__":
    unittest.main()


class AgentConnectReplyStdinTest(unittest.TestCase):
    def _load_agent_connect(self):
        import importlib.util

        path = os.path.join(SCRIPTS_DIR, "agent_connect.py")
        spec = importlib.util.spec_from_file_location("agent_connect_bridge", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.AGENT_ID = "gemi-worker"
        return module

    def test_reply_text_stdin_and_stable_idempotency_key(self) -> None:
        import io
        from types import SimpleNamespace
        from unittest import mock

        module = self._load_agent_connect()
        captured = {}

        def fake_request(method, path, body=None, hub=None, key=None):
            captured.update(method=method, path=path, body=body)
            return 200, {"stored": True}

        module.request = fake_request
        with mock.patch.object(sys, "stdin", io.StringIO("reply body from stdin")):
            rc = module.cmd_reply(
                SimpleNamespace(
                    task_id="t1",
                    text=None,
                    text_stdin=True,
                    idempotency_key="gemini-bridge:reply:stable",
                    level=None,
                )
            )
        self.assertEqual(rc, 0)
        self.assertEqual(captured["path"], "/tasks/t1/messages")
        self.assertEqual(captured["body"]["payload"]["text"], "reply body from stdin")
        self.assertEqual(
            captured["body"]["idempotency_key"], "gemini-bridge:reply:stable"
        )

    def test_reply_rejects_both_argv_and_stdin(self) -> None:
        from types import SimpleNamespace

        module = self._load_agent_connect()
        module.request = lambda *a, **k: self.fail("must not send")
        rc = module.cmd_reply(
            SimpleNamespace(
                task_id="t1",
                text="argv",
                text_stdin=True,
                idempotency_key=None,
                level=None,
            )
        )
        self.assertEqual(rc, 2)

    def test_normalized_messages_keep_binding_fields(self) -> None:
        module = self._load_agent_connect()
        out = module._normalized_messages(
            [
                {
                    "message_id": "msg-1",
                    "created_at": "2027-01-01T00:00:10+00:00",
                    "seq": 7,
                    "sender_agent_id": "muse",
                    "recipient_agent_id": "gemi-worker",
                    "event_type": "reply",
                    "payload": {"text": "hello"},
                }
            ]
        )
        self.assertEqual(out[0]["message_id"], "msg-1")
        self.assertEqual(out[0]["created_at"], "2027-01-01T00:00:10+00:00")
        self.assertEqual(out[0]["seq"], 7)
        self.assertEqual(out[0]["text"], "hello")


class GeminiBridgeSupersededDeliveryTest(unittest.TestCase):
    def test_same_task_batch_replies_once_to_latest_and_acks_both(self) -> None:
        calls: list[list[str]] = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            command = cmd[2]
            if command == "messages":
                body = json.dumps(
                    {
                        "task_id": "t-1",
                        "messages": [
                            _message(),
                            _message(
                                message_id="msg-2",
                                sender_agent_id="wuse",
                                text="latest instruction",
                            ),
                        ],
                    }
                )
                return subprocess.CompletedProcess(cmd, 0, stdout=body, stderr="")
            return subprocess.CompletedProcess(cmd, 0, stdout="{}", stderr="")

        count = gemini_bridge.process_batch(
            {
                "events": [
                    _event(),
                    _event(delivery_id="dlv-2", ref_id="msg-2"),
                ]
            },
            self_agent_id="gemi-worker",
            seen=gemini_bridge.BoundedSeenSet(),
            agent_connect_path="/fake/agent_connect.py",
            state_path="/fake/state.json",
            generate_fn=lambda prompt: "latest reply",
            sleep_fn=lambda _seconds: None,
            runner=fake_run,
        )
        self.assertEqual(count, 1)
        commands = [cmd[2] for cmd in calls]
        self.assertEqual(commands, ["messages", "reply", "ack", "ack"])
        self.assertEqual([cmd[-1] for cmd in calls[2:]], ["dlv-2", "dlv-1"])
        reply_cmd = calls[1]
        self.assertEqual(reply_cmd[reply_cmd.index("--recipient") + 1], "wuse")
