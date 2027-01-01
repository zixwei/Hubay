def test_runway_mcp_template_is_official_hosted_oauth_no_key():
    raw = MCP_TEMPLATE.read_text(encoding="utf-8")
    # No huge-whitespace padding hiding content in the template.
    assert len(raw.encode("utf-8")) <= 1024
    assert raw.count("\n") <= 20
    assert all(len(line) <= 200 for line in raw.splitlines())
    data = _strict_json(raw)
    # Exact key sets at every level: no second server, no autoApprove
    # or other extra keys, no _comment for strict clients to trip on.
    assert set(data) == {"mcpServers"}
    assert set(data["mcpServers"]) == {"runway"}
    server = data["mcpServers"]["runway"]
    assert set(server) == {"type", "url"}
    # Claude Code .mcp.json remote entries need type http; url-only
    # is treated as stdio and skipped.
    assert server == {"type": "http", "url": OFFICIAL_MCP_URL}
    lowered = raw.lower()
    for forbidden in ("api_key", "secret", "token", "password", "bearer",
                      "headers", "command", "env", "autoapprove"):
        assert forbidden not in lowered


EXPECTED_ENV_TEMPLATE = (
    "# Runway Developer API (alternative to the hosted MCP template).\n"
    "# Each user creates their own developer account at dev.runwayml.com and\n"
    "# fills in their own key in their own agent environment.\n"
    "# Never commit a real value, never share one key across users.\n"
    "# Requests go to https://api.dev.runwayml.com with an\n"
    "# X-Runway-Version: 2024-11-06 header (see docs/runway-midjourney-connect.md).\n"
    "RUNWAYML_API_SECRET=\n"
)


def test_runway_dev_env_template_has_empty_placeholder_only():
    raw = ENV_TEMPLATE.read_text(encoding="utf-8")
    # The whole file, comments included, is pinned verbatim: a key
    # cannot hide in a comment line, a second bare-value line, or a
    # colon/dash-shaped assignment.
    assert raw == EXPECTED_ENV_TEMPLATE
    lines = [
        line.strip()
        for line in raw.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert lines == ["RUNWAYML_API_SECRET="]
    # Belt and braces if the verbatim pin is ever relaxed: any
    # secret/token/key assignment shape (colon or equals), a
    # key-<value> shape, or a high-entropy bare token fails. The
    # empty RUNWAYML_API_SECRET= placeholder itself stays legal.
    key_shaped = re.compile(
        r"((secret|token|key|api[_-]?key)\s*[:=]\s*\S+"
        r"|\bkey[-:][^\s]{4,}"
        r"|key_[A-Za-z0-9]{8,}"
        r"|sk-[A-Za-z0-9]{8,}"
        r"|[Bb]earer\s+[A-Za-z0-9._-]{8,}"
        r"|\b[0-9a-fA-F]{32,}\b)",
        re.IGNORECASE,
    )
    bare_value = re.compile(r"\b(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Z])"
                            r"(?=[A-Za-z0-9_-]*[a-z])[A-Za-z0-9_-]{24,}\b")
    for line in raw.splitlines():
        if line.strip() == "RUNWAYML_API_SECRET=":
            continue
        assert not key_shaped.search(line), line
        assert not bare_value.search(line), line




def test_no_midjourney_template_and_doc_states_boundary():
    # Registry exact: 9 templates, no extra runway-* file,
    # format-whitelist scan clean (attempt46).
    assert _scan_registry_dir(TEMPLATES) == []
    runway_files = {
        p.name for p in TEMPLATES.iterdir()
        if "runway" in p.name
    }
    assert runway_files == {
        "runway-mcp.json", "runway-dev-api.env.example",
    }, runway_files
    doc = _read_doc()
    assert _doc_ids(doc) == set(), _doc_ids(doc)
    lines = {line.strip() for line in doc.splitlines()}
    for line in EXACT_DOC_LINES:
        assert line in lines, line
    _assert_no_false_claims(doc)
    assert "手动" in doc
    # BYO-account premise for public beta, not one user's quota.
    assert "公测用户自带账号" in doc
    assert "不以任何" in doc
    # Limited official MCP test is documented and does not flip the
    # no-connector conclusion.
    assert "2026-10-10" in doc
    assert "限量 MCP 测试" in doc
    assert "not for SaaS" in doc
    assert "不推翻" in doc


def test_doc_client_shapes_and_official_urls_only():
    doc = _normalize(_read_doc())
    assert OFFICIAL_MCP_URL in doc
    # Per-client shapes: Claude Code type http + CLI, Cursor url-only.
    assert '"type": "http"' in doc
    assert (
        "claude mcp add --transport http runway "
        "https://mcp.runwayml.com/mcp"
    ) in doc
    assert "Cursor" in doc
    assert '{"mcpServers": {"runway": {"url": "https://mcp.runwayml.com/mcp"}}}' in doc
    assert "api:read_write" in doc
    # Developer API contract and #313 selection note.
    assert "https://api.dev.runwayml.com" in doc
    assert "X-Runway-Version: 2024-11-06" in doc
    assert "#313" in doc
    assert "设备安全存储" in doc
    _assert_no_false_claims(doc)
    # Every URL in the doc, scheme case-insensitively, is exactly
    # one of the official URLs: no spoofed host, no arbitrary path
    # on an official host, no nonstandard port, no userinfo.
    found_urls = set()
    for raw_url in re.findall(r"(?i)https?://[^\s)`\"'<>]+", doc):
        url = raw_url.rstrip(".,;:。；，、)]}")
        parsed = urlparse(url)
        assert not parsed.username and not parsed.password, url
        try:
            port = parsed.port
        except ValueError:
            raise AssertionError(f"invalid port in URL: {url}")
        assert port in (None, 80, 443), url
        normalized = (
            f"{parsed.scheme.lower()}://{parsed.hostname.lower()}"
            f"{parsed.path}"
        )
        if parsed.query:
            normalized += f"?{parsed.query}"
        if parsed.fragment:
            normalized += f"#{parsed.fragment}"
        found_urls.add(normalized)
    assert found_urls == OFFICIAL_DOC_URLS, found_urls
    # Scheme-less host mentions are pinned too, so a bare spoof
    # domain (evil.example/mcp, mcp.runwayml.com.evil.com,
    # user@evil.com, evil.com:8443) cannot slip past the URL set.
    # File names (runway-mcp.json, .env.example, ...-connect.md)
    # are not hosts and are skipped when they carry no path.
    file_suffixes = {
        "json", "md", "py", "toml", "yaml", "yml", "txt", "env",
        "example", "sh", "lock",
    }
    found_hosts = set()
    host_token = re.compile(
        r"(?i)(?:[a-z0-9-]+\.)+[a-z]{2,}(?::\d+)?(?:/[^\s)`\"'<>]*)?"
    )
    for match in host_token.finditer(doc):
        token = match.group(0).rstrip(".,;:。；，、)]}")
        host_port, _, path = token.partition("/")
        host, _, port = host_port.partition(":")
        host = host.lower()
        if not path and host.rsplit(".", 1)[-1] in file_suffixes:
            continue
        assert port in ("", "80", "443"), token
        found_hosts.add(host)
    # Scheme-less IP literals are hosts too: 203.0.113.5/mcp or
    # [2001:db8::1]/mcp cannot slip past the host pin.
    for match in re.finditer(
        r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?(?:/[^\s)`\"'<>]*)?",
        doc,
    ):
        found_hosts.add(match.group(0).split("/")[0].split(":")[0])
    for match in re.finditer(r"\[[0-9a-fA-F:]+\]", doc):
        found_hosts.add(match.group(0))
    # Exotic host forms are hosts too: integer IP (2130706433/mcp),
    # hex/octal/leading-zero IP (0x7f.0.0.1/mcp, 0177.0.0.1/mcp),
    # unbracketed IPv6 (2001:db8::1/mcp), punycode (xn--...).
    # Ideographic full stops already folded to "." by _normalize,
    # so evil。example/mcp hits the host-token scan above.
    for match in re.finditer(
        r"(?<![\w/.:-])\d{6,}(?::\d+)?/", doc
    ):
        found_hosts.add(match.group(0).split("/")[0])
    for match in re.finditer(
        r"\b0x[0-9a-fA-F]+(?:\.[0-9a-fA-Fx]+)+", doc
    ):
        found_hosts.add(match.group(0).lower())
    for match in re.finditer(
        r"\b0\d+(?:\.\d+){3}\b", doc
    ):
        found_hosts.add(match.group(0))
    for match in re.finditer(
        r"\b[0-9a-fA-F]{1,4}(?::[0-9a-fA-F]{0,4}){2,}\b", doc
    ):
        found_hosts.add(match.group(0).lower())
    for match in re.finditer(r"\bxn--[a-z0-9-]+", doc, re.I):
        found_hosts.add(match.group(0).lower())
    assert found_hosts == OFFICIAL_DOC_HOSTS, found_hosts


def test_doc_credit_guardrails_are_complete():
    doc = _read_doc()
    guardrails = _guardrail_section(doc)
    # Each phrase lives inside the guardrail section itself, so
    # deleting a bullet cannot hide behind the tool table above.
    for phrase in (
        "Credits Mode",
        "Unlimited Mode",
        "Explore Mode",
        "也收费",
        "逐次确认",
        "Allow low-risk",
        "Always ask",
        "show_plans_and_credits",
        "近似",
        "重试",
        "500 credits",
        "get_task",
        "24-48 小时",
    ):
        assert phrase in guardrails, phrase
    # Thresholds with digit boundaries: 210 次 / 110% / 100 次 do
    # not satisfy the 10 次 / 10% pin by substring.
    assert re.search(r"(?<!\d)10\s*次(?!\d)", guardrails)
    assert re.search(r"(?<!\d)10%(?!\d)", guardrails)
    lines = {line.strip() for line in doc.splitlines()}
    for line in EXACT_DOC_LINES:
        assert line in lines, line
    _assert_no_false_claims(doc)
    assert "以 whoami" not in doc
    assert "show_plans_and_credits 与套餐页为准" in doc


def test_root_gitignore_covers_dotenv():
    lines = {
        line.strip()
        for line in (REPO / ".gitignore").read_text(encoding="utf-8").splitlines()
    }
    assert ".env" in lines


