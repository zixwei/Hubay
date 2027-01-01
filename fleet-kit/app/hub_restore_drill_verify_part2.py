def _shared_files_ok(exp, got):
    if not isinstance(exp, list) or not isinstance(got, list):
        return False, "shared_files must be a list in manifest and on restore"
    def norm(items):
        out = {}
        for it in items:
            if not isinstance(it, dict) or set(it) != {"path", "sha256"}:
                return None
            norm_path = _normalize_rel_path(it["path"])
            if norm_path is None or norm_path in out:
                return None  # duplicate/traversal must not overwrite a hash
            out[norm_path] = it["sha256"]
        return out
    e, g = norm(exp), norm(got)
    if e is None or g is None:
        return False, ("shared_files entries must be unique relative "
                       "{path, sha256} (hashless/duplicate/traversal "
                       "entries unverifiable)")
    bad = [p for p, h in list(e.items()) + list(g.items()) if not is_sha256(h)]
    diff = sorted(p for p in set(e) | set(g) if e.get(p) != g.get(p))
    if bad or diff:
        return False, f"shared-files mismatch: {diff}; bad hash format: {bad}"
    return True, f"{len(e)} shared files match manifest list+hashes"


# ---------------------------------------------------------------- sampling
def sample_tasks(backup_tasks, restored_tasks, seed, sample_size=SAMPLE_SIZE,
                 fields=SAMPLE_FIELDS):
    """Fixed-seed sample of exactly 20 (population <20: take all).

    B3: ``sample_size`` is pinned -- a parameter must not shrink (or
    enlarge) the fixed sample; empty population is vacuous and FAILs.
    Every sampled field must be present on BOTH the backup and the
    restored row before comparison; missing-on-both-sides is a diff,
    never vacuous equality. Any difference fails the whole drill;
    never resample. Evidence records task id + field names only.
    Malformed inputs return a FAIL verdict, never crash (B6).
    """
    fields_ok = (isinstance(fields, (list, tuple))
                 and list(fields) == list(SAMPLE_FIELDS))
    checks, ev = [], {"seed": seed,
                      "fields": list(fields) if isinstance(fields, (list, tuple)) else fields,
                      "sample_size": sample_size}
    if not fields_ok or not _is_strict_int(sample_size) \
            or sample_size != SAMPLE_SIZE \
            or isinstance(seed, bool) or seed is None \
            or (isinstance(seed, str) and not seed.strip()) \
            or not isinstance(seed, (int, str)) \
            or not isinstance(backup_tasks, (list, tuple)) \
            or not isinstance(restored_tasks, (list, tuple)):
        checks.append(_check(
            "sample_seed_recorded", False,
            f"fixed seed, sample_size exactly {SAMPLE_SIZE}, the exact "
            "SAMPLE_FIELDS list and list inputs are required "
            f"(sample_size={sample_size!r}, fields={fields!r})"))
        return _verdict(checks, ev)
    backup = list(backup_tasks)
    ids = [t.get("id") for t in backup if isinstance(t, dict)]
    def _id_ok(v):
        return _is_strict_int(v) or (isinstance(v, str) and bool(v.strip()))
    # B2: validate id type/hashability BEFORE any set() use; an
    # unhashable id is a FAIL verdict, never a TypeError crash.
    dup = not all(map(_id_ok, ids)) or len(ids) != len(set(ids)) \
        or len(ids) != len(backup) or not backup
    checks.append(_check("sample_population_ids", not dup,
                         "backup tasks need a non-empty population with "
                         "unique non-null ids" if dup
                         else f"population={len(backup)}"))
    ev["population"] = len(backup)
    if dup:
        return _verdict(checks, ev)
    ordered = sorted(backup, key=lambda t: str(t["id"]))
    if len(ordered) <= SAMPLE_SIZE:
        chosen = ordered
        ev["population_note"] = (f"population {len(ordered)} < {SAMPLE_SIZE}: took all"
                                 if len(ordered) < SAMPLE_SIZE else
                                 f"population == {SAMPLE_SIZE}: took all")
    else:
        chosen = random.Random(seed).sample(ordered, SAMPLE_SIZE)
        ev["population_note"] = f"population {len(ordered)} >= {SAMPLE_SIZE}: fixed-seed sample"
    ev["sampled_ids"] = [t["id"] for t in chosen]
    restored_list = list(restored_tasks)
    restored_ids = [t.get("id") for t in restored_list if isinstance(t, dict)]
    restored_bad = (not all(map(_id_ok, restored_ids))
                    or len(restored_ids) != len(restored_list)
                    or len(restored_ids) != len(set(restored_ids))
                    or set(restored_ids) != set(ids))
    checks.append(_check(
        "sample_restored_ids", not restored_bad,
        "restored tasks must be dicts with unique ids exactly matching "
        "the backup population (duplicate/extra/missing ids unverifiable)"
        if restored_bad else f"restored population={len(restored_list)} ids match"))
    if restored_bad:
        ev["diff_count"] = None
        ev["diffs"] = []
        return _verdict(checks, ev)
    restored_by_id = {t["id"]: t for t in restored_list}
    diffs = []
    for t in chosen:
        r = restored_by_id[t["id"]]
        # Presence first: a field absent on both sides proves nothing.
        bad = [f for f in fields
               if f not in t or f not in r
               or not _strict_equal(t[f], r[f])]
        if bad:
            diffs.append({"task_id": t["id"], "fields": bad})
    ev["diff_count"] = len(diffs)
    ev["diffs"] = diffs
    checks.append(_check("sample_field_equality", not diffs,
                         f"{len(diffs)} sampled tasks differ or lack sampled "
                         f"fields (whole drill FAIL, no resample): {diffs}"
                         if diffs else f"{len(chosen)} sampled tasks, fields {list(fields)} present both sides and verbatim equal"))
    return _verdict(checks, ev)


def verify_secrets_metadata(manifest_count, restored_count, vault_decrypt_ok, vault_total):
    """Secrets: metadata row count + vault decrypt n/n only, never values."""
    checks = []
    checks.append(_check("secrets_metadata_count",
                         _is_count(manifest_count) and _is_count(restored_count)
                         and manifest_count == restored_count,
                         f"manifest={manifest_count} restored={restored_count} (metadata rows only)"))
    checks.append(_check("vault_decrypt_n_of_n",
                         _is_count(vault_total) and _is_count(vault_decrypt_ok)
                         and _is_count(restored_count)
                         and vault_total == restored_count and vault_decrypt_ok == vault_total,
                         f"vault decrypt {vault_decrypt_ok}/{vault_total}"))
    return _verdict(checks, {"secrets_metadata_rows": restored_count,
                             "vault_decrypt": f"{vault_decrypt_ok}/{vault_total}"})


# ------------------------------------------------------- production zero-new
_MUTATION_KINDS = frozenset({"insert", "update", "delete"})
_EVENT_KEYS = frozenset({"id", "kind", "source", "origin",
                         "created_at", "occurred_at", "at"})
_BASELINE_KEYS = frozenset({"max_id", "captured_at",
                            "known_non_drill_sources"})


def verify_production_zero(baseline, new_events):
    """C1/B2: attributable zero-new under a pinned source contract.

    Baseline = {max_id, captured_at, known_non_drill_sources?}.
    ``known_non_drill_sources`` is the collector-declared registry of
    legitimate production sources for this drill window.

    Event contract (runbook step 8): each post-baseline mutation is
    {id, kind: insert|update|delete, source, origin} with ``source``
    and ``origin`` both present and exactly equal. Drill-caused
    mutations carry exactly DRILL_SOURCE; substring/alias inference
    is retired -- "restore-test", "sandbox", "rehearsal", "yt6e0n",
    "restore-drill" etc. are not drill markers and, unless declared
    in the known registry, are unattributed FAIL, as is any
    source/origin disagreement. An update/delete of a pre-baseline
    row is still attributed; an insert with id <= max_id contradicts
    the baseline and fails closed. Drill mutations must be 0;
    declared non-drill mutations are listed by count.
    """
    checks, ev = [], {}
    if not isinstance(baseline, dict) \
            or not set(baseline) <= _BASELINE_KEYS \
            or not _is_count(baseline.get("max_id")) \
            or _parse_ts(baseline.get("captured_at")) is None:
        return _verdict([_check("prod_baseline", False,
                                "baseline needs strict-int max_id >= 0 + "
                                "parseable captured_at (+ optional "
                                "known_non_drill_sources registry)")], ev)
    known = baseline.get("known_non_drill_sources", [])
    if not isinstance(known, (list, tuple)) \
            or not all(isinstance(x, str) and x.strip() == x and x
                       for x in known) \
            or len(set(known)) != len(known) or DRILL_SOURCE in known:
        return _verdict([_check("prod_baseline", False,
                                "known_non_drill_sources must be unique "
                                "exact source strings, never the drill "
                                "marker")], ev)
    known = list(known)
    if not isinstance(new_events, (list, tuple)):
        return _verdict([_check("prod_events_present", False,
                                "new_events must be a list (unscanned != zero)")], ev)
    ev["baseline"] = {"max_id": baseline["max_id"],
                      "captured_at": baseline["captured_at"]}
    ev["drill_source"] = DRILL_SOURCE
    ev["known_non_drill_sources"] = known
    drill, other, unknown = [], {}, []
    for e in new_events:
        if not isinstance(e, dict) or not set(e) <= _EVENT_KEYS \
                or not _is_count(e.get("id")) \
                or e.get("kind") not in _MUTATION_KINDS:
            unknown.append(e.get("id") if isinstance(e, dict) else None)
            continue
        src, origin = e.get("source"), e.get("origin")
        if isinstance(src, str) and src == origin == DRILL_SOURCE:
            # Exact marker classifies as drill even if its timestamp
            # is malformed/stale or its id contradicts the baseline:
            # audit evidence must name it drill, not unknown.
            drill.append(e["id"])
            continue
        stale = False
        for ts_key in ("created_at", "occurred_at", "at"):
            if ts_key in e:
                ev_ts = _parse_ts(e[ts_key])
                if ev_ts is None or ev_ts < _parse_ts(baseline["captured_at"]):
                    stale = True
                    break
        if stale:
            unknown.append(e["id"])
            continue
        if e["kind"] == "insert" and e["id"] <= baseline["max_id"]:
            unknown.append(e["id"])  # contradicts baseline: fail closed
            continue
        if not isinstance(src, str) or src != origin:
            unknown.append(e["id"])  # both required, must agree exactly
        elif src in known:
            other[src] = other.get(src, 0) + 1
        else:
            unknown.append(e["id"])  # undeclared source: cannot prove non-drill
    ev.update({"drill_new_count": len(drill), "drill_new_ids": drill,
               "non_drill_new_by_source": other,
               "non_drill_new_count": sum(other.values()),
               "unattributed_new_ids": unknown})
    checks.append(_check("prod_drill_new_zero", not drill,
                         f"drill-sourced mutations (insert/update/delete): {drill}"
                         if drill else "drill-sourced mutations = 0"))
    checks.append(_check("prod_attribution_complete", not unknown,
                         f"unattributed/malformed mutations (cannot prove non-drill): {unknown}"
                         if unknown else "every post-baseline mutation attributed"))
    return _verdict(checks, ev)


# ------------------------------------------------------------------- timing
def _parse_ts(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        if v != v or v in (float("inf"), float("-inf")):
            return None
        try:
            return datetime.fromtimestamp(v, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if not isinstance(v, str) or not v.strip():
        return None
    s = v.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def verify_timing(ts, rto_threshold=RTO_THRESHOLD_SECONDS, rpo_threshold=RPO_THRESHOLD_SECONDS):
    """C4: RTO segmented, RPO + adjacent-backup interval, raw ts recomputable.

    ts keys (ISO8601 or epoch): backup_created_at, prev_backup_created_at,
    drill_start, download_start, smoke_complete, and key wait either as
    key_wait_start/key_wait_end or key_wait_seconds (private-key retrieval /
    human wait, reported separately and also added into an inclusive RTO).
    """
    # B6: malformed input is a FAIL verdict, never a crash.
    if not isinstance(ts, dict):
        ts = {}
    def _threshold_ok(v, pinned):
        # B1: thresholds are pinned to the verifier constants; an
        # inflated caller-supplied bound must not manufacture PASS.
        return (isinstance(v, (int, float)) and not isinstance(v, bool)
                and v == pinned)
    checks, ev = [], {"raw_timestamps": dict(ts),
                      "rto_threshold_seconds": rto_threshold,
                      "rpo_threshold_seconds": rpo_threshold,
                      "rto_download_to_smoke_seconds": None,
                      "rpo_seconds": None,
                      "adjacent_backup_interval_seconds": None,
                      "key_wait_seconds": None,
                      "rto_incl_key_wait_seconds": None}
    need = ("backup_created_at", "prev_backup_created_at", "drill_start",
            "download_start", "smoke_complete")
    allowed_keys = set(need) | {"object_created_at", "key_wait_seconds",
                                "key_wait_start", "key_wait_end"}
    parsed = {k: _parse_ts(ts.get(k)) for k in need}
    bad = [k for k in need if parsed[k] is None]
    if not set(ts) <= allowed_keys:
        bad.append("<unknown_keys>")
    if not _threshold_ok(rto_threshold, RTO_THRESHOLD_SECONDS):
        bad.append("<rto_threshold>")
    if not _threshold_ok(rpo_threshold, RPO_THRESHOLD_SECONDS):
        bad.append("<rpo_threshold>")
    # B1: every declared key-wait raw form must be valid and agree;
    # a garbage form beside a valid one is not silently ignored.
    kw_forms = []
    if ts.get("key_wait_seconds") is not None:
        kw = ts["key_wait_seconds"]
        if isinstance(kw, (int, float)) and not isinstance(kw, bool) \
                and kw == kw and abs(kw) != float("inf") and kw >= 0:
            kw_forms.append(float(kw))
        else:
            bad.append("<key_wait_seconds>")
    if ts.get("key_wait_start") is not None \
            or ts.get("key_wait_end") is not None:
        kw_start, kw_end = _parse_ts(ts.get("key_wait_start")), \
            _parse_ts(ts.get("key_wait_end"))
        if kw_start is not None and kw_end is not None \
                and kw_end >= kw_start:
            kw_forms.append((kw_end - kw_start).total_seconds())
        else:
            bad.append("<key_wait_interval>")
    if len(kw_forms) > 1 and kw_forms[0] != kw_forms[1]:
        bad.append("<key_wait_forms_disagree>")
    checks.append(_check("timing_timestamps_present", not bad,
                         f"missing/unparseable: {bad}" if bad else "raw timestamps recorded"))
    if bad:
        return _verdict(checks, ev)
    rto = (parsed["smoke_complete"] - parsed["download_start"]).total_seconds()
    rpo = (parsed["drill_start"] - parsed["backup_created_at"]).total_seconds()
    gap = (parsed["backup_created_at"] - parsed["prev_backup_created_at"]).total_seconds()
    key_wait = kw_forms[0] if kw_forms else None
    ev.update({"rto_download_to_smoke_seconds": rto, "rpo_seconds": rpo,
               "adjacent_backup_interval_seconds": gap,
               "key_wait_seconds": key_wait,
               "rto_incl_key_wait_seconds": (rto + key_wait) if key_wait is not None else None})
    checks.append(_check("timing_non_negative", rto >= 0 and rpo >= 0 and gap > 0
                         and (key_wait is None or key_wait >= 0),
                         f"rto={rto} rpo={rpo} gap={gap} key_wait={key_wait}"))
    checks.append(_check("key_wait_reported", key_wait is not None,
                         "private-key/human wait must be reported separately (0 if none)"))
    checks.append(_check("rto_threshold", 0 <= rto <= rto_threshold,
                         f"download->smoke {rto}s vs <={rto_threshold}s"))
    checks.append(_check("rto_incl_key_wait_threshold",
                         key_wait is not None
                         and 0 <= rto + key_wait <= rto_threshold,
                         f"incl. key wait "
                         f"{(rto + key_wait) if key_wait is not None else None}s "
                         f"vs <={rto_threshold}s"))
    checks.append(_check("rpo_threshold", 0 <= rpo <= rpo_threshold,
                         f"backup->drill start {rpo}s vs <={rpo_threshold}s"))
    obj_ts = _parse_ts(ts.get("object_created_at"))
    checks.append(_check("backup_time_cross_checked",
                         obj_ts is not None
                         and abs((obj_ts - parsed["backup_created_at"]).total_seconds()) <= 300,
                         "manifest backup_created_at must match object-storage "
                         f"created time within 300s (object={ts.get('object_created_at')!r})"))
    checks.append(_check("adjacent_backup_interval", 0 < gap <= rpo_threshold,
                         f"adjacent successful backups {gap}s apart vs <={rpo_threshold}s"))
    return _verdict(checks, ev)


# ------------------------------------------------------- version / cleanup
