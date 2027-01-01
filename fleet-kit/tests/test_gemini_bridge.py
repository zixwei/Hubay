"""Unit tests for fleet-kit/scripts/gemini_bridge.py."""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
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


class GeminiBridgeTest(unittest.TestCase):
    def test_select_actionable_filters_self_replied_and_duplicates(self) -> None:
        seen = gemini_bridge.BoundedSeenSet(maxlen=10)
        events = [
            # Self-sent: must be skipped to prevent infinite loop.
            {
                "delivery_id": "d-self",
                "task_id": "t-self",
                "sender_agent_id": "gemi-worker",
                "reply_state": "awaiting",
            },
            # Already replied: skip.
            {
                "delivery_id": "d-done",
                "task_id": "t-done",
                "sender_agent_id": "muse",
                "reply_state": "replied",
            },
            # Valid first event for t-1.
            {
                "delivery_id": "d-1",
                "task_id": "t-1",
                "sender_agent_id": "muse",
                "reply_state": "awaiting",
            },
            # Second delivery for same task in same batch: deduped per batch.
            {
                "delivery_id": "d-2",
                "task_id": "t-1",
                "sender_agent_id": "wuse",
                "reply_state": "awaiting",
            },
        ]
        selected = gemini_bridge.select_actionable_events(events, "gemi-worker", seen)
        self.assertEqual([e["delivery_id"] for e in selected], ["d-1"])

        # Re-seeing d-1 in a later batch is ignored.
        again = gemini_bridge.select_actionable_events(
            [{"delivery_id": "d-1", "task_id": "t-1", "sender_agent_id": "muse"}],
            "gemi-worker",
            seen,
        )
        self.assertEqual(again, [])

    def test_build_prompt_includes_recent_messages(self) -> None:
        prompt = gemini_bridge.build_prompt(
            "t-42",
            {"sender_agent_id": "muse", "kind": "group_mention"},
            [
                {"sender_agent_id": "muse", "payload": {"text": "请看下 PR #650"}},
                {"sender_agent_id": "wuse", "text": "重点核 fail-closed"},
            ],
            max_history=5,
        )
        self.assertIn("Task ID: t-42", prompt)
        self.assertIn("muse: 请看下 PR #650", prompt)
        self.assertIn("wuse: 重点核 fail-closed", prompt)

    def test_call_gemini_cli_passes_model_and_prompt(self) -> None:
        captured: dict = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = cmd
            captured["cwd"] = kwargs.get("cwd")
            return subprocess.CompletedProcess(cmd, 0, stdout="收到，正在看。\n", stderr="")

        out = gemini_bridge.call_gemini_cli(
            "hello hubay",
            gemini_bin="gemini",
            model="gemini-2.5-pro",
            cwd="/tmp",
            runner=fake_run,
        )
        self.assertEqual(out, "收到，正在看。")
        self.assertEqual(captured["cmd"], ["gemini", "-m", "gemini-2.5-pro", "-p", "hello hubay"])
        self.assertEqual(captured["cwd"], "/tmp")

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
            model="gemini-2.5-pro",
            opener=fake_open,
        )
        self.assertEqual(out, "API 回复 OK")
        self.assertIn("/models/gemini-2.5-pro:generateContent", captured["url"])
        self.assertEqual(captured["key"], "secret-test-key")

    def test_process_batch_fetches_messages_and_posts_reply(self) -> None:
        calls: list[list[str]] = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            if "messages" in cmd:
                body = json.dumps({
                    "task_id": "t-9",
                    "messages": [
                        {"sender_agent_id": "muse", "payload": {"text": "在吗？"}}
                    ],
                })
                return subprocess.CompletedProcess(cmd, 0, stdout=body, stderr="")
            return subprocess.CompletedProcess(cmd, 0, stdout='{"ok": true}', stderr="")

        seen = gemini_bridge.BoundedSeenSet()
        count = gemini_bridge.process_batch(
            {
                "events": [
                    {
                        "delivery_id": "d-9",
                        "task_id": "t-9",
                        "sender_agent_id": "muse",
                        "kind": "dispatch",
                        "reply_state": "awaiting",
                    }
                ]
            },
            self_agent_id="gemi-worker",
            seen=seen,
            agent_connect_path="/fake/agent_connect.py",
            state_path="/fake/state.json",
            generate_fn=lambda prompt: "在的，已收到！",
            runner=fake_run,
        )
        self.assertEqual(count, 1)
        self.assertEqual(len(calls), 2)
        self.assertIn("messages", calls[0])
        self.assertIn("reply", calls[1])
        self.assertIn("t-9", calls[1])
        self.assertIn("在的，已收到！", calls[1])


if __name__ == "__main__":
    unittest.main()
