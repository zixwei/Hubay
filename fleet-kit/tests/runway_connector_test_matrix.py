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


