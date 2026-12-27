"""Tests for model_routing (cost_calls deleted 2026-12-27 backend
audit fix: production zero-reference, ledger tables already gone).
"""
import unittest
from datetime import datetime, timezone

from app.model_routing import (
    AMD_WHITELIST, MAX_SWITCHES_PER_CALL, OWN_TOKEN, ROUTING_TABLE,
    RoutingError, route_call, sample_size_for_week, sampling_decision,
)

T0 = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


def ok_resp(content="done", usage=None):
    resp = {"status": 200, "choices": [
        {"finish_reason": "stop", "message": {"content": content}}]}
    if usage:
        resp["usage"] = usage
    return resp

class RoutingTableTest(unittest.TestCase):
    def test_amd_whitelist_first_own_token_last(self):
        for task_type, chain in ROUTING_TABLE.items():
            self.assertEqual(set(chain[:3]), set(AMD_WHITELIST), task_type)
            self.assertEqual(chain[-1], OWN_TOKEN, task_type)

class FaultInjectionTest(unittest.TestCase):
    def test_all_triggers_switch(self):
        bad = {
            "http_503": {"status": 503},
            "empty": ok_resp("   "),
            "truncated": {"status": 200, "choices": [
                {"finish_reason": "length",
                 "message": {"content": "partial"}}]},
            "malformed": {"status": 200, "choices": []},
        }
        for name, resp in bad.items():
            seen = []

            def caller(model, resp=resp, seen=seen):
                seen.append(model)
                return resp if len(seen) == 1 else ok_resp("ok")

            result = route_call("summary", caller)
            self.assertEqual(result.switches, 1, name)
            self.assertIn(name.split("_")[0], result.fallback_reason)

        def timeout_caller(model):
            if not hasattr(timeout_caller, "seen"):
                timeout_caller.seen = True
                raise TimeoutError()
            return ok_resp("ok")

        result = route_call("code", timeout_caller)
        self.assertIn("timeout", result.fallback_reason)

    def test_switch_cap_stops_and_reports(self):
        def caller(model):
            return {"status": 503}

        with self.assertRaises(RoutingError) as ctx:
            route_call("code", caller)
        # 1 preferred + MAX_SWITCHES fallbacks, then stop: own token
        # (5th in chain) is never reached past the cap.
        self.assertEqual(len(ctx.exception.attempts),
                         1 + MAX_SWITCHES_PER_CALL)
        self.assertNotIn(OWN_TOKEN,
                         [a.model for a in ctx.exception.attempts])
        self.assertIn("switch cap", str(ctx.exception))

    def test_backoff_without_retry_after(self):
        waits = []
        responses = [{"status": 503}, {"status": 429}, ok_resp("ok")]
        result = route_call("long_form",
                            lambda m: responses.pop(0),
                            sleep=waits.append)
        self.assertEqual(result.switches, 2)
        self.assertEqual(waits, [1.0, 2.0])  # exponential, base 1s

    def test_pinned_model_never_switched(self):
        calls = []

        def caller(model):
            calls.append(model)
            return {"status": 429}

        with self.assertRaises(RoutingError):
            route_call("code", caller, pinned_model="SomePinnedModel")
        self.assertEqual(calls, ["SomePinnedModel"])

        result = route_call("code", lambda m: ok_resp("ok"),
                            pinned_model="SomePinnedModel")
        self.assertTrue(result.pinned)
        self.assertIn("单任务模型限定", result.delivery_note())

class QualitySamplingTest(unittest.TestCase):
    def test_thresholds_pinned(self):
        self.assertEqual(sample_size_for_week(50), 20)
        self.assertEqual(sample_size_for_week(500), 50)
        self.assertEqual(sampling_decision(19, 0, 19, 5),
                         "insufficient_sample")
        self.assertEqual(sampling_decision(20, 15, 20, 0),
                         "demote_one_position")   # 75% < 80%
        self.assertEqual(sampling_decision(20, 17, 20, 0),
                         "demote_one_position")   # >10pp below preferred
        self.assertEqual(sampling_decision(20, 19, 20, 2),
                         "demote_one_position")   # critical errors
        self.assertEqual(sampling_decision(20, 19, 20, 0), "keep")

class FailOpenB3ClassifyTest(unittest.TestCase):
    """wuse PR #438 FAIL d8768e94 B3: inner status honoured on unwrap."""

    def test_b3_inner_status_not_masked_by_unwrap(self):
        from app.model_routing import classify_response
        ok = {"choices": [{"message": {"content": "hi"}}]}
        self.assertEqual(classify_response(
            {"status": 200, "data": {"status": 503, **ok}}),
            (False, "http_503"))
        self.assertEqual(classify_response(
            {"data": {"status": 429, **ok}}), (False, "http_429"))
        self.assertEqual(classify_response(
            {"data": {"status": "503", **ok}})[0], False)
        self.assertEqual(classify_response({"status": 200, "data": ok}),
                         (True, None))
        self.assertEqual(classify_response(
            {"data": {"status": 200, **ok}}), (True, None))


if __name__ == "__main__":
    unittest.main()
