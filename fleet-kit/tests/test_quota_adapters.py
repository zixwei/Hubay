"""Quota adapter spec + Manus/DeepSeek/xAI pilots.

Declaration gate (missing piece = not admitted), unified reading
fields, official-shape parsers, failure states, vault-only
credentials, burn-rate EWMA/ETA. Fixtures follow the official
docs read 2026-12-29; real accounts UNKNOWN.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app import quota_adapters as qa
from app.quota_adapters import (AdapterDeclaration, assess_burn,
                                declarations_view, fetch_readings,
                                parse_deepseek, parse_manus, parse_xai,
                                register, validate_declaration)

NOW = datetime(2026, 12, 29, 19, 0, tzinfo=timezone.utc)
FETCHED = NOW.isoformat()
UNIFIED = {"remaining", "unit", "reset_at", "fetched_at",
           "source_grade"}


def test_three_pilots_admitted_and_declared():
    assert set(qa.DECLARATIONS) == {"manus", "deepseek", "xai"}
    for decl in qa.DECLARATIONS.values():
        assert validate_declaration(decl) == []
        assert decl.access == "read_only"
        assert decl.figure_kind == "reported"
        assert decl.source_grade == "official_api"
    view = declarations_view({"hubay-quota-manus"})
    by_service = {d["service"]: d for d in view}
    assert by_service["manus"]["configured"] is True
    assert by_service["xai"]["configured"] is False
    assert by_service["xai"]["credential_kind"] == "management_key"


@pytest.mark.parametrize("field", [
    "service", "credential_source", "credential_kind", "access",
    "egress_domains", "endpoint", "failure_states", "figure_kind",
    "source_grade", "unit", "reset_semantics", "official_docs"])
def test_declaration_gate_missing_piece_not_admitted(field):
    base = dict(qa.MANUS.__dict__)
    base[field] = () if field in ("egress_domains",
                                  "failure_states") else ""
    decl = AdapterDeclaration(**base)
    assert field in validate_declaration(decl)
    with pytest.raises(ValueError):
        register(decl)


def test_declaration_gate_rejects_offlist_values():
    base = dict(qa.MANUS.__dict__)
    for field, bad in (("credential_kind", "cookie"),
                       ("access", "write_only"),
                       ("figure_kind", "guessed"),
                       ("failure_states", ("exploded",)),
                       ("endpoint", "https://evil.example/v2"),
                       ("endpoint", "http://api.manus.ai/v2")):
        decl = AdapterDeclaration(**{**base, field: bad})
        assert field in validate_declaration(decl), (field, bad)


def test_manus_parse_reported_total_and_reset():
    readings = parse_manus({
        "ok": True, "request_id": "r1", "total_credits": 1500,
        "free_credits": 100, "periodic_credits": 900,
        "addon_credits": 500, "event_credits": 0,
        "refresh_credits": 0, "next_refresh_time": "1767225600",
        "refresh_interval": "daily",
        "current_period_end": "1769904000"}, FETCHED)
    (r,) = readings
    assert UNIFIED <= set(r)
    assert r["remaining"] == "1500" and r["unit"] == "credits"
    assert r["status"] == "ok" and r["source_grade"] == "official_api"
    assert r["reset_at"].startswith("2026-01-01")
    assert r["detail"]["periodic_credits"] == "900"


def test_manus_zero_exhausted_and_bad_shapes_unknown():
    (r,) = parse_manus({"ok": True, "total_credits": 0,
                        "next_refresh_time": "0",
                        "current_period_end": "0"}, FETCHED)
    assert r["status"] == "exhausted" and r["remaining"] == "0"
    assert r["reset_at"] is None
    for payload in ({"ok": False, "total_credits": 5},
                    {"ok": True}, {"ok": True, "total_credits": "x"},
                    {"ok": True, "total_credits": True},
                    {"ok": True, "total_credits": 1.5}, None, []):
        (bad,) = parse_manus(payload, FETCHED)
        assert bad["status"] == "unknown"
        assert bad["remaining"] is None  # unknown, never 0
        assert bad["failure_state"] == "malformed_response"


def test_deepseek_parse_per_currency_no_merge():
    readings = parse_deepseek({
        "is_available": True,
        "balance_infos": [
            {"currency": "CNY", "total_balance": "110.00",
             "granted_balance": "10.00", "topped_up_balance": "100.00"},
            {"currency": "USD", "total_balance": "0.00",
             "granted_balance": "0.00", "topped_up_balance": "0.00"},
        ]}, FETCHED)
    assert [(r["unit"], r["remaining"], r["status"]) for r in readings] \
        == [("CNY", "110.00", "ok"), ("USD", "0.00", "exhausted")]
    assert all(r["reset_at"] is None for r in readings)
    (r,) = parse_deepseek({"is_available": False, "balance_infos": [
        {"currency": "USD", "total_balance": "5.00"}]}, FETCHED)
    assert r["status"] == "exhausted"
    for payload in ({}, {"balance_infos": []},
                    {"balance_infos": [{"currency": "EUR",
                                        "total_balance": "1"}]},
                    {"balance_infos": [{"currency": "USD",
                                        "total_balance": "x"}]}):
        (bad,) = parse_deepseek(payload, FETCHED)
        assert bad["status"] == "unknown" and bad["remaining"] is None


def test_xai_parse_sign_convention_no_ledger_rebuild():
    # Official example: PURCHASE -1000, total.val -1000 -> $10.00.
    (r,) = parse_xai({"changes": [{"changeOrigin": "PURCHASE",
                                   "amount": {"val": "-1000"}}],
                      "total": {"val": "-1000"}}, FETCHED)
    assert r["remaining"] == "10.00" and r["unit"] == "USD"
    assert r["status"] == "ok" and r["reset_at"] is None
    # Changes that would sum elsewhere are ignored; total rules.
    (r,) = parse_xai({"changes": [{"amount": {"val": "999999"}}],
                      "total": {"val": "250"}}, FETCHED)
    assert r["remaining"] == "-2.50" and r["status"] == "exhausted"
    for payload in ({}, {"total": {}}, {"total": {"val": "x"}},
                    {"total": {"val": "1.5"}}):
        (bad,) = parse_xai(payload, FETCHED)
        assert bad["status"] == "unknown" and bad["remaining"] is None


def _transport(status, payload, seen):
    def call(url, headers):
        seen.append((url, dict(headers)))
        return status, payload
    return call


def test_fetch_missing_credential_and_team_id_unknown():
    for service in ("manus", "deepseek", "xai"):
        (r,) = fetch_readings(service, None, now=NOW)
        assert r["status"] == "unknown"
        assert r["failure_state"] == "missing_credential"
        assert r["remaining"] is None
    (r,) = fetch_readings("xai", "mgmt-key-only", now=NOW)
    assert r["failure_state"] == "missing_team_id"
    (r,) = fetch_readings(
        "xai", '{"management_key": "k", "team_id": "../evil"}', now=NOW)
    assert r["failure_state"] == "missing_team_id"


def test_fetch_official_endpoints_and_headers_no_echo():
    seen = []
    (r,) = fetch_readings(
        "manus", "manus-secret",
        transport=_transport(200, {"ok": True, "total_credits": 7},
                             seen), now=NOW)
    assert r["remaining"] == "7"
    url, headers = seen[-1]
    assert url == "https://api.manus.ai/v2/usage.availableCredits"
    assert headers["x-manus-api-key"] == "manus-secret"
    assert "manus-secret" not in str(r)

    (r,) = fetch_readings(
        "deepseek", "ds-secret",
        transport=_transport(200, {"is_available": True,
                                   "balance_infos": [
                                       {"currency": "USD",
                                        "total_balance": "3.50"}]},
                             seen), now=NOW)
    url, headers = seen[-1]
    assert url == "https://api.deepseek.com/user/balance"
    assert headers["Authorization"] == "Bearer ds-secret"
    assert "ds-secret" not in str(r)

    (r,) = fetch_readings(
        "xai", '{"management_key": "xai-secret", "team_id": "team-1"}',
        transport=_transport(200, {"total": {"val": "-500"}}, seen),
        now=NOW)
    assert r["remaining"] == "5.00"
    url, headers = seen[-1]
    assert url == ("https://management-api.x.ai/v1/billing/teams/"
                   "team-1/prepaid/balance")
    assert headers["Authorization"] == "Bearer xai-secret"
    assert "xai-secret" not in str(r) and "xai-secret" not in url


@pytest.mark.parametrize("status,failure", [
    (401, "unauthorized"), (403, "unauthorized"),
    (429, "rate_limited"), (500, "provider_error"),
    (302, "provider_error")])
def test_fetch_http_failure_states(status, failure):
    (r,) = fetch_readings("manus", "k",
                          transport=_transport(status, None, []),
                          now=NOW)
    assert r["status"] == "unknown" and r["failure_state"] == failure
    assert r["remaining"] is None


def test_fetch_network_and_malformed():
    def boom(url, headers):
        raise OSError("down")
    (r,) = fetch_readings("deepseek", "k", transport=boom, now=NOW)
    assert r["failure_state"] == "network_error"
    (r,) = fetch_readings("deepseek", "k",
                          transport=_transport(200, None, []), now=NOW)
    assert r["failure_state"] == "malformed_response"


def _samples(*pairs):
    return [{"fetched_at": (NOW - timedelta(hours=h)).isoformat(),
             "remaining": str(v)} for h, v in pairs]


def test_burn_ewma_eta_and_switch_flag():
    # 24h window: 240 -> 120 over 24h in two intervals.
    burn = assess_burn(_samples((24, 240), (12, 180), (0, 120)),
                       remaining="120", now=NOW)
    assert burn["figure_kind"] == "estimated"
    assert burn["burn_rate_24h_per_hour"] == pytest.approx(5.0)
    assert burn["eta_hours"] == pytest.approx(24.0)
    assert burn["recommend_switch"] is True  # ETA <= 24h
    # 1h window sees only the last hour: 10/hour.
    burn = assess_burn(_samples((2, 100), (1, 95), (0, 85)),
                       remaining="850", now=NOW)
    assert burn["burn_rate_1h_per_hour"] == pytest.approx(7.5)
    assert burn["recommend_switch"] is False


def test_burn_topup_interval_excluded_and_insufficient_unknown():
    burn = assess_burn(_samples((3, 50), (2, 500), (1, 490), (0, 480)),
                       remaining="480", now=NOW)
    assert burn["burn_rate_24h_per_hour"] == pytest.approx(10.0)
    burn = assess_burn([], remaining="100", now=NOW)
    assert burn["burn_rate_1h_per_hour"] is None
    assert burn["burn_rate_24h_per_hour"] is None
    assert burn["eta_hours"] is None and burn["eta_at"] is None
    assert burn["recommend_switch"] is False
    burn = assess_burn([], remaining="0", now=NOW)
    assert burn["recommend_switch"] is True


def test_vault_names_are_hub_only():
    from app import secret_vault
    for decl in qa.DECLARATIONS.values():
        assert decl.credential_source in secret_vault.HUB_ONLY_SECRETS


def test_endpoints_no_credential_unknown_never_zero(tmp_path,
                                                     monkeypatch):
    import json
    import os
    import sys

    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from fastapi.testclient import TestClient

    from app import config, storage
    from app.identity.keyhash import hash_key_map
    from app.main import app

    db_path = tmp_path / "adapters.db"
    monkeypatch.setenv("AI_FLEET_DB", f"sqlite:///{db_path}")
    monkeypatch.setenv("AI_FLEET_TENANT_API_KEYS", json.dumps(
        hash_key_map({"key-a": "tenant-a"})))
    monkeypatch.setattr(config, "DATABASE_PATH", str(db_path))
    storage.init_db()
    client = TestClient(app)
    admin = {"X-API-Key": "key-a"}

    r = client.get("/dispatch/quota/adapters", headers=admin)
    assert r.status_code == 200, r.text
    adapters = {a["service"]: a for a in r.json()["adapters"]}
    assert set(adapters) == {"manus", "deepseek", "xai"}
    assert all(a["configured"] is False for a in adapters.values())

    r = client.post("/dispatch/quota/adapters/refresh", json={},
                    headers=admin)
    assert r.status_code == 200, r.text
    body = r.json()
    assert {x["service"] for x in body["readings"]} == {
        "manus", "deepseek", "xai"}
    for reading in body["readings"]:
        assert reading["status"] == "unknown"
        assert reading["remaining"] is None
        assert reading["failure_state"] == "missing_credential"
    assert set(body["burn"]) == {"manus", "deepseek", "xai"}
