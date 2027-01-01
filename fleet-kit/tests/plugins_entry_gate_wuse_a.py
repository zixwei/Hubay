# --- wuse A1-A15 (7886474417), per-row ------------------------

def test_wuse_a01_install_400_never_echoes(env):
    # A1: install 400 body echoes neither rejected value nor
    # original key, across exact/strong/format refusals.
    headers = {"X-API-Key": "key-a"}
    cases = [
        ({"manifest": {**BASE, "api_key": "weakvalue"}},
         "exact-label", ("weakvalue", "api_key")),
        ({"manifest": {**BASE, "description": STRONG}},
         "strong-form", (STRONG,)),
        ({"manifest": {**BASE, "homepage":
                       "https://example.test/x?code=banana"}},
         "exact-label", ("banana",)),
        ({"manifest": {**BASE, "name": STRONG, "version": "1.0"}},
         "strong-form", (STRONG,)),  # raw layer precedes format
        ({"manifest": {**BASE, "mcpServers": {STRONG: {
            "command": "npx", "env": ["bad name"]}}}},
         "strong-form", (STRONG,)),  # server-name residual
        ({"manifest": BASE,
          "source": "https://user:pass@example.test/"},
         "format", ("pass",)),  # source URL format gate
    ]
    with TestClient(app) as client:
        for body, source, secrets in cases:
            r = client.post("/plugins/install", json=body,
                            headers=headers)
            assert r.status_code == 400, r.text
            assert f"[source={source}]" in r.text
            for secret in secrets:
                assert secret not in r.text
        # Success warnings: strong-form field name count-only.
        r = client.post("/plugins/install", headers=headers,
                        json={"manifest": {**BASE, STRONG: 1}})
        assert r.status_code == 201, r.text
        assert STRONG not in r.text


def test_wuse_a02_percent_encoded_exact_label():
    # A2: percent-encoded exact label bound to a literal
    # rejects (ii) in every extraction context; percent path
    # traversal alone is not this row.
    for key in ("api%5fkey", "api%5Fkey", "%61pi_key",
                "api%255fkey", "api%2dkey", "password%3a"):
        err = bad(field(key, "weakvalue"), source="exact-label")
        assert key not in err.message
    for url in ("https://example.test/x?api%5fkey=banana",
                "https://example.test/x#api%5fkey=banana",
                "https://example.test/x;api%5fkey=banana"):
        bad(field("homepage", url), source="exact-label")
    # Path-segment percent label with token value: raw strong
    # scan of the decoded URL fires first; still no echo.
    err = bad(field("homepage",
                    "https://example.test/api%5fkey/abc123def456"))
    assert "abc123def456" not in err.message
    bad(field("description", "api%5fkey=banana123"),
        source="exact-label")
    bad(_args_case(["--api%2dkey", "banana"]),
        source="exact-label")
    bad(_args_case(["--api%2dkey=banana"]), source="exact-label")
    bad(field("hooks", {"Stop": [
        {"command": "run --api%2dkey banana"}]}),
        source="exact-label")
    # Percent-encoded placeholder value still passes query.
    ok(field("homepage",
             "https://example.test/x?api_key=%24%7BAPI_KEY%7D"))
    ok(_args_case(["--api%2dkey", "${API_KEY}"]))


def test_wuse_a03_uppercase_camel_label_names():
    # A3: label-name lowercase/camel normalization, not value
    # comparison: uppercase and camel spellings bind literals.
    for key in ("API_KEY", "ApiKey", "APIKey", "apiKEY",
                "Password", "PASSWORD", "ClientSecret",
                "clientSECRET", "X-API-KEY", "AccessToken"):
        bad(field(key, "weakvalue"), source="exact-label")
        ok(field(key, "${VALUE}"))
    bad(field("description", "ApiKey=banana123"),
        source="exact-label")
    bad(field("homepage", "https://example.test/x?API_KEY=banana"),
        source="exact-label")
    bad(_args_case(["--ApiKey", "banana"]), source="exact-label")
    bad(_args_case(["-H", "X-API-KEY: banana123"]),
        source="strong-form")


def test_wuse_a04_deletion_closure_rewrite_scope():
    # A4: deletion closure is more than 5 absent symbols: the
    # three rewritten judgment functions exist, their call
    # sites are rewired to exact-label/strong-form judging,
    # and no semantic-name entry point remains anywhere.
    root = pathlib.Path(__file__).resolve().parents[2]
    src = "\n".join(p.read_text() for p in sorted(
        (root / "fleet-kit/app/plugins").glob("*.py")))
    tree = ast.parse(src)
    funcs = {n.name: n for n in tree.body
             if isinstance(n, ast.FunctionDef)}
    for name in ("_bound_reject", "_judge_pair", "_strong_scan",
                 "_binding_scan", "_scan_args", "_raw_scan"):
        assert name in funcs, name

    def calls(fn):
        return {n.func.id for n in ast.walk(funcs[fn])
                if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Name)}
    assert "_bound_reject" in calls("_raw_scan")
    assert "_judge_pair" in calls("_binding_scan")
    assert "_judge_pair" in calls("_scan_args")
    assert "_strong_scan" in calls("_scan_text")
    # _word_like survives only as value-structure evidence:
    # its callers are the high-entropy value judges.
    word_callers = {name for name in funcs
                    if "_word_like" in calls(name)}
    assert word_callers <= {"_strong_value_shape",
                            "_high_entropy"}, word_callers
    banned = ["subject" + "_snapshot",
              "_key_is_" + "credential_name",
              "_NAME" + "_VOCAB",
              "_DESCRIPTIVE" + "_COMPOUND_HEADS"]
    for path in sorted(
            (root / "fleet-kit/app/plugins").glob("*.py")) + [
            root / "fleet-kit/app/routers/plugins.py",
            root / "docs/plugins.md"]:
        text = path.read_text()
        for symbol in banned:
            assert symbol not in text, (path, symbol)


def test_wuse_a05_performance_adversarial_cases():
    # A5: adversarial shapes with asserted outcomes (never
    # swallowed) inside a generous smoke bound: decode bomb,
    # args concatenation, depth boundary, label-scan prose.
    deep30 = cur = {}
    for _ in range(30):
        cur["a"] = {}
        cur = cur["a"]
    deep31 = cur = {}
    for _ in range(31):
        cur["a"] = {}
        cur = cur["a"]
    cases = [  # (mutator, passes)
        (field("future", "%61" * 20000), True),
        (field("future", "ab" * 30000), True),
        (_args_case(["a" * 300] * 100), True),
        (_args_case(["--api-key", "${K}"] * 50), True),
        (field("future", deep30), True),
        (field("future", deep31), False),
        (field("description",
               ("api key secret token password " * 16)[:500]),
         True),
        (field("description", ("word is " * 60)[:500]), True),
        (field("future", " ".join(
            base64.b64encode(
                f"hello world {i} padding".encode()).decode()
            for i in range(64))), False),
        (field("homepage", "https://example.test/x?" + "&".join(
            f"p{i}=v{i}" for i in range(60))), True),
    ]
    for mut, passes in cases:
        start = time.perf_counter()
        if passes:
            ok(mut)
        else:
            bad(mut)
        assert time.perf_counter() - start < 5.0


def test_wuse_a06_fixed_point_matrix_cases():
    # A6: fixed point over matrix/boundary/strip cases, not
    # one clean BASE: validate(validate(x)) == validate(x)
    # on manifest and sha, second pass warning-free.
    variants = [
        {},
        {"homepage": "https://EXAMPLE.test:443/x?ref=docs",
         "license": "(MIT OR Apache-2.0)",
         "keywords": ["a", "b-c"]},
        {"hooks": {"Stop": [{"command": "echo done"}]}},
        {"mcpServers": {"x": {"command": "npx",
                              "args": ["--api-key", "${API_KEY}"],
                              "env": ["API_KEY"]}},
         "connectors": [{"id": "a", "auth": "api_key"},
                        {"id": "b", "auth": "none"}]},
        {"interface": {"displayName": "Demo", "category": "tools",
                       "brandColor": "#FFAA00",
                       "defaultPrompt": ["hi", "there"],
                       "capabilities": ["tools"],
                       "logo": "icons/a.png"}},
        {"futureField": {"note": "hi"}, "api_key": "${API_KEY}"},
        {"name": "a", "version": "0.0.1-alpha.1+build",
         "skills": [], "keywords": [], "connectors": []},
        {"author": {"name": "zixwei", "email": "a@b.co",
                    "url": "https://example.test"},
         "repository": "git@github.com:you/demo.git"},
    ]
    for over in variants:
        m = copy.deepcopy(BASE)
        m.update(copy.deepcopy(over))
        r1 = validate_manifest(m)
        r2 = validate_manifest(copy.deepcopy(r1["manifest"]))
        assert r1["manifest"] == r2["manifest"], over
        assert r1["sha256"] == r2["sha256"], over
        assert r2["warnings"] == [], over


def test_wuse_a07_holdout_disjoint_dimensions():
    # A7: holdout dimensions are disjoint from the matrix
    # holdout fields (brandColor/env): capabilities tags,
    # author email shape, hook event closed set. Expectations
    # by independent regex/set encoded here; seed disclosed.
    import random
    matrix_fields = {"interface.brandColor", "mcpServers.env"}
    holdout_fields = {"interface.capabilities", "author.email",
                      "hooks.event"}
    assert matrix_fields.isdisjoint(holdout_fields)
    rng = random.Random(32244)  # disclosed, != matrix SEED
    tag_re = re.compile(r"^[a-z0-9]+([-_][a-z0-9]+)*$")
    alphabet = "abcXYZ019-_."
    for _ in range(150):
        s = "".join(rng.choice(alphabet)
                    for _ in range(rng.randint(0, 10)))
        mut = lambda m, s=s: m["interface"].update(
            capabilities=[s])
        if 1 <= len(s) <= 32 and tag_re.match(s):
            ok(mut)
        else:
            bad(mut, source="format")
    events = {"SessionStart", "UserPromptSubmit", "PreToolUse",
              "PostToolUse", "Stop", "SubagentStop"}
    for event in sorted(events):
        ok(field("hooks", {event: [{"command": "echo"}]}))
    for event in ("stop", "STOP", "PreTool", "", "OnSave"):
        bad(field("hooks", {event: [{"command": "echo"}]}),
            source="format")
    for email, passes in (("a@b.co", True), ("a@b", False),
                          ("a b@c.co", False), ("@b.co", False),
                          ("a@.co", False)):
        mut = lambda m, e=email: m["author"].update(email=e)
        if passes:
            ok(mut)
        else:
            bad(mut, source="format")


def test_wuse_a08_args_independent_strong_element():
    # A8: label-independent strong element in args/hooks/env
    # rejects (iii) with no label binding present.
    jwt = "eyJ" + "a" * 10 + ".eyJ" + "b" * 10 + "." + "c" * 10
    for args in ([STRONG], ["ghp_" + "A" * 36], [jwt],
                 ["--verbose", STRONG],
                 [STRONG[:20], STRONG[20:]]):
        bad(_args_case(args), source="strong-form")
    bad(field("hooks", {"Stop": [{"command": "echo " + STRONG}]}),
        source="strong-form")
    bad(field("mcpServers", {"x": {"command": "npx",
                                   "env": [STRONG]}}),
        source="strong-form")


def test_wuse_a09_sessionx_near_miss_non_token():
    # A9: near-miss values are plain alpha, not token-shaped,
    # so rejection proves the K2b near-miss arm itself.
    for value in ("sessionx", "cookies", "tokenx", "statelessx",
                  "nonex", "persistentx",
                  "persistent-cookie-modex", "cookie-basedx",
                  "session-v2x"):
        assert not any(c.isdigit() for c in value.replace("v2", ""))
        bad(field("authsession", value), source="exact-label")
    for value in ("session", "session-v2", "cookie", "token"):
        ok(field("authsession", value))
    # sessionx as a key is not an exact label (limitation pin).
    ok(field("sessionx", "weakvalue"))


def test_wuse_a10_query_code_bound_literal():
    # A10: query code (and case variant) bound to a literal
    # rejects (ii); placeholder passes; bare code key outside
    # query is not in the main set.
    for name in ("code", "CODE", "Code"):
        bad(field("homepage",
                  f"https://example.test/x?{name}=banana"),
            source="exact-label")
        ok(field("homepage",
                 f"https://example.test/x?{name}=${{CODE}}"))
    bad(field("homepage", "https://example.test/cb#code=banana"),
        source="exact-label")
    ok(field("code", "weakvalue"))


def test_wuse_a11_your_three_forms():
    # A11: bare your-* / YOUR-* / YOUR_* placeholder forms
    # pass in JSON, prose, query and args; deformed forms
    # reject. <your-key> is bracket form, not this row.
    for value in ("your-api-key", "your-token-here",
                  "YOUR-API-KEY", "YOUR-TOKEN",
                  "YOUR_API_KEY", "YOUR_TOKEN_HERE"):
        ok(field("api_key", value))
        ok(field("homepage",
                 f"https://example.test/x?api_key={value}"))
        ok(_args_case(["--api-key", value]))
    ok(field("description", "api_key=your-api-key"))
    for value in ("your_key", "yourkey", "your-", "YOUR_",
                  "YOUR", "your"):
        bad(field("api_key", value), source="exact-label")


def test_wuse_a12_per_row_mapping_present():
    # A12: every A/L/B-detail/G/C row names its own function
    # in this file; no aggregate whole-file PASS row remains.
    # tests live in plugins_entry_gate_*.py parts exec'd by
    # the facade (move-only split); read facade+parts.
    here = pathlib.Path(__file__).parent
    text = (here / "test_plugins_entry_gate.py").read_text()
    for part in sorted(here.glob("plugins_entry_gate_*.py")):
        text += part.read_text()
    defined = set(re.findall(r"^def (test_\w+)\(", text, re.M))
    for prefix, count in (("test_wuse_a", 15),
                          ("test_wuse_l", 15),
                          ("test_wuse_b", 3)):
        for i in range(1, count + 1):
            assert any(n.startswith(f"{prefix}{i:02d}_")
                       for n in defined), (prefix, i)
    assert "test_wuse_g01_g05_gate4_explanation" in defined
    assert "test_wuse_c_corrections_query_k2_bracket" in defined
    header = text.split('"""', 2)[1]
    gate2 = (pathlib.Path(__file__).parent
             / "test_plugins_gate2.py").read_text()
    defined |= set(re.findall(r"^def (test_\w+)\(", gate2, re.M))
    for i in range(4, 35):
        m = re.search(rf"B{i:02d} -> (test_\w+)", header)
        assert m and m.group(1) in defined, i
    for row, target in (
            ("B04", "test_m18_stored_strings_three_way"),
            ("B11", "test_m05_three_token_window_discriminating"),
            ("B20", "test_m20_param_name_illegal"),
            ("B32", "test_m27_qualifier_compound_tiers")):
        assert f"{row} -> {target}" in header


def test_wuse_a13_view_version_cleared_corrupt():
    # A13: poisoned stored version clears + corrupt in _view
    # (not only update-check/install 400), never echoes.
    for value in ("1.0", "v1.0.0", STRONG, "", None, 123,
                  "1.0.0-" + "a" * 70):
        row = _good_row()
        row["version"] = value
        view = _view(row)
        assert view["version"] == "", value
        assert view["manifest_corrupt"] is True
        assert STRONG not in json.dumps(view)
    view = _view(_good_row())
    assert view["version"] == "1.0.0"
    assert "manifest_corrupt" not in view


def test_wuse_a14_auth_enum_api_key_none():
    # A14: auth enum api_key/none (with oauth) pass in
    # connectors and apps; non-enum values reject format.
    for auth in ("oauth", "api_key", "none"):
        ok(field("connectors", [{"id": "slack", "auth": auth}]))
        ok(field("apps", [{"id": "slack", "auth": auth}]))
        ok(field("auth", auth))
    for auth in ("bearer", "", "OAuth", "API_KEY", 123, None):
        bad(field("connectors", [{"id": "slack", "auth": auth}]),
            source="format")


def test_wuse_a15_strong_form_all_fields():
    # A15: strong form rejects (iii) in every field context,
    # beyond description/query/futureField.
    setters = [
        ("description", field("description", STRONG)),
        ("keywords", field("keywords", [STRONG])),
        ("args", _args_case([STRONG])),
        ("hooks", field("hooks",
                        {"Stop": [{"command": "echo " + STRONG}]})),
        ("url path segment",
         field("homepage", "https://example.test/" + STRONG)),
        ("skills path segment", field("skills", ["skills/" + STRONG])),
        ("env list", field("mcpServers", {"x": {
            "command": "npx", "env": [STRONG]}})),
        ("env dict", field("mcpServers", {"x": {
            "command": "npx", "env": {"K": STRONG}}})),
        ("author name",
         lambda m: m["author"].update(name=STRONG)),
        ("displayName",
         lambda m: m["interface"].update(displayName=STRONG)),
        ("defaultPrompt",
         lambda m: m["interface"].update(defaultPrompt=STRONG)),
        ("category",
         lambda m: m["interface"].update(category=STRONG)),
        ("license", field("license", STRONG)),
        ("version", field("version", STRONG)),
        ("name", field("name", STRONG)),
        ("command", field("mcpServers",
                          {"x": {"command": STRONG}})),
        ("server name", field("mcpServers",
                              {STRONG: {"url":
                                        "https://example.test/mcp"}})),
        ("connector id", field("connectors",
                               [{"id": STRONG, "auth": "oauth"}])),
        ("query value", field(
            "homepage",
            "https://example.test/x?viber_code=" + STRONG)),
        ("futureField", field("futureField", STRONG)),
        ("logo", lambda m: m["interface"].update(logo=STRONG)),
        ("composerIcon",
         lambda m: m["interface"].update(composerIcon=STRONG)),
    ]
    for label, mut in setters:
        err = bad(mut, source="strong-form")
        assert STRONG not in err.message, label


