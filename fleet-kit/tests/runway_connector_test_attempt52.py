# --- attempt52 matrix (7885864650 five items) ---------------
# B-SEP operator-run grammar, B-LBL ident boundary,
# B-STR05 authority grammar, B-FB comment prose pipeline,
# B-TEST new SALT a4527849... seen seeded from matrix.
_A52_OPS = ["&", "!", "-=", "+=", "*=", "/=", "%=", "^=",
            "&=", "-->", "&;", "➔", "⟶", "⟹", "↔", "⇔",
            "↦", "←", "⇐", "➡", ":];", ":};", ";];", ":);"]
_A52_BLOCKED = (
    [f"password{op}hunter2x" for op in _A52_OPS]
    + [f"Bearer{op}Abc12345x" for op in _A52_OPS[:12]]
    + [f"Basic{op}Abc12345x" for op in _A52_OPS[:12]]
    + [f"--password{op}hunter2x" for op in _A52_OPS[:12]]
    + [f"?sig{op}hunter2x" for op in _A52_OPS[:12]]
    + [f"#sig{op}hunter2x" for op in _A52_OPS[:12]]
    + [f"SSHPASS{op}hunter2x" for op in _A52_OPS[:12]]
    + ["password%26hunter2x", "password%21hunter2x",
       "password: [ hunter2x ]", "password: ( hunter2x )",
       "?sig&&&hunter2x", "?sig;&hunter2x", "?sig~&hunter2x",
       '?sig="hunter2x"', "?sig='hunter2x'",
       "_pwd=hunter2x", "9pwd=hunter2x", "_password=hunter2x",
       "_api_key=hunter2x", "--_pwd=hunter2x",
       "?_pwd=hunter2x", "#_pwd=hunter2x",
       "//user:pass@host", "\\\\user:pass@host",
       "/\\user:pass@host", "\\/user:pass@host",
       "//:pass@host", "https:user:pass@host",
       "http:user:pass@host", "ws:user:pass@host",
       "wss:user:pass@host", "ftp:user:pass@host",
       "https://user:pass1234\\@host",
       "https://user:pass1234\\\\@host",
       "https://user:pass1234/@host",
       "https://user:\\pass1234@host",
       "pwd=/home/user123/app"]
)
_A52_LEGAL = [
    "pwd=/home/user/my-app", "pwd=/home/user/",
    "pwd=/home/user/file.txt", "pwd=/home/user/.config",
    "pwd=~/my-project", "//user@host",
    "https://user@example.com", "C:\\Users\\example\\file.txt",
    "password: <your-password>", "<API_KEY>",
    "<your_api_key>", "<REPLACE_ME>", "<hunter2x>",
    'password = "<your-password>"',
    "password: {{API_KEY}}", "password: required",
    "password-hunter2x", "tokenCount=hunter2x",
]
_A52_COMMENT_LEGAL = [
    "# NOTE: See docs v2", "# TODO: Fix bug 123",
    "# NOTE: Updated 2026-12-20",
    "# NOTE: See https://example.com/docs",
    "# NOTE: See docs (v2)",
    "# NOTE: International docs are ready",
    "# Note: see docs", "# Todo: update this later",
    "# FOO is ready",
    "# NOTE: OCTOPUS_CODEX_AGENT_KEY is set",
    "# password: ${OCTOPUS_KEY}", "# FOO = ${BAR}",
    "# password: required", "# pwd: /home/user",
]
_A52_COMMENT_BLOCKED = [
    "# foo = Abcdefghij extra", "# foo -> Abcdefghij extra",
    "# foo: aBcDeFgHiJ extra", "# api_key: hunter2x",
    "# NOTE: hunter2x",
]


def test_attempt52_matrix_counts_and_ids():
    from collections import Counter
    dist = Counter()
    for text in _A52_BLOCKED:
        ids = _prose_ids(text)
        assert ids, text
        dist.update(ids)
    for text in _A52_LEGAL:
        assert _prose_ids(text) == set(), (
            text, _prose_ids(text))
    # Bearer/Basic descriptive pair symmetric.
    for text in ("Bearer authentication",
                 "Bearer: authentication",
                 "Basic authentication",
                 "Basic: authentication"):
        assert _prose_ids(text) == set(), text
    for text in _A52_COMMENT_LEGAL:
        assert _comment_ids(text) == set(), (
            text, _comment_ids(text))
    for text in _A52_COMMENT_BLOCKED:
        assert "FMT-TOML-04" in _comment_ids(text), text
        dist["FMT-TOML-04"] += 1
    # ID distribution assertions补 50/51/52 families.
    assert dist["LBL-04"] >= 40, dist
    assert dist["STR-05"] >= 10, dist
    assert dist["STR-04"] >= 10, dist
    assert dist["LBL-02"] >= 5, dist
    assert len(_A52_BLOCKED) >= 100
    assert len(_A52_LEGAL) + len(_A52_COMMENT_LEGAL) >= 30


def test_attempt52_holdout_dimensions():
    # Seen seeded from the matrix itself (true dedup,
    # B-TEST-R51): holdout samples never repeat a
    # matrix string, dimensions cover operator runs,
    # arrows, wrap interleave, label prefixes,
    # authority forms, comment prose/placeholder, and
    # fragment/Basic entries.
    rng = _random.Random(int(_SEED[:16], 16) ^ 0xA52)
    seen = {(t, True) for t in _A52_BLOCKED}
    seen |= {(t, False) for t in _A52_LEGAL}
    seen |= {(t, False) for t in _A52_COMMENT_LEGAL}
    seen |= {(t, True) for t in _A52_COMMENT_BLOCKED}
    blocked = legal = 0
    failures = []

    def expect(text, should, family, comment=False):
        nonlocal blocked, legal
        if (text, should) in seen:
            return
        seen.add((text, should))
        ids = _comment_ids(text) if comment \
            else _prose_ids(text)
        if should:
            blocked += 1
            if not ids:
                failures.append((family, text))
        else:
            legal += 1
            if ids:
                failures.append((family, text, ids))

    letters = "abcdefghijklmnopqrstuvwxyz"
    tok = lambda: "".join(
        rng.choice(letters) for _ in range(6)) + \
        rng.choice("0123456789") + "x"
    for _ in range(60):
        op = rng.choice(_A52_OPS)
        entry = rng.choice([
            "password{op}{tok}", "Bearer{op}Abc{tok}",
            "Basic{op}Abc{tok}", "--password{op}{tok}",
            "?sig{op}{tok}", "#sig{op}{tok}",
            "#jwt{op}{tok}", "SSHPASS{op}{tok}",
            "_token{op}{tok}", "9secret{op}{tok}"])
        expect(entry.format(op=op, tok=tok()),
               True, "H52-entry")
    for scheme in ("https", "http", "ws", "wss", "ftp"):
        expect(f"{scheme}:user:{tok()}@h.example/",
               True, "H52-authority")
        expect(f"//user:{tok()}@h.example/",
               True, "H52-authority")
    for text in ("# NOTE: See the guide v3",
                 "# Todo: check docs later",
                 "# WARNING: Read docs first"):
        expect(text, False, "H52-prose", comment=True)
    for _ in range(40):
        op = rng.choice(_A52_OPS)
        entry = rng.choice([
            "password{op}${{OCTOPUS_KEY}}",
            "Basic{op}${{OCTOPUS_KEY}}",
            "#sig{op}${{OCTOPUS_KEY}}",
            "tokenCount{op}{tok}"])
        expect(entry.format(op=op, tok=tok()),
               False, "H52-legal")
    assert not failures, failures
    assert blocked >= 60 and legal >= 30, (blocked, legal)


def test_attempt52_entry_gate_b_gaps():
    # Entry-gate supplement 7886517506 B1-B12 (clauses
    # M1'/M3'/M4'/N9): each gap gets a pinned assertion
    # plus its nearest legal complement.
    counts = {}

    def fam(name, blocked, legal):
        for text, rule in blocked:
            assert rule in _prose_ids(text), (name, text)
        for text in legal:
            assert _prose_ids(text) == set(), (
                name, text, _prose_ids(text))
        counts[name] = (len(blocked), len(legal))

    # B1 M1'.1: colon before prefix is a token start.
    fam("M1p", [(":sk-abcdefgh", "STR-01"),
                ("key:sk-abcdefgh", "STR-01"),
                ("(sk-abcdefgh)", "STR-01")],
        ["task-abcdefgh", "x_sk-abcdefgh",
         "x-sk-abcdefgh"])
    # B2 M1'.3: multi-start scan; first start non-hit
    # (short suffix / non-start substring), later hit.
    fam("M1p-scan",
        [("task-abcdefgh then sk-abcdefgh", "STR-01"),
         ("sk-abcdefg sk-abcdefgh", "STR-01"),
         ("word word ghp_abcdefgh", "STR-01")],
        ["sk-abcdefg only", "task-abcdefgh only"])
    # B3 M1'.4: AIza/AKIA exact-length branches are
    # substring hits, no token-start requirement.
    fam("M1p-exact",
        [("x" + "AIza" + "A" * 35, "STR-01"),
         ("x" + "AKIA" + "A" * 16 + "Z", "STR-01")],
        ["AIza" + "G" * 34, "AKIA" + "G" * 15])
    # B9 M4'.2: internal symbols . _ ~ + / = boundary
    # pairs (len 3 legal / len 4 blocked), like '-'.
    for sym in "._~+/=-":
        assert _prose_ids(
            f"password: a{sym}b") == set(), sym
        assert "LBL-04" in _prose_ids(
            f"password: a{sym}bc"), sym
    counts["M4p-sym"] = (7, 7)
    # B12 M4'.5: Bearer hunter2 pinned STR-04 exactly.
    assert "STR-04" in _prose_ids("Bearer hunter2")
    assert "STR-04" in _prose_ids("Basic hunter2")
    assert _prose_ids("Bearer <redacted>") == set()
    counts["M4p-bearer"] = (2, 1)

    toml_base = (
        '[mcp_servers.octopus]\n'
        'url = "https://octopus.example.com/mcp"\n'
        'auth = "oauth"\n')
    # B4 M3'.2/.5: TOML single-layer \U strong form
    # rejected via parsed value (and raw double-scan).
    ids = _scan_template(
        "codex-config.toml",
        (toml_base + 'x = "\\U00000073k-abcdefgh"\n')
        .encode())
    assert "STR-01" in ids, ids
    assert "STR-01" in _parsed_string_ids(
        "url", "sk-abcdefgh")
    # B5 M3'.5: double-layer \U decoding to an
    # ordinary word stays legal (comment + prose).
    assert _scan_template(
        "codex-config.toml",
        (toml_base + "# note \\\\U0000004Fctopus ready\n")
        .encode()) == []
    assert _prose_ids(
        "note \\\\U0000004Fctopus ready") == set()
    # B6 M3'.3: short / non-hex / surrogate \U stays
    # literal, no replacement, no rejection for the
    # sequence itself.
    for lit in ("\\U000073", "\\U0000007g",
                "\\U0000D800", "\\U0000DFFF",
                "\\U00110000"):
        assert _second_layer(lit + "x") == lit + "x", lit
        assert _prose_ids(
            f"note \\\\{lit[1:]} ordinary") == set(), lit
    assert _second_layer(
        "\\U00000073k-abcdefgh") == "sk-abcdefgh"
    # B8 M3'.4: depth limit explicit. Design depth
    # <=2; triple-escaped strong form is still
    # rejected on this head (raw/normalize scan,
    # stronger than the limit), triple-escaped
    # ordinary word stays legal. Known limitation
    # beyond depth 2 recorded, not silent.
    assert "STR-01" in _prose_ids(
        "note \\\\\\\\U00000073k-abcdefgh")
    assert _prose_ids(
        "note \\\\\\\\U0000004Fctopus ready") == set()
    counts["M3p"] = (3, 3)
    # B7 M3'.1: rejection cites rule ID + file name
    # and never echoes the value. Source-layer /
    # field-path citation is not exposed by the
    # _scan_template interface (IDs only): UNKNOWN,
    #待验位置 _scan_template return shape.
    try:
        _assert_template_ok(
            "codex-config.toml",
            (toml_base
             + 'x = "\\U00000073k-abcdefgh"\n').encode())
        raise AssertionError("expected rejection")
    except AssertionError as exc:
        msg = str(exc)
        assert "STR-01" in msg and \
            "codex-config.toml" in msg, msg
        assert "abcdefgh" not in msg, msg
    # B10 N9.1: M1'/M3'/M4' families counted
    # separately, blocked and legal columns apart.
    assert counts["M1p"][0] >= 3 and counts["M1p"][1] >= 3
    assert counts["M3p"][0] >= 3 and counts["M3p"][1] >= 3
    assert counts["M4p-sym"] == (7, 7)
    assert counts["M4p-bearer"][0] >= 2
    # B11 N9.3: 32768B registry total boundary.
    # Pad templates with whitespace/comment lines
    # (per-file <=4096B, line <=512B, <=100 lines)
    # to exactly 32768: no FMT-SIZE-01; +1B: capped.
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        raws = {name: (TEMPLATES / name).read_bytes()
                for name in _REGISTRY}
        total = sum(len(r) for r in raws.values())
        names = sorted(raws)
        idx = 0
        while total < 32768:
            name = names[idx % len(names)]
            idx += 1
            room = 4096 - len(raws[name])
            if room <= 0:
                continue
            pad = min(room, 32768 - total, 400)
            if name.endswith((".toml", ".env.example")):
                line = b"# " + b"a" * (pad - 3) + b"\n"
            else:
                line = b" " * (pad - 1) + b"\n"
            assert len(line) == pad
            raws[name] += line
            total += pad
        assert total == 32768
        for name, raw in raws.items():
            assert len(raw) <= 4096, name
            (root / name).write_bytes(raw)
        assert "FMT-SIZE-01" not in \
            _scan_registry_dir(root)
        (root / "runway-mcp.json").write_bytes(
            raws["runway-mcp.json"] + b" ")
        assert "FMT-SIZE-01" in _scan_registry_dir(root)


