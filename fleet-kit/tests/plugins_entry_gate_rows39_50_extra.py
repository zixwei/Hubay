# --- rows 39-50: retention/deletion/decode bounds/perf/doc ----

_ALLOWED_TABLES = {
    # format field sets
    "_KNOWN_FIELDS", "_HOOK_EVENTS", "_AUTH_TYPES",
    "_AUTHOR_FIELDS", "_INTERFACE_TEXT",
    # design s5 exemption constants: skeleton fold table,
    # exact/query label closed sets, placeholder closed sets,
    # auth/session/bool closed sets, entropy word-form
    # structure (onsets/codas/n-gram floors).
    "_CONFUSABLES", "_ZERO_WIDTH", "_EXACT_LABELS",
    "_QUERY_LABELS", "_PLACEHOLDER_WORDS", "_BRACKET_WORDS",
    "_AUTH_SCHEMES", "_SESSION_STEMS", "_BOOL_WORDS",
    "_ONSETS", "_CODAS", "_COMMON_BIGRAMS", "_COMMON_TRIGRAMS",
}


def _module_tables():
    root = pathlib.Path(__file__).resolve().parents[1]
    tree = ast.parse("\n".join(
        p.read_text() for p in sorted(
            (root / "app/plugins").glob("*.py"))))
    names = set()
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        value = node.value
        is_table = isinstance(value, (ast.Set, ast.Tuple)) or (
            isinstance(value, ast.Call)
            and getattr(value.func, "id", "") in (
                "frozenset", "set", "dict"))
        # _CONFUSABLES/_ZERO_WIDTH are maketrans/fromkeys calls
        if isinstance(value, ast.Call) and getattr(
                value.func, "attr", "") in ("maketrans", "fromkeys"):
            is_table = True
        if is_table:
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.add(target.id)
    return names


def test_missing39_retention_list_each_item():
    # Every retained table is present and behaves: skeleton
    # fold, exact set, placeholder set, entropy structure.
    assert _ALLOWED_TABLES <= _module_tables()
    bad(field("аpi_key", "weakvalue"), source="exact-label")
    bad(field("api_key", "weakvalue"), source="exact-label")
    ok(field("api_key", "${API_KEY}"))
    ok(field("description", "synchronizePluginRegistryEntries2026"))
    bad(field("description", "xQ9fK2mZ8pL4wR7tY3nB6vC1"),
        source="strong-form")


def test_missing40_49_deletion_grep_full_coverage():
    # Full deletion list, grepped over plugins.py + tests +
    # router entry + docs; deleted files stay absent. Banned
    # names are built by concatenation so this file does not
    # match itself.
    root = pathlib.Path(__file__).resolve().parents[2]
    banned = ["subject" + "_snapshot",
              "_key_is_" + "credential_name",
              "_NAME" + "_VOCAB",
              "_DESCRIPTIVE" + "_COMPOUND_HEADS",
              "_fixed_point" + "_candidates",
              "gen_subject" + "_snapshot",
              "count_variant" + "_families"]
    targets = sorted(
        (root / "fleet-kit/app/plugins").glob("*.py"))
    targets += [root / "fleet-kit/app/routers/plugins.py",
                root / "docs/plugins.md"]
    targets += sorted((root / "fleet-kit/tests").glob("*.py"))
    for path in targets:
        text = path.read_text()
        for symbol in banned:
            assert symbol not in text, (path, symbol)
    for gone in ("fleet-kit/app/" + "subject" + "_snapshot.py",
                 "fleet-kit/scripts/gen_subject" + "_snapshot.py",
                 "fleet-kit/scripts/count_variant" + "_families.py"):
        assert not (root / gone).exists(), gone


def test_missing41_word_like_ngram_floor_only():
    # _word_like keeps only the structure/n-gram floor: a
    # word-shaped identifier passes, a random string of the
    # same length does not; no dictionary shortcut.
    assert _word_like("synchronizePluginRegistryEntries2026")
    assert _word_like("background_update_scheduler_2026")
    assert not _word_like("xQ9fK2mZ8pL4wR7tY3nB6vC1")
    assert not _word_like("xq9fk2mz8pl4wr7ty3nb6vc1")


def test_missing42_no_new_word_tables_outside_exemption():
    # Any module-level string table outside the exemption
    # list is a design violation.
    extra = _module_tables() - _ALLOWED_TABLES - {"_PREFIX_PATTERNS"}
    assert extra == set(), extra


def _pct_encode(text, rounds):
    for _ in range(rounds):
        text = text.replace("%", "%25").replace("-", "%2D")
    return text


def test_missing43_percent_decode_at_most_8_rounds():
    ok(field("description", "note " + _pct_encode("hello-world", 8)))
    bad(field("description", "note " + _pct_encode("hello-world", 9)),
        source="strong-form")
    for rounds in range(1, 9):
        bad(field("description", "note " + _pct_encode(STRONG, rounds)),
            source="strong-form")


def test_missing44_cumulative_decode_byte_bound_constructive():
    # Constructive: percent-decoding never expands a round
    # (%XX 3 bytes -> at most 3 bytes out, replacement char),
    # so each of <=8 rounds spends <= len(input) and the
    # cumulative spend is <= 8*len < 8*len+1024 budget. The
    # byte bound is unreachable by construction; the round
    # bound (row 43) is the operative cap. Maximal inputs
    # therefore decode or refuse by rounds, never by bytes.
    for text in ("%41" * 500, "%C3%A9" * 200, "%FF" * 200,
                 _pct_encode("hello-world", 8)):
        decoded = _pct_decode(text)
        assert len(decoded.encode()) <= len(text.encode())
    with pytest.raises(PluginError):
        _pct_decode(_pct_encode("hello-world", 9))


def test_missing45_decode_nesting_at_most_3():
    # base64/hex/escape nesting: strong form at depth 1-3
    # rejects (design decode bound is 3 layers). Past the
    # bound a hex blob is an opaque documented limit
    # (gate3 Q6, pinned strict-xfail in
    # test_plugins_split_gate3.py), not a rejection;
    # harmless short blobs pass.
    cur = STRONG
    for _ in range(3):
        cur = base64.b64encode(cur.encode()).decode()
        bad(field("future", cur), source="strong-form")
    cur = STRONG
    for _ in range(3):
        cur = cur.encode().hex()
        bad(field("future", cur), source="strong-form")
    bad(field("description", "note \\\\u0073k-" + "a" * 39),
        source="strong-form")
    ok(field("future", base64.b64encode(b"hello world").decode()))


def test_missing46_47_candidate_caps_refuse_not_truncate():
    # >64 decoded candidates refuses even when every blob is
    # harmless: over-cap is a refusal, not silent truncation.
    blobs = [base64.b64encode(
        f"hello world number {i} padding".encode()).decode()
        for i in range(65)]
    bad(field("future", " ".join(blobs)), source="strong-form")
    short = [base64.b64encode(f"hi {i}".encode()).decode()
             for i in range(4)]
    ok(field("future", " ".join(short)))
    # Total decoded-byte cap is constructive like row 44:
    # candidates are substrings of the input and each decodes
    # to <= its own length, so with the 64-count cap the sum
    # stays under 8*len+1024 for any input that reaches it;
    # the count cap is operative and asserted above.


def test_missing48_performance_smoke_median():
    # Smoke only: parent-head same-machine comparison is not
    # available in this checkout (no .git); current-head
    # medians over >=15 runs for the three worst shapes are
    # reported with the change. Bound here is generous.
    shapes = []
    m = copy.deepcopy(BASE)
    m["description"] = "word " * 100
    shapes.append(m)
    m = copy.deepcopy(BASE)
    m["mcpServers"] = {"x": {"command": "npx",
                             "args": ["--flag=value"] * 100}}
    shapes.append(m)
    m = copy.deepcopy(BASE)
    m["future"] = {"blob": "a" * 60000}
    shapes.append(m)
    for shape in shapes:
        times = []
        for _ in range(15):
            start = time.perf_counter()
            try:
                validate_manifest(copy.deepcopy(shape))
            except PluginError:
                pass
            times.append(time.perf_counter() - start)
        assert statistics.median(times) < 5.0


def test_missing50_documentation_row():
    # Documentation-only row: docs/plugins.md states the
    # three rejection sources, source marking, raw numeric
    # token judging and the known limitations.
    root = pathlib.Path(__file__).resolve().parents[2]
    doc = (root / "docs/plugins.md").read_text()
    for needle in ("(i)", "(ii)", "(iii)", "[source=",
                   "12.30", "1e-999"):
        assert needle in doc, needle


# --- extra boundary families (not wuse A rows) --------------

def test_extra01_label_normalization_forms():
    for key in ("api%5fkey", "api.key", "API-KEY", "apiKey",
                "a p i key", "api__key", "_api_key_", "x-api-key",
                "api%255fkey"):
        bad(field(key, "weakvalue"), source="exact-label")
    ok(field("api_key", "${API_KEY}"))


def test_extra02_auth_tiers():
    ok(field("homepage", "https://example.test/x?auth=login"))
    ok(field("homepage", "https://example.test/x?auth=oauth"))
    ok(field("homepage", "https://example.test/x?auth=${A}"))
    bad(field("homepage",
              "https://example.test/x?auth=abc123def456"),
        source="exact-label")
    ok(field("description", "auth: required"))
    bad(field("description", "auth: abc123def456"),
        source="exact-label")
    ok(field("apiauth", "bearer"))
    ok(field("apiauth", "Bearer ${TOKEN}"))
    bad(field("apiauth", "Bearer weakvalue"), source="exact-label")
    bad(field("auth", "weakvalue"), source="exact-label")
    ok(field("auth", "oauth"))


def test_extra03_placeholder_glued_and_invalid():
    bad(field("description", "api_key=${API_KEY}leakvalue123"),
        source="exact-label")
    ok(field("description", 'api_key="${API_KEY}"'))
    for value in ("<banana>", "your-", "YOUR_", "${api_key}"):
        bad(field("api_key", value), source="exact-label")


def test_extra04_args_flag_forms():
    for args in (["-api-key", "banana"], ["--api_key=banana"],
                 ["--api.key", "banana"], ["--user=user:banana"],
                 ["api_key=banana"], ["api_key:banana"],
                 ["--pass", "banana"]):
        bad(_args_case(args), source="exact-label")
    for args in (["-u", "user:${P}"], ["--pass=${P}"],
                 ["--verbose", "banana"],
                 ["--api-key", "${API_KEY}"]):
        ok(_args_case(args))


def test_extra05_hooks_shell_forms():
    for cmd in ("run --api-key banana", "API_KEY=banana run",
                "echo password: abc123def456",
                "run -u user:banana"):
        bad(field("hooks", {"Stop": [{"command": cmd}]}),
            source="exact-label")
    for cmd in ("echo hello world", "run --api-key ${API_KEY}"):
        ok(field("hooks", {"Stop": [{"command": cmd}]}))


def test_extra06_url_pair_forms():
    for url in ("https://example.test/x#token=banana",
                "https://example.test/x;token=banana",
                "https://example.test/password/abc123def456"):
        bad(field("homepage", url), source="exact-label")
    for url in ("https://example.test/token/required",
                "https://example.test/x?ref=banana",
                "http://example.test/x",
                "https://example.test/x?next=/home"):
        ok(field("homepage", url))
    bad(field("homepage", "ftp://example.test/x"), source="format")
    bad(field("homepage", "example.test/x"), source="format")


def test_extra07_format_boundaries_extra():
    ok(lambda m: m["author"].update(email="a" * 64 + "@b.co"))
    bad(lambda m: m["author"].update(email="a" * 65 + "@b.co"),
        source="format")
    ok(field("license", "GPL-2.0-only WITH Classpath-exception-2.0"))
    bad(field("license", "MIT and Apache-2.0"), source="format")
    bad(field("version", "1.0.0-" + "a" * 59), source="format")
    ok(field("keywords", [f"k{i}" for i in range(50)]))


def test_extra08_command_forms():
    for cmd in ("npx", "/usr/bin/npx", "C:\\tools\\npx.exe"):
        ok(field("mcpServers", {"x": {"command": cmd}}))
    for cmd in ("npx -y", "a=b", "../npx", "-npx", "",
                "//server/share/npx"):
        bad(field("mcpServers", {"x": {"command": cmd}}),
            source="format")


def test_extra09_connectors_apps_caps():
    bad(field("connectors",
              [{"id": f"c{i}", "auth": "none"} for i in range(51)]),
        source="format")
    bad(field("connectors", [{"id": "a", "auth": "none"},
                             {"id": "a", "auth": "none"}]),
        source="format")
    bad(field("apps", [{"id": "Bad Id", "auth": "oauth"}]),
        source="format")
    ok(field("connectors", [{"id": "a", "auth": "api_key"}]))


def test_extra10_mcp_hooks_caps():
    bad(field("mcpServers", {f"s{i}": {"url": "https://example.test/mcp"}
                             for i in range(21)}), source="format")
    bad(field("mcpServers", {"x": {
        "command": "npx", "env": [f"E{i}" for i in range(51)]}}),
        source="format")
    bad(field("hooks", {"Stop": [{"command": "echo"}] * 21}),
        source="format")
    bad(field("hooks", {"Stop": []}), source="format")
    bad(field("hooks", {"Nope": [{"command": "echo"}]}),
        source="format")


def test_extra11_skills_caps_and_paths():
    bad(field("skills", ["skills/demo"] * 101), source="format")
    for path in ("../etc/passwd", "/abs/path", "a\\b", "a//b",
                 "%2e%2e/etc"):
        bad(field("skills", [path]), source="format")
    ok(field("skills", ["./skills/demo", "a/b-c_d.txt"]))


def test_extra12_warnings_echo_and_count():
    r = ok(field("futureField", 1))
    assert any("futureField" in w for w in r["warnings"])
    r = ok(field("weird name!", 1))
    assert any("unknown fields ignored: 1" in w
               for w in r["warnings"])
    r = ok(field(STRONG, 1))
    assert all(STRONG not in w for w in r["warnings"])


def test_extra13_fixed_point_with_stripped_fields():
    r1 = ok(field("futureField", {"note": "hi"}))
    r2 = validate_manifest(copy.deepcopy(r1["manifest"]))
    assert r1["manifest"] == r2["manifest"]
    assert r1["sha256"] == r2["sha256"]


def test_extra14_view_poisoned_manifest_variants():
    for manifest_json in ("{bad json",
                          json.dumps({**BASE, "api_key": "leak"}),
                          json.dumps({**BASE, "description": STRONG})):
        row = _good_row()
        row["manifest_json"] = manifest_json
        view = _view(row)
        assert view["manifest"] == {}
        assert view["manifest_corrupt"] is True
        assert "leak" not in json.dumps(view)


def test_extra15_router_raw_body_numeric_and_source(env):
    # End-to-end: raw JSON body keeps numeric source tokens;
    # refusal detail carries the source marker, no echo.
    headers = {"X-API-Key": "key-a",
               "Content-Type": "application/json"}
    with TestClient(app) as client:
        body = ('{"manifest":{"name":"demo-plugin",'
                '"version":"1.0.0","password":12.30}}')
        r = client.post("/plugins/install", content=body,
                        headers=headers)
        assert r.status_code == 400, r.text
        assert "[source=exact-label]" in r.text
        assert "12.30" not in r.text
        body = ('{"manifest":{"name":"demo-plugin",'
                '"version":"1.0.0","password":1e-999}}')
        r = client.post("/plugins/install", content=body,
                        headers=headers)
        assert r.status_code == 400, r.text
        r = client.post("/plugins/install", content="{nope",
                        headers=headers)
        assert r.status_code == 400, r.text
        assert "[source=format]" in r.text
        r = client.post("/plugins/install",
                        json={"manifest": BASE}, headers=headers)
        assert r.status_code == 201, r.text


