# --- attempt50 matrix (B-ROOT single-entry audit) ----------
# Separator grammar is one definition: the same strong
# separator set must bind at every entry (binding, STR-04,
# CLI, query, fragment, comment, SSHPASS), tab glue runs
# fold, and legal controls stay legal at every entry.
_A50_SEPS = [": ", "=", " | ", " -> ", " => ", " :: ",
             " := ", ":-> ", "||", "->"]


def test_attempt50_separator_consistency_matrix():
    blocked = legal = 0
    for sep in _A50_SEPS:
        entries = [
            f"password{sep}hunter2x",
            f"Bearer{sep}Abc12345x",
            f"Basic{sep}Abc12345x",
            f"--password{sep}hunter2x",
            f"?sig{sep}hunter2x",
            f"#sig{sep}hunter2x",
            f"SSHPASS{sep}hunter2x",
        ]
        for text in entries:
            assert _prose_ids(text), text
            blocked += 1
        assert "FMT-TOML-04" in _comment_ids(
            f"# foo{sep}hunter2x"), sep
        blocked += 1
    # Tab glue runs fold like space glue runs.
    for text in ("api\t\tkey: hunter2x",
                 "token\tvalue: hunter2x",
                 "api \t key: hunter2x"):
        assert _prose_ids(text), text
        blocked += 1
    # Legal controls at every entry: placeholder-first and
    # metadata suffix / pinned pair stay legal.
    for sep in _A50_SEPS:
        for text in (f"password{sep}${{OCTOPUS_KEY}}",
                     f"Bearer{sep}${{OCTOPUS_KEY}}",
                     f"--api-key{sep}${{OCTOPUS_KEY}}",
                     f"?sig{sep}${{OCTOPUS_KEY}}",
                     f"tokenCount{sep}hunter2x"):
            assert _prose_ids(text) == set(), (
                text, _prose_ids(text))
            legal += 1
    assert _prose_ids("Basic authentication") == set()
    assert _prose_ids("password hunter2x") == set()
    legal += 2
    assert blocked >= 80 and legal >= 50, (blocked, legal)


def test_attempt50_holdout_separator_entry_combos():
    rng = _random.Random(int(_SEED[:16], 16) ^ 0xA50)
    seen = set()
    blocked = legal = 0
    failures = []

    def expect(text, should):
        nonlocal blocked, legal
        if (text, should) in seen:
            return
        seen.add((text, should))
        ids = _prose_ids(text)
        if should:
            blocked += 1
            if not ids:
                failures.append(text)
        else:
            legal += 1
            if ids:
                failures.append((text, ids))

    letters = "abcdefghijklmnopqrstuvwxyz"
    for _ in range(48):
        sep = rng.choice(_A50_SEPS)
        entry = rng.choice([
            "password{sep}{tok}", "Bearer{sep}Abc{tok}",
            "--token-value{sep}{tok}", "?jwt{sep}{tok}",
            "#code{sep}{tok}", "SSHPASS{sep}{tok}",
            "apiKeyValue{sep}{tok}"])
        tok = "".join(rng.choice(letters) for _ in range(6)) \
            + rng.choice("0123456789") + "x"
        expect(entry.format(sep=sep, tok=tok), True)
    for _ in range(36):
        sep = rng.choice(_A50_SEPS)
        entry = rng.choice([
            "password{sep}${{OCTOPUS_KEY}}",
            "tokenType{sep}{tok}",
            "--api-key{sep}${{OCTOPUS_KEY}}"])
        tok = "".join(rng.choice(letters) for _ in range(6)) \
            + rng.choice("0123456789") + "x"
        expect(entry.format(sep=sep, tok=tok), False)
    assert not failures, failures
    assert blocked >= 40 and legal >= 20, (blocked, legal)


# --- attempt51 matrix (7885223389 six items) ----------------
# B-ROOT/SEP: ; and ~ join the single _SEP_STRONG
# definition, so every entry consumes them identically.
# B-LBL: pwd is a label root component. B-STR05: slash
# runs fold across / and \\. B-FB: comment prose
# sentences stay legal, true assignments stay blocked.
# B-TEST: SALT 9096dd66... (7885223389) seeds holdout.
# M-PERF-R49 same-shape local: parent 8a33b53 7.048s vs
# attempt51 6.346s (200x4 prose shapes, 2026-12-20 ET).
_A51_SEPS = ["; ", " ~ ", ";", "~", ";; ", "~~ ",
             ";= ", "~> ", " ; ", " ~"]


def test_attempt51_matrix_counts_and_ids():
    blocked = legal = 0
    for sep in _A51_SEPS:
        for text in (f"password{sep}hunter2x",
                     f"Bearer{sep}Abc12345x",
                     f"Basic{sep}Abc12345x",
                     f"--password{sep}hunter2x",
                     f"?sig{sep}hunter2x",
                     f"#sig{sep}hunter2x",
                     f"SSHPASS{sep}hunter2x",
                     f"pwd{sep}hunter2x"):
            assert _prose_ids(text), text
            blocked += 1
        assert "FMT-TOML-04" in _comment_ids(
            f"# foo{sep}hunter2x"), sep
        blocked += 1
        for text in (f"password{sep}${{OCTOPUS_KEY}}",
                     f"Bearer{sep}${{OCTOPUS_KEY}}",
                     f"pwd{sep}required",
                     f"tokenCount{sep}hunter2x"):
            assert _prose_ids(text) == set(), (
                text, _prose_ids(text))
            legal += 1
    # pwd root component family + metadata exemption.
    for text in ("pwdValue=hunter2x", "pwd_value: hunter2x",
                 "pwd-value: hunter2x", "userPwd=hunter2x",
                 "pwdField=hunter2x", "PWD=hunter2x",
                 "--pwd hunter2x", "?pwd=hunter2x",
                 "pwd123: hunter2x"):
        assert _prose_ids(text), text
        blocked += 1
    for text in ("pwdCount: hunter2x", "pwdType: hunter2x",
                 "pwd: required", "pwdRequired: yes"):
        assert _prose_ids(text) == set(), (
            text, _prose_ids(text))
        legal += 1
    # Backslash slash-run userinfo, scheme independent.
    for text in (r"https:\\user:pass1234@host",
                 r"ftp:\\user:pass@host.example/",
                 r"ws:\/user:pass@host.example/",
                 r"https:/\user:pass@host.example/",
                 r"wss:\\\\:pass@host.example/"):
        assert "STR-05" in _prose_ids(text), text
        blocked += 1
    for text in (r"https:\\example.com/mcp",
                 r"https:\\user@example.com",
                 r"C:\Users\example\file.txt"):
        assert _prose_ids(text) == set(), (
            text, _prose_ids(text))
        legal += 1
    # Comment prose legal family vs true assignment.
    for text in ("# NOTE: See docs",
                 "# TODO: FIX THIS LATER",
                 "# WARNING: DO NOT SHARE",
                 "# NOTE: See the docs for details",
                 "# TODO: Update this later",
                 "# WARNING: Do not share this",
                 "# Info: This is fine",
                 "# FIXME: Refactor later please"):
        assert _comment_ids(text) == set(), (
            text, _comment_ids(text))
        legal += 1
    for text in ("# NOTE: hunter2x",
                 "# TODO: hunter2 extra",
                 "# WARNING: abcdefghijkl extra",
                 "# note: hunter2x locally",
                 "# foo: hunter2 extra words",
                 "# api_key: hunter2x"):
        assert "FMT-TOML-04" in _comment_ids(text), text
        blocked += 1
    # Nexus glm-5p3/deepseek sibling families.
    for text in ("password<=hunter2x", "password>=hunter2x",
                 "password!=hunter2x", "password<>hunter2x",
                 "password&&hunter2x", "password>>hunter2x",
                 "pwValue: hunter2x",
                 "passcodeValue: hunter2x",
                 "pswdValue: hunter2x",
                 "credValue: hunter2x",
                 "passValue: hunter2x",
                 r"https://user\hunter2x@example.com",
                 r"https://user%5Chunter2x@example.com",
                 r"//user\hunter2x@example.com",
                 "PWD_VALUE=/home/user"):
        assert _prose_ids(text), text
        blocked += 1
    for text in ("PWD=/home/user", "pwd: /home/user",
                 "passCount: hunter2x",
                 r"DOMAIN\user@example.com"):
        assert _prose_ids(text) == set(), (
            text, _prose_ids(text))
        legal += 1
    assert "FMT-TOML-04" in _comment_ids(
        "# NOTE = rotate the key monthly")
    blocked += 1
    assert blocked >= 100 and legal >= 50, (blocked, legal)


def test_attempt51_holdout_dimensions():
    # New SALT 9096dd66... seed samples every attempt49
    # family: cross-entry separators, pwd root,
    # backslash userinfo, comment prose.
    rng = _random.Random(int(_SEED[:16], 16) ^ 0xA51)
    seen = set()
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
    for _ in range(40):
        sep = rng.choice(_A51_SEPS + _A50_SEPS)
        entry = rng.choice([
            "password{sep}{tok}", "Bearer{sep}Abc{tok}",
            "--password{sep}{tok}", "?sig{sep}{tok}",
            "SSHPASS{sep}{tok}", "pwdValue{sep}{tok}",
            "userPwd{sep}{tok}"])
        expect(entry.format(sep=sep, tok=tok()),
               True, "H51-entry")
    for scheme in ("https", "ftp", "ws", "wss", "http"):
        for slashes in ("\\\\", "\\/", "/\\", "\\\\\\\\"):
            expect(f"{scheme}:{slashes}user:pass@h.example/",
                   True, "H51-userinfo")
    for text in ("# NOTE: hunter2x", "# TODO: hunter2 x",
                 "# note: hunter2x locally"):
        expect(text, True, "H51-comment", comment=True)
    for _ in range(36):
        sep = rng.choice(_A51_SEPS + _A50_SEPS)
        entry = rng.choice([
            "password{sep}${{OCTOPUS_KEY}}",
            "pwdCount{sep}{tok}", "tokenType{sep}{tok}"])
        expect(entry.format(sep=sep, tok=tok()),
               False, "H51-legal")
    for text in ("# NOTE: See docs",
                 "# TODO: FIX THIS LATER",
                 "# WARNING: DO NOT SHARE",
                 "# Info: This is fine"):
        expect(text, False, "H51-prose", comment=True)
    assert not failures, failures
    assert blocked >= 60 and legal >= 25, (blocked, legal)


