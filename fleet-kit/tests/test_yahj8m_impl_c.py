"""#yahj8m impl C: correlation full chain + protocol five metrics.

Correlation: X-Correlation-Id (task#attempt) validated/echoed,
derived from /fleet/attempts/{id}/ when no header, bound into
the log context (JsonLogFormatter) and _fleet_audit detail.
Invalid values are dropped, never echoed or logged.

Five metrics: compute from board rows + traffic counters;
unknown is None / gauge absent, never a fabricated 0; no
identity labels.
"""
import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone

from app.observability import metrics as m

T0 = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)


def _run_middleware(headers, path="/health", bind=None):
    seen = {}

    async def app(scope, receive, send):
        if bind:
            m.bind_correlation_id(bind)
        seen.update(m.current_request_context())
        await send({"type": "http.response.start", "status": 200,
                    "headers": [(b"content-type", b"text/plain")]})
        await send({"type": "http.response.body", "body": b"ok"})

    sent = []

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "path": path,
             "headers": [(k.encode(), v.encode())
                         for k, v in headers.items()]}
    asyncio.run(m.RequestContextMiddleware(app)(scope, None, send))
    start = [x for x in sent
             if x["type"] == "http.response.start"][0]
    echoed = {k.decode(): v.decode() for k, v in start["headers"]}
    return seen, echoed


def test_correlation_header_validated_and_echoed():
    seen, echoed = _run_middleware(
        {"x-correlation-id": "yahj8m#3"})
    assert seen["correlation_id"] == "yahj8m#3"
    assert echoed["x-correlation-id"] == "yahj8m#3"
    # context does not leak past the request
    assert m.current_request_context()["correlation_id"] is None


def test_correlation_invalid_dropped_never_echoed():
    for bad in ("garbage", "task#", "#1", "task#1234567",
                "a b#1", "key=secret123#1", "x" * 65 + "#1"):
        seen, echoed = _run_middleware({"x-correlation-id": bad})
        assert seen["correlation_id"] is None, bad
        assert "x-correlation-id" not in echoed, bad


def test_correlation_derived_from_attempt_path():
    seen, echoed = _run_middleware(
        {}, path="/fleet/attempts/task-1%232/release")
    assert seen["correlation_id"] == "task-1#2"
    assert echoed["x-correlation-id"] == "task-1#2"
    seen, echoed = _run_middleware(
        {}, path="/fleet/attempts/not-an-attempt/release")
    assert seen["correlation_id"] is None
    assert "x-correlation-id" not in echoed


def test_correlation_header_wins_and_handler_bind_echoes():
    seen, echoed = _run_middleware(
        {"x-correlation-id": "hdr#1"},
        path="/fleet/attempts/path#9/release")
    assert echoed["x-correlation-id"] == "hdr#1"
    # claim-style bind during the handler is what gets echoed
    seen, echoed = _run_middleware({}, bind="claimed#4")
    assert seen["correlation_id"] == "claimed#4"
    assert echoed["x-correlation-id"] == "claimed#4"
    # invalid bind is a no-op
    assert m.bind_correlation_id("nope") is None
    assert m.current_request_context()["correlation_id"] is None


def test_formatter_carries_correlation_from_context():
    token = m.bind_correlation_id("fmt#7")
    try:
        record = logging.LogRecord(
            "hub", logging.INFO, __file__, 1, "hello", (), None)
        row = json.loads(m.JsonLogFormatter().format(record))
        assert row["correlation_id"] == "fmt#7"
    finally:
        m._CORRELATION_ID.reset(token)


def _rows():
    return [
        {"status": "done",
         "attempts": [{"started_at": T0,
                       "ended_at": T0 + timedelta(minutes=30)}],
         "events": [
             {"verb": "handoff", "at": T0 - timedelta(minutes=10)},
             {"verb": "claim", "at": T0},
             {"verb": "return_expired",
              "at": T0 + timedelta(minutes=5)}]},
        {"status": "claimed",
         "attempts": [{"started_at": T0, "ended_at": None}],
         "events": [
             {"verb": "handoff_reassign", "at": T0},
             {"verb": "claim", "at": T0 + timedelta(minutes=20)},
             {"verb": "mark_lost_and_return",
              "at": T0 + timedelta(minutes=25)}]},
    ]


def test_five_metrics_compute():
    traffic = {"routes": {
        "/a": {"requests": 80, "not_modified_304": 20},
        "/b": {"requests": 20, "not_modified_304": 5}}}
    values = m.compute_fleet_metrics(_rows(), traffic)
    assert values == {
        "completion_rate": 0.5,
        "duration_avg_minutes": 30.0,
        "ack_latency_avg_minutes": 15.0,
        "lease_expiries": 2,
        "outbound_304_ratio": 0.25,
    }


def test_five_metrics_unknown_never_zero():
    values = m.compute_fleet_metrics([], {"routes": {}})
    assert all(v is None for v in values.values()), values
    # tasks exist but no finished attempt / handoff pair / traffic:
    # those stay unknown; lease count is a real measured 0
    values = m.compute_fleet_metrics(
        [{"status": "open", "attempts": [], "events": []}], None)
    assert values["completion_rate"] == 0.0
    assert values["duration_avg_minutes"] is None
    assert values["ack_latency_avg_minutes"] is None
    assert values["lease_expiries"] == 0
    assert values["outbound_304_ratio"] is None


def test_sync_fleet_metrics_gauges_no_labels_unknown_absent():
    registry = m.MetricsRegistry()
    m.sync_fleet_metrics(m.compute_fleet_metrics(_rows(), None),
                         registry=registry)
    gauges = {g["name"]: g for g in registry.snapshot()["gauges"]}
    assert gauges["hub_task_completion_rate"]["value"] == 0.5
    assert gauges["hub_lease_expiries"]["value"] == 2
    assert "hub_outbound_304_ratio" not in gauges
    for gauge in gauges.values():
        assert gauge["labels"] == {}
    # becoming unknown discards the stale gauge, never writes 0
    m.sync_fleet_metrics(m.compute_fleet_metrics([], None),
                         registry=registry)
    assert registry.snapshot()["gauges"] == []
    rendered = registry.render_prometheus()
    assert "hub_task_completion_rate" not in rendered


def test_fleet_audit_carries_correlation(monkeypatch):
    from app import main
    captured = {}
    monkeypatch.setattr(
        main.audit, "record",
        lambda tenant, action, target, detail: captured.update(
            tenant=tenant, action=action, target=target,
            detail=detail))
    monkeypatch.setattr(main.audit, "principal",
                        lambda auth: "agent:zuse")
    auth = {"tenant_id": "t1", "agent_id": "zuse"}
    main._fleet_audit(auth, "fleet.deliver", "task-9#2",
                      {"in_review": True})
    assert captured["detail"]["correlation_id"] == "task-9#2"
    assert m.current_request_context()["correlation_id"] == "task-9#2"
    m.bind_correlation_id("reset#0")
    m._CORRELATION_ID.set(None)
    # attempt_id in detail is the fallback source
    main._fleet_audit(auth, "fleet.question", "q1",
                      {"attempt_id": "task-9#3"})
    assert captured["detail"]["correlation_id"] == "task-9#3"
    m._CORRELATION_ID.set(None)
    # non-attempt target: no fabricated correlation
    main._fleet_audit(auth, "fleet.complete", "task-9")
    assert "correlation_id" not in captured["detail"]


def test_fleet_metrics_nonobject_inputs_fail_closed():
    # wuse FAIL 6545310829 B-NONOBJECT-CRASH sibling matrix
    for rows in (["x"], {"a": 1}, "x", 42, [None], [[1]]):
        values = m.compute_fleet_metrics(rows, None)
        assert all(v is None for v in values.values()), (rows, values)
    for row in ({"status": "done", "attempts": {"a": 1},
                 "events": []},
                {"status": "done", "attempts": ["x"], "events": []},
                {"status": "done", "attempts": "x", "events": []}):
        values = m.compute_fleet_metrics([row], None)
        assert values["duration_avg_minutes"] is None, values
    for row in ({"status": "done", "attempts": [],
                 "events": {"a": 1}},
                {"status": "done", "attempts": [], "events": ["x"]},
                {"status": "done", "attempts": [], "events": "x"}):
        values = m.compute_fleet_metrics([row], None)
        assert values["ack_latency_avg_minutes"] is None, values
        assert values["lease_expiries"] is None, values
    for traffic in ("x", 42, {"routes": "x"}, {"routes": ["x"]},
                    {"routes": {"r": "x"}},
                    {"routes": {"r": {"requests": "10",
                                      "not_modified_304": 1}}}):
        values = m.compute_fleet_metrics([], traffic)
        assert values["outbound_304_ratio"] is None, (traffic, values)
    registry = m.MetricsRegistry()
    for values in ("x", 42, None, ["x"]):
        normalized = m.sync_fleet_metrics(values, registry=registry)
        assert all(v is None for v in normalized.values())
    assert registry.snapshot()["gauges"] == []


def test_fleet_metrics_ratio_guarded():
    # wuse FAIL 6545310829 B-RATIO-UNGUARDED
    for route in ({"requests": -10, "not_modified_304": 5},
                  {"requests": 10, "not_modified_304": 50},
                  {"requests": True, "not_modified_304": 0},
                  {"requests": 10, "not_modified_304": True},
                  {"requests": float("inf"), "not_modified_304": 1},
                  {"requests": 10, "not_modified_304": float("nan")},
                  {"requests": 10, "not_modified_304": -1}):
        values = m.compute_fleet_metrics(
            [], {"routes": {"r": route}})
        assert values["outbound_304_ratio"] is None, (route, values)
    values = m.compute_fleet_metrics(
        [], {"routes": {"r": {"requests": 10,
                              "not_modified_304": 10}}})
    assert values["outbound_304_ratio"] == 1.0
    # sync side: out-of-range / bool / non-finite become unknown
    registry = m.MetricsRegistry()
    normalized = m.sync_fleet_metrics(
        {"completion_rate": 5.0, "outbound_304_ratio": -0.5,
         "lease_expiries": True, "duration_avg_minutes": float("inf"),
         "ack_latency_avg_minutes": 3}, registry=registry)
    assert normalized["completion_rate"] is None
    assert normalized["outbound_304_ratio"] is None
    assert normalized["lease_expiries"] is None
    assert normalized["duration_avg_minutes"] is None
    assert normalized["ack_latency_avg_minutes"] == 3.0


def test_fleet_metrics_r2_sibling_escapes_fail_closed():
    # wuse r2 FAIL 6545530984: verb list/dict unhashable, huge-int
    # OverflowError, mixed bad row undercount.
    for verb in (["claim"], {"v": 1}, None, 42):
        row = {"status": "done", "attempts": [],
               "events": [{"verb": verb, "at": T0}]}
        values = m.compute_fleet_metrics([row], None)
        assert values["ack_latency_avg_minutes"] is None, values
        assert values["lease_expiries"] is None, values
    for status in (["done"], {"s": 1}, 42):
        row = {"status": status, "attempts": [], "events": []}
        values = m.compute_fleet_metrics([row], None)
        assert values["completion_rate"] is None, values
    huge = 10**400
    values = m.compute_fleet_metrics(
        [], {"routes": {"r": {"requests": huge,
                              "not_modified_304": 1}}})
    assert values["outbound_304_ratio"] is None, values
    values = m.compute_fleet_metrics(
        [], {"routes": {"a": {"requests": 1e308,
                              "not_modified_304": 0},
                        "b": {"requests": 1e308,
                              "not_modified_304": 0}}})
    assert values["outbound_304_ratio"] is None, values
    registry = m.MetricsRegistry()
    normalized = m.sync_fleet_metrics(
        {"completion_rate": huge, "duration_avg_minutes": huge,
         "lease_expiries": huge}, registry=registry)
    assert all(v is None for v in normalized.values()), normalized
    assert registry.snapshot()["gauges"] == []
    # mixed valid + non-dict row: no valid-subset average
    valid = {"status": "done",
             "attempts": [{"started_at": T0,
                           "ended_at": T0 + timedelta(minutes=60)}],
             "events": [{"verb": "handoff", "at": T0},
                        {"verb": "claim",
                         "at": T0 + timedelta(minutes=5)}]}
    for rows in ([valid, "x"], ["x", valid], [valid, None]):
        values = m.compute_fleet_metrics(rows, None)
        assert values["duration_avg_minutes"] is None, values
        assert values["ack_latency_avg_minutes"] is None, values
        assert values["completion_rate"] is None, values
        assert values["lease_expiries"] is None, values
    # valid-only control still measures
    values = m.compute_fleet_metrics([valid], None)
    assert values["duration_avg_minutes"] == 60.0, values
    assert values["ack_latency_avg_minutes"] == 5.0, values
