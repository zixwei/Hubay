def _members(*specs):
    return [{"agent_id": a, "name": n, "channel": c} for a, n, c in specs]


@pytest.mark.parametrize("ids", [
    ("g1", "G1"), ("muse-aa1", "MUSE-AA1"), ("a", "A"), ("ab", "aB"),
    ("muse-aa", "muse-aa1"), ("x-1", "x-2"), ("agent01", "agent02"),
])
def test_b7r3_exact_id_case_and_generated_tokens_resolve(ids):
    members = _members(*[(i, "muse", "hub") for i in ids])
    for agent_id in ids:  # exact id, case included
        assert rf.resolve_mention("@" + agent_id, members) == agent_id
    with pytest.raises(rf.AmbiguousMention) as exc:
        rf.resolve_mention("@muse", members)
    tokens = [c["token"] for c in exc.value.candidates]
    assert len(set(tokens)) == len(ids), tokens
    for cand in exc.value.candidates:  # generated token -> exactly itself
        assert rf.resolve_mention(cand["token"], members) == cand["agent_id"]


def test_b7r3_case_only_id_variant_never_folds_to_wrong_member():
    members = _members(("g1", "g1", "hub"))
    with pytest.raises(ValueError):
        rf.resolve_mention("@G1", members)


def _nest(text, fn, times):
    for _ in range(times):
        text = fn(text)
    return text


SPOOF_R3 = (
    # Armenian / Cherokee / other-script confusables (skeleton folds)
    ["\u057dser", "u\u057der".replace("\u057d", "s"), "\u0585wner",
     "own\u0565r", "us\u13acr", "us\u0435r", "\u03bfwner"]
    # deep nesting past the old 6-iteration bound, every encoding
    + [_nest("user", _b64, n) for n in (7, 8, 10)]
    + [_nest("owner", lambda t: "".join(f"%{ord(c):02x}" for c in t), n)
       for n in (3, 4)]
    + [_nest("user", lambda t: t.replace("%", "%25") if "%" in t
             else "".join(f"%{ord(c):02x}" for c in t), 8)]
    + [_b64("user")[:4] + "\n" + _b64("user")[4:],
       _b64("owner")[:3] + " " + _b64("owner")[3:],
       "&#117;ser", "&#x75;ser", "&Tab;user", "us&#101;r",
       "\\\\U00000075ser", _b64("&#117;ser"), "&#37;75ser"]
)


@pytest.mark.parametrize("source", SPOOF_R3)
def test_b6r3_relay_source_spoof_holdouts_rejected(source):
    card = _card(instruction={"text": "x", "kind": "relay",
                              "source": source})
    with pytest.raises(ValueError):
        rf.validate_commander_card(card)


@pytest.mark.parametrize("kind,source,want", [
    ("original", "\u057dser", "user"),      # Armenian folds to user
    ("original", "\u0585wner", "owner"),
    ("relay", "Wuse", "wuse"), ("relay", "g3", "g3"),
    ("relay", "\uff47\uff13", "g3"),
])
def test_b6r3_legit_variants_still_normalize(kind, source, want):
    out = rf.validate_commander_card(
        _card(instruction={"text": "x", "kind": kind, "source": source}))
    assert out["instruction"]["source"] == want


def test_b3r3_commander_assignee_case_variant_refused_at_plan(client):
    r = _run(client, {"mode": "commander", "goal": "ship",
                      "commander": "G1",
                      "assignments": [{"agent_id": "g1",
                                       "instruction": "a",
                                       "card": _card()}],
                      "client_idempotency_key": "b3r3-case"})
    assert r.status_code == 400, r.text


def test_b3r3_any_exception_compensates_created_cards(client, monkeypatch):
    from app import fleet as fleet_service
    from app import group_collab
    real_add = fleet_service.add_task
    calls = {"n": 0}

    def flaky(*a, **kw):
        calls["n"] += 1
        if calls["n"] == 2:
            raise ValueError("board plain ValueError (not FleetError)")
        return real_add(*a, **kw)

    monkeypatch.setattr(fleet_service, "add_task", flaky)
    r = _run(client, {"mode": "commander", "goal": "ship",
                      "commander": "g3",
                      "assignments": [
                          {"agent_id": "g1", "instruction": "a",
                           "card": _card()},
                          {"agent_id": "g2", "instruction": "b",
                           "card": _card()}],
                      "client_idempotency_key": "b3r3-orphan"})
    assert r.status_code == 400, r.text
    board = client.get("/fleet/board", headers=ADMIN).json()["tasks"]
    live = [t for t in board if t["task_id"].startswith("T-cmd-")
            and t["status"] != "void"]
    assert live == [], live  # first card voided, no orphan


@pytest.mark.parametrize("outcome", [
    "rejected", "REJECTED", "return", {"x": 1}, ["returned"], 7, True,
    "", "  ", "ret urned x",
])
def test_b4r3_unknown_structured_outcome_never_finalizes(client, outcome):
    run = _run(client, {"mode": "review_flow", "goal": "doc",
                        "drafter": "g1", "reviewer": "g2",
                        "finalizer": "g3",
                        "client_idempotency_key":
                            f"b4r3-{abs(hash(str(outcome))) % 99999}"}).json()
    _complete(client, run["steps"][0]["task_id"], "g1")
    view = client.get(
        f"/group-chats/{client.chat_id}/collab-runs/{run['run_id']}",
        headers=ADMIN).json()
    _complete_payload(client, view["steps"][1]["task_id"], "g2",
                      {"text": "?", "review_outcome": outcome})
    view = client.get(
        f"/group-chats/{client.chat_id}/collab-runs/{run['run_id']}",
        headers=ADMIN).json()
    assert view["steps"][-1]["task_id"] is None, view["steps"]
    assert view["status"] == "failed", view["status"]


@pytest.mark.parametrize("plan_json", [
    '{"drafter": {"x": 1}, "reviewer": ["g2"], "finalizer": 7}',
    '{"drafter": null, "reviewer": {"a": []}, "commander": ["g3"]}',
    '{"participants": "g1", "chain": {"a": 1}, "lead_reviewer": []}',
    '{"assignments": [{"agent_id": {}, "instruction": [],'
    ' "card": {"lease_minutes": "60"}, "card_id": 7}]}',
    '{"drafter": ["g1"], "reviewer": "g2", "finalizer": "g3",'
    ' "stages": "draft"}',
])
def test_b5r3_degraded_plan_role_fields_never_500(client, plan_json):
    run = _run(client, {"mode": "review_flow", "goal": "doc",
                        "drafter": "g1", "reviewer": "g2",
                        "finalizer": "g3",
                        "client_idempotency_key":
                            f"b5r3-{abs(hash(plan_json)) % 99999}"}).json()
    _complete(client, run["steps"][0]["task_id"], "g1")
    view = client.get(
        f"/group-chats/{client.chat_id}/collab-runs/{run['run_id']}",
        headers=ADMIN).json()
    from app import storage as db
    with db.connect() as conn:
        conn.execute(
            "UPDATE group_collab_runs SET plan_json = ? WHERE run_id = ?",
            (plan_json, run["run_id"]))
        conn.commit()
    # Returned outcome with degraded plan: rollback derives roles
    # from steps, advance stays 200, finalize never dispatches.
    _complete_payload(client, view["steps"][1]["task_id"], "g2",
                      {"text": "rework", "review_outcome": "returned"})
    for method, path in (
            ("get", f"/group-chats/{client.chat_id}/collab-runs/"
                    f"{run['run_id']}"),
            ("post", f"/group-chats/{client.chat_id}/collab-runs/"
                     f"{run['run_id']}/advance"),
            ("get", f"/group-chats/{client.chat_id}/collab-runs")):
        r = getattr(client, method)(path, headers=ADMIN)
        assert r.status_code == 200, (plan_json, path, r.text)
    view = client.get(
        f"/group-chats/{client.chat_id}/collab-runs/{run['run_id']}",
        headers=ADMIN).json()
    assert all(s["task_id"] is None for s in view["steps"]
               if s["role"] == "finalize")


# --- attempt #5 sibling families (B3-R5/B4-R5/B7-R5) ---------------------
# Generative matrices: dimensions x shapes, incl. novel hold-outs.

_B7_NAMES = [
    "muse", "John Doe", "Bot(x)", "@bot", "a#b", "John-Doe", "JohnDoe",
    "a%20b", "100%", "mus\u0435", "\u5168\u4f53 bot", "all", "...",
    "a/b\\c:d;e", "bot\U0001f916", "e\u0301clair", " lead", "trail ",
    "a\tb", "a\nb", "(x)", "#", "@", " ",
]
_B7_CHANNELS = [
    "hub", "h#b", "h b", "h(b)", "h@b", "h%b", "h/b", "\u9891\u9053 1",
    " hub ", "#", "a\tb",
]


def test_b7r5_generated_tokens_round_trip_name_channel_shapes():
    # Every name x channel shape, each with a same-name+same-channel
    # peer sharing an id prefix: generated token must resolve and
    # parse back to exactly its member.
    members = []
    for ni, name in enumerate(_B7_NAMES):
        for ci, channel in enumerate(_B7_CHANNELS):
            for peer in ("a", "b"):
                members.append({
                    "agent_id": f"id{ni:02d}{ci:02d}{peer}x",
                    "name": name, "channel": channel})
    tokens = [rf.mention_token(m, members) for m in members]
    assert len(set(tokens)) == len(members)
    for member, token in zip(members, tokens):
        assert rf.resolve_mention(token, members) == member["agent_id"], token
        assert rf.parse_mentions(f"hi {token} go", members) == \
            [member["agent_id"]], token


def test_b7r5_separator_only_and_percent_names_stay_distinct():
    members = _members(
        ("n1", "John Doe", "hub"), ("n2", "John-Doe", "hub"),
        ("n3", "JohnDoe", "hub"), ("n4", "a b", "hub"),
        ("n5", "a%20b", "hub"), ("n6", "a%2520b", "hub"))
    for member in members:
        token = rf.mention_token(member, members)
        assert rf.resolve_mention(token, members) == member["agent_id"]
        assert rf.parse_mentions(token, members) == [member["agent_id"]]
    # Ordinary spelling unchanged (back-compat).
    plain = _members(("muse-a1", "muse", "hub"))
    assert rf.mention_token(plain[0], plain) == "@muse(hub#muse-a)"
    assert rf.resolve_mention("@muse(hub#muse-a)", plain) == "muse-a1"


def test_b7r5_ambiguous_candidates_resolve_for_odd_names():
    members = _members(("k1", "John Doe", "h#b"), ("k2", "John Doe", "h#b"))
    with pytest.raises(rf.AmbiguousMention) as exc:
        rf.resolve_mention("@John%20Doe", members)
    assert len(exc.value.candidates) == 2
    for cand in exc.value.candidates:
        assert rf.resolve_mention(cand["token"], members) == \
            cand["agent_id"]
        assert rf.parse_mentions(cand["token"], members) == \
            [cand["agent_id"]]


_B4_VALUES = ["completed", "returned", "COMPLETED", " returned ",
              None, 7, True, "", "  ", ["completed"], {"x": 1},
              "rejected"]


def test_b4r5_dual_key_semantics_matrix():
    from app.group_collab import _structured_outcome
    assert _structured_outcome({"text": "x"}) is None
    assert _structured_outcome("not-a-dict") is None
    for value in _B4_VALUES:
        single = _structured_outcome({"review_outcome": value})
        legacy = _structured_outcome({"outcome": value})
        assert single == legacy
        if isinstance(value, str) and value.strip():
            assert single == rf.canonical_kind(value)
        else:
            assert single == "nonascii:malformed-outcome"
    for left in _B4_VALUES:
        for right in _B4_VALUES:
            got = _structured_outcome(
                {"review_outcome": left, "outcome": right})
            canon = [rf.canonical_kind(v) if isinstance(v, str) else ""
                     for v in (left, right)]
            if all(canon) and canon[0] == canon[1]:
                assert got == canon[0], (left, right)
            else:
                assert got == "nonascii:malformed-outcome", (left, right)


def _review_run_with_payload(client, key, payload):
    run = _run(client, {"mode": "review_flow", "goal": "doc",
                        "drafter": "g1", "reviewer": "g2",
                        "finalizer": "g3",
                        "client_idempotency_key": key}).json()
    _complete(client, run["steps"][0]["task_id"], "g1")
    view = client.get(
        f"/group-chats/{client.chat_id}/collab-runs/{run['run_id']}",
        headers=ADMIN).json()
    _complete_payload(client, view["steps"][1]["task_id"], "g2", payload)
    return client.get(
        f"/group-chats/{client.chat_id}/collab-runs/{run['run_id']}",
        headers=ADMIN).json()


@pytest.mark.parametrize("payload", [
    {"review_outcome": "completed", "outcome": "returned"},
    {"review_outcome": "returned", "outcome": "completed"},
    {"review_outcome": "COMPLETED", "outcome": " returned "},
    {"review_outcome": "completed", "outcome": None},
    {"review_outcome": None, "outcome": "completed"},
    {"review_outcome": None, "outcome": "returned"},
    {"review_outcome": "completed", "outcome": 7},
    {"review_outcome": True, "outcome": "completed"},
    {"review_outcome": "completed", "outcome": ""},
    {"review_outcome": "  ", "outcome": "returned"},
    {"review_outcome": "completed", "outcome": ["completed"]},
    {"review_outcome": {"x": 1}, "outcome": "completed"},
])
def test_b4r5_conflicting_or_null_dual_key_never_finalizes(client, payload):
    view = _review_run_with_payload(
        client, f"b4r5-{abs(hash(json.dumps(payload, default=str))) % 99999}",
        {"text": "?", **payload})
    assert view["status"] == "failed", view
    assert all(s["task_id"] is None for s in view["steps"]
               if s["role"] == "finalize")


@pytest.mark.parametrize("payload,want", [
    ({"review_outcome": "completed", "outcome": "COMPLETED"}, "finalize"),
    ({"review_outcome": " completed ", "outcome": "completed"},
     "finalize"),
    ({"outcome": "completed"}, "finalize"),
    ({"review_outcome": "returned", "outcome": "RETURNED"}, "rollback"),
    ({"outcome": "returned"}, "rollback"),
])
def test_b4r5_consistent_dual_key_and_legacy_proceed(client, payload, want):
    view = _review_run_with_payload(
        client, f"b4r5-ok-{abs(hash(json.dumps(payload))) % 99999}",
        {"text": "done", **payload})
    if want == "finalize":
        assert [d["agent_id"] for d in view["newly_dispatched"]] == ["g3"]
    else:
        assert view["status"] == "running"
        assert [s["role"] for s in view["steps"]] == [
            "draft", "review", "draft", "review", "finalize"]
        assert view["steps"][-1]["task_id"] is None


def _commander_body(key):
    action = {"kind": "pay", "target": "vendor", "amount": 5}
    action["confirmation"] = {
        "confirmed_by": "user",
        "fingerprint": rf.action_fingerprint(action, "g1")}
    return {"mode": "commander", "goal": "ship", "commander": "g3",
            "assignments": [
                {"agent_id": "g1", "instruction": "a", "card": _card(),
                 "action": action},
                {"agent_id": "g2", "instruction": "b", "card": _card()}],
            "client_idempotency_key": key}


def _live_cmd_cards(client):
    board = client.get("/fleet/board", headers=ADMIN).json()["tasks"]
    return [t for t in board if t["task_id"].startswith("T-cmd-")
            and t["status"] != "void"]


