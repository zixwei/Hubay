# Part of test_quota_sync.py (design v2.6.1 format-allowlist matrices); exec'd into the facade
# namespace in order -- not collected standalone (no test_ prefix).
# Split move-only 2026-12-31; body below is verbatim original
# lines 477-1112.
# ------------------------------------------------------------------
# Design v2.6.1 format-allowlist criterion (PR #303, comments
# 7882894787 design + 7883015753 finalized): account_ref is a
# slug/UUID format gate plus the N1 closed sk-/rk- long-prefix
# refusal; provider/unit refuse strong shapes or subject-bound
# values (N2 explicit binding refuses any token, adjacency/
# segment binding refuses only N3 structural value shapes, pure-
# letter descriptive tokens pass); the whole row is scanned only
# for credential keys, depth, and N6 numeric bounds. The r20-r30
# word-shape matrices are retired with that criterion and
# replaced by the format/binding matrices below (generative
# crosses + an independent hold-out seed), the deletion
# regression, and pipeline invariants -- gate four pieces.
# ------------------------------------------------------------------

def _screen(value):
    return quota_sync._secret_shaped_value(value)


def _reject_matrix():
    import base64
    cases = []
    strong = ["password", "passwd", "passphrase", "passcode",
              "token", "secret", "apikey", "credential", "cookie",
              "bearer", "pwd"]
    for s in strong:  # subjects x binding forms; explicit forms
        # refuse pure-letter values too (N2), adjacency/segment
        # forms refuse structural values (N3)
        cases += [f"{s}=hunter2xyz", f"{s} => banana",
                  f'{{"{s}": "banana"}}', f"{s}: hunter2xyz",
                  f"{s}: banana", f"{s}=banana", f"{s} is banana",
                  f"{s} are banana", f"{s} is hunter2xyz",
                  f"{s} - hunter2xyz", f"{s} hunter2xyz",
                  f"{s} value abc12345", f"{s} code is abc12345",
                  f"{s}-12345678", f"{s}-abc123",
                  f"prod-{s}-12345678", f"my-{s}-value-12345678",
                  f"{s}12345678", f"{s}123"]
    for s in ["api key", "access token", "client secret",
              "private key", "pass word", "session cookie",
              "bearer token"]:  # compound subjects x forms
        cases += [f"{s}=hunter2xyz", f"{s} is banana",
                  s.replace(" ", "-") + "-12345678",
                  s.replace(" ", "_") + "=banana"]
    for s in ["key", "auth", "pass", "cred", "session", "oauth",
              "pin", "otp"]:  # weak subjects, same N2/N3 layers
        cases += [f"{s}=hunter2xyz", f'{{"{s}": "banana"}}',
                  f"{s}=banana", f"{s}-12345678", f"{s} abc123"]
    cases += ["pin 1234", "otp is 123456", "pin-1234",
              "otp123456", "pin1234",
              # N2 follow-up examples (7883015753 suggestion 1)
              "token = banana", 'api_key="<redacted>"',
              "api_key=<redacted>", "token=banana",
              "(token)=banana", "[api_key]: banana"]
    vendor = ["sk-" + "A1" * 12, "sk-live-" + "Ab1" * 8,
              "rk_test_" + "Ab1" * 8, "ghp_" + "A" * 30,
              "gho_" + "B" * 30, "github_pat_" + "C" * 30,
              "xoxb-" + "1" * 12, "AKIA" + "1" * 16,
              "ASIA1234567890ABCDEF", "AIza" + "A1_-" * 8,
              "glpat-" + "Ab1" * 6, "npm_" + "Ab1" * 6,
              "pypi-" + "Ab1" * 6, "hf_" + "Ab1" * 6,
              "whsec_" + "Ab1" * 6, "ya29." + "Ab1" * 6,
              "SG." + "Ab1" * 6 + "." + "Cd2" * 6,
              "-----BEGIN RSA PRIVATE KEY-----",
              "eyJ" + "a1" * 8 + "." + "b2" * 8 + "." + "c3" * 4,
              "https://user:hunter2xyz@example.com/x",
              "admin:hunter2xyz@db.internal"]
    for v in vendor:  # vendor shapes x 2 positions
        cases += [v, f"note {v} end"]
    rnd = random.Random(7)
    for n in (24, 32, 48):  # seeded opaque tokens
        for _ in range(10):
            cases.append("".join(
                rnd.choice(string.ascii_letters + string.digits)
                for _ in range(n)))
    cases += ["0123456789abcdef" * 2, "0123456789abcdef" * 4]
    for payload in [b"password=hunter2xyz", b"token is abc12345",
                    b"ghp_" + b"A" * 30, b"secret-12345678",
                    b"api_key=banana"]:  # base64 bound material
        cases.append(base64.b64encode(payload).decode())
    cases += ["p4ssw0rd=hunter2xyz", "p@55w0rd=hunter2xyz",
              "t0ken-12345678", "ｐａｓｓｗｏｒｄ=hunter2xyz",
              "pass\u200bword=hunter2xyz",
              "p%61ssword=hunter2xyz",
              "password%3Dhunter2xyz",
              # N6 decode fixed point: double percent, entity,
              # entity-after-percent combinations still refuse
              "p%2561ssword=hunter2xyz",
              "&#112;assword=hunter2xyz",
              "%26%23112%3Bassword=hunter2xyz",
              "\\u0070assword=hunter2xyz"]
    return cases


def _allow_matrix():
    import base64
    cases = []
    descriptive = ["window", "policy", "manager", "report",
                   "ledger", "schedule", "vault", "store",
                   "rotation", "expiry", "count", "status",
                   "health", "inventory", "notebook", "cookbook",
                   "rulebook", "garden", "recipe", "santa", "ring",
                   "sauce"]
    for s in ["password", "token", "secret", "auth", "key",
              "session", "cookie", "credential"]:
        for d in descriptive:  # adjacency/segment pure-letter
            cases += [f"{s}-{d}", f"{s} {d}", f"{s}-{d}-2024",
                      f"{s} {d} report"]
    cases += [
              # N2/N3 boundary + descriptive forms
              "token banana", "tokenizer banana",
              "my-token banana", "Secret Manager",
              "Token Bucket", "key 管理", "token 管理",
              "token-abcdefgh", "secret-window-12345678",
              "token value banana", "password manager review",
              "token count is 42", "auth uptime is 99",
              "pin uptime is 99", "bearer token required",
              "quarterly revenue grew this year",
              "the quick brown fox jumps over the lazy dog",
              "the cat is here", "monkey ladder banana is here",
              "tokenizer123", "secretary", "secret-manager",
              "Auth0", "OAuth2", "auth0-note",
              "Primary-Production-Account-For-Team-Alpha-01",
              "123e4567-e89b-12d3-a456-426614174000",
              "2026-12-18T10:00:00Z",
              # explicit slot with no token does not trigger
              "token=", "token=***", "token: ", "password = ---"]
    for u in ["120ms", "60hz", "5kg", "10px", "2gb", "100pt",
              "1st", "1am", "11pm", "30s", "5min", "2h", "100mb",
              "3tb", "44khz", "9v", "220v"]:  # unit-suffix refs
        cases.append(f"monkey-{u}")
    for b in ["rulebook", "songbook", "hymnbook", "gradebook",
              "checkbook", "passbook", "logbook", "playbook",
              "handbook", "workbook", "notebook"]:
        cases += [f"secret-{b}", f"token-{b}-2024"]
    for c in ["tub", "toolbin", "washtub", "cookiebin",
              "storagebin", "filecabinet", "stand", "bin",
              "cabinet", "locker"]:
        cases += [f"key-{c}", f"auth-{c}-schedule"]
    cases.append(base64.b64encode(
        b"password policy document for the team").decode())
    cases.append(base64.b64encode(
        b"secret window report").decode())
    cases += ["a" * 50000, "xqzw" * 12500,
              "hello world " * 3000, "secret window " * 3000]
    return cases


def test_v261_strong_shape_and_binding_matrix():
    cases = _reject_matrix()
    escapes = [c for c in cases if not _screen(c)]
    assert escapes == [], f"{len(escapes)}/{len(cases)} escapes"


def test_v261_descriptive_allow_matrix():
    cases = _allow_matrix()
    false_blocks = [c for c in cases if _screen(c)]
    assert false_blocks == [], \
        f"{len(false_blocks)}/{len(cases)} false blocks"


def test_v261_holdout_siblings():
    # Hold-out: subjects, nouns, values, vendor siblings and
    # random seeds that appear in neither the implementation nor
    # the main matrices above.
    import base64
    rnd = random.Random(20261218)
    reject = []
    for s in ["passwd", "passkey", "credentials", "sessionkey",
              "masterkey", "signingkey"]:
        reject += [f"{s}=Zx9qw8er", f"{s} is banana",
                   f"acct-{s}-98765432", f"{s}987654"]
    for v in ["sk-proj-" + "Qw9" * 10, "sk-ant-" + "Qw9" * 10,
              "ghs_" + "Z" * 36, "glrt-" + "Qw9" * 6,
              "dop_v1_" + "Qw9" * 8, "ABIA" + "9" * 16,
              "ANPA" + "9" * 16]:
        reject += [v, f"ref:{v}"]
    for n in (26, 40, 64):
        for _ in range(15):
            reject.append("".join(
                rnd.choice(string.ascii_letters + string.digits
                           + "-_") for _ in range(n)).strip("-_"))
    reject += [base64.urlsafe_b64encode(
        b"client_secret=Zx9qw8er").decode(),
               "oauth=banana", "refresh token is banana",
               "api-key: banana"]
    assert [c for c in reject if not _screen(c)] == []
    allow = []
    for s in ["password", "token", "secret", "session", "auth"]:
        for d in ["dashboard", "console", "portal", "calendar",
                  "archive", "profile", "registry", "catalog",
                  "index", "folder", "settings", "backup",
                  "healthcheck", "runbook",
                  "fileserver", "printserver", "datacenter"]:
            allow += [f"{s}-{d}", f"{s}-{d}-1234",
                      f"{s} {d} is healthy"]
    allow += ["tokenizerschedule-schedule",
              "keyvault-schedule-12345678", "secret sauce",
              "token ring", "key ring", "session cookie policy",
              "bearer token expiry is soon",
              "quota reset at midnight",
              "account manager report 2024", "monkey-16-9",
              "team-alpha-account-01"]
    assert [c for c in allow if _screen(c)] == []


def test_v261_screening_performance():
    # Oversized inputs stay near-linear, never quadratic; the
    # screened write/read strings are <=128 chars (constant
    # bound), row screening is linear in row size (N6).
    rnd = random.Random(42)
    cases = [("a" * 50000, False), ("xqzw" * 12500, False),
             ("secret window " * 3000, False),
             ("hello world " * 3000, False),
             ("".join(rnd.choice(
                 string.ascii_letters + string.digits)
                 for _ in range(50000)), True)]
    for value, expected in cases:
        start = time.time()
        assert _screen(value) is expected
        assert time.time() - start < 5, value[:20]
    times = {}
    for n in (4000, 32000):
        start = time.time()
        _screen("a" * n)
        times[n] = time.time() - start
    assert times[32000] < times[4000] * 20 + 1, times


def test_v261_sync_level_screening(client):
    # Reject at sync layer: bound value in provider/unit,
    # credential keys at any depth. Slug account_refs and
    # extra-field values pass (format gate + ruling 2).
    rows = [
        _row("fast", 0.5, provider="token=banana"),
        _row("fast", 0.5, unit="password=banana"),
        _row("fast", 0.5, meta={"api_key": "x"}),
        _row("fast", 0.5, **{"x-api-key": "x"}),
    ]
    out = quota_sync.sync("tenant-a", rows)
    assert out["synced"] == 0, out
    assert len(out["rejected"]) == len(rows), out
    out = quota_sync.sync("tenant-a", [
        _row("fast", 0.5, account_ref="secret-12345678",
             provider="token-manager", unit="tokens",
             note="the password is hunter2xyz")])
    assert out["synced"] == 1, out
    assert "hunter2xyz" not in json.dumps(
        quota_sync.snapshots("tenant-a"))
    r = client.post("/dispatch/quota-sync", headers=ADMIN, json={
        "rows": [_row("fast", 0.5, provider="token=banana")]})
    assert r.status_code == 200, r.text
    assert r.json()["synced"] == 0, r.text


def test_v261_stored_shapes_redacted_on_read(client):
    # Read path: format gate + N1 for account_ref; a slug ref
    # with a subject segment reads back normally.
    _insert_raw("secret-12345678", 0.5)
    _insert_raw("0123456789abcdef" * 4, 0.5)
    _insert_raw("secret-window-2024", 0.5)
    _insert_raw("sk-" + "a" * 21, 0.5)
    r = client.get("/dispatch/quota", headers=ADMIN)
    assert r.status_code == 200, r.text
    assert "0123456789abcdef" * 4 not in r.text
    assert "sk-" + "a" * 21 not in r.text
    body = r.json()
    assert body["degraded"] is True and body["degraded_count"] == 2
    refs = {s["account_ref"] for s in body["snapshots"]}
    assert "secret-window-2024" in refs
    assert "secret-12345678" in refs
    assert "[redacted]" in refs


_FORMAT_REASON = (
    "account_ref format invalid: use a lowercase slug (a-z, "
    "0-9, single hyphens between segments, 1-32 chars, e.g. "
    "claude-acc-01) or a canonical lowercase UUID (8-4-4-4-12)")
_PREFIX_REASON = ("account_ref format invalid: reserved "
                  "credential-shaped prefix")


def test_v261_account_ref_format_and_n1(client):
    ok = ["a", "123", "acc-slow-2", "claude-acc-01", "sk-01",
          "a" * 32, "0123456789abcdef" * 2,
          "123e4567-e89b-12d3-a456-426614174000",
          "sk-" + "a" * 20, "rk-" + "b" * 20, "secret-manager"]
    for ref in ok:  # 32-hex passes: recorded residual (N1)
        out = quota_sync.sync("tenant-a", [
            _row("fast", 0.5, account_ref=ref)])
        assert out["synced"] == 1, (ref, out)
    bad = ["a" * 33, "Acc-slow", "acc_slow", "acc@slow",
           "acc.slow", "acc slow", "账户一", "acc%20slow",
           "acc--slow", "-acc", "acc-",
           "123E4567-E89B-12D3-A456-426614174000",
           "{123e4567-e89b-12d3-a456-426614174000}",
           "urn:uuid:123e4567-e89b-12d3-a456-426614174000",
           "primary-production-account-for-team-alpha-01"]
    for ref in bad:
        out = quota_sync.sync("tenant-a", [
            _row("fast", 0.5, account_ref=ref)])
        assert out["synced"] == 0, (ref, out)
        assert out["rejected"][0]["reason"] == _FORMAT_REASON, out
        if len(ref) > 8:
            assert ref not in out["rejected"][0]["reason"]
    for ref in ["sk-" + "a" * 21, "rk-" + "b" * 21,
                "sk-live-" + "c" * 16]:
        out = quota_sync.sync("tenant-a", [
            _row("fast", 0.5, account_ref=ref)])
        assert out["synced"] == 0, (ref, out)
        assert out["rejected"][0]["reason"] == _PREFIX_REASON, out
    # Write path strips, then stores the normalized slug.
    out = quota_sync.sync("tenant-a", [
        _row("fast", 0.5, account_ref=" acc-strip ")])
    assert out["synced"] == 1, out
    refs = {s["account_ref"]
            for s in quota_sync.snapshots("tenant-a")["snapshots"]}
    assert "acc-strip" in refs


def test_v261_n2_n3_layering():
    # Explicit refuses any token; adjacency/segment pure-letter
    # passes, structural refuses. Same example both layers.
    for value in ["Secret Manager", "Token Bucket", "key 管理"]:
        assert not _screen(value), value
    for value in ["secret=Manager", "token=Bucket", "key=管理",
                  "token = banana", 'api_key="<redacted>"',
                  "token是banana", "token为banana"]:
        assert _screen(value), value
    for value, expected in [
            ("tokenizer banana", False), ("token banana", False),
            ("token=banana", True), ("my-token banana", False),
            ("my-token=banana", True), ("token abc123", True),
            ("token abc#def", True), ("token-abc123", True),
            ("token-abcdefgh", False), ("monkey banana", False),
            ("author banana", False)]:
        assert _screen(value) is expected, value


def _view_row(**kw):
    row = {"agent_id": "fast", "account_ref": "acc-1",
           "provider": "example", "source": "official_api",
           "unit": "points", "remaining": None,
           "quota_limit": None, "remaining_ratio": 0.5,
           "reset_at": None,
           "observed_at": _now().isoformat()}
    row.update(kw)
    return row


def test_v261_read_path_non_text_and_invalid():
    # N4: non-str stored values (None = empty) degrade + redact
    # with the pinned note, never echo, never raise.
    now = _now()
    ttl = quota_sync._ttl()
    for name in ("agent_id", "account_ref", "provider",
                 "source", "unit"):
        for value in (12345, b"bytes-value", ["list-value"],
                      {"k": "dict-value"}, True):
            view = quota_sync._view(
                _view_row(**{name: value}), now, ttl)
            assert view["degraded"] is True, (name, value, view)
            assert view[name] == "[redacted]", (name, view)
            assert f"{name} not text" in view["error"], view
            assert "bytes-value" not in json.dumps(view)
            assert "list-value" not in json.dumps(view)
            assert "dict-value" not in json.dumps(view)
    # None: provider/unit empty is legal; account/agent/source
    # empty degrades with the invalid note.
    view = quota_sync._view(
        _view_row(provider=None, unit=None), now, ttl)
    assert view["degraded"] is False, view
    for name in ("agent_id", "account_ref", "source"):
        view = quota_sync._view(_view_row(**{name: None}), now, ttl)
        assert view["degraded"] is True, (name, view)
        assert view[name] == "[redacted]", view
        assert f"{name} invalid (redacted)" in view["error"], view
    # Over-long, source outside allowlist, whitespace-padded and
    # trailing-newline account_ref (read path never strips).
    for name, value in [("provider", "p" * 129),
                        ("unit", "u" * 129),
                        ("source", "reverse_engineered"),
                        ("account_ref", " acc-1"),
                        ("account_ref", "acc-1 "),
                        ("account_ref", "acc-1\n"),
                        ("account_ref", "")]:
        view = quota_sync._view(_view_row(**{name: value}), now, ttl)
        assert view["degraded"] is True, (name, value, view)
        assert view[name] == "[redacted]", view
        assert f"{name} invalid (redacted)" in view["error"], view
    view = quota_sync._view(
        _view_row(provider="token=banana"), now, ttl)
    assert view["provider"] == "[redacted]"
    assert "provider secret-shaped (redacted)" in view["error"]
    assert "banana" not in json.dumps(view)


def test_v261_pinned_reasons_and_bounds(client):
    def reason(row):
        out = quota_sync.sync("tenant-a", [row])
        assert out["synced"] == 0, out
        return out["rejected"][0]["reason"]

    assert reason("not-a-row") == "row must be an object"
    assert reason(_row("fast", 0.5, api_key="x")) == (
        "secret-shaped field refused: quota sync never "
        "carries credentials")
    deep = {}
    cur = deep
    for _ in range(40):
        cur["x"] = {}
        cur = cur["x"]
    assert reason(_row("fast", 0.5, meta=deep)) == \
        "row nesting too deep"
    assert reason(_row("fast", 0.5, **{"a" * 129: 1})) == \
        "row key too long"
    wide = _row("fast", 0.5)
    for i in range(520):
        wide[f"k{i}"] = i
    assert reason(wide) == "row has too many keys"
    assert reason(_row("fast", 0.5, pad="x" * 70000)) == \
        "row too large"
    cycle = _row("fast", 0.5)
    cycle["self"] = cycle
    assert reason(cycle) == "row not serializable"
    assert reason(_row("fast", 0.5, pad={"a", "b"})) == \
        "row not serializable"
    assert reason(_row("fast", 0.5, provider=123)) == \
        "provider must be a string"
    assert reason(_row("fast", 0.5, account_ref="a" * 129)) == \
        "account_ref too long"
    assert reason(_row("", 0.5)) == "missing agent_id/account_ref"
    assert reason(_row("fast", 0.5, account_ref="Bad Ref")) == \
        _FORMAT_REASON
    assert reason(_row("fast", 0.5,
                       account_ref="sk-" + "a" * 21)) == \
        _PREFIX_REASON
    r = reason(_row("fast", 0.5, provider="token=bananaXYZ"))
    assert r == ("secret-shaped value refused in provider: "
                 "quota sync never carries credentials")
    assert "bananaXYZ" not in r
    r = reason(_row("fast", 0.5, source="evil-source-xyz"))
    assert r == ("source not in allowlist; only "
                 "official/authorized quota interfaces may sync")
    assert "evil-source-xyz" not in r
    assert reason(_row("ghost", 0.5)) == \
        "agent_id is not an agent of this tenant"
    # Retained numeric/timestamp reasons, verbatim.
    assert reason(_row("fast", 1.5)) == \
        "remaining_ratio must be a number in [0, 1]"
    assert reason(_row("fast", None, remaining=-1, limit=5,
                       unit="points")) == \
        "remaining must be a finite number >= 0"
    assert reason(_row("fast", None, remaining=1, limit=0,
                       unit="points")) == \
        "limit must be a finite number > 0"
    assert reason(_row("fast", None, remaining=10, limit=5,
                       unit="points")) == "remaining exceeds limit"
    assert reason(_row("fast", 0.9, remaining=1, limit=10,
                       unit="points")) == \
        "remaining_ratio disagrees with remaining/limit"
    assert reason({"agent_id": "fast", "account_ref": "a",
                   "source": "official_api",
                   "observed_at": _now().isoformat()}) == (
        "need remaining_ratio, or remaining + limit; "
        "unknown quota is not guessed")
    assert reason(_row("fast", None, remaining=1, limit=10)) == \
        "unit required with remaining/limit amounts"
    assert reason(_row("fast", 0.5, observed_at="nope")) == \
        "observed_at must be an ISO timestamp"
    assert reason(_row(
        "fast", 0.5,
        observed_at=(_now() + timedelta(hours=1)).isoformat())) == \
        "observed_at is in the future"
    assert reason(_row("fast", 0.5, reset_at="nope")) == \
        "reset_at must be an ISO timestamp or null"
    # N6 boundaries pass exactly at the bound.
    out = quota_sync.sync("tenant-a", [
        _row("fast", 0.5, account_ref="acc-key128",
             **{"a" * 128: 1})])
    assert out["synced"] == 1, out
    base = _row("fast", 0.5, account_ref="acc-wide")
    for i in range(512 - len(base)):
        base[f"k{i}"] = i
    assert len(base) == 512
    out = quota_sync.sync("tenant-a", [base])
    assert out["synced"] == 1, out
    sized = _row("fast", 0.5, account_ref="acc-sized", pad="")
    pad = 65536 - len(json.dumps(
        sized, ensure_ascii=False).encode("utf-8"))
    sized["pad"] = "x" * pad
    assert len(json.dumps(
        sized, ensure_ascii=False).encode("utf-8")) == 65536
    out = quota_sync.sync("tenant-a", [sized])
    assert out["synced"] == 1, out
    sized["pad"] += "x"
    assert reason(sized) == "row too large"
    # Pipeline order: earliest layer wins on multi-fault rows.
    assert reason(_row("fast", 0.5, account_ref="Bad Ref",
                       api_key="x")).startswith(
        "secret-shaped field refused")
    assert reason(_row("", 0.5, account_ref="Bad Ref")) == \
        "missing agent_id/account_ref"
    assert reason(_row("fast", 0.5, account_ref="Bad Ref",
                       provider="token=banana")) == _FORMAT_REASON
    assert reason(_row("fast", 0.5, provider="token=banana",
                       source="evil")) .startswith(
        "secret-shaped value refused in provider")


def test_v261_deletion_regression():
    # Gate piece: word-shape family and attestation tables are
    # gone -- no identifiers in the module, no lzma data, no
    # regen script; retained set references none of them.
    here = os.path.dirname(__file__)
    app_dir = os.path.join(here, "..", "app")  # facade + quota_sync_* parts
    src = "".join(open(os.path.join(app_dir, n)).read() for n in sorted(os.listdir(app_dir)) if n.startswith("quota_sync") and n.endswith(".py"))
    for ident in ("_alpha_value_shaped", "_descriptive_parse",
                  "_basic_parse", "_compound_parts",
                  "_transform_hard", "_descriptive_ref_release",
                  "_symbol_segmented_shaped", "_symbol_context",
                  "_syllable_parse", "_quad_", "_cluster_",
                  "_attested_", "_common_word", "_span_",
                  "_stem_evidence", "_part_evidence",
                  "_keyboard_pattern", "_word_skeleton",
                  "_case_shape", "attested_dwyl",
                  "attested_common", "lzma"):
        assert ident not in src, ident
        assert not hasattr(quota_sync, ident.rstrip("_")), ident
    for rel in ("app/attested_dwyl.lzma",
                "app/attested_common.lzma",
                "scripts/regen_attested.py"):
        assert not os.path.exists(
            os.path.join(here, "..", rel)), rel
    # B-TEST-R35: the retained leet/guided/reassembly
    # tables exist and are load-bearing -- deleting or
    # altering any of them breaks a named verdict below.
    assert quota_sync._LEET_DETERMINISTIC == {
        "0": "o", "3": "e", "4": "a", "5": "s", "6": "b",
        "7": "t", "8": "b", "9": "g", "@": "a", "$": "s"}
    assert quota_sync._LEET_AMBIGUOUS == frozenset("1!|")
    assert quota_sync._LEET_GLYPHS == (
        frozenset(quota_sync._LEET_DETERMINISTIC)
        | quota_sync._LEET_AMBIGUOUS)
    for glyph in "013456789@!$|":
        assert quota_sync._LEET_GLYPH_RE.search(glyph), glyph
    assert "69".translate(
        quota_sync._LEET_AGGRESSIVE_I) == "bg"
    assert "69".translate(
        quota_sync._LEET_AGGRESSIVE_L) == "bg"
    assert quota_sync._GUIDED_RUN_MAX == 256
    index = quota_sync._guided_vocab_index()
    assert "signing" in index["s"]
    assert "bearer" in index["b"]
    assert quota_sync._guided_run("si9nin9") == "signing"
    assert quota_sync._guided_run("6earer") == "bearer"
    assert quota_sync._REASSEMBLY_CONCAT_MAX == 32
    # B-TEST-R37: the whole-variant bound is retired
    # (windowed judgment only) and the trailing-gap /
    # prefix-pruning helpers are load-bearing.
    assert not hasattr(
        quota_sync, "_REASSEMBLY_VARIANT_MAX")
    assert quota_sync._trailing_gap_glyphs(
        "cr-3d3n7!4! = x", 10, 15) == "!"
    assert quota_sync._trailing_gap_glyphs(
        "t-oken=!banana", 6, 8) == ""
    assert quota_sync._concat_prefix_possible("token")
    assert quota_sync._concat_prefix_possible("credentia")
    assert not quota_sync._concat_prefix_possible(
        "tokenizer")
    assert not quota_sync._concat_prefix_possible("auth0")
    assert quota_sync._tail_operator_value("t-oken=是", 6)
    assert not quota_sync._tail_operator_value(
        "t-oken是", 6)
    assert quota_sync._reassembled_subject("token") == (
        "token", False)
    assert quota_sync._reassembled_subject(
        "cr3d3nt141") == ("credential", False)
    assert quota_sync._reassembled_subject(
        "tokenizer") is None
    # B-TEST-R36: separator gap membership is category-
    # decided; the boundary exclusion set is closed and
    # load-bearing (deleting it crosses value boundaries,
    # deleting the category rule reopens Unicode splits).
    assert quota_sync._VALUE_BOUNDARY_GAP_CHARS == \
        frozenset("=:<>\"'")
    assert quota_sync._GAP_BOUNDARY_CATEGORIES == \
        frozenset(("Ps", "Pe", "Pi", "Pf"))
    for sep in "–·•∕‿;,%^&`€©":
        assert quota_sync._is_separator_gap_char(sep), sep
    for ch in "=:<>\"'()[]{}«»aZ09":
        assert not quota_sync._is_separator_gap_char(ch), ch
    assert quota_sync._reassembled_subject("t!oken") == (
        "token", False)
    assert quota_sync._reassembled_subject(
        "cr3d3nt!41") == ("credential", False)


def test_v261_independent_holdout_generative():
    # Gate piece: hold-out seed disjoint from the matrices;
    # expectations derived from the format grammar / N2-N3
    # layers directly, zero misjudgments.
    rnd = random.Random(303261)
    letters = string.ascii_lowercase
    misjudged = []
    for _ in range(300):
        segs = ["".join(rnd.choice(letters + string.digits)
                        for _ in range(rnd.randint(1, 8)))
                for _ in range(rnd.randint(1, 3))]
        ref = "-".join(segs)[:32].rstrip("-")
        if not ref or ref.startswith(("sk-", "rk-")):
            continue
        if not quota_sync._account_ref_format_ok(ref):
            misjudged.append(("slug", ref))
        for bad in (ref.upper(), ref.replace("-", "_", 1),
                    ref + "-"):
            if bad != ref and \
                    quota_sync._account_ref_format_ok(bad):
                misjudged.append(("bad-ref", bad))
    for _ in range(200):
        word = "".join(rnd.choice(letters)
                       for _ in range(rnd.randint(3, 10)))
        if word in ("value", "code", "string", "text"):
            continue
        if _screen(f"token {word}"):
            misjudged.append(("adjacency", word))
        if not _screen(f"token={word}"):
            misjudged.append(("explicit", word))
        if _screen(f"token-{word}"):
            misjudged.append(("segment", word))
        digits = "".join(rnd.choice(string.digits)
                         for _ in range(rnd.randint(1, 8)))
        if not _screen(f"token-{word}{digits}"):
            misjudged.append(("segment-digit", word + digits))
    assert misjudged == [], misjudged[:10]


