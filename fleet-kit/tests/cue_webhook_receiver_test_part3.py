def _seeded(receiver, tmp_path, actions):
    """One accepted event + one sent reply; returns (ack_id, sent,
    good_bytes) where good_bytes is the system-exported state."""
    ack_id = run(receiver, payload(), actions)["ack_id"]
    sent = []
    out = receiver.reply_once("cue-test-1", "r1",
                              lambda: sent.append(1) or "m1")
    assert out == {"status": "sent", "stored": True, "result": "m1"}
    return ack_id, sent, (tmp_path / "cue-state.json").read_bytes()


def _assert_all_bad_state(receiver, tmp_path, actions, ack_id, sent):
    before_actions, before_sent = len(actions), len(sent)
    out = run(receiver, payload(), actions)
    assert out == {"status": "rejected", "reason": "bad_state",
                   "actions": 0, "stored": False, "ack_id": None}
    assert receiver.ack(ack_id) == {"status": "bad_state",
                                    "stored": False, "ack_id": ack_id}
    out = receiver.reply_once(
        "cue-test-1", "r1", lambda: sent.append(2) or "m2")
    assert out == {"status": "bad_state", "stored": False,
                   "sent": False, "result": None}
    assert len(actions) == before_actions and len(sent) == before_sent


def _assert_restored(receiver, actions, ack_id, sent):
    out = run(receiver, payload(), actions)
    assert out["status"] == "duplicate" and out["actions"] == 0
    assert receiver.ack(ack_id)["status"] == "acked"
    assert receiver.ack(ack_id)["status"] == "already_acked"
    out = receiver.reply_once(
        "cue-test-1", "r1", lambda: sent.append(2) or "m2")
    assert out == {"status": "duplicate", "stored": False,
                   "result": "m1"}
    assert len(actions) == 1 and sent == [1]


@pytest.mark.parametrize(
    "poison", [b for _name, b in _poison_shapes()],
    ids=[name for name, _b in _poison_shapes()])
def test_toesi1_poison_after_construction_all_entries_bad_state(
        receiver, tmp_path, actions, poison):
    ack_id, sent, good = _seeded(receiver, tmp_path, actions)
    path = tmp_path / "cue-state.json"
    path.write_bytes(poison)
    for _ in range(2):  # stable across repeats, never raises
        _assert_all_bad_state(receiver, tmp_path, actions, ack_id, sent)
        assert path.read_bytes() == poison  # bytes untouched
    path.write_bytes(good)  # system-exported shape restored
    _assert_restored(receiver, actions, ack_id, sent)


@pytest.mark.parametrize("poison", [
    b'{"events": {}, "replies":', b"", b"\xff\xfe", b'"x"', b"1",
    b'{"events": [], "replies": {}}',
])
def test_toesi1_construction_poison_still_raises(tmp_path, poison):
    path = tmp_path / "cue-state.json"
    path.write_bytes(poison)
    with pytest.raises(ValueError):
        WakeReceiver(path, secret=SECRET, agent_id="cue")


def test_toesi1_state_path_swapped_to_directory(
        receiver, tmp_path, actions):
    ack_id, sent, good = _seeded(receiver, tmp_path, actions)
    path = tmp_path / "cue-state.json"
    path.unlink()
    path.mkdir()
    _assert_all_bad_state(receiver, tmp_path, actions, ack_id, sent)
    path.rmdir()
    path.write_bytes(good)
    _assert_restored(receiver, actions, ack_id, sent)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX FIFO only")
def test_toesi1_state_path_swapped_to_fifo_no_hang(
        receiver, tmp_path, actions):
    ack_id, sent, good = _seeded(receiver, tmp_path, actions)
    path = tmp_path / "cue-state.json"
    path.unlink()
    os.mkfifo(path)
    _assert_all_bad_state(receiver, tmp_path, actions, ack_id, sent)
    path.unlink()
    path.write_bytes(good)
    _assert_restored(receiver, actions, ack_id, sent)


def test_toesi1_lock_path_swapped_to_directory(
        receiver, tmp_path, actions):
    ack_id, sent, good = _seeded(receiver, tmp_path, actions)
    lock = tmp_path / "cue-state.json.lock"
    lock.unlink()
    lock.mkdir()
    _assert_all_bad_state(receiver, tmp_path, actions, ack_id, sent)
    assert (tmp_path / "cue-state.json").read_bytes() == good
    lock.rmdir()
    _assert_restored(receiver, actions, ack_id, sent)


def test_toesi1_poison_during_send_final_record_bad_state_sent(
        receiver, tmp_path, actions):
    ack_id, sent, good = _seeded(receiver, tmp_path, actions)
    path = tmp_path / "cue-state.json"
    claim = {}

    def send():
        claim["bytes"] = path.read_bytes()  # pending claim on disk
        path.write_bytes(b'{"events": [], "replies": {}}')
        return "m9"

    out = receiver.reply_once("cue-test-1", "r9", send)
    assert out == {"status": "bad_state", "stored": False,
                   "sent": True, "result": "m9"}
    assert path.read_bytes() == b'{"events": [], "replies": {}}'
    # Restoring the claim state: repeat dedups, never resends.
    path.write_bytes(claim["bytes"])
    out = receiver.reply_once("cue-test-1", "r9",
                              lambda: sent.append(2) or "m10")
    assert out["status"] == "duplicate"
    assert out["result"] == {"pending_reply": True} and sent == [1]


def test_toesi1_send_raising_with_poison_cleanup_not_masked(
        receiver, tmp_path, actions):
    ack_id, sent, good = _seeded(receiver, tmp_path, actions)
    path = tmp_path / "cue-state.json"
    claim = {}

    def send():
        claim["bytes"] = path.read_bytes()
        path.write_bytes(b"not json")
        raise RuntimeError("send failed")

    with pytest.raises(RuntimeError, match="send failed") as excinfo:
        receiver.reply_once("cue-test-1", "r9", send)
    assert excinfo.value.__cause__ is None
    assert getattr(excinfo.value, "cleanup_failed", False) is True
    path.write_bytes(claim["bytes"])
    out = receiver.reply_once("cue-test-1", "r9",
                              lambda: sent.append(2) or "m10")
    assert out["status"] == "duplicate" and sent == [1]


def test_toesi1_system_exported_state_round_trip(
        receiver, tmp_path, actions):
    ack_id, sent, good = _seeded(receiver, tmp_path, actions)
    assert receiver.ack(ack_id)["status"] == "acked"
    exported = (tmp_path / "cue-state.json").read_bytes()
    # Fresh instance on the exported bytes (restart round-trip).
    other_path = tmp_path / "other-state.json"
    other_path.write_bytes(exported)
    other = WakeReceiver(other_path, secret=SECRET, agent_id="cue",
                         clock=lambda: NOW)
    out = run(other, payload(), actions)
    assert out["status"] == "duplicate" and out["actions"] == 0
    assert other.ack(ack_id)["status"] == "already_acked"
    out = other.reply_once("cue-test-1", "r1", lambda: "m2")
    assert out == {"status": "duplicate", "stored": False,
                   "result": "m1"}
    # Same instance, exported bytes rewritten externally: reload
    # adopts them, still duplicate/already_acked, no resend.
    (tmp_path / "cue-state.json").write_bytes(exported)
    out = run(receiver, payload(), actions)
    assert out["status"] == "duplicate" and len(actions) == 1
    assert receiver.ack(ack_id)["status"] == "already_acked"
    out = receiver.reply_once(
        "cue-test-1", "r1", lambda: sent.append(2) or "m2")
    assert out["status"] == "duplicate" and sent == [1]


def test_toesi1_duplicate_json_keys_last_wins_documented(
        receiver, tmp_path, actions):
    # Duplicate keys are not poison: stdlib json keeps the last
    # value, so a trailing valid events/replies pair loads normally.
    ack_id, sent, good = _seeded(receiver, tmp_path, actions)
    state = json.loads(good)
    text = ('{"events": [], "replies": [], "events": '
            + json.dumps(state["events"]) + ', "replies": '
            + json.dumps(state["replies"]) + "}")
    (tmp_path / "cue-state.json").write_text(text)
    _assert_restored(receiver, actions, ack_id, sent)


# --- #326 wuse FAIL B1-B4: file-access races + result depth ---------
# B1 exists/stat divergence, B2 stat->open FIFO swap, B3 chmod
# following a symlink before validation, B4 reply result depth
# 62/63 raising after send. One os.open(O_NONBLOCK)+fstat+fd
# pipeline and a single-source depth budget must close all four;
# every case asserts zero side effects and no resend/refire.
import threading


def _call_with_timeout(fn, seconds=5):
    box = {}
    thread = threading.Thread(
        target=lambda: box.setdefault("out", fn()), daemon=True)
    thread.start()
    thread.join(seconds)
    assert not thread.is_alive(), "entry hung (FIFO deadlock?)"
    return box["out"]


def test_326_b1_deleted_state_file_keeps_memory(
        receiver, tmp_path, actions):
    ack_id, sent, _good = _seeded(receiver, tmp_path, actions)
    (tmp_path / "cue-state.json").unlink()
    out = run(receiver, payload(), actions)
    assert out["status"] == "duplicate" and out["actions"] == 0
    out = receiver.reply_once(
        "cue-test-1", "r1", lambda: sent.append(2) or "m2")
    assert out == {"status": "duplicate", "stored": False,
                   "result": "m1"}
    assert receiver.ack(ack_id)["status"] == "acked"
    assert len(actions) == 1 and sent == [1]


def test_326_b1_delete_between_check_and_open_no_refire(
        receiver, tmp_path, actions, monkeypatch):
    # The B1 race: file present at entry, gone by the time reload
    # opens it. Absent is absent -- memory kept, never wiped.
    ack_id, sent, _good = _seeded(receiver, tmp_path, actions)
    real_open = os.open
    state = str(tmp_path / "cue-state.json")

    def vanishing_open(path, flags, mode=0o777, **kw):
        if str(path) == state:
            raise FileNotFoundError(path)
        return real_open(path, flags, mode, **kw)

    monkeypatch.setattr(os, "open", vanishing_open)
    out = run(receiver, payload(), actions)
    assert out["status"] == "duplicate" and out["actions"] == 0
    out = receiver.reply_once(
        "cue-test-1", "r1", lambda: sent.append(2) or "m2")
    assert out["status"] == "duplicate" and out["result"] == "m1"
    assert len(actions) == 1 and sent == [1]


def test_326_b1_open_oserror_bad_state_not_stale_memory(
        receiver, tmp_path, actions, monkeypatch):
    # Non-FileNotFound OSError on open (the old swallowed
    # stat-OSError arm): bad_state, never proceed on stale memory.
    ack_id, sent, good = _seeded(receiver, tmp_path, actions)
    real_open = os.open
    state = str(tmp_path / "cue-state.json")

    def denied_open(path, flags, mode=0o777, **kw):
        if str(path) == state:
            raise PermissionError(path)
        return real_open(path, flags, mode, **kw)

    monkeypatch.setattr(os, "open", denied_open)
    _assert_all_bad_state(receiver, tmp_path, actions, ack_id, sent)
    monkeypatch.undo()
    assert (tmp_path / "cue-state.json").read_bytes() == good
    _assert_restored(receiver, actions, ack_id, sent)


def test_326_b2_fifo_swap_at_open_no_hang(
        receiver, tmp_path, actions, monkeypatch):
    # The B2 race: regular file swapped to FIFO at the moment
    # reload opens it. O_NONBLOCK + fstat S_ISREG must reject
    # without blocking (and without wedging the thread lock).
    if not hasattr(os, "mkfifo"):
        pytest.skip("POSIX FIFO only")
    ack_id, sent, good = _seeded(receiver, tmp_path, actions)
    path = tmp_path / "cue-state.json"
    real_open = os.open
    swapped = []

    def swapping_open(p, flags, mode=0o777, **kw):
        if str(p) == str(path) and not swapped:
            swapped.append(True)
            path.unlink()
            os.mkfifo(path)
        return real_open(p, flags, mode, **kw)

    monkeypatch.setattr(os, "open", swapping_open)
    out = _call_with_timeout(lambda: run(receiver, payload(), actions))
    assert out["status"] == "rejected" and out["reason"] == "bad_state"
    assert len(actions) == 1
    monkeypatch.undo()
    # Later entries are not deadlocked behind the first.
    out = _call_with_timeout(lambda: receiver.ack(ack_id))
    assert out["status"] == "bad_state"
    path.unlink()
    path.write_bytes(good)
    _assert_restored(receiver, actions, ack_id, sent)


def test_326_b2_directory_swap_at_open_bad_state(
        receiver, tmp_path, actions, monkeypatch):
    ack_id, sent, good = _seeded(receiver, tmp_path, actions)
    path = tmp_path / "cue-state.json"
    real_open = os.open
    swapped = []

    def swapping_open(p, flags, mode=0o777, **kw):
        if str(p) == str(path) and not swapped:
            swapped.append(True)
            path.unlink()
            path.mkdir()
        return real_open(p, flags, mode, **kw)

    monkeypatch.setattr(os, "open", swapping_open)
    _assert_all_bad_state(receiver, tmp_path, actions, ack_id, sent)
    monkeypatch.undo()
    path.rmdir()
    path.write_bytes(good)
    _assert_restored(receiver, actions, ack_id, sent)


def test_326_b3_symlink_to_poison_target_untouched(
        receiver, tmp_path, actions):
    ack_id, sent, good = _seeded(receiver, tmp_path, actions)
    path = tmp_path / "cue-state.json"
    target = tmp_path / "target.json"
    poison = b'{"events": [], "replies": {}}'
    target.write_bytes(poison)
    os.chmod(target, 0o644)
    path.unlink()
    try:
        path.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    _assert_all_bad_state(receiver, tmp_path, actions, ack_id, sent)
    # Zero side effects includes metadata: no chmod through link.
    assert target.read_bytes() == poison
    assert _mode(target) == 0o644
    path.unlink()
    path.write_bytes(good)
    _assert_restored(receiver, actions, ack_id, sent)


def test_326_b3_symlink_to_valid_state_still_loads(
        receiver, tmp_path, actions):
    ack_id, sent, good = _seeded(receiver, tmp_path, actions)
    path = tmp_path / "cue-state.json"
    target = tmp_path / "target.json"
    target.write_bytes(good)
    path.unlink()
    try:
        path.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    out = run(receiver, payload(), actions)
    assert out["status"] == "duplicate" and out["actions"] == 0
    out = receiver.reply_once(
        "cue-test-1", "r1", lambda: sent.append(2) or "m2")
    assert out == {"status": "duplicate", "stored": False,
                   "result": "m1"}
    assert len(actions) == 1 and sent == [1]


def _nested(wraps):
    result = []
    for _ in range(wraps):
        result = [result]
    return result


@pytest.mark.parametrize("wraps,kept", [
    (61, True), (62, False), (63, False), (64, False),
])
def test_326_b4_reply_result_depth_boundary(
        receiver, wraps, kept):
    # Stored depth = result depth + 2 (state root + replies).
    # 61 wraps fits the 64 cap and is kept verbatim; 62+ becomes
    # the placeholder. Never raise after send, never resend.
    result = _nested(wraps)
    sent = []
    out = receiver.reply_once(
        "cue-test-1", "r1", lambda: sent.append(1) or result)
    assert out["status"] == "sent" and out["stored"] is True
    assert out["result"] is result
    repeat = receiver.reply_once(
        "cue-test-1", "r1", lambda: sent.append(2) or "m2")
    assert repeat["status"] == "duplicate"
    assert repeat["stored"] is False
    if kept:
        assert repeat["result"] == result
    else:
        assert repeat["result"] == {"unserializable_result": True}
    assert sent == [1]


def test_326_r2_memory_error_on_reload_bad_state(
        receiver, tmp_path, actions, monkeypatch):
    ack_id, sent, good = _seeded(receiver, tmp_path, actions)

    def boom():
        raise MemoryError("oversized poison")

    monkeypatch.setattr(receiver, "_load", boom)
    _assert_all_bad_state(receiver, tmp_path, actions, ack_id, sent)
    monkeypatch.undo()
    _assert_restored(receiver, actions, ack_id, sent)
