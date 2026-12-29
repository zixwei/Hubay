"""Quota adapter spec + three official-API pilots (Manus/DeepSeek/xAI).

Spec: docs/quota-adapter-spec.md. Borrowed from Pulse
(qunqin24/Pulse ProviderProfile + reported-figures, read 2026-12-29):
one declarative profile per service, closed credential kinds,
access described before enable, only provider-reported figures,
estimates labelled, insufficient input renders unknown (never 0).

Declaration gate (wuse): a service is not admitted without ALL of
credential source, read/write access, egress domains, failure
states, and reported-vs-estimated figure kind. validate_declaration
names every missing piece; register() refuses incomplete profiles.

Hard rules: official read-only endpoints only; credentials come
from the Hub vault (HUB_ONLY_SECRETS, read via secret_vault.
get_for_hub at call time) and are never returned, logged, or put
in a URL; no cookie/session scraping; no quota ledger is rebuilt
(xAI balance changes are ignored, only the reported total counts);
a missing credential / team_id is UNKNOWN, never a fabricated 0.

Pilots (official docs read 2026-12-29, real accounts UNKNOWN):
- Manus GET https://api.manus.ai/v2/usage.availableCredits
  (x-manus-api-key; total_credits is the authoritative balance,
  next_refresh_time/current_period_end are Unix-second strings).
  https://open.manus.im/docs/v2/usage.availableCredits
- DeepSeek GET https://api.deepseek.com/user/balance
  (Bearer API key; balance_infos[] per currency, amounts are
  strings, is_available flags sufficiency; prepaid, no reset).
  https://api-docs.deepseek.com/api/get-user-balance/
- xAI GET https://management-api.x.ai/v1/billing/teams/{team_id}/
  prepaid/balance (management key Bearer, separate from the
  inference key; total.val is USD cents with the ledger sign
  convention PURCHASE negative / SPEND positive, so remaining
  USD = -total.val/100; documented example purchase -1000 ->
  total -1000 -> $10.00 remaining).
  https://docs.grok.com/developers/rest-api-reference/management/billing
"""
from __future__ import annotations

import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from app import outbound

# Closed vocabularies: a profile cannot invent its own kinds.
CREDENTIAL_KINDS = ("api_key", "management_key", "oauth_token")
ACCESS_KINDS = ("read_only", "read_write")
FIGURE_KINDS = ("reported", "estimated")
SOURCE_GRADES = ("official_api", "official_dashboard_export",
                 "authorized_connector", "manual_verified",
                 "estimated", "unknown")
FAILURE_STATES = ("missing_credential", "missing_team_id",
                  "unauthorized", "rate_limited", "provider_error",
                  "network_error", "malformed_response", "unknown")
READING_STATUSES = ("ok", "exhausted", "unknown")

_TEAM_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_MAX_AMOUNT = Decimal(10) ** 15


@dataclass(frozen=True)
class AdapterDeclaration:
    """One service, one declaration. Every field is the gate."""
    service: str = ""
    credential_source: str = ""      # Hub vault secret name
    credential_kind: str = ""        # CREDENTIAL_KINDS
    access: str = ""                 # ACCESS_KINDS
    egress_domains: tuple = ()       # exact hosts, https only
    endpoint: str = ""               # https URL template
    failure_states: tuple = ()       # subset of FAILURE_STATES
    figure_kind: str = ""            # FIGURE_KINDS
    source_grade: str = ""           # SOURCE_GRADES
    unit: str = ""                   # remaining unit ("credits"/"USD"/per-currency)
    reset_semantics: str = ""        # what reset_at means, or "none"
    official_docs: str = ""


def validate_declaration(decl) -> list:
    """Missing/invalid gate pieces, named. Empty list = admitted."""
    if not isinstance(decl, AdapterDeclaration):
        return ["declaration"]
    missing = []
    if not decl.service or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}",
                                            decl.service):
        missing.append("service")
    if not decl.credential_source:
        missing.append("credential_source")
    if decl.credential_kind not in CREDENTIAL_KINDS:
        missing.append("credential_kind")
    if decl.access not in ACCESS_KINDS:
        missing.append("access")
    if (not decl.egress_domains
            or any(not isinstance(d, str) or not d
                   or "/" in d or ":" in d or d != d.lower()
                   for d in decl.egress_domains)):
        missing.append("egress_domains")
    host = urllib.parse.urlsplit(decl.endpoint).hostname or ""
    if (not decl.endpoint.startswith("https://")
            or host not in decl.egress_domains):
        missing.append("endpoint")
    if (not decl.failure_states
            or any(s not in FAILURE_STATES for s in decl.failure_states)):
        missing.append("failure_states")
    if decl.figure_kind not in FIGURE_KINDS:
        missing.append("figure_kind")
    if decl.source_grade not in SOURCE_GRADES:
        missing.append("source_grade")
    if not decl.unit:
        missing.append("unit")
    if not decl.reset_semantics:
        missing.append("reset_semantics")
    if not decl.official_docs.startswith("https://"):
        missing.append("official_docs")
    return missing


_REGISTRY = {}


def register(decl):
    missing = validate_declaration(decl)
    if missing:
        raise ValueError(
            f"adapter {decl.service or '?'} not admitted, "
            f"missing: {','.join(missing)}")
    _REGISTRY[decl.service] = decl
    return decl


MANUS = register(AdapterDeclaration(
    service="manus",
    credential_source="hubay-quota-manus",
    credential_kind="api_key",
    access="read_only",
    egress_domains=("api.manus.ai",),
    endpoint="https://api.manus.ai/v2/usage.availableCredits",
    failure_states=FAILURE_STATES,
    figure_kind="reported",
    source_grade="official_api",
    unit="credits",
    reset_semantics="next_refresh_time else current_period_end",
    official_docs="https://open.manus.im/docs/v2/usage.availableCredits",
))
DEEPSEEK = register(AdapterDeclaration(
    service="deepseek",
    credential_source="hubay-quota-deepseek",
    credential_kind="api_key",
    access="read_only",
    egress_domains=("api.deepseek.com",),
    endpoint="https://api.deepseek.com/user/balance",
    failure_states=FAILURE_STATES,
    figure_kind="reported",
    source_grade="official_api",
    unit="per-currency",
    reset_semantics="none (prepaid balance, no reset)",
    official_docs="https://api-docs.deepseek.com/api/get-user-balance/",
))
XAI = register(AdapterDeclaration(
    service="xai",
    credential_source="hubay-quota-xai",
    credential_kind="management_key",
    access="read_only",
    egress_domains=("management-api.x.ai",),
    endpoint=("https://management-api.x.ai/v1/billing/teams/"
              "{team_id}/prepaid/balance"),
    failure_states=FAILURE_STATES,
    figure_kind="reported",
    source_grade="official_api",
    unit="USD",
    reset_semantics="none (prepaid credits, no reset)",
    official_docs=("https://docs.grok.com/developers/"
                   "rest-api-reference/management/billing"),
))

DECLARATIONS = dict(_REGISTRY)


def declarations_view(configured=None):
    """Public declaration list. configured: set of vault secret
    names present for the tenant (names only, never values)."""
    configured = configured or set()
    return [{
        "service": d.service,
        "credential_source": d.credential_source,
        "credential_kind": d.credential_kind,
        "access": d.access,
        "egress_domains": list(d.egress_domains),
        "endpoint": d.endpoint,
        "failure_states": list(d.failure_states),
        "figure_kind": d.figure_kind,
        "source_grade": d.source_grade,
        "unit": d.unit,
        "reset_semantics": d.reset_semantics,
        "official_docs": d.official_docs,
        "configured": d.credential_source in configured,
    } for d in DECLARATIONS.values()]


# ---- normalized reading -------------------------------------------
# Unified fields (muse spec): remaining / unit / reset_at /
# fetched_at / source_grade on every reading, plus service,
# status, figure_kind, failure_state. remaining is a decimal
# string (exact, no float rounding) or None when unknown --
# unknown is never rendered as 0.

def _reading(decl, *, fetched_at, remaining=None, unit=None,
             reset_at=None, status="unknown", failure_state=None,
             detail=None):
    return {
        "service": decl.service,
        "remaining": (format(remaining, "f")
                      if isinstance(remaining, Decimal) else remaining),
        "unit": unit if unit is not None else decl.unit,
        "reset_at": reset_at,
        "fetched_at": fetched_at,
        "source_grade": (decl.source_grade if status != "unknown"
                         else "unknown"),
        "figure_kind": decl.figure_kind,
        "status": status,
        "failure_state": failure_state,
        "detail": detail or {},
    }


def _unknown(decl, fetched_at, failure_state):
    return [_reading(decl, fetched_at=fetched_at,
                     failure_state=failure_state)]


def _amount(value):
    """Decimal from int/str/float, finite and bounded, else None.
    Booleans are not amounts."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, AttributeError):
        return None
    if not amount.is_finite() or abs(amount) > _MAX_AMOUNT:
        return None
    return amount


def _unix_seconds_iso(value):
    """Manus Unix-second string -> ISO, '0'/bad -> None."""
    amount = _amount(value)
    if amount is None or amount <= 0:
        return None
    try:
        return datetime.fromtimestamp(
            float(amount), tz=timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def parse_manus(payload, fetched_at):
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        return _unknown(MANUS, fetched_at, "malformed_response")
    total = _amount(payload.get("total_credits"))
    if total is None or total != total.to_integral_value():
        return _unknown(MANUS, fetched_at, "malformed_response")
    reset_at = (_unix_seconds_iso(payload.get("next_refresh_time"))
                or _unix_seconds_iso(payload.get("current_period_end")))
    detail = {}
    for key in ("free_credits", "periodic_credits", "addon_credits",
                "event_credits", "refresh_credits"):
        part = _amount(payload.get(key))
        if part is not None:
            detail[key] = format(part, "f")
    if isinstance(payload.get("refresh_interval"), str) \
            and payload["refresh_interval"] in ("daily", "weekly"):
        detail["refresh_interval"] = payload["refresh_interval"]
    return [_reading(
        MANUS, fetched_at=fetched_at, remaining=total, unit="credits",
        reset_at=reset_at,
        status="exhausted" if total <= 0 else "ok", detail=detail)]


def parse_deepseek(payload, fetched_at):
    if not isinstance(payload, dict) \
            or not isinstance(payload.get("balance_infos"), list) \
            or not payload["balance_infos"]:
        return _unknown(DEEPSEEK, fetched_at, "malformed_response")
    readings = []
    for info in payload["balance_infos"][:8]:
        if not isinstance(info, dict):
            continue
        currency = info.get("currency")
        total = _amount(info.get("total_balance"))
        if currency not in ("CNY", "USD") or total is None:
            continue
        detail = {}
        for key in ("granted_balance", "topped_up_balance"):
            part = _amount(info.get(key))
            if part is not None:
                detail[key] = format(part, "f")
        available = payload.get("is_available")
        if isinstance(available, bool):
            detail["is_available"] = available
        exhausted = total <= 0 or available is False
        readings.append(_reading(
            DEEPSEEK, fetched_at=fetched_at, remaining=total,
            unit=currency, reset_at=None,
            status="exhausted" if exhausted else "ok", detail=detail))
    return readings or _unknown(DEEPSEEK, fetched_at,
                                "malformed_response")


def parse_xai(payload, fetched_at):
    # Only the reported total counts; changes[] is a ledger and is
    # deliberately not summed/rebuilt.
    total = None
    if isinstance(payload, dict) and isinstance(payload.get("total"), dict):
        total = _amount(payload["total"].get("val"))
    if total is None or total != total.to_integral_value():
        return _unknown(XAI, fetched_at, "malformed_response")
    remaining = (-total / Decimal(100)).quantize(Decimal("0.01"))
    return [_reading(
        XAI, fetched_at=fetched_at, remaining=remaining, unit="USD",
        reset_at=None,
        status="exhausted" if remaining <= 0 else "ok",
        detail={"prepaid_total_cents_reported": format(total, "f")})]


_PARSERS = {"manus": parse_manus, "deepseek": parse_deepseek,
            "xai": parse_xai}


def _credential_parts(service, raw):
    """Vault value -> (key, team_id). Plain string key, or JSON
    object {api_key|management_key|key, team_id}. Never echoes."""
    if not isinstance(raw, str) or not raw.strip():
        return None, None
    text = raw.strip()
    if text.startswith("{"):
        try:
            data = json.loads(text)
        except ValueError:
            return None, None
        if not isinstance(data, dict):
            return None, None
        key = (data.get("management_key") or data.get("api_key")
               or data.get("key"))
        team_id = data.get("team_id")
        return (key.strip() if isinstance(key, str) and key.strip()
                else None,
                team_id.strip() if isinstance(team_id, str)
                and team_id.strip() else None)
    return text, None


def _request_for(decl, key, team_id):
    """(url, headers) or (None, failure_state)."""
    if decl.service == "xai":
        if not team_id or not _TEAM_ID_RE.fullmatch(team_id):
            return None, "missing_team_id"
        url = decl.endpoint.format(
            team_id=urllib.parse.quote(team_id, safe=""))
        headers = {"Authorization": f"Bearer {key}"}
    elif decl.service == "manus":
        url = decl.endpoint
        headers = {"x-manus-api-key": key}
    else:  # deepseek
        url = decl.endpoint
        headers = {"Authorization": f"Bearer {key}"}
    host = urllib.parse.urlsplit(url).hostname or ""
    if host not in decl.egress_domains:
        return None, "unknown"
    headers["Accept"] = "application/json"
    return (url, headers), None


def _default_transport(url, headers, timeout=15):
    """GET only, no redirects (credential never rides to a second
    origin), egress revalidated at call time. Returns
    (status, payload_dict_or_None)."""
    outbound.check_outbound_url(url, purpose="quota-adapter")
    request = urllib.request.Request(url, headers=headers,
                                     method="GET")
    try:
        with outbound.open_no_redirect(request, timeout=timeout) as resp:
            status, body = resp.status, resp.read(262144)
    except urllib.error.HTTPError as exc:
        return exc.code, None
    payload = None
    try:
        parsed = json.loads(body.decode("utf-8", "replace"))
        if isinstance(parsed, dict):
            payload = parsed
    except ValueError:
        payload = None
    return status, payload


def _http_failure(status):
    if status in (401, 403):
        return "unauthorized"
    if status == 429:
        return "rate_limited"
    return "provider_error"


def fetch_readings(service, raw_credential, *, transport=None,
                   now=None):
    """One pilot fetch. raw_credential is the vault plaintext
    (Hub-internal only); it never appears in the result."""
    decl = DECLARATIONS.get(service)
    fetched_at = (now or datetime.now(timezone.utc)).isoformat()
    if decl is None:
        raise ValueError(f"unknown quota adapter: {service}")
    key, team_id = _credential_parts(service, raw_credential)
    if not key:
        return _unknown(decl, fetched_at, "missing_credential")
    built, failure = _request_for(decl, key, team_id)
    if built is None:
        return _unknown(decl, fetched_at, failure)
    url, headers = built
    try:
        status, payload = (transport or _default_transport)(url, headers)
    except Exception:
        return _unknown(decl, fetched_at, "network_error")
    if status != 200:
        return _unknown(decl, fetched_at, _http_failure(status))
    if not isinstance(payload, dict):
        return _unknown(decl, fetched_at, "malformed_response")
    return _PARSERS[service](payload, fetched_at)


def refresh_tenant(tenant_id, services=None, *, transport=None,
                   now=None, history=None):
    """Fetch pilots for a tenant from the Hub vault. Missing
    credential/team_id -> UNKNOWN reading, never 0. history:
    optional {service: [{fetched_at, remaining}]} caller samples
    for the labelled-estimate burn assessment."""
    from app import secret_vault

    wanted = [s for s in (services or list(DECLARATIONS))
              if s in DECLARATIONS]
    readings = []
    for service in wanted:
        decl = DECLARATIONS[service]
        try:
            raw = secret_vault.get_for_hub(tenant_id,
                                           decl.credential_source)
        except Exception:
            raw = None
        readings.extend(fetch_readings(service, raw,
                                       transport=transport, now=now))
    burn = {}
    for service in wanted:
        samples = (history or {}).get(service) or []
        current = next((r for r in readings
                        if r["service"] == service
                        and r["remaining"] is not None), None)
        burn[service] = assess_burn(
            samples,
            remaining=current["remaining"] if current else None,
            now=now)
    return {"readings": readings, "burn": burn,
            "declarations": declarations_view()}


# ---- burn rate + ETA (labelled estimate) --------------------------
# EWMA over consumption intervals in the trailing 1h / 24h
# windows. A top-up/reset interval (remaining rose) is excluded,
# never counted as negative burn. Insufficient samples -> None
# rates/ETA (unknown), never 0. recommend_switch when exhausted
# or ETA <= 24h: the coordinator picks the substitute, this only
# flags it (no auto-switch, no ledger).

def _sample_points(samples):
    points = []
    for sample in (samples or [])[:200]:
        if not isinstance(sample, dict):
            continue
        amount = _amount(sample.get("remaining"))
        stamp = sample.get("fetched_at")
        try:
            when = datetime.fromisoformat(
                str(stamp).replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        if amount is not None:
            points.append((when.astimezone(timezone.utc), amount))
    points.sort(key=lambda p: p[0])
    return points


def _ewma_rate(points, window, now):
    """Units/hour EWMA (alpha 0.5 per interval) or None."""
    cutoff = now - window
    rate = None
    for (t0, v0), (t1, v1) in zip(points, points[1:]):
        if t1 < cutoff:
            continue
        hours = (t1 - t0).total_seconds() / 3600
        if hours <= 0 or v1 > v0:
            continue  # duplicate stamp or top-up/reset interval
        instant = float(v0 - v1) / hours
        if not math.isfinite(instant):
            continue
        rate = instant if rate is None else 0.5 * instant + 0.5 * rate
    return rate


def assess_burn(samples, *, remaining=None, now=None):
    now_dt = now or datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    points = _sample_points(samples)
    rate_1h = _ewma_rate(points, timedelta(hours=1), now_dt)
    rate_24h = _ewma_rate(points, timedelta(hours=24), now_dt)
    current = _amount(remaining)
    if current is None and points:
        current = points[-1][1]
    rate = rate_24h if rate_24h is not None else rate_1h
    eta_hours = None
    if current is not None and rate:
        eta_hours = max(float(current), 0.0) / rate
    return {
        "figure_kind": "estimated",
        "source_grade": "estimated",
        "burn_rate_1h_per_hour": rate_1h,
        "burn_rate_24h_per_hour": rate_24h,
        "eta_hours": eta_hours,
        "eta_at": ((now_dt + timedelta(hours=eta_hours)).isoformat()
                   if eta_hours is not None else None),
        "recommend_switch": bool(
            (current is not None and current <= 0)
            or (eta_hours is not None and eta_hours <= 24)),
        "samples_used": len(points),
    }
