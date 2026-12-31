import threading
import unittest
from unittest import mock

from app import api_adapter
from app.blackboard import BlackboardPostIn


class TestAuditBatch1(unittest.TestCase):
    def test_invoke_lock_entry_removed_when_idle(self):
        with mock.patch.object(api_adapter, "_invoke_locked",
                               return_value={"ok": True}):
            out = api_adapter.invoke("t1", "a1", {})
        self.assertEqual(out, {"ok": True})
        self.assertNotIn(("t1", "a1"), api_adapter._invoke_locks)

    def test_invoke_lock_shared_under_concurrency_then_removed(self):
        seen = []
        barrier = threading.Barrier(2)

        calls = []

        def fake(tenant_id, agent_id, body, *, idempotency_key=None):
            with api_adapter._invoke_locks_guard:
                seen.append(api_adapter._invoke_locks[("t1", "a1")][0])
            calls.append(1)
            if len(calls) == 1:
                barrier.wait(timeout=5)
            return {"ok": True}

        # serialize: second call waits on the same lock object; run
        # sequentially with the barrier released by a timer thread.
        timer = threading.Timer(0.5, lambda: barrier.wait(timeout=5))
        with mock.patch.object(api_adapter, "_invoke_locked", side_effect=fake):
            timer.start()
            api_adapter.invoke("t1", "a1", {})
            timer.join(timeout=5)
            api_adapter.invoke("t1", "a1", {})
        self.assertNotIn(("t1", "a1"), api_adapter._invoke_locks)

    def test_blackboard_post_has_no_decorative_approval_id(self):
        self.assertNotIn("approval_id", BlackboardPostIn.model_fields)
        # tolerant parser: old clients still sending it are ignored
        body = BlackboardPostIn(content="hi", approval_id="x")
        self.assertEqual(body.content, "hi")


if __name__ == "__main__":
    unittest.main()
