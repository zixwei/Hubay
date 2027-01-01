@pytest.mark.parametrize("fault", [
    "stopped", "cap", "check_raise", "envelope_raise",
])
def test_b3r5_post_landing_failure_voids_and_retry_reuses(client, fault,
                                                            monkeypatch):
    body = _commander_body(f"b3r5-{fault}")
    restore = []
    if fault == "stopped":
        r = client.post(f"/group-chats/{client.chat_id}/relay-policy",
                        json={"stopped": True}, headers=ADMIN)
        assert r.status_code == 200, r.text
    elif fault == "cap":
        r = client.post(f"/group-chats/{client.chat_id}/relay-policy",
                        json={"max_rounds": 1, "stopped": False},
                        headers=ADMIN)
        assert r.status_code == 200, r.text
    elif fault == "check_raise":
        from app import room_ops
        restore.append((room_ops, "check_run_allowed",
                        room_ops.check_run_allowed))
        monkeypatch.setattr(
            room_ops, "check_run_allowed",
            lambda *a, **kw: (_ for _ in ()).throw(
                ValueError("injected post-landing failure")))
    else:
        from app import group_collab
        restore.append((group_collab.db, "insert_hub_event",
                        group_collab.db.insert_hub_event))
        monkeypatch.setattr(
            group_collab.db, "insert_hub_event",
            lambda *a, **kw: (_ for _ in ()).throw(
                ValueError("injected envelope failure")))
    r = _run(client, body)
    assert r.status_code in (400, 409), r.text  # stopped/cap = 409
    assert _live_cmd_cards(client) == []  # no orphans
    # Clear the fault: same key + same confirmation must retry clean
    # (confirmation released, void cards not reused).
    for obj, attr, original in restore:
        monkeypatch.setattr(obj, attr, original)
    if fault in ("stopped", "cap"):
        r = client.post(f"/group-chats/{client.chat_id}/relay-policy",
                        json={"max_rounds": None, "stopped": False},
                        headers=ADMIN)
        assert r.status_code == 200, r.text
    r = _run(client, body)
    assert r.status_code == 200, r.text
    live = _live_cmd_cards(client)
    assert len(live) == 2, live
    step_cards = {s["card_id"] for s in r.json()["steps"] if s.get("card_id")}
    assert step_cards == {t["task_id"] for t in live}


def test_b3r5_void_failure_surfaces_in_error(client, monkeypatch):
    from app import fleet as fleet_service
    from app import room_ops
    monkeypatch.setattr(
        room_ops, "check_run_allowed",
        lambda *a, **kw: (_ for _ in ()).throw(
            ValueError("injected post-landing failure")))
    monkeypatch.setattr(
        fleet_service, "transition",
        lambda *a, **kw: (_ for _ in ()).throw(
            RuntimeError("board void unavailable")))
    r = _run(client, _commander_body("b3r5-voidfail"))
    assert r.status_code == 400, r.text
    assert "unvoided orphan cards" in r.text


def test_b4r5_outcome_key_spelling_variants_same_field():
    from app.group_collab import _structured_outcome
    for key in ("Review_Outcome", " review_outcome ", "review-outcome",
                "review outcome", "OUTCOME", " outcome "):
        assert _structured_outcome({key: "returned"}) == "returned"
        # A variant-spelled conflicting key still fails closed.
        assert _structured_outcome(
            {"review_outcome": "completed", key: "returned"}) == \
            "nonascii:malformed-outcome"
    assert _structured_outcome({"review": {"outcome": "returned"}}) is None
    assert _structured_outcome({"outcomes": "returned"}) is None


# --- attempt #7 member-shape dimension (B7-R7/B-TEST-R7) ------------------
# Generated: invalid entry shapes x invalid container shapes x the
# three public entries. Every malformed shape must fail closed with
# the ValueError family -- never KeyError/TypeError/AttributeError --
# and mixed valid+invalid lists must keep resolving the valid member.

_B7R7_VALID = {"agent_id": "g1", "name": "muse", "channel": "hub"}
_B7R7_PEER = {"agent_id": "g2", "name": "muse", "channel": "hub"}


class _B7R7EvilDict(dict):
    def get(self, *args, **kwargs):
        raise RuntimeError("evil accessor")


_B7R7_BAD_ENTRIES = [
    "str", None, 123, 4.5, True, b"g1", ["g1"], ("g1",),
    {"name": "x"}, {"channel": "hub"}, {},
    {"agent_id": None}, {"agent_id": ""}, {"agent_id": 123},
    {"agent_id": True}, {"agent_id": ["g1"]},
    {"agent_id": {"id": "g1"}}, {"agent_id": b"g1"},
    _B7R7EvilDict(agent_id="g1", name="muse"),
]
_B7R7_BAD_CONTAINERS = [
    None, "x", 123, 4.5, True, b"x", bytearray(b"x"),
    {"agent_id": "g1", "name": "muse"}, object(),
]


def test_b7r7_named_variant_list_fails_closed():
    # The reviewer's exact list (7866365889).
    for members in ([{"name": "x"}], ["str"], [None], None, "x", 123):
        with pytest.raises(ValueError):
            rf.resolve_mention("@g1", members)
    with pytest.raises(ValueError):
        rf.mention_token("str", [])
    with pytest.raises(ValueError):
        rf.parse_mentions("hi @g1", 123)


def test_b7r7_invalid_entry_shapes_all_entries():
    for bad in _B7R7_BAD_ENTRIES:
        # Sole entry: target present only as an invalid shape.
        with pytest.raises(ValueError):
            rf.resolve_mention("@g1", [bad])
        with pytest.raises(ValueError):
            rf.parse_mentions("hi @g1", [bad])
        # As the member itself.
        with pytest.raises(ValueError):
            rf.mention_token(bad, [])
        with pytest.raises(ValueError):
            rf.mention_token(bad, [_B7R7_VALID])
        # As a peer: dropped, valid member still tokenizes/resolves.
        token = rf.mention_token(_B7R7_VALID, [bad, _B7R7_VALID])
        assert rf.resolve_mention(token, [bad, _B7R7_VALID]) == "g1"


def test_b7r7_invalid_container_shapes_all_entries():
    for bad in _B7R7_BAD_CONTAINERS:
        with pytest.raises(ValueError):
            rf.resolve_mention("@g1", bad)
        with pytest.raises(ValueError):
            rf.parse_mentions("hi @g1", bad)
        if bad is not None:  # mention_token members=None is the default
            with pytest.raises(ValueError):
                rf.mention_token(_B7R7_VALID, bad)
    # mention_token's members=None default stays valid.
    assert rf.mention_token(_B7R7_VALID) == "@muse(hub#g1)"
    assert rf.mention_token(_B7R7_VALID, []) == "@muse(hub#g1)"


def test_b7r7_mixed_valid_invalid_lists_still_resolve():
    for bad in _B7R7_BAD_ENTRIES:
        for members in ([bad, _B7R7_VALID], [_B7R7_VALID, bad],
                        [bad, _B7R7_VALID, bad]):
            assert rf.resolve_mention("@g1", members) == "g1"
            assert rf.parse_mentions("hi @g1", members) == ["g1"]
            token = rf.mention_token(_B7R7_VALID, members)
            assert rf.resolve_mention(token, members) == "g1"
    # Ambiguity clarification survives invalid entries mixed in.
    members = ["str", _B7R7_VALID, None, _B7R7_PEER, {"name": "x"}]
    with pytest.raises(rf.AmbiguousMention) as exc:
        rf.resolve_mention("@muse", members)
    assert {c["agent_id"] for c in exc.value.candidates} == {"g1", "g2"}
    for cand in exc.value.candidates:
        assert rf.resolve_mention(cand["token"], members) == \
            cand["agent_id"]


def test_b7r7_iterable_container_shapes_resolve():
    members = [_B7R7_VALID, _B7R7_PEER]
    for container in (tuple(members), iter(members),
                      (m for m in members)):
        assert rf.resolve_mention("@g1", container) == "g1"
    assert rf.parse_mentions("hi @g2", tuple(members)) == ["g2"]
    token = rf.mention_token(_B7R7_VALID, iter(members))
    assert rf.resolve_mention(token, members) == "g1"


# --- attempt #8 hostile-method / raising-repr dimension -----------------
# B7-R8: a str subclass whose __str__ returns self must not survive
# the snapshot in ANY of agent_id/name/channel; B8-R8: the malformed-
# member error must not repr the caller's object. Generated: hostile
# field x three public entries, asserting resolve-or-ValueError,
# never a non-ValueError leak.


class _B7R8EvilStr(str):
    """__str__ returns self; eq/casefold/startswith all raise."""

    def __str__(self):
        return self

    def __eq__(self, other):
        raise RuntimeError("evil eq")

    def casefold(self):
        raise RuntimeError("evil casefold")

    def startswith(self, *args, **kwargs):
        raise RuntimeError("evil startswith")


class _B7R8BoolStr(str):
    """Sibling: truthiness itself is hostile."""

    def __str__(self):
        return self

    def __bool__(self):
        raise RuntimeError("evil bool")

    def __len__(self):
        raise RuntimeError("evil len")


def _b7r8_member(field, value):
    member = dict(_B7R7_VALID)
    member[field] = value
    return member


def test_b7r8_evil_str_each_field_all_entries():
    # Reviewer's probe family (7866758601): EvilStr in each field.
    for field, plain in (("agent_id", "g1"), ("name", "muse"),
                         ("channel", "hub")):
        member = _b7r8_member(field, _B7R8EvilStr(plain))
        members = [member]
        resolved = rf.resolve_mention("@g1", members)
        assert resolved == "g1" and type(resolved) is str
        assert rf.resolve_mention("@muse", members) == "g1"
        assert rf.parse_mentions("hi @g1", members) == ["g1"]
        token = rf.mention_token(member, members)
        assert token == "@muse(hub#g1)"
        assert rf.resolve_mention(token, members) == "g1"
        assert rf.parse_mentions(f"hi {token}", members) == ["g1"]


def test_b7r8_evil_str_peer_and_ambiguity():
    # Evil peer fields must not break ambiguity clarification.
    for field, plain in (("agent_id", "g2"), ("name", "muse"),
                         ("channel", "hub")):
        peer = dict(_B7R7_PEER)
        peer[field] = _B7R8EvilStr(plain)
        members = [_B7R7_VALID, peer]
        with pytest.raises(rf.AmbiguousMention) as exc:
            rf.resolve_mention("@muse", members)
        assert {c["agent_id"] for c in exc.value.candidates} == \
            {"g1", "g2"}
        for cand in exc.value.candidates:
            assert rf.resolve_mention(cand["token"], members) == \
                cand["agent_id"]
        token = rf.mention_token(peer, members)
        assert rf.resolve_mention(token, members) == "g2"


def test_b7r8_hostile_bool_len_and_empty_variants():
    for field, plain in (("agent_id", "g1"), ("name", "muse"),
                         ("channel", "hub")):
        member = _b7r8_member(field, _B7R8BoolStr(plain))
        assert rf.resolve_mention("@g1", [member]) == "g1"
        assert rf.parse_mentions("hi @g1", [member]) == ["g1"]
        assert rf.mention_token(member, [member]) == "@muse(hub#g1)"
    # Empty evil name/channel fall back; empty evil id is unusable.
    member = _b7r8_member("name", _B7R8EvilStr(""))
    assert rf.mention_token(member, []) == "@g1(hub#g1)"
    member = _b7r8_member("channel", _B7R8EvilStr(""))
    assert rf.mention_token(member, []) == "@muse(hub#g1)"
    member = _b7r8_member("agent_id", _B7R8EvilStr(""))
    with pytest.raises(ValueError):
        rf.resolve_mention("@g1", [member])
    with pytest.raises(ValueError):
        rf.parse_mentions("hi @g1", [member])
    with pytest.raises(ValueError):
        rf.mention_token(member, [])


def test_b7r8_coerced_name_returning_evil_str():
    # Sibling: non-str name whose __str__ returns a hostile subclass
    # instance -- the coercion result is exactified too.
    class _NameObj:
        def __str__(self):
            return _B7R8EvilStr("muse")

    member = _b7r8_member("name", _NameObj())
    assert rf.resolve_mention("@muse", [member]) == "g1"
    assert rf.mention_token(member, [member]) == "@muse(hub#g1)"


class _B8R8ReprDict(dict):
    def __repr__(self):
        raise RuntimeError("evil repr")


class _B8R8KeyReprDict(dict):
    def __repr__(self):
        raise KeyError("evil repr")


class _B8R8ReprObj:
    def __repr__(self):
        raise RuntimeError("evil repr")


def test_b8r8_raising_repr_member_fails_closed():
    # Reviewer's list (7866758601): dict subclass repr raising
    # RuntimeError / KeyError, non-dict object repr raising.
    bad_members = [
        _B8R8ReprDict(), _B8R8ReprDict(agent_id=123),
        _B8R8KeyReprDict(), _B8R8KeyReprDict(name="x"),
        _B8R8ReprObj(),
    ]
    for bad in bad_members:
        with pytest.raises(ValueError) as exc:
            rf.mention_token(bad, [])
        assert type(bad).__name__ in str(exc.value)
        with pytest.raises(ValueError):
            rf.mention_token(bad, [_B7R7_VALID])
        # As a peer entry it is dropped; the valid member resolves
        # and its token generates without touching the repr.
        members = [bad, _B7R7_VALID]
        assert rf.resolve_mention("@g1", members) == "g1"
        assert rf.parse_mentions("hi @g1", members) == ["g1"]
        assert rf.mention_token(_B7R7_VALID, members) == \
            "@muse(hub#g1)"


# --- attempt #9 metaclass / __class__ dimension (B8-R9/B-TEST-R9) -------
# The normalization/error path must not touch caller-controlled class
# attributes unguarded: a metaclass __name__ that raises, returns a
# hostile-__format__ str subclass, or returns a hostile-__format__
# plain object, and a members container whose __class__ raises, all
# leaked non-ValueError errors. Generated: hostile shape x three
# public entries (resolve_mention / mention_token / parse_mentions),
# asserting ValueError-or-resolve, never a non-ValueError leak.


class _B8R9MetaRaise(type):
    @property
    def __name__(cls):
        raise RuntimeError("metaname boom")


