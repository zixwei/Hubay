# Part of test_quota_sync.py (sync/pick/screening core tests); exec'd into the facade
# namespace in order -- not collected standalone (no test_ prefix).
# Split move-only 2026-12-31; body below is verbatim original
# lines 79-476.
def test_sync_pick_highest_remaining(client):
    r = client.post("/dispatch/quota-sync", headers=ADMIN, json={"rows": [
        _row("fast", 0.2),
        _row("slow", 0.9),
        _row("slow", 0.5, account_ref="acc-slow-2"),
    ]})
    assert r.status_code == 200, r.text
    assert r.json() == {"synced": 3, "stale_ignored": 0,
                        "stale_synced": 0, "rejected": []}
    pick = client.get("/dispatch/quota/pick", headers=ADMIN).json()
    assert pick["auto_switch"] is False
    assert pick["pick"]["agent_id"] == "slow"
    assert pick["pick"]["remaining_ratio"] == 0.9
    # Within one agent: its fullest account wins.
    pick = client.get("/dispatch/quota/pick?agent_id=slow",
                      headers=ADMIN).json()
    assert pick["pick"]["account_ref"] == "acc-slow"


def test_quota_bonus_reorders_and_exhausted_blocks(client):
    _complete(client, "fast")
    _complete(client, "slow")
    base = dispatch_score.recommend("tenant-a", "REQUIRED")
    assert {e["agent_id"] for e in base["recommendations"]} == {
        "fast", "slow"}
    assert all(e["quota"]["status"] == "unknown"
               for e in base["recommendations"])
    # slow has far more quota: bonus lifts it above fast.
    quota_sync.sync("tenant-a", [_row("fast", 0.1), _row("slow", 1.0)])
    rec = dispatch_score.recommend("tenant-a", "REQUIRED")
    assert rec["recommendations"][0]["agent_id"] == "slow"
    top = rec["recommendations"][0]
    assert top["quota_bonus"] == 0.2
    assert top["combined_score"] == round(top["score"] + 0.2, 4)
    # fast runs dry: smart switch away, visible in blocked list.
    quota_sync.sync("tenant-a", [_row("fast", 0.0)])
    rec = dispatch_score.recommend("tenant-a", "REQUIRED")
    assert [e["agent_id"] for e in rec["recommendations"]] == ["slow"]
    assert [e["agent_id"] for e in rec["blocked_by_quota"]] == ["fast"]


def test_stale_and_reset_passed_are_neutral(client):
    _complete(client, "fast")
    quota_sync.sync("tenant-a", [_row("fast", 0.0, hours_ago=48)])
    rec = dispatch_score.recommend("tenant-a", "REQUIRED")
    entry = rec["recommendations"][0]  # stale zero does not block
    assert entry["quota"]["status"] == "stale"
    assert entry["quota"]["remaining_ratio"] is None
    assert entry["quota"]["last_remaining_ratio"] == 0.0
    assert entry["quota_bonus"] == 0.0
    # Fresh reading whose reset has since passed: remainder unknown.
    quota_sync.sync("tenant-a", [_row(
        "fast", 0.0, hours_ago=2,
        reset_at=(_now() - timedelta(hours=1)).isoformat())])
    snap = quota_sync.snapshots("tenant-a")["snapshots"][0]
    assert snap["status"] == "stale"
    assert quota_sync.pick_account("tenant-a")["pick"] is None


def test_sync_rejects_unofficial_secret_and_bad_rows(client):
    rows = [
        _row("fast", 0.5, source="reverse_engineered"),
        _row("fast", 0.5, api_key="should-not-be-here"),
        _row("ghost", 0.5),
        _row("fast", 1.5),
        _row("fast", None, remaining=10, limit=5, unit="points"),
        {"agent_id": "fast", "account_ref": "a",
         "source": "official_api",
         "observed_at": _now().isoformat()},  # no quota numbers
        _row("fast", 0.5, observed_at=(_now()
                                       + timedelta(hours=1)).isoformat()),
    ]
    out = quota_sync.sync("tenant-a", rows)
    assert out["synced"] == 0
    assert len(out["rejected"]) == len(rows)


def test_out_of_order_sync_does_not_rewind(client):
    quota_sync.sync("tenant-a", [_row("fast", 0.8, hours_ago=1)])
    out = quota_sync.sync("tenant-a", [_row("fast", 0.1, hours_ago=5)])
    assert out["stale_ignored"] == 1
    snap = quota_sync.snapshots("tenant-a")["snapshots"][0]
    assert snap["remaining_ratio"] == 0.8


def test_amounts_derive_ratio_and_tenant_isolation(client):
    out = quota_sync.sync("tenant-a", [_row(
        "fast", None, remaining=30, limit=40, unit="points")])
    assert out["synced"] == 1
    snap = quota_sync.snapshots("tenant-a")["snapshots"][0]
    assert snap["remaining_ratio"] == 0.75
    assert quota_sync.snapshots("tenant-b")["snapshots"] == []
    r = client.get("/dispatch/quota", headers=ADMIN_B)
    assert r.json()["snapshots"] == []


def test_agent_key_cannot_sync_quota(client):
    r = client.post("/dispatch/quota-sync", headers=AGENT,
                    json={"rows": [_row("fast", 1.0)]})
    assert r.status_code == 403, r.text


def test_rows_shape_matrix_never_silently_succeeds(client):
    # B2: absent/falsy/non-list rows and the snapshots export shape
    # are visible rejections; only explicit [] syncs zero cleanly.
    for body in ({}, {"rows": ""}, {"rows": 0}, {"rows": False},
                 {"rows": {}}, {"rows": "x"}, {"rows": None},
                 {"snapshots": [_row("fast", 0.5)]}):
        r = client.post("/dispatch/quota-sync", headers=ADMIN,
                        json=body)
        assert r.status_code == 200, (body, r.text)
        out = r.json()
        assert out["synced"] == 0 and out["rejected"], (body, out)
    r = client.post("/dispatch/quota-sync", headers=ADMIN,
                    json={"rows": []})
    assert r.json() == {"synced": 0, "stale_ignored": 0,
                        "stale_synced": 0, "rejected": []}
    assert quota_sync.sync("tenant-a", None)["rejected"]


def test_concurrent_sync_never_rewinds(client):
    # B1: racing newer/older syncs for one account always keep the
    # newer observed snapshot.
    import threading

    for trial in range(20):
        account = f"acc-race-{trial}"
        newer = _row("fast", 0.8, hours_ago=1, account_ref=account)
        older = _row("fast", 0.1, hours_ago=5, account_ref=account)
        barrier = threading.Barrier(2)

        def run(row):
            barrier.wait()
            quota_sync.sync("tenant-a", [row])

        threads = [threading.Thread(target=run, args=(r,))
                   for r in (newer, older)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        snap = [s for s in quota_sync.snapshots("tenant-a")["snapshots"]
                if s["account_ref"] == account][0]
        assert snap["remaining_ratio"] == 0.8, (trial, snap)


def test_equal_observed_at_last_writer_wins(client):
    observed = (_now() - timedelta(hours=1)).isoformat()
    quota_sync.sync("tenant-a", [_row("fast", 0.8,
                                      observed_at=observed)])
    out = quota_sync.sync("tenant-a", [_row("fast", 0.5,
                                            observed_at=observed)])
    assert out["synced"] == 1 and out["stale_ignored"] == 0
    snap = quota_sync.snapshots("tenant-a")["snapshots"][0]
    assert snap["remaining_ratio"] == 0.5


def _insert_raw(account_ref, ratio, remaining=None, limit=None,
                observed=None, reset=None):
    with storage.connect() as conn:
        quota_sync.ensure_table(conn)
        conn.execute(
            "INSERT OR REPLACE INTO quota_snapshots (tenant_id,"
            " agent_id, account_ref, provider, source, remaining,"
            " quota_limit, remaining_ratio, unit, reset_at,"
            " observed_at, synced_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            ("tenant-a", "fast", account_ref, "example",
             "official_api", remaining, limit, ratio, "points",
             reset, observed or _now().isoformat(),
             _now().isoformat()))
        conn.commit()


def test_bad_stored_values_fail_closed(client):
    # B3: text/Inf/out-of-range ratios and bad amounts written
    # directly to the DB never 500, never read fresh/pickable.
    _complete(client, "fast")
    _insert_raw("acc-text", "abc")
    _insert_raw("acc-inf", float("inf"))
    _insert_raw("acc-over", 5.0)
    _insert_raw("acc-amount", 0.5, remaining="lots", limit=10)
    _insert_raw("acc-reset", 0.5, reset="not-a-time")
    r = client.get("/dispatch/quota", headers=ADMIN)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["degraded"] is True and body["degraded_count"] == 5
    for snap in body["snapshots"]:
        assert snap["status"] == "unknown", snap
        assert snap["degraded"] is True and snap["error"]
        assert snap["remaining_ratio"] is None
        assert snap["last_remaining_ratio"] is None
    pick = client.get("/dispatch/quota/pick", headers=ADMIN)
    assert pick.status_code == 200, pick.text
    assert pick.json()["pick"] is None
    assert pick.json()["degraded"] is True
    rec = dispatch_score.recommend("tenant-a", "REQUIRED")
    assert rec["quota_degraded"] is True and rec["quota_error"]
    entry = rec["recommendations"][0]
    assert entry["agent_id"] == "fast"
    assert entry["quota"]["status"] == "unknown"
    assert entry["quota_bonus"] == 0.0
    assert rec["blocked_by_quota"] == []


def test_recommend_surfaces_quota_lookup_failure(client, monkeypatch):
    _complete(client, "fast")
    quota_sync.sync("tenant-a", [_row("fast", 0.0)])

    def boom(tenant_id, now=None):
        raise RuntimeError("db gone")

    monkeypatch.setattr(quota_sync, "best_by_agent", boom)
    rec = dispatch_score.recommend("tenant-a", "REQUIRED")
    assert rec["quota_degraded"] is True
    assert "RuntimeError" in rec["quota_error"]
    entry = rec["recommendations"][0]
    assert entry["quota"]["status"] == "unknown"
    assert entry["quota"]["degraded"] is True
    assert entry["quota_bonus"] == 0.0


def test_secret_screening_recursive_and_values(client):
    # B4: nested keys, separator variants, bearer/private/session
    # spellings, and secret-shaped stored values are all refused.
    rows = [
        _row("fast", 0.5, meta={"api_key": "x"}),
        _row("fast", 0.5, meta={"nested": [{"x-api-key": "x"}]}),
        _row("fast", 0.5, bearer="x"),
        _row("fast", 0.5, private_key="x"),
        _row("fast", 0.5, session_id="x"),
        _row("fast", 0.5, **{"x-api-key": "x"}),
        _row("fast", 0.5, account_ref="sk-live-1234567890abcdef"),
        _row("fast", 0.5, account_ref="a" * 40),
        _row("fast", 0.5, account_ref="0123456789abcdef" * 4),
        _row("fast", 0.5, provider="Bearer abc12345"),
        _row("fast", 0.5, remaining=5, limit=10, unit="api_key=xyz"),
    ]
    out = quota_sync.sync("tenant-a", rows)
    assert out["synced"] == 0, out
    assert len(out["rejected"]) == len(rows), out
    # v2.6.1 ruling 2: extra-field values are not scanned, not
    # stored, not echoed -- a strong shape in a note syncs and
    # never appears in the snapshot projection.
    out = quota_sync.sync("tenant-a", [_row(
        "fast", 0.5, account_ref="acc-note",
        note="ghp_" + "A" * 30)])
    assert out["synced"] == 1, out
    assert "ghp_" not in json.dumps(
        quota_sync.snapshots("tenant-a"))
    # A plain UUID account_ref is an identifier, not a secret.
    out = quota_sync.sync("tenant-a", [_row(
        "fast", 0.5,
        account_ref="123e4567-e89b-12d3-a456-426614174000")])
    assert out["synced"] == 1, out


def test_pick_tie_breaks_by_reset_instant(client):
    # M1: 2026-12-18T00:00+09:00 is the earlier instant even though
    # its raw string sorts after 2026-12-17T20:00Z. Observed times
    # are pinned before both resets; read at a fixed now.
    observed = "2026-12-17T10:00:00+00:00"
    quota_sync.sync("tenant-a", [
        _row("fast", 0.5, account_ref="acc-later",
             observed_at=observed, reset_at="2026-12-17T20:00:00Z"),
        _row("fast", 0.5, account_ref="acc-earlier",
             observed_at=observed,
             reset_at="2026-12-18T00:00:00+09:00"),
    ], now=datetime(2026, 12, 17, 12, tzinfo=timezone.utc))
    pick = quota_sync.pick_account(
        "tenant-a", agent_id="fast",
        now=datetime(2026, 12, 17, 12, tzinfo=timezone.utc))
    assert pick["pick"]["account_ref"] == "acc-earlier"
    # M7: best_by_agent uses the same tie order as pick.
    best = quota_sync.best_by_agent(
        "tenant-a",
        now=datetime(2026, 12, 17, 12, tzinfo=timezone.utc))
    assert best["fast"]["account_ref"] == "acc-earlier"


def test_tiny_remainder_is_not_exhausted(client):
    # M2: remaining=1 of limit=1e15 keeps full ratio precision.
    out = quota_sync.sync("tenant-a", [_row(
        "fast", None, remaining=1, limit=10 ** 15, unit="points")])
    assert out["synced"] == 1, out
    snap = quota_sync.snapshots("tenant-a")["snapshots"][0]
    assert snap["status"] == "fresh", snap
    assert snap["remaining"] == 1.0
    assert 0 < snap["remaining_ratio"] < 1e-12


def test_pick_nonexistent_agent_and_ancient_stale_flag(client):
    # M4: nonexistent agent is distinct from no-quota.
    pick = quota_sync.pick_account("tenant-a", agent_id="ghost")
    assert pick["pick"] is None and pick["agent_exists"] is False
    assert pick["error"]
    pick = quota_sync.pick_account("tenant-a", agent_id="fast")
    assert pick["pick"] is None and pick["agent_exists"] is True
    assert pick["error"] is None
    # M5: an ancient snapshot syncs but is flagged stale_synced.
    out = quota_sync.sync("tenant-a", [_row("fast", 0.9,
                                            hours_ago=24 * 30)])
    assert out["synced"] == 1 and out["stale_synced"] == 1
    snap = quota_sync.snapshots("tenant-a")["snapshots"][0]
    assert snap["status"] == "stale"


def test_naive_timestamp_read_as_utc(client):
    # M3 (documented): naive observed_at is interpreted as UTC.
    naive = (_now() - timedelta(hours=1)).replace(
        tzinfo=None).isoformat()
    out = quota_sync.sync("tenant-a", [_row("fast", 0.5,
                                            observed_at=naive)])
    assert out["synced"] == 1, out
    snap = quota_sync.snapshots("tenant-a")["snapshots"][0]
    assert snap["status"] == "fresh"
    assert snap["observed_at"].endswith("+00:00")


def test_secret_screening_aliases_aws_infix_and_json(client):
    # Credential-alias field names refuse at any depth (key scan
    # retained); AWS ASIA ids refuse in provider (strong shape)
    # and as account_ref (format gate: uppercase). Infix subject
    # segments in a slug account_ref are format-legal now
    # (v2.6.1: account_ref refuses only format/N1), and
    # extra-field values are not scanned (ruling 2).
    rows = [
        _row("fast", 0.5, pwd="hunter2"),
        _row("fast", 0.5, passphrase="hunter2"),
        _row("fast", 0.5, key="hunter2"),
        _row("fast", 0.5, meta={"pwd": "hunter2"}),
        _row("fast", 0.5, meta={"nested": [{"key": "hunter2"}]}),
        _row("fast", 0.5, account_ref="ASIA1234567890ABCDEF"),
        _row("fast", 0.5, provider="ASIA1234567890ABCDEF"),
        _row("fast", 0.5, provider="my-token-12345678"),
    ]
    out = quota_sync.sync("tenant-a", rows)
    assert out["synced"] == 0, out
    assert len(out["rejected"]) == len(rows), out
    # Slug refs with descriptive subject segments sync cleanly;
    # author/monkey extra fields are benign keys.
    for ref in ("my-token-value-12345678", "prod-secret-12345678",
                "acct-apikey-12345678", "prod-secret-abcdefgh",
                "secret-manager",
                "primary-production-account-01"):
        out = quota_sync.sync("tenant-a", [_row(
            "fast", 0.5, author="team-alpha", monkey="see-no-evil",
            account_ref=ref,
            note='{"password": "hunter2"}')])
        assert out["synced"] == 1, (ref, out)
    assert "hunter2" not in json.dumps(
        quota_sync.snapshots("tenant-a"))


def test_stored_secret_shaped_ref_redacted_on_read(client):
    # M3: pre-fix/direct-DB secret-shaped stored refs read back
    # degraded + redacted, never echoed, never pickable.
    _insert_raw("sk-live-1234567890abcdef", 0.5)
    _insert_raw("ASIA1234567890ABCDEF", 0.5)
    r = client.get("/dispatch/quota", headers=ADMIN)
    assert r.status_code == 200, r.text
    assert "sk-live-1234567890abcdef" not in r.text
    assert "ASIA1234567890ABCDEF" not in r.text
    body = r.json()
    assert body["degraded"] is True and body["degraded_count"] == 2
    for snap in body["snapshots"]:
        assert snap["status"] == "unknown", snap
        assert snap["degraded"] is True and snap["error"]
        assert snap["account_ref"] == "[redacted]", snap
        assert snap["remaining_ratio"] is None
    pick = client.get("/dispatch/quota/pick", headers=ADMIN)
    assert pick.status_code == 200, pick.text
    assert pick.json()["pick"] is None
    assert pick.json()["degraded"] is True


def test_amount_ratio_display_consistency(client):
    # M4: displayed ratio agrees with the amounts.
    _insert_raw("acc-zero", 0.5, remaining=0, limit=None)
    _insert_raw("acc-tiny", 0.0, remaining=1, limit=10 ** 15)
    _insert_raw("acc-unknown-mag", 0.0, remaining=5, limit=None)
    snaps = {s["account_ref"]: s
             for s in quota_sync.snapshots("tenant-a")["snapshots"]}
    assert snaps["acc-zero"]["status"] == "exhausted"
    assert snaps["acc-zero"]["remaining_ratio"] == 0.0
    assert snaps["acc-tiny"]["status"] == "fresh"
    assert snaps["acc-tiny"]["remaining_ratio"] == 1e-15
    # Positive remainder, stored ratio 0, no limit: magnitude is
    # unknown (null), still fresh/pickable, never a false 0.0.
    assert snaps["acc-unknown-mag"]["status"] == "fresh"
    assert snaps["acc-unknown-mag"]["remaining_ratio"] is None
    pick = quota_sync.pick_account("tenant-a", agent_id="fast")
    assert pick["pick"]["account_ref"] == "acc-tiny"
    assert {c["account_ref"] for c in pick["candidates"]} == {
        "acc-tiny", "acc-unknown-mag"}
    best = quota_sync.best_by_agent("tenant-a")
    assert best["fast"]["status"] == "fresh"


