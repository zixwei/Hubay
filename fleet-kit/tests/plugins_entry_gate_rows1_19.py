# --- rows 1-9 -------------------------------------------------

def test_missing01_rejection_source_marking():
    # (i) format, (ii) exact-label, (iii) strong-form are
    # distinguishable on the exception and in the message,
    # with no echo of the rejected value or original key.
    cases = [
        (field("name", "Bad Name"), "format"),
        (field("api_key", "weakvalue"), "exact-label"),
        (field("description", STRONG), "strong-form"),
        (field("homepage", "https://example.test/x?api_key=banana"),
         "exact-label"),
        (field("homepage", "https://user:pass@example.test/"),
         "strong-form"),
        (field("homepage", "javascript:alert(1)"), "format"),
        (lambda m: m.update(mcpServers={"x": {
            "command": "npx", "args": ["--api-key", "banana"]}}),
         "exact-label"),
        (lambda m: m.update(mcpServers={"x": {
            "command": "npx",
            "args": ["-H", "Authorization: Bearer leakvalue123"]}}),
         "strong-form"),
    ]
    for mut, source in cases:
        err = bad(mut, source=source)
        for secret in ("weakvalue", "banana", "leakvalue123", STRONG):
            assert secret not in err.message
    err = bad(field("api_key", "weakvalue"), source="exact-label")
    assert "api_key" not in err.message


def test_missing02_pipeline_order_pinned():
    # Raw layer before format: exact key + bad slug -> (ii).
    bad(lambda m: m.update(name="Bad Name", api_key="leak"),
        source="exact-label")
    # Format before rescan: bad slug + prose binding (only the
    # rescan judges prose) -> (i), not (ii).
    bad(lambda m: m.update(name="Bad Name",
                           description="password: abc123def456"),
        source="format")
    # Normalization strips unknown fields; sha is over the
    # normalized manifest only (unknown field changes nothing).
    r1 = ok()
    r2 = ok(field("futureField", {"note": "hi"}))
    assert "futureField" not in r2["manifest"]
    assert r1["sha256"] == r2["sha256"]
    # Rescan after normalization still judges kept prose.
    bad(field("description", "password: abc123def456"),
        source="exact-label")


def test_missing03_raw_layer_size_64k():
    def sized(target):
        m = copy.deepcopy(BASE)
        m["future"] = ""
        base_len = len(json.dumps(
            m, ensure_ascii=False, sort_keys=True).encode())
        m["future"] = "a" * (target - base_len)
        return m
    ok(manifest=sized(64 * 1024))
    bad(manifest=sized(64 * 1024 + 1), source="format")
    # Raw-text entry: same cap on the source bytes.
    text = json.dumps(sized(64 * 1024 + 1))
    with pytest.raises(PluginError) as caught:
        validate_manifest(text)
    assert caught.value.source == "format"


def test_missing04_raw_layer_string_keys():
    bad(lambda m: m.update(future={1: "x"}), source="format")
    bad(lambda m: m.update({1: "x"}), source="format")
    bad(lambda m: m.update(future=[{2: "x"}]), source="format")
    ok(field("future", {"nested": {"note": "hi"}}))


def test_missing05_query_extra_label_set():
    # Query-only closed set, each form bound to a literal
    # rejects (ii); a placeholder passes.
    for name in ("sig", "x-amz-signature", "x-goog-signature",
                 "x-amz-security-token", "x-amz-credential",
                 "x-goog-credential", "cfid", "cftoken", "key",
                 "code", "x-goog-iam-user-token"):
        bad(field("homepage",
                  f"https://example.test/x?{name}=leakvalue"),
            source="exact-label")
        ok(field("homepage",
                 f"https://example.test/x?{name}=${{VALUE}}"))


def test_missing06_bare_key_code_cert_mfa_not_in_main_set():
    # Bare key/code/cert/mfa are not main-set labels: bound to
    # a weak value outside query context they pass (stripped).
    for name in ("key", "code", "cert", "mfa"):
        r = ok(field(name, "weakvalue"))
        assert name not in r["manifest"]
    # ...but a strong-form value under them still rejects (iii).
    bad(field("key", STRONG), source="strong-form")


def test_missing07_unicode_fold_skeleton():
    # Cyrillic homoglyph, zero-width, fullwidth, combining
    # mark and soft hyphen spellings of api_key all fold to
    # the exact label.
    for key in ("аpi_key", "api​_key", "ａｐｉ_key",
                "apí_key", "api­_key"):
        bad(field(key, "weakvalue"), source="exact-label")


def test_missing08_prose_three_token_window():
    # 3-token phrase (secret access key) hits at width 3,
    # with is / colon / attached colon; ordinary 3-token
    # prose with a token-shaped value does not.
    for text in ("aws secret access key is abc123def456",
                 "secret access key: abc123def456",
                 "secret access key:abc123def456",
                 "api secret key is abc123def456"):
        bad(field("description", text), source="exact-label")
    ok(field("description", "the release notes mention abc123def456"))
    ok(field("description", "secret access key is required"))


def test_missing09_prose_token_shape_boundaries():
    # Token shape: len>=16 always; len 6-15 needs digit /
    # mixed case / separator; len<=5 never.
    table = [("abc12", True), ("abcde", True), ("abc123", False),
             ("abcdef", True), ("abcde1", False),
             ("ABCdef", False), ("ab-cde", False),
             ("abcdefghijklmno", True),      # 15 plain
             ("abcdefghijklmnop", False),    # 16 plain
             ("abc123def456", False)]
    for value, passes in table:
        mut = field("description", f"password: {value}")
        if passes:
            ok(mut)
        else:
            bad(mut, source="exact-label")


# --- rows 10-19: numeric / session ----------------------------

def test_missing10_14_numeric_raw_and_value_paths():
    # K1b raw counting includes the exponent part; source
    # token path and float path per design v2.3.
    raw_cases = [  # (source token, passes)
        ("123.0", False), ("12.30", False), ("1.230", False),
        ("1e-999", False), ("1e1000000", False),
        ("9e1000000", False), ("123", True), ("12.3", True),
        ("1.23", True), ("0.5", True), ("999", True),
        ("1.2e3", False), ("1234e-3", False),
        ("0.001234", False), ("10000", False), ("1200", False),
        ("-1234", False), ("0", True), ("0.0", True),
    ]
    for token, passes in raw_cases:
        text = ('{"name":"demo-plugin","version":"1.0.0",'
                f'"password":{token}}}')
        if passes:
            validate_manifest(text)
        else:
            with pytest.raises(PluginError) as caught:
                validate_manifest(text)
            assert caught.value.source == "exact-label", token
    # Nested containers keep the source token too.
    with pytest.raises(PluginError):
        validate_manifest('{"name":"demo-plugin","version":"1.0.0",'
                          '"token":[12.30]}')
    with pytest.raises(PluginError):
        validate_manifest('{"name":"demo-plugin","version":"1.0.0",'
                          '"credentials":{"x":1e-999}}')
    # Float-only path: 123.0 rejects (str raw count 4);
    # 12.30/1.230 as floats pass (known limitation, L4).
    bad(field("password", 123.0), source="exact-label")
    ok(field("password", 12.30))
    ok(field("password", 1.230))
    ok(field("password", 0.0))  # 1e-999 already lost as float
    # K1a: big exponent / huge int reject, never 500.
    assert _numeric_reject(10 ** 5000) is True
    assert _numeric_reject(123) is False
    assert _numeric_reject(float("inf")) is True
    assert _numeric_reject(float("nan")) is True
    bad(field("password", 10 ** 100), source="exact-label")
    with pytest.raises(PluginError) as caught:
        validate_manifest('{"name":"demo-plugin","version":"1.0.0",'
                          '"password":1' + "0" * 5000 + "}")
    assert caught.value.source == "exact-label"
    # Raw entry shape errors are format, not 500.
    for text in ("{nope", "[1,2]", '"x"', "123"):
        with pytest.raises(PluginError) as caught:
            validate_manifest(text)
        assert caught.value.source == "format"
    validate_manifest(b'{"name":"demo-plugin","version":"1.0.0"}')


def test_missing15_session_bare_non_query_not_exact():
    # Bare session outside query is not an exact label; weak
    # and token-shaped values pass stripped, strong rejects.
    ok(field("session", "weakvalue"))
    ok(field("session", "abc123def456"))
    bad(field("session", STRONG), source="strong-form")
    # Query session is judged by the session tier: mode words
    # and weak values pass, token-shaped rejects.
    ok(field("homepage", "https://example.test/x?session=cookie"))
    bad(field("homepage",
              "https://example.test/x?session=abc123def456"),
        source="exact-label")


def test_missing16_auth_session_containers():
    # Container values pass as containers; inner keys judge.
    ok(field("auth", {"mode": "oauth"}))
    ok(field("auth", ["oauth"]))
    ok(field("session", {"mode": "cookie"}))
    bad(field("auth", {"api_key": "leak"}), source="exact-label")
    bad(field("session", {"token": "leak"}), source="exact-label")
    bad(field("auth", [{"api_key": "leak"}]), source="exact-label")


def test_missing17_19_session_stems_case_and_token_original():
    stems = ("persistent", "cookie-based",
             "persistent-cookie-mode", "stateless", "stateful",
             "cookie", "token", "none", "session")
    for stem in stems:
        ok(field("authsession", stem))
        ok(field("authsession", f"{stem}-v2"))
        # K2a: lowercase normalization incl. uppercase V.
        ok(field("authsession", stem.upper()))
        ok(field("authsession", f"{stem.title()}-V2"))
    ok(field("authsession", "Session-V2"))
    ok(field("authsession", "COOKIE-V3"))
    # Near-miss prefix forms reject before the token tier.
    for value in ("session-v2x", "cookie-basedx", "persistentx",
                  "tokenize", "nonexistent"):
        bad(field("authsession", value), source="exact-label")
    # K2a (iii): token shape judges the original text, so
    # all-upper ABCDEF (no mixed case) passes the tier while
    # mixed-case Abcdef rejects; lowercasing first would
    # invert neither, it would hide the mixed case.
    ok(field("authsession", "ABCDEF"))
    ok(field("authsession", "abcdef"))
    bad(field("authsession", "Abcdef"), source="exact-label")
    bad(field("authsession", "ABC123"), source="exact-label")


