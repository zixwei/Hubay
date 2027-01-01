def test_wuse_l09_caps_each_field():
    # L9: per-field caps each item, pass side and over side.
    ok(field("connectors",
             [{"id": f"c{i}", "auth": "none"} for i in range(50)]))
    bad(field("connectors",
              [{"id": f"c{i}", "auth": "none"} for i in range(51)]),
        source="format")
    ok(field("mcpServers", {f"s{i}": {"url":
                                      "https://example.test/mcp"}
                            for i in range(20)}))
    bad(field("mcpServers", {f"s{i}": {"url":
                                       "https://example.test/mcp"}
                             for i in range(21)}), source="format")
    ok(field("skills", ["skills/demo"] * 100))
    bad(field("skills", ["skills/demo"] * 101), source="format")
    seg = "/".join(["a" * 59] * 5)  # 299 chars, segments <=64
    ok(field("skills", [seg]))
    bad(field("skills", [seg + "/b"]), source="format")
    for asset in ("logo", "composerIcon"):
        ok(lambda m, a=asset: m["interface"].update(
            **{a: "icons/a.png"}))
        bad(lambda m, a=asset: m["interface"].update(
            **{a: "a" * 501}), source="format")
    ok(field("hooks", {"Stop": [{"command": "echo"}] * 20}))
    bad(field("hooks", {"Stop": [{"command": "echo"}] * 21}),
        source="format")
    for event in ("SessionStart", "UserPromptSubmit",
                  "PreToolUse", "PostToolUse", "Stop",
                  "SubagentStop"):
        ok(field("hooks", {event: [{"command": "echo"}]}))
    bad(field("hooks", {"OnSave": [{"command": "echo"}]}),
        source="format")
    ok(field("mcpServers", {"x": {"command": "a" * 300}}))
    bad(field("mcpServers", {"x": {"command": "a" * 301}}),
        source="format")
    ok(lambda m: m["interface"].update(
        capabilities=[f"c{i}" for i in range(50)]))
    bad(lambda m: m["interface"].update(
        capabilities=[f"c{i}" for i in range(51)]),
        source="format")
    bad(lambda m: m["interface"].update(capabilities=["a" * 33]),
        source="format")
    bad(field("mcpServers", {"Bad Name": {
        "url": "https://example.test/mcp"}}), source="format")
    email254 = "a" * 64 + "@" + "b" * 186 + ".co"
    assert len(email254) == 254
    ok(lambda m: m["author"].update(email=email254))
    bad(lambda m: m["author"].update(email=email254 + "x"),
        source="format")
    # Source three forms: empty / slug / URL.
    from app.plugins import _source_checked
    assert _source_checked("") == ""
    assert _source_checked("demo-plugin") == "demo-plugin"
    assert _source_checked("https://example.test/x")
    with pytest.raises(PluginError):
        _source_checked("not a source!")


def test_wuse_l10_header_strong_entropy_input_decode4():
    # L10: Basic/cookie/password-is strong rows; high
    # entropy judges the value string only; four decode
    # encodings each row.
    bad(field("description",
              "Authorization: Basic dXNlcjpwYXNz"),
        source="strong-form")
    bad(field("description", "Cookie: session=banana123"),
        source="strong-form")
    bad(field("description", "password is banana123"),
        source="strong-form")
    # High-entropy string as a field NAME passes (count-only
    # warning); as a value under any name it rejects.
    r = ok(field("xQ9fK2mZ8pL4wR7tY3nB6vC1", 1))
    assert all("xQ9f" not in w for w in r["warnings"])
    bad(field("tenant_key", "xQ9fK2mZ8pL4wR7tY3nB6vC1"),
        source="strong-form")
    variants = [STRONG.replace("-", "%2D"),
                base64.b64encode(STRONG.encode()).decode(),
                STRONG.encode().hex(),
                "sk\\u002d" + "a" * 39]
    for value in variants:
        bad(field("description", "note " + value),
            source="strong-form")


def test_wuse_l11_view_name_manifest_rerun_raw_label():
    # L11: _view name column, stored manifest full-field
    # rerun per field, raw exact key reports label class
    # only (never the original key spelling).
    for value in ("Bad Name", STRONG, "", None):
        row = _good_row()
        row["name"] = value
        view = _view(row)
        assert view["name"] == "" and view["manifest_corrupt"]
        assert STRONG not in json.dumps(view)
    poisons = [
        {"name": "Bad Name"}, {"version": "1.0"},
        {"description": STRONG}, {"keywords": [STRONG]},
        {"skills": ["../etc"]},
        {"mcpServers": {"x": {"command": "npx",
                              "args": [STRONG]}}},
        {"connectors": [{"id": "a", "auth": "bearer"}]},
        {"hooks": {"Stop": [{"command": "run --api-key banana"}]}},
        {"interface": {"displayName": STRONG,
                       "category": "tools"}},
        {"homepage": "https://example.test/x?api_key=banana"},
        {"license": "(MIT"}, {"author": {"name": STRONG}},
    ]
    for poison in poisons:
        row = _good_row()
        stored = copy.deepcopy(BASE)
        stored.update(poison)
        row["manifest_json"] = json.dumps(stored)
        view = _view(row)
        assert view["manifest"] == {}, poison
        assert view["manifest_corrupt"] is True
    err = bad(field("ApiKey", "weakvalue"), source="exact-label")
    assert "ApiKey" not in err.message
    assert "[source=exact-label]" in err.message


def test_wuse_l12_deletion_retention_itemized():
    # L12: deletion/retention item by item: files, scripts,
    # docs rewrite, semantic tests per file, call-site
    # rewiring, exemption constants four items.
    root = pathlib.Path(__file__).resolve().parents[2]
    for gone in ("fleet-kit/app/" + "subject" + "_snapshot.py",
                 "fleet-kit/scripts/gen_subject" + "_snapshot.py",
                 "fleet-kit/scripts/count_variant" + "_families.py"):
        assert not (root / gone).exists(), gone
    doc = (root / "docs/plugins.md").read_text()
    for needle in ("(i)", "(ii)", "(iii)", "[source="):
        assert needle in doc
    banned = ["subject" + "_snapshot",
              "_key_is_" + "credential_name",
              "_NAME" + "_VOCAB",
              "_DESCRIPTIVE" + "_COMPOUND_HEADS"]
    for path in sorted((root / "fleet-kit/tests").glob(
            "test_plugins*.py")):
        text = path.read_text()
        for symbol in banned:
            assert symbol not in text, (path, symbol)
    src = "\n".join(p.read_text() for p in sorted(
        (root / "fleet-kit/app/plugins").glob("*.py")))
    assert "_judge_pair" in src and "_bound_reject" in src
    # Exemption constants: skeleton fold, entropy structure,
    # placeholder sets, exact-label closed set (2098).
    for name in ("_CONFUSABLES", "_ONSETS", "_CODAS",
                 "_PLACEHOLDER_WORDS", "_BRACKET_WORDS",
                 "_EXACT_LABELS"):
        assert name in _module_tables(), name
    from app.plugins import _EXACT_LABELS
    assert len(_EXACT_LABELS) == 2098


def test_wuse_l13_decode_rounds_linear_baseline_path():
    # L13: label decode rounds vs strong decode depth are
    # separate rows; linear-bound shapes; legal baseline
    # example set passes; path double encoding rejects.
    bad(field("api%25255fkey", "weakvalue"),
        source="exact-label")  # label rounds
    cur = STRONG
    for _ in range(3):
        cur = base64.b64encode(cur.encode()).decode()
        bad(field("future", cur), source="strong-form")
    start = time.perf_counter()
    ok(field("future", "%61" * 20000))
    ok(_args_case(["a" * 300] * 100))
    assert time.perf_counter() - start < 5.0
    # Legal baseline: docs/plugins.md example manifest.
    example = {
        "name": "demo-plugin", "version": "1.0.0",
        "description": "Demo plugin",
        "author": {"name": "you", "url": "https://example.test"},
        "homepage": "https://example.test/demo",
        "repository": "https://github.com/you/demo-plugin",
        "license": "MIT", "keywords": ["demo"],
        "skills": ["skills/demo"],
        "mcpServers": {
            "demo-remote": {"url": "https://example.test/mcp"},
            "demo-local": {"command": "npx",
                           "args": ["-y", "demo-mcp"],
                           "env": ["DEMO_API_TOKEN"]}},
        "connectors": [{"id": "slack", "auth": "oauth"}],
        "hooks": {"Stop": [{"command": "echo done"}]},
        "interface": {"displayName": "Demo",
                      "shortDescription": "Demo",
                      "category": "tools"}}
    validate_manifest(copy.deepcopy(example))
    bad(field("skills", ["%252e%252e/etc"]), source="format")
    bad(field("skills", ["%2e%2e/etc"]), source="format")


def test_wuse_l14_leet_near_synonym_b2_b4_dissolution():
    # L14: leet/near-synonym limitation rows; B2/B4 families
    # dissolve per family (descriptive weak passes, exact
    # still rejects, strong value always rejects).
    for key in ("p4ssword", "passwords", "apiKeys",
                "tenant_key", "darkness_key", "harness",
                "department_key"):
        ok(field(key, "weakvalue"))
        bad(field(key, STRONG), source="strong-form")
    bad(field("api_key", "weakvalue"), source="exact-label")
    bad(field("password", "weakvalue"), source="exact-label")


def test_wuse_l15_btest_aggregate_n12_structure_evidence():
    # L15: B-TEST aggregate row and N12 structure evidence
    # become per-row/evidence rows: mapping functions exist,
    # matrix generator imports no production tables, seed
    # disclosed in the matrix file.
    root = pathlib.Path(__file__).resolve().parents[2]
    matrix = (root / "fleet-kit/tests"
              / "test_plugins_format_matrix.py").read_text()
    assert "SEED = 32243" in matrix
    imports = [line for line in matrix.splitlines()
               if line.startswith(("import ", "from "))]
    assert imports == ["import copy", "import random",
                       "import re", "import time",
                       "import pytest",
                       "from app.plugins import PluginError, "
                       "validate_manifest"], imports
    # tests live in plugins_entry_gate_*.py parts exec'd by
    # the facade (move-only split); read facade+parts.
    here = pathlib.Path(__file__).parent
    text = (here / "test_plugins_entry_gate.py").read_text()
    for part in sorted(here.glob("plugins_entry_gate_*.py")):
        text += part.read_text()
    for i in range(1, 16):
        assert f"def test_wuse_a{i:02d}_" in text
        assert f"def test_wuse_l{i:02d}_" in text


def test_wuse_g01_g05_gate4_explanation():
    # G1-G5: M-GATE4 explanation present in header + docs,
    # and its claims hold: warnings not in sha, closed set
    # 2098, command identifier residual check after UNC gate.
    text = pathlib.Path(__file__).read_text()
    header = text.split('"""', 2)[1]
    for marker in ("G1 five steps", "G2 B-PH", "G3 B-ARGS",
                   "G4 B-WARN", "G5 diff scope",
                   "_PLACEHOLDER_TOKEN", "_is_placeholder",
                   "never persist", "2098"):
        assert marker in header, marker
    root = pathlib.Path(__file__).resolve().parents[2]
    doc = (root / "docs/plugins.md").read_text()
    for marker in ("G1", "G2", "G3", "G4", "G5"):
        assert marker in doc, marker
    r1 = ok(field("futureField", 1))
    assert r1["sha256"] == ok()["sha256"]  # warnings not in sha
    bad(field("mcpServers", {"x": {"command": STRONG}}),
        source="strong-form")  # B-CMD residual identifier check
    from app.plugins import _EXACT_LABELS
    assert len(_EXACT_LABELS) == 2098


def test_wuse_c_corrections_query_k2_bracket():
    # C: query untested list completed (L3 row), K2 stems
    # stateless/cookie covered, bracket <token> covered.
    for name in ("code", "signature", "sess", "sessid", "pass",
                 "awsaccesskeyid"):
        bad(field("homepage",
                  f"https://example.test/x?{name}=banana"),
            source="exact-label")
    ok(field("authsession", "stateless"))
    ok(field("authsession", "cookie"))
    ok(field("api_key", "<token>"))
    ok(field("api_key", "<redacted>"))
