"""zuse 2 gaps: envelope registry CI check + observability phase 2.

Covers what #439/#440 left: log sanitize leaked key=/agent_key/
connect strings (Caddy-log lesson), formatter context fields were
never populated (no request_id/traceparent injection), envelope
counters never reached /ops/metrics, and event_type literals in
code were not checked against the registry.
"""
import asyncio
import json
import logging
import pathlib
import re

from app.messaging import envelope_schema as e
from app.observability import metrics as m


def test_sanitize_credential_names_and_connect_string():
    cases = [
        "GET /fleet/inbox?key=abc123XYZ HTTP/1.1",
        "GET /x?code=connectcode123 HTTP/1.1",
        "agent_key=zzz999",
        "x-agent-key: abc123",
        "X-Api-Key: abc123",
        "connect_code=abc123",
        "auth_code=abc123",
        "octopus-connect:v1:eyJodWIiOiJ4In0",
        '{"agent_key": "zzz999"}',
    ]
    for text in cases:
        out = m.sanitize_log_text(text)
        for secret in ("abc123XYZ", "connectcode123", "zzz999",
                       "abc123", "eyJodWIiOiJ4In0"):
            assert secret not in out, (text, out)
        assert "[redacted]" in out, (text, out)


def test_sanitize_baselines_stay_clean():
    for text in ("status_code=200", "error_code=envelope_invalid",
                 "keyboard=us", "monkey=see", "design=glass",
                 "author=zuse"):
        assert m.sanitize_log_text(text) == text


def test_traceparent_parse():
    good = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"
    assert m.parse_traceparent(good) == (
        good, "4bf92f3577b34da6a3ce929d0e0e4736")
    for bad in (None, "", "garbage",
                "ff-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01",
                "00-" + "0" * 32 + "-00f067aa0ba902b7-01",
                "00-4bf92f3577b34da6a3ce929d0e0e4736-" + "0" * 16 + "-01",
                "00-4BF92F3577B34DA6A3CE929D0E0E4736-00f067aa0ba902b7-01"):
        assert m.parse_traceparent(bad) == (None, None), bad


def _run_middleware(headers):
    seen = {}

    async def app(scope, receive, send):
        seen.update(m.current_request_context())
        await send({"type": "http.response.start", "status": 200,
                    "headers": [(b"content-type", b"text/plain")]})
        await send({"type": "http.response.body", "body": b"ok"})

    sent = []

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "path": "/health",
             "headers": [(k.encode(), v.encode())
                         for k, v in headers.items()]}
    asyncio.run(m.RequestContextMiddleware(app)(
        scope, None, send))
    start = [x for x in sent
             if x["type"] == "http.response.start"][0]
    echoed = {k.decode(): v.decode() for k, v in start["headers"]}
    return seen, echoed


def test_request_context_echo_and_isolation():
    tp = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"
    seen, echoed = _run_middleware(
        {"x-request-id": "req-123", "traceparent": tp})
    assert seen == {"request_id": "req-123",
                    "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
                    "traceparent": tp, "correlation_id": None}
    assert echoed["x-request-id"] == "req-123"
    assert echoed["traceparent"] == tp
    # Context does not leak past the request.
    assert m.current_request_context() == {
        "request_id": None, "trace_id": None, "traceparent": None,
        "correlation_id": None}
    # Invalid client ids are replaced, never echoed/logged as-is.
    seen, echoed = _run_middleware(
        {"x-request-id": "bad id\r\nInjected: 1",
         "traceparent": "garbage"})
    assert seen["request_id"] and " " not in seen["request_id"]
    assert seen["trace_id"] is None and "traceparent" not in echoed
    assert echoed["x-request-id"] == seen["request_id"]


def test_formatter_reads_context():
    token = m._REQUEST_ID.set("req-ctx-1")
    trace_token = m._TRACE_ID.set("a" * 32)
    try:
        record = logging.LogRecord(
            "agent_fleet_hub", logging.INFO, __file__, 1,
            "hello key=abc123XYZ", (), None)
        row = json.loads(m.JsonLogFormatter().format(record))
    finally:
        m._REQUEST_ID.reset(token)
        m._TRACE_ID.reset(trace_token)
    assert row["request_id"] == "req-ctx-1"
    assert row["trace_id"] == "a" * 32
    assert "abc123XYZ" not in row["msg"]


def test_sync_envelope_counters_into_registry():
    registry = m.MetricsRegistry()
    gauges = m.sync_envelope_counters(registry, {
        "dead_letter": 3, "unknown_version": 1,
        "unknown_field": {"x": 2, "y": 5},
        "unknown_event_type": {"a.b": 4},
        "signature_rejected": 1, "legacy_v0_read": 7,
        "payload_over_soft_cap": 2, "payload_bytes_max": 999})
    assert gauges["hub_envelope_dead_letter"] == 3
    assert gauges["hub_envelope_unknown_field"] == 7
    text = registry.render_prometheus()
    assert "hub_envelope_dead_letter 3" in text
    assert "hub_envelope_unknown_event_type 4" in text
    # No field/event names as label values.
    assert 'x="' not in text and "a.b" not in text


def test_event_type_literals_registered():
    root = pathlib.Path(__file__).resolve().parents[1] / "app"
    literals = set()
    for path in root.rglob("*.py"):
        literals.update(re.findall(
            r'event_type\s*=\s*"([^"]+)"',
            path.read_text(encoding="utf-8", errors="ignore")))
    assert literals, "scan found nothing; path drift?"
    unregistered = literals - set(e.EVENT_TYPES)
    assert not unregistered, (
        f"register before use (registry + EVENT_TYPES): "
        f"{sorted(unregistered)}")


def test_envelope_secret_scan_agent_key():
    env = {
        "schema_version": 1,
        "message_id": "123e4567-e89b-42d3-a456-426614174000",
        "event_id": "123e4567-e89b-42d3-a456-426614174001",
        "task_id": "t1", "tenant_id": "demo",
        "sender_agent_id": "zuse", "recipient_agent_id": "muse",
        "protocol": "fleet", "protocol_version": "1",
        "event_type": "task.message",
        "created_at": "2026-12-29T11:06:00.000Z",
        "correlation_id": "c1", "idempotency_key": "k1",
        "trace_id": "tr1", "level": "normal",
        "payload": {"agent_key": "zzz999"},
    }
    try:
        e.validate_envelope(env)
        raise AssertionError("agent_key payload accepted")
    except e.EnvelopeError as err:
        assert "zzz999" not in str(err)
