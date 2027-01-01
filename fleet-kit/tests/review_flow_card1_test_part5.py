class _B8R9MetaObj(metaclass=_B8R9MetaRaise):
    pass


class _B8R9MetaDict(dict, metaclass=_B8R9MetaRaise):
    pass


class _B8R9FmtStr(str):
    def __format__(self, spec=""):
        raise RuntimeError("format boom")


class _B8R9MetaFmtStr(type):
    @property
    def __name__(cls):
        return _B8R9FmtStr("FmtObj")


class _B8R9FmtObj(metaclass=_B8R9MetaFmtStr):
    pass


class _B8R9FmtPlain:
    def __format__(self, spec=""):
        raise KeyError("fmt key boom")


class _B8R9MetaFmtPlain(type):
    @property
    def __name__(cls):
        return _B8R9FmtPlain()


class _B8R9Obj2(metaclass=_B8R9MetaFmtPlain):
    pass


class _B8R9RaiseClass:
    @property
    def __class__(self):
        raise RuntimeError("class boom")


def _b8r9_hostile_shapes():
    # Reviewer's named family (7867163581) plus generated siblings:
    # __name__ returning non-str shapes, __class__ returning a
    # non-type, and a combined raising-__name__ + raising-__class__.
    shapes = [
        _B8R9MetaObj(), _B8R9MetaDict(name="x"), _B8R9MetaDict(),
        _B8R9FmtObj(), _B8R9Obj2(), _B8R9RaiseClass(),
    ]
    for returned in (123, None, b"X", ["X"]):
        meta = type("MetaRet", (type,), {
            "__name__": property(
                lambda cls, r=returned: r)})
        shapes.append(meta("RetObj", (), {})())

    class _ClassInt:
        @property
        def __class__(self):
            return 123

    class _Combined(metaclass=_B8R9MetaRaise):
        @property
        def __class__(self):
            raise RuntimeError("class boom")

    shapes += [_ClassInt(), _Combined()]
    return shapes


def test_b8r9_hostile_class_attrs_all_entries():
    for bad in _b8r9_hostile_shapes():
        # As the member argument: malformed, ValueError only.
        with pytest.raises(ValueError):
            rf.mention_token(bad, [])
        with pytest.raises(ValueError):
            rf.mention_token(bad, [_B7R7_VALID])
        # As the members container: malformed, ValueError only.
        with pytest.raises(ValueError):
            rf.resolve_mention("@muse", bad)
        with pytest.raises(ValueError):
            rf.parse_mentions("hi @muse", bad)
        with pytest.raises(ValueError):
            rf.mention_token(_B7R7_VALID, bad)
        # As a peer entry it is dropped; the valid member resolves
        # and its token generates without touching the hostile attrs.
        members = [bad, _B7R7_VALID]
        assert rf.resolve_mention("@g1", members) == "g1"
        assert rf.parse_mentions("hi @g1", members) == ["g1"]
        assert rf.mention_token(_B7R7_VALID, members) == \
            "@muse(hub#g1)"


def test_b8r9_legitimate_labels_unchanged():
    # Positive controls: well-formed shapes keep real type labels
    # and behavior -- no over-failing from the safe-label helper.
    with pytest.raises(ValueError, match="got NoneType"):
        rf.resolve_mention("@muse", None)
    with pytest.raises(ValueError, match="got dict"):
        rf.resolve_mention("@muse", {})
    with pytest.raises(ValueError, match="got str"):
        rf.resolve_mention("@muse", "muse")
    with pytest.raises(ValueError, match="got int"):
        rf.resolve_mention("@muse", 42)
    with pytest.raises(ValueError, match="malformed member, got int"):
        rf.mention_token(42, [])
    assert rf.mention_token(_B7R7_VALID, [_B7R7_VALID]) == \
        "@muse(hub#g1)"
    assert rf.resolve_mention("@muse", [_B7R7_VALID]) == "g1"
    assert rf.parse_mentions("hi @muse", [_B7R7_VALID]) == ["g1"]
    # Raising-__class__ text argument: same fail-closed shape as
    # non-str text, no leak.
    assert rf.parse_mentions(_B8R9RaiseClass(), [_B7R7_VALID]) == []


# --- B8-R10 / B-TEST-R10: parse_mentions text dimension ----------
# The text guard exactifies once at the parse_mentions entry: a
# __class__-spoofing non-str, and str subclasses with hostile
# __bool__/__len__, must fail closed ([] or resolve) and never leak
# a non-ValueError from truthiness/regex over the caller's object.

class _B8R10SpoofStr:
    @property
    def __class__(self):
        return str


class _B8R10BoolStr(str):
    def __bool__(self):
        raise RuntimeError("text bool boom")


class _B8R10LenStr(str):
    def __len__(self):
        raise RuntimeError("text len boom")


class _B8R10SpoofBool:
    @property
    def __class__(self):
        return str

    def __bool__(self):
        raise RuntimeError("spoof bool boom")


def test_b8r10_text_guard_named_shapes():
    # Reviewer's named family (7867519110), exact outcomes: spoofs
    # are not text -> []; real subclasses snapshot and resolve.
    assert rf.parse_mentions(_B8R10SpoofStr(), [_B7R7_VALID]) == []
    assert rf.parse_mentions(
        _B8R10BoolStr("hi @g1"), [_B7R7_VALID]) == ["g1"]
    assert rf.parse_mentions(
        _B8R10LenStr("hi @g1"), [_B7R7_VALID]) == ["g1"]
    assert rf.parse_mentions(_B8R10SpoofBool(), [_B7R7_VALID]) == []


def test_b8r10_text_guard_sibling_shapes():
    # Generated siblings of the same dimension: hostile-method str
    # subclasses resolve from the exact snapshot; non-str shapes
    # (incl. bytes spoofing str) return []; nothing leaks.
    class _PlainSub(str):
        pass

    class _EvilSub(str):
        def __str__(self):
            raise RuntimeError("str boom")

        def __eq__(self, other):
            raise RuntimeError("eq boom")

        def __hash__(self):
            raise RuntimeError("hash boom")

        def __format__(self, spec=""):
            raise RuntimeError("format boom")

    class _BytesSpoof(bytes):
        @property
        def __class__(self):
            return str

    class _ClassIntSub(str):
        @property
        def __class__(self):
            return int

    class _RaiseClassSub(str):
        @property
        def __class__(self):
            raise RuntimeError("class boom")

    resolves = [
        _PlainSub("hi @g1"), _EvilSub("hi @g1"),
        _ClassIntSub("hi @g1"), _RaiseClassSub("hi @g1"),
        _B8R10BoolStr("hi @muse"), _B8R10LenStr("hi @muse"),
    ]
    for text in resolves:
        assert rf.parse_mentions(text, [_B7R7_VALID]) == ["g1"]
    empties = [
        _BytesSpoof(b"hi @g1"), _B8R10BoolStr(""),
        _B8R10LenStr(""), None, 42, b"hi @g1",
        bytearray(b"hi @g1"), ["hi @g1"], {"text": "hi @g1"},
    ]
    for text in empties:
        assert rf.parse_mentions(text, [_B7R7_VALID]) == []
    # Code-span discipline unchanged for subclass text.
    assert rf.parse_mentions(
        _PlainSub("`@g1` hi"), [_B7R7_VALID]) == []


def test_b8r10_text_positive_controls():
    # Well-formed input unchanged: plain str subclass text resolves,
    # non-str text returns [], malformed members still fail closed
    # with ValueError (normalization order preserved).
    class _PlainSub(str):
        pass

    assert rf.parse_mentions(
        _PlainSub("hi @muse please"), [_B7R7_VALID]) == ["g1"]
    assert rf.parse_mentions("hi @muse", [_B7R7_VALID]) == ["g1"]
    assert rf.parse_mentions(None, [_B7R7_VALID]) == []
    with pytest.raises(ValueError):
        rf.parse_mentions(None, None)
