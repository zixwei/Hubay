"""Official-connection failover, phase 1: observe only (#mbedem).

Interface frozen v1 per wuse M1-M7 design nod. This module classifies
official fault signals and computes the would-be decision; it never
switches connections, never reads credentials, and has no switch
enable flag. Real switching is phase 2 and needs separate confirmation.

Compliance encoding (wuse boundaries): quota never triggers, same
account-pool never互切, 429 never switches within same canonical
provider, auth_expired is disposition-only, trial connections never
participate, unknown signals never switch.
"""
import hashlib
import json

TABLE_VERSION = "failover-table-v1"
POLICY_VERSION = "failover-policy-v1"
RETRY_AFTER_CAP_SECONDS = 3600
EVIDENCE_MAX_TTL_DAYS = 30

SIGNAL_CLASSES = (
    "quota_exhausted", "rate_limited", "provider_5xx",
    "connection_failure", "auth_expired", "unknown",
)
# Most strict wins on conflict.
_PRIORITY = {name: i for i, name in enumerate(
    ("quota_exhausted", "auth_expired", "rate_limited",
     "provider_5xx", "connection_failure", "unknown"))}

TERMINAL_CODES = (
    "trial_no_failover", "quota_rejected", "auth_expired_no_switch",
    "unknown_signal_no_switch", "evidence_invalid", "same_pool_only",
    "no_official_connection", "no_equivalent_official_connection",
    "switch_limit_reached", "cooldown_active", "audit_unavailable",
    "secret_store_unavailable", "switch_failed_fail_closed",
    "backoff_rate_limited", "switched",
)

# Frozen classification table. Rows: provider_canonical ->
# {(http_status or None, field_path, field_value or None): signal}
# field_value None means status-only row. Only structured fields at
# the registered path are read; free text is never inspected.
# Terms references (checked 2026-12-29): OpenAI API error codes
# https://platform.openai.com/docs/guides/error-codes ;
# Anthropic API errors https://docs.anthropic.com/en/api/errors .
# Unregistered providers classify unknown (no trigger).
_CLASS_TABLE = {
    "openai": {
        (429, "error.code", "insufficient_quota"): "quota_exhausted",
        (429, "error.type", "insufficient_quota"): "quota_exhausted",
        (None, "error.code", "insufficient_quota"): "quota_exhausted",
        (None, "error.type", "insufficient_quota"): "quota_exhausted",
        (429, "error.code", "rate_limit_exceeded"): "rate_limited",
        (429, None, None): "rate_limited",
        (401, "error.code", "invalid_api_key"): "auth_expired",
        (401, None, None): "auth_expired",
    },
    "anthropic": {
        (429, "error.type", "rate_limit_error"): "rate_limited",
        (429, None, None): "rate_limited",
        (401, "error.type", "authentication_error"): "auth_expired",
        (401, None, None): "auth_expired",
        (529, "error.type", "overloaded_error"): "provider_5xx",
    },
}
_FIELD_PATHS = {
    "openai": ("error.code", "error.type"),
    "anthropic": ("error.type",),
}
# Cross-pool same-provider exception registry: frozen, default empty.
# Rows need (provider_canonical, terms_ref, wuse review id, version).
SAME_PROVIDER_EXCEPTION_REGISTRY = ()

_INTERNAL_PREFIX = "connector_failover:"


def _structured_value(body, path):
    cur = body
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    if not isinstance(cur, str) or not cur or len(cur) > 64:
        return None
    return cur


def classify(provider_canonical, http_status=None, body=None,
             transport_error=None, internal_code=None):
    """Pure classifier. Returns dict(signal_class, conflict,
    table_version). Unknown/table-external never triggers."""
    if internal_code is not None:
        # D14: internal codes re-fed are never reclassified.
        return {"signal_class": "unknown", "conflict": False,
                "table_version": TABLE_VERSION, "internal_refeed": True,
                "preserved_code": internal_code
                if internal_code in TERMINAL_CODES else None}
    if transport_error is not None:
        if transport_error in ("connect_refused", "dns", "tls",
                               "timeout"):
            return {"signal_class": "connection_failure",
                    "conflict": False, "table_version": TABLE_VERSION}
        return {"signal_class": "unknown", "conflict": False,
                "table_version": TABLE_VERSION}
    if not isinstance(provider_canonical, str) \
            or provider_canonical not in _CLASS_TABLE:
        return {"signal_class": "unknown", "conflict": False,
                "table_version": TABLE_VERSION}
    if isinstance(http_status, bool) or not isinstance(http_status, int):
        return {"signal_class": "unknown", "conflict": False,
                "table_version": TABLE_VERSION}
    table = _CLASS_TABLE[provider_canonical]
    hits = []
    for path in _FIELD_PATHS[provider_canonical]:
        value = _structured_value(body, path)
        if value is not None:
            hit = table.get((http_status, path, value)) or table.get((None, path, value))
            if hit:
                hits.append(hit)
    status_hit = table.get((http_status, None, None))
    if status_hit:
        hits.append(status_hit)
    if 500 <= http_status <= 599:
        hits.append("provider_5xx")
    if not hits:
        return {"signal_class": "unknown", "conflict": False,
                "table_version": TABLE_VERSION}
    hits.sort(key=lambda s: _PRIORITY[s])
    return {"signal_class": hits[0],
            "conflict": len(set(hits)) > 1,
            "table_version": TABLE_VERSION}


_EVIDENCE_FIELDS = (
    "evidence_id", "tenant_id", "connection_id", "provider_canonical",
    "account_pool_id", "auth_kind", "authorization_source",
    "subject_ref_hash", "issued_at", "verified_at", "expires_at",
    "terms_ref", "equivalence_labels",
)
_AUTH_KINDS = ("oauth", "official_api_key", "official_mcp")


def evidence_valid(evidence, *, tenant_id, connection_id,
                   provider_canonical, now):
    """Shape + TTL + binding check. now/verified/expires are epoch
    seconds (floats). Missing anything is invalid."""
    if not isinstance(evidence, dict):
        return False
    for field in _EVIDENCE_FIELDS:
        if evidence.get(field) in (None, "", []):
            return False
    if evidence["tenant_id"] != tenant_id \
            or evidence["connection_id"] != connection_id \
            or evidence["provider_canonical"] != provider_canonical:
        return False
    if evidence["auth_kind"] not in _AUTH_KINDS:
        return False
    try:
        verified = float(evidence["verified_at"])
        expires = float(evidence["expires_at"])
    except (TypeError, ValueError):
        return False
    if verified > now or expires <= now:
        return False
    if expires - verified > EVIDENCE_MAX_TTL_DAYS * 86400 + 1:
        return False
    return True


def _snapshot_hash(candidates):
    rows = [{
        "connection_id": c.get("connection_id"),
        "provider_canonical": c.get("provider_canonical"),
        "account_pool_id": c.get("account_pool_id"),
        "auth_kind": (c.get("evidence") or {}).get("auth_kind"),
        "status": c.get("status"),
        "evidence_id": (c.get("evidence") or {}).get("evidence_id"),
        "equivalence_labels": sorted(
            (c.get("evidence") or {}).get("equivalence_labels") or []),
    } for c in candidates]
    blob = json.dumps(rows, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


def decide(*, signal, source, candidates, now, switches_in_window=0,
           switch_limit=1, cooldown_until=None, retry_after_seconds=None,
           probe=False):
    """Would-be decision (observe). Returns dict with terminal
    reason_code, would_switch target or None, exclusion summary and
    audit detail. Never performs a switch."""
    excluded = {"trial": 0, "same_pool": 0, "same_canonical": 0,
                "evidence_invalid": 0, "not_official": 0,
                "not_equivalent": 0, "cross_tenant": 0}
    base = {"would_switch_to": None, "excluded": excluded,
            "table_version": TABLE_VERSION,
            "policy_version": POLICY_VERSION, "probe": bool(probe)}
    if probe:
        # M6: probes never enter decision/metering of would-be.
        return {**base, "reason_code": "unknown_signal_no_switch",
                "probe_only": True}
    if source.get("is_trial"):
        return {**base, "reason_code": "trial_no_failover"}
    cls = signal.get("signal_class")
    if cls == "quota_exhausted":
        return {**base, "reason_code": "quota_rejected"}
    if cls == "auth_expired":
        return {**base, "reason_code": "auth_expired_no_switch"}
    if cls not in ("rate_limited", "provider_5xx",
                   "connection_failure"):
        return {**base, "reason_code": "unknown_signal_no_switch"}
    if cls == "rate_limited" and retry_after_seconds is not None:
        wait = max(0, min(int(retry_after_seconds),
                          RETRY_AFTER_CAP_SECONDS))
        return {**base, "reason_code": "backoff_rate_limited",
                "backoff_seconds": wait}
    # Anti-flap gate before candidate ladder; limit before cooldown.
    if switches_in_window >= switch_limit:
        return {**base, "reason_code": "switch_limit_reached"}
    if cooldown_until is not None and now < cooldown_until:
        return {**base, "reason_code": "cooldown_active"}
    if not evidence_valid(
            source.get("evidence"), tenant_id=source.get("tenant_id"),
            connection_id=source.get("connection_id"),
            provider_canonical=source.get("provider_canonical"),
            now=now):
        return {**base, "reason_code": "evidence_invalid"}
    stage = list(candidates or [])
    # Ladder stage 1: tenant/official/evidence.
    nxt = []
    for c in stage:
        if c.get("tenant_id") != source.get("tenant_id"):
            excluded["cross_tenant"] += 1
        elif not c.get("official") or c.get("status") != "Active":
            excluded["not_official"] += 1
        elif not evidence_valid(
                c.get("evidence"), tenant_id=c.get("tenant_id"),
                connection_id=c.get("connection_id"),
                provider_canonical=c.get("provider_canonical"),
                now=now):
            excluded["evidence_invalid"] += 1
        else:
            nxt.append(c)
    if stage and not nxt:
        code = ("evidence_invalid" if excluded["evidence_invalid"]
                and not excluded["not_official"]
                and not excluded["cross_tenant"]
                else "no_official_connection")
        return {**base, "reason_code": code}
    if not stage:
        return {**base, "reason_code": "no_official_connection"}
    stage = nxt
    # Stage 2: candidate trial excluded.
    nxt = []
    for c in stage:
        if c.get("is_trial"):
            excluded["trial"] += 1
        else:
            nxt.append(c)
    if not nxt:
        return {**base, "reason_code": "no_official_connection"}
    stage = nxt
    # Stage 3: same pool never; 429 also same canonical; same
    # provider cross-pool only via frozen exception registry.
    registered = {row[0] for row in SAME_PROVIDER_EXCEPTION_REGISTRY}
    nxt = []
    for c in stage:
        if c.get("account_pool_id") == source.get("account_pool_id"):
            excluded["same_pool"] += 1
        elif cls == "rate_limited" and c.get("provider_canonical") \
                == source.get("provider_canonical"):
            excluded["same_canonical"] += 1
        elif c.get("provider_canonical") \
                == source.get("provider_canonical") \
                and c.get("provider_canonical") not in registered:
            excluded["same_canonical"] += 1
        else:
            nxt.append(c)
    if not nxt:
        code = ("same_pool_only" if excluded["same_pool"]
                and not excluded["same_canonical"]
                else "no_official_connection")
        return {**base, "reason_code": code}
    stage = nxt
    # Stage 4: equivalence labels must cover source requirement.
    required = set(source.get("required_labels") or [])
    nxt = []
    for c in stage:
        labels = set((c.get("evidence") or {}).get(
            "equivalence_labels") or [])
        if required <= labels:
            nxt.append(c)
        else:
            excluded["not_equivalent"] += 1
    if not nxt:
        return {**base,
                "reason_code": "no_equivalent_official_connection"}
    nxt.sort(key=lambda c: c.get("priority", 999))
    target = nxt[0]
    return {**base, "reason_code": "switched",
            "would_switch_to": target.get("connection_id"),
            "candidate_snapshot_hash": _snapshot_hash(candidates or [])}


def audit_detail(*, signal, decision, source, agent_id, attempt_seq,
                 coalesced_count=0):
    """Closed-field audit detail: no credentials, no body text.
    Includes coalesced_count and exclusion summary (wuse必核)."""
    return {
        "signal_class": signal.get("signal_class"),
        "conflict": bool(signal.get("conflict")),
        "from_connection_id": source.get("connection_id"),
        "to_connection_id": decision.get("would_switch_to"),
        "reason_code": decision.get("reason_code"),
        "agent_id": agent_id,
        "attempt_seq": attempt_seq,
        "table_version": TABLE_VERSION,
        "policy_version": POLICY_VERSION,
        "candidate_snapshot_hash": decision.get(
            "candidate_snapshot_hash"),
        "coalesced_count": int(coalesced_count),
        "exclusion_summary": dict(decision.get("excluded") or {}),
    }


def reverify_before_switch(*, snapshot_hash, source, target, candidates,
                           now):
    """TOCTOU re-check (phase-2 gate, pure): evidence/status must
    still be valid and snapshot unchanged, else evidence_invalid."""
    if _snapshot_hash(candidates or []) != snapshot_hash:
        return "evidence_invalid"
    for conn in (source, target):
        if conn.get("status") != "Active" or not evidence_valid(
                conn.get("evidence"), tenant_id=conn.get("tenant_id"),
                connection_id=conn.get("connection_id"),
                provider_canonical=conn.get("provider_canonical"),
                now=now):
            return "evidence_invalid"
    return None


def reconcile_orphans(decisions, outcomes, *, now, timeout_seconds=120):
    """Pure orphan scan: decision (agent_id, attempt_seq, ts) with no
    outcome past timeout -> unknown_aborted append list."""
    done = {(o[0], o[1]) for o in outcomes}
    return [{"agent_id": a, "attempt_seq": s,
             "outcome": "unknown_aborted"}
            for a, s, ts in decisions
            if (a, s) not in done and now - ts >= timeout_seconds]


class ObserveRecorder:
    """Observe-only metering: probe / observe / switch counters are
    separate; observe never writes decision/outcome audit actions."""

    def __init__(self, record=None):
        self._record = record
        self.probe_total = 0
        self.observe_total = {}
        self.switch_total = {}

    def observe(self, *, signal, decision, source, agent_id,
                attempt_seq, coalesced_count=0):
        if decision.get("probe_only"):
            self.probe_total += 1
            return None
        key = (signal.get("signal_class"), decision.get("reason_code"))
        self.observe_total[key] = self.observe_total.get(key, 0) + 1
        detail = audit_detail(
            signal=signal, decision=decision, source=source,
            agent_id=agent_id, attempt_seq=attempt_seq,
            coalesced_count=coalesced_count)
        if self._record is not None:
            self._record("connector.failover.observe", detail)
        return detail
