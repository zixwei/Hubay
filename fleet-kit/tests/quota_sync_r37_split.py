# Part of test_quota_sync.py (r37/r38 crosses + split stop-loss pins); exec'd into the facade
# namespace in order -- not collected standalone (no test_ prefix).
# Split move-only 2026-12-31; body below is verbatim original
# lines 1972-2475.
# Separator alphabet by Unicode general category
# (B-TEST-R36): every entry's category is asserted in
# the matrix, so the dimension is the category, not a
# character list. ASCII non-operator punctuation rides
# the same categories (Po/Sk).
_R37_SEPARATORS = {
    "Pd": "‐‑‒–—―",
    "Pc": "‿⁀⁔",
    "Po": "·•‧・、。;,.#%&?¡¿′″",
    "Sm": "∕⁄⧵⧸~+×÷→",
    "Sk": "^`¨¯´¸",
    "Sc": "€£¥¢",
    "So": "©®°",
    "Zs": "      　",
    "Zl": " ",
    "Zp": " ",
}


def test_r37_unicode_separator_gap_cross():
    # B-BIND-R36a: gap membership by Unicode category.
    # Dimensions: every subject x every split position x
    # one separator per category, plus every separator in
    # every category on the named subjects, long chains,
    # glyph-gap dual reading, and the protection surface.
    import unicodedata
    for category, seps in _R37_SEPARATORS.items():
        for sep in seps:
            assert unicodedata.category(sep) == category, (
                sep, category)
            assert quota_sync._is_separator_gap_char(sep), sep
    # Value-boundary exclusion set stays closed: operators
    # and ASCII quotes by character, brackets/quotes by
    # category, letters/numbers never separators.
    for ch in "=:<>\"'":
        assert not quota_sync._is_separator_gap_char(ch), ch
    for ch in "()[]{}«»‹›“”‘’":
        assert not quota_sync._is_separator_gap_char(ch), ch
    for ch in "aZ09为是":
        assert not quota_sync._is_separator_gap_char(ch), ch
    subjects = (list(quota_sync._STRONG_SUBJECTS)
                + list(quota_sync._WEAK_SUBJECTS))
    representatives = [seps[0]
                       for seps in _R37_SEPARATORS.values()]
    reject, allow = [], []
    for subject in subjects:
        for sep in representatives:
            for i in range(1, len(subject)):
                reject.append(
                    f"{subject[:i]}{sep}{subject[i:]}=banana")
    for seps in _R37_SEPARATORS.values():
        for sep in seps:
            for subject in ("token", "secret", "password",
                            "credential", "apikey"):
                for i in range(1, len(subject)):
                    reject.append(
                        f"{subject[:i]}{sep}"
                        f"{subject[i:]}=banana")
            reject.append(sep.join("token") + "=banana")
    # Checklist named surface + ASCII siblings + glyph-gap
    # dual reading (glyph as separator, glyph as spelling).
    reject += [
        "t–oken=banana", "t·oken=banana", "t•oken=banana",
        "t∕oken=banana", "t;oken=banana", "t,oken=banana",
        "t#oken=banana", "t%oken=banana", "t^oken=banana",
        "t&oken=banana", "t`oken=banana",
        "t!oken=banana", "t@oken=banana", "t$oken=banana",
        "t|oken=banana", "pass!word=banana",
        "cr3-d3n7!41svalu3=banana", "se;cret abc123",
        "cli;ent-secret=banana", "t–o–k–e–n=banana"]
    allow += [
        "se;cret banana", "t–oken banana", "ke·y banana",
        "tokenizer=banana", "token-izer=banana",
        "to-ken-izer=banana", "secretary=banana",
        "sec;retary=banana", "example.com/token",
        "example.com/to-ken", "path/to/secret",
        "secret-window-2024", "secret-window=banana",
        "oauth2=banana", "auth0=banana", "au-th0=banana",
        "ses-sion2=banana", "sha256=banana", "gpt4=banana",
        "pass2=banana", "session2=banana",
        "key123456=banana", "signing banana"]
    escapes = [c for c in reject if not _screen(c)]
    assert escapes == [], \
        f"{len(escapes)}/{len(reject)} escapes: {escapes[:10]}"
    false_blocks = [c for c in allow if _screen(c)]
    assert false_blocks == [], \
        f"{len(false_blocks)}/{len(allow)} false blocks: " \
        f"{false_blocks[:10]}"
    for value in ("t–" * 60 + "oken=banana",
                  "x; " * 40 + "=banana"):
        start = time.time()
        _screen(value)
        assert time.time() - start < 1, value[:24]


def test_r37_separator_holdout_generative():
    # Independent hold-out for B-BIND-R36a: seed disjoint
    # from 303261/303312/303432/303533/303634/303735/
    # 303836; separators drawn by category, random subject
    # + filler, random leet, 1-3 splits, explicit binding.
    # Benign compounds split the same way stay allowed.
    rnd = random.Random(303937)
    subjects = [s for s in quota_sync._STRONG_SUBJECTS]
    deterministic = {"o": "0", "e": "3", "a": "4",
                     "s": "5", "t": "7", "b": "6",
                     "g": "9"}
    all_seps = "".join(_R37_SEPARATORS.values())
    misjudged = []
    for _ in range(800):
        glued = rnd.choice(subjects) + rnd.choice(
            ("value", "code", "string", "text", ""))
        spelled = []
        for c in glued:
            if c in "il" and rnd.random() < 0.7:
                spelled.append(rnd.choice("1!|"))
            elif c in deterministic and rnd.random() < 0.7:
                spelled.append(deterministic[c])
            else:
                spelled.append(c)
        spelled = "".join(spelled)
        cuts = sorted(rnd.sample(
            range(1, len(spelled)),
            min(len(spelled) - 1, rnd.randint(1, 3))))
        pieces, prev = [], 0
        for cut in cuts:
            pieces.append(spelled[prev:cut])
            prev = cut
        pieces.append(spelled[prev:])
        split = pieces[0]
        for piece in pieces[1:]:
            split += rnd.choice(all_seps) + piece
        op = rnd.choice(("=", "=>", ": ", "== ", " is ",
                         " equals ", "是", "为"))
        word = "".join(rnd.choice(string.ascii_lowercase)
                       for _ in range(rnd.randint(3, 10)))
        if not _screen(f"{split}{op}{word}"):
            misjudged.append((split, op, word))
    # Benign splits use non-whitespace separators only:
    # a whitespace split leaves a whole subject segment
    # explicitly bound to the value (token izer=banana),
    # which the explicit layer refuses by design.
    benign_seps = "".join(
        seps for category, seps in _R37_SEPARATORS.items()
        if category not in ("Zs", "Zl", "Zp"))
    for _ in range(200):
        benign = rnd.choice(
            ("tokenizer", "secretary", "secretariat"))
        cut = rnd.randint(1, len(benign) - 1)
        split = (benign[:cut] + rnd.choice(benign_seps)
                 + benign[cut:])
        if _screen(f"{split}=banana"):
            misjudged.append(("benign", split))
    assert misjudged == [], misjudged[:10]


def test_r38_trailing_glyph_copula_value_and_cap_cross():
    # B-BIND-R37a/b/c: trailing-gap glyph family,
    # copula-word-as-value family, variant-cap padding
    # family. Dimensions cross split position, trailing
    # gap form, operator, filler, and padding length on
    # both sides of the retired 512 bound.
    subjects = (list(quota_sync._STRONG_SUBJECTS)
                + list(quota_sync._WEAK_SUBJECTS))
    reject, allow = [], []
    # (a) Last letter spelled by a trailing-gap glyph:
    # stem split at every position, glyph in every
    # trailing gap form, every operator spelling.
    glyph_last = {"credential": "!", "credentials": "$",
                  "pass": "$"}
    trailing_forms = ("{g}", "-{g}", "{g}-", " {g} ",
                      "{g}{g}", "–{g}", "{g}–{g}")
    for subject, glyph in glyph_last.items():
        stem = subject[:-1]
        for cut in range(1, len(stem)):
            split = stem[:cut] + "-" + stem[cut:]
            for form in trailing_forms:
                tail = form.format(g=glyph)
                for op in ("=", "为", ": ", "=>"):
                    reject.append(f"{split}{tail}{op}banana")
    reject += [
        "cr-3d3n7!4!为sjje", "cr-3d3n7!4!=sjje",
        "cr3-d3n7!4!为banana", "cr-3d3n7!4 ! = sjje",
        "cr-3d3n7!4!!=sjje", "cr-3d3n7!4–!=sjje",
        "cr-3d3n7!4! abc12345", "credentia-!=banana",
        "cr-3d3n7!4!中文=banana"]
    allow += [
        "tok!enizer=banana", "secre!tary=banana",
        "tokenizer!=banana", "secretary!=banana",
        "secre-tary!=banana", "tok-enizer!=banana",
        "user@example.com", "price $5 token",
        "cr-3d3n7!4! banana", "t-oken! banana",
        "password is", "pass;word is"]
    # (b) Copula word as the only bound value, and a
    # copula character as the only tail value.
    for subject in subjects:
        split = subject[:2] + "-" + subject[2:]
        for copula in ("is", "are", "equals", "was"):
            for op in ("=", ":", "=>", "==", "为", "是"):
                reject.append(f"{split}{op}{copula}")
                reject.append(f"{split} value{op}{copula}")
            allow.append(f"{split} {copula}")
            allow.append(f"{split} value {copula}")
            allow.append(f"{split}=-- {copula}")
        for tail in ("=是", "=为", "为是", "是为",
                     " value=是", " code=为", "=中文"):
            reject.append(split + tail)
        allow += [split + "是", split + "为",
                  split + "=", split + "=。"]
    reject += [
        "t-oken=was", "t-oken为was", "t-oken是is",
        "se-cret=was", "t-oken value=was", "t-oken=是",
        "t-oken=为", "t-oken=are", "t-oken=equals",
        "pass;word为was", "pass;word为是"]
    # (c) Padding across the retired variant bound:
    # split and whole subjects at total lengths on both
    # sides of 512, head padding, and the other two
    # families under padding.
    for subject in subjects:
        split = subject[:2] + "-" + subject[2:]
        for total in (511, 512, 513, 600, 2000):
            pad = total - len(split) - len("=banana")
            reject.append(split + "=banana" + "x" * pad)
            pad = total - len(subject) - len("=banana")
            reject.append(subject + "=banana" + "x" * pad)
    reject += [
        "t–oken=banana" + "x" * 500,
        "t-oken=banana" + "x" * 600,
        "x" * 600 + " t-oken=banana",
        "cr-3d3n7!4!=sjje" + "x" * 600,
        "t-oken=was" + " x" * 300]
    allow += ["banana" + "x" * 600,
              "secret-window-2024" + "x" * 600]
    escapes = [c for c in reject if not _screen(c)]
    assert escapes == [], \
        f"{len(escapes)}/{len(reject)} escapes: " \
        f"{[c[:60] for c in escapes[:10]]}"
    false_blocks = [c for c in allow if _screen(c)]
    assert false_blocks == [], \
        f"{len(false_blocks)}/{len(allow)} false " \
        f"blocks: {[c[:60] for c in false_blocks[:10]]}"
    # M-PERF-R37 retest: separator-dense cold shapes
    # stay bounded by the concatenation window.
    for value in ("t-" * 255, "a-" * 255,
                  "t-o-k-e-n-" * 60):
        quota_sync._segment_binding_hit.cache_clear()
        quota_sync._reassembled_subject.cache_clear()
        quota_sync._concat_prefix_possible.cache_clear()
        start = time.time()
        _screen(value)
        assert time.time() - start < 1, value[:24]


def test_r38_trailing_copula_cap_holdout_generative():
    # Independent hold-out for B-BIND-R37a/b/c: seed
    # disjoint from 303261/303312/303432/303533/303634/
    # 303735/303836/303937. Each round draws one of the
    # three families at random; benign compounds and
    # operator-free copula adjacency stay allowed.
    rnd = random.Random(304038)
    subjects = list(quota_sync._STRONG_SUBJECTS)
    misjudged = []
    for _ in range(800):
        subject = rnd.choice(subjects)
        cut = rnd.randint(1, len(subject) - 1)
        split = subject[:cut] + rnd.choice("-–·;_") \
            + subject[cut:]
        family = rnd.randrange(3)
        if family == 0 and subject[-1] in "ls":
            glyph = "!" if subject[-1] == "l" else "$"
            stem = subject[:-1]
            cut = rnd.randint(1, len(stem) - 1)
            split = stem[:cut] + "-" + stem[cut:]
            tail = rnd.choice(
                (glyph, "-" + glyph, glyph + "-",
                 " " + glyph + " ", glyph * 2))
            case = split + tail + rnd.choice(
                ("=", "为", ": ")) + "banana"
        elif family == 1:
            case = split + rnd.choice(
                ("", " value", " code")) \
                + rnd.choice(("=", ":", "为", "是")) \
                + rnd.choice(
                    ("is", "are", "equals", "was",
                     "是", "为"))
        else:
            case = split + "=banana" + "x" * rnd.randint(
                480, 900)
        if not _screen(case):
            misjudged.append(case[:80])
    for _ in range(200):
        benign = rnd.choice(
            ("tokenizer", "secretary", "secretariat"))
        cut = rnd.randint(1, len(benign) - 1)
        split = benign[:cut] + "-" + benign[cut:]
        case = rnd.choice((
            split + "!=banana",
            split + " was",
            split + " value was"))
        if _screen(case):
            misjudged.append(("benign", case))
    assert misjudged == [], misjudged[:10]


# --- Split stop-loss (2026-12-20, r38 FAIL trigger) ---
# Stripped surface: binding-layer completion (per-glyph
# dual-reading alignment, B-BIND-R38a) is NOT in this head.
# provider/unit charset allowlist makes the R37 three
# families + R38a mixed-reading family unreachable on the
# write path (format-rejection evidence below) and redacted
# on read; the binding layer stays as defense in depth and
# its current escapes are pinned strict-xfail, one case per
# pin, so completing the binding layer turns them XPASS-red
# and forces pin removal. Follow-up card carries the
# binding-layer completion under design v2.6.1 对照.

_SPLIT_ESCAPES = [
    "credentia@!=banana",          # mixed: @ deleted, ! -> l
    "credentia$!=banana",          # mixed: $ deleted, ! -> l
    "credentia@$!=banana",         # two deletion glyphs + fold
    "cred-entia@!=banana",         # split subject + mixed
    "credentia@!=was",             # copula value cross
    "credentia@!=是",              # CJK copula value cross
    "cred-entia@@@@@@@!=banana",   # 7 glyphs (under 8-cap)
    "cred-entia@@@@@@@@!=banana",  # 8 glyphs (at cap)
    "cred-entia@@@@@@@@@!=banana",  # 9 glyphs (past cap)
    "cr3d3n7!4@l=sjje",            # inter-segment mixed
]


@pytest.mark.parametrize("case", _SPLIT_ESCAPES,
                         ids=[f"escape-{i}" for i in range(
                             len(_SPLIT_ESCAPES))])
@pytest.mark.xfail(
    strict=True,
    reason="split pin B-BIND-R38a: binding layer mixed-reading "
           "escape, unreachable via provider/unit charset; "
           "remove pin when dual-reading alignment lands")
def test_split_binding_escape_pin(case):
    # The pin asserts the binding layer SHOULD refuse; today
    # it escapes (xfail). Asserting the exact predicate (not
    # just any failure) keeps the pin from going hollow.
    assert _screen(case) is True, case


def test_split_provider_unit_charset_format_evidence(client):
    # Format-rejection evidence: every stripped family is
    # outside the charset/length gate for BOTH fields, and
    # sync refuses it (exact reason class, nothing stored).
    families = _SPLIT_ESCAPES + [
        "cred-entia-!=banana",        # R37a trailing glyph
        "cr-3d3n7!4!=banana",         # R37a inter-segment
        "t-oken=was",                 # R37b copula value
        "t-oken=是",                   # R37b copula char value
        "se-cret=equals",             # R37b whole subject
        "t-oken=banana" + "x" * 90,   # R37c padding > 64
        "token=banana" + "x" * 600,   # R37c past 512
        "credentia@!=banana" + "x" * 600,
        "token：banana",               # fullwidth colon operator
        "token＝banana",               # fullwidth equals
        "user@example.com",           # @ outside charset
        "Acme: Cloud",                # colon vendor boundary
        "Provider+Plus",              # + outside charset
        "100% Cloud",                 # % outside charset
        "云服务商",                     # CJK outside charset
        "Provider\tCloud",            # tab outside charset
    ]
    for value in families:
        for name in ("provider", "unit"):
            assert not quota_sync._provider_unit_format_ok(
                name, value), (name, value[:40])
    for i, value in enumerate(families):
        out = quota_sync.sync("tenant-a", [_row(
            "fast", 0.5, account_ref=f"acc-split-{i}",
            provider=value)])
        assert out["synced"] == 0, (value[:40], out)
        reason = out["rejected"][0]["reason"]
        assert ("format invalid" in reason
                or "secret-shaped" in reason
                or "too long" in reason), (value[:40], reason)
        assert value[:24] not in reason or len(value) <= 24
    stored = json.dumps(quota_sync.snapshots("tenant-a"))
    assert "credentia" not in stored
    # Length boundaries exactly at / past the caps.
    ok_provider = "Abcd " * 12 + "Abcd"      # 64 chars
    ok_unit = "ab " * 10 + "ab"              # 32 chars
    assert len(ok_provider) == 64 and len(ok_unit) == 32
    assert quota_sync._provider_unit_format_ok(
        "provider", ok_provider)
    assert quota_sync._provider_unit_format_ok("unit", ok_unit)
    assert not quota_sync._provider_unit_format_ok(
        "provider", ok_provider + "x")
    assert not quota_sync._provider_unit_format_ok(
        "unit", ok_unit + "x")
    out = quota_sync.sync("tenant-a", [_row(
        "fast", 0.5, account_ref="acc-split-cap",
        provider=ok_provider + "x")])
    assert out["rejected"][0]["reason"] == (
        "provider format invalid: use ASCII letters, digits, "
        "space, . _ - / ( ) only, at most 64 chars"), out
    out = quota_sync.sync("tenant-a", [_row(
        "fast", 0.5, account_ref="acc-split-cap2",
        unit=ok_unit + "x")])
    assert out["rejected"][0]["reason"] == (
        "unit format invalid: use ASCII letters, digits, "
        "space, . _ - / ( ) only, at most 32 chars"), out
    # Empty legal; padded / spaces-only stored forms are
    # non-conforming (write path strips).
    assert quota_sync._provider_unit_format_ok("provider", "")
    for value in (" provider", "provider ", "   "):
        assert not quota_sync._provider_unit_format_ok(
            "provider", value), repr(value)


def test_split_legitimate_baseline_no_false_blocks(client):
    # Real provider names + units inside the charset sync
    # cleanly (wuse re-measures this baseline in split scope,
    # including the colon-name boundary pinned above).
    providers = [
        "OpenAI", "Anthropic", "Google Cloud",
        "Google Cloud (GCP)", "Amazon Web Services",
        "Microsoft Azure", "xAI", "DeepSeek", "Alibaba Cloud",
        "Volcano Engine", "Fireworks AI", "AMD Developer Cloud",
        "Ant Digital", "MiniMax", "Moonshot AI (Kimi)",
        "Zhipu AI", "Baidu Cloud", "Tencent Cloud",
        "Oracle Cloud Infrastructure (OCI)", "IBM watsonx",
        "Hugging Face", "Together AI", "Groq", "Mistral AI",
        "Cohere", "Perplexity", "OpenRouter", "SiliconCloud",
        "token-manager", "Secret Manager", "example",
    ]
    units = ["tokens", "requests", "credits", "USD", "points",
             "tokens/day", "req/min", "tokens (input)",
             "vCPU hours", "characters", ""]
    rows = [_row("fast", 0.5, account_ref=f"acc-base-{i}",
                 provider=p, unit=units[i % len(units)])
            for i, p in enumerate(providers)]
    out = quota_sync.sync("tenant-a", rows)
    assert out["synced"] == len(rows), out
    assert out["rejected"] == [], out


def test_split_read_path_charset_redaction():
    now = _now()
    ttl = quota_sync._ttl()
    for name, value in [("provider", "Acme: Cloud"),
                        ("provider", "credentia@!=banana"),
                        ("provider", "p" * 65),
                        ("unit", "tokens/day:"),
                        ("unit", "u" * 33),
                        ("provider", " padded"),
                        ("unit", "   ")]:
        view = quota_sync._view(
            _view_row(**{name: value}), now, ttl)
        assert view["degraded"] is True, (name, value, view)
        assert view[name] == "[redacted]", (name, view)
        assert f"{name} invalid (redacted)" in view["error"], \
            view
        if value.strip():
            assert value.strip() not in json.dumps(view)
    # Secret-shaped keeps its pinned note (order preserved).
    view = quota_sync._view(
        _view_row(provider="token=banana"), now, ttl)
    assert "provider secret-shaped (redacted)" in view["error"]
    # Legit stored labels read back undegraded.
    view = quota_sync._view(
        _view_row(provider="Google Cloud (GCP)",
                  unit="tokens/day"), now, ttl)
    assert view["degraded"] is False, view
    assert view["provider"] == "Google Cloud (GCP)"


def test_split_mixed_reading_holdout_format_coverage():
    # B-TEST-R38: mixed-reading family (deletion positions x
    # fold positions x glyph-run length 1-12 spanning the
    # 8-cap) covered by format rejection; seed disjoint from
    # 304038 and all prior holdout seeds.
    rnd = random.Random(304139)
    checked = 0
    for _ in range(800):
        glyphs = "".join(rnd.choice("@$!|")
                         for _ in range(rnd.randint(1, 12)))
        stem = rnd.choice(
            ("credentia", "cred-entia", "passwor", "secre"))
        case = stem + glyphs + rnd.choice(
            ("=banana", "=was", ": banana", "=是"))
        for name in ("provider", "unit"):
            assert not quota_sync._provider_unit_format_ok(
                name, case), (name, case)
        checked += 1
    assert checked == 800


def test_split_tail_operator_value_linear():
    # M-PERF-R38: semantics pinned, pure-operator tail linear.
    for value, expected in [
            ("=banana", True), ("=-- was", False),
            ("==banana", True), ("=-- =banana", True),
            ("=。", False), ("=--", False), ("为是", True),
            ("= -- x", False), ("", False), ("banana", False)]:
        assert quota_sync._tail_operator_value(
            value, 0) is expected, value
    start = time.time()
    assert quota_sync._tail_operator_value(
        "=" * 10000, 0) is False
    assert time.time() - start < 1
