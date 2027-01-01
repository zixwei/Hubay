def test_f6r_round9_blob_storage_class_variant_matrix(hub):
    # PR310 round 9: TEXT columns holding BLOB storage-class values
    # (raw sqlite write / bytes bind) read back as bytes --
    # text_factory never fires -- and 500d tasks/group/blackboard/
    # messages reads. Field-aware coercion at the pool row factory
    # + clean_surrogates_deep + tolerant stored-JSON loads must
    # cover every sibling, while the one legitimate BLOB column
    # (artifact_chunks.data) keeps its exact bytes.
    fffd = "�"
    # (blob bytes, expected degraded text)
    text_variants = [
        (b"\xff\xfe", fffd + fffd),                    # invalid UTF-8
        (b"bad\xed\xa0\x80poison", f"bad{fffd}poison"),  # CESU-8 lone
        ("héllo".encode("utf-8"), "héllo"),             # valid UTF-8
        (b"\xed\xa0\xbd\xed\xb8\x80", "\U0001f600"),    # CESU pair
        (b"", ""),                                      # empty blob
    ]

    r = hub.post("/tasks", headers=ADMIN, json={
        "agent_id": "muse", "title": "blob host", "level": "normal"})
    assert r.status_code == 200, r.text
    task_id = r.json()["task_id"]
    r = hub.post(f"/tasks/{task_id}/messages", headers=MUSE_REST, json={
        "sender_agent_id": "muse", "recipient_agent_id": "wuse",
        "event_type": "reply", "level": "normal",
        "payload": {"text": "blob msg host"}})
    assert r.status_code == 200, r.text
    gc = hub.post("/group-chats", headers=ADMIN, json={
        "name": "blob-room", "agent_ids": ["muse", "wuse"],
        "client_idempotency_key": "gc-blob-1"})
    assert gc.status_code == 200, gc.text
    chat_id = gc.json()["chat_id"]
    r = hub.post(f"/group-chats/{chat_id}/messages", headers=ADMIN, json={
        "text": "blob group host", "mentions": ["wuse"],
        "client_idempotency_key": "gm-blob-1"})
    assert r.status_code == 200, r.text
    r = hub.post("/blackboard", headers=MUSE_REST, json={
        "content": "blob board host", "title": "bt", "kind": "fact",
        "mentions": []})
    assert r.status_code == 200, r.text
    storage.insert_approval(
        "blob-approval-1", "tenant-a", "mcp.send_task", "task:x",
        "muse", "seeded", "pending",
        datetime.now(timezone.utc).isoformat())

    for blob, expected in text_variants:
        with storage.connect() as conn:
            # No CAST: bytes bind stores BLOB class in TEXT columns.
            conn.execute(
                "UPDATE tasks SET title = ?, failure_reason = ? "
                "WHERE task_id = ?", (blob, blob, task_id))
            conn.execute("UPDATE group_chats SET name = ? "
                         "WHERE chat_id = ?", (blob, chat_id))
            conn.execute("UPDATE blackboard_posts SET content = ?, "
                         "title = ? WHERE tenant_id = 'tenant-a'",
                         (blob, blob))
            conn.execute("UPDATE group_messages SET text = ? "
                         "WHERE chat_id = ?", (blob, chat_id))
            conn.execute("UPDATE approvals SET reason = ?, target = ? "
                         "WHERE approval_id = 'blob-approval-1'",
                         (blob, blob))
            conn.commit()
            kind = conn.execute(
                "SELECT typeof(title) FROM tasks WHERE task_id = ?",
                (task_id,)).fetchone()[0]
        assert kind == "blob", kind
        got = storage.get_task(task_id)
        assert got["title"] == expected, (blob, got["title"])
        assert got["failure_reason"] == expected
        assert storage.list_tasks(tenant_id="tenant-a")
        for path in (f"/tasks/{task_id}", "/tasks", "/group-chats",
                     f"/group-chats/{chat_id}/timeline", "/blackboard",
                     "/approvals", "/approvals/blob-approval-1",
                     f"/tasks/{task_id}/ledger",
                     f"/tasks/{task_id}/timeline"):
            r = hub.get(path, headers=ADMIN)
            assert r.status_code == 200, (blob, path, r.text)
        assert storage.get_group_chat(chat_id)["name"] == expected
        posts = storage.list_blackboard_posts("tenant-a")
        assert posts and all(p["content"] == expected for p in posts)
        rows = storage.list_group_messages(chat_id)
        assert rows and rows[0]["text"] == expected
        json.dumps(got, ensure_ascii=False).encode("utf-8")

    # JSON columns, BLOB class: invalid bytes, CESU bytes, valid
    # JSON bytes, and JSON-escape surrogate poison as bytes.
    json_variants = [
        (b"\xff\xfe", None),                       # unparseable
        (b"bad\xed\xa0\x80poison", None),          # unparseable
        (b'{"text": "blob json ok"}', "blob json ok"),
        (json.dumps({"text": "esc\ud800ape"}).encode(), f"esc{fffd}ape"),
        (b'{"text": "caf\xc3\xa9"}', "café"),
    ]
    for blob, text in json_variants:
        with storage.connect() as conn:
            conn.execute("UPDATE messages SET payload = ? "
                         "WHERE task_id = ?", (blob, task_id))
            conn.execute("UPDATE group_messages SET mentions = ?, "
                         "deliveries = ? WHERE chat_id = ?",
                         (blob, blob, chat_id))
            conn.execute("UPDATE blackboard_posts SET mentions_json = ? "
                         "WHERE tenant_id = 'tenant-a'", (blob,))
            conn.execute("UPDATE task_ledger SET detail_json = ? "
                         "WHERE task_id = ?", (blob, task_id))
            conn.execute("UPDATE hub_events SET envelope_json = ? "
                         "WHERE tenant_id = 'tenant-a'", (blob,))
            conn.commit()
        msgs = storage.list_messages(task_id)
        assert msgs, blob
        if text is None:
            assert msgs[0]["payload"] == {"_unparseable_payload": True}
        else:
            assert msgs[0]["payload"]["text"] == text, msgs[0]["payload"]
        r = hub.get(f"/tasks/{task_id}/messages", headers=ADMIN)
        assert r.status_code == 200, (blob, r.text)
        r = hub.get(f"/tasks/{task_id}/ledger", headers=ADMIN)
        assert r.status_code == 200, (blob, r.text)
        r = hub.get("/blackboard", headers=ADMIN)
        assert r.status_code == 200, (blob, r.text)
        r = hub.get(f"/group-chats/{chat_id}/timeline", headers=ADMIN)
        assert r.status_code == 200, (blob, r.text)
        rows = storage.list_group_messages(chat_id)
        json.dumps(rows, ensure_ascii=False).encode("utf-8")
        ledger = storage.list_task_ledger("tenant-a", task_id)
        json.dumps(ledger, ensure_ascii=False).encode("utf-8")

    # Legitimate BLOB column: artifact chunk bytes roundtrip exact,
    # including invalid-UTF-8 binary (never text-coerced).
    from app.messaging import now_iso
    raw = bytes(range(256)) + b"\xff\xfe\xed\xa0\x80"
    storage.insert_artifact("blob-art-1", task_id, "tenant-a",
                            "application/octet-stream", len(raw), None)
    storage.insert_artifact_chunk(
        "blob-chunk-1", "blob-art-1", task_id, "tenant-a", 0,
        "0" * 64, len(raw), "application/octet-stream", True, raw)
    chunks = storage.list_artifact_chunks("blob-art-1")
    assert chunks[0]["data"] == raw
    assert isinstance(chunks[0]["data"], bytes)

    # Unit matrix: clean/deep/loads over bytes shapes.
    from app.messaging import (clean_surrogates, clean_surrogates_deep,
                               loads_stored_json)
    assert clean_surrogates(b"\xff") == fffd
    assert clean_surrogates(bytearray(b"ok")) == "ok"
    assert clean_surrogates(memoryview(b"ok")) == "ok"
    assert clean_surrogates(None) is None
    assert clean_surrogates(7) == 7
    assert clean_surrogates_deep({b"k\xff": [b"v\xfe"]}) == \
        {f"k{fffd}": [f"v{fffd}"]}
    assert loads_stored_json(b'{"a": 1}', {}) == {"a": 1}
    assert loads_stored_json(b"\xff\xfe", {"m": 1}) == {"m": 1}
    assert loads_stored_json("not json", []) == []
    assert loads_stored_json(None, []) == []
    assert loads_stored_json("", {}) == {}
    assert loads_stored_json({"a": 1}, {}) == {"a": 1}
    _ = now_iso


def test_round10_stored_json_escape_element_fleet_matrix(hub):
    # PR310 round 10 (wuse B1-B3): JSON-escape lone surrogates revive
    # on loads -- cleaning must live in loads_stored_json itself, not
    # with callers; list columns need element-type filtering
    # (mentions list[str], deliveries list[dict]); fleet state_json
    # invalid JSON must degrade to an empty board, never 500.
    from app.messaging import loads_stored_json
    fffd = "�"
    esc = "\\ud800"  # literal escape in stored JSON text

    # --- loader unit matrix: escape poison, keys, nesting, bytes,
    # already-parsed, element types, wrong shapes, defaults.
    for raw in (f'{{"a{esc}b": ["x{esc}y", {{"k": "v{esc}"}}]}}',
                f'{{"a{esc}b": ["x{esc}y", {{"k": "v{esc}"}}]}}'.encode()):
        got = loads_stored_json(raw, {})
        assert got == {f"a{fffd}b": [f"x{fffd}y", {"k": f"v{fffd}"}]}, got
        json.dumps(got, ensure_ascii=False).encode("utf-8")
    assert loads_stored_json({"a": "x\ud800y"}, {}) == {"a": f"x{fffd}y"}
    assert loads_stored_json(["x\ud800y"], []) == [f"x{fffd}y"]
    assert loads_stored_json("not json", {"m": "x\ud800y"}) == \
        {"m": f"x{fffd}y"}
    for raw, expected in (
            ('[1, 2]', []), ('[null]', []), ('[true]', []),
            ('[{"x": 1}]', []), ('[["a"]]', []), ('[1.5]', []),
            ('["wuse", 1, null, {"x": 1}, ["a"], true, "muse"]',
             ["wuse", "muse"]),
            (f'["a{esc}b"]', [f"a{fffd}b"]),
            ('{"a": 1}', []), ('"str"', []), ('7', []), ('null', [])):
        assert loads_stored_json(raw, [], str) == expected, raw
        assert loads_stored_json(raw.encode(), [], str) == expected, raw
    for raw, expected in (
            ('["wuse"]', []), ('[1, 2]', []), ('[null]', []),
            ('[{"agent_id": "wuse"}, "x", 1, null]',
             [{"agent_id": "wuse"}]),
            (f'[{{"agent_id": "a{esc}b"}}]', [{"agent_id": f"a{fffd}b"}]),
            ('{"a": 1}', [])):
        assert loads_stored_json(raw, [], dict) == expected, raw
    # mentions None-default shape: empty stays None, wrong shape and
    # non-str elements degrade, never a join-crashing list.
    assert loads_stored_json(None, None, str) is None
    assert loads_stored_json("", None, str) is None
    assert loads_stored_json('{"a": 1}', None, str) is None
    assert loads_stored_json('[1, "wuse"]', None, str) == ["wuse"]
    # Deeply nested stored JSON: parser/cleaner recursion degrades
    # to the empty shape instead of RecursionError 500.
    deep = '{"a":' + "[" * 2000 + "]" * 2000 + "}"
    assert loads_stored_json(deep, {}) == {}
    assert loads_stored_json(deep.encode(), {}) == {}
    # Legacy plaintext message payload keeps its report text.
    from app.group_collab import _stored_payload
    assert _stored_payload("plain report") == "plain report"
    assert _stored_payload('{"text": "hi"}') == {"text": "hi"}
    assert _stored_payload(b"plain \xff") == "plain \ufffd"

    # --- seed one host row per named B1 site.
    now = datetime.now(timezone.utc).isoformat()
    gc = hub.post("/group-chats", headers=ADMIN, json={
        "name": "r10-room", "agent_ids": ["muse", "wuse"],
        "client_idempotency_key": "gc-r10-1"})
    assert gc.status_code == 200, gc.text
    chat_id = gc.json()["chat_id"]
    r = hub.post(f"/group-chats/{chat_id}/messages", headers=ADMIN, json={
        "text": "r10 host", "mentions": ["wuse"],
        "client_idempotency_key": "gm-r10-1"})
    assert r.status_code == 200, r.text
    r = hub.post("/blackboard", headers=MUSE_REST, json={
        "content": "r10 board host", "title": "bt", "kind": "fact",
        "mentions": []})
    assert r.status_code == 200, r.text
    # group_collab tables are created lazily on first read.
    for path in (f"/group-chats/{chat_id}/shared-context",
                 f"/group-chats/{chat_id}/collab-runs"):
        r = hub.get(path, headers=ADMIN)
        assert r.status_code == 200, (path, r.text)
    from app.storage import job_queue as _jq
    with storage.connect() as conn:
        conn.executescript(_jq.SCHEMA)  # hub_jobs is created lazily
        conn.execute(
            "INSERT INTO agent_cards (agent_id, tenant_id, card_json, "
            "verification_state, created_at, updated_at) VALUES "
            "('muse', 'tenant-a', '{}', 'VERIFIED', ?, ?)", (now, now))
        conn.execute(
            "INSERT INTO task_handoffs (handoff_id, tenant_id, task_id, "
            "agent_id, artifacts_json, created_at) VALUES "
            "('r10-handoff', 'tenant-a', 't-r10', 'muse', '[]', ?)",
            (now,))
        conn.execute(
            "INSERT INTO group_shared_context (chat_id, tenant_id, "
            "version, entries_json, updated_at) VALUES "
            "(?, 'tenant-a', 1, '[]', ?)", (chat_id, now))
        conn.execute(
            "INSERT INTO group_collab_runs (run_id, chat_id, tenant_id, "
            "mode, status, goal, plan_json, client_idempotency_key, "
            "created_at, updated_at) VALUES ('r10-run', ?, 'tenant-a', "
            "'parallel', 'done', 'g', '[]', 'r10-run-key', ?, ?)",
            (chat_id, now, now))
        conn.execute(
            "INSERT INTO hub_jobs (job_id, kind, payload, run_after, "
            "created_at, updated_at) VALUES ('r10-job', 'k', '{}', "
            "?, ?, ?)", (now, now, now))
        conn.execute(
            "INSERT INTO webhook_keys (kid, tenant_id, alg, "
            "public_key_jwk, status, valid_from, valid_until, "
            "created_at) VALUES ('r10-kid', 'tenant-a', 'EdDSA', '{}', "
            "'ACTIVE', ?, ?, ?)", (now, now, now))
        conn.execute(
            "INSERT INTO adapter_runs (run_id, tenant_id, agent_id, "
            "response_tier, prompt, status, usage, identity_memory_ids, "
            "created_at, updated_at) VALUES ('r10-adapter', 'tenant-a', "
            "'muse', 'realtime', 'p', 'done', '{}', '[]', ?, ?)",
            (now, now))
        conn.commit()

    # B1: escape poison in every named site, TEXT and BLOB class.
    dict_poison = f'{{"note": "x{esc}y"}}'
    list_poison = f'[{{"note": "x{esc}y"}}]'
    ids_poison = f'["a{esc}b"]'
    for wrap in (lambda s: s, lambda s: s.encode()):
        with storage.connect() as conn:
            conn.execute("UPDATE agent_cards SET card_json = ? "
                         "WHERE agent_id = 'muse'", (wrap(dict_poison),))
            conn.execute("UPDATE task_handoffs SET artifacts_json = ? "
                         "WHERE handoff_id = 'r10-handoff'",
                         (wrap(ids_poison),))
            conn.execute("UPDATE group_shared_context SET "
                         "entries_json = ? WHERE chat_id = ?",
                         (wrap(f'[{{"text": "x{esc}y"}}]'), chat_id))
            conn.execute("UPDATE group_collab_runs SET plan_json = ? "
                         "WHERE run_id = 'r10-run'", (wrap(dict_poison),))
            conn.execute("UPDATE hub_jobs SET payload = ? "
                         "WHERE job_id = 'r10-job'", (wrap(dict_poison),))
            conn.execute("UPDATE webhook_keys SET public_key_jwk = ? "
                         "WHERE kid = 'r10-kid'", (wrap(dict_poison),))
            conn.execute("UPDATE adapter_runs SET usage = ?, "
                         "identity_memory_ids = ? "
                         "WHERE run_id = 'r10-adapter'",
                         (wrap(dict_poison), wrap(ids_poison)))
            conn.commit()
        for path in (                     "/agents/muse/card/verification",
                     "/agents/muse/handoff/latest",
                     f"/group-chats/{chat_id}/shared-context",
                     f"/group-chats/{chat_id}/collab-runs"):
            r = hub.get(path, headers=ADMIN)
            assert r.status_code == 200, (path, r.text)
            assert fffd in r.text, (path, r.text)
        r = hub.get(f"/group-chats/{chat_id}/collab-runs", headers=ADMIN)
        assert r.json()["runs"][0]["plan"] == {"note": f"x{fffd}y"}, r.text
        # Function-level sites (job / webhook / adapter render).
        from app import api_adapter
        from app.storage import job_queue
        job = job_queue.get("r10-job")
        assert job["payload"] == {"note": f"x{fffd}y"}, job
        key = storage.get_webhook_key("r10-kid")
        assert key["public_key_jwk"] == {"note": f"x{fffd}y"}, key
        with storage.connect() as conn:
            row = conn.execute(
                "SELECT * FROM adapter_runs WHERE run_id = 'r10-adapter'"
            ).fetchone()
        view = api_adapter._public_run(row)
        assert view["usage"] == {"note": f"x{fffd}y"}, view
        assert view["identity_memory_ids"] == [f"a{fffd}b"], view
        json.dumps(view, ensure_ascii=False).encode("utf-8")

    # B3: element-type poison, TEXT and BLOB class.
    element_variants = ['[1, 2]', '[null]', '[true]', '[{"x": 1}]',
                        '[["a"]]', '[1.5]', '["wuse", 1, null]']
    for raw in element_variants:
        for wrap in (lambda s: s, lambda s: s.encode()):
            with storage.connect() as conn:
                conn.execute(
                    "UPDATE blackboard_posts SET mentions_json = ? "
                    "WHERE tenant_id = 'tenant-a'", (wrap(raw),))
                conn.execute(
                    "UPDATE group_messages SET mentions = ?, "
                    "deliveries = ? WHERE chat_id = ?",
                    (wrap(raw), wrap(raw), chat_id))
                conn.commit()
            for path in ("/classroom/brief", "/blackboard",
                         f"/group-chats/{chat_id}/timeline"):
                r = hub.get(path, headers=ADMIN)
                assert r.status_code == 200, (raw, path, r.text)
            posts = storage.list_blackboard_posts("tenant-a")
            assert all(isinstance(m, str)
                       for p in posts for m in p["mentions"]), posts
            rows = storage.list_group_messages(chat_id)
            assert all(isinstance(m, str)
                       for row in rows for m in (row["mentions"] or []))
            assert all(isinstance(d, dict)
                       for row in rows for d in row["deliveries"]), rows
    # Valid mixed deliveries keep dict entries (escape-cleaned).
    with storage.connect() as conn:
        conn.execute(
            "UPDATE group_messages SET deliveries = ? WHERE chat_id = ?",
            (f'[{{"agent_id": "a{esc}b"}}, "wuse", 1]', chat_id))
        conn.commit()
    rows = storage.list_group_messages(chat_id)
    assert rows[0]["deliveries"] == [{"agent_id": f"a{fffd}b"}], rows
    r = hub.get(f"/group-chats/{chat_id}/timeline", headers=ADMIN)
    assert r.status_code == 200, r.text

    # B3 key-shape: dict elements missing consumer-indexed keys.
    for raw in ('[{"note": "x"}]', '[{"text": 7}]', '[{"text": null}]',
                '[{"text": "ok"}, {"note": 1}, "x"]'):
        for wrap in (lambda s: s, lambda s: s.encode()):
            with storage.connect() as conn:
                conn.execute(
                    "UPDATE group_shared_context SET entries_json = ? "
                    "WHERE chat_id = ?", (wrap(raw), chat_id))
                conn.commit()
            r = hub.get(f"/group-chats/{chat_id}/shared-context",
                        headers=ADMIN)
            assert r.status_code == 200, (raw, r.text)
            assert all(isinstance(e.get("text"), str)
                       for e in r.json()["entries"]), r.text
    from app.workflows import _loads, _is_artifact
    good = {"artifact_id": "a1", "link": "/x", "sha256": "s",
            "content_type": "text/plain", "total_size": 3}
    assert _loads(json.dumps([good, {"artifact_id": "a2"}, "x", 1]),
                  [], _is_artifact) == [good]
    assert _loads('[{"artifact_id": "a2"}]', [], _is_artifact) == []

    # B2: fleet state_json invalid / wrong-shape, TEXT and BLOB.
    for raw in ("not json", "{bad", "", "[1, 2]", "7", '"str"', "null",
                b"not json", b"\xff\xfe", b"[1, 2]", b""):
        with storage.connect() as conn:
            conn.execute(
                "INSERT INTO fleet_boards (tenant_id, version, "
                "state_json, updated_at) VALUES ('tenant-a', 1, ?, ?) "
                "ON CONFLICT(tenant_id) DO UPDATE SET state_json = "
                "excluded.state_json", (raw, now))
            conn.commit()
        r = hub.get("/fleet/board", headers=ADMIN)
        assert r.status_code == 200, (raw, r.text)
        assert r.json()["tasks"] == [], (raw, r.text)


