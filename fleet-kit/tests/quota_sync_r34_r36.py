# Part of test_quota_sync.py (r34-r36 binding crosses + holdouts); exec'd into the facade
# namespace in order -- not collected standalone (no test_ prefix).
# Split move-only 2026-12-31; body below is verbatim original
# lines 1551-1971.
def test_r34_digit_boundary_and_leet_cross():
    # B-BIND-R33a: digit<->letter boundary segmentation in
    # the single spanned-segment pipeline. Dimensions:
    # digit prefix length x strong/weak subject x
    # operator/copula x value, digit infix before the
    # subject, benign digit identifiers and the weak
    # glued-digit limit on the allow face.
    # B-BIND-R33b: leet 1->l beside 1->i, plain and
    # aggressive, subject and filler positions.
    strong = ["token", "secret", "password", "cookie",
              "bearer", "credential", "credentials",
              "apikey", "accesstoken", "clientsecret",
              "passkey", "authkey", "sessionkey", "pwd"]
    weak = ["key", "keys", "auth", "oauth", "session",
            "cred", "creds", "pass", "pin", "otp", "pw"]
    reject, allow = [], []
    for s in strong + weak:
        for prefix in ("1", "9", "12", "123", "2024",
                       "value1", "abc123", "sha256",
                       "x9y8"):
            for op in ("=banana", "=>banana", ": banana",
                       "==banana", ":=banana",
                       " is banana", " are banana",
                       " equals banana", " was banana",
                       "是banana", "为banana"):
                reject.append(f"{prefix}{s}{op}")
            reject.append(f"{prefix}{s} abc12345")
            reject.append(f"{prefix}{s}value=banana")
            reject.append(f"{prefix}{s}code is banana")
            if s in weak:
                allow.append(f"{prefix}{s} banana")
    # Checklist named surface.
    reject += [
        "1token=banana", "value1token=banana",
        "abc123token=banana", "9password=banana",
        "sha256token=banana", "1token is banana",
        "value1secretcode=banana", "3cookie=banana",
        "1key=banana", "1auth=banana", "2session=banana",
        "oauth2token=banana", "auth0token=banana",
        "auth0secret=banana", "password1=banana",
        "1key abc12345", "1token abc12345",
        "auth1key=banana", "api1key=banana",
        "client1secret=banana", "keyvalue1=banana"]
    allow += [
        "oauth2=banana", "auth0=banana", "sha256=banana",
        "gpt4=banana", "v2=banana", "claude3=banana",
        "key123456", "key2=banana", "session2=banana",
        "key2value=banana", "1key banana",
        "auth0value=banana", "oauth2value=banana",
        "auth0code=banana", "gpt4o=banana",
        "claude3opus=banana", "sha256sum=banana",
        "StrongPass1=banana", "valuekey1=banana",
        "oauth2 flow", "auth0 tenant", "window-2024",
        "secret-window-2024", "token window 2024"]
    # Leet alternation: 1->l in subject and filler
    # positions, 1->i kept, both plain (between letters)
    # and aggressive (edge) forms, case patterns.
    reject += [
        "c1ientsecret=banana", "credentia1s=banana",
        "t0kenva1ue=banana", "va1uetoken=banana",
        "c1ientsecretvalue=banana", "p1nvalue=banana",
        "C1IENTSECRET=banana", "CREDENTIA1S=banana",
        "tokenva1ue=banana", "secretc0de=banana",
        "va1ue token=banana", "c0detoken=banana",
        "credentia1=banana", "1c1ientsecret=banana",
        "2credentia1s=banana", "sess10n=banana",
        "ap1key=banana", "passw0rd=banana",
        "c1ient secret=banana", "c1ientsecret is banana"]
    allow += [
        "c1ient=banana", "va1ue=banana", "g1t4=banana",
        "s1gnature=banana", "auth0=banana",
        "oauth2=banana", "window-2024"]
    escapes = [c for c in reject if not _screen(c)]
    assert escapes == [], \
        f"{len(escapes)}/{len(reject)} escapes: {escapes[:10]}"
    false_blocks = [c for c in allow if _screen(c)]
    assert false_blocks == [], \
        f"{len(false_blocks)}/{len(allow)} false blocks: " \
        f"{false_blocks[:10]}"


def test_r34_digit_leet_holdout_generative():
    # Independent hold-out for B-BIND-R33a/R33b: seed
    # disjoint from the main cross and from
    # 303261/303312/303432/303533; random digit prefix,
    # subject, operator and value for the digit family,
    # and random 1-substitution (i-position or l-position)
    # in subject/filler for the leet family.
    rnd = random.Random(303634)
    subjects = ["passwd", "passphrase", "passcode",
                "refreshtoken", "authtoken", "privatekey",
                "secretkey", "accesskey", "masterkey",
                "signingkey", "encryptionkey", "pswd",
                "token", "secret", "cookie"]
    misjudged = []
    for _ in range(800):
        s = rnd.choice(subjects)
        prefix = "".join(
            rnd.choice(string.digits + string.ascii_lowercase)
            for _ in range(rnd.randint(1, 6)))
        if not any(c.isdigit() for c in prefix):
            prefix += rnd.choice(string.digits)
        # The prefix must end in a digit so the subject is
        # reached across a digit boundary, and must not
        # itself end in a subject/filler word.
        if prefix[-1].isalpha():
            prefix += rnd.choice(string.digits)
        word = "".join(rnd.choice(string.ascii_lowercase)
                       for _ in range(rnd.randint(3, 10)))
        op = rnd.choice(("=", "=>", ": ", "==", ":=",
                         " is ", " are ", " equals ",
                         " was ", "是", "为"))
        if not _screen(f"{prefix}{s}{op}{word}"):
            misjudged.append(
                ("digit", prefix, s, op, word))
        # Leet: substitute one i or l in subject+filler
        # with 1; the matching fold must recover it.
        filler = rnd.choice(
            ("value", "code", "string", "text", ""))
        glued = s + filler
        spots = [i for i, c in enumerate(glued)
                 if c in "il"]
        if spots:
            i = rnd.choice(spots)
            leet = glued[:i] + "1" + glued[i + 1:]
            if not _screen(f"{leet}{op}{word}"):
                misjudged.append(
                    ("leet", leet, op, word))
    assert misjudged == [], misjudged[:10]


def test_r35_mixed_ambiguous_boundary_leet_cross():
    # B-BIND-R34a: mixed ambiguous glyphs (1/!/|) in one
    # token -- i-positions and l-positions coexist, the
    # guided per-run DP fold chooses each position
    # independently. Dimensions: subject+filler word x
    # glyph per ambiguous position x operator; adjacency
    # with a pure-letter token stays descriptive.
    import itertools
    reject, allow = [], []
    for word in ("pinvalue", "credentialvalue",
                 "clientsecretvalue", "pincredential",
                 "valuepin", "credentialpin",
                 "signingkeyvalue", "privatekeyvalue",
                 "sessionkeyvalue", "cookievalue",
                 "pinstring", "credentialstring"):
        spots = [i for i, c in enumerate(word) if c in "il"]
        for glyphs in itertools.product("1!|", repeat=len(spots)):
            spelled = list(word)
            for i, g in zip(spots, glyphs):
                spelled[i] = g
            spelled = "".join(spelled)
            reject += [f"{spelled}=banana",
                       f"{spelled} is banana",
                       f"{spelled} abc12345"]
    # Checklist named surface (a).
    reject += [
        "cr3d3nt141=banana", "p1nva1ue=banana",
        "p1ncredentia1=banana", "va1uep1n=banana",
        "cr3d3nt141value=banana", "p1ncredentia!=banana",
        "c1ientsecret=banana", "p1nvalue=banana",
        "t0kenva1ue=banana"]
    allow += ["p!n banana", "c!ientsecret banana",
              "p|n banana", "c|ientsecret banana",
              "p1n banana", "token banana"]
    # B-BIND-R34b: boundary digit segment x continuous /
    # tail leet subject. Dimensions: boundary segment
    # (incl. 0/73/130) x leet subject x prefix/suffix x
    # filler; identifier protections keep their verdicts.
    for subject in ("s35510n", "p455w0rd", "credentia1",
                    "va1uecredentia1", "c1ientsecret",
                    "t0ken", "s3cr3t", "c00kie", "b34r3r",
                    "p1n", "53ss10nkey", "cr3d3nt141"):
        for boundary in ("0", "8", "9", "73", "130", "42"):
            reject += [
                f"{boundary}{subject}=banana",
                f"{subject}{boundary}=banana",
                f"{boundary}{subject}value=banana",
                f"{subject}value{boundary}=banana"]
    # Checklist named surface (b).
    reject += [
        "73s35510nkey=banana", "s35510nkey73=banana",
        "73p455w0rd=banana", "p455w0rd73=banana",
        "8va1uecredentia1=banana",
        "va1uecredentia1130=banana", "1s35510n=banana",
        "s35510n9=banana", "credentia10=banana",
        "s35510n0=banana", "0va1uecredentia1=banana",
        "73t0ken=banana", "73token=banana",
        "token73=banana"]
    allow += [
        "oauth2=banana", "auth0=banana", "sha256=banana",
        "gpt4=banana", "claude3=banana", "pass2=banana",
        "key2=banana", "session2=banana", "key123456",
        "4uth0=banana", "04uth2=banana",
        "window-2024", "secret-window-2024",
        "auth0value=banana", "oauth2value=banana"]
    # B-BIND-R34c: !->l and | in the glyph closed set,
    # dual-mapped on every route; filler alone and
    # descriptive spellings stay allowed.
    reject += [
        "c!ientsecret=banana", "credentia!s=banana",
        "va!uetoken=banana", "c!ientsecretvalue=banana",
        "p!n=banana", "s!gningkey=banana",
        "c|ientsecret=banana", "credentia|s=banana",
        "va|uetoken=banana", "p|n=banana",
        "s|gningkey=banana", "token|value=banana"]
    allow += [
        "c1ient=banana", "va1ue=banana", "1value=banana",
        "4code=banana", "3text=banana",
        "s1gnature=banana", "g1t4=banana",
        "tokenizer=banana", "secretary=banana"]
    escapes = [c for c in reject if not _screen(c)]
    assert escapes == [], \
        f"{len(escapes)}/{len(reject)} escapes: {escapes[:10]}"
    false_blocks = [c for c in allow if _screen(c)]
    assert false_blocks == [], \
        f"{len(false_blocks)}/{len(allow)} false blocks: " \
        f"{false_blocks[:10]}"
    # Performance bound: multi-ambiguous long tokens stay
    # near-linear (guided DP is linear in run length, no
    # per-position combination enumeration).
    for value in ("p1nva1ue" * 16 + "=banana",
                  "1!|" * 42 + "=banana",
                  "cr3d3nt141va1uep1n" * 6 + "=banana",
                  "a1" * 64 + "=banana"):
        start = time.time()
        _screen(value)
        assert time.time() - start < 1, value[:24]


def test_r35_mixed_leet_holdout_generative():
    # Independent hold-out for B-BIND-R34a/b/c: seed
    # disjoint from the main cross and from
    # 303261/303312/303432/303533/303634; random subject +
    # filler with every i/l position randomly spelled
    # 1/!/|, random deterministic leet, random boundary
    # digit segment on either side, explicit binding.
    rnd = random.Random(303735)
    subjects = ["password", "passwd", "passphrase",
                "passcode", "passkey", "apikey",
                "accesstoken", "refreshtoken", "authtoken",
                "clientsecret", "privatekey", "secretkey",
                "accesskey", "masterkey", "signingkey",
                "encryptionkey", "sessionkey", "authkey",
                "secret", "token", "credential",
                "credentials", "cookie", "bearer",
                "session", "pin"]
    deterministic = {"o": "0", "e": "3", "a": "4",
                     "s": "5", "t": "7", "b": "8"}
    misjudged = []
    for _ in range(800):
        glued = rnd.choice(subjects) + rnd.choice(
            ("value", "code", "string", "text", ""))
        spelled = []
        for c in glued:
            if c in "il":
                spelled.append(rnd.choice("1!|"))
            elif c in deterministic and rnd.random() < 0.7:
                spelled.append(deterministic[c])
            else:
                spelled.append(c)
        spelled = "".join(spelled)
        boundary = rnd.choice(
            ("", "0", "8", "9", "73", "130", "42", "2024"))
        if rnd.random() < 0.5:
            spelled = boundary + spelled
        else:
            spelled = spelled + boundary
        op = rnd.choice(("=", "=>", ": ", "== ", " is ",
                         " equals ", "是", "为"))
        word = "".join(rnd.choice(string.ascii_lowercase)
                       for _ in range(rnd.randint(3, 10)))
        if not _screen(f"{spelled}{op}{word}"):
            misjudged.append((spelled, op, word))
    assert misjudged == [], misjudged[:10]


def test_r36_separator_split_and_standard_leet_cross():
    # B-BIND-R35a: separator-split subjects. Dimensions:
    # every subject x every split position x separator
    # {- _ . /} x plain/leet spelling, long chains, and
    # double splits on short subjects; adjacency with a
    # pure-letter token stays descriptive, the protection
    # surface keeps its verdicts.
    import itertools
    reject, allow = [], []
    leet = {"o": "0", "e": "3", "a": "4", "s": "5",
            "t": "7", "b": "6", "g": "9", "i": "1",
            "l": "1"}
    subjects = (list(quota_sync._STRONG_SUBJECTS)
                + list(quota_sync._WEAK_SUBJECTS))
    for subject in subjects:
        spelled = "".join(leet.get(c, c) for c in subject)
        for sep in "-_./":
            for i in range(1, len(subject)):
                reject += [
                    f"{subject[:i]}{sep}{subject[i:]}=banana",
                    f"{spelled[:i]}{sep}{spelled[i:]}=banana"]
            reject.append(sep.join(subject) + "=banana")
            if len(subject) <= 8:
                for i, j in itertools.combinations(
                        range(1, len(subject)), 2):
                    reject.append(
                        f"{subject[:i]}{sep}{subject[i:j]}"
                        f"{sep}{subject[j:]}=banana")
    # Checklist named surface (a) + sibling separators.
    reject += [
        "t-oken=banana", "se-cret=banana",
        "enc-ryptionkey=banana", "cr3d3nt-141=banana",
        "t-o-k-e-n=banana", "t oken = banana",
        "pass*word=banana", "t-oken-value=banana",
        "token-va-lue=banana", "cli-ent-secret=banana",
        "ke-y=banana", "se-cret abc123",
        "cr3-d3n7!41svalu3=banana",
        "c|!en/ts3cr37=banana",
        "encrypt10nk3y/va|/u3=banana"]
    allow += [
        "se-cret banana", "t-oken banana", "ke-y banana",
        "tokenizer=banana", "token-izer=banana",
        "to-ken-izer=banana", "secretary=banana",
        "sec-retary=banana", "example.com/token",
        "example.com/to-ken", "path/to/secret",
        "secret-window-2024", "secret-window=banana",
        "t-oken-window=banana", "oauth2=banana",
        "auth0=banana", "au-th0=banana",
        "ses-sion2=banana", "key6=banana"]
    # B-BIND-R35b: 6->b / 9->g standard mappings in the
    # deterministic set, word-initial included; digit-
    # segment exemptions judged on the original spelling.
    for word in subjects + ["bearervalue", "signingvalue",
                            "signingkeyvalue"]:
        for ch, rep in (("b", "6"), ("g", "9")):
            spots = [i for i, c in enumerate(word) if c == ch]
            for r in range(1, len(spots) + 1):
                for combo in itertools.combinations(spots, r):
                    spelled = list(word)
                    for i in combo:
                        spelled[i] = rep
                    reject.append(
                        "".join(spelled) + "=banana")
    reject += ["6earer=banana", "6earervalue=banana",
               "si9nin9=banana", "signing=banana"]
    allow += [
        "sha256=banana", "sha-256=banana", "ipv6=banana",
        "win1999=banana", "1999 token", "gpt4=banana",
        "pass2=banana", "session2=banana",
        "key123456", "key123456=banana",
        "signing banana", "signing ceremony"]
    escapes = [c for c in reject if not _screen(c)]
    assert escapes == [], \
        f"{len(escapes)}/{len(reject)} escapes: {escapes[:10]}"
    false_blocks = [c for c in allow if _screen(c)]
    assert false_blocks == [], \
        f"{len(false_blocks)}/{len(allow)} false blocks: " \
        f"{false_blocks[:10]}"
    # Performance bound: long split chains and many-segment
    # descriptive text stay near-linear (reassembly DP is
    # bounded by concat length, no subsequence explosion).
    for value in ("t-" * 60 + "oken=banana",
                  "a-" * 60 + "=banana",
                  "x " * 60 + "=banana",
                  "-".join("credentialvalue") + "=banana"):
        start = time.time()
        _screen(value)
        assert time.time() - start < 1, value[:24]


def test_r36_split_leet_holdout_generative():
    # Independent hold-out for B-BIND-R35a/b: seed disjoint
    # from the main cross and from 303261/303312/303432/
    # 303533/303634/303735; random subject + filler, random
    # deterministic leet (6/9 included) and ambiguous
    # glyphs, 1-3 random separator splits, explicit
    # binding. Benign compounds split the same way stay
    # allowed.
    rnd = random.Random(303836)
    subjects = [s for s in quota_sync._STRONG_SUBJECTS]
    deterministic = {"o": "0", "e": "3", "a": "4",
                     "s": "5", "t": "7", "b": "6",
                     "g": "9"}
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
            split += rnd.choice("-_./") + piece
        op = rnd.choice(("=", "=>", ": ", "== ", " is ",
                         " equals ", "是", "为"))
        word = "".join(rnd.choice(string.ascii_lowercase)
                       for _ in range(rnd.randint(3, 10)))
        if not _screen(f"{split}{op}{word}"):
            misjudged.append((split, op, word))
    for _ in range(200):
        benign = rnd.choice(
            ("tokenizer", "secretary", "secretariat"))
        cut = rnd.randint(1, len(benign) - 1)
        split = (benign[:cut] + rnd.choice("-_./")
                 + benign[cut:])
        if _screen(f"{split}=banana"):
            misjudged.append(("benign", split))
    assert misjudged == [], misjudged[:10]


