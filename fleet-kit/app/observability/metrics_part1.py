
LOG_RETENTION_DAYS = 14
LABEL_WHITELIST = frozenset({
    "route", "method", "status_class", "event_type", "channel",
    "result", "check", "severity",
})
_FORBIDDEN_LABELS = frozenset({
    "tenant_id", "agent_id", "task_id", "trace_id", "message_id",
})
_MAX_SERIES = 5000
_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)
_METRIC_NAME_RE = re.compile(r"^[a-zA-Z_:][a-zA-Z0-9_:]{0,127}$")
# B3: label VALUES are normalized here, one layer, never free-form.
_VALUE_WHITELISTS = {
    "method": frozenset({
        "GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS",
        "TRACE", "CONNECT"}),
    "status_class": frozenset({"1xx", "2xx", "3xx", "4xx", "5xx"}),
    "result": frozenset({
        "ok", "fail", "deduped", "backoff", "timeout", "duplicate",
        "degraded",
        "down", "unknown"}),
    "severity": frozenset({"notice", "warning", "p1", "p0"}),
    "channel": frozenset({
        "sse", "wake_email", "webhook", "longpoll", "wake", "email"}),
    "check": frozenset({"db", "audit_chain", "outbox", "sse"}),
}
_VALUE_FALLBACK = {"method": "OTHER"}
# Free-ish values (route templates, registered event types) still get
# format checks + a distinct-value cap folding to "other", so a
# client cannot mint unbounded series until the series cap drops
# legitimate ones.
_DISTINCT_CAPS = {"route": 256, "event_type": 128}
_ROUTE_RE = re.compile(r"^/[A-Za-z0-9_./{}()\-]{0,127}$")
_EVENT_TYPE_RE = re.compile(r"^[a-z][a-z0-9_.\-]{0,63}$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


def _finite_number(value, *, allow_negative):
    """B5: reject bool/NaN/Inf (and negatives where meaningless)
    fail-closed; nothing is stored for a rejected value."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"numeric value required, got {type(value).__name__}")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("non-finite numeric value rejected")
    if not allow_negative and number < 0:
        raise ValueError("negative value rejected")
    return number


def _check_metric_name(name):
    if not isinstance(name, str) or not _METRIC_NAME_RE.match(name):
        raise ValueError(f"bad metric name {name!r}")
    return name


def _clean_help(help_text, fallback):
    text = _CONTROL_RE.sub(" ", str(help_text or fallback))[:200]
    return text.strip() or fallback


class MetricsRegistry:
    """Process-local registry; restart resets (HELP says so)."""

    def __init__(self):
        self._lock = threading.Lock()
        self.started = time.time()
        self._counters = {}
        self._gauges = {}
        self._histograms = {}
        self._help = {}
        self._seen_values = {k: set() for k in _DISTINCT_CAPS}

    def _normalize_labels(self, labels):
        labels = dict(labels or {})
        bad = set(labels) - LABEL_WHITELIST
        if bad:
            raise ValueError(f"label not whitelisted: {sorted(bad, key=str)}")
        if set(labels) & _FORBIDDEN_LABELS:
            raise ValueError("identity label forbidden")
        out = {}
        for key, raw in labels.items():
            value = _CONTROL_RE.sub("", str(raw)).strip()[:128]
            whitelist = _VALUE_WHITELISTS.get(key)
            if whitelist is not None:
                candidate = value.upper() if key == "method" \
                    else value.lower()
                out[key] = candidate if candidate in whitelist \
                    else _VALUE_FALLBACK.get(key, "unknown")
            elif key == "route":
                if value in ("(unmatched)", "/{other}"):
                    out[key] = value
                elif _ROUTE_RE.match(value):
                    out[key] = self._fold_distinct(key, value)
                else:
                    out[key] = "other"
            elif key == "event_type":
                out[key] = self._fold_distinct(key, value) \
                    if _EVENT_TYPE_RE.match(value) else "unknown"
            else:  # pragma: no cover - whitelist covers all keys
                out[key] = "unknown"
        return dict(sorted(out.items()))

    def _fold_distinct(self, key, value):
        seen = self._seen_values[key]
        if value in seen or len(seen) < _DISTINCT_CAPS[key]:
            seen.add(value)
            return value
        return "other"

    def _key(self, name, labels):
        return (_check_metric_name(name),
                tuple(self._normalize_labels(labels).items()))

    def _room(self, store, key):
        return key in store or len(store) < _MAX_SERIES

    def inc(self, name, labels=None, value=1.0, help_text=""):
        amount = _finite_number(value, allow_negative=False)
        with self._lock:
            key = self._key(name, labels)
            if not self._room(self._counters, key):
                return False
            self._counters[key] = self._counters.get(key, 0.0) + amount
            if help_text:
                self._help[name] = _clean_help(help_text, name)
            return True

    def set_gauge(self, name, value, labels=None, help_text=""):
        number = _finite_number(value, allow_negative=True)
        with self._lock:
            key = self._key(name, labels)
            if not self._room(self._gauges, key):
                return False
            self._gauges[key] = number
            if help_text:
                self._help[name] = _clean_help(help_text, name)
            return True

    def discard_gauge(self, name):
        """Drop every gauge series for name (value became unknown;
        a stale last-known number must not pose as current)."""
        _check_metric_name(name)
        with self._lock:
            for key in [k for k in self._gauges if k[0] == name]:
                del self._gauges[key]

    def observe(self, name, value, labels=None, help_text=""):
        number = _finite_number(value, allow_negative=False)
        with self._lock:
            key = self._key(name, labels)
            if not self._room(self._histograms, key):
                return False
            h = self._histograms.setdefault(
                key, {"buckets": [0] * len(_BUCKETS),
                      "sum": 0.0, "count": 0})
            for i, bound in enumerate(_BUCKETS):
                if number <= bound:
                    h["buckets"][i] += 1
            h["sum"] += number
            h["count"] += 1
            if help_text:
                self._help[name] = _clean_help(help_text, name)
            return True

    def snapshot(self):
        with self._lock:
            def rows(store):
                return [{"name": n, "labels": dict(lb), "value": v}
                        for (n, lb), v in sorted(store.items())]
            hist = []
            for (n, lb), h in sorted(self._histograms.items()):
                hist.append({"name": n, "labels": dict(lb),
                             "buckets": [
                                 {"le": b, "count": c}
                                 for b, c in zip(_BUCKETS, h["buckets"])],
                             "sum": h["sum"], "count": h["count"]})
            return {
                "process_start_time_seconds": self.started,
                "counting": "per-process; resets on restart",
                "counters": rows(self._counters),
                "gauges": rows(self._gauges),
                "histograms": hist,
                "series": (len(self._counters) + len(self._gauges)
                           + len(self._histograms)),
            }

    def render_prometheus(self):
        snap = self.snapshot()
        lines = [
            "# HELP process_start_time_seconds Process start (unix); "
            "counters reset on restart.",
            "# TYPE process_start_time_seconds gauge",
            f"process_start_time_seconds {snap['process_start_time_seconds']}",
        ]
        seen = set()

        def escape(value):
            # Prometheus label-value escaping, defense in depth even
            # though values are normalized at write time (B3).
            return (str(value).replace("\\", "\\\\")
                    .replace('"', '\\"')
                    .replace("\n", "\\n").replace("\r", "\\r"))

        def label_text(labels):
            if not labels:
                return ""
            inner = ",".join(
                f'{k}="{escape(v)}"' for k, v in labels.items())
            return "{" + inner + "}"

        for kind, rows in (("counter", snap["counters"]),
                           ("gauge", snap["gauges"])):
            for row in rows:
                if row["name"] not in seen:
                    seen.add(row["name"])
                    lines.append(
                        f"# HELP {row['name']} "
                        f"{_clean_help(self._help.get(row['name']), row['name'])}")
                    lines.append(f"# TYPE {row['name']} {kind}")
                lines.append(
                    f"{row['name']}{label_text(row['labels'])} "
                    f"{row['value']}")
        for row in snap["histograms"]:
            if row["name"] not in seen:
                seen.add(row["name"])
                lines.append(f"# HELP {row['name']} "
                             f"{_clean_help(self._help.get(row['name']), row['name'])}")
                lines.append(f"# TYPE {row['name']} histogram")
            for bucket in row["buckets"]:
                lb = dict(row["labels"], le=str(bucket["le"]))
                lines.append(f"{row['name']}_bucket{label_text(lb)} "
                             f"{bucket['count']}")
            lb = dict(row["labels"], le="+Inf")
            lines.append(f"{row['name']}_bucket{label_text(lb)} "
                         f"{row['count']}")
            lines.append(f"{row['name']}_sum{label_text(row['labels'])} "
                         f"{row['sum']}")
            lines.append(f"{row['name']}_count{label_text(row['labels'])} "
                         f"{row['count']}")
        return "\n".join(lines) + "\n"


REGISTRY = MetricsRegistry()


class ProbeCache:
    """Cached health probes: /health and /ops/metrics never query DB
    on the request path; stale probe = degraded, failed = down.
    The background probe loop in main.py reports all four checks."""

    NAMES = ("db", "audit_chain", "outbox", "sse")

    def __init__(self, stale_after_seconds=120.0):
        self._lock = threading.Lock()
        self._checks = {}
        self.stale_after = stale_after_seconds

    def report(self, name, status, reason="", now=None):
        if name not in self.NAMES:
            raise ValueError(f"bad probe name {name!r}")
        if status not in ("ok", "degraded", "down"):
            raise ValueError(f"bad probe status {status!r}")
        with self._lock:
            previous = self._checks.get(name, {}).get("status")
            self._checks[name] = {
                "status": status, "reason": str(reason)[:200],
                "at": time.time() if now is None else now}
        return previous

    def snapshot(self, now=None):
        now = time.time() if now is None else now
        out = {}
        with self._lock:
            items = dict(self._checks)
        for name in self.NAMES:
            row = items.get(name)
            if row is None:
                out[name] = {"status": "degraded",
                             "reason": "probe not run yet"}
            elif now - row["at"] > self.stale_after \
                    and row["status"] == "ok":
                out[name] = {"status": "degraded",
                             "reason": "probe stale"}
            else:
                out[name] = {"status": row["status"],
                             "reason": row["reason"]}
        return out

    @staticmethod
    def overall(checks):
        statuses = {c["status"] for c in checks.values()}
        if "down" in statuses:
            return "down"
        if "degraded" in statuses:
            return "degraded"
        return "ok"


PROBES = ProbeCache()


class AlertDedup:
    """30-minute dedup window. First alert (incl. P0) always sends;
    repeats inside the window are counted, not sent; a severity
    escalation bypasses dedup. B4: the dedup window commits ONLY on
    sender success -- a failed P0 at t retries at t+100 and sends,
    never deduped away. Sender failure degrades health."""

    WINDOW_SECONDS = 30 * 60
    # B1: a failed attempt (e.g. wake no_channel) does not commit
    # the dedup window, but the 15s probe loop must not re-attempt
    # (and audit-record) every tick. Fixed-anchor backoff: within
    # 60s of the failed attempt, same/lower severity returns
    # degraded without calling the sender; escalation bypasses and
    # re-anchors. Retry at t+100 still sends (B4).
    FAILURE_BACKOFF_SECONDS = 60
    _SEVERITY_RANK = {"notice": 0, "warning": 1, "p1": 2, "p0": 3}

    def __init__(self, sender=None, registry=None, probes=None):
        self._lock = threading.Lock()
        self._last = {}
        self._last_failure = {}
        self.sender = sender  # callable(rule, severity, detail) -> bool
        self.registry = registry or REGISTRY
        self.probes = probes or PROBES

    def fire(self, rule, severity, detail="", now=None):
        now = time.time() if now is None else now
        severity_key = str(severity).lower()
        rank = self._SEVERITY_RANK.get(severity_key, 1)
        key = _CONTROL_RE.sub("", str(rule))[:128] or "unknown"
        with self._lock:
            last = self._last.get(key)
            if (last is not None
                    and now - last["at"] < self.WINDOW_SECONDS
                    and rank <= last["rank"]):
                deduped = True
            else:
                deduped = False
        if deduped:
            self.registry.inc(
                "hub_alert_deduped_total",
                {"result": "deduped", "severity": severity_key})
            return {"sent": False, "deduped": True, "degraded": False}
        with self._lock:
            failure = self._last_failure.get(key)
            backed_off = (
                failure is not None
                and now - failure["at"] < self.FAILURE_BACKOFF_SECONDS
                and rank <= failure["rank"])
        if backed_off:
            self.registry.inc(
                "hub_alert_deduped_total",
                {"result": "backoff", "severity": severity_key})
            return {"sent": False, "deduped": True, "degraded": True}
        sent = True
        if self.sender is not None:
            try:
                sent = bool(self.sender(key, severity_key, detail))
            except Exception:
                sent = False
        degraded = not sent
        if not sent:
            with self._lock:
                self._last_failure[key] = {"at": now, "rank": rank}
        if sent:
            with self._lock:
                self._last_failure.pop(key, None)
            # Commit the window only now (B4). A concurrent newer
            # success is never rewound.
            with self._lock:
                last = self._last.get(key)
                if last is None or now >= last["at"]:
                    self._last[key] = {"at": now, "rank": rank}
        self.registry.inc(
            "hub_alert_total",
            {"result": "ok" if sent else "fail",
             "severity": severity_key})
        if degraded:
            self.probes.report("outbox", "degraded",
                               "alert sender failed (system.notice/wake)")
        return {"sent": sent, "deduped": False, "degraded": degraded}


