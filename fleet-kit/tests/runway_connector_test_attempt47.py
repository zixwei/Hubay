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


