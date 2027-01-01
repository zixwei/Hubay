# --- attempt53 matrix (7886807129 eight items) --------------
# B-SEP-R52a space-interleaved operator pairs, B-SEP-R52b
# category-classified run, B-LBL-R52 plural stems,
# B-BIND-R52 placeholder suffix, B-ESC-R52 escape spelling
# + confusable label, B-FB-R52 comment prose / placeholder
# opening / parsed pwd, B-PERF-R52 linear scan,
# B-TEST-R52 new SALT 2976af1e... holdout dimensions.
_PH53 = "$" + "{API_KEY}"
_A53_OPS = [":", "=", "|", ";", "~", "<", ">", "&", "!",
            ":=", "=>", "->", "==", "::", "!=", "<=", ">="]
_A53_BLOCKED = (
    [f"password{a} {b}hunter2x"
     for a in _A53_OPS for b in _A53_OPS[::3]]
    + [f"password{a}\t{b} hunter2x"
       for a in _A53_OPS[::2] for b in _A53_OPS[1::3]]
    + [f"password{a}\u00a0{b}hunter2x"
       for a in _A53_OPS[::3] for b in _A53_OPS[2::3]]
    + [f"{entry}{a} {b}hunter2x"
       for entry in ("Bearer", "Basic", "--password",
                     "?sig", "#sig", "SSHPASS")
       for a, b in ((":", "="), ("=", ":"), (":", "=>"))]
    + ["password\u2022=hunter2x", "password\\=hunter2x",
       "password\u2261=hunter2x", "password\u2014=hunter2x",
       "password\u00d7=hunter2x", "?sig\\=hunter2x",
       "password\u27a2hunter2x", "password\u27a4hunter2x",
       "password\u2798hunter2x",
       "password\U0001f812hunter2x",
       "password\u2261hunter2x", "password\u2254hunter2x",
       "password\u2236hunter2x", "password\u2223hunter2x",
       "password\u2014hunter2x", "password\u2013hunter2x",
       "password--hunter2x", "password -- hunter2x",
       "password - hunter2x", "password- hunter2x",
       "password -hunter2x"]
    + [f"{lab}=hunter2x" for lab in (
        "passwords", "tokens", "secrets", "api_keys",
        "apiKeys", "access_tokens", "private_keys",
        "client_secrets", "passwds", "pwds", "cookies",
        "credentials", "authorizations", "passphrases",
        "passcodes", "session_keys", "bearer_tokens")]
    + [f"?{lab}=hunter2x" for lab in (
        "sigs", "signatures", "codes", "sids", "jwts",
        "keys")]
    + [f"password={ph}{suf}"
       for ph in (_PH53, "{{API_KEY}}", "<API_KEY>",
                  "<your-password>", "$API_KEY")
       for suf in ("hunter2x", "-hunter2x", "_hunter2x")]
    + [f"?sig={_PH53}hunter2x",
       f"SSHPASS={_PH53}hunter2x",
       f"password: $API_KEYhunter2x",
       f'password="{_PH53}"hunter2x']
    + [r"password\x26hunter2x", r"password\u{26}hunter2x",
       r"password\046hunter2x", r"password\x{26}hunter2x",
       r"?sig\x3dhunter2x", r"password\u0026hunter2x",
       "password&#38;hunter2x", "password%26hunter2x",
       "p\u0430ssword=hunter2x",
       "passw\u03bfrd=hunter2x",
       "passw\u043erd=hunter2x",
       "t\u043eken=hunter2x", "s\u0435cret=hunter2x"]
    + ["password: [ hunter2x ]", "password: ( hunter2x )",
       "password: { hunter2x }", "password: [hunter2x]"]
)
_A53_LEGAL = [
    "password-hunter2x", "password+hunter2x",
    "password/hunter2x", "password\u2022hunter2x",
    "password\u00b7hunter2x", "password\u00bbhunter2x",
    "password hunter2x", "pwd=/home/user",
    "passwordsCount=hunter2x", "tokens_count=hunter2x",
    "bearer_tokensCount=hunter2x",
    f"password={_PH53}", "password: {{API_KEY}}",
    "password: <your-password>",
    "password=><REPLACE_ME>", "password->{{API_KEY}}",
    "password\u27a1<your-password>",
    "password\u2192<REPLACE_ME>",
    "password\u21d2<your-password>",
    "password:];<your-password>", "Basic->{{API_KEY}}",
    "Bearer <redacted>", "password: [ required ]",
    "password: ( required )",
]
_A53_COMMENT_LEGAL = [
    "# NOTE: documentation is ready",
    "# NOTE: International documentation is ready",
    "# NOTE: configuration docs are ready",
    "# NOTE: JavaScript/TypeScript/PostgreSQL/McDonald "
    "docs are ready",
    "# NOTE: v2beta docs are ready", "# note: see docs",
    "# todo: update this later",
    "# NOTE: 2x2 matrix layout", "# NOTE: 16:9 ratio guide",
    "# NOTE: 50% rollout done", "# NOTE: a+b testing guide",
    "# FIXME: 2x2 matrix", "# NOTE: See docs v2",
    "# Note: see docs", "# note: fill locally",
    f"# password: {_PH53}", "# password: <your-password>",
]
_A53_COMMENT_BLOCKED = [
    "# NOTE: hunter2x", "# NOTE: hunter2x is ready",
    "# note: hunter2x locally",
    "# WARNING: abcdefghijkl extra",
    "# foo = Abcdefghij extra", "# foo -> Abcdefghij extra",
    "# foo: aBcDeFgHiJ extra", "# api_key: hunter2x",
    "# passwords: hunter2x",
    f"# password: {_PH53}hunter2x",
]


def test_attempt53_matrix_counts_and_ids():
    from collections import Counter
    dist = Counter()
    for text in _A53_BLOCKED:
        ids = _prose_ids(text)
        assert ids, text
        dist.update(ids)
    for text in _A53_LEGAL:
        assert _prose_ids(text) == set(), (
            text, _prose_ids(text))
    for text in _A53_COMMENT_LEGAL:
        assert _comment_ids(text) == set(), (
            text, _comment_ids(text))
    for text in _A53_COMMENT_BLOCKED:
        assert "FMT-TOML-04" in _comment_ids(text), text
        dist["FMT-TOML-04"] += 1
    # Category-generated families (B-SEP-R52b): arrow
    # name, Sm and Pd samples drawn by Unicode category,
    # not by codepoint list in the guard.
    arrows = [chr(cp) for cp in range(0x2190, 0x2C00)
              if "ARROW" in unicodedata.name(chr(cp), "")]
    assert len(arrows) >= 300
    for ch in arrows[::17]:
        assert _prose_ids(f"password{ch}hunter2x"), hex(ord(ch))
        dist["LBL-04"] += 1
    sms = [chr(cp) for cp in range(0x2000, 0x3000)
           if unicodedata.category(chr(cp)) == "Sm"
           and chr(cp) not in "+\u2212"]
    for ch in sms[::37]:
        assert _prose_ids(f"password{ch}hunter2x"), hex(ord(ch))
        dist["LBL-04"] += 1
    pds = [chr(cp) for cp in range(0x2000, 0x3000)
           if unicodedata.category(chr(cp)) == "Pd"]
    assert len(pds) >= 10
    for ch in pds:
        assert _prose_ids(f"password{ch}hunter2x"), hex(ord(ch))
        dist["LBL-04"] += 1
    # Parsed entry shares pwd-path legality (B-FB-R52).
    assert _parsed_string_ids("pwd", "/home/user") == set()
    assert "LBL-04" in _parsed_string_ids(
        "passwords", "hunter2x")
    assert _parsed_string_ids(
        "password", "<your-password>") == set()
    # ID distribution thresholds incl. FMT-TOML-04 and
    # STR-06 (B-TEST-R52).
    assert dist["LBL-04"] >= 150, dist
    assert dist["LBL-02"] >= 10, dist
    assert dist["STR-04"] >= 5, dist
    assert dist["STR-06"] >= 3, dist
    assert dist["FMT-TOML-04"] >= 10, dist
    assert len(_A53_BLOCKED) >= 200
    assert len(_A53_LEGAL) + len(_A53_COMMENT_LEGAL) >= 35


def test_attempt53_perf_linear_scan():
    # B-PERF-R52: colon-run scaling 512 -> 4096 stays
    # linear (attempt52 quadratic 11.5 -> 570ms).
    import time
    times = {}
    for n in (512, 4096):
        text = "password" + ":" * n
        best = min(
            _time_prose(text) for _ in range(3))
        times[n] = best
    assert times[4096] < 0.5, times
    assert times[4096] < max(0.05, times[512] * 24), times


def _time_prose(text):
    import time
    start = time.perf_counter()
    _prose_ids(text)
    return time.perf_counter() - start


def test_attempt53_holdout_dimensions():
    # New SALT 2976af1e... (7886807129); seen seeded
    # from the attempt53 matrix (true dedup). Dimensions
    # (B-TEST-R52): wrap-open value forms, comment prose
    # seed generation, placeholder three forms x
    # operators (space-interleaved pairs and arrows) in
    # prose and comment channels, space-interleaved
    # operator pairs, plural labels, escape spellings.
    rng = _random.Random(int(_SEED[:16], 16) ^ 0xA53)
    seen = {(t, True) for t in _A53_BLOCKED}
    seen |= {(t, False) for t in _A53_LEGAL}
    seen |= {(t, False) for t in _A53_COMMENT_LEGAL}
    seen |= {(t, True) for t in _A53_COMMENT_BLOCKED}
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
    # Space-interleaved operator pairs x entries.
    for _ in range(70):
        a, b = rng.choice(_A53_OPS), rng.choice(_A53_OPS)
        w = rng.choice([" ", "\t", "\u00a0", "\u2003"])
        entry = rng.choice([
            "password", "Bearer", "Basic", "--password",
            "?sig", "#sig", "SSHPASS", "tokens",
            "passwords"])
        expect(f"{entry}{a}{w}{b}{tok()}",
               True, "H53-space-pair")
    # Wrap-open value forms.
    for _ in range(40):
        open_c, close_c = rng.choice([
            ("[", "]"), ("(", ")"), ("{", "}"),
            ('"', '"'), ("'", "'")])
        pad = rng.choice(["", " ", "  "])
        expect(
            f"password: {open_c}{pad}{tok()}{pad}{close_c}",
            True, "H53-wrap-open")
        expect(
            f"password: {open_c}{pad}required{pad}{close_c}",
            False, "H53-wrap-open-legal")
    # Placeholder three forms x operators, prose and
    # comment channels; glued suffix blocks both.
    placeholders = [_PH53, "{{API_KEY}}", "<your-password>"]
    for _ in range(60):
        ph = rng.choice(placeholders)
        op = rng.choice(_A53_OPS + [
            "\u27a1", "\u2192", "\u21d2", ": =",
            "= :", ": =>", "--", "\u2014"])
        expect(f"password{op}{ph}", False, "H53-ph")
        expect(f"# password{op}{ph}", False, "H53-ph-cmt",
               comment=True)
        expect(f"password{op}{ph}{tok()}",
               True, "H53-ph-suffix")
        expect(f"# password{op}{ph}{tok()}",
               True, "H53-ph-suffix-cmt", comment=True)
    # Comment prose seed generation.
    heads = ["NOTE", "note", "Todo", "TODO", "FIXME",
             "fixme", "Info", "WARNING"]
    bodies = [
        "documentation is ready",
        "configuration docs are ready",
        "International documentation is ready",
        "JavaScript/TypeScript docs are ready",
        "PostgreSQL/McDonald docs are ready",
        "v2beta docs are ready", "see docs",
        "update this later", "2x2 matrix layout",
        "16:9 ratio guide", "50% rollout done",
        "a+b testing guide", "fill locally",
        "authentication docs are ready",
        "infrastructure guide is ready"]
    for _ in range(50):
        expect(f"# {rng.choice(heads)}: "
               f"{rng.choice(bodies)}",
               False, "H53-prose", comment=True)
        expect(f"# {rng.choice(heads)}: {tok()} is ready",
               True, "H53-prose-blocked", comment=True)
    # Plural labels and escape spellings.
    for _ in range(30):
        lab = rng.choice([
            "passwords", "tokens", "secrets", "api_keys",
            "passwds", "pwds", "cookies", "passcodes"])
        expect(f"{lab}={tok()}", True, "H53-plural")
        expect(f"{lab}Count={tok()}", False, "H53-plural-legal")
    for code in (0x26, 0x3D, 0x3A, 0x3B, 0x7C, 0x21):
        for spelling in (f"\\x{code:02x}",
                         f"\\x{{{code:x}}}",
                         f"\\u{code:04x}",
                         f"\\u{{{code:x}}}",
                         f"\\{code:03o}"):
            expect(f"password{spelling}{tok()}",
                   True, "H53-escape")
    assert not failures, failures[:20]
    assert blocked >= 150 and legal >= 100, (blocked, legal)


# --- attempt54 matrix (7887541697 five items) ---------------
# B-SEP-R53 skeleton separator, B-LBL-R53 glued plural,
# B-ESC-R53 skeleton/wildcard homoglyph, B-FB-R53 comment
# numeric + multi-placeholder, B-TEST-R53 sibling dims.
# New SALT 32682191ccf560aec19379c876740ff8 (author-issued,
# list named no value; disclosed in comparison table).
_A54_SALT = "32682191ccf560aec19379c876740ff8"
_A54_BLOCKED = (
    [f"password{ch}hunter2x" for ch in (
        "\u02d0", "\u02d1", "\ua71b", "\ua71c", "\u01c0",
        "\u01c1", "\u01c2", "\u01c3", "\u2023", "\u30fb",
        "\u05c3", "\u16ec", "\u2016", "\u2e2f", "`")]
    + [f"{entry}{ch}hunter2x"
       for entry in ("?sig", "SSHPASS", "--password",
                     "Bearer", "#sig")
       for ch in ("\u02d0", "\u2023", "`")]
    + [f"{lab}{glue}=hunter2x"
       for lab in ("password", "token", "api_key")
       for glue in ("_", "__", "_ ", " _")]
    + [f"{lab}s=hunter2x" for lab in _LABEL_COMPONENTS]
    + [f"{lab}es=hunter2x" for lab in (
        "clientsecret", "apisecret", "sharedsecret")]
    + ["x_apikeys=hunter2x", "apikeys_value=hunter2x",
       "apikeys2=hunter2x", "clientsecret2=hunter2x",
       "pws=hunter2x", "?apikeys=hunter2x",
       "--clientsecrets hunter2x"]
    + ["p\u0561ssword=hunter2x", "passw\u0585rd=hunter2x",
       "\u0561pi_key=hunter2x", "secr\u0565t=hunter2x",
       "t\u0585ken=hunter2x", "passw\u0578rd=hunter2x",
       "\u057d\u0565\u0581ret=hunter2x",
       "passwor\u0564=hunter2x", "toke\u03b7=hunter2x",
       "pass\u03c9ord=hunter2x", "a\u03c5thtoken=hunter2x",
       "\u03bcasterkey=hunter2x", "a\u03bcthtoken=hunter2x",
       "passw\u1c82rd=hunter2x"]
)
_A54_LEGAL = [
    "password=<redacted>${API_KEY}",
    "password={{API_KEY}}{{API_KEY}}",
    "password=<API_KEY><API_KEY>",
    "password=[<redacted>${API_KEY}]",
    "password=($API_KEY)${API_KEY}",
    "clientsecretsCount=hunter2x",
    "apikeys_count=hunter2x",
    "password_ hunter2x", "password_field hunter2x",
    "password\u2022hunter2x", "password\u00b7hunter2x",
    "password, hunter2x", "password. hunter2x",
    "`password` hunter2x", "password: [ required ]",
]
_A54_COMMENT_LEGAL = [
    "# NOTE: 3D printing guide", "# NOTE: 4K video guide",
    "# NOTE: 5G rollout notes", "# NOTE: 2FA setup guide",
    "# NOTE: 8K capture mode", "# NOTE: UTF-8 encoding",
    "# NOTE: COVID-19 update", "# NOTE: SHA-256 guide",
    "# NOTE: ISO-8601 dates", "# NOTE: 120Hz display",
    "# NOTE: GPT-4o model", "# NOTE: TLS-1.3 handshake",
]
_A54_COMMENT_BLOCKED = [
    "# NOTE: hunter2x", "# NOTE: utf-8 encoding",
    "# NOTE: hunter-2 guide", "# password: hunter2x",
]


def test_attempt54_matrix_counts_and_ids():
    from collections import Counter
    dist = Counter()
    for text in _A54_BLOCKED:
        ids = _prose_ids(text)
        assert ids, text
        dist.update(ids)
    for text in _A54_LEGAL:
        assert _prose_ids(text) == set(), (
            text, _prose_ids(text))
    for text in _A54_COMMENT_LEGAL:
        assert _comment_ids(text) == set(), (
            text, _comment_ids(text))
    for text in _A54_COMMENT_BLOCKED:
        assert _comment_ids(text), text
    # Category-generated separator siblings: Lm/Lo name
    # prototypes and non-canonical Po, drawn by Unicode
    # category/name, not by guard table.
    proto = [chr(cp) for cp in range(0x100, 0x10000)
             if unicodedata.category(chr(cp)) in ("Lm", "Lo")
             and any(kw in unicodedata.name(chr(cp), "")
                     for kw in ("COLON", "ARROW", "CLICK",
                                "EXCLAMATION"))]
    assert len(proto) >= 10, proto
    for ch in proto[::3]:
        assert _prose_ids(f"password{ch}hunter2x"), hex(ord(ch))
        dist["LBL-04"] += 1
    pos = [chr(cp) for cp in range(0x2000, 0x3100)
           if unicodedata.category(chr(cp)) == "Po"
           and chr(cp) not in _WEAK_CANONICAL
           and cp not in (0x3002, 0xFF0E, 0x2024, 0xFF61)]
    assert len(pos) >= 20
    for ch in pos[::5]:
        assert _prose_ids(f"password{ch}hunter2x"), hex(ord(ch))
        dist["LBL-04"] += 1
    # Parsed homoglyph + glued plural share judgement.
    assert _parsed_string_ids(
        "p\u0561ssword", "hunter2x")
    assert _parsed_string_ids("clientsecrets", "hunter2x")
    assert dist["LBL-04"] >= 60, dist
    assert dist["STR-06"] >= 2, dist
    assert len(_A54_BLOCKED) >= 70


def test_attempt54_holdout_dimensions():
    # SALT-seeded, seen from attempt53+54 matrices.
    rng = _random.Random(int(_A54_SALT[:16], 16) ^ 0xA54)
    seen = {(t, True) for t in _A53_BLOCKED + _A54_BLOCKED}
    seen |= {(t, False) for t in _A53_LEGAL + _A54_LEGAL}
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
    # Glued plural x entry, metadata legal pair.
    for _ in range(40):
        lab = rng.choice(list(_LABEL_COMPONENTS))
        entry = rng.choice(["", "?", "--", "x_"])
        expect(f"{entry}{lab}s={tok()}", True, "H54-glued-plural")
        expect(f"{lab}sCount={tok()}", False, "H54-plural-legal")
    # Separator category x entry cross.
    seps = ["\u02d0", "\ua71b", "\u01c1", "\u2023",
            "\u30fb", "`", "_=", "__="]
    for _ in range(40):
        entry = rng.choice([
            "password", "token", "?sig", "SSHPASS",
            "--password", "Bearer"])
        expect(f"{entry}{rng.choice(seps)}{tok()}",
               True, "H54-sep-entry")
    # Homoglyph scripts: substitute one label letter
    # with a non-ASCII letter from several scripts.
    scripts = ["\u0561", "\u03b7", "\u0430", "\u0585",
               "\u03c9", "\u0565"]
    for _ in range(40):
        lab = rng.choice(["password", "secret", "token",
                          "apikey"])
        i = rng.randrange(len(lab))
        mut = lab[:i] + rng.choice(scripts) + lab[i + 1:]
        expect(f"{mut}={tok()}", True, "H54-homoglyph")
    # Multi-placeholder legal, smuggled suffix blocked.
    phs = ["${API_KEY}", "{{API_KEY}}", "<API_KEY>",
           "$API_KEY", "<redacted>"]
    for _ in range(40):
        a, b = rng.choice(phs), rng.choice(phs)
        expect(f"password={a}{b}", False, "H54-multi-ph")
        expect(f"password={a}{b}{tok()}", True,
               "H54-multi-ph-smuggle")
    # Comment numeric-letter structural generation.
    for _ in range(40):
        form = rng.choice([
            f"{rng.randint(2,9)}{rng.choice(['D','K','G'])}",
            f"{rng.choice(['UTF','SHA','ISO','AES'])}-"
            f"{rng.choice([8,16,256,8601])}",
            f"{rng.randint(60,240)}Hz"])
        expect(f"# NOTE: {form} guide ready", False,
               "H54-comment-numeric", comment=True)
        expect(f"# NOTE: {tok()} guide ready", True,
               "H54-comment-blocked", comment=True)
    assert not failures, failures[:20]
    assert blocked >= 120 and legal >= 80, (blocked, legal)


