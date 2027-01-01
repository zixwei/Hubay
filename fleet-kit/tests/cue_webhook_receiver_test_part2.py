def test_b4_missing_fields_are_not_malformed(receiver, actions):
    p = payload(isolated=False, reasons=[])
    del p["test_id"], p["task_ids"], p["reasons"], p["count"]
    out = run(receiver, p, actions)
    assert out["status"] == "accepted" and len(actions) == 1


@pytest.mark.parametrize("meta", [
    {"text": "hello"},
    {"nested": {"message": "hello"}},
    [{"content": "hello"}],
])
def test_minor_nested_content_rejected(receiver, actions, meta):
    out = run(receiver, payload(meta=meta), actions)
    assert out["reason"] == "content_not_allowed" and actions == []


@pytest.mark.parametrize("headers", [
    [("X-Octopus-Timestamp", "1")], "headers", 123, ("a", "b"), 1.5,
])
def test_b2_malformed_headers_rejected(receiver, actions, headers):
    body = body_of(payload())
    out = receiver.handle(body, headers, lambda pl: actions.append(pl))
    assert out["status"] == "rejected" and out["reason"] == "bad_headers"
    assert actions == []


@pytest.mark.parametrize("body", [123, ["x"], {"type": "octopus.wake"},
                                  None, True, 1.5])
def test_b2_malformed_body_rejected(receiver, tmp_path, actions, body):
    good = body_of(payload())
    out = receiver.handle(body, signed(good),
                          lambda pl: actions.append(pl))
    assert out["status"] == "rejected" and out["reason"] == "bad_body"
    no_secret = WakeReceiver(tmp_path / "ns.json", agent_id="cue",
                             clock=lambda: NOW)
    out = no_secret.handle(body, {}, lambda pl: actions.append(pl))
    assert out["status"] == "rejected" and out["reason"] == "bad_body"
    assert actions == []


@pytest.mark.parametrize("state", [
    '{"events": {"k": "x"}, "replies": {}}',
    '{"events": {"k": {"ack_id": "ack-k"}}, "replies": {}}',
    '{"events": {"k": {"ack_id": "ack-k", "acked": "yes",'
    ' "task_ids": []}}, "replies": {}}',
    '{"events": {"k": {"ack_id": 123, "acked": false,'
    ' "task_ids": []}}, "replies": {}}',
    '{"events": {"k": {"ack_id": "ack-k", "acked": false,'
    ' "task_ids": "cue-test-1"}}, "replies": {}}',
    '{"events": {}, "replies": []}',
    '{"events": []}',
    '[]',
])
def test_b3_poison_state_fails_closed_at_construction(tmp_path, state):
    path = tmp_path / "cue-state.json"
    path.write_text(state)
    with pytest.raises(ValueError):
        WakeReceiver(path, secret=SECRET, agent_id="cue")


def test_b3_reply_value_any_json_shape_loads(tmp_path):
    path = tmp_path / "cue-state.json"
    path.write_text(json.dumps(
        {"events": {}, "replies": {"cue-test-1\x00r1": "m1"}}))
    recv = WakeReceiver(path, secret=SECRET, agent_id="cue",
                        clock=lambda: NOW)
    out = recv.reply_once("cue-test-1", "r1", lambda: "m2")
    assert out == {"status": "duplicate", "stored": False, "result": "m1"}


def _second(tmp_path):
    return WakeReceiver(tmp_path / "cue-state.json", secret=SECRET,
                        agent_id="cue", clock=lambda: NOW)


def test_b5_two_live_instances_fire_once(receiver, tmp_path, actions):
    other = _second(tmp_path)  # constructed before the event exists
    assert run(receiver, payload(), actions)["status"] == "accepted"
    out = run(other, payload(), actions)
    assert out["status"] == "duplicate" and out["actions"] == 0
    assert len(actions) == 1


def test_b5_two_instances_concurrent_handle_fire_once(receiver, tmp_path):
    other = _second(tmp_path)
    actions, barrier = [], threading.Barrier(2)

    def go(recv):
        barrier.wait(timeout=5)
        run(recv, payload(), actions)

    threads = [threading.Thread(target=go, args=(r,))
               for r in (receiver, other)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert not any(t.is_alive() for t in threads)
    assert len(actions) == 1


def test_b5_two_instances_reply_and_ack_once(receiver, tmp_path, actions):
    other = _second(tmp_path)
    sent = []
    receiver.reply_once("cue-test-1", "r1",
                        lambda: sent.append(1) or "m1")
    out = other.reply_once("cue-test-1", "r1",
                           lambda: sent.append(2) or "m2")
    assert out == {"status": "duplicate", "stored": False, "result": "m1"}
    assert sent == [1]
    ack_id = run(receiver, payload(), actions)["ack_id"]
    assert other.ack(ack_id)["status"] == "acked"  # reload sees event
    assert receiver.ack(ack_id)["status"] == "already_acked"


def test_b5_concurrent_reply_sends_once(receiver, tmp_path):
    other = _second(tmp_path)
    sent, results, barrier = [], [], threading.Barrier(2)

    def go(recv):
        barrier.wait(timeout=5)
        results.append(recv.reply_once(
            "cue-test-1", "r1", lambda: sent.append(1) or "m1"))

    threads = [threading.Thread(target=go, args=(r,))
               for r in (receiver, other)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert not any(t.is_alive() for t in threads)
    assert sent == [1]
    assert sorted(r["status"] for r in results) == ["duplicate", "sent"]


def test_b5_no_tmp_files_left_behind(receiver, tmp_path, actions):
    run(receiver, payload(), actions)
    receiver.reply_once("cue-test-1", "r1", lambda: "m1")
    assert list(tmp_path.glob("cue-state.json.tmp*")) == []


def _run_with_timeout(fn, timeout=5):
    box = {}
    t = threading.Thread(target=lambda: box.update(out=fn()),
                         daemon=True)
    t.start()
    t.join(timeout=timeout)
    assert not t.is_alive(), "deadlock: call did not finish"
    return box["out"]


def test_b6_send_reentering_ack_no_deadlock(receiver, actions):
    ack_id = run(receiver, payload(), actions)["ack_id"]

    def send():
        assert receiver.ack(ack_id)["status"] == "acked"
        return "m1"

    out = _run_with_timeout(
        lambda: receiver.reply_once("cue-test-1", "r1", send))
    assert out == {"status": "sent", "stored": True, "result": "m1"}
    # The re-entrant ACK record survives the outer reply record.
    assert receiver.ack(ack_id)["status"] == "already_acked"


def test_b6_send_reentering_reply_same_key_no_deadlock(receiver):
    sent = []

    def send():
        inner = receiver.reply_once("cue-test-1", "r1",
                                    lambda: sent.append(2) or "m2")
        assert inner["status"] == "duplicate"
        assert inner["result"] == {"pending_reply": True}
        return "m1"

    out = _run_with_timeout(lambda: receiver.reply_once(
        "cue-test-1", "r1", lambda: sent.append(1) or send()))
    assert out == {"status": "sent", "stored": True, "result": "m1"}
    assert sent == [1]


def test_b6_send_reentering_reply_other_key_preserved(receiver):
    def send():
        receiver.reply_once("cue-test-1", "r2", lambda: "m2")
        return "m1"

    out = _run_with_timeout(
        lambda: receiver.reply_once("cue-test-1", "r1", send))
    assert out["status"] == "sent"
    # Inner record was not overwritten by the outer stale state.
    assert receiver.reply_once("cue-test-1", "r2",
                               lambda: "x")["result"] == "m2"
    assert receiver.reply_once("cue-test-1", "r1",
                               lambda: "x")["result"] == "m1"


def test_b6_send_raising_releases_claim(receiver):
    def boom():
        raise RuntimeError("send failed")

    with pytest.raises(RuntimeError):
        receiver.reply_once("cue-test-1", "r1", boom)
    out = receiver.reply_once("cue-test-1", "r1", lambda: "m1")
    assert out == {"status": "sent", "stored": True, "result": "m1"}


def test_b6_pending_claim_never_resends(tmp_path):
    # Crash mid-send leaves the claim; a repeat must not resend.
    path = tmp_path / "cue-state.json"
    path.write_text(json.dumps({"events": {}, "replies": {
        "cue-test-1\x00r1": {"pending_reply": True}}}))
    recv = WakeReceiver(path, secret=SECRET, agent_id="cue",
                        clock=lambda: NOW)
    sent = []
    out = recv.reply_once("cue-test-1", "r1",
                          lambda: sent.append(1) or "m1")
    assert out["status"] == "duplicate" and sent == []


def test_b3_state_path_directory_fails_closed(tmp_path):
    with pytest.raises(ValueError):
        WakeReceiver(tmp_path, secret=SECRET, agent_id="cue")


# --- wuse FAIL round 2: timestamp / deep-nesting crash class (10) -----
@pytest.mark.parametrize("ts", [
    "9" * 6000,   # int() string-conversion limit (4300 digits)
    "9" * 21,     # over the 20-digit cap
    "\u00b2",    # superscript two: isdigit() True, int() ValueError
    "\uff11\uff18\uff10\uff10",  # fullwidth digits, non-ASCII
])
def test_b2_malformed_timestamp_rejected_not_raised(receiver, actions, ts):
    body = body_of(payload())
    headers = signed(body)
    headers["X-Octopus-Timestamp"] = ts
    out = receiver.handle(body, headers, lambda pl: actions.append(pl))
    assert out["status"] == "rejected"
    assert out["reason"] == "missing_signature" and actions == []


def _deep_state_text(depth):
    return ('{"events": {}, "replies": {"k": '
            + "[" * depth + "]" * depth + "}}")


def test_b3_deep_nested_state_fails_at_construction(tmp_path):
    path = tmp_path / "cue-state.json"
    path.write_text(_deep_state_text(1000))
    with pytest.raises(ValueError):
        WakeReceiver(path, secret=SECRET, agent_id="cue")


def test_b3_deep_state_after_construction_rejected_bad_state(
        receiver, tmp_path, actions):
    # Poison swapped in after construction: handle rejects bad_state
    # on every delivery instead of raising RecursionError forever.
    (tmp_path / "cue-state.json").write_text(_deep_state_text(1000))
    for _ in range(2):
        out = run(receiver, payload(), actions)
        assert out["status"] == "rejected"
        assert out["reason"] == "bad_state" and actions == []


def test_b2_deep_nested_body_rejected_not_raised(receiver, actions):
    body = b"[" * 100000 + b"]" * 100000
    out = receiver.handle(body, signed(body),
                          lambda pl: actions.append(pl))
    assert out["status"] == "rejected" and out["reason"] == "bad_json"
    assert actions == []


def test_b2_deep_meta_payload_rejected(receiver, actions):
    meta = []
    for _ in range(200):
        meta = [meta]
    out = run(receiver, payload(meta=meta), actions)
    assert out["status"] == "rejected"
    assert out["reason"] == "payload_too_deep" and actions == []


def test_b6_deep_send_result_placeholder_never_resends(receiver):
    result = []
    for _ in range(2000):
        result = [result]
    sent = []
    out = receiver.reply_once(
        "cue-test-1", "r1", lambda: sent.append(1) or result)
    assert out["status"] == "sent" and out["stored"] is True
    repeat = receiver.reply_once("cue-test-1", "r1", lambda: "m2")
    assert repeat == {"status": "duplicate", "stored": False,
                      "result": {"unserializable_result": True}}
    assert sent == [1]


def test_b6_cyclic_send_result_placeholder_never_resends(receiver):
    result = []
    result.append(result)
    out = receiver.reply_once("cue-test-1", "r1", lambda: result)
    assert out["status"] == "sent" and out["stored"] is True
    repeat = receiver.reply_once("cue-test-1", "r1", lambda: "m2")
    assert repeat["status"] == "duplicate"
    assert repeat["result"] == {"unserializable_result": True}


# --- #toesi1 poisoned reload after construction: variant matrix -------
# State swapped to poison after construction must return bad_state
# from ALL three entries (handle/ack/reply_once) through the single
# reload pipeline, with zero side effects, never raise. Construction
# poison still raises the controlled ValueError (established design).
def _poison_shapes():
    ev = {"ack_id": "ack-k", "acked": False, "task_ids": []}
    shapes = [
        ("events-list", {"events": [], "replies": {}}),
        ("events-str", {"events": "x", "replies": {}}),
        ("events-int", {"events": 1, "replies": {}}),
        ("events-null", {"events": None, "replies": {}}),
        ("events-bool", {"events": True, "replies": {}}),
        ("replies-list", {"events": {}, "replies": []}),
        ("replies-str", {"events": {}, "replies": "x"}),
        ("replies-int", {"events": {}, "replies": 1}),
        ("replies-null", {"events": {}, "replies": None}),
        ("event-value-str", {"events": {"k": "x"}, "replies": {}}),
        ("event-value-list", {"events": {"k": []}, "replies": {}}),
        ("event-value-int", {"events": {"k": 1}, "replies": {}}),
        ("event-value-null", {"events": {"k": None}, "replies": {}}),
        ("event-ack-id-int",
         {"events": {"k": {**ev, "ack_id": 1}}, "replies": {}}),
        ("event-ack-id-empty",
         {"events": {"k": {**ev, "ack_id": ""}}, "replies": {}}),
        ("event-acked-str",
         {"events": {"k": {**ev, "acked": "yes"}}, "replies": {}}),
        ("event-acked-int",
         {"events": {"k": {**ev, "acked": 1}}, "replies": {}}),
        ("event-task-ids-str",
         {"events": {"k": {**ev, "task_ids": "t"}}, "replies": {}}),
        ("event-task-ids-int-item",
         {"events": {"k": {**ev, "task_ids": [1]}}, "replies": {}}),
        ("event-missing-fields",
         {"events": {"k": {"ack_id": "ack-k"}}, "replies": {}}),
        ("missing-events", {"replies": {}}),
        ("missing-replies", {"events": {}}),
        ("empty-object", {}),
        ("top-list", []),
        ("top-str", "x"),
        ("top-int", 1),
        ("top-float", 1.5),
        ("top-null", None),
        ("top-bool", True),
    ]
    out = [(name, json.dumps(obj).encode()) for name, obj in shapes]
    out += [
        ("deep-replies-1000", _deep_state_text(1000).encode()),
        ("deep-replies-100", _deep_state_text(100).encode()),
        ("deep-events-1000",
         ('{"events": {"k": ' + "[" * 1000 + "]" * 1000
          + '}, "replies": {}}').encode()),
        ("bad-json", b'{"events": {}, "replies":'),
        ("bad-json-trailing", b'{"events": {}, "replies": {}} x'),
        ("empty-file", b""),
        ("whitespace-only", b"  \n"),
        ("non-utf8", b'{"events": {}, "replies": {"k": "\xff\xfe"}}'),
        ("bom", b'\xef\xbb\xbf{"events": {}, "replies": {}}'),
        ("nan-ack-id",
         b'{"events": {"k": {"ack_id": NaN, "acked": false,'
         b' "task_ids": []}}, "replies": {}}'),
    ]
    return out


