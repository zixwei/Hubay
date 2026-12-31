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

Redirects: every wired caller opens through open_no_redirect, so
a 3xx is a failure (HTTPError), never a silent hop to an
unvalidated host and credentials (Authorization / client secret)
are never forwarded to a redirect target.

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
import urllib.request
from urllib.parse import urlsplit

from app import ssrf_guard


class OutboundRejected(ValueError):
    """Destination refused; str() is a stable reason code only,
    never the URL (URLs may carry tenant-identifying hosts)."""


def _resolve(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    return sorted({info[4][0] for info in infos})


def _allowlist_allows(tenant_id, purpose, scheme, host, port,
                      allowlist, now) -> bool:
    """True only for an unexpired entry binding exactly this
    tenant+purpose+scheme+host+port (B2 consumer wiring)."""
    if not tenant_id:
        return False
    entries = allowlist
    if entries is None:
        # Real判定 path: persisted entries for this tenant+purpose.
        # Lazy imports keep outbound importable without storage.
        try:
            from app import ssrf_allowlist_store as store
            from app import storage as db
            with db.connect() as conn:
                entries = store.load_allowlist(conn, tenant_id, purpose)
        except Exception:
            return False  # store down = no allowlist, fail closed
    return any(e.matches(tenant_id, purpose, scheme, host, port, now)
               for e in entries)


def check_outbound_url(url: str, *, purpose: str,
                       allow_private: bool = False,
                       resolver=None, tenant_id=None,
                       allowlist=None, now=None) -> str:
    """Validate `url` as an outbound destination; return it unchanged
    or raise OutboundRejected with a reason code.

    A non-public (never metadata/link-local) destination is allowed
    only when an unexpired SSRF allowlist entry binds exactly this
    tenant+purpose+scheme+host+port; entries are loaded from
    ssrf_allowlist_store when `tenant_id` is given and no explicit
    `allowlist` is passed."""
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
            effective_port = port or (443 if parts.scheme.lower()
                                      == "https" else 80)
            if not _allowlist_allows(
                    tenant_id, purpose, parts.scheme.lower(), host,
                    effective_port, allowlist, now):
                raise OutboundRejected("non_public_address")
    return url


def check_smtp_host(host, port, *, resolver=None):
    """Refuse metadata/link-local SMTP destinations (#fxtzvh).

    The wake SMTP account is owner-configured, so private/loopback
    relays stay allowed (same owner-private caliber as the wake
    webhook); a cloud metadata or link-local host is never a mail
    relay and is refused before smtplib connects or logs in.
    Unresolvable hosts pass: the connect fails plainly.
    """
    # Port caliber aligned with smtp_config (1-65535, B4): this
    # guard only refuses metadata/link-local hosts, owner relays
    # on 1025/8465/etc. stay allowed.
    if isinstance(port, bool) or not isinstance(port, int) \
            or not 1 <= port <= 65535:
        raise OutboundRejected("smtp_port_not_allowed")
    try:
        norm = ssrf_guard.normalize_host(str(host or ""))
    except Exception:
        raise OutboundRejected("bad_host") from None
    if norm in ssrf_guard._METADATA_HOSTS or norm == "metadata.goog":
        raise OutboundRejected("metadata_never_allowlistable")
    ip = ssrf_guard.parse_ip_literal(norm)
    if ip is not None:
        answers = [str(ssrf_guard.unwrap_ip(ip))]
    elif norm in ssrf_guard._LOCAL_HOSTS or norm.endswith(".localhost"):
        answers = ["127.0.0.1"]
    else:
        try:
            answers = (resolver or _resolve)(norm)
        except Exception:
            return norm
        if not answers:
            return norm
    for answer in answers:
        parsed = ssrf_guard.parse_ip_literal(str(answer).strip())
        if parsed is None:
            raise OutboundRejected("dns_bad_answer")
        category = ssrf_guard.classify_ip(parsed)
        if str(ssrf_guard.unwrap_ip(parsed)) == "168.63.129.16":
            category = "metadata"
        if category in ("metadata", "link_local"):
            raise OutboundRejected("metadata_never_allowlistable")
    return norm


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect: returning None makes urllib raise
    HTTPError for the 3xx instead of following Location."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def open_no_redirect(request, timeout=None):
    """urlopen replacement that never follows redirects.

    check_outbound_url only validates the initial URL; a public
    endpoint answering 302 to 169.254.169.254/private space must
    not be followed (wuse B-REDIRECT, PR #473), and Authorization
    headers must never ride to a second origin. 3xx = failure,
    same caliber as api_adapter/wake_notify. Proxy handling stays
    urllib's default (env proxies), as with urlopen.
    """
    opener = urllib.request.build_opener(_NoRedirect)
    return opener.open(request, timeout=timeout)
