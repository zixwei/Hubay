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
import math
import re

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

_PROVIDER_ALIASES = {
    "openai": "openai", "openaiapi": "openai",
    "anthropic": "anthropic", "anthropicapi": "anthropic",
    "claude": "anthropic", "claudeapi": "anthropic",
}


def canonical_provider(provider):
    """Free-text provider -> frozen canonical, else None (unknown).
    Case/space/separator-insensitive; unregistered never triggers."""
    if not isinstance(provider, str):
        return None
    key = re.sub(r"[^a-z0-9]", "", provider.strip().lower())
    return _PROVIDER_ALIASES.get(key)


def _finite_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    out = float(value)
    return out if math.isfinite(out) else None


def _safe_int(value, default=0):
    num = _finite_number(value)
    return default if num is None else int(num)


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
    provider_canonical = canonical_provider(provider_canonical)
    if provider_canonical is None:
        # Unregistered provider stays unknown, transport included.
        return {"signal_class": "unknown", "conflict": False,
                "table_version": TABLE_VERSION}
    if transport_error is not None:
        if transport_error in ("connect_refused", "dns", "tls",
                               "timeout", "reset"):
            return {"signal_class": "connection_failure",
                    "conflict": False, "table_version": TABLE_VERSION}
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
                   provider_canonical, now, account_pool_id=None):
    """Shape + TTL + binding check. now/issued/verified/expires are
    epoch seconds. Degraded shapes are invalid, never raise."""
    if not isinstance(evidence, dict):
        return False
    now_num = _finite_number(now)
    if now_num is None:
        return False
    for field in _EVIDENCE_FIELDS:
        if field in ("issued_at", "verified_at", "expires_at",
                     "equivalence_labels"):
            continue
        value = evidence.get(field)
        if not isinstance(value, str) or not value:
            return False
    labels = evidence.get("equivalence_labels")
    if not isinstance(labels, list) or not labels or any(
            not isinstance(x, str) or not x for x in labels):
        return False
    if not isinstance(tenant_id, str) or not tenant_id \
            or not isinstance(connection_id, str) or not connection_id \
            or not isinstance(account_pool_id, str) \
            or not account_pool_id:
        return False
    if evidence["tenant_id"] != tenant_id \
            or evidence["connection_id"] != connection_id \
            or evidence["account_pool_id"] != account_pool_id \
            or canonical_provider(evidence["provider_canonical"]) \
            != canonical_provider(provider_canonical) \
            or canonical_provider(provider_canonical) is None:
        return False
    if evidence["auth_kind"] not in _AUTH_KINDS:
        return False
    issued = _finite_number(evidence.get("issued_at"))
    verified = _finite_number(evidence.get("verified_at"))
    expires = _finite_number(evidence.get("expires_at"))
    if issued is None or verified is None or expires is None:
        return False
    if not issued <= verified <= now_num < expires:
        return False
    cap = EVIDENCE_MAX_TTL_DAYS * 86400 + 1
    if expires - verified > cap or expires - issued > cap:
        return False
    return True


def _snapshot_hash(candidates):
    rows = []
    for c in candidates if isinstance(candidates, list) else []:
        if not isinstance(c, dict):
            rows.append({"degraded": type(c).__name__})
            continue
        ev = c.get("evidence")
        ev = ev if isinstance(ev, dict) else {}
        labels = ev.get("equivalence_labels")
        rows.append({
            "connection_id": c.get("connection_id"),
            "provider_canonical": c.get("provider_canonical"),
            "account_pool_id": c.get("account_pool_id"),
            "auth_kind": ev.get("auth_kind"),
            "status": c.get("status"),
            "evidence_id": ev.get("evidence_id"),
            "equivalence_labels": sorted(labels) if isinstance(
                labels, list) and all(
                    isinstance(x, str) for x in labels) else [],
        })
    blob = json.dumps(rows, sort_keys=True, separators=(",", ":"),
                      default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def decide(*, signal, source, candidates, now, switches_in_window=0,
           switch_limit=1, cooldown_until=None, retry_after_seconds=None,
           probe=False):
    """Would-be decision (observe). Returns dict with terminal
    reason_code, would_switch target or None, exclusion summary and
    audit detail. Never performs a switch."""
    if not isinstance(signal, dict):
        signal = {}
    if not isinstance(source, dict):
        source = {}
    if not isinstance(candidates, list):
        candidates = []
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
        retry_num = _finite_number(retry_after_seconds)
        # Degraded Retry-After fails closed at the cap, never raises
        # and never falls through to a would-be switch.
        wait = RETRY_AFTER_CAP_SECONDS if retry_num is None else \
            max(0, min(int(retry_num), RETRY_AFTER_CAP_SECONDS))
        return {**base, "reason_code": "backoff_rate_limited",
                "backoff_seconds": wait}
    # Anti-flap gate before candidate ladder; limit before cooldown.
    switches_num = _finite_number(switches_in_window)
    limit_num = _finite_number(switch_limit)
    if switches_num is None or limit_num is None \
            or switches_num >= limit_num:
        return {**base, "reason_code": "switch_limit_reached"}
    cooldown_num = _finite_number(cooldown_until) \
        if cooldown_until is not None else None
    now_num = _finite_number(now)
    if cooldown_until is not None and (cooldown_num is None
                                       or now_num is None
                                       or now_num < cooldown_num):
        return {**base, "reason_code": "cooldown_active"}
    if not evidence_valid(
            source.get("evidence"), tenant_id=source.get("tenant_id"),
            connection_id=source.get("connection_id"),
            provider_canonical=source.get("provider_canonical"),
            now=now,
            account_pool_id=source.get("account_pool_id")):
        return {**base, "reason_code": "evidence_invalid"}
    stage = list(candidates or [])
    # Ladder stage 1: tenant/official/evidence.
    nxt = []
    for c in stage:
        if not isinstance(c, dict):
            excluded["not_official"] += 1
        elif c.get("tenant_id") != source.get("tenant_id"):
            excluded["cross_tenant"] += 1
        elif not c.get("official") or c.get("status") != "Active":
            excluded["not_official"] += 1
        elif not evidence_valid(
                c.get("evidence"), tenant_id=c.get("tenant_id"),
                connection_id=c.get("connection_id"),
                provider_canonical=c.get("provider_canonical"),
                now=now, account_pool_id=c.get("account_pool_id")):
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
    registered = {canonical_provider(row[0])
                  for row in SAME_PROVIDER_EXCEPTION_REGISTRY
                  if isinstance(row, (list, tuple)) and row}
    src_canonical = canonical_provider(source.get("provider_canonical"))
    nxt = []
    for c in stage:
        cand_canonical = canonical_provider(
            c.get("provider_canonical"))
        if cand_canonical is None or src_canonical is None:
            excluded["evidence_invalid"] += 1
        elif c.get("account_pool_id") == source.get("account_pool_id"):
            excluded["same_pool"] += 1
        elif cand_canonical == src_canonical and (
                cls == "rate_limited"
                or cand_canonical not in registered):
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
    raw_required = source.get("required_labels")
    required = set(raw_required) if isinstance(raw_required, list) \
        and all(isinstance(x, str) for x in raw_required) \
        else {"\x00invalid-required-labels"} \
        if raw_required is not None else set()
    nxt = []
    for c in stage:
        ev = c.get("evidence")
        raw_labels = ev.get("equivalence_labels") \
            if isinstance(ev, dict) else None
        labels = set(raw_labels) if isinstance(raw_labels, list) \
            and all(isinstance(x, str) for x in raw_labels) else set()
        if required <= labels:
            nxt.append(c)
        else:
            excluded["not_equivalent"] += 1
    if not nxt:
        return {**base,
                "reason_code": "no_equivalent_official_connection"}
    def _prio(c):
        num = _finite_number(c.get("priority"))
        return 999 if num is None else num
    nxt.sort(key=_prio)
    target = nxt[0]
    return {**base, "reason_code": "switched",
            "would_switch_to": target.get("connection_id"),
            "candidate_snapshot_hash": _snapshot_hash(candidates or [])}


def audit_detail(*, signal, decision, source, agent_id, attempt_seq,
                 coalesced_count=0, observe_mode="would_be",
                 backoff_seconds=None):
    """Closed-field audit detail: no credentials, no body text.
    Includes coalesced_count and exclusion summary (wuse必核).
    Classify-only wiring passes observe_mode="classify_only" with
    exclusion_summary=None: no would-be decision is claimed."""
    if not isinstance(signal, dict):
        signal = {}
    if not isinstance(decision, dict):
        decision = {}
    if not isinstance(source, dict):
        source = {}
    excluded = decision.get("excluded")
    backoff = _finite_number(backoff_seconds)
    def _id(value):
        return value if isinstance(value, str) and value else None
    reason = decision.get("reason_code")
    if reason not in TERMINAL_CODES and reason != \
            "classify_only_no_evidence_registry":
        reason = None
    snap = decision.get("candidate_snapshot_hash")
    return {
        "signal_class": signal.get("signal_class")
        if signal.get("signal_class") in SIGNAL_CLASSES else None,
        "conflict": bool(signal.get("conflict")),
        "from_connection_id": _id(source.get("connection_id")),
        "to_connection_id": _id(decision.get("would_switch_to")),
        "reason_code": reason,
        "agent_id": _id(agent_id),
        "attempt_seq": _safe_int(attempt_seq),
        "table_version": TABLE_VERSION,
        "policy_version": POLICY_VERSION,
        "candidate_snapshot_hash": snap
        if isinstance(snap, str) and re.fullmatch(
            r"[0-9a-f]{64}", snap) else None,
        "coalesced_count": max(0, _safe_int(coalesced_count)),
        "exclusion_summary": {
            k: max(0, _safe_int(excluded.get(k)))
            for k in ("trial", "same_pool", "same_canonical",
                      "evidence_invalid", "not_official",
                      "not_equivalent", "cross_tenant")}
        if isinstance(excluded, dict) else None,
        "observe_mode": observe_mode if observe_mode in (
            "would_be", "classify_only") else "classify_only",
        "backoff_seconds": None if backoff is None else max(
            0, min(int(backoff), RETRY_AFTER_CAP_SECONDS)),
    }


def reverify_before_switch(*, snapshot_hash, source, target, candidates,
                           now):
    """TOCTOU re-check (phase-2 gate, pure): evidence/status must
    still be valid and snapshot unchanged, else evidence_invalid."""
    if not isinstance(candidates, list) \
            or _snapshot_hash(candidates) != snapshot_hash:
        return "evidence_invalid"
    if not isinstance(source, dict) or not isinstance(target, dict):
        return "evidence_invalid"
    # Full ladder recheck: tenant/trial/pool/canonical/official.
    if not isinstance(source.get("tenant_id"), str) \
            or not source.get("tenant_id") \
            or target.get("tenant_id") != source.get("tenant_id") \
            or source.get("is_trial") or target.get("is_trial") \
            or not source.get("official") \
            or not target.get("official") \
            or source.get("connection_id") \
            == target.get("connection_id"):
        return "evidence_invalid"
    src_pool, tgt_pool = (source.get("account_pool_id"),
                          target.get("account_pool_id"))
    if not isinstance(src_pool, str) or not src_pool \
            or not isinstance(tgt_pool, str) or not tgt_pool \
            or src_pool == tgt_pool:
        return "evidence_invalid"
    src_canonical = canonical_provider(source.get("provider_canonical"))
    tgt_canonical = canonical_provider(target.get("provider_canonical"))
    registered = {canonical_provider(row[0])
                  for row in SAME_PROVIDER_EXCEPTION_REGISTRY
                  if isinstance(row, (list, tuple)) and row}
    if src_canonical is None or tgt_canonical is None \
            or (src_canonical == tgt_canonical
                and tgt_canonical not in registered):
        return "evidence_invalid"
    if target.get("connection_id") not in {
            c.get("connection_id") for c in candidates
            if isinstance(c, dict)
            and isinstance(c.get("connection_id"), str)}:
        return "evidence_invalid"
    raw_required = source.get("required_labels")
    required = set(raw_required) if isinstance(raw_required, list) \
        and all(isinstance(x, str) for x in raw_required) \
        else {"\x00invalid-required-labels"} \
        if raw_required is not None else set()
    ev = target.get("evidence")
    raw_labels = ev.get("equivalence_labels") \
        if isinstance(ev, dict) else None
    labels = set(raw_labels) if isinstance(raw_labels, list) \
        and all(isinstance(x, str) for x in raw_labels) else set()
    if not required <= labels:
        return "evidence_invalid"
    for conn in (source, target):
        if conn.get("status") != "Active" \
                or not evidence_valid(
                    conn.get("evidence"),
                    tenant_id=conn.get("tenant_id"),
                    connection_id=conn.get("connection_id"),
                    provider_canonical=conn.get("provider_canonical"),
                    now=now,
                    account_pool_id=conn.get("account_pool_id")):
            return "evidence_invalid"
    return None


def reconcile_orphans(decisions, outcomes, *, now, timeout_seconds=120):
    """Pure orphan scan: decision (agent_id, attempt_seq, ts) with no
    outcome past timeout -> unknown_aborted append list.
    Degraded rows are skipped, never raise."""
    now_num = _finite_number(now)
    timeout = _finite_number(timeout_seconds)
    if now_num is None or timeout is None:
        return []
    def _key(a, seq):
        if not isinstance(a, str) or not a \
                or isinstance(seq, bool) \
                or not isinstance(seq, int):
            return None
        return (a, seq)
    done = set()
    for o in outcomes if isinstance(outcomes, list) else []:
        if isinstance(o, (list, tuple)) and len(o) >= 2:
            key = _key(o[0], o[1])
            if key is not None:
                done.add(key)
    out = []
    for row in decisions if isinstance(decisions, list) else []:
        if not isinstance(row, (list, tuple)) or len(row) < 3:
            continue
        if _key(row[0], row[1]) is None:
            continue
        a, seq, ts = row[0], row[1], _finite_number(row[2])
        if ts is not None and (a, seq) not in done \
                and now_num - ts >= timeout:
            out.append({"agent_id": a, "attempt_seq": seq,
                        "outcome": "unknown_aborted"})
    return out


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
        if not isinstance(decision, dict):
            decision = {}
        if not isinstance(signal, dict):
            signal = {}
        if decision.get("probe_only"):
            self.probe_total += 1
            return None
        sig = signal.get("signal_class")
        reason = decision.get("reason_code")
        key = (sig if sig in SIGNAL_CLASSES else "unknown",
               reason if reason in TERMINAL_CODES else None)
        self.observe_total[key] = self.observe_total.get(key, 0) + 1
        detail = audit_detail(
            signal=signal, decision=decision, source=source,
            agent_id=agent_id, attempt_seq=attempt_seq,
            coalesced_count=coalesced_count)
        if self._record is not None:
            self._record("connector.failover.observe", detail)
        return detail
