def test_round11_nonfinite_inner_poison_workflow_matrix(hub):
    # PR310 round 11 (wuse B1-R1/B3-R1/B3-R2): non-finite numerics
    # must degrade in the loader pipeline (render 500 class);
    # acceptance.artifact_shas inner list[str]; workflow definition
    # snapshot inner shape validated/normalized with template
    # fallback + degraded view. Legitimate baseline zero false blocks.
    import copy
    import math

    from app import workflows as wf
    from app.messaging import clean_surrogates_deep, loads_stored_json

    def renderable(value):
        # Starlette JSONResponse uses allow_nan=False.
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        return value

    # --- B1-R1 loader unit: literals, overflow, nesting, bytes,
    # already-parsed, poisoned default, top-level, element lists.
    for raw, expected in (
            ('{"a": NaN}', {"a": None}),
            ('{"a": Infinity}', {"a": None}),
            ('{"a": -Infinity}', {"a": None}),
            ('{"a": 1e999}', {"a": None}),
            ('{"a": -1e999}', {"a": None}),
            ('{"a": {"b": -Infinity}}', {"a": {"b": None}}),
            ('{"a": [1, NaN, {"b": Infinity}]}',
             {"a": [1, None, {"b": None}]})):
        assert renderable(loads_stored_json(raw, {})) == expected, raw
        assert renderable(loads_stored_json(raw.encode(), {})) == expected, raw
    for raw in ('[NaN]', '[Infinity, 1]', '[1e999]'):
        got = renderable(loads_stored_json(raw, []))
        assert got[0] is None, raw
        assert renderable(loads_stored_json(raw.encode(), []))[0] is None, raw
    assert loads_stored_json('NaN', None) is None
    assert loads_stored_json('Infinity', {}) == {}
    assert loads_stored_json({"a": float("nan")}, {}) == {"a": None}
    assert loads_stored_json([float("inf"), 1], []) == [None, 1]
    assert loads_stored_json("not json", {"a": float("-inf")}) == {"a": None}
    assert clean_surrogates_deep({"a": [float("nan")]}) == {"a": [None]}
    # Finite baseline untouched (incl. extremes and -0.0 sign).
    baseline = {"a": 1e308, "b": -0.0, "c": 7, "d": "中文", "e": [1.5, True, None]}
    got = loads_stored_json(json.dumps(baseline), {})
    assert got == baseline and math.copysign(1, got["b"]) == -1, got
    assert loads_stored_json(baseline, {}) == baseline
    # Same-class copies: mcp_policy + octopus fleet models pipelines.
    assert mcp_policy.clean_surrogates_deep({"a": float("nan")}) == {"a": None}
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
    from octopus.fleet.models import clean_surrogates_deep as fleet_clean
    assert fleet_clean({"a": [float("inf")]}) == {"a": [None]}
    assert fleet_clean(baseline) == baseline

    # --- B1-R1 endpoint-confirmed sites, TEXT + BLOB.
    now = datetime.now(timezone.utc).isoformat()
    gc = hub.post("/group-chats", headers=ADMIN, json={
        "name": "r11-room", "agent_ids": ["muse", "wuse"],
        "client_idempotency_key": "gc-r11-1"})
    assert gc.status_code == 200, gc.text
    chat_id = gc.json()["chat_id"]
    r = hub.get(f"/group-chats/{chat_id}/collab-runs", headers=ADMIN)
    assert r.status_code == 200, r.text  # lazily creates collab tables
    with storage.connect() as conn:
        conn.execute(
            "INSERT INTO agent_cards (agent_id, tenant_id, card_json, "
            "verification_state, created_at, updated_at) VALUES "
            "('muse', 'tenant-a', '{}', 'VERIFIED', ?, ?)", (now, now))
        conn.execute(
            "INSERT INTO group_collab_runs (run_id, chat_id, tenant_id, "
            "mode, status, goal, plan_json, client_idempotency_key, "
            "created_at, updated_at) VALUES ('r11-run', ?, 'tenant-a', "
            "'parallel', 'done', 'g', '{}', 'r11-run-key', ?, ?)",
            (chat_id, now, now))
        conn.commit()
    for raw in ('{"note": NaN}', '{"n": Infinity}', '{"n": 1e999}',
                '{"a": {"b": -Infinity}}'):
        for wrap in (lambda s: s, lambda s: s.encode()):
            with storage.connect() as conn:
                conn.execute("UPDATE agent_cards SET card_json = ? "
                             "WHERE agent_id = 'muse'", (wrap(raw),))
                conn.execute("UPDATE group_collab_runs SET plan_json = ? "
                             "WHERE run_id = 'r11-run'", (wrap(raw),))
                conn.commit()
            for path in ("/agents/muse/card/verification",
                         f"/group-chats/{chat_id}/collab-runs"):
                r = hub.get(path, headers=ADMIN)
                assert r.status_code == 200, (raw, path, r.text)
                renderable(r.json())
    # Fleet board inner non-finite (state_json dict-inner sibling).
    for raw in ('{"tasks": [], "seq": NaN}', '{"tasks": [{"id": "t", "priority": Infinity}]}'):
        with storage.connect() as conn:
            conn.execute(
                "INSERT INTO fleet_boards (tenant_id, version, "
                "state_json, updated_at) VALUES ('tenant-a', 1, ?, ?) "
                "ON CONFLICT(tenant_id) DO UPDATE SET state_json = "
                "excluded.state_json", (raw, now))
            conn.commit()
        r = hub.get("/fleet/board", headers=ADMIN)
        assert r.status_code == 200, (raw, r.text)
        renderable(r.json())

    # --- B3-R1 acceptance inner artifact_shas (+ siblings).
    for raw, expected in (
            ('{"artifact_shas": 123}', []),
            ('{"artifact_shas": [1, "a"]}', ["a"]),
            ('{"artifact_shas": "abc"}', []),
            ('{"artifact_shas": {"a": 1}}', []),
            ('{"artifact_shas": [["a"], null, true, "b"]}', ["b"]),
            ('{"artifact_shas": ["a", "b"]}', ["a", "b"]),
            ('{}', []), ('{"artifact_shas": null}', [])):
        assert wf._loads_acceptance(raw)["artifact_shas"] == expected, raw
        assert wf._loads_acceptance(raw.encode())["artifact_shas"] == expected, raw
    poisoned = wf._loads_acceptance(
        '{"artifact_shas": 123, "problems": 7, "checklist": "x", "review": [1]}')
    assert poisoned["problems"] == [] and poisoned["checklist"] == []
    assert poisoned["review"] == {}
    # _evaluate path (attempt>1, verified artifacts): poisoned
    # previous shas must not TypeError in sorted(previous).
    step_def = wf._normalize_workflow(copy.deepcopy(wf.TEMPLATES[0]))["steps"][0]
    for raw in ('{"artifact_shas": 123}', '{"artifact_shas": [1, "a"]}',
                '{"artifact_shas": "abc"}', '{"artifact_shas": {"x": 1}}'):
        step = {"attempt": 2, "acceptance": raw}
        task = {"task_id": "t-r11", "agent_id": "muse",
                "report_message_id": None}
        result, verified = wf._evaluate(step, step_def, task)
        assert isinstance(result["artifact_shas"], list), raw
        renderable(result)

    # --- B3-R2 workflow definition snapshot inner shape.
    good_step = {"order": 1, "name": "s", "role": "researcher",
                 "input_from": "user_input",
                 "prompt_template": "目标：{user_input}",
                 "acceptance": {"artifact_required": True,
                                "checklist": ["c"], "reviewer": "reviewer"},
                 "retry_max": 1,
                 "budget_guard": {"task_class": "NON_ESSENTIAL",
                                  "cost_cents": 0, "paid": False},
                 "on_fail": "retry"}
    def snap(**step_over):
        step = copy.deepcopy(good_step)
        step.update(step_over)
        return {"id": "pilot-research-produce", "name": "snap",
                "version": 1, "steps": [step]}

    # Structural poison -> None (fallback), field poison -> repaired.
    assert wf._normalize_workflow({"steps": "abc"}) is None
    assert wf._normalize_workflow({"steps": []}) is None
    assert wf._normalize_workflow({"steps": ["abc"]}) is None
    assert wf._normalize_workflow({"steps": [dict(good_step, role=None)]}) is None
    for missing in ("role", "prompt_template"):
        step = {k: v for k, v in good_step.items() if k != missing}
        assert wf._normalize_workflow({"steps": [step]}) is None, missing
    for missing in ("on_fail", "input_from", "retry_max", "acceptance",
                    "budget_guard", "name", "order"):
        step = {k: v for k, v in good_step.items() if k != missing}
        normalized = wf._normalize_workflow({"steps": [step]})
        assert normalized is not None, missing
        assert wf._max_attempts(normalized["steps"][0]) >= 1
        assert wf._roles(normalized), missing
    for retry, expected_max in (("x", 2), (-3, 1), (1.9, 2), (99, 2),
                                (None, 2), (True, 2), ({"a": 1}, 2), ("0", 1)):
        normalized = wf._normalize_workflow(snap(retry_max=retry))
        assert wf._max_attempts(normalized["steps"][0]) == expected_max, retry
    for acceptance in ("x", [1], 123, {"checklist": "abc", "reviewer": 7},
                       {"checklist": [1, "ok"], "reviewer": None}):
        normalized = wf._normalize_workflow(snap(acceptance=acceptance))
        assert normalized is not None, acceptance
        wf._reviewer_role(normalized["steps"][0])  # never raises
    assert wf._reviewer_role({"acceptance": "x"}) is None
    assert wf._max_attempts({"on_fail": "retry", "retry_max": "x"}) == 2
    assert wf._max_attempts(None) == 1 and wf._roles(None) == []
    # Legitimate templates: normalized steps keep role/prompt/checklist.
    for template in wf.TEMPLATES:
        normalized = wf._normalize_workflow(copy.deepcopy(template))
        assert [s["role"] for s in normalized["steps"]] == \
            [s["role"] for s in template["steps"]]
        assert [s["acceptance"]["checklist"] for s in normalized["steps"]] == \
            [s["acceptance"]["checklist"] for s in template["steps"]]

    # Run view: poisoned snapshot falls back to built-in template;
    # unknown workflow + empty-steps snapshot degrades, never 500.
    with storage.connect() as conn:
        conn.execute(
            "INSERT INTO workflow_runs (run_id, tenant_id, workflow_id, "
            "workflow_version, goal, bindings, status, current_step_index, "
            "created_by, client_idempotency_key, created_at, updated_at, "
            "definition) VALUES ('r11-wf', 'tenant-a', "
            "'pilot-research-produce', 1, 'g', '{}', 'failed', 0, '', "
            "'r11-wf-key', ?, ?, '{}')", (now, now))
        conn.execute(
            "INSERT INTO workflow_steps (run_id, step_order, name, role, "
            "agent_id, status, attempt, acceptance, artifacts, updated_at) "
            "VALUES ('r11-wf', 1, '研究', 'researcher', 'muse', 'failed', "
            "2, '{}', '[]', ?)", (now,))
        conn.commit()
    definitions = [
        '{"steps": "abc"}',
        '{"steps": []}',
        json.dumps({"steps": [{k: v for k, v in good_step.items()
                               if k != "role"}]}),
        json.dumps(snap(retry_max="x")),
        json.dumps(snap(retry_max=-1)),
        json.dumps(snap(acceptance="poison")),
        '{"steps": [{"role": "researcher", "prompt_template": "p", "retry_max": NaN}]}',
    ]
    for definition in definitions:
        for wrap in (lambda s: s, lambda s: s.encode()):
            with storage.connect() as conn:
                conn.execute("UPDATE workflow_runs SET definition = ?, "
                             "bindings = ? WHERE run_id = 'r11-wf'",
                             (wrap(definition),
                              '{"researcher": {"x": 1}, "reviewer": "wuse"}'))
                conn.execute("UPDATE workflow_steps SET acceptance = ? "
                             "WHERE run_id = 'r11-wf'",
                             ('{"artifact_shas": [1, "a"], "problems": 7}',))
                conn.commit()
            r = hub.get("/workflow-runs/r11-wf", headers=ADMIN)
            assert r.status_code == 200, (definition, r.text)
            body = renderable(r.json())
            assert body["steps"][0]["acceptance"]["artifact_shas"] == ["a"], body
            assert body["agents"] == {"reviewer": "wuse"}, body
            r = hub.get("/workflow-runs", headers=ADMIN)
            assert r.status_code == 200, r.text
            renderable(r.json())
    # Unknown workflow, no template to fall back to: degraded view.
    with storage.connect() as conn:
        conn.execute("UPDATE workflow_runs SET workflow_id = 'gone', "
                     "definition = ? WHERE run_id = 'r11-wf'",
                     ('{"steps": []}',))
        conn.commit()
    r = hub.get("/workflow-runs/r11-wf", headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["steps"][0]["max_attempts"] >= 1, r.text
    # advance/reconcile on poisoned definition: no-op, never 500.
    r = hub.post("/workflow-runs/r11-wf/reconcile", headers=ADMIN, json={})
    assert r.status_code == 200, r.text
    # Poisoned stored template: not listed, get -> 404, list renders.
    with storage.connect() as conn:
        conn.execute(
            "INSERT INTO workflow_templates (template_id, tenant_id, name, "
            "definition, created_by, created_at, updated_at) VALUES "
            "('r11-bad', 'tenant-a', 'bad', ?, '', ?, ?)",
            ('{"id": "r11-bad", "name": "bad", "steps": "abc"}', now, now))
        conn.commit()
    r = hub.get("/workflows", headers=ADMIN)
    assert r.status_code == 200, r.text
    assert all(t.get("id") != "r11-bad" for t in r.json()), r.text
    renderable(r.json())
    r = hub.get("/workflows/r11-bad", headers=ADMIN)
    assert r.status_code == 404, r.text
    r = hub.get("/workflows/pilot-research-produce", headers=ADMIN)
    assert r.status_code == 200, r.text
    assert r.json()["steps"][0]["role"] == "researcher", r.text


def test_round12_artifact_numeric_bound_matrix(hub):
    # PR310 round 12 (wuse B1-R2): _is_artifact called
    # math.isfinite on an int total_size; a 401-digit int raised
    # OverflowError inside the loader predicate and
    # GET /workflow-runs/{id} 500ed. Magnitude bound (0..10**18)
    # now precedes isfinite (dispatch_score._duration_ok paradigm)
    # and the loader predicate fails closed. B1-R1/B3 keep-items
    # regressed below; legitimate baseline zero false blocks.
    import copy
    import math

    from app import workflows as wf
    from app.dispatch_score import _duration_ok
    from app.messaging import loads_stored_json

    def artifact(size, **over):
        item = {"artifact_id": "a1", "link": "/x", "sha256": "s",
                "content_type": "text/plain", "total_size": size}
        item.update(over)
        return item

    good = artifact(3)
    # Legitimate sizes keep (incl. both bounds and -0.0).
    for size in (0, 3, 10 ** 18, 1e18, 0.0, -0.0, 1.5):
        assert wf._is_artifact(artifact(size)), size
    # Poison sizes drop: huge int (401-digit / 10**400), negative,
    # finite-but-over-bound float, non-finite, str/bool/null/shape.
    bad_sizes = (int("9" * 401), 10 ** 400, -(10 ** 400), -1, -0.5,
                 10 ** 18 + 1, 1e308, 1e19, float("nan"), float("inf"),
                 float("-inf"), "3", True, False, None, [], {})
    for size in bad_sizes:
        assert not wf._is_artifact(artifact(size)), repr(size)[:40]
        # TEXT + BLOB + already-parsed: bad element dropped, the
        # legitimate sibling survives, never raises.
        raw = json.dumps([good, artifact(size)])
        assert wf._loads(raw, [], wf._is_artifact) == [good], raw[:80]
        assert wf._loads(raw.encode(), [], wf._is_artifact) == [good]
        assert wf._loads([good, artifact(size)], [],
                         wf._is_artifact) == [good]
    # Sibling string fields stay type-checked (B3-R1 keep-item).
    for over in ({"link": {"x": 1}}, {"sha256": 7},
                 {"artifact_id": None}, {"content_type": ["t"]}):
        assert not wf._is_artifact(artifact(3, **over)), over
    assert not wf._is_artifact({"artifact_id": "a2"})
    assert not wf._is_artifact("x") and not wf._is_artifact(None)

    # Loader predicate fail-closed: a raising predicate drops that
    # element only; an always-raising predicate drops all; TEXT,
    # BLOB and already-parsed forms alike.
    def flaky(item):
        if item == 2:
            raise OverflowError("int too large to convert to float")
        return True

    def always(item):
        raise ValueError("poison")

    for value in ("[1, 2, 3]", b"[1, 2, 3]", [1, 2, 3]):
        assert loads_stored_json(value, [], flaky) == [1, 3], value
        assert loads_stored_json(value, [], always) == [], value

    # Sibling numeric fields / isfinite call-site audit outcomes:
    # every other site is float-only or magnitude-bounded first.
    assert wf._safe_int(10 ** 400, 7, 0, 10 ** 9) == 10 ** 9
    assert wf._safe_int(-(10 ** 400), 7, 0, 10 ** 9) == 0
    assert wf._safe_int("9" * 401, 7, 0, 10 ** 9) == 10 ** 9
    assert wf._safe_int("9" * 5000, 7, 0, 10 ** 9) == 7
    assert wf._safe_int(float("nan"), 7) == 7
    assert wf._safe_int(float("inf"), 7) == 7
    assert wf._max_attempts({"on_fail": "retry",
                             "retry_max": 10 ** 400}) >= 1
    assert not _duration_ok(10 ** 400) and not _duration_ok(1e308)
    assert not _duration_ok(-1) and not _duration_ok(float("nan"))
    assert _duration_ok(0) and _duration_ok(60)

    # B1-R1 keep-item: generic loader still degrades non-finite
    # floats and leaves a finite 1e308 baseline untouched (the
    # 10**18 bound is artifact-specific, not loader-wide).
    assert loads_stored_json('{"a": NaN}', {}) == {"a": None}
    assert loads_stored_json(b'{"a": Infinity}', {}) == {"a": None}
    assert loads_stored_json({"a": 1e308}, {}) == {"a": 1e308}
    # B3 keep-items: acceptance single gate + definition single gate.
    assert wf._loads_acceptance(
        '{"artifact_shas": [1, "a"]}')["artifact_shas"] == ["a"]
    assert wf._loads_acceptance(
        b'{"artifact_shas": 123}')["artifact_shas"] == []
    assert wf._normalize_workflow({"steps": "abc"}) is None
    normalized = wf._normalize_workflow(copy.deepcopy(wf.TEMPLATES[0]))
    assert [s["role"] for s in normalized["steps"]] == \
        [s["role"] for s in wf.TEMPLATES[0]["steps"]]

    # _render_body previous-artifacts path (same loader+predicate).
    poisoned_prev = json.dumps([good, artifact(int("9" * 401),
                                               link="/bad")])
    body = wf._render_body(
        {"goal": "g", "run_id": "r12"}, {"name": "wf"},
        [{"artifacts": poisoned_prev},
         {"artifacts": "[]", "step_order": 2, "failure_reason": None}],
        {"step_order": 2, "name": "s2", "failure_reason": None},
        {"input_from": "previous_artifact",
         "prompt_template": "{previous_artifacts}",
         "on_fail": "retry", "retry_max": 1},
        1)
    assert "/x" in body and "/bad" not in body, body

    # Endpoint: run view + list render 200 with poisoned artifacts
    # column, TEXT and BLOB storage class; good artifact survives.
    now = datetime.now(timezone.utc).isoformat()
    with storage.connect() as conn:
        conn.execute(
            "INSERT INTO workflow_runs (run_id, tenant_id, workflow_id, "
            "workflow_version, goal, bindings, status, "
            "current_step_index, created_by, client_idempotency_key, "
            "created_at, updated_at, definition) VALUES ('r12-wf', "
            "'tenant-a', 'pilot-research-produce', 1, 'g', '{}', "
            "'failed', 0, '', 'r12-wf-key', ?, ?, '{}')", (now, now))
        conn.execute(
            "INSERT INTO workflow_steps (run_id, step_order, name, "
            "role, agent_id, status, attempt, acceptance, artifacts, "
            "updated_at) VALUES ('r12-wf', 1, '研究', 'researcher', "
            "'muse', 'failed', 2, '{}', '[]', ?)", (now,))
        conn.commit()
    for size in (int("9" * 401), 10 ** 400, -1, 1e308):
        raw = json.dumps([good, artifact(size, link="/bad")])
        for wrap in (lambda s: s, lambda s: s.encode()):
            with storage.connect() as conn:
                conn.execute(
                    "UPDATE workflow_steps SET artifacts = ? "
                    "WHERE run_id = 'r12-wf'", (wrap(raw),))
                conn.commit()
            r = hub.get("/workflow-runs/r12-wf", headers=ADMIN)
            assert r.status_code == 200, (size, r.text)
            assert r.json()["steps"][0]["artifacts"] == [good], r.text
            r = hub.get("/workflow-runs", headers=ADMIN)
            assert r.status_code == 200, r.text
    # NaN/Infinity literals in the artifacts column (B1-R1 shape).
    for literal in ("NaN", "Infinity", "-Infinity", "1e999"):
        raw = ('[{"artifact_id": "a1", "link": "/x", "sha256": "s", '
               '"content_type": "text/plain", "total_size": 3}, '
               '{"artifact_id": "a2", "link": "/bad", "sha256": "s", '
               '"content_type": "text/plain", "total_size": '
               + literal + '}]')
        for wrap in (lambda s: s, lambda s: s.encode()):
            with storage.connect() as conn:
                conn.execute(
                    "UPDATE workflow_steps SET artifacts = ? "
                    "WHERE run_id = 'r12-wf'", (wrap(raw),))
                conn.commit()
            r = hub.get("/workflow-runs/r12-wf", headers=ADMIN)
            assert r.status_code == 200, (literal, r.text)
            assert r.json()["steps"][0]["artifacts"] == [good], r.text
