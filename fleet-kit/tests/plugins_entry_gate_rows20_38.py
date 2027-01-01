# --- rows 20-33: placeholders / args / hooks / caps -----------

def test_missing20_23_placeholder_forms():
    for value in ("ref:API_KEY", "vault:API_KEY",
                  "file:secrets/key.txt", "file:./secrets/key",
                  "env:API_KEY", "${API_KEY}", "$API_KEY",
                  "{{API_KEY}}"):
        ok(field("api_key", value))
    for value in ("file:../etc/passwd", "file:/etc/passwd",
                  "ref:", "vault:API-KEY", "env:api_key",
                  "${api_key}", "$api_key"):
        bad(field("api_key", value), source="exact-label")
    # Bracket closed set, every word.
    for word in ("redacted", "placeholder", "example", "token",
                 "api-key", "secret", "your-key", "API_KEY"):
        ok(field("api_key", f"<{word}>"))
    bad(field("api_key", "<banana>"), source="exact-label")
    # Placeholder word closed set, every word.
    for word in ("redacted", "example", "placeholder",
                 "changeme", "none", "null", "oauth", "api_key",
                 "apikey", "your-api-key", "YOUR-API-KEY",
                 "YOUR_API_KEY"):
        ok(field("api_key", word))
    # Repeat forms x{3,} / *{3,} / .{3,}; shorter rejects.
    for value in ("xxx", "xxxx", "***", "...."):
        ok(field("api_key", value))
    for value in ("xx", "**", "..", "your-", "YOUR_"):
        bad(field("api_key", value), source="exact-label")


def test_missing24_placeholder_does_not_exempt_strong():
    bad(field("description", "api_key=${API_KEY} " + STRONG),
        source="strong-form")
    # Exact-label binding is judged at the raw layer before
    # the strong-form value scan, so this refusal is (ii);
    # under a non-exact name the same value is (iii).
    bad(field("api_key", STRONG), source="exact-label")
    bad(field("future", STRONG), source="strong-form")
    bad(field("api_key", "${API_KEY}" + "x" * 30),
        source="exact-label")


def _args_case(args):
    return lambda m: m.update(mcpServers={
        "x": {"command": "npx", "args": args}})


def test_missing25_26_args_concat_and_jwt_split():
    # Adjacent joins (no separator and space) rescan strong.
    bad(_args_case(["sk-", "a" * 39]), source="strong-form")
    bad(_args_case(["Authorization:", "Bearer", "leakvalue123"]),
        source="strong-form")
    ok(_args_case(["--verbose", "banana"]))
    jwt = "eyJ" + "a" * 10 + ".eyJ" + "b" * 10 + "." + "c" * 10
    bad(_args_case([jwt]), source="strong-form")
    parts = jwt.split(".")
    bad(_args_case([parts[0] + ".", parts[1] + ".", parts[2]]),
        source="strong-form")
    bad(_args_case(parts), source="strong-form")
    bad(_args_case([parts[0] + "." + parts[1] + ".", parts[2]]),
        source="strong-form")


def test_missing27_hooks_variable_indirection_limitation():
    # Limitation pin: shell variable indirection is not
    # dataflow-tracked; a weak indirect value passes. The
    # direct literal and a strong-form value still reject.
    ok(field("hooks", {"Stop": [
        {"command": "X=weakvalue; run --api-key $X"}]}))
    ok(field("hooks", {"Stop": [
        {"command": "export K=weakvalue && run $K"}]}))
    bad(field("hooks", {"Stop": [
        {"command": "run --api-key weakvalue"}]}),
        source="exact-label")
    bad(field("hooks", {"Stop": [
        {"command": f"X={STRONG}; run $X"}]}),
        source="strong-form")


def test_missing28_source_type_and_length():
    from app.plugins import _source_checked
    for value in (123, None, ["x"], "x" * 201,
                  "https://example.test/" + "a" * 190):
        with pytest.raises(PluginError) as caught:
            _source_checked(value)
        assert caught.value.source == "format"
    assert _source_checked("") == ""
    assert _source_checked("demo-plugin") == "demo-plugin"
    assert _source_checked("https://example.test/x")
    # Exact-label query inside source rejects as (ii).
    with pytest.raises(PluginError) as caught:
        _source_checked("https://example.test/x?api_key=banana")
    assert caught.value.source == "exact-label"
    assert "banana" not in caught.value.message


def test_missing29_mcp_exactly_one_command_or_url():
    bad(field("mcpServers", {"x": {"env": ["A"]}}), source="format")
    bad(field("mcpServers", {"x": {
        "command": "npx", "url": "https://example.test/mcp"}}),
        source="format")
    ok(field("mcpServers", {"x": {"command": "npx"}}))
    ok(field("mcpServers", {"x": {"url": "https://example.test/mcp"}}))


def test_missing30_default_prompt_caps():
    def dp(value):
        return lambda m: m["interface"].update(defaultPrompt=value)
    ok(dp("hello"))
    ok(dp(["a"] * 10))
    ok(dp([]))
    bad(dp([""]), source="format")
    bad(dp(["a"] * 11), source="format")
    bad(dp(["x" * 501]), source="format")
    bad(dp("x" * 501), source="format")
    bad(dp(123), source="format")


def test_missing31_url_caps_and_charset_per_field():
    long_url = "https://example.test/" + "a" * 480  # 501 chars
    setters = [
        lambda m, u: m.update(homepage=u),
        lambda m, u: m.update(repository=u),
        lambda m, u: m["interface"].update(websiteURL=u),
        lambda m, u: m["interface"].update(privacyPolicyURL=u),
        lambda m, u: m["interface"].update(termsOfServiceURL=u),
        lambda m, u: m.update(mcpServers={"x": {"url": u}}),
    ]
    for setter in setters:
        bad(lambda m, s=setter: s(m, long_url), source="format")
        bad(lambda m, s=setter: s(
            m, "https://example.test/a b"), source="format")
        bad(lambda m, s=setter: s(
            m, "https://example.test\\a"), source="format")
        bad(lambda m, s=setter: s(
            m, "https://example.test/\x01"), source="format")
    # author.url cap is 300.
    bad(lambda m: m["author"].update(
        url="https://example.test/" + "a" * 285), source="format")
    ok(lambda m: m["author"].update(url="https://example.test/x"))
    bad(field("homepage", "https://example.test:0/x"),
        source="format")
    bad(field("homepage", "https://example.test:65536/x"),
        source="format")
    ok(field("homepage", "https://example.test:443/x"))


def test_missing32_args_caps_and_control_chars():
    bad(_args_case(["a" * 301]), source="format")
    bad(_args_case(["--x"] * 101), source="format")
    bad(_args_case(["a\x01b"]), source="format")
    bad(_args_case(["a\nb"]), source="format")
    bad(_args_case(["a\tb"]), source="format")
    bad(_args_case([123]), source="format")
    ok(_args_case(["a" * 300]))
    ok(_args_case(["--x"] * 100))


def test_missing33_prose_caps_and_charset_per_field():
    setters = [  # (setter, cap)
        (lambda m, v: m.update(description=v), 500),
        (lambda m, v: m["author"].update(name=v), 300),
        (lambda m, v: m["interface"].update(displayName=v), 500),
        (lambda m, v: m["interface"].update(shortDescription=v), 500),
        (lambda m, v: m["interface"].update(longDescription=v), 500),
        (lambda m, v: m["interface"].update(developerName=v), 500),
        (lambda m, v: m["interface"].update(category=v), 64),
    ]
    for setter, cap in setters:
        ok(lambda m, s=setter, c=cap: s(m, "x" * c))
        bad(lambda m, s=setter, c=cap: s(m, "x" * (c + 1)),
            source="format")
        bad(lambda m, s=setter: s(m, "a\x01b"), source="format")
        ok(lambda m, s=setter: s(m, "a\nb\tc"))


# --- rows 34-38: strong forms / server name / 404 / view ------

def test_missing34_sshpass_strong_form():
    bad(field("description", "sshpass -p leakpass ssh host"),
        source="strong-form")
    bad(field("hooks", {"Stop": [
        {"command": "sshpass -p leakpass ssh host"}]}),
        source="strong-form")
    ok(field("description", "sshpass -p ${PASS} ssh host"))


def test_missing35_decoded_strong_variants():
    variants = [
        STRONG.replace("-", "%2D"),                    # percent
        STRONG.replace("-", "%252D"),                  # double pct
        base64.b64encode(STRONG.encode()).decode(),    # base64
        STRONG.encode().hex(),                         # hex
        "sk\\u002d" + "a" * 39,                        # \u escape
        "\\u0073k-" + "a" * 39,
        codecs.encode(STRONG, "rot_13"),               # rot13
    ]
    for value in variants:
        bad(field("description", "note " + value),
            source="strong-form")


def test_missing36_server_name_layer_exemption():
    # Server names judge slug + strong form only, not exact
    # labels: exact-label-shaped slug names pass.
    for name in ("api-key", "token", "password", "secret"):
        ok(field("mcpServers",
                 {name: {"url": "https://example.test/mcp"}}))
    bad(field("mcpServers",
              {STRONG: {"url": "https://example.test/mcp"}}),
        source="strong-form")
    bad(field("mcpServers",
              {"Bad Name": {"url": "https://example.test/mcp"}}),
        source="format")


def test_missing37_404_never_echoes_plugin_id(env):
    secret_id = "sk-" + "b" * 39
    for call in (lambda: set_enabled("tenant-a", secret_id, True),
                 lambda: uninstall("tenant-a", secret_id),
                 lambda: update_check("tenant-a", secret_id, "1.0.0")):
        with pytest.raises(PluginError) as caught:
            call()
        assert caught.value.status == 404
        assert secret_id not in caught.value.message
        assert caught.value.source is None


def _good_row():
    return {"tenant_id": "t", "plugin_id": "demo-plugin",
            "name": "demo-plugin", "version": "1.0.0",
            "manifest_json": json.dumps(BASE),
            "manifest_sha256": "a" * 64, "enabled": 0,
            "risk": "low", "risk_acknowledged": 0,
            "risk_ack_version": "", "risk_ack_sha256": "",
            "source": "", "installed_at": "2026-12-20T00:00:00+00:00",
            "updated_at": "2026-12-20T00:00:00+00:00"}


def test_missing38_view_all_columns_rechecked():
    assert "manifest_corrupt" not in _view(_good_row())
    cases = [("plugin_id", "Bad Id!"), ("plugin_id", "x" * 65),
             ("name", "Bad Name"), ("version", "1.0"),
             ("manifest_sha256", "zz"),
             ("manifest_sha256", "A" * 64),
             ("risk_ack_sha256", "zz"),
             ("risk_ack_version", "not-semver"),
             ("installed_at", "yesterday"),
             ("updated_at", "2026-13-99T99:99:99+00:00"),
             ("source", "https://user:pass@example.test/")]
    for col, value in cases:
        row = _good_row()
        row[col] = value
        view = _view(row)
        assert view[col] == "", (col, value)
        assert view["manifest_corrupt"] is True
        if len(value) > 8:  # distinctive values never echo
            assert value not in json.dumps(view)
    row = _good_row()
    row["risk"] = "medium"
    view = _view(row)
    assert view["risk"] == "high" and view["manifest_corrupt"]
    # Poisoned stored manifest: exact label with a raw-token
    # numeric (1e-999) degrades, never echoes.
    row = _good_row()
    row["manifest_json"] = (
        '{"name":"demo-plugin","version":"1.0.0","password":1e-999}')
    view = _view(row)
    assert view["manifest"] == {} and view["manifest_corrupt"]


