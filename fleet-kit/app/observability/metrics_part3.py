def sync_envelope_counters(registry=None, snapshot=None):
    """Mirror envelope counters into the metrics registry as
    gauges (absolute process counters; /ops/envelope stays the
    detailed JSON view). Aggregates only: field/event names are
    never label values (cardinality rule)."""
    registry = registry or REGISTRY
    if snapshot is None:
        from app.messaging.envelope_schema import counters_snapshot
        snapshot = counters_snapshot()
    unknown_field = sum((snapshot.get("unknown_field") or {}).values())
    unknown_event = sum(
        (snapshot.get("unknown_event_type") or {}).values())
    gauges = {
        "hub_envelope_dead_letter": snapshot.get("dead_letter", 0),
        "hub_envelope_unknown_version":
            snapshot.get("unknown_version", 0),
        "hub_envelope_unknown_field": unknown_field,
        "hub_envelope_unknown_event_type": unknown_event,
        "hub_envelope_signature_rejected":
            snapshot.get("signature_rejected", 0),
        "hub_envelope_legacy_v0_read":
            snapshot.get("legacy_v0_read", 0),
        "hub_envelope_payload_over_soft_cap":
            snapshot.get("payload_over_soft_cap", 0),
        "hub_envelope_payload_bytes_max":
            snapshot.get("payload_bytes_max", 0),
    }
    for name, value in gauges.items():
        try:
            registry.set_gauge(
                name, value,
                help_text="Envelope counter (process, resets)")
        except Exception:
            pass
    return gauges


# --- #yahj8m impl C: protocol five metrics, wired ---
# protocol.metrics() defined completion_rate / duration_avg /
# ack_latency_avg / lease_expiries / outbound_304_ratio as a pure
# function over rows; nothing fed it and /ops/metrics carried none
# of them. Caliber here, from board data only (no invented data):
# - completion: done / all tasks on the board(s)
# - duration: mean ended-started over finished attempts, minutes
# - ack latency: handoff / handoff_reassign event -> next claim
#   event, minutes. Initial dispatch has no board timestamp
#   (add_task records no event), so it is excluded, never guessed.
# - lease expiries: return_expired + mark_lost_and_return events
# - 304 ratio: traffic counters not_modified_304 / requests
# Unknown (no samples) is None and the gauge is absent -- never 0,
# which would read as a measured zero. Aggregates only: no
# tenant/agent/task labels (registry whitelist enforces it).
FLEET_METRIC_GAUGES = {
    "completion_rate": "hub_task_completion_rate",
    "duration_avg_minutes": "hub_task_duration_avg_minutes",
    "ack_latency_avg_minutes": "hub_task_ack_latency_avg_minutes",
    "lease_expiries": "hub_lease_expiries",
    "outbound_304_ratio": "hub_outbound_304_ratio",
}
_LEASE_EXPIRY_VERBS = frozenset({"return_expired",
                                 "mark_lost_and_return"})
_HANDOFF_VERBS = frozenset({"handoff", "handoff_reassign"})


def _as_datetime(value):
    from datetime import datetime
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(
                value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _minutes_between(start, end):
    start, end = _as_datetime(start), _as_datetime(end)
    if start is None or end is None:
        return None
    try:
        delta = (end - start).total_seconds() / 60.0
    except TypeError:  # naive vs aware mix: unknown, not a guess
        return None
    return delta if delta >= 0 else None


def _finite_nonnegative(value):
    """Valid count/metric number, else None. Bool is not a count.
    Overflow-safe (wuse r2 FAIL 6545530984): huge ints are rejected
    before float() conversion, never OverflowError."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, int) and value > 10**308:
        return None
    try:
        value = float(value)
    except (OverflowError, ValueError):
        return None
    return value if math.isfinite(value) and value >= 0 else None


def _normalize_fleet_inputs(task_rows, traffic_snapshot):
    """Single normalization pipeline for compute (wuse FAIL
    6545310829 B-NONOBJECT-CRASH/B-RATIO-UNGUARDED): every input
    shape is validated here, once, fail-closed. Rows/attempts/
    events are dict-only lists; anything malformed marks the
    affected metric unknown instead of crashing or undercounting.
    Traffic counts must be finite, non-bool, non-negative, with
    not_modified_304 <= requests, else the ratio is unknown."""
    rows, malformed = [], {"rows": False, "attempts": False,
                           "events": False}
    if task_rows is None:
        task_rows = []
    if not isinstance(task_rows, (list, tuple)):
        malformed["rows"] = True
        task_rows = []
    for row in task_rows:
        if not isinstance(row, dict):
            malformed["rows"] = True
            continue
        # status/verb normalized to str-or-malformed here, once
        # (wuse r2): unhashable list/dict verb must never reach the
        # frozenset membership test in compute.
        status = row.get("status")
        if status is not None and not isinstance(status, str):
            malformed["rows"] = True
            status = None
        normalized = {"status": status, "attempts": [], "events": []}
        for field in ("attempts", "events"):
            entries = row.get(field)
            if entries is None:
                entries = []
            if not isinstance(entries, (list, tuple)):
                malformed[field] = True
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    malformed[field] = True
                elif field == "events" and not isinstance(
                        entry.get("verb"), str):
                    malformed["events"] = True
                else:
                    normalized[field].append(entry)
        rows.append(normalized)
    traffic = None  # (requests, not_modified) or None = unknown
    if isinstance(traffic_snapshot, dict):
        routes = traffic_snapshot.get("routes")
        if routes is None:
            routes = {}
        if isinstance(routes, dict):
            requests = not_modified = 0.0
            valid = True
            for route in routes.values():
                if not isinstance(route, dict):
                    valid = False
                    break
                req = _finite_nonnegative(route.get("requests", 0))
                mod = _finite_nonnegative(
                    route.get("not_modified_304", 0))
                if req is None or mod is None or mod > req:
                    valid = False
                    break
                requests += req
                not_modified += mod
                if not (math.isfinite(requests)
                        and math.isfinite(not_modified)):
                    valid = False
                    break
            if valid and requests > 0 and not_modified <= requests:
                traffic = (requests, not_modified)
    return rows, malformed, traffic


def compute_fleet_metrics(task_rows, traffic_snapshot=None):
    """Pure five-metric compute over task rows:
    {status, attempts:[{started_at,ended_at}],
     events:[{verb,at}]}. Malformed input fails closed via
    _normalize_fleet_inputs: affected metric is None (unknown),
    never a crash, a guessed 0, or a ratio outside [0, 1]."""
    rows, malformed, traffic = _normalize_fleet_inputs(
        task_rows, traffic_snapshot)
    durations, ack_latencies = [], []
    lease_expiries = 0
    for row in rows:
        for attempt in row["attempts"]:
            minutes = _minutes_between(attempt.get("started_at"),
                                       attempt.get("ended_at"))
            if minutes is not None:
                durations.append(minutes)
        pending_handoff_at = None
        for event in row["events"]:
            verb = event.get("verb")
            if verb in _LEASE_EXPIRY_VERBS:
                lease_expiries += 1
            elif verb in _HANDOFF_VERBS:
                pending_handoff_at = event.get("at")
            elif verb == "claim" and pending_handoff_at is not None:
                minutes = _minutes_between(pending_handoff_at,
                                           event.get("at"))
                if minutes is not None:
                    ack_latencies.append(minutes)
                pending_handoff_at = None

    def avg(values):
        return round(sum(values) / len(values), 3) if values else None

    done = sum(1 for r in rows if r["status"] == "done")
    ratio = None
    if traffic is not None:
        ratio = round(traffic[1] / traffic[0], 4)
        if not 0.0 <= ratio <= 1.0:  # belt: normalization guards
            ratio = None
    return {
        "completion_rate": (round(done / len(rows), 4)
                            if rows and not malformed["rows"]
                            else None),
        # malformed rows propagate: a valid-subset average would
        # undercount presented as measured (wuse r2 secondary).
        "duration_avg_minutes": (None if malformed["attempts"]
                                 or malformed["rows"]
                                 else avg(durations)),
        "ack_latency_avg_minutes": (None if malformed["events"]
                                    or malformed["rows"]
                                    else avg(ack_latencies)),
        "lease_expiries": (lease_expiries
                           if rows and not malformed["events"]
                           and not malformed["rows"] else None),
        "outbound_304_ratio": ratio,
    }


def _normalize_fleet_values(values):
    """Sync-side half of the same pipeline: non-dict values and
    bool/non-finite/negative/out-of-range metric values become
    unknown (None), never a crash or a bogus gauge."""
    if not isinstance(values, dict):
        values = {}
    normalized = {}
    for key in FLEET_METRIC_GAUGES:
        value = _finite_nonnegative(values.get(key))
        if (value is not None and key in ("completion_rate",
                                          "outbound_304_ratio")
                and value > 1.0):
            value = None
        normalized[key] = value
    return normalized


def sync_fleet_metrics(values, registry=None):
    """Publish the five metrics as label-free gauges. Unknown
    values discard the gauge instead of writing 0."""
    registry = registry or REGISTRY
    normalized = _normalize_fleet_values(values)
    for key, gauge in FLEET_METRIC_GAUGES.items():
        value = normalized[key]
        try:
            if value is None:
                registry.discard_gauge(gauge)
            else:
                registry.set_gauge(
                    gauge, value,
                    help_text="Fleet task metric (#yahj8m impl C); "
                              "absent when unknown")
        except Exception:
            pass
    return normalized


class JsonLogFormatter(logging.Formatter):
    """One JSON object per line; msg sanitized; no null fields."""

    def format(self, record):
        row = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(
                record.created)) + f".{int(record.msecs):03d}Z",
            "level": record.levelname.lower(),
            "logger": record.name,
            "msg": sanitize_log_text(record.getMessage()),
        }
        context = current_request_context()
        for field in ("request_id", "trace_id", "traceparent",
                      "correlation_id", "tenant_id", "agent_id",
                      "task_id", "event_type", "duration_ms",
                      "error_code"):
            value = getattr(record, field, None)
            if value is None:
                value = context.get(field)
            if value is not None:
                row[field] = (sanitize_log_text(value)
                              if isinstance(value, str) else value)
        if record.exc_info and record.exc_info[0] is not None:
            row["exc"] = sanitize_log_text(
                self.formatException(record.exc_info))
        return json.dumps(row, ensure_ascii=False)


def install_json_logging(logger_name="agent_fleet_hub"):
    """B1 wiring: install the JSON formatter on the hub logger once.
    Idempotent across TestClient restarts; returns the handler."""
    logger = logging.getLogger(logger_name)
    for handler in logger.handlers:
        if getattr(handler, "_yahj8m_json", False):
            return handler
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLogFormatter())
    handler._yahj8m_json = True
    logger.addHandler(handler)
    if logger.level == logging.NOTSET:
        logger.setLevel(logging.INFO)
    return handler


class MetricsMiddleware:
    """HTTP RED metrics. Route label is templated by the caller-
    supplied template function (traffic.route_template); raw ids
    never recorded. Fail-open: metrics never break requests."""

    def __init__(self, app, route_template=None, registry=None):
        self.app = app
        self.route_template = route_template or (lambda p: "/{other}")
        self.registry = registry or REGISTRY

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        started = time.monotonic()
        status = {"code": 500}

        async def capture(message):
            if message["type"] == "http.response.start":
                status["code"] = message.get("status", 500)
            await send(message)

        try:
            await self.app(scope, receive, capture)
        finally:
            try:
                route = self.route_template(scope.get("path") or "/")
                code = status["code"]
                code = code if isinstance(code, int) else 500
                labels = {"route": route,
                          "method": scope.get("method", "GET"),
                          "status_class":
                              f"{min(max(code // 100, 1), 5)}xx"}
                self.registry.inc("hub_http_requests_total", labels,
                                  help_text="HTTP requests by route")
                self.registry.observe(
                    "hub_http_request_duration_seconds",
                    time.monotonic() - started, {"route": route},
                    help_text="HTTP request duration seconds")
                if code >= 500:
                    self.registry.inc("hub_http_5xx_total",
                                      {"route": route})
            except Exception:
                pass
