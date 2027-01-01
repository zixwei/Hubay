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


