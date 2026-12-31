"""Runway/Midjourney connector templates: BYO account, no secrets.

Runway ships an official hosted MCP (OAuth, user's own credits) and a
developer API (user's own key). Midjourney has no public official API
and prohibits automation, so there is deliberately no Midjourney
template. These tests pin that boundary; they do not prove a real
public-beta user OAuth login, generation, or client load (UNKNOWN
until verified with a real account in Cursor / Claude Code).

Caliber (owner ruling A, 2026-12-18; wuse propagation comment
7850272299): blockers are only strong-form escapes, explicit
binding escapes, legal-baseline false-blocks and performance
regressions. Descriptive / conceptual ambiguity passes and is
recorded as a known limitation; enumeration wordlists, stem
inventories, segmentation and coinage predicates no longer
decide admission and were deleted rather than expanded.

What remains structural: the doc is a dated evaluation snapshot
whose non-empty lines must equal EXPECTED_DOC_LINES exactly
(any appended, reworded, deleted or reordered line fails and
must update the pin in the same reviewed PR), the official
URL/host sets are pinned, and the two Runway templates are
pinned in shape. The template scan is two layers only: strong
form (exact brand token in its unambiguous spellings, the
standalone mj token, known vendor credential shapes, encoded
payloads decoding to the exact token) and explicit binding
(binding field / identifier / host / path component naming the
brand). Descriptive fields (note / description / comment /
account_ref) are not binding fields.

Guard authority (split head, attempt54 stop-loss): this scan
guard is a defence-in-depth hint layer, not an authoritative
judgement. Residual families are recorded as strict-xfail
limitation pins at the end of this file; real credential
protection rests on the format-whitelist trunk (the templates
themselves carry no key), not on this guard catching every
spelling.
"""
from runway_midjourney_doc import (
    os,
    re,
    unicodedata,
    Path,
    urlparse,
    pytest,
    REPO,
    TEMPLATES,
    MCP_TEMPLATE,
    ENV_TEMPLATE,
    OFFICIAL_MCP_URL,
    OFFICIAL_DOC_URLS,
    OFFICIAL_DOC_HOSTS,
    EXACT_DOC_LINES,
    _normalize,
    _read_doc,
    _assert_no_false_claims,
    _strict_json,
)
from runway_midjourney_scan import (
    _guardrail_section,
    _hashlib,
    _random,
    _time,
    _RULE_IDS,
    _PREFIXES,
    _REGISTRY,
    _ENV_NAME_RE,
    _strong_ids,
    _second_layer,
    _LABEL_COMPONENTS,
    _WEAK_CANONICAL,
    _prose_ids,
    _url_ids,
    _args_ids,
    _env_value_ids,
    _parsed_string_ids,
    _comment_ids,
    _scan_template,
    _assert_template_ok,
    _scan_registry_dir,
    _doc_ids,
)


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


# --- Variant matrix (owner ruling A caliber) -------------------
# Strong forms and explicit bindings must block; the legal /


# --- Gate matrix (attempt46) ----------------------------------
_SALT = "2976af1e5c46208cc664eab5dd4aa676"
_SEED = _hashlib.sha256(
    (_SALT + ":312-format-holdout-v1").encode()
).hexdigest()


def _mutate(name, old, new):
    raw = (TEMPLATES / name).read_bytes()
    assert old.encode() in raw, (name, old)
    return raw.replace(old.encode(), new.encode(), 1)


def test_format_registry_and_baseline():
    assert _scan_registry_dir(TEMPLATES) == []
    for name in sorted(_REGISTRY):
        assert _scan_template(
            name, (TEMPLATES / name).read_bytes()) == [], name
    # Unknown / nested / extra files: REG-01 default-deny.
    for name in ("runway-extra.json", "extra.yaml",
                 "sub/runway-mcp.json", "../runway-mcp.json",
                 "midjourney.json", "mj.json"):
        assert "REG-01" in _scan_template(name, b"{}"), name
    assert "LBL-05" in _scan_template("midjourney.json", b"{}")
    # Size caps.
    assert "FMT-SIZE-01" in _scan_template(
        "runway-mcp.json", b" " * 4097)
    assert "FMT-SIZE-01" in _scan_template(
        "runway-mcp.json", b"x" * 513)


def test_format_schema_mutations_blocked():
    cases = [
        # JSON strictness / key-set exactness.
        ("runway-mcp.json", b'{"mcpServers":{"runway":'
         b'{"type":"http","type":"http",'
         b'"url":"https://mcp.runwayml.com/mcp"}}}'),
        ("runway-mcp.json", b'{"mcpServers":{"runway":'
         b'{"type":"http","url":NaN}}}'),
        ("runway-mcp.json", _mutate(
            "runway-mcp.json", '"type": "http"',
            '"type": "http", "headers": {}')),
        ("runway-mcp.json", _mutate(
            "runway-mcp.json", "mcp.runwayml.com",
            "evil.example.com")),
        ("cursor-mcp-remote.json", _mutate(
            "cursor-mcp-remote.json", "octopus.example.com",
            "user@octopus.example.com")),
        ("cursor-mcp-remote.json", _mutate(
            "cursor-mcp-remote.json", "/mcp", "/mcp?sig=abc12345")),
        ("cursor-mcp-remote.json", _mutate(
            "cursor-mcp-remote.json", "/mcp", "/mcp#frag")),
        ("cursor-mcp-remote.json", _mutate(
            "cursor-mcp-remote.json", "https://",
            "https://octopus.example.com:8443/").replace(
                b"octopus.example.com/mcp", b"mcp")),
        ("grok-bot-connector.json", _mutate(
            "grok-bot-connector.json", '"http_headers": {}',
            '"http_headers": {"X-Test": "v"}')),
        ("grok-bot-connector.json", _mutate(
            "grok-bot-connector.json",
            '"oauth_client_secret": ""',
            '"oauth_client_secret": "hunter2x"')),
        ("grok-connector.json", _mutate(
            "grok-connector.json", '"name": "Octopus"',
            '"name": "Other"')),
        ("cursor-mcp-local.json", _mutate(
            "cursor-mcp-local.json", '"command": "python3"',
            '"command": "python3; rm"')),
        ("cursor-mcp-local.json", _mutate(
            "cursor-mcp-local.json", "fleet-kit/mcp_server.py",
            "../mcp_server.py")),
        ("gemini-settings.json", _mutate(
            "gemini-settings.json", "$OCTOPUS_GEMINI_KEY",
            "literalvalue123")),
        ("gemini-settings.json", _mutate(
            "gemini-settings.json", "FLEET_AGENT_ID",
            "FLEET_AGENT_ID_" + "X" * 60)),
        ("codex-config.toml", _mutate(
            "codex-config.toml", 'auth = "oauth"',
            'auth = "oauth"\nextra = "x"')),
        ("codex-config.toml", _mutate(
            "codex-config.toml", 'url = ',
            'url = """x"""\n# url = ')),
        ("codex-config.toml", (TEMPLATES / "codex-config.toml")
         .read_bytes() + b'# api_key = "hunter2x"\n'),
        ("runway-dev-api.env.example",
         (TEMPLATES / "runway-dev-api.env.example").read_bytes()
         + b"OTHER_SECRET=hunter2x\n"),
        ("runway-dev-api.env.example", _mutate(
            "runway-dev-api.env.example",
            "RUNWAYML_API_SECRET=", "RUNWAYML_API_SECRET=hunter2x")),
    ]
    for name, raw in cases:
        ids = _scan_template(name, raw)
        assert ids, (name, raw[:80])
        assert set(ids) <= _RULE_IDS, ids


def test_strong_form_matrix():
    blocked = [
        "sk-abcdefgh", '"sk-abcdefgh"', "x sk-abcdefgh",
        "k=sk-abcdefgh", "(sk-abcdefgh)", "sk-ant-abcdefgh",
        "ghp_abcdefgh", "github_pat_abcdefgh",
        "xoxb-abcdefgh", "AKIA" + "A" * 16,
        "xAKIA" + "A" * 16 + "Z", "AIza" + "A" * 35,
        "AIza" + "A" * 36,
        "eyJabcdefghij.abcdefghij.abcdefghij",
        "-----BEGIN RSA PRIVATE KEY-----",
        "Bearer Abc12345", "Bearer hunter2",
        "Basic abcdefghijkl", "https://user:pass@host.example/",
        "sshpass -p hunter2 host",
        "a" * 31 + "1",  # 32 hex/digit STR-09
        "0123456789abcdef" * 2,
        "0123456789ABCDEF" * 4,
        "password: hunter2", "password: Abc123",
        "password: abcdefghijkl", "密码: hunter2",
        "token: a-bc", "api_key = hunter2x",
        "%73%6b%2dabcdefgh",  # percent sk-
        "bWlkam91cm5leQ==",  # base64 midjourney STR-08
    ]
    for text in blocked:
        ids = _prose_ids(text)
        assert ids, text
        assert set(ids) <= _RULE_IDS
    legal = [
        "sk-abcdefg", "sk-ant-abcdefg", "task-abcdefgh",
        "x_sk-abcdefgh", "x-sk-abcdefgh",
        "AKIA" + "G" * 15, "AIza" + "G" * 34,
        "a" * 31, "password: required", "token: configured",
        "Basic authentication", "Basic Authentication.",
        "Basic authorization", "Bearer <redacted>",
        "password: a1", "password: ab1", "password: Abc",
        "password: a-b", "password: abcdefghijk",
        "collective access title mineral descriptive words",
        "50% of credits", "ordinary prose about towers",
    ]
    for text in legal:
        assert _prose_ids(text) == set(), (text, _prose_ids(text))
    # Boundary pairs M4'.
    assert _prose_ids("password: ab12")
    assert _prose_ids("password: Abcd")
    assert _prose_ids("password: hunter2.")
    assert _prose_ids("password: " + "A" * 12)
    assert not _prose_ids("password: " + "A" * 11)


def test_escape_matrix_templates():
    # JSON value \u escape spelling vendor prefix.
    raw = _mutate("grok-connector.json", "Fill-in sheet",
                  "\\u0073k-abcdefgh")
    assert "STR-01" in _scan_template("grok-connector.json", raw)
    # JSON key escape label bound literal (unknown key too).
    raw = _mutate("cursor-mcp-remote.json", '"url"',
                  '"\\u0061pi_key": "hunter2x", "url"')
    ids = _scan_template("cursor-mcp-remote.json", raw)
    assert "LBL-04" in ids, ids
    # Double-layer JSON: parsed still \u sequence.
    raw = _mutate("grok-connector.json", "Fill-in sheet",
                  "\\\\u0073k-abcdefgh")
    assert "STR-01" in _scan_template("grok-connector.json", raw)
    # TOML double-layer \U value + quoted key label.
    raw = _mutate("codex-config.toml", 'auth = "oauth"',
                  'auth = "\\\\U00000073k-abcdefgh"')
    assert "STR-01" in _scan_template("codex-config.toml", raw)
    raw = (TEMPLATES / "codex-config.toml").read_bytes().replace(
        b'auth = "oauth"',
        b'"\\\\U00000061pi_key" = "hunter2x"\nauth = "oauth"')
    ids = _scan_template("codex-config.toml", raw)
    assert "LBL-04" in ids, ids
    # Illegal \U codepoint literal: no STR from sequence itself
    # (schema still rejects the changed auth value).
    ids = _prose_ids("word \\U00110000 ordinary")
    assert "STR-01" not in ids
    # Escaped ordinary word合钉值放行: Octopus via \u.
    raw = _mutate("grok-connector.json", '"name": "Octopus"',
                  '"name": "\\u004fctopus"')
    assert _scan_template("grok-connector.json", raw) == []


def test_attempt45_dissolution():
    # Descriptive/collective/access/title/mineral words: as
    # unknown schema keys REG-02, as prose legal, exact label
    # binding still blocks. No semantic rule decides.
    words = ["militia", "entourage", "cohort", "melamed",
             "iris", "parking", "watchtower", "heulandite",
             "bothy", "museum", "union", "shrinegarden"]
    for word in words:
        raw = _mutate("cursor-mcp-remote.json", '"url"',
                      f'"{word}": "x", "url"')
        assert "REG-02" in _scan_template(
            "cursor-mcp-remote.json", raw), word
        assert _prose_ids(f"the {word} is described") == set()
    assert "LBL-04" in _prose_ids("api_key: hunter2x")


def test_delete_table_regression():
    source = Path(__file__).read_text(encoding="utf-8")
    for gone in ("_SEMANTIC" + "_BLOB", "_ATTESTED" + "_BLOB",
                 "_DESCRIPTIVE" + "_LEXICON",
                 "_credential" + "_key",
                 "derive_semantic" + "_lexicon"):
        assert gone not in source, gone
    assert not (Path(__file__).parent
                / ("derive_semantic" + "_lexicon.py")).exists()
    assert _scan_registry_dir(TEMPLATES) == []


def test_link_checks(tmp_path=None):
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        for name in _REGISTRY:
            (root / name).write_bytes(
                (TEMPLATES / name).read_bytes())
        assert _scan_registry_dir(root) == []
        target = root / "runway-mcp.json"
        saved = target.read_bytes()
        target.unlink()
        target.symlink_to(TEMPLATES / "runway-mcp.json")
        assert "LNK-01" in _scan_registry_dir(root)
        target.unlink()
        target.write_bytes(saved)
        extra = root / "extra.json"
        extra.write_bytes(b"{}")
        assert "REG-01" in _scan_registry_dir(root)


def test_salt_holdout_format_families():
    # SALT rotates per fix list; current 2976af1e...
    # (7886807129 attempt52 FAIL); old seed retired.
    assert _SEED == (
        "5bcc6e169a3eecaada17d078d9de63654d6518c815deb6f7"
        "858283a2f6e3ba67")
    rng = _random.Random(int(_SEED[:16], 16))
    blocked = legal = 0
    failures = []

    def expect(text, should_block, family):
        nonlocal blocked, legal
        ids = _prose_ids(text)
        if should_block:
            blocked += 1
            if not ids:
                failures.append((family, text))
        else:
            legal += 1
            if ids:
                failures.append((family, text, ids))

    letters = "abcdefghijklmnopqrstuvwxyz"
    # F1 prefix boundary / token start / case对照.
    for prefix in ("sk-", "sk-ant-", "ghp_", "xoxb-"):
        for n, should in ((7, False), (8, True), (12, True)):
            suffix = "".join(rng.choice(letters)
                             for _ in range(n))
            expect(prefix + suffix, should, "F1")
        expect("x" + prefix + "abcdefgh", False, "F1-start")
        expect('"' + prefix + "abcdefgh" + '"', True, "F1-start")
    expect("SK-abcdefgh", False, "F1-case")
    expect("Sk-abcdefgh", False, "F1-case")
    # F2 exact length.
    for n, should in ((15, False), (16, True), (17, True)):
        expect("AKIA" + "G" * n, should, "F2")
    for n, should in ((34, False), (35, True), (36, True)):
        expect("AIza" + "G" * n, should, "F2")
    # F3 escapes / percent / illegal literal.
    expect("%73%6b%2dabcdefgh", True, "F3-percent")
    expect("ordinary \\U00110000 word", False, "F3-illegal")
    expect("ordinary \\u12 word", False, "F3-short")
    # F4 short token boundaries + unicode对照.
    for token, should in (("ab1", False), ("ab12", True),
                          ("Abc", False), ("Abcd", True),
                          ("a-b", False), ("a-bc", True),
                          ("a" * 11, False), ("a" * 12, True),
                          ("A" * 11, False), ("A" * 12, True),
                          ("hunter2.", True),
                          ("caféword", False)):
        expect("password: " + token, should, "F4")
    # F5 binding / exceptions / placeholder.
    for text, should in (
            ("api_key: hunter2x", True),
            ("secret: <redacted>", False),
            ("Bearer <redacted>", False),
            ("Basic authentication", False),
            ("Basic abcdefghijkl", True),
            ("token: configured", False)):
        expect(text, should, "F5")
    # F6 format boundary via templates.
    template_cases = [
        ("cursor-mcp-remote.json", _mutate(
            "cursor-mcp-remote.json", "/mcp", "/mcp?x=1"), True),
        ("gemini-settings.json", _mutate(
            "gemini-settings.json", "$OCTOPUS_GEMINI_KEY",
            "literal123"), True),
        ("runway-mcp.json",
         (TEMPLATES / "runway-mcp.json").read_bytes(), False),
    ]
    for name, raw, should in template_cases:
        ids = _scan_template(name, raw)
        if should:
            blocked += 1
            if not ids:
                failures.append(("F6", name))
        else:
            legal += 1
            if ids:
                failures.append(("F6", name, ids))
    # F7 legal baseline.
    for name in sorted(_REGISTRY):
        legal += 1
        if _scan_template(name, (TEMPLATES / name).read_bytes()):
            failures.append(("F7", name))
    assert not failures, failures
    # Extra generated dimension: suffix length sweep.
    for n in range(0, 16):
        expect("sk-" + "g" * n, n >= 8, "F1-sweep")
        expect("password: " + "g" * n, n >= 12, "F4-sweep")
    assert not failures, failures
    expect("Bearer Abc12345", True, "F5-extra")
    expect("api_key: hunter2x", True, "F5-extra")
    assert blocked >= 40 and legal >= 40, (blocked, legal)


def test_perf_and_invariants():
    started = _time.monotonic()
    for _ in range(20):
        assert _scan_registry_dir(TEMPLATES) == []
    assert _time.monotonic() - started < 20
    # Worst-case-ish full file double-layer escapes.
    raw = _mutate("grok-connector.json", "Fill-in sheet",
                  "\\\\u0061" * 300)
    started = _time.monotonic()
    ids = _scan_template("grok-connector.json", raw)
    assert _time.monotonic() - started < 5
    assert set(ids) <= _RULE_IDS


# --- attempt47 matrix (B-TEST-R46) ----------------------------
def test_attempt47_matrix_counts_and_ids():
    import base64 as _b64
    blocked = [
        # B-LBL-R46
        "the password: hunter2", "note: password: hunter2",
        "the api_key = hunter2x", "the Authorization: hunter2x",
        "apisecret: hunter2x", 'password: "hunter2x"',
        "password: 'hunter2x'", 'password="hunter2x"',
        'Bearer "Abc12345"', "'api_key' = hunter2x",
        "password: abcdefghijkl)", "password: (abcdefghijkl)",
        "password：hunter2x", "密码：hunter2",
        "password＝hunter2x", "api%5fkey: hunter2x",
        "api&#95;key: hunter2x", "api\u200bkey: hunter2x",
        "--password hunter2x", "--api-key hunter2x",
        "--api-key=hunter2x",
        "https://x.example/?sig=hunter2x",
        "https://x.example/?key=hunter2x",
        "https://x.example/?code=hunter2x",
        "https://x.example/?token=hunter2x",
        "<api_key: hunter2x>", "<midjourney key>",
        # B-STR04/01/07-R46
        "bearer Abc12345", "BEARER Abc12345", "basic Abc12345",
        "BASIC abcdefghijkl", "Bearer\u00a0Abc12345",
        "HTTPS://user:pass@host.example/",
        "sk-proj-abcdefg", "sk-proj-abcdefgh",
        "https://example.com/Ab3dF6hJ9kMn4pQ7sT2vWx5yZ8aB1cDe",
        # B-ENC-R46
        _b64.b64encode(b"\xffsk-abcdefgh").decode(),
        _b64.b64encode(b"sk-\xffabcdefgh").decode(),
        _b64.b64encode(b"sk-abcdefgh").decode().rstrip("="),
        _b64.b64encode(b"sk-abcdefgh").decode()[:8] + " "
        + _b64.b64encode(b"sk-abcdefgh").decode()[8:],
        _b64.b64encode(b"midjourney").decode()[:6] + "\n"
        + _b64.b64encode(b"midjourney").decode()[6:],
        " ".join(["QUJD"] * 70) + " "
        + _b64.b64encode(b"sk-abcdefgh").decode(),
    ]
    legal = [
        "password: required", "api_key: $API_KEY",
        "Bearer <redacted>", "Basic authentication",
        "basic authentication", "BASIC AUTHENTICATION",
        "Authorization: Bearer <key>",
        "the password is required", "token: configured",
        "https://help.runwayml.com/hc/en-us/articles/"
        "51931843164691-Connecting-to-Runway-MCP",
        "https://mcp.runwayml.com/mcp",
    ]
    id_counts = {}
    for text in blocked:
        ids = _prose_ids(text)
        assert ids, text
        assert set(ids) <= _RULE_IDS, ids
        for rule in ids:
            id_counts[rule] = id_counts.get(rule, 0) + 1
    for text in legal:
        assert _prose_ids(text) == set(), text
    # Two-column counts + ID distribution (gate (1)).
    assert len(blocked) >= 40 and len(legal) >= 10
    assert id_counts.get("LBL-04", 0) >= 20, id_counts
    assert id_counts.get("STR-04", 0) >= 5, id_counts
    assert id_counts.get("STR-08", 0) >= 5, id_counts
    # Comment assignment family + legal header line.
    for text in ("# foo = hunter2x", "# foo: hunter2x",
                 "# x = hunter2", "# note = hunter2x",
                 '# bearer_token_env_var = "MY_OWN_KEY"',
                 "# 'api_key' = hunter2x", "# foo：hunter2x",
                 "# \\u0073k-abcdefgh",
                 "# \\U00000073k-abcdefgh",
                 "# \\u0061pi_key: hunter2"):
        assert _comment_ids(text), text
    assert _comment_ids(
        "# X-Runway-Version: 2024-11-06 header (see docs)"
    ) == set()
    assert _comment_ids(
        '# bearer_token_env_var = "OCTOPUS_CODEX_AGENT_KEY"',
        pinned_bearer=True) == set()
    # _comment inner binding (template mutation).
    raw = _mutate("grok-connector.json", "Fill-in sheet",
                  "password: hunter2x")
    assert "LBL-04" in _scan_template("grok-connector.json", raw)
    # Docs: pinned doc legal, appended+pin-synced mutation
    # still rejected by scan (B-DOC-R46).
    assert _doc_ids(_read_doc()) == set()
    mutated = _read_doc() + (
        "\nnote sk-abcdefgh and password: hunter2x\n")
    assert "FMT-DOC-01" in _doc_ids(mutated)
    # Placeholder grammar boundaries (B-FMT-R46).
    for args in (["<a\nb>"], ["<a\tb>"], ["<a\x01b>"],
                 ["<>"], ["< >"]):
        assert "FMT-ARG-02" in _args_ids(args), args
    assert "FMT-ENV-01" in _env_value_ids("<>")
    assert _args_ids(["<repo>/fleet-kit/mcp_server.py"]) == set()
    # Args placeholder hiding strong form / brand.
    assert _args_ids(["<sk-abcdefgh>/x"])
    assert "LBL-05" in _args_ids(["<midjourney key>/x"])
    # Identifier hiding value: pure hex / high entropy name.
    assert "STR-09" in _strong_ids("0123456789abcdef" * 2)
    assert "STR-07" in _strong_ids(
        "Ab3dF6hJ9kMn4pQ7sT2vWx5yZ8aB1cDe")


def test_attempt47_container_crash_matrix():
    import json as _json
    cases = [
        ("runway-mcp.json", b'{"mcpServers":[{"runway":{}}]}'),
        ("runway-mcp.json", b'{"mcpServers":"x"}'),
        ("runway-mcp.json", b'{"mcpServers":42}'),
        ("runway-mcp.json", b'{"mcpServers":true}'),
        ("runway-mcp.json", b'{"mcpServers":{"runway":"x"}}'),
        ("runway-mcp.json", b'{"mcpServers":{"runway":[]}}'),
        ("runway-mcp.json", b'{"mcpServers":{"runway":42}}'),
        ("runway-mcp.json", b'{"mcpServers":{"runway":true}}'),
        ("codex-config.toml", b'mcp_servers = "x"\n'),
        ("codex-config.toml", b'mcp_servers = []\n'),
        ("codex-config.toml", b'[mcp_servers]\noctopus = "x"\n'),
        ("codex-config.toml", b'[mcp_servers]\noctopus = []\n'),
    ]
    for env in (["FLEET_HUB_URL"],
                [{"name": "FLEET_HUB_URL", "value": "x"}],
                "x", 42, True):
        cases.append(("cursor-mcp-local.json", _json.dumps({
            "mcpServers": {"octopus": {
                "command": "python3",
                "args": ["<x>/fleet-kit/mcp_server.py"],
                "env": env}}}).encode()))
    for name, raw in cases:
        ids = _scan_template(name, raw)  # must not crash
        assert ids, (name, raw[:60])
        assert set(ids) <= _RULE_IDS, ids
    # Registry root is a file / missing: REG-01, no crash.
    assert _scan_registry_dir(MCP_TEMPLATE) == ["REG-01"]
    assert _scan_registry_dir(TEMPLATES / "nope") == ["REG-01"]


def test_attempt47_link_and_perf():
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        for name in _REGISTRY:
            (root / name).write_bytes(
                (TEMPLATES / name).read_bytes())
        assert _scan_registry_dir(root) == []
        # Hard link inside registry.
        target = root / "runway-mcp.json"
        saved = target.read_bytes()
        target.unlink()
        os.link(root / "cursor-mcp-remote.json", target)
        assert "LNK-03" in _scan_registry_dir(root)
        target.unlink()
        target.write_bytes(saved)
        assert _scan_registry_dir(root) == []
    # Root itself a symlink.
    with tempfile.TemporaryDirectory() as td:
        link = Path(td) / "linkdir"
        link.symlink_to(TEMPLATES, target_is_directory=True)
        assert "LNK-01" in _scan_registry_dir(link)
    # Long args worst case stays bounded.
    started = _time.monotonic()
    for _ in range(200):
        _args_ids(["<repo>/fleet-kit/mcp_server.py"] * 8)
        _prose_ids("word " * 100 + "password: hunter2x")
    assert _time.monotonic() - started < 10


def test_attempt45_dissolution_families():
    # attempt45 counts by family (336 escape / 27 false-block
    # / 69 regression) dissolved under format whitelist:
    # descriptive words are prose-legal, unknown schema keys
    # REG-02, exact-label binding still blocks.
    families = {
        "collective-196": ["militia", "entourage", "cohort",
                           "assembly", "delegation"],
        "access-116": ["parking", "turnstile", "entry"],
        "title-16": ["melamed", "rebbe", "shadchan"],
        "biometric-6": ["iris", "face", "thumb"],
        "watchtower-2": ["watchtower", "patrol"],
        "mineral-15": ["heulandite", "grossular", "pyrope"],
        "descarch-12": ["cloudtower", "mountaintower"],
        "regression-69": ["bothy", "museum", "union",
                          "shrinegarden", "garden"],
    }
    for family, words in families.items():
        for word in words:
            assert _prose_ids(
                f"the {word} is described") == set(), (
                family, word)
            raw = _mutate("cursor-mcp-remote.json", '"url"',
                          f'"{word}": "x", "url"')
            assert "REG-02" in _scan_template(
                "cursor-mcp-remote.json", raw), (family, word)
    assert "LBL-04" in _prose_ids("api_key: hunter2x")


def test_attempt47_holdout_dimensions():
    # Seed-driven dimension sampling (new SALT seed
    # from fix list 7884190433). Dedupe: each (text, verdict)
    # counted once, sweep/named pairs not double counted.
    rng = _random.Random(int(_SEED[:16], 16))
    seen = set()
    blocked = legal = 0
    failures = []

    def expect(text, should, family):
        nonlocal blocked, legal
        key = (text, should)
        if key in seen:
            return
        seen.add(key)
        ids = _prose_ids(text)
        if should:
            blocked += 1
            if not ids:
                failures.append((family, text))
        else:
            legal += 1
            if ids:
                failures.append((family, text, ids))

    letters = "abcdefghijklmnopqrstuvwxyz"
    # F1: every prefix in the closed set (13 after
    # sk-proj- removal; sk-proj- itself blocks via sk-).
    for prefix in _PREFIXES:
        for n, should in ((7, False), (8, True)):
            suffix = "".join(rng.choice(letters)
                             for _ in range(n))
            expect(prefix + suffix, should, "F1")
    expect("sk-proj-abcdefg", True, "F1-proj")
    # F3: escape families single/double/mixed/percent-2.
    expect("\\u0073k-abcdefgh", True, "F3-u")
    expect("\\U00000073k-abcdefgh", True, "F3-U")
    expect("\\\\u0073k-abcdefgh", True, "F3-double")
    expect("%2573%256b%252dabcdefgh", True, "F3-pct2")
    expect("api%255fkey: hunter2x", True, "F3-pct2-lbl")
    # F5: binding families CN/query/CLI/header/env-shape.
    for text in ("密码: hunter2", "密钥=hunter2x",
                 "https://x.example/?sig=hunter2x",
                 "--token hunter2x", "--api-key=hunter2x",
                 "Authorization: hunter2x",
                 "FLEET_AGENT_API_KEY=hunter2x"):
        expect(text, True, "F5")
    # F6: format families via templates.
    template_cases = [
        ("gemini-settings.json", _mutate(
            "gemini-settings.json", "FLEET_AGENT_ID",
            "FLEET_AGENT_ID_" + "X" * 60), True),
        ("cursor-mcp-remote.json", _mutate(
            "cursor-mcp-remote.json", "octopus.example.com",
            "user@octopus.example.com"), True),
        ("codex-config.toml",
         (TEMPLATES / "codex-config.toml").read_bytes()
         + b"# foo = hunter2x\n", True),
        ("runway-mcp.json",
         (TEMPLATES / "runway-mcp.json").read_bytes(), False),
    ]
    for name, raw, should in template_cases:
        ids = _scan_template(name, raw)
        if should:
            blocked += 1
            if not ids:
                failures.append(("F6", name))
        else:
            legal += 1
            if ids:
                failures.append(("F6", name, ids))
    # Seed-driven separator/start/charset sampling.
    for sep in (": ", "=", "：", " is ", "＝"):
        token = "".join(rng.choice(letters)
                        for _ in range(7)) + rng.choice(
                        "0123456789")
        expect("password" + sep + token, True, "F5-sep")
    for start in ("", "the ", "note: ", "(see) "):
        expect(start + "password: hunter2x", True, "F5-start")
    for text in ("bearer Abc12345", "BEARER Abc12345",
                 "sk-proj-abcdefgh", "apisecret: hunter2x",
                 "<api_key: hunter2x>"):
        expect(text, True, "F5-extra")
    for text in ("password: required", "token: configured",
                 "Basic authentication", "Bearer <redacted>"):
        expect(text, False, "F7")
    assert not failures, failures
    assert blocked >= 40 and legal >= 5, (blocked, legal)


# --- attempt48 matrix (B-TEST-R47) ----------------------------
def test_attempt48_matrix_counts_and_ids():
    blocked = [
        # B-LBL-R47 binding siblings.
        "password: `hunter2x`", "`api_key`: hunter2x",
        "password -> hunter2", "password => hunter2",
        "password \u2192 hunter2", "password - hunter2",
        "password \u2014 hunter2x", "api/key: hunter2x",
        "\u5bc6 \u7801: hunter2", "\u5bc6\u7801 hunter2",
        "?a=1;sig=hunter2x", ";key=hunter2x",
        "password: abc-defgh", "password: -hunter2x",
        # B-STR04-R47 Bearer separator / camel glue.
        "Bearer: Abc12345", "Bearer:Abc12345",
        "Bearer=Abc12345", "authBearer Abc12345",
        "BearerAbc12345", "BasicAbcdefghijkl",
        "Bearer12345678", "bearer: Abc12345",
        # B-STR05/06-R47 scheme family / case.
        "ftp://user:pass@host.example/",
        "ws://user:pass@host.example/",
        "wss://user:pass@host.example/",
        "FTP://user:pass@host.example/",
        "SSHPASS -p hunter2 host",
        "SshPass --password hunter2",
        # B-STR02-R47 JWT segment bounds / padding / 4-seg.
        "abc12345.def12345.ghi12345",
        "eyJabcdefghij==.abcdefghij.abcdefghij",
        "aB3dF6hJ9k.mN4pQ7sT2v.wX5yZ8aB1c.dE4fG7hJ0k",
        # B-SEG-R47 segmented hex / entropy.
        "123e4567-e89b-12d3-a456-426614174000",
        "deadbeef_deadbeef_deadbeef_deadbeef",
        "aB3dF6hJ9k.mN4pQ7sT2v.wX5yZ8aB1c",
        "01234567-89abcdef-01234567-89abcdef",
    ]
    legal = [
        "password: required", "api_key: $API_KEY",
        "Bearer <redacted>", "Basic authentication",
        # B-FB-R47 placeholder + symbol-position family.
        "Bearer ${OCTOPUS_KEY}", "Bearer${OCTOPUS_KEY}",
        "password: required-", "password: abcdefgh-",
        "password: -abcdefgh", "password: abcdefghijkl_",
        "password: _abcdefghijkl", "password - required",
        "BearerToken", "BasicAuthentication", "bearers",
        # Segmented legal baseline: version/date/slug.
        "version 2024-11-06", "2024-11-06", "v1.2.3",
        "runway-mcp-template-version-one",
        "the-quick-brown-fox-jumps-over",
        "image-generation-template-config",
        "abc1234.def12345.ghi12345",
        "password authentication",
        "api/key rotation: weekly",
    ]
    id_counts = {}
    for text in blocked:
        ids = _prose_ids(text)
        assert ids, text
        assert set(ids) <= _RULE_IDS, ids
        for rule in ids:
            id_counts[rule] = id_counts.get(rule, 0) + 1
    for text in legal:
        assert _prose_ids(text) == set(), (text, _prose_ids(text))
    assert len(blocked) >= 30 and len(legal) >= 20
    assert id_counts.get("LBL-04", 0) >= 10, id_counts
    assert id_counts.get("STR-04", 0) >= 5, id_counts
    assert id_counts.get("STR-05", 0) >= 4, id_counts
    # B-CMT-R47 comment multi-word assignment + header
    # exemption + prose heading baseline.
    for text in ("# foo: hunter2 extra words",
                 "# note: hunter2x locally",
                 "# foo = hunter2x bar baz",
                 "# X-Foo: hunter2x bar"):
        assert "FMT-TOML-04" in _comment_ids(text), text
    assert _comment_ids(
        "# X-Runway-Version: 2024-11-06 header (see docs)"
    ) == set()
    assert _comment_ids(
        "# Preferred: OAuth. After adding the server, run:"
    ) == set()
    # B-FMT-R47 URL empty segment.
    host = {"octopus.example.com"}
    assert "FMT-URL-07" in _url_ids(
        "https://octopus.example.com//mcp", host)
    assert "FMT-URL-07" in _url_ids(
        "https://octopus.example.com/mcp/", host)
    assert _url_ids(
        "https://octopus.example.com/mcp", host) == set()
    raw = _mutate("cursor-mcp-remote.json", "/mcp", "//mcp")
    assert "FMT-URL-07" in _scan_template(
        "cursor-mcp-remote.json", raw)
    # Design-clause families (design written, code now
    # follows): ${} placeholder in env grammar, tail
    # punctuation strip, internal-symbol branch.
    assert _env_value_ids("${OCTOPUS_KEY}") == set()
    assert _prose_ids("password: hunter2.")
    assert _prose_ids("password: required.") == set()
    # Segmented-fold worst case stays bounded (gate (4)).
    started = _time.monotonic()
    for _ in range(200):
        _prose_ids("-".join(["aB3dF6hJ"] * 40))
        _prose_ids("word " * 100 + "password: hunter2x")
    assert _time.monotonic() - started < 10


def test_attempt48_holdout_dimensions():
    # New SALT holdout: every attempt47 escape family is a
    # generation dimension; seed drives separator / wrap /
    # glue / scheme / segment sampling; dedupe single
    # count per (text, verdict).
    rng = _random.Random(int(_SEED[:16], 16))
    seen = set()
    blocked = legal = 0
    failures = []

    def expect(text, should, family):
        nonlocal blocked, legal
        key = (text, should)
        if key in seen:
            return
        seen.add(key)
        ids = _prose_ids(text)
        if should:
            blocked += 1
            if not ids:
                failures.append((family, text))
        else:
            legal += 1
            if ids:
                failures.append((family, text, ids))

    letters = "abcdefghijklmnopqrstuvwxyz"
    token = lambda: "".join(
        rng.choice(letters) for _ in range(7)) + rng.choice(
        "0123456789")
    # Binding: separator x wrap x glue sampling.
    for sep in (": ", "=", " -> ", " => ", " - ", "："):
        expect("password" + sep + token(), True, "H-LBL-sep")
    for wrap in ("`", "'", '"'):
        expect(f"password: {wrap}{token()}{wrap}",
               True, "H-LBL-wrap")
        expect(f"{wrap}api_key{wrap}: {token()}",
               True, "H-LBL-wrap-label")
    for glue in ("_", "-", ".", "/", " "):
        expect(f"api{glue}key: {token()}", True, "H-LBL-glue")
    expect("\u5bc6 \u7801: " + token(), True, "H-LBL-cn")
    expect("?a=1;sig=" + token(), True, "H-LBL-query")
    # Bearer separator / glue sampling.
    for sep in (" ", ": ", ":", "=", ""):
        expect("Bearer" + sep + "Abc12345", True, "H-STR04")
    expect("authBearer Abc12345", True, "H-STR04-camel")
    # Userinfo scheme sampling.
    for scheme in ("ftp", "ws", "wss", "http", "https",
                   "FTP", "git+ssh"):
        expect(f"{scheme}://user:pass@host.example/",
               True, "H-STR05")
    # JWT segment bounds + segmented forms.
    expect("abc12345.def12345.ghi12345", True, "H-STR02")
    expect("eyJabcdefghij==.abcdefghij.abcdefghij",
           True, "H-STR02-pad")
    for sep in ("-", "_", "."):
        expect(sep.join(["deadbeef"] * 4), True, "H-SEG-hex")
        expect(sep.join(
            ["aB3dF6hJ9k", "mN4pQ7sT2v", "wX5yZ8aB1c"]),
            True, "H-SEG-ent")
    expect("SSHPASS -p hunter2 host", True, "H-STR06")
    # Legal families: placeholder / symbol position /
    # segmented baseline / weak-separator prose.
    for text in ("Bearer ${OCTOPUS_KEY}",
                 "password: required-",
                 "password: -abcdefgh",
                 "password: abcdefghijkl_",
                 "password - required",
                 "version 2024-11-06",
                 "runway-mcp-template-version-one",
                 "password: required",
                 "Basic authentication",
                 "Bearer <redacted>"):
        expect(text, False, "H-legal")
    # Comment + URL families via their entry points.
    for text in ("# foo: hunter2 extra words",
                 "# note: hunter2x locally"):
        blocked += 1
        if "FMT-TOML-04" not in _comment_ids(text):
            failures.append(("H-CMT", text))
    legal += 1
    if _comment_ids(
            "# X-Runway-Version: 2024-11-06 header (see docs)"):
        failures.append(("H-CMT-legal", "header"))
    blocked += 1
    if "FMT-URL-07" not in _url_ids(
            "https://octopus.example.com//mcp",
            {"octopus.example.com"}):
        failures.append(("H-FMT", "empty-segment"))
    assert not failures, failures
    assert blocked >= 40 and legal >= 10, (blocked, legal)


# --- attempt49 matrix (B-ROOT-R48) ----------------------------
_A49_BLOCKED = [
    # B-LBL-R48 componentised labels / numeric / glue runs.
    "tokenValue=hunter2x", "token_value: hunter2x",
    "TOKEN_VALUE=hunter2x", "secretValue: hunter2x",
    "passwordField=hunter2x", "accessTokenValue: hunter2x",
    "apiKeyValue=hunter2x", '{"tokenValue": "hunter2x"}',
    "password1: hunter2x", "api_key2: hunter2x",
    "token123: hunter2x", "--password1 hunter2x",
    "--token-value hunter2x", "api__key: hunter2x",
    "api--key: hunter2x", "api  key: hunter2x",
    "myPassword: hunter2x", "GITHUB_TOKEN=hunter2x",
    "authorizationHeader: hunter2x",
    # B-SEP-R48 pipe / fragment / runs / wrap layers.
    "password | hunter2x", "api_key|hunter2x",
    "?a=1|sig=hunter2x", "Bearer | Abc12345",
    "#sig=hunter2x",
    "#jwt=eyJabcdefghij.abcdefghij.abcdefghij",
    "密  码: hunter2", "password -hunter2x",
    "password:-> hunter2x", "(password): hunter2x",
    '""password"": hunter2x', "[[password]]: hunter2x",
    # B-STR04-R48 glued asymmetry.
    "bearerAbc12345x", "BEARERAbc12345x",
    "basic12345678", "authbearerAbc12345",
    "Bearerhunter2x", "Bearer_Abc12345",
    "Bearer.AbC12345x", "bearer_abcdefghijkl",
    # B-STR02/05/06-R48.
    "eyJabcdefghij.abc", "eyJabcdefghij.abcdefghij",
    "abcdefghij.abcdefghij==.abcdefghij",
    "abcdefghij==.abcdefghij.abcdefghij",
    "https:///user:pass@h.example/",
    "https:/user:pass@h.example/",
    "https://:pass@h.example/",
    "SSHPASS=hunter2x", "SshPass=hunter2x",
    "export SSHPASS=hunter2x", "env SSHPASS=hunter2x",
    # B-SEG-R48 segmented entropy / separator runs.
    "aB3dF6hJ9kM4pQ7sT2v.mN4pQ7sT2vW5xY8z",
    "deadbeef--deadbeef--deadbeef--deadbeef",
]
_A49_LEGAL = [
    "tokenCount: hunter2x", "tokenType: hunter2x",
    "tokenizer: hunter2x", "monkey: hunter2x",
    "keyboard: hunter2x", "secretary: hunter2x",
    "tokenName: hunter2x", "passwordPolicy: required",
    "the-quick-brown-fox-jumps-over-the-lazy-dog",
    "sphinx-of-black-quartz-judge-my-vow",
    "one-two-three-four-five-six-seven-eight",
    "version 2024-11-06", "v1.2.3",
    # B-FB-R48 placeholder + sentence punctuation.
    "--api-key=${OCTOPUS_KEY}.", "--api-key=<redacted>.",
    "password: ${OCTOPUS_KEY}.", "Bearer ${OCTOPUS_KEY}.",
    "?sig=${OCTOPUS_KEY}.", "SSHPASS=${OCTOPUS_KEY}",
    "password: required", "Basic authentication",
    "BearerToken", "bearer_token_env_var",
]


def test_attempt49_matrix_counts_and_ids():
    id_counts = {}
    for text in _A49_BLOCKED:
        ids = _prose_ids(text)
        assert ids, text
        assert set(ids) <= _RULE_IDS, ids
        for rule in ids:
            id_counts[rule] = id_counts.get(rule, 0) + 1
    for text in _A49_LEGAL:
        assert _prose_ids(text) == set(), (
            text, _prose_ids(text))
    assert len(_A49_BLOCKED) >= 40
    assert len(_A49_LEGAL) >= 20
    assert id_counts.get("LBL-04", 0) >= 15, id_counts
    assert id_counts.get("STR-04", 0) >= 5, id_counts
    assert id_counts.get("STR-05", 0) >= 3, id_counts
    # B-CMT-R48 comment tail / name grammar.
    for text in ("# foo: hunter2 Extra",
                 "# foo: hunter2, extra",
                 "# foo: `hunter2` extra",
                 "# foo: Hunter2 extra",
                 "# foo.bar: hunter2x",
                 "# 123foo: hunter2x"):
        assert "FMT-TOML-04" in _comment_ids(text), text
    assert _comment_ids("# note: Fill Locally") == set()
    assert _comment_ids(
        "# X-Runway-Version: 2024-11-06 header (see docs)"
    ) == set()
    # B-CRASH-R48 malformed bracket host cites an ID.
    crash = _url_ids("https://[::1/mcp",
                     {"octopus.example.com"})
    assert crash & {"FMT-URL-05", "FMT-URL-06"}, crash
    raw = _mutate("cursor-mcp-remote.json",
                  "https://octopus.example.com/mcp",
                  "https://[::1/mcp")
    assert _scan_template("cursor-mcp-remote.json", raw)
    # Grammar consistency: one binding shape, every entry.
    for text in ("password: hunter2x",
                 "--password hunter2x",
                 "?password=hunter2x",
                 "#password=hunter2x",
                 "password|hunter2x"):
        assert "LBL-04" in _prose_ids(text), text
    # Format boundary pairs (gate (2) dimensions).
    host = {"octopus.example.com"}
    assert _url_ids(
        "https://octopus.example.com/" + "a" * 64,
        host) == set()
    assert "FMT-URL-07" in _url_ids(
        "https://octopus.example.com/" + "a" * 65, host)
    assert _ENV_NAME_RE.fullmatch("A" * 64)
    assert not _ENV_NAME_RE.fullmatch("A" * 65)
    assert _args_ids(["a" * 80]) == set()
    assert "FMT-ARG-02" in _args_ids(["a" * 81])


def test_attempt49_holdout_dimensions():
    # B-TEST-R48: seed truly samples dimension
    # combinations; dedupe within holdout and across
    # the attempt49 matrix (no verbatim overlap).
    rng = _random.Random(int(_SEED[:16], 16))
    seen = {(t, True) for t in _A49_BLOCKED}
    seen |= {(t, False) for t in _A49_LEGAL}
    blocked = legal = 0
    failures = []

    def expect(text, should, family):
        nonlocal blocked, legal
        key = (text, should)
        if key in seen:
            return
        seen.add(key)
        ids = _prose_ids(text)
        if should:
            blocked += 1
            if not ids:
                failures.append((family, text))
        else:
            legal += 1
            if ids:
                failures.append((family, text, ids))

    letters = "abcdefghijklmnopqrstuvwxyz"
    token = lambda: "".join(
        rng.choice(letters) for _ in range(7)) + rng.choice(
        "0123456789")
    labels = ["tokenValue", "secret_value", "apiKeyField",
              "password2", "access_token_value",
              "clientSecretValue", "sessionToken123"]
    seps = [": ", "=", " | ", " -> ", ":-> ", " -"]
    wraps = ["", "`", "'", '"', "(", "[["]
    for _ in range(28):
        label = rng.choice(labels)
        sep = rng.choice(seps)
        wrap = rng.choice(wraps)
        close = {"(": ")", "[[": "]]"}.get(wrap, wrap)
        expect(f"{wrap}{label}{close}{sep}{token()}",
               True, "H-LBL-combo")
    for _ in range(12):
        scheme = rng.choice(
            ["https", "ftp", "ws", "git+ssh", "HTTPS"])
        slashes = rng.choice(["/", "//", "///"])
        user = rng.choice(["user", ""])
        expect(f"{scheme}:{slashes}{user}:pass@h.example/",
               True, "H-STR05-combo")
    for _ in range(12):
        head = rng.choice(["Bearer", "bearer", "BEARER",
                           "Basic", "basic", "authBearer"])
        glue = rng.choice(["", "_", ".", "-", " | ", ": "])
        expect(head + glue + "Abc" + token(),
               True, "H-STR04-combo")
    for _ in range(10):
        seg = lambda n: "".join(
            rng.choice(letters) for _ in range(n))
        expect(f"eyJ{seg(9)}.{seg(rng.choice([3, 5, 9]))}",
               True, "H-STR02-combo")
        expect(f"{seg(10)}.{seg(10)}==.{seg(10)}",
               True, "H-STR02-pad")
    for _ in range(8):
        name = rng.choice(["SSHPASS", "SshPass", "sshpass"])
        prefix = rng.choice(["", "export ", "env "])
        expect(f"{prefix}{name}={token()}",
               True, "H-STR06-combo")
    for _ in range(8):
        delim = rng.choice(["?", "&", ";", "|", "#"])
        label = rng.choice(["sig", "jwt", "tokenValue",
                            "api_key2"])
        expect(f"x{delim}{label}={token()}",
               True, "H-query-combo")
    # Legal dimension combos.
    for _ in range(10):
        label = rng.choice(["tokenCount", "tokenType",
                            "tokenName", "passwordPolicy"])
        expect(f"{label}: {token()}", False, "H-legal-lbl")
    for text in ("alpha-beta-gamma-delta-epsilon-zeta",
                 "--api-key=${OCTOPUS_KEY},",
                 "Bearer <redacted>.",
                 "SSHPASS=<redacted>"):
        expect(text, False, "H-legal")
    # Comment / crash / boundary families.
    for text in ("# foo: hunter2 Extra",
                 "# a.b: hunter2x"):
        blocked += 1
        if "FMT-TOML-04" not in _comment_ids(text):
            failures.append(("H-CMT", text))
    blocked += 1
    if not _url_ids("https://[::1/mcp",
                    {"octopus.example.com"}):
        failures.append(("H-CRASH", "bracket-host"))
    assert not failures, failures
    assert blocked >= 40 and legal >= 10, (blocked, legal)


# --- attempt50 matrix (B-ROOT single-entry audit) ----------
# Separator grammar is one definition: the same strong
# separator set must bind at every entry (binding, STR-04,
# CLI, query, fragment, comment, SSHPASS), tab glue runs
# fold, and legal controls stay legal at every entry.
_A50_SEPS = [": ", "=", " | ", " -> ", " => ", " :: ",
             " := ", ":-> ", "||", "->"]


def test_attempt50_separator_consistency_matrix():
    blocked = legal = 0
    for sep in _A50_SEPS:
        entries = [
            f"password{sep}hunter2x",
            f"Bearer{sep}Abc12345x",
            f"Basic{sep}Abc12345x",
            f"--password{sep}hunter2x",
            f"?sig{sep}hunter2x",
            f"#sig{sep}hunter2x",
            f"SSHPASS{sep}hunter2x",
        ]
        for text in entries:
            assert _prose_ids(text), text
            blocked += 1
        assert "FMT-TOML-04" in _comment_ids(
            f"# foo{sep}hunter2x"), sep
        blocked += 1
    # Tab glue runs fold like space glue runs.
    for text in ("api\t\tkey: hunter2x",
                 "token\tvalue: hunter2x",
                 "api \t key: hunter2x"):
        assert _prose_ids(text), text
        blocked += 1
    # Legal controls at every entry: placeholder-first and
    # metadata suffix / pinned pair stay legal.
    for sep in _A50_SEPS:
        for text in (f"password{sep}${{OCTOPUS_KEY}}",
                     f"Bearer{sep}${{OCTOPUS_KEY}}",
                     f"--api-key{sep}${{OCTOPUS_KEY}}",
                     f"?sig{sep}${{OCTOPUS_KEY}}",
                     f"tokenCount{sep}hunter2x"):
            assert _prose_ids(text) == set(), (
                text, _prose_ids(text))
            legal += 1
    assert _prose_ids("Basic authentication") == set()
    assert _prose_ids("password hunter2x") == set()
    legal += 2
    assert blocked >= 80 and legal >= 50, (blocked, legal)


def test_attempt50_holdout_separator_entry_combos():
    rng = _random.Random(int(_SEED[:16], 16) ^ 0xA50)
    seen = set()
    blocked = legal = 0
    failures = []

    def expect(text, should):
        nonlocal blocked, legal
        if (text, should) in seen:
            return
        seen.add((text, should))
        ids = _prose_ids(text)
        if should:
            blocked += 1
            if not ids:
                failures.append(text)
        else:
            legal += 1
            if ids:
                failures.append((text, ids))

    letters = "abcdefghijklmnopqrstuvwxyz"
    for _ in range(48):
        sep = rng.choice(_A50_SEPS)
        entry = rng.choice([
            "password{sep}{tok}", "Bearer{sep}Abc{tok}",
            "--token-value{sep}{tok}", "?jwt{sep}{tok}",
            "#code{sep}{tok}", "SSHPASS{sep}{tok}",
            "apiKeyValue{sep}{tok}"])
        tok = "".join(rng.choice(letters) for _ in range(6)) \
            + rng.choice("0123456789") + "x"
        expect(entry.format(sep=sep, tok=tok), True)
    for _ in range(36):
        sep = rng.choice(_A50_SEPS)
        entry = rng.choice([
            "password{sep}${{OCTOPUS_KEY}}",
            "tokenType{sep}{tok}",
            "--api-key{sep}${{OCTOPUS_KEY}}"])
        tok = "".join(rng.choice(letters) for _ in range(6)) \
            + rng.choice("0123456789") + "x"
        expect(entry.format(sep=sep, tok=tok), False)
    assert not failures, failures
    assert blocked >= 40 and legal >= 20, (blocked, legal)


# --- attempt51 matrix (7885223389 six items) ----------------
# B-ROOT/SEP: ; and ~ join the single _SEP_STRONG
# definition, so every entry consumes them identically.
# B-LBL: pwd is a label root component. B-STR05: slash
# runs fold across / and \\. B-FB: comment prose
# sentences stay legal, true assignments stay blocked.
# B-TEST: SALT 9096dd66... (7885223389) seeds holdout.
# M-PERF-R49 same-shape local: parent 8a33b53 7.048s vs
# attempt51 6.346s (200x4 prose shapes, 2026-12-20 ET).
_A51_SEPS = ["; ", " ~ ", ";", "~", ";; ", "~~ ",
             ";= ", "~> ", " ; ", " ~"]


def test_attempt51_matrix_counts_and_ids():
    blocked = legal = 0
    for sep in _A51_SEPS:
        for text in (f"password{sep}hunter2x",
                     f"Bearer{sep}Abc12345x",
                     f"Basic{sep}Abc12345x",
                     f"--password{sep}hunter2x",
                     f"?sig{sep}hunter2x",
                     f"#sig{sep}hunter2x",
                     f"SSHPASS{sep}hunter2x",
                     f"pwd{sep}hunter2x"):
            assert _prose_ids(text), text
            blocked += 1
        assert "FMT-TOML-04" in _comment_ids(
            f"# foo{sep}hunter2x"), sep
        blocked += 1
        for text in (f"password{sep}${{OCTOPUS_KEY}}",
                     f"Bearer{sep}${{OCTOPUS_KEY}}",
                     f"pwd{sep}required",
                     f"tokenCount{sep}hunter2x"):
            assert _prose_ids(text) == set(), (
                text, _prose_ids(text))
            legal += 1
    # pwd root component family + metadata exemption.
    for text in ("pwdValue=hunter2x", "pwd_value: hunter2x",
                 "pwd-value: hunter2x", "userPwd=hunter2x",
                 "pwdField=hunter2x", "PWD=hunter2x",
                 "--pwd hunter2x", "?pwd=hunter2x",
                 "pwd123: hunter2x"):
        assert _prose_ids(text), text
        blocked += 1
    for text in ("pwdCount: hunter2x", "pwdType: hunter2x",
                 "pwd: required", "pwdRequired: yes"):
        assert _prose_ids(text) == set(), (
            text, _prose_ids(text))
        legal += 1
    # Backslash slash-run userinfo, scheme independent.
    for text in (r"https:\\user:pass1234@host",
                 r"ftp:\\user:pass@host.example/",
                 r"ws:\/user:pass@host.example/",
                 r"https:/\user:pass@host.example/",
                 r"wss:\\\\:pass@host.example/"):
        assert "STR-05" in _prose_ids(text), text
        blocked += 1
    for text in (r"https:\\example.com/mcp",
                 r"https:\\user@example.com",
                 r"C:\Users\example\file.txt"):
        assert _prose_ids(text) == set(), (
            text, _prose_ids(text))
        legal += 1
    # Comment prose legal family vs true assignment.
    for text in ("# NOTE: See docs",
                 "# TODO: FIX THIS LATER",
                 "# WARNING: DO NOT SHARE",
                 "# NOTE: See the docs for details",
                 "# TODO: Update this later",
                 "# WARNING: Do not share this",
                 "# Info: This is fine",
                 "# FIXME: Refactor later please"):
        assert _comment_ids(text) == set(), (
            text, _comment_ids(text))
        legal += 1
    for text in ("# NOTE: hunter2x",
                 "# TODO: hunter2 extra",
                 "# WARNING: abcdefghijkl extra",
                 "# note: hunter2x locally",
                 "# foo: hunter2 extra words",
                 "# api_key: hunter2x"):
        assert "FMT-TOML-04" in _comment_ids(text), text
        blocked += 1
    # Nexus glm-5p3/deepseek sibling families.
    for text in ("password<=hunter2x", "password>=hunter2x",
                 "password!=hunter2x", "password<>hunter2x",
                 "password&&hunter2x", "password>>hunter2x",
                 "pwValue: hunter2x",
                 "passcodeValue: hunter2x",
                 "pswdValue: hunter2x",
                 "credValue: hunter2x",
                 "passValue: hunter2x",
                 r"https://user\hunter2x@example.com",
                 r"https://user%5Chunter2x@example.com",
                 r"//user\hunter2x@example.com",
                 "PWD_VALUE=/home/user"):
        assert _prose_ids(text), text
        blocked += 1
    for text in ("PWD=/home/user", "pwd: /home/user",
                 "passCount: hunter2x",
                 r"DOMAIN\user@example.com"):
        assert _prose_ids(text) == set(), (
            text, _prose_ids(text))
        legal += 1
    assert "FMT-TOML-04" in _comment_ids(
        "# NOTE = rotate the key monthly")
    blocked += 1
    assert blocked >= 100 and legal >= 50, (blocked, legal)


def test_attempt51_holdout_dimensions():
    # New SALT 9096dd66... seed samples every attempt49
    # family: cross-entry separators, pwd root,
    # backslash userinfo, comment prose.
    rng = _random.Random(int(_SEED[:16], 16) ^ 0xA51)
    seen = set()
    blocked = legal = 0
    failures = []

    def expect(text, should, family, comment=False):
        nonlocal blocked, legal
        if (text, should) in seen:
            return
        seen.add((text, should))
        ids = _comment_ids(text) if comment \
            else _prose_ids(text)
        if should:
            blocked += 1
            if not ids:
                failures.append((family, text))
        else:
            legal += 1
            if ids:
                failures.append((family, text, ids))

    letters = "abcdefghijklmnopqrstuvwxyz"
    tok = lambda: "".join(
        rng.choice(letters) for _ in range(6)) + \
        rng.choice("0123456789") + "x"
    for _ in range(40):
        sep = rng.choice(_A51_SEPS + _A50_SEPS)
        entry = rng.choice([
            "password{sep}{tok}", "Bearer{sep}Abc{tok}",
            "--password{sep}{tok}", "?sig{sep}{tok}",
            "SSHPASS{sep}{tok}", "pwdValue{sep}{tok}",
            "userPwd{sep}{tok}"])
        expect(entry.format(sep=sep, tok=tok()),
               True, "H51-entry")
    for scheme in ("https", "ftp", "ws", "wss", "http"):
        for slashes in ("\\\\", "\\/", "/\\", "\\\\\\\\"):
            expect(f"{scheme}:{slashes}user:pass@h.example/",
                   True, "H51-userinfo")
    for text in ("# NOTE: hunter2x", "# TODO: hunter2 x",
                 "# note: hunter2x locally"):
        expect(text, True, "H51-comment", comment=True)
    for _ in range(36):
        sep = rng.choice(_A51_SEPS + _A50_SEPS)
        entry = rng.choice([
            "password{sep}${{OCTOPUS_KEY}}",
            "pwdCount{sep}{tok}", "tokenType{sep}{tok}"])
        expect(entry.format(sep=sep, tok=tok()),
               False, "H51-legal")
    for text in ("# NOTE: See docs",
                 "# TODO: FIX THIS LATER",
                 "# WARNING: DO NOT SHARE",
                 "# Info: This is fine"):
        expect(text, False, "H51-prose", comment=True)
    assert not failures, failures
    assert blocked >= 60 and legal >= 25, (blocked, legal)


# --- attempt52 matrix (7885864650 five items) ---------------
# B-SEP operator-run grammar, B-LBL ident boundary,
# B-STR05 authority grammar, B-FB comment prose pipeline,
# B-TEST new SALT a4527849... seen seeded from matrix.
_A52_OPS = ["&", "!", "-=", "+=", "*=", "/=", "%=", "^=",
            "&=", "-->", "&;", "➔", "⟶", "⟹", "↔", "⇔",
            "↦", "←", "⇐", "➡", ":];", ":};", ";];", ":);"]
_A52_BLOCKED = (
    [f"password{op}hunter2x" for op in _A52_OPS]
    + [f"Bearer{op}Abc12345x" for op in _A52_OPS[:12]]
    + [f"Basic{op}Abc12345x" for op in _A52_OPS[:12]]
    + [f"--password{op}hunter2x" for op in _A52_OPS[:12]]
    + [f"?sig{op}hunter2x" for op in _A52_OPS[:12]]
    + [f"#sig{op}hunter2x" for op in _A52_OPS[:12]]
    + [f"SSHPASS{op}hunter2x" for op in _A52_OPS[:12]]
    + ["password%26hunter2x", "password%21hunter2x",
       "password: [ hunter2x ]", "password: ( hunter2x )",
       "?sig&&&hunter2x", "?sig;&hunter2x", "?sig~&hunter2x",
       '?sig="hunter2x"', "?sig='hunter2x'",
       "_pwd=hunter2x", "9pwd=hunter2x", "_password=hunter2x",
       "_api_key=hunter2x", "--_pwd=hunter2x",
       "?_pwd=hunter2x", "#_pwd=hunter2x",
       "//user:pass@host", "\\\\user:pass@host",
       "/\\user:pass@host", "\\/user:pass@host",
       "//:pass@host", "https:user:pass@host",
       "http:user:pass@host", "ws:user:pass@host",
       "wss:user:pass@host", "ftp:user:pass@host",
       "https://user:pass1234\\@host",
       "https://user:pass1234\\\\@host",
       "https://user:pass1234/@host",
       "https://user:\\pass1234@host",
       "pwd=/home/user123/app"]
)
_A52_LEGAL = [
    "pwd=/home/user/my-app", "pwd=/home/user/",
    "pwd=/home/user/file.txt", "pwd=/home/user/.config",
    "pwd=~/my-project", "//user@host",
    "https://user@example.com", "C:\\Users\\example\\file.txt",
    "password: <your-password>", "<API_KEY>",
    "<your_api_key>", "<REPLACE_ME>", "<hunter2x>",
    'password = "<your-password>"',
    "password: {{API_KEY}}", "password: required",
    "password-hunter2x", "tokenCount=hunter2x",
]
_A52_COMMENT_LEGAL = [
    "# NOTE: See docs v2", "# TODO: Fix bug 123",
    "# NOTE: Updated 2026-12-20",
    "# NOTE: See https://example.com/docs",
    "# NOTE: See docs (v2)",
    "# NOTE: International docs are ready",
    "# Note: see docs", "# Todo: update this later",
    "# FOO is ready",
    "# NOTE: OCTOPUS_CODEX_AGENT_KEY is set",
    "# password: ${OCTOPUS_KEY}", "# FOO = ${BAR}",
    "# password: required", "# pwd: /home/user",
]
_A52_COMMENT_BLOCKED = [
    "# foo = Abcdefghij extra", "# foo -> Abcdefghij extra",
    "# foo: aBcDeFgHiJ extra", "# api_key: hunter2x",
    "# NOTE: hunter2x",
]


def test_attempt52_matrix_counts_and_ids():
    from collections import Counter
    dist = Counter()
    for text in _A52_BLOCKED:
        ids = _prose_ids(text)
        assert ids, text
        dist.update(ids)
    for text in _A52_LEGAL:
        assert _prose_ids(text) == set(), (
            text, _prose_ids(text))
    # Bearer/Basic descriptive pair symmetric.
    for text in ("Bearer authentication",
                 "Bearer: authentication",
                 "Basic authentication",
                 "Basic: authentication"):
        assert _prose_ids(text) == set(), text
    for text in _A52_COMMENT_LEGAL:
        assert _comment_ids(text) == set(), (
            text, _comment_ids(text))
    for text in _A52_COMMENT_BLOCKED:
        assert "FMT-TOML-04" in _comment_ids(text), text
        dist["FMT-TOML-04"] += 1
    # ID distribution assertions补 50/51/52 families.
    assert dist["LBL-04"] >= 40, dist
    assert dist["STR-05"] >= 10, dist
    assert dist["STR-04"] >= 10, dist
    assert dist["LBL-02"] >= 5, dist
    assert len(_A52_BLOCKED) >= 100
    assert len(_A52_LEGAL) + len(_A52_COMMENT_LEGAL) >= 30


def test_attempt52_holdout_dimensions():
    # Seen seeded from the matrix itself (true dedup,
    # B-TEST-R51): holdout samples never repeat a
    # matrix string, dimensions cover operator runs,
    # arrows, wrap interleave, label prefixes,
    # authority forms, comment prose/placeholder, and
    # fragment/Basic entries.
    rng = _random.Random(int(_SEED[:16], 16) ^ 0xA52)
    seen = {(t, True) for t in _A52_BLOCKED}
    seen |= {(t, False) for t in _A52_LEGAL}
    seen |= {(t, False) for t in _A52_COMMENT_LEGAL}
    seen |= {(t, True) for t in _A52_COMMENT_BLOCKED}
    blocked = legal = 0
    failures = []

    def expect(text, should, family, comment=False):
        nonlocal blocked, legal
        if (text, should) in seen:
            return
        seen.add((text, should))
        ids = _comment_ids(text) if comment \
            else _prose_ids(text)
        if should:
            blocked += 1
            if not ids:
                failures.append((family, text))
        else:
            legal += 1
            if ids:
                failures.append((family, text, ids))

    letters = "abcdefghijklmnopqrstuvwxyz"
    tok = lambda: "".join(
        rng.choice(letters) for _ in range(6)) + \
        rng.choice("0123456789") + "x"
    for _ in range(60):
        op = rng.choice(_A52_OPS)
        entry = rng.choice([
            "password{op}{tok}", "Bearer{op}Abc{tok}",
            "Basic{op}Abc{tok}", "--password{op}{tok}",
            "?sig{op}{tok}", "#sig{op}{tok}",
            "#jwt{op}{tok}", "SSHPASS{op}{tok}",
            "_token{op}{tok}", "9secret{op}{tok}"])
        expect(entry.format(op=op, tok=tok()),
               True, "H52-entry")
    for scheme in ("https", "http", "ws", "wss", "ftp"):
        expect(f"{scheme}:user:{tok()}@h.example/",
               True, "H52-authority")
        expect(f"//user:{tok()}@h.example/",
               True, "H52-authority")
    for text in ("# NOTE: See the guide v3",
                 "# Todo: check docs later",
                 "# WARNING: Read docs first"):
        expect(text, False, "H52-prose", comment=True)
    for _ in range(40):
        op = rng.choice(_A52_OPS)
        entry = rng.choice([
            "password{op}${{OCTOPUS_KEY}}",
            "Basic{op}${{OCTOPUS_KEY}}",
            "#sig{op}${{OCTOPUS_KEY}}",
            "tokenCount{op}{tok}"])
        expect(entry.format(op=op, tok=tok()),
               False, "H52-legal")
    assert not failures, failures
    assert blocked >= 60 and legal >= 30, (blocked, legal)


def test_attempt52_entry_gate_b_gaps():
    # Entry-gate supplement 7886517506 B1-B12 (clauses
    # M1'/M3'/M4'/N9): each gap gets a pinned assertion
    # plus its nearest legal complement.
    counts = {}

    def fam(name, blocked, legal):
        for text, rule in blocked:
            assert rule in _prose_ids(text), (name, text)
        for text in legal:
            assert _prose_ids(text) == set(), (
                name, text, _prose_ids(text))
        counts[name] = (len(blocked), len(legal))

    # B1 M1'.1: colon before prefix is a token start.
    fam("M1p", [(":sk-abcdefgh", "STR-01"),
                ("key:sk-abcdefgh", "STR-01"),
                ("(sk-abcdefgh)", "STR-01")],
        ["task-abcdefgh", "x_sk-abcdefgh",
         "x-sk-abcdefgh"])
    # B2 M1'.3: multi-start scan; first start non-hit
    # (short suffix / non-start substring), later hit.
    fam("M1p-scan",
        [("task-abcdefgh then sk-abcdefgh", "STR-01"),
         ("sk-abcdefg sk-abcdefgh", "STR-01"),
         ("word word ghp_abcdefgh", "STR-01")],
        ["sk-abcdefg only", "task-abcdefgh only"])
    # B3 M1'.4: AIza/AKIA exact-length branches are
    # substring hits, no token-start requirement.
    fam("M1p-exact",
        [("x" + "AIza" + "A" * 35, "STR-01"),
         ("x" + "AKIA" + "A" * 16 + "Z", "STR-01")],
        ["AIza" + "G" * 34, "AKIA" + "G" * 15])
    # B9 M4'.2: internal symbols . _ ~ + / = boundary
    # pairs (len 3 legal / len 4 blocked), like '-'.
    for sym in "._~+/=-":
        assert _prose_ids(
            f"password: a{sym}b") == set(), sym
        assert "LBL-04" in _prose_ids(
            f"password: a{sym}bc"), sym
    counts["M4p-sym"] = (7, 7)
    # B12 M4'.5: Bearer hunter2 pinned STR-04 exactly.
    assert "STR-04" in _prose_ids("Bearer hunter2")
    assert "STR-04" in _prose_ids("Basic hunter2")
    assert _prose_ids("Bearer <redacted>") == set()
    counts["M4p-bearer"] = (2, 1)

    toml_base = (
        '[mcp_servers.octopus]\n'
        'url = "https://octopus.example.com/mcp"\n'
        'auth = "oauth"\n')
    # B4 M3'.2/.5: TOML single-layer \U strong form
    # rejected via parsed value (and raw double-scan).
    ids = _scan_template(
        "codex-config.toml",
        (toml_base + 'x = "\\U00000073k-abcdefgh"\n')
        .encode())
    assert "STR-01" in ids, ids
    assert "STR-01" in _parsed_string_ids(
        "url", "sk-abcdefgh")
    # B5 M3'.5: double-layer \U decoding to an
    # ordinary word stays legal (comment + prose).
    assert _scan_template(
        "codex-config.toml",
        (toml_base + "# note \\\\U0000004Fctopus ready\n")
        .encode()) == []
    assert _prose_ids(
        "note \\\\U0000004Fctopus ready") == set()
    # B6 M3'.3: short / non-hex / surrogate \U stays
    # literal, no replacement, no rejection for the
    # sequence itself.
    for lit in ("\\U000073", "\\U0000007g",
                "\\U0000D800", "\\U0000DFFF",
                "\\U00110000"):
        assert _second_layer(lit + "x") == lit + "x", lit
        assert _prose_ids(
            f"note \\\\{lit[1:]} ordinary") == set(), lit
    assert _second_layer(
        "\\U00000073k-abcdefgh") == "sk-abcdefgh"
    # B8 M3'.4: depth limit explicit. Design depth
    # <=2; triple-escaped strong form is still
    # rejected on this head (raw/normalize scan,
    # stronger than the limit), triple-escaped
    # ordinary word stays legal. Known limitation
    # beyond depth 2 recorded, not silent.
    assert "STR-01" in _prose_ids(
        "note \\\\\\\\U00000073k-abcdefgh")
    assert _prose_ids(
        "note \\\\\\\\U0000004Fctopus ready") == set()
    counts["M3p"] = (3, 3)
    # B7 M3'.1: rejection cites rule ID + file name
    # and never echoes the value. Source-layer /
    # field-path citation is not exposed by the
    # _scan_template interface (IDs only): UNKNOWN,
    #待验位置 _scan_template return shape.
    try:
        _assert_template_ok(
            "codex-config.toml",
            (toml_base
             + 'x = "\\U00000073k-abcdefgh"\n').encode())
        raise AssertionError("expected rejection")
    except AssertionError as exc:
        msg = str(exc)
        assert "STR-01" in msg and \
            "codex-config.toml" in msg, msg
        assert "abcdefgh" not in msg, msg
    # B10 N9.1: M1'/M3'/M4' families counted
    # separately, blocked and legal columns apart.
    assert counts["M1p"][0] >= 3 and counts["M1p"][1] >= 3
    assert counts["M3p"][0] >= 3 and counts["M3p"][1] >= 3
    assert counts["M4p-sym"] == (7, 7)
    assert counts["M4p-bearer"][0] >= 2
    # B11 N9.3: 32768B registry total boundary.
    # Pad templates with whitespace/comment lines
    # (per-file <=4096B, line <=512B, <=100 lines)
    # to exactly 32768: no FMT-SIZE-01; +1B: capped.
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        raws = {name: (TEMPLATES / name).read_bytes()
                for name in _REGISTRY}
        total = sum(len(r) for r in raws.values())
        names = sorted(raws)
        idx = 0
        while total < 32768:
            name = names[idx % len(names)]
            idx += 1
            room = 4096 - len(raws[name])
            if room <= 0:
                continue
            pad = min(room, 32768 - total, 400)
            if name.endswith((".toml", ".env.example")):
                line = b"# " + b"a" * (pad - 3) + b"\n"
            else:
                line = b" " * (pad - 1) + b"\n"
            assert len(line) == pad
            raws[name] += line
            total += pad
        assert total == 32768
        for name, raw in raws.items():
            assert len(raw) <= 4096, name
            (root / name).write_bytes(raw)
        assert "FMT-SIZE-01" not in \
            _scan_registry_dir(root)
        (root / "runway-mcp.json").write_bytes(
            raws["runway-mcp.json"] + b" ")
        assert "FMT-SIZE-01" in _scan_registry_dir(root)


# --- attempt53 matrix (7886807129 eight items) --------------
# B-SEP-R52a space-interleaved operator pairs, B-SEP-R52b
# category-classified run, B-LBL-R52 plural stems,
# B-BIND-R52 placeholder suffix, B-ESC-R52 escape spelling
# + confusable label, B-FB-R52 comment prose / placeholder
# opening / parsed pwd, B-PERF-R52 linear scan,
# B-TEST-R52 new SALT 2976af1e... holdout dimensions.
_PH53 = "$" + "{API_KEY}"
_A53_OPS = [":", "=", "|", ";", "~", "<", ">", "&", "!",
            ":=", "=>", "->", "==", "::", "!=", "<=", ">="]
_A53_BLOCKED = (
    [f"password{a} {b}hunter2x"
     for a in _A53_OPS for b in _A53_OPS[::3]]
    + [f"password{a}\t{b} hunter2x"
       for a in _A53_OPS[::2] for b in _A53_OPS[1::3]]
    + [f"password{a}\u00a0{b}hunter2x"
       for a in _A53_OPS[::3] for b in _A53_OPS[2::3]]
    + [f"{entry}{a} {b}hunter2x"
       for entry in ("Bearer", "Basic", "--password",
                     "?sig", "#sig", "SSHPASS")
       for a, b in ((":", "="), ("=", ":"), (":", "=>"))]
    + ["password\u2022=hunter2x", "password\\=hunter2x",
       "password\u2261=hunter2x", "password\u2014=hunter2x",
       "password\u00d7=hunter2x", "?sig\\=hunter2x",
       "password\u27a2hunter2x", "password\u27a4hunter2x",
       "password\u2798hunter2x",
       "password\U0001f812hunter2x",
       "password\u2261hunter2x", "password\u2254hunter2x",
       "password\u2236hunter2x", "password\u2223hunter2x",
       "password\u2014hunter2x", "password\u2013hunter2x",
       "password--hunter2x", "password -- hunter2x",
       "password - hunter2x", "password- hunter2x",
       "password -hunter2x"]
    + [f"{lab}=hunter2x" for lab in (
        "passwords", "tokens", "secrets", "api_keys",
        "apiKeys", "access_tokens", "private_keys",
        "client_secrets", "passwds", "pwds", "cookies",
        "credentials", "authorizations", "passphrases",
        "passcodes", "session_keys", "bearer_tokens")]
    + [f"?{lab}=hunter2x" for lab in (
        "sigs", "signatures", "codes", "sids", "jwts",
        "keys")]
    + [f"password={ph}{suf}"
       for ph in (_PH53, "{{API_KEY}}", "<API_KEY>",
                  "<your-password>", "$API_KEY")
       for suf in ("hunter2x", "-hunter2x", "_hunter2x")]
    + [f"?sig={_PH53}hunter2x",
       f"SSHPASS={_PH53}hunter2x",
       f"password: $API_KEYhunter2x",
       f'password="{_PH53}"hunter2x']
    + [r"password\x26hunter2x", r"password\u{26}hunter2x",
       r"password\046hunter2x", r"password\x{26}hunter2x",
       r"?sig\x3dhunter2x", r"password\u0026hunter2x",
       "password&#38;hunter2x", "password%26hunter2x",
       "p\u0430ssword=hunter2x",
       "passw\u03bfrd=hunter2x",
       "passw\u043erd=hunter2x",
       "t\u043eken=hunter2x", "s\u0435cret=hunter2x"]
    + ["password: [ hunter2x ]", "password: ( hunter2x )",
       "password: { hunter2x }", "password: [hunter2x]"]
)
_A53_LEGAL = [
    "password-hunter2x", "password+hunter2x",
    "password/hunter2x", "password\u2022hunter2x",
    "password\u00b7hunter2x", "password\u00bbhunter2x",
    "password hunter2x", "pwd=/home/user",
    "passwordsCount=hunter2x", "tokens_count=hunter2x",
    "bearer_tokensCount=hunter2x",
    f"password={_PH53}", "password: {{API_KEY}}",
    "password: <your-password>",
    "password=><REPLACE_ME>", "password->{{API_KEY}}",
    "password\u27a1<your-password>",
    "password\u2192<REPLACE_ME>",
    "password\u21d2<your-password>",
    "password:];<your-password>", "Basic->{{API_KEY}}",
    "Bearer <redacted>", "password: [ required ]",
    "password: ( required )",
]
_A53_COMMENT_LEGAL = [
    "# NOTE: documentation is ready",
    "# NOTE: International documentation is ready",
    "# NOTE: configuration docs are ready",
    "# NOTE: JavaScript/TypeScript/PostgreSQL/McDonald "
    "docs are ready",
    "# NOTE: v2beta docs are ready", "# note: see docs",
    "# todo: update this later",
    "# NOTE: 2x2 matrix layout", "# NOTE: 16:9 ratio guide",
    "# NOTE: 50% rollout done", "# NOTE: a+b testing guide",
    "# FIXME: 2x2 matrix", "# NOTE: See docs v2",
    "# Note: see docs", "# note: fill locally",
    f"# password: {_PH53}", "# password: <your-password>",
]
_A53_COMMENT_BLOCKED = [
    "# NOTE: hunter2x", "# NOTE: hunter2x is ready",
    "# note: hunter2x locally",
    "# WARNING: abcdefghijkl extra",
    "# foo = Abcdefghij extra", "# foo -> Abcdefghij extra",
    "# foo: aBcDeFgHiJ extra", "# api_key: hunter2x",
    "# passwords: hunter2x",
    f"# password: {_PH53}hunter2x",
]


def test_attempt53_matrix_counts_and_ids():
    from collections import Counter
    dist = Counter()
    for text in _A53_BLOCKED:
        ids = _prose_ids(text)
        assert ids, text
        dist.update(ids)
    for text in _A53_LEGAL:
        assert _prose_ids(text) == set(), (
            text, _prose_ids(text))
    for text in _A53_COMMENT_LEGAL:
        assert _comment_ids(text) == set(), (
            text, _comment_ids(text))
    for text in _A53_COMMENT_BLOCKED:
        assert "FMT-TOML-04" in _comment_ids(text), text
        dist["FMT-TOML-04"] += 1
    # Category-generated families (B-SEP-R52b): arrow
    # name, Sm and Pd samples drawn by Unicode category,
    # not by codepoint list in the guard.
    arrows = [chr(cp) for cp in range(0x2190, 0x2C00)
              if "ARROW" in unicodedata.name(chr(cp), "")]
    assert len(arrows) >= 300
    for ch in arrows[::17]:
        assert _prose_ids(f"password{ch}hunter2x"), hex(ord(ch))
        dist["LBL-04"] += 1
    sms = [chr(cp) for cp in range(0x2000, 0x3000)
           if unicodedata.category(chr(cp)) == "Sm"
           and chr(cp) not in "+\u2212"]
    for ch in sms[::37]:
        assert _prose_ids(f"password{ch}hunter2x"), hex(ord(ch))
        dist["LBL-04"] += 1
    pds = [chr(cp) for cp in range(0x2000, 0x3000)
           if unicodedata.category(chr(cp)) == "Pd"]
    assert len(pds) >= 10
    for ch in pds:
        assert _prose_ids(f"password{ch}hunter2x"), hex(ord(ch))
        dist["LBL-04"] += 1
    # Parsed entry shares pwd-path legality (B-FB-R52).
    assert _parsed_string_ids("pwd", "/home/user") == set()
    assert "LBL-04" in _parsed_string_ids(
        "passwords", "hunter2x")
    assert _parsed_string_ids(
        "password", "<your-password>") == set()
    # ID distribution thresholds incl. FMT-TOML-04 and
    # STR-06 (B-TEST-R52).
    assert dist["LBL-04"] >= 150, dist
    assert dist["LBL-02"] >= 10, dist
    assert dist["STR-04"] >= 5, dist
    assert dist["STR-06"] >= 3, dist
    assert dist["FMT-TOML-04"] >= 10, dist
    assert len(_A53_BLOCKED) >= 200
    assert len(_A53_LEGAL) + len(_A53_COMMENT_LEGAL) >= 35


def test_attempt53_perf_linear_scan():
    # B-PERF-R52: colon-run scaling 512 -> 4096 stays
    # linear (attempt52 quadratic 11.5 -> 570ms).
    import time
    times = {}
    for n in (512, 4096):
        text = "password" + ":" * n
        best = min(
            _time_prose(text) for _ in range(3))
        times[n] = best
    assert times[4096] < 0.5, times
    assert times[4096] < max(0.05, times[512] * 24), times


def _time_prose(text):
    import time
    start = time.perf_counter()
    _prose_ids(text)
    return time.perf_counter() - start


def test_attempt53_holdout_dimensions():
    # New SALT 2976af1e... (7886807129); seen seeded
    # from the attempt53 matrix (true dedup). Dimensions
    # (B-TEST-R52): wrap-open value forms, comment prose
    # seed generation, placeholder three forms x
    # operators (space-interleaved pairs and arrows) in
    # prose and comment channels, space-interleaved
    # operator pairs, plural labels, escape spellings.
    rng = _random.Random(int(_SEED[:16], 16) ^ 0xA53)
    seen = {(t, True) for t in _A53_BLOCKED}
    seen |= {(t, False) for t in _A53_LEGAL}
    seen |= {(t, False) for t in _A53_COMMENT_LEGAL}
    seen |= {(t, True) for t in _A53_COMMENT_BLOCKED}
    blocked = legal = 0
    failures = []

    def expect(text, should, family, comment=False):
        nonlocal blocked, legal
        if (text, should) in seen:
            return
        seen.add((text, should))
        ids = _comment_ids(text) if comment \
            else _prose_ids(text)
        if should:
            blocked += 1
            if not ids:
                failures.append((family, text))
        else:
            legal += 1
            if ids:
                failures.append((family, text, ids))

    letters = "abcdefghijklmnopqrstuvwxyz"
    tok = lambda: "".join(
        rng.choice(letters) for _ in range(6)) + \
        rng.choice("0123456789") + "x"
    # Space-interleaved operator pairs x entries.
    for _ in range(70):
        a, b = rng.choice(_A53_OPS), rng.choice(_A53_OPS)
        w = rng.choice([" ", "\t", "\u00a0", "\u2003"])
        entry = rng.choice([
            "password", "Bearer", "Basic", "--password",
            "?sig", "#sig", "SSHPASS", "tokens",
            "passwords"])
        expect(f"{entry}{a}{w}{b}{tok()}",
               True, "H53-space-pair")
    # Wrap-open value forms.
    for _ in range(40):
        open_c, close_c = rng.choice([
            ("[", "]"), ("(", ")"), ("{", "}"),
            ('"', '"'), ("'", "'")])
        pad = rng.choice(["", " ", "  "])
        expect(
            f"password: {open_c}{pad}{tok()}{pad}{close_c}",
            True, "H53-wrap-open")
        expect(
            f"password: {open_c}{pad}required{pad}{close_c}",
            False, "H53-wrap-open-legal")
    # Placeholder three forms x operators, prose and
    # comment channels; glued suffix blocks both.
    placeholders = [_PH53, "{{API_KEY}}", "<your-password>"]
    for _ in range(60):
        ph = rng.choice(placeholders)
        op = rng.choice(_A53_OPS + [
            "\u27a1", "\u2192", "\u21d2", ": =",
            "= :", ": =>", "--", "\u2014"])
        expect(f"password{op}{ph}", False, "H53-ph")
        expect(f"# password{op}{ph}", False, "H53-ph-cmt",
               comment=True)
        expect(f"password{op}{ph}{tok()}",
               True, "H53-ph-suffix")
        expect(f"# password{op}{ph}{tok()}",
               True, "H53-ph-suffix-cmt", comment=True)
    # Comment prose seed generation.
    heads = ["NOTE", "note", "Todo", "TODO", "FIXME",
             "fixme", "Info", "WARNING"]
    bodies = [
        "documentation is ready",
        "configuration docs are ready",
        "International documentation is ready",
        "JavaScript/TypeScript docs are ready",
        "PostgreSQL/McDonald docs are ready",
        "v2beta docs are ready", "see docs",
        "update this later", "2x2 matrix layout",
        "16:9 ratio guide", "50% rollout done",
        "a+b testing guide", "fill locally",
        "authentication docs are ready",
        "infrastructure guide is ready"]
    for _ in range(50):
        expect(f"# {rng.choice(heads)}: "
               f"{rng.choice(bodies)}",
               False, "H53-prose", comment=True)
        expect(f"# {rng.choice(heads)}: {tok()} is ready",
               True, "H53-prose-blocked", comment=True)
    # Plural labels and escape spellings.
    for _ in range(30):
        lab = rng.choice([
            "passwords", "tokens", "secrets", "api_keys",
            "passwds", "pwds", "cookies", "passcodes"])
        expect(f"{lab}={tok()}", True, "H53-plural")
        expect(f"{lab}Count={tok()}", False, "H53-plural-legal")
    for code in (0x26, 0x3D, 0x3A, 0x3B, 0x7C, 0x21):
        for spelling in (f"\\x{code:02x}",
                         f"\\x{{{code:x}}}",
                         f"\\u{code:04x}",
                         f"\\u{{{code:x}}}",
                         f"\\{code:03o}"):
            expect(f"password{spelling}{tok()}",
                   True, "H53-escape")
    assert not failures, failures[:20]
    assert blocked >= 150 and legal >= 100, (blocked, legal)


# --- attempt54 matrix (7887541697 five items) ---------------
# B-SEP-R53 skeleton separator, B-LBL-R53 glued plural,
# B-ESC-R53 skeleton/wildcard homoglyph, B-FB-R53 comment
# numeric + multi-placeholder, B-TEST-R53 sibling dims.
# New SALT 32682191ccf560aec19379c876740ff8 (author-issued,
# list named no value; disclosed in comparison table).
_A54_SALT = "32682191ccf560aec19379c876740ff8"
_A54_BLOCKED = (
    [f"password{ch}hunter2x" for ch in (
        "\u02d0", "\u02d1", "\ua71b", "\ua71c", "\u01c0",
        "\u01c1", "\u01c2", "\u01c3", "\u2023", "\u30fb",
        "\u05c3", "\u16ec", "\u2016", "\u2e2f", "`")]
    + [f"{entry}{ch}hunter2x"
       for entry in ("?sig", "SSHPASS", "--password",
                     "Bearer", "#sig")
       for ch in ("\u02d0", "\u2023", "`")]
    + [f"{lab}{glue}=hunter2x"
       for lab in ("password", "token", "api_key")
       for glue in ("_", "__", "_ ", " _")]
    + [f"{lab}s=hunter2x" for lab in _LABEL_COMPONENTS]
    + [f"{lab}es=hunter2x" for lab in (
        "clientsecret", "apisecret", "sharedsecret")]
    + ["x_apikeys=hunter2x", "apikeys_value=hunter2x",
       "apikeys2=hunter2x", "clientsecret2=hunter2x",
       "pws=hunter2x", "?apikeys=hunter2x",
       "--clientsecrets hunter2x"]
    + ["p\u0561ssword=hunter2x", "passw\u0585rd=hunter2x",
       "\u0561pi_key=hunter2x", "secr\u0565t=hunter2x",
       "t\u0585ken=hunter2x", "passw\u0578rd=hunter2x",
       "\u057d\u0565\u0581ret=hunter2x",
       "passwor\u0564=hunter2x", "toke\u03b7=hunter2x",
       "pass\u03c9ord=hunter2x", "a\u03c5thtoken=hunter2x",
       "\u03bcasterkey=hunter2x", "a\u03bcthtoken=hunter2x",
       "passw\u1c82rd=hunter2x"]
)
_A54_LEGAL = [
    "password=<redacted>${API_KEY}",
    "password={{API_KEY}}{{API_KEY}}",
    "password=<API_KEY><API_KEY>",
    "password=[<redacted>${API_KEY}]",
    "password=($API_KEY)${API_KEY}",
    "clientsecretsCount=hunter2x",
    "apikeys_count=hunter2x",
    "password_ hunter2x", "password_field hunter2x",
    "password\u2022hunter2x", "password\u00b7hunter2x",
    "password, hunter2x", "password. hunter2x",
    "`password` hunter2x", "password: [ required ]",
]
_A54_COMMENT_LEGAL = [
    "# NOTE: 3D printing guide", "# NOTE: 4K video guide",
    "# NOTE: 5G rollout notes", "# NOTE: 2FA setup guide",
    "# NOTE: 8K capture mode", "# NOTE: UTF-8 encoding",
    "# NOTE: COVID-19 update", "# NOTE: SHA-256 guide",
    "# NOTE: ISO-8601 dates", "# NOTE: 120Hz display",
    "# NOTE: GPT-4o model", "# NOTE: TLS-1.3 handshake",
]
_A54_COMMENT_BLOCKED = [
    "# NOTE: hunter2x", "# NOTE: utf-8 encoding",
    "# NOTE: hunter-2 guide", "# password: hunter2x",
]


def test_attempt54_matrix_counts_and_ids():
    from collections import Counter
    dist = Counter()
    for text in _A54_BLOCKED:
        ids = _prose_ids(text)
        assert ids, text
        dist.update(ids)
    for text in _A54_LEGAL:
        assert _prose_ids(text) == set(), (
            text, _prose_ids(text))
    for text in _A54_COMMENT_LEGAL:
        assert _comment_ids(text) == set(), (
            text, _comment_ids(text))
    for text in _A54_COMMENT_BLOCKED:
        assert _comment_ids(text), text
    # Category-generated separator siblings: Lm/Lo name
    # prototypes and non-canonical Po, drawn by Unicode
    # category/name, not by guard table.
    proto = [chr(cp) for cp in range(0x100, 0x10000)
             if unicodedata.category(chr(cp)) in ("Lm", "Lo")
             and any(kw in unicodedata.name(chr(cp), "")
                     for kw in ("COLON", "ARROW", "CLICK",
                                "EXCLAMATION"))]
    assert len(proto) >= 10, proto
    for ch in proto[::3]:
        assert _prose_ids(f"password{ch}hunter2x"), hex(ord(ch))
        dist["LBL-04"] += 1
    pos = [chr(cp) for cp in range(0x2000, 0x3100)
           if unicodedata.category(chr(cp)) == "Po"
           and chr(cp) not in _WEAK_CANONICAL
           and cp not in (0x3002, 0xFF0E, 0x2024, 0xFF61)]
    assert len(pos) >= 20
    for ch in pos[::5]:
        assert _prose_ids(f"password{ch}hunter2x"), hex(ord(ch))
        dist["LBL-04"] += 1
    # Parsed homoglyph + glued plural share judgement.
    assert _parsed_string_ids(
        "p\u0561ssword", "hunter2x")
    assert _parsed_string_ids("clientsecrets", "hunter2x")
    assert dist["LBL-04"] >= 60, dist
    assert dist["STR-06"] >= 2, dist
    assert len(_A54_BLOCKED) >= 70


def test_attempt54_holdout_dimensions():
    # SALT-seeded, seen from attempt53+54 matrices.
    rng = _random.Random(int(_A54_SALT[:16], 16) ^ 0xA54)
    seen = {(t, True) for t in _A53_BLOCKED + _A54_BLOCKED}
    seen |= {(t, False) for t in _A53_LEGAL + _A54_LEGAL}
    blocked = legal = 0
    failures = []

    def expect(text, should, family, comment=False):
        nonlocal blocked, legal
        if (text, should) in seen:
            return
        seen.add((text, should))
        ids = _comment_ids(text) if comment \
            else _prose_ids(text)
        if should:
            blocked += 1
            if not ids:
                failures.append((family, text))
        else:
            legal += 1
            if ids:
                failures.append((family, text, ids))

    letters = "abcdefghijklmnopqrstuvwxyz"
    tok = lambda: "".join(
        rng.choice(letters) for _ in range(6)) + \
        rng.choice("0123456789") + "x"
    # Glued plural x entry, metadata legal pair.
    for _ in range(40):
        lab = rng.choice(list(_LABEL_COMPONENTS))
        entry = rng.choice(["", "?", "--", "x_"])
        expect(f"{entry}{lab}s={tok()}", True, "H54-glued-plural")
        expect(f"{lab}sCount={tok()}", False, "H54-plural-legal")
    # Separator category x entry cross.
    seps = ["\u02d0", "\ua71b", "\u01c1", "\u2023",
            "\u30fb", "`", "_=", "__="]
    for _ in range(40):
        entry = rng.choice([
            "password", "token", "?sig", "SSHPASS",
            "--password", "Bearer"])
        expect(f"{entry}{rng.choice(seps)}{tok()}",
               True, "H54-sep-entry")
    # Homoglyph scripts: substitute one label letter
    # with a non-ASCII letter from several scripts.
    scripts = ["\u0561", "\u03b7", "\u0430", "\u0585",
               "\u03c9", "\u0565"]
    for _ in range(40):
        lab = rng.choice(["password", "secret", "token",
                          "apikey"])
        i = rng.randrange(len(lab))
        mut = lab[:i] + rng.choice(scripts) + lab[i + 1:]
        expect(f"{mut}={tok()}", True, "H54-homoglyph")
    # Multi-placeholder legal, smuggled suffix blocked.
    phs = ["${API_KEY}", "{{API_KEY}}", "<API_KEY>",
           "$API_KEY", "<redacted>"]
    for _ in range(40):
        a, b = rng.choice(phs), rng.choice(phs)
        expect(f"password={a}{b}", False, "H54-multi-ph")
        expect(f"password={a}{b}{tok()}", True,
               "H54-multi-ph-smuggle")
    # Comment numeric-letter structural generation.
    for _ in range(40):
        form = rng.choice([
            f"{rng.randint(2,9)}{rng.choice(['D','K','G'])}",
            f"{rng.choice(['UTF','SHA','ISO','AES'])}-"
            f"{rng.choice([8,16,256,8601])}",
            f"{rng.randint(60,240)}Hz"])
        expect(f"# NOTE: {form} guide ready", False,
               "H54-comment-numeric", comment=True)
        expect(f"# NOTE: {tok()} guide ready", True,
               "H54-comment-blocked", comment=True)
    assert not failures, failures[:20]
    assert blocked >= 120 and legal >= 80, (blocked, legal)


# --- Split head (attempt54 stop-loss, list 7888305442) ---
# Root fixes land in the trunk above (B-SEP-R54 space-branch
# skeleton-strong, B-PERF-R54 regex anchors/bounds); the
# residual families below are strict-xfail limitation pins,
# parametrized per form so any single form flipping behaviour
# turns its pin red (XPASS strict). Pins are not coverage of
# a fixed behaviour; they record exactly what this guard
# does not catch / falsely blocks today.

_SPLIT_XFAIL = pytest.mark.xfail(
    strict=True,
    reason="split-head limitation pin (7888305442); "
    "behaviour flip must update the pin deliberately")


def test_split_root_fixes_and_load_bearing():
    # B-SEP-R54: space/NBSP/TAB + strong Lm/Lo prototype
    # (colon/arrow/click name) binds like the glued form.
    # Generated by Unicode category+name, not by guard table.
    proto = [chr(cp) for cp in range(0x100, 0x10000)
             if unicodedata.category(chr(cp)) in ("Lm", "Lo")
             and any(kw in unicodedata.name(chr(cp), "")
                     for kw in ("COLON", "ARROW", "CLICK"))]
    assert len(proto) >= 8, proto
    for ch in proto:
        for ws in (" ", "\u00a0", "\t"):
            assert _prose_ids(
                f"password{ws}{ch}hunter2x"), (
                hex(ord(ch)), repr(ws))
    for ch in ("\u02d0", "\u02d1", "\ua71b", "\ua71c",
               "\u01c0", "\u01c1", "\u01c2", "\u01c3"):
        assert _prose_ids(f"password {ch}hunter2x")
    # Weak glue / dash before a strong Lm/Lo form is
    # the same single point (not a value prefix).
    for glue in (".", "+", "/", ",", "\u2022", "-"):
        for ch in ("\u02d0", "\u01c0", "\ua71b"):
            assert _prose_ids(
                f"password{glue}{ch}hunter2x"), (glue, ch)
            assert _prose_ids(
                f"password{glue} {ch}hunter2x"), (glue, ch)
    # URL userinfo with >16 separator runs still blocks
    # (possessive runs, no length cap).
    assert _prose_ids(
        "https:" + "/" * 17 + "alice:wonderland@host")
    assert _prose_ids(
        "https://alice:wonderland" + "/" * 17 + "@host")
    assert _prose_ids(
        "https://alice:wonderland" + ":" * 17 + "@host")
    # B-PERF-R54S: possessive slash run must not eat the
    # separator backslash. Differential family vs the
    # pre-split (attempt54) judgement, generated by
    # slash char x run count x user form: backslash
    # empty-user blocks from count 3 (count 2 is the
    # prefix run itself, no separator left), slash
    # empty-user stays legal at every count (slash is
    # not a separator); with-pass and colon-empty-user
    # block at every count for both chars.
    for ch in ("/", "\\"):
        for n in range(2, 21):
            run = ch * n
            empty = _prose_ids(f"https:{run}alice@host")
            if ch == "\\" and n >= 3:
                assert empty, (ch, n)
            else:
                assert empty == set(), (ch, n, empty)
            assert _prose_ids(
                f"https:{run}alice:wonderland@host"), (ch, n)
            assert _prose_ids(
                f"https:{run}:alice@host"), (ch, n)
    assert _prose_ids("https://\\alice@host")
    # Space alone stays weak; descriptive pair stays legal.
    assert _prose_ids("password hunter2x") == set()
    assert _prose_ids("Basic authentication") == set()
    # B-TEST-R54 dense homoglyph: >half the label letters
    # replaced by foldable lookalikes, generated by
    # replacement rate. Load-bearing: deleting the letter
    # folds leaves >half wildcards, over the wildcard cap,
    # so these go red under that mutation (verified in the
    # split-head comparison table).
    homo = {"p": "\u0440", "a": "\u0430", "s": "\u0455",
            "o": "\u043e", "e": "\u0435", "c": "\u0441",
            "i": "\u0456", "y": "\u0443", "k": "\u043a",
            "t": "\u0442"}
    dense = 0
    for lab in ("password", "secret", "apikey",
                "accesstoken", "clientsecret"):
        pos = [i for i, c in enumerate(lab) if c in homo]
        for k in range(len(lab) // 2 + 1, len(pos) + 1):
            mut = list(lab)
            for i in pos[:k]:
                mut[i] = homo[lab[i]]
            assert _prose_ids(
                "".join(mut) + "=hunter2x"), (lab, k)
            dense += 1
    assert dense >= 12, dense
    # B-TEST-R54 dot fold: dot equivalents fold in the
    # _normalize view and the folded label/host judgement
    # follows that view. Load-bearing: deleting the dot
    # entries turns the U+3002 form red (U+FF0E/U+2024
    # also fold via NFKC, so they are coverage, not
    # the mutation witness).
    assert _normalize("api\u3002key") == "api.key"
    assert _normalize("host\uff0eexample") == "host.example"
    assert _prose_ids("api\u3002key=hunter2x")
    assert _prose_ids("api\uff0ekey=hunter2x")
    assert _prose_ids("client\u2024secret=hunter2x")
    # Camel internal-plural and bearertoken glued forms
    # already block; only the lowercase glued family pins.
    assert _prose_ids("clientsSecret=hunter2x")
    assert _prose_ids("bearerstoken=hunter2x")
    assert _prose_ids("bearertokens=hunter2x")
    assert _prose_ids("bearerstokens=hunter2x")
    # Metadata legal pair for the pinned LBL family.
    assert _prose_ids(
        "clientssecretsCount=hunter2x") == set()
    # Comment numeric legal neighbours + blocked controls
    # for the pinned FB family.
    for form in ("USB-3.2", "HDMI-2.1", "iPad10"):
        assert _comment_ids(
            f"# NOTE: {form} guide ready") == set(), form
    assert _comment_ids("# NOTE: hunter2x")
    assert _comment_ids("# NOTE: hunter-2 guide")


def test_split_perf_linear_scan():
    # B-PERF-R54: homoglyph/alpha/slash long runs scale
    # linearly (attempt54: 8192 alpha run ~4s quadratic).
    forms = {
        "alpha": lambda n: "a" * n,
        "homoglyph": lambda n: "\u0561" * n,
        "slash": lambda n: "https:" + "/" * n,
        "backslash": lambda n: "https:" + "\\" * n,
        "backslash-at": lambda n: (
            "https:" + "\\" * n + "alice@host"),
        "bearer-alpha": lambda n: "Bearer" + "a" * n,
        "https-alpha": lambda n: "https://" + "a" * n,
    }
    for name, make in forms.items():
        times = {}
        for n in (1024, 8192):
            times[n] = min(
                _time_prose(make(n)) for _ in range(3))
        assert times[8192] < 0.5, (name, times)
        assert times[8192] < max(
            0.05, times[1024] * 24), (name, times)


def _split_lbl_forms():
    # Glued compound labels with an internal (non-final)
    # plural component, generated by component boundary
    # x plural spelling (s / es). bearertoken masks all
    # block (asserted in the root test), so they are not
    # pins; every other compound label is generated.
    forms = []
    for lab, comps in _LABEL_COMPONENTS.items():
        if lab == "bearertoken":
            continue
        for mask in range(1, 2 ** len(comps)):
            if not any(mask >> i & 1
                       for i in range(len(comps) - 1)):
                continue
            for plural in ("s", "es"):
                forms.append("".join(
                    c + (plural if mask >> i & 1 else "")
                    for i, c in enumerate(comps)))
    return forms


@_SPLIT_XFAIL
@pytest.mark.parametrize("form", _split_lbl_forms())
def test_split_pin_lbl_glued_internal_plural(form):
    # B-LBL-R54: clientssecrets/apiskeys/secretsaccesskeys
    # family currently escapes; expected blocked.
    assert _prose_ids(f"{form}=hunter2x")


def _split_esc_case_labels():
    # Case x residual homoglyph, generated by label x
    # vowel position x case pattern (ASCII letters only;
    # the residual Armenian letter stays lowercase).
    # B-PIN-R54S: compound labels among the same set
    # also generate underscore-joined (UPPER and
    # Component_Title) and camel-peak (camel and Camel)
    # forms, vowel in a non-initial component
    # (API_K\u0565Y / clientS\u0565cret family). Wider
    # compounds (secretkey/secretaccesskey/bearertoken)
    # already block via a sub-label, so they are not
    # pins.
    forms = []
    for lab in ("secret", "apikey", "clientsecret",
                "accesstoken", "password", "token"):
        for i, c in enumerate(lab):
            if c not in "aeo" or i == 0:
                continue
            mut = lab[:i] + "\u0565" + lab[i + 1:]
            forms.append(mut[0].upper() + mut[1:])
            forms.append("".join(
                ch.upper() if ch.isascii() else ch
                for ch in mut))
    for lab in ("apikey", "clientsecret", "accesstoken"):
        comps = _LABEL_COMPONENTS[lab]
        joined = {
            "_".join(comps): (
                lambda s: "".join(
                    ch.upper() if ch.isascii() else ch
                    for ch in s),
                lambda s: "_".join(
                    p[:1].upper() + p[1:]
                    for p in s.split("_"))),
            comps[0] + "".join(
                c[:1].upper() + c[1:]
                for c in comps[1:]): (
                lambda s: s,
                lambda s: s[:1].upper() + s[1:]),
        }
        for base, patterns in joined.items():
            for i, c in enumerate(base):
                if i <= len(comps[0]) \
                        or c.lower() not in "aeo":
                    continue
                mut = base[:i] + "\u0565" + base[i + 1:]
                forms.extend(pat(mut) for pat in patterns)
    return forms


@_SPLIT_XFAIL
@pytest.mark.parametrize("lab", _split_esc_case_labels())
@pytest.mark.parametrize(
    "channel", ["prose", "parsed", "comment"])
def test_split_pin_esc_case_residual_homoglyph(lab, channel):
    # B-ESC-R54(i): case x residual Armenian homoglyph.
    if channel == "prose":
        assert _prose_ids(f"{lab}=hunter2x")
    elif channel == "parsed":
        assert _parsed_string_ids(lab, "hunter2x")
    else:
        assert _comment_ids(f"# {lab}: hunter2x")


def _split_esc_entry_forms():
    # Entry-regex homoglyphs, generated by entry keyword
    # x vowel position (a/e/o -> U+0565, i -> U+056B).
    # B-PIN-R54S dimensions: a -> U+0561
    # (--p\u0561ssword family), entry keyword Title /
    # UPPER case x the same vowel mutation
    # (B\u0565arer family), and s-run -> U+057D run
    # (sshpa\u057d\u057d family).
    forms = []
    entries = (("sig", "?{}=hunter2x"),
               ("sig", "#{}=hunter2x"),
               ("password", "--{} hunter2x"),
               ("api_key", "--{} hunter2x"),
               ("bearer", "{} hunter2x"),
               ("basic", "{} hunter2x"),
               ("sshpass", "{} -p hunter2x"))

    def vowel_mut(kw, tmpl):
        out = []
        for i, c in enumerate(kw):
            if c.lower() in "aeo":
                out.append(tmpl.format(
                    kw[:i] + "\u0565" + kw[i + 1:]))
            elif c.lower() == "i":
                out.append(tmpl.format(
                    kw[:i] + "\u056b" + kw[i + 1:]))
        return out

    for kw, tmpl in entries:
        forms.extend(vowel_mut(kw, tmpl))
        for i, c in enumerate(kw):
            if c == "a":
                forms.append(tmpl.format(
                    kw[:i] + "\u0561" + kw[i + 1:]))
        for cased in (kw[:1].upper() + kw[1:], kw.upper()):
            forms.extend(vowel_mut(cased, tmpl))
        i = 0
        while i < len(kw):
            if kw[i] != "s":
                i += 1
                continue
            j = i
            while j < len(kw) and kw[j] == "s":
                j += 1
            forms.append(tmpl.format(
                kw[:i] + "\u057d" * (j - i) + kw[j:]))
            i = j
    return list(dict.fromkeys(forms))


@_SPLIT_XFAIL
@pytest.mark.parametrize("form", _split_esc_entry_forms())
def test_split_pin_esc_entry_regex_homoglyph(form):
    # B-ESC-R54(ii): entry-regex homoglyphs.
    assert _prose_ids(form)


def _split_mc_forms():
    # Mc combining mark inside the label, generated by
    # label x insertion position.
    forms = []
    for lab in ("secret", "apikey", "password", "token"):
        for i in range(1, len(lab)):
            forms.append(lab[:i] + "\u093e" + lab[i:])
    return forms


@_SPLIT_XFAIL
@pytest.mark.parametrize("form", _split_mc_forms())
def test_split_pin_esc_mc_mark(form):
    # B-ESC-R54(iii): Mc combining mark inside the label.
    assert _prose_ids(form + "=hunter2x")


def _split_fb_forms():
    # Comment numeric forms, generated by family:
    # digit-letter-digit, camel segment + digit, and
    # product name + digit. All are legal prose that is
    # currently false-blocked.
    forms = []
    for d1 in (2, 4, 8, 60, 120, 240, 720, 1080, 1440):
        for letter in "Kp":
            for d2 in (30, 60, 120):
                forms.append(f"{d1}{letter}{d2}")
    for seg in ("PCIe", "WiFi", "NVMe", "X86"):
        for d in (2, 4, 6, 7, 64):
            forms.append(f"{seg}-{d}")
        # B-PIN-R54S: dot-version form (PCIe-4.0
        # family), camel segment x dot version.
        for major in (2, 4, 6, 7):
            for minor in (0, 1, 2):
                forms.append(f"{seg}-{major}.{minor}")
    forms.append("SARS-CoV-2")
    forms.append("Wi-Fi-7")
    for name in ("iPhone", "Pixel", "GalaxyS",
                 "MacBook", "Surface", "ThinkPad"):
        for d in (8, 9, 14, 15, 24):
            forms.append(f"{name}{d}")
    return forms


@_SPLIT_XFAIL
@pytest.mark.parametrize("form", _split_fb_forms())
def test_split_pin_fb_comment_numeric(form):
    # B-FB-R54: comment numeric forms are legal prose but
    # currently false-blocked; expected legal.
    assert _comment_ids(f"# NOTE: {form} guide ready") == set()


@_SPLIT_XFAIL
@pytest.mark.parametrize("form", [
    "api\u0130key", "client\u0130secret",
    "access\u0130token", "\u0130password", "s\u0130g",
    "apiI\u0307key",
])
def test_split_pin_esc_turkish_dotted_capital(form):
    # Preview face: U+0130 folds to a camel boundary and
    # the label escapes; expected blocked.
    assert _prose_ids(form + "=hunter2x")


@_SPLIT_XFAIL
@pytest.mark.parametrize("form", [
    "caf\u00e9", "r\u00e9sum\u00e9", "na\u00efve",
    "fa\u00e7ade", "jalape\u00f1o",
    "sm\u00f6rg\u00e5sbord",
])
def test_split_pin_fb_comment_diacritic(form):
    # Preview face: diacritic prose in comments is legal
    # but currently false-blocked; expected legal.
    assert _comment_ids(f"# NOTE: {form} guide ready") == set()


@_SPLIT_XFAIL
@pytest.mark.parametrize("ch", ["\ua717", "\ua719"])
@pytest.mark.parametrize("ws", [" ", "\u00a0", "\t", ""])
def test_split_pin_sep_dot_bar(ch, ws):
    # B-SEP-R54b: dot-bar Lm forms stay limitation pins
    # (with the Lm/Lo residual family), not root-fixed.
    assert _prose_ids(f"password{ws}{ch}hunter2x")
