"""Unified outbound destination check (backend audit fix, 2026-12-27).

Single call-site entry for tenant/user-controlled outbound URLs.
Classification itself lives in app.ssrf_guard (deny networks,
metadata/link-local never allowlistable, numeric-literal parsing);
this wrapper adapts it to the Hub's real call sites:

- Strict mode (default): http/https, no userinfo, every resolved
  address must be public. Used for provider/connector/OAuth/
  Skillpedia fetches whose URL comes from tenant config or a
  catalog, revalidated at call time (not only at config time) so
  DNS rebinding between save and call is caught.
- Owner-private mode (allow_private=True): the wake webhook is set
  by the tenant owner / the agent itself and its main use case is a
  local listener, so loopback/private destinations stay allowed --
  that exception is deliberate and documented in wake_notify.
  Metadata and link-local destinations are still always refused:
  no legitimate wake listener lives on a cloud metadata address.

Redirects: callers keep their no-redirect openers, so a 3xx is a
failure, never a silent hop to an unvalidated host. A caller that
ever follows redirects must re-run check_outbound_url on every
Location (ssrf_guard.validate_redirect_chain does this for
standard-port URLs).

DNS failure handling: a hostname that does not resolve passes
this check (same caliber as api_adapter's config-time guard); the
call itself then fails plainly at connect time. What this check
refuses is a name that *does* resolve into non-public space --
including a name that resolved public at config time and private
at call time. Residual TOCTOU between this resolution and the
connect resolution is a known limit of urllib call sites; the
pinned-IP path is ssrf_guard.connect_validated for future use.
"""
from __future__ import annotations

import socket
from urllib.parse import urlsplit

from app import ssrf_guard


class OutboundRejected(ValueError):
    """Destination refused; str() is a stable reason code only,
    never the URL (URLs may carry tenant-identifying hosts)."""


def _resolve(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    return sorted({info[4][0] for info in infos})


def check_outbound_url(url: str, *, purpose: str,
                       allow_private: bool = False,
                       resolver=None) -> str:
    """Validate `url` as an outbound destination; return it unchanged
    or raise OutboundRejected with a reason code."""
    if not url or any(c in url for c in " \t\r\n\\"):
        raise OutboundRejected("bad_url")
    parts = urlsplit(url)
    if parts.scheme.lower() not in ("http", "https"):
        raise OutboundRejected("scheme_not_allowed")
    if parts.username is not None or parts.password is not None \
            or "@" in parts.netloc:
        raise OutboundRejected("userinfo_not_allowed")
    if not parts.hostname:
        raise OutboundRejected("bad_host")
    try:
        port = parts.port
    except ValueError:
        raise OutboundRejected("bad_port") from None
    if port is not None and not 1 <= port <= 65535:
        raise OutboundRejected("bad_port")
    try:
        host = ssrf_guard.normalize_host(parts.hostname)
    except Exception:
        raise OutboundRejected("bad_host") from None
    if host in ssrf_guard._METADATA_HOSTS or host == "metadata.goog":
        raise OutboundRejected("metadata_never_allowlistable")
    ip = ssrf_guard.parse_ip_literal(host)
    if ip is not None:
        answers = [str(ssrf_guard.unwrap_ip(ip))]
    elif host in ssrf_guard._LOCAL_HOSTS or host.endswith(".localhost"):
        answers = ["127.0.0.1"]
    else:
        resolve = resolver or _resolve
        try:
            answers = resolve(host)
        except Exception:
            return url  # unresolvable: connect will fail plainly
        if not answers:
            return url
    for answer in answers:
        parsed = ssrf_guard.parse_ip_literal(str(answer).strip())
        if parsed is None:
            raise OutboundRejected("dns_bad_answer")
        category = ssrf_guard.classify_ip(parsed)
        # Azure wireserver/metadata 168.63.129.16 is a public-looking
        # address classify_ip alone would pass (AMD review catch).
        if str(ssrf_guard.unwrap_ip(parsed)) == "168.63.129.16":
            category = "metadata"
        if category in ("metadata", "link_local"):
            raise OutboundRejected("metadata_never_allowlistable")
        if category is not None and not allow_private:
            raise OutboundRejected("non_public_address")
    return url
