# Part of test_quota_sync.py (r30-r33 binding crosses + holdouts); exec'd into the facade
# namespace in order -- not collected standalone (no test_ prefix).
# Split move-only 2026-12-31; body below is verbatim original
# lines 1113-1550.
def test_r30_filler_separator_cross():
    # B-BIND-R30: explicit binding filler separated by space,
    # hyphen, or underscore, repeatable, operator optionally
    # preceded by a separator. Expectations derived from the
    # N2/N3 grammar: explicit operator/copula refuses any
    # token; adjacency without an operator refuses only a
    # structural value.
    subjects = ["token", "secret", "password", "key", "auth",
                "api_key", "access_token", "client_secret"]
    fillers = ["value", "code", "string", "text"]
    reject = []
    for s in subjects:
        for sep in (" ", "_", "-"):
            for n in (0, 1, 2):
                glue = "".join(sep + fillers[i % len(fillers)]
                               for i in range(n))
                for op in ("=banana", ": banana", "=>banana",
                           " is banana", "=abc12345"):
                    reject.append(f"{s}{glue}{op}")
        for pre in ("-", "_", "--", "-_", " - "):
            reject += [f"{s}{pre}=banana", f"{s}{pre}:banana"]
    reject += ['{"token_value": "banana"}',
               "{'secret_code': 'banana'}",
               "(token_value)=banana",
               "token_value_is_banana",
               "token--value--code=>banana",
               # separator siblings beyond the checklist cross
               "token.value=banana", "token/value=banana",
               "token(value)=banana", "token, value = banana",
               "token.=banana", "token: value",
               "secret code: code"]
    escapes = [c for c in reject if not _screen(c)]
    assert escapes == [], f"{len(escapes)}/{len(reject)} escapes"
    allow = []
    for s in subjects:
        for sep in (" ", "_", "-"):
            for n in (0, 1, 2):
                glue = "".join(sep + fillers[i % len(fillers)]
                               for i in range(n))
                allow.append(f"{s}{glue}{sep}banana")
    allow += ["token values = banana", "token valuex = banana",
              "Secret Manager", "token-abcdefgh"]
    false_blocks = [c for c in allow if _screen(c)]
    assert false_blocks == [], \
        f"{len(false_blocks)}/{len(allow)} false blocks"
    # Adjacency through repeated fillers still refuses a
    # structural value (segment layer).
    for c in ["token value code abc12345",
              "token-value-code-abc12345",
              "token_value_code_abc12345"]:
        assert _screen(c), c


def test_r30_filler_holdout_generative():
    # Independent hold-out for B-BIND-R30: seed disjoint from
    # the main cross and from seed 303261; hold-out subjects
    # and random pure-letter values.
    rnd = random.Random(303312)
    subjects = ["passwd", "passkey", "credentials",
                "sessionkey", "masterkey", "cookie", "bearer"]
    fillers = ["value", "code", "string", "text"]
    misjudged = []
    for _ in range(300):
        s = rnd.choice(subjects)
        sep = rnd.choice((" ", "_", "-"))
        n = rnd.randint(0, 3)
        glue = "".join(sep + rnd.choice(fillers)
                       for _ in range(n))
        word = "".join(rnd.choice(string.ascii_lowercase)
                       for _ in range(rnd.randint(3, 10)))
        if word in fillers:
            continue
        op = rnd.choice(("=", ": ", "=>", " is "))
        if not _screen(f"{s}{glue}{op}{word}"):
            misjudged.append(("explicit", s, glue, op, word))
        # Adjacency in space form: a long hyphenated random
        # string is judged by the strong-shape layer, which
        # is not the adjacency expectation under test here
        # (hyphen/underscore adjacency allow is in the main
        # cross above).
        spaced = " ".join([s] + [f for f in
                                 glue.replace("_", " ")
                                 .replace("-", " ").split()]
                          + [word])
        if _screen(spaced):
            misjudged.append(("adjacency", spaced))
    assert misjudged == [], misjudged[:10]


def test_r30_read_path_sentinel_literal():
    # B-READ-R30: a stored literal "[redacted]" failing its
    # field consistency check must degrade with a note, never
    # read fresh/pickable; fields whose consistency rule the
    # literal satisfies keep their ordinary verdict.
    now = _now()
    ttl = quota_sync._ttl()
    for name in ("account_ref", "source"):
        view = quota_sync._view(
            _view_row(**{name: "[redacted]"}), now, ttl)
        assert view["degraded"] is True, (name, view)
        assert view["status"] == "unknown", (name, view)
        assert view[name] == "[redacted]", (name, view)
        assert f"{name} invalid (redacted)" in view["error"], view
    # Split stop-loss: "[redacted]" brackets are outside the
    # provider/unit charset, so the literal now degrades as
    # invalid there too; agent_id keeps its ordinary verdict.
    for name in ("provider", "unit"):
        view = quota_sync._view(
            _view_row(**{name: "[redacted]"}), now, ttl)
        assert view["degraded"] is True, (name, view)
        assert view[name] == "[redacted]", (name, view)
        assert f"{name} invalid (redacted)" in view["error"], view
    view = quota_sync._view(
        _view_row(agent_id="[redacted]"), now, ttl)
    assert view["degraded"] is False, view
    assert view["agent_id"] == "[redacted]", view
    # Combination: non-text field plus sentinel literal in a
    # consistency-checked field notes both, once each.
    view = quota_sync._view(
        _view_row(provider=12345, source="[redacted]"),
        now, ttl)
    assert view["degraded"] is True, view
    assert view["status"] == "unknown", view
    assert "provider not text" in view["error"], view
    assert "source invalid (redacted)" in view["error"], view
    assert view["error"].count("provider") == 1, view
    assert "12345" not in json.dumps(view)


def test_r30_reserved_prefix_reason_order(client):
    # M-TEXT-R30: shape failure reports the format reason even
    # when the value also carries a reserved prefix; only a
    # shape-compliant reserved value reports the prefix reason.
    for ref in ["sk-" + "_" * 21, "rk-" + "A" * 21,
                "sk-" + "a" * 30]:
        out = quota_sync.sync("tenant-a", [
            _row("fast", 0.5, account_ref=ref)])
        assert out["synced"] == 0, (ref, out)
        assert out["rejected"][0]["reason"] == _FORMAT_REASON, out
    out = quota_sync.sync("tenant-a", [
        _row("fast", 0.5, account_ref="sk-" + "a" * 21)])
    assert out["rejected"][0]["reason"] == _PREFIX_REASON, out


def test_r32_span_binding_cross():
    # B-BIND-R31: segment layer keeps span explicitness.
    # Expectations derived from the N2/N3 grammar: subject
    # (strong/weak/compound) x separator family (space/_/-/
    # camelCase/mixed) x filler count x operator-preceding
    # punctuation x operator x value -- explicit operator in
    # the subject-to-value span refuses any token; the same
    # dimensions without an operator refuse only a structural
    # value, pure-letter adjacency passes.
    subjects = ["token", "secret", "password", "key", "auth"]
    fillers = ["value", "code", "string", "text"]
    reject, allow = [], []
    for s in subjects:
        for family in (" ", "_", "-", "camel", "mixed"):
            for n in (0, 1, 2, 3):
                if family == "camel":
                    head = s + "".join(
                        f.capitalize()
                        for f in fillers[:n])
                elif family == "mixed":
                    head = s + "".join(
                        (f.capitalize() if k % 2 == 0
                         else "_" + f)
                        for k, f in enumerate(fillers[:n]))
                else:
                    head = s + "".join(
                        family + f for f in fillers[:n])
                for pre in ("", " ", "-", "_", ".", ",", ";",
                            "|", "+", "{}", "<>", '""'):
                    for op in ("=banana", "=>banana",
                               ": banana", "==banana",
                               ":=banana", " is banana",
                               " are banana",
                               " equals banana",
                               " was banana", "是banana",
                               "为banana", "=abc12345"):
                        reject.append(f"{head}{pre}{op}")
                # Adjacency, no operator: pure-letter passes,
                # structural refuses (segment layer). Long
                # camel heads are opaque-shaped on their own
                # (retained strong-shape layer), so the allow
                # expectation applies below that length.
                if len(head) < 20:
                    allow.append(f"{head} banana")
                reject.append(f"{head} abc12345")
    # Compound subjects across separator families.
    for head in ("api_key", "apiKey", "api-key_value",
                 "apiKeyValue", "access_token",
                 "accessTokenValue", "client_secret",
                 "clientSecretValue", "access-token-code"):
        for op in ("=banana", ": banana", " is banana",
                   ",=banana", " == banana"):
            reject.append(f"{head}{op}")
        allow.append(f"{head} banana")
    # Checklist named surface + bracketed filler forms.
    reject += [
        "tokenValue=banana", "TokenValue=banana",
        "tokenVALUE=banana", "secretCode: banana",
        "passwordValue=banana", "apiKeyValue=banana",
        "tokenValueCode=banana", "accessTokenValue=banana",
        "clientSecretValue=banana",
        '{"tokenValue": "banana"}', "tokenValue_code=banana",
        "token_valueCode=banana", "tokenValue-code=banana",
        "token-valueCode=banana", "token{value}=banana",
        "token<value>=banana", "{token_value}=banana",
        "token_value}=banana", 'token_value""=banana',
        "token == banana", "token := banana",
        "token = = banana", "tokenValue=code",
        "token,=value", "tokenValue is code",
        "token = (banana)", "token(value)=banana"]
    allow += [
        "token count = 42", "token_data=banana",
        "token value banana", "tokenValue banana",
        "Secret Manager", "token-abcdefgh",
        "token = -- banana",
        "token -> banana", "token values = banana",
        "token value data = banana", "secret window: banana"]
    escapes = [c for c in reject if not _screen(c)]
    assert escapes == [], \
        f"{len(escapes)}/{len(reject)} escapes: {escapes[:10]}"
    false_blocks = [c for c in allow if _screen(c)]
    assert false_blocks == [], \
        f"{len(false_blocks)}/{len(allow)} false blocks: " \
        f"{false_blocks[:10]}"


def test_r32_span_holdout_generative():
    # Independent hold-out for B-BIND-R31: seed disjoint from
    # the main cross and from 303261/303312; hold-out
    # subjects, random separator family / filler count /
    # operator-preceding punctuation / operator / value.
    rnd = random.Random(303432)
    subjects = ["passwd", "passkey", "credentials",
                "sessionkey", "masterkey", "cookie", "bearer",
                "privatekey", "signingkey"]
    fillers = ["value", "code", "string", "text"]
    misjudged = []
    for _ in range(600):
        s = rnd.choice(subjects)
        family = rnd.choice((" ", "_", "-", "camel", "mixed"))
        n = rnd.randint(0, 3)
        chosen = [rnd.choice(fillers) for _ in range(n)]
        if family == "camel":
            head = s + "".join(f.capitalize() for f in chosen)
        elif family == "mixed":
            head = s + "".join(
                (f.capitalize() if k % 2 == 0 else "_" + f)
                for k, f in enumerate(chosen))
        else:
            head = s + "".join(family + f for f in chosen)
        word = "".join(rnd.choice(string.ascii_lowercase)
                       for _ in range(rnd.randint(3, 10)))
        if word in fillers:
            continue
        pre = rnd.choice(("", " ", "-", "_", ".", ",", ";",
                          "|", "+", "{}", "<>", '""', "#",
                          "@", "~"))
        op = rnd.choice(("=", "=>", ": ", "==", ":=",
                         " is ", " are ", " equals ",
                         " was ", "是", "为"))
        if not _screen(f"{head}{pre}{op}{word}"):
            misjudged.append(
                ("explicit", head, pre, op, word))
        if len(head) < 20 and _screen(f"{head} {word}"):
            misjudged.append(("adjacency", head, word))
    assert misjudged == [], misjudged[:10]


def test_r33_glued_vocab_cross():
    # B-BIND-R32: a letter run that decomposes completely
    # into the closed subject/filler/copula vocabulary is
    # split at those word boundaries (any case pattern),
    # then the r32 span rule decides unchanged. Dimensions:
    # subject (strong/weak/compound) x glued filler count
    # x case pattern (lower/upper/mixed/alternating) x
    # operator-preceding punctuation x operator; filler+
    # filler glue behind a separated subject; glued
    # adjacency (pure-letter passes, structural refuses).
    subjects = ["token", "secret", "password", "cookie",
                "bearer", "credential", "credentials",
                "apikey", "accesstoken", "clientsecret",
                "passkey", "authkey", "sessionkey",
                "key", "keys", "auth", "oauth", "session",
                "cred", "creds", "pass", "pin", "otp", "pw"]
    fillers = ["value", "code", "string", "text"]

    def case_forms(words):
        glued = "".join(words)
        return [
            glued,
            glued.upper(),
            words[0].upper() + "".join(words[1:]),
            words[0] + "".join(w.upper() for w in words[1:]),
            words[0].capitalize() + "".join(words[1:]),
            "".join(c.upper() if i % 2 else c
                    for i, c in enumerate(glued)),
        ]

    reject, allow = [], []
    for s in subjects:
        for n in (1, 2, 3):
            words = [s] + fillers[:n]
            for head in case_forms(words):
                for pre in ("", " ", "-", "_", ".", ",",
                            ";", "|", "+", "{}", "<>",
                            '""', "]", "`"):
                    for op in ("=banana", "=>banana",
                               ": banana", "==banana",
                               ":=banana", " is banana",
                               " are banana",
                               " equals banana",
                               " was banana", "是banana",
                               "为banana", "=abc12345"):
                        reject.append(f"{head}{pre}{op}")
                # Glued adjacency: pure-letter passes
                # (below the retained opaque-shape length),
                # structural refuses.
                if len(head) < 20:
                    allow.append(f"{head} banana")
                reject.append(f"{head} abc12345")
                reject.append(f"{head}-ufa62518")
    # Filler+filler glue behind a separated subject, and
    # subject+filler glue behind a separated compound
    # first part.
    for s in ("token", "secret", "auth", "key"):
        for pair in (("value", "code"), ("code", "text"),
                     ("string", "text"), ("text", "value"),
                     ("value", "value")):
            for head in case_forms(list(pair)):
                reject.append(f"{s} {head}=banana")
                reject.append(f"{s},{head},== banana")
                reject.append(f"{s} {head} abc12345")
                allow.append(f"{s} {head} banana")
    for head in ("access tokenvalue", "api keyvalue",
                 "client secretcode", "bearer tokenvalue",
                 "session cookievalue", "pass wordvalue",
                 "private keycode", "valuetoken",
                 "codetexttoken", "tokensecret"):
        reject.append(f"{head}=banana")
        if len(head) < 20:
            allow.append(f"{head} banana")
    # Glued copula is itself the explicit binding:
    # token is value / token value is, filler bound.
    reject += ["tokenisvalue banana",
               "tokenvalueis banana",
               "tokenisvalue=banana",
               "tokenvalueis=banana"]
    # Checklist named surface.
    reject += [
        "TOKENVALUE=banana", "tokenvalue=banana",
        "secretcode=banana",
        "authstringText` = yrqosfkov",
        "CookieStringCodetext]=aipkpkpqz",
        "ACCESSTOKENTEXTVALUETEXT,== dkx",
        "cookiestring-ufa62518",
        "tokenvalue1=banana", "passwordishunter2",
        "tokenisabc123", "apikeyisXYZ"]
    # Cannot fully decompose -> never split; benign
    # compounds and whole descriptive forms pass, as do
    # bare subject+filler glue (no bound value) and the
    # recorded weak glued-digit limit.
    allow += [
        "tokenvalue banana", "tokenizer=banana",
        "monkey=banana", "secretary=banana",
        "secretariat=banana", "tokens", "tokens=banana",
        "auth0=banana", "oauth2=banana", "key123456",
        "tokenvalues=banana", "secretcodes=banana",
        "tokenissue=banana", "keycode", "authcode",
        "keyvalue", "codetext", "valuecode"]
    escapes = [c for c in reject if not _screen(c)]
    assert escapes == [], \
        f"{len(escapes)}/{len(reject)} escapes: {escapes[:10]}"
    false_blocks = [c for c in allow if _screen(c)]
    assert false_blocks == [], \
        f"{len(false_blocks)}/{len(allow)} false blocks: " \
        f"{false_blocks[:10]}"


def test_r33_glued_vocab_holdout_generative():
    # Independent hold-out for B-BIND-R32: seed disjoint
    # from the main cross and from 303261/303312/303432;
    # hold-out subjects, random glued filler sequence and
    # case pattern, operator-preceding punctuation,
    # operator and value. Explicit glued binding refuses;
    # glued adjacency refuses only a structural value.
    rnd = random.Random(303533)
    subjects = ["passwd", "passphrase", "passcode",
                "refreshtoken", "authtoken", "privatekey",
                "secretkey", "accesskey", "masterkey",
                "signingkey", "encryptionkey", "pwd",
                "pswd"]
    fillers = ["value", "code", "string", "text"]
    misjudged = []
    for _ in range(800):
        s = rnd.choice(subjects)
        chosen = [rnd.choice(fillers)
                  for _ in range(rnd.randint(1, 3))]
        words = [s] + chosen
        glued = "".join(words)
        form = rnd.randrange(6)
        if form == 0:
            head = glued
        elif form == 1:
            head = glued.upper()
        elif form == 2:
            head = s.upper() + "".join(chosen)
        elif form == 3:
            head = s + "".join(w.upper() for w in chosen)
        elif form == 4:
            head = s.capitalize() + "".join(chosen)
        else:
            head = "".join(
                c.upper() if i % 2 else c
                for i, c in enumerate(glued))
        word = "".join(rnd.choice(string.ascii_lowercase)
                       for _ in range(rnd.randint(3, 10)))
        if word in fillers:
            continue
        pre = rnd.choice(("", " ", "-", "_", ".", ",", ";",
                          "|", "+", "{}", "<>", '""', "#",
                          "@", "~", "]", "`"))
        op = rnd.choice(("=", "=>", ": ", "==", ":=",
                         " is ", " are ", " equals ",
                         " was ", "是", "为"))
        if not _screen(f"{head}{pre}{op}{word}"):
            misjudged.append(
                ("explicit", head, pre, op, word))
        if len(head) < 20 and _screen(f"{head} {word}"):
            misjudged.append(("adjacency", head, word))
        if not _screen(f"{head}-{word}12345"):
            misjudged.append(("structural", head, word))
    assert misjudged == [], misjudged[:10]


