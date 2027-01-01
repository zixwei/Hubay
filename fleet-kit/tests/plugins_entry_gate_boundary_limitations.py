# --- boundary table, 34 rows (not wuse B rows) ---------------
# (row, mutator, passes, source-if-refused)

def _b_table():
    return [
        ("B01", field("name", "a"), True, None),
        ("B02", field("name", "a" * 64), True, None),
        ("B03", field("name", "a" * 65), False, "format"),
        ("B04", field("name", "my_plugin"), True, None),
        ("B05", field("name", "a--b"), False, "format"),
        ("B06", field("version", "1.0.0-alpha.1"), True, None),
        ("B07", field("version", "01.0.0"), False, "format"),
        ("B08", field("password", 999), True, None),
        ("B09", field("password", 1000), False, "exact-label"),
        ("B10", field("password", 0.001), False, "exact-label"),
        ("B11", field("password", True), True, None),
        ("B12", field("password", None), True, None),
        ("B13", field("api_key", ""), True, None),
        ("B14", field("api_key", "x"), False, "exact-label"),
        ("B15", field("description", "password is required"),
         True, None),
        ("B16", field("description", "password is abc123def456"),
         False, "strong-form"),
        ("B17", field("homepage",
                      "https://example.test/x?auth=login"),
         True, None),
        ("B18", field("authsession", "session-v2"), True, None),
        ("B19", field("authsession", "session-v2x"), False,
         "exact-label"),
        ("B20", _args_case(["--api-key=", "banana"]), False,
         "exact-label"),
        ("B21", _args_case(["--api-key=", "${API_KEY}"]), True, None),
        ("B22", field("hooks", {"Stop": [{"command": "echo done"}]}),
         True, None),
        ("B23", field("mcpServers", {"x": {"command": "npx",
                                           "env": ["API_KEY"]}}),
         True, None),
        ("B24", field("mcpServers", {"x": {"command": "npx",
                                           "env": ["api_key"]}}),
         False, "format"),
        ("B25", field("interface", {"displayName": "Demo",
                                    "category": "tools",
                                    "brandColor": "#fff"}),
         True, None),
        ("B26", field("interface", {"displayName": "Demo",
                                    "category": "tools",
                                    "brandColor": "#ffff"}),
         False, "format"),
        ("B27", field("license", "(MIT OR Apache-2.0)"), True, None),
        ("B28", field("license", "(MIT"), False, "format"),
        ("B29", field("repository", "git@github.com:you/demo.git"),
         True, None),
        ("B30", field("repository",
                      "https://user:pass@example.test/x.git"),
         False, "strong-form"),
        ("B31", field("description", "token url is https://x.test"),
         True, None),
        ("B32", field("future", {"nested": {"api_key": "leak"}}),
         False, "exact-label"),
        ("B33", field("future", {"nested": {"note": "hi"}}),
         True, None),
        ("B34", field("description", STRONG), False, "strong-form"),
    ]


def test_boundary_table_34_rows():
    rows = _b_table()
    assert len(rows) == 34
    for row_id, mut, passes, source in rows:
        if passes:
            ok(mut)
        else:
            err = bad(mut, source=source)
            assert err.status == 400, row_id


# --- known-limitation pins, 15 rows (not wuse L rows) --------
# Each row pins a documented limitation: the value passes by
# design (not an exact label / not strong form / information
# already lost), and is stripped or format-bound.

def test_limitation_pins_15_rows():
    cases = [
        ("L1 descriptive name weak value",
         field("tenant_key", "weakvalue")),
        ("L2 plural deformation", field("passwords", "weakvalue")),
        ("L3 leet deformation", field("p4ssword", "weakvalue")),
        ("L4 float 12.30 lost tail zero", field("password", 12.30)),
        ("L5 bool bound value", field("password", True)),
        ("L6 null bound value", field("password", None)),
        ("L7 hooks variable indirection",
         field("hooks", {"Stop": [
             {"command": "X=weakvalue; run --api-key $X"}]})),
        ("L8 session query weak value",
         field("homepage", "https://example.test/x?session=weak")),
        ("L9 bare key/code outside query", field("key", "weakvalue")),
        ("L10 prose ordinary word",
         field("description", "api key is required for setup")),
        ("L11 short slug identifier", field("name", "abc")),
        ("L12 auth query slug action",
         field("homepage", "https://example.test/x?auth=login")),
        ("L13 env name is a reference",
         field("mcpServers", {"x": {"command": "npx",
                                    "env": ["DEMO_API_TOKEN"]}})),
        ("L14 server name exact-label slug",
         field("mcpServers",
               {"api-key": {"url": "https://example.test/mcp"}})),
        ("L15 numeric total under 4", field("password", 123)),
    ]
    assert len(cases) == 15
    for _label, mut in cases:
        ok(mut)
    # The same values in strong form still refuse (iii):
    # limitations cover weak values only.
    bad(field("tenant_key", STRONG), source="strong-form")
    bad(field("passwords", STRONG), source="strong-form")


