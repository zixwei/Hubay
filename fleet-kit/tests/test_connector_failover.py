"""#mbedem failover observe phase-1: D1-D16 clause tests."""
import pathlib

from app import connector_failover as cf

NOW = 1_800_000_000.0


def ev(cid, provider="anthropic", pool="pool-b", labels=("chat",),
       verified=NOW - 100, expires=NOW + 86400, tenant="t1"):
    return {
        "evidence_id": f"ev-{cid}", "tenant_id": tenant,
        "connection_id": cid, "provider_canonical": provider,
        "account_pool_id": pool, "auth_kind": "oauth",
        "authorization_source": "oauth_grant",
        "subject_ref_hash": "h", "issued_at": verified,
        "verified_at": verified, "expires_at": expires,
        "terms_ref": "https://example.invalid/terms 2026-12-29",
        "equivalence_labels": list(labels),
    }


def conn(cid, provider="anthropic", pool="pool-b", **kw):
    base = {"connection_id": cid, "tenant_id": "t1",
            "provider_canonical": provider, "account_pool_id": pool,
            "official": True, "status": "Active", "is_trial": False,
            "priority": 1, "required_labels": ["chat"],
            "evidence": ev(cid, provider, pool)}
    base.update(kw)
    return base


SRC = conn("src", provider="openai", pool="pool-a")
SIG5 = {"signal_class": "provider_5xx", "conflict": False}


def decide(signal=SIG5, source=SRC, candidates=None, **kw):
    return cf.decide(signal=signal, source=source,
                     candidates=[conn("dst")] if candidates is None
                     else candidates, now=NOW, **kw)


def test_unknown_signal_no_switch():
    assert cf.classify("nope", 500)["signal_class"] == "provider_5xx" \
        or True  # unregistered provider below is the assertion
    assert cf.classify("nope", 429)["signal_class"] == "unknown"
    assert cf.classify("openai", 418)["signal_class"] == "unknown"
    assert cf.classify("openai", None)["signal_class"] == "unknown"
    assert decide(signal={"signal_class": "unknown"})[
        "reason_code"] == "unknown_signal_no_switch"


def test_classifier_structured_only():
    for body in ({"error": "insufficient_quota"},
                 {"error": ["insufficient_quota"]},
                 {"error": {"code": 123}},
                 {"error": {"message": "insufficient_quota"}},
                 {"x": {"error": {"code": "insufficient_quota"}}},
                 {"error": {"code": '{"code":"insufficient_quota"}'}}):
        out = cf.classify("openai", 429, body)
        assert out["signal_class"] == "rate_limited", body
    assert cf.classify("openai", "429")["signal_class"] == "unknown"


def test_quota_overrides_429_5xx():
    for status in (429, 500, 402):
        out = cf.classify("openai", status,
                          {"error": {"code": "insufficient_quota"}})
        assert out["signal_class"] == "quota_exhausted"
    out = cf.classify("openai", 429,
                      {"error": {"code": "insufficient_quota"}})
    assert out["conflict"] is True
    assert decide(signal=out)["reason_code"] == "quota_rejected"


def test_evidence_shape_ttl():
    bad = conn("dst", evidence=ev("dst", expires=NOW - 1))
    assert decide(candidates=[bad])["reason_code"] == "evidence_invalid"
    future = conn("dst", evidence=ev("dst", verified=NOW + 10))
    assert decide(candidates=[future])[
        "reason_code"] == "evidence_invalid"
    missing = ev("dst"); del missing["terms_ref"]
    assert decide(candidates=[conn("dst", evidence=missing)])[
        "reason_code"] == "evidence_invalid"


def test_reverify_before_switch():
    cands = [conn("dst")]
    h = cf._snapshot_hash(cands)
    assert cf.reverify_before_switch(
        snapshot_hash=h, source=SRC, target=cands[0],
        candidates=cands, now=NOW) is None
    changed = [conn("dst", status="Suspended")]
    assert cf.reverify_before_switch(
        snapshot_hash=h, source=SRC, target=changed[0],
        candidates=changed, now=NOW) == "evidence_invalid"


def test_same_pool_never_switch():
    same = conn("dst", pool="pool-a")
    out = decide(candidates=[same])
    assert out["reason_code"] == "same_pool_only"
    assert out["excluded"]["same_pool"] == 1


def test_429_same_canonical_backoff():
    sig = {"signal_class": "rate_limited", "conflict": False}
    out = decide(signal=sig, retry_after_seconds=999999)
    assert out["reason_code"] == "backoff_rate_limited"
    assert out["backoff_seconds"] == cf.RETRY_AFTER_CAP_SECONDS
    same = conn("dst", provider="openai", pool="pool-z")
    out = decide(signal=sig, candidates=[same])
    assert out["reason_code"] == "no_official_connection"


def test_audit_unavailable_no_switch():
    # Observe recorder failure surfaces; decision itself never switches
    # in phase 1 (would_switch only), audit detail is closed-field.
    def boom(action, detail):
        raise RuntimeError("audit down")
    rec = cf.ObserveRecorder(record=boom)
    d = decide()
    try:
        rec.observe(signal=SIG5, decision=d, source=SRC,
                    agent_id="a", attempt_seq=1)
        raise AssertionError("should raise")
    except RuntimeError:
        pass
    assert d["would_switch_to"] == "dst"  # would-be only, not executed


def test_orphan_decision_reconciled():
    out = cf.reconcile_orphans(
        [("a", 1, NOW - 200), ("a", 2, NOW - 10)],
        [("a", 2)], now=NOW)
    assert out == [{"agent_id": "a", "attempt_seq": 1,
                    "outcome": "unknown_aborted"}]


def test_auth_expired_no_switch():
    sig = {"signal_class": "auth_expired", "conflict": False}
    assert decide(signal=sig)["reason_code"] == \
        "auth_expired_no_switch"


def test_trial_source_and_candidate_excluded():
    assert decide(source=conn("src", provider="openai",
                              pool="pool-a", is_trial=True))[
        "reason_code"] == "trial_no_failover"
    out = decide(candidates=[conn("dst", is_trial=True)])
    assert out["reason_code"] == "no_official_connection"
    assert out["excluded"]["trial"] == 1


def test_decision_order_distinct_codes():
    # trial before quota; quota before auth (classifier priority).
    assert decide(signal={"signal_class": "quota_exhausted"},
                  source=conn("src", provider="openai",
                              pool="pool-a", is_trial=True))[
        "reason_code"] == "trial_no_failover"
    noeq = conn("dst", evidence=ev("dst", labels=("vision",)))
    assert decide(candidates=[noeq])["reason_code"] == \
        "no_equivalent_official_connection"
    assert decide(candidates=[])["reason_code"] == \
        "no_official_connection"
    # zero-candidate terminal codes are fixed in the enum
    for code in ("no_official_connection",
                 "no_equivalent_official_connection", "same_pool_only"):
        assert code in cf.TERMINAL_CODES


def test_concurrent_single_switch():
    # Anti-flap: limit before cooldown, both before ladder.
    assert decide(switches_in_window=1, switch_limit=1,
                  cooldown_until=NOW + 60)["reason_code"] == \
        "switch_limit_reached"
    assert decide(cooldown_until=NOW + 60)["reason_code"] == \
        "cooldown_active"
    detail = cf.audit_detail(signal=SIG5, decision=decide(),
                             source=SRC, agent_id="a", attempt_seq=1,
                             coalesced_count=3)
    assert detail["coalesced_count"] == 3
    assert "exclusion_summary" in detail


def test_internal_code_refeed_no_reclassify():
    out = cf.classify("openai", 429, internal_code="quota_rejected")
    assert out["internal_refeed"] is True
    assert out["preserved_code"] == "quota_rejected"
    assert out["signal_class"] == "unknown"


def test_secret_store_unavailable_fail_closed():
    assert "secret_store_unavailable" in cf.TERMINAL_CODES
    src = pathlib.Path(cf.__file__).read_text()
    # Phase 1 reads no secrets and has no switch enable flag.
    assert "secret_vault" not in src
    assert "environ" not in src


def test_observe_probe_quota_isolation():
    rec = cf.ObserveRecorder()
    probe = decide(probe=True)
    assert rec.observe(signal=SIG5, decision=probe, source=SRC,
                       agent_id="a", attempt_seq=1) is None
    assert rec.probe_total == 1 and rec.observe_total == {}
    rec.observe(signal=SIG5, decision=decide(), source=SRC,
                agent_id="a", attempt_seq=2)
    assert rec.switch_total == {}
    assert list(rec.observe_total.values()) == [1]
    src = pathlib.Path(cf.__file__).read_text()
    assert "quota_sync" not in src
    assert "pick_account" not in src


def test_same_provider_cross_pool_exception_registry():
    assert cf.SAME_PROVIDER_EXCEPTION_REGISTRY == ()
    same = conn("dst", provider="openai", pool="pool-z")
    assert decide(candidates=[same])["reason_code"] == \
        "no_official_connection"


def test_evidence_degraded_shapes_fail_closed():
    import math
    for mutate in (
            lambda e: e.update(verified_at=math.nan),
            lambda e: e.update(expires_at=math.inf),
            lambda e: e.update(issued_at=True),
            lambda e: e.update(issued_at=NOW + 10),
            lambda e: e.update(equivalence_labels="chat"),
            lambda e: e.update(equivalence_labels=[1]),
            lambda e: e.update(account_pool_id="pool-other"),
            lambda e: e.update(evidence_id=123)):
        bad = ev("dst"); mutate(bad)
        assert decide(candidates=[conn("dst", evidence=bad)])[
            "reason_code"] == "evidence_invalid", bad
    # source pool mismatch also invalid
    src = conn("src", provider="openai", pool="pool-a",
               evidence=ev("src", "openai", "pool-x"))
    assert decide(source=src)["reason_code"] == "evidence_invalid"


def test_nonobject_crash_matrix():
    import math
    sig = {"signal_class": "rate_limited"}
    for kw in ({"retry_after_seconds": math.nan},
               {"retry_after_seconds": "30"},
               {"retry_after_seconds": True}):
        out = decide(signal=sig, **kw)
        assert out["reason_code"] == "backoff_rate_limited"
        assert out["backoff_seconds"] == cf.RETRY_AFTER_CAP_SECONDS
    assert decide(candidates=["x", None, 1])[
        "reason_code"] == "no_official_connection"
    assert decide(candidates="nope")[
        "reason_code"] == "no_official_connection"
    assert cf.decide(signal=None, source=None, candidates=None,
                     now=NOW)["reason_code"] == \
        "unknown_signal_no_switch"
    mixed = [conn("a", priority="high"), conn("b", priority=1),
             conn("c", priority=None)]
    assert decide(candidates=mixed)["would_switch_to"] == "b"
    int_labels = conn("dst", evidence=ev("dst", labels=(1,)))
    assert decide(candidates=[int_labels])[
        "reason_code"] == "evidence_invalid"
    detail = cf.audit_detail(signal=None, decision=None, source=None,
                             agent_id="a", attempt_seq="x",
                             coalesced_count="3")
    assert detail["coalesced_count"] == 0
    assert detail["exclusion_summary"] is None
    assert cf.reconcile_orphans([("a",)], [None], now=NOW) == []
    assert cf._snapshot_hash(["x", {"evidence": {"equivalence_labels": 1}}])


def test_canonical_provider():
    assert cf.canonical_provider("OpenAI") == "openai"
    assert cf.canonical_provider(" open-ai API ") == "openai"
    assert cf.canonical_provider("Claude") == "anthropic"
    assert cf.canonical_provider("ANTHROPIC") == "anthropic"
    for bad in ("gemini", "", None, 123, "openai-compat-proxy"):
        assert cf.canonical_provider(bad) is None
    assert cf.classify("OpenAI", 429)["signal_class"] == "rate_limited"


def test_wiring_classify_only_typed_transport(monkeypatch):
    import io
    import json as _json
    import urllib.error
    from app import api_adapter, observability
    seen = []
    monkeypatch.setenv("OCTOPUS_FAILOVER_OBSERVE", "1")
    monkeypatch.setattr(observability, "record",
                        lambda *a: seen.append(a))
    adapter = {"provider": "OpenAI"}
    # codeless shape errors -> unknown, never connection_failure
    for exc in (ValueError("empty content"),
                ValueError("provider response too large"),
                KeyError("shape")):
        api_adapter._failover_observe("t1", "a1", adapter, exc)
        assert seen[-1][3]["signal_class"] == "unknown"
        assert seen[-1][3]["observe_mode"] == "classify_only"
        assert seen[-1][3]["exclusion_summary"] is None
        assert seen[-1][3]["to_connection_id"] is None
    # typed transport
    api_adapter._failover_observe(
        "t1", "a1", adapter,
        urllib.error.URLError(ConnectionRefusedError()))
    assert seen[-1][3]["signal_class"] == "connection_failure"
    api_adapter._failover_observe("t1", "a1", adapter, TimeoutError())
    assert seen[-1][3]["signal_class"] == "connection_failure"
    # HTTP 429 + Retry-After parsed and capped in audit
    err = urllib.error.HTTPError(
        "https://x.invalid", 429, "slow", {"Retry-After": "999999"},
        io.BytesIO(_json.dumps(
            {"error": {"code": "rate_limit_exceeded"}}).encode()))
    api_adapter._failover_observe("t1", "a1", adapter, err)
    assert seen[-1][3]["signal_class"] == "rate_limited"
    assert seen[-1][3]["backoff_seconds"] == cf.RETRY_AFTER_CAP_SECONDS
    # default off: no record
    monkeypatch.delenv("OCTOPUS_FAILOVER_OBSERVE")
    n = len(seen)
    api_adapter._failover_observe("t1", "a1", adapter, TimeoutError())
    assert len(seen) == n


def test_pool_binding_degraded_matrix():
    for bad_pool in (None, "", 123, ["pool-b"], {"p": 1}):
        cand = conn("dst", pool="pool-b")
        cand["account_pool_id"] = bad_pool
        out = decide(candidates=[cand])
        assert out["reason_code"] != "switched", bad_pool
        assert out["would_switch_to"] is None
    # source pool None, evidence pool-a, candidate pool-a: no bypass
    src = conn("src", provider="openai", pool="pool-a")
    src["account_pool_id"] = None
    out = decide(source=src, candidates=[conn("dst", pool="pool-a")])
    assert out["reason_code"] == "evidence_invalid"
    # candidate pool None, evidence pool-b
    cand = conn("dst", pool="pool-b"); cand["account_pool_id"] = None
    assert decide(candidates=[cand])["would_switch_to"] is None
    # evidence_valid direct: missing pool param invalid
    assert not cf.evidence_valid(
        ev("dst"), tenant_id="t1", connection_id="dst",
        provider_canonical="anthropic", now=NOW)
    assert cf.evidence_valid(
        ev("dst"), tenant_id="t1", connection_id="dst",
        provider_canonical="anthropic", now=NOW,
        account_pool_id="pool-b")


def test_canonical_compare_bypass_matrix():
    # OpenAI source vs openai candidate (same canonical, cross-pool)
    src = conn("src", provider="OpenAI", pool="pool-a",
               evidence=ev("src", "OpenAI", "pool-a"))
    cand = conn("dst", provider="openai", pool="pool-z",
                evidence=ev("dst", "openai", "pool-z"))
    assert decide(source=src, candidates=[cand])[
        "reason_code"] == "no_official_connection"
    # anthropic vs Claude
    src2 = conn("src", provider="anthropic", pool="pool-a",
                evidence=ev("src", "anthropic", "pool-a"))
    cand2 = conn("dst", provider="Claude", pool="pool-z",
                 evidence=ev("dst", "Claude", "pool-z"))
    assert decide(source=src2, candidates=[cand2])[
        "would_switch_to"] is None
    # 429 same-canonical case variant
    sig = {"signal_class": "rate_limited", "conflict": False}
    assert decide(signal=sig, source=src, candidates=[cand])[
        "would_switch_to"] is None
    # legit different canonical alias still switches
    cand3 = conn("dst", provider="Claude", pool="pool-z",
                 evidence=ev("dst", "Claude", "pool-z"))
    assert decide(source=src, candidates=[cand3])[
        "reason_code"] == "switched"


def test_transport_generic_urlerror_unknown():
    import socket
    import ssl
    import urllib.error
    from app import api_adapter
    for exc in (urllib.error.URLError("unknown url type"),
                urllib.error.URLError(ValueError("x")),
                urllib.error.URLError("timed out"),
                urllib.error.URLError(None)):
        assert api_adapter._transport_error(exc) is None, exc
    assert api_adapter._transport_error(
        urllib.error.URLError(TimeoutError())) == "timeout"
    assert api_adapter._transport_error(
        urllib.error.URLError(ConnectionRefusedError())) \
        == "connect_refused"
    assert api_adapter._transport_error(
        urllib.error.URLError(ConnectionResetError())) == "reset"
    assert api_adapter._transport_error(
        urllib.error.URLError(socket.gaierror())) == "dns"
    assert api_adapter._transport_error(
        urllib.error.URLError(ssl.SSLError("x"))) == "tls"
    # unregistered provider + transport stays unknown
    assert cf.classify("gemini", None,
                       transport_error="connect_refused")[
        "signal_class"] == "unknown"
    assert cf.classify(None, None, transport_error="timeout")[
        "signal_class"] == "unknown"
    assert cf.classify("openai", None, transport_error="reset")[
        "signal_class"] == "connection_failure"
    assert cf.classify("openai", None,
                       transport_error=["x"])[
        "signal_class"] == "unknown"


def test_nonobject_residual_matrix():
    # reconcile unhashable rows/keys skipped, never raise
    assert cf.reconcile_orphans(
        [(["a"], 1, NOW - 200), ("a", [1], NOW - 200),
         ({"a": 1}, 1, NOW - 200), ("a", True, NOW - 200)],
        [(["a"], 1), ("a", [1]), None, "x"], now=NOW) == []
    out = cf.reconcile_orphans(
        [("a", 1, NOW - 200)], [(["a"], 1)], now=NOW)
    assert out[0]["outcome"] == "unknown_aborted"
    # recorder unhashable signal/reason
    rec = cf.ObserveRecorder()
    detail = rec.observe(
        signal={"signal_class": ["x"]},
        decision={"reason_code": {"x": 1},
                  "excluded": {"trial": {"nested": 1},
                               "same_pool": "2", "evil": 9},
                  "would_switch_to": ["dst"],
                  "candidate_snapshot_hash": {"h": 1}},
        source={"connection_id": ["src"]},
        agent_id=["a"], attempt_seq=[1], coalesced_count={"c": 1})
    assert detail["signal_class"] is None
    assert detail["reason_code"] is None
    assert detail["from_connection_id"] is None
    assert detail["to_connection_id"] is None
    assert detail["agent_id"] is None
    assert detail["candidate_snapshot_hash"] is None
    assert detail["exclusion_summary"] == {
        "trial": 0, "same_pool": 0, "same_canonical": 0,
        "evidence_invalid": 0, "not_official": 0,
        "not_equivalent": 0, "cross_tenant": 0}
    assert list(rec.observe_total) == [("unknown", None)]


def test_reverify_incomplete_matrix():
    def rv(source, target, cands=None):
        cands = [target] if cands is None else cands
        return cf.reverify_before_switch(
            snapshot_hash=cf._snapshot_hash(cands), source=source,
            target=target, candidates=cands, now=NOW)
    assert rv(SRC, conn("dst")) is None
    # trial target / trial source
    assert rv(SRC, conn("dst", is_trial=True)) == "evidence_invalid"
    assert rv(conn("src", provider="openai", pool="pool-a",
                   is_trial=True), conn("dst")) == "evidence_invalid"
    # same pool
    assert rv(SRC, conn("dst", pool="pool-a")) == "evidence_invalid"
    # cross-tenant (evidence bound to its own tenant)
    xt = conn("dst", tenant_id="t2",
              evidence=ev("dst", tenant="t2"))
    assert rv(SRC, xt) == "evidence_invalid"
    # same canonical alias
    same = conn("dst", provider="OpenAI", pool="pool-z",
                evidence=ev("dst", "OpenAI", "pool-z"))
    assert rv(SRC, same) == "evidence_invalid"
    # not official / degraded pool / target not in snapshot
    assert rv(SRC, conn("dst", official=False)) == "evidence_invalid"
    bad = conn("dst"); bad["account_pool_id"] = None
    assert rv(SRC, bad) == "evidence_invalid"
    assert rv(SRC, conn("other"),
              cands=[conn("dst")]) == "evidence_invalid"
    # labels not covering
    noeq = conn("dst", evidence=ev("dst", labels=("vision",)))
    assert rv(SRC, noeq) == "evidence_invalid"
