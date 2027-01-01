# --- wuse B1-B3 detail -----------------------------------------

def test_wuse_b01_placeholder_glued_contexts_separators():
    # B1: glued placeholder rejects in args/hooks/flag as
    # well as description, for every glue separator class.
    for sep in (".", "-", "_", "/", ":", "x", "1"):
        glued = "${API_KEY}" + sep + "leak123"
        bad(field("description", f"api_key={glued}"),
            source="exact-label")
        bad(_args_case([f"--api-key={glued}"]),
            source="exact-label")
        bad(_args_case(["--api-key", glued]),
            source="exact-label")
        bad(field("hooks", {"Stop": [
            {"command": f"run --api-key={glued}"}]}),
            source="exact-label")
    for form in ("{{API_KEY}}", "$API_KEY"):
        bad(_args_case([f"--api-key={form}leak123"]),
            source="exact-label")
        bad(field("hooks", {"Stop": [
            {"command": f"run api_key={form}leak123"}]}),
            source="exact-label")
    # Unglued forms pass in the same contexts.
    ok(_args_case(["--api-key=${API_KEY}"]))
    ok(field("hooks", {"Stop": [
        {"command": "run --api-key=${API_KEY}"}]}))


def test_wuse_b02_warnings_strong_names_all_forms():
    # B2: warnings count-only for every strong-form name
    # shape, not only sk-/ghp_; ordinary/exact names echo.
    names = [STRONG, "ghp_" + "A" * 36,
             "github_pat_" + "A" * 30, "AKIA" + "A" * 16,
             "xoxb-" + "1" * 12, "AIza" + "A" * 35,
             "eyJ" + "a" * 10 + ".eyJ" + "b" * 10 + "." + "c" * 10,
             "4111111111111111", "123-45-6789",
             "DE89370400440532013000",
             "xQ9fK2mZ8pL4wR7tY3nB6vC1"]
    for name in names:
        r = ok(field(name, 1))
        assert all(name not in w for w in r["warnings"]), name
        assert any("unknown fields ignored: 1" in w
                   for w in r["warnings"]), name
    r = ok(field("futureField", 1))
    assert any("futureField" in w for w in r["warnings"])


def test_wuse_b03_hooks_forms_beyond_redacted():
    # B3: hooks judgment beyond --api-key=<redacted>:
    # every literal binding form rejects, placeholder forms
    # pass, in shell context.
    for cmd in ("run --api-key=banana", "run --api-key banana",
                "run --api-key: banana", "run --api-key:=banana",
                "run --api-key= banana", "API_KEY=banana run",
                "run -u user:banana", "run --user user:banana",
                "run --pass banana",
                "run -H 'Authorization: Bearer banana123'",
                "run --header 'x-api-key: banana'"):
        bad(field("hooks", {"Stop": [{"command": cmd}]}))
    for cmd in ("run --api-key=<redacted>",
                "run --api-key=${API_KEY}",
                "run --api-key ${API_KEY}",
                "echo done"):
        ok(field("hooks", {"Stop": [{"command": cmd}]}))


# --- wuse L1-L15漏行 families ----------------------------------

def test_wuse_l01_raw_shape_types_errors_lifecycle(env):
    # L1: raw JSON shape, no type coercion, error carries
    # field/format/example, sha over normalized only, raw
    # string never persisted, lifecycle semantics.
    for mut in (field("name", 123), field("version", 1.0),
                field("description", ["x"]),
                field("keywords", "demo"),
                field("connectors", {"id": "a"}),
                field("hooks", []), field("author", "zixwei"),
                field("interface", []), field("mcpServers", []),
                field("skills", "skills/demo"),
                field("name", True), field("description", None)):
        bad(mut, source="format")
    err = bad(field("name", "Bad Name"), source="format")
    assert "slug" in err.message and "demo-plugin" in err.message
    # Risk derivation + default disabled + ack double-bind.
    hooked = {**copy.deepcopy(BASE),
              "hooks": {"Stop": [{"command": "echo"}]}}
    with pytest.raises(PluginError) as caught:
        install("tenant-a", copy.deepcopy(hooked))
    assert caught.value.status == 403
    view = install("tenant-a", copy.deepcopy(hooked),
                   acknowledge_risk=True)
    assert view["risk"] == "high" and view["enabled"] is False
    # Same package reinstall keeps ack; changed sha re-acks.
    install("tenant-a", copy.deepcopy(hooked))
    changed = copy.deepcopy(hooked)
    changed["description"] = "Changed"
    with pytest.raises(PluginError) as caught:
        install("tenant-a", changed)
    assert caught.value.status == 403
    # Tenant isolation + read-only listing surface.
    assert list_plugins("tenant-b") == []
    with pytest.raises(PluginError) as caught:
        uninstall("tenant-b", "demo-plugin")
    assert caught.value.status == 404
    assert update_check("tenant-a", "demo-plugin",
                        "2.0.0")["update_available"] is True
    # Raw string / stripped fields never persisted.
    with db.connect() as conn:
        stored = conn.execute(
            "SELECT manifest_json FROM plugin_installs"
            " WHERE tenant_id='tenant-a'").fetchone()[0]
    assert "futureField" not in stored
    r = ok(field("futureField", {"note": "hi"}))
    assert r["sha256"] == ok()["sha256"]


def test_wuse_l02_env_hooks_camel_query_prose_fields():
    # L2: env name reference vs value position, hooks shlex
    # failure fallback, password flags, camel label, query
    # placeholder pass, prose range per field.
    ok(field("mcpServers", {"x": {"command": "npx",
                                  "env": ["DEMO_API_TOKEN"]}}))
    bad(_args_case(["--api-key", "DEMO_API_TOKEN"]),
        source="exact-label")
    bad(field("hooks", {"Stop": [
        {"command": "run --api-key 'banana"}]}),
        source="exact-label")
    for cmd in ("run -u user:banana", "run --user user:banana",
                "run --pass banana", "run --pass=banana"):
        bad(field("hooks", {"Stop": [{"command": cmd}]}),
            source="exact-label")
    ok(field("hooks", {"Stop": [{"command": "run -u user"}]}))
    bad(field("description", "apiKey=banana123"),
        source="exact-label")
    bad(_args_case(["--apiKey", "banana"]), source="exact-label")
    ok(field("homepage",
             "https://example.test/x?api_key=${API_KEY}"))
    prose = [field("description", "password: abc123def456"),
             lambda m: m["author"].update(
                 name="password: abc123def456"),
             lambda m: m["interface"].update(
                 displayName="password: abc123def456"),
             lambda m: m["interface"].update(
                 defaultPrompt="password: abc123def456")]
    for mut in prose:
        bad(mut, source="exact-label")
    ok(field("description", "password is required for setup"))


def test_wuse_l03_query_extra_set_complete():
    # L3+C: query extra set untested list completed: code,
    # signature, sess, sessid, pass, awsaccesskeyid plus the
    # earlier sig/xamz*/xgoog*/cfid/cftoken/key forms.
    names = ("code", "signature", "sess", "sessid", "pass",
             "awsaccesskeyid", "sig", "x-amz-signature",
             "x-goog-signature", "x-amz-security-token",
             "x-amz-credential", "x-goog-credential", "cfid",
             "cftoken", "key", "jwt", "sid",
             "x-goog-iam-user-token")
    for name in names:
        bad(field("homepage",
                  f"https://example.test/x?{name}=banana"),
            source="exact-label")
        ok(field("homepage",
                 f"https://example.test/x?{name}=${{VALUE}}"))


def test_wuse_l04_window_token_branches_pct_rounds():
    # L4: prose window 1 token, longest-first priority,
    # token-shape four branches, label percent-decode rounds.
    bad(field("description", "password: abc123def456"),
        source="exact-label")  # width 1
    # Width 2: "api key is <token>" is the design s3
    # password-is strong form, so source is (iii).
    bad(field("description", "api key is abc123def456"),
        source="strong-form")
    bad(field("description",
              "secret access key is abc123def456"),
        source="exact-label")  # width 3 wins over suffix
    ok(field("description", "secret access key is required"))
    branches = [("abc123", False),    # digit
                ("Abcdef", False),    # mixed case
                ("ab-cde", False),    # separator
                ("abcdefghijklmnop", False),  # len>=16
                ("abcdef", True),     # plain short
                ("abc12", True)]      # len<=5
    for value, passes in branches:
        mut = field("description", f"password: {value}")
        if passes:
            ok(mut)
        else:
            bad(mut, source="exact-label")
    for key in ("api%5fkey", "api%255fkey", "api%25255fkey"):
        bad(field(key, "weakvalue"), source="exact-label")
    err = bad(field("api" + "%25" * 8 + "5fkey", "weakvalue"))
    assert "weakvalue" not in err.message


def test_wuse_l05_numeric_each_case():
    # L5: non-password exact numeric, non-finite, 33-digit,
    # each listed exponent case, all-zero coefficient,
    # dict strong arm, list multi-item.
    bad(field("token", 1234), source="exact-label")
    bad(field("apikey", 1234), source="exact-label")
    for value in (float("inf"), float("-inf"), float("nan")):
        bad(field("password", value), source="exact-label")
    bad(field("password", 10 ** 32), source="exact-label")
    for token in ("1e999", "1.2e3", "2.5e3", "1020", "1002",
                  "1234e-3"):
        text = ('{"name":"demo-plugin","version":"1.0.0",'
                f'"password":{token}}}')
        with pytest.raises(PluginError) as caught:
            validate_manifest(text)
        assert caught.value.source == "exact-label", token
    # Coefficient all zero: total pinned to 1, passes.
    ok(field("password", 0))
    ok(field("password", 0.0))
    validate_manifest('{"name":"demo-plugin","version":"1.0.0",'
                      '"password":0.00}')
    bad(field("credentials", {"x": STRONG}))
    bad(field("token", ["${TOKEN}", "leakvalue"]),
        source="exact-label")
    ok(field("token", ["${TOKEN}", "${OTHER}"]))


def test_wuse_l06_bool_k2_order_k3_m1():
    # L6: bool literal set whole row, K2 decision order,
    # K3 authorization scheme tier, M1 three items.
    for value in ("true", "false", "yes", "no", "on", "off",
                  "1", "0", "TRUE", "Off"):
        ok(field("authsession", value))
    # Order: full-stem match before near-miss prefix judge.
    ok(field("authsession", "persistent-cookie-mode"))
    bad(field("authsession", "persistent-cookie-modex"),
        source="exact-label")
    # Token arm judges original: all-upper plain passes.
    ok(field("authsession", "ABCDEF"))
    bad(field("authsession", "Abcdef"), source="exact-label")
    for value in ("bearer", "basic", "digest", "Bearer ${T}",
                  "Basic ${T}", "Digest ${T}"):
        ok(field("apiauthorization", value))
    bad(field("apiauthorization", "Digest banana"),
        source="exact-label")
    # M1: tail authorization exact, auth tier, session tier.
    bad(field("apiauthorization", "weakvalue"),
        source="exact-label")
    ok(field("auth", "oauth"))
    ok(field("authsession", "cookie"))


def test_wuse_l07_name_boundary_your_file():
    # L7: placeholder NAME format boundary, your bare/upper
    # variants, file: path subrules.
    ok(field("api_key", "${A}"))
    ok(field("api_key", "${" + "A" * 64 + "}"))
    bad(field("api_key", "${" + "A" * 65 + "}"),
        source="exact-label")
    bad(field("api_key", "${1A}"), source="exact-label")
    bad(field("api_key", "${a}"), source="exact-label")
    ok(field("api_key", "your-api-key"))
    ok(field("api_key", "YOUR_API_KEY"))
    bad(field("api_key", "your_key"), source="exact-label")
    for value in ("file:a/b", "file:./a", "file:secrets/key.txt"):
        ok(field("api_key", value))
    for value in ("file:/a", "file:../a", "file:a//b",
                  "file:a\\b", "file:", "file:a:b"):
        bad(field("api_key", value), source="exact-label")


def test_wuse_l08_url_per_field_port_pass_side():
    # L8: URL rules apply per field; parameter value and
    # path segment strong-checked; legal ports pass.
    setters = [
        lambda m, u: m.update(homepage=u),
        lambda m, u: m.update(repository=u),
        lambda m, u: m["author"].update(url=u),
        lambda m, u: m["interface"].update(websiteURL=u),
        lambda m, u: m["interface"].update(privacyPolicyURL=u),
        lambda m, u: m["interface"].update(termsOfServiceURL=u),
        lambda m, u: m.update(mcpServers={"x": {"url": u}}),
    ]
    for setter in setters:
        bad(lambda m, s=setter: s(
            m, "https://example.test/x?api_key=banana"),
            source="exact-label")
        bad(lambda m, s=setter: s(
            m, "https://user:pass@example.test/"))
        bad(lambda m, s=setter: s(
            m, "https://example.test/x?ref=" + STRONG),
            source="strong-form")
        bad(lambda m, s=setter: s(
            m, "https://example.test/" + STRONG),
            source="strong-form")
    for port in (1, 80, 443, 65535):
        ok(field("homepage", f"https://example.test:{port}/x"))
    for port in (0, 65536, 99999):
        bad(field("homepage", f"https://example.test:{port}/x"),
            source="format")


