def verify_version_alignment(manifest, runtime):
    """C4: image/schema alignment recorded; migration executed or not, stated."""
    manifest = manifest if isinstance(manifest, dict) else {}
    runtime = runtime if isinstance(runtime, dict) else {}
    checks, ev = [], {"manifest_hub_image": manifest.get("hub_image"),
                      "runtime_hub_image": runtime.get("hub_image"),
                      "manifest_schema_version": manifest.get("schema_version"),
                      "schema_before": runtime.get("schema_version_before"),
                      "schema_after": runtime.get("schema_version_after"),
                      "migration_executed": runtime.get("migration_executed")}
    checks.append(_check("hub_image_aligned",
                         isinstance(manifest.get("hub_image"), str)
                         and bool(manifest["hub_image"].strip())
                         and manifest.get("hub_image") == runtime.get("hub_image"),
                         f"manifest={manifest.get('hub_image')} runtime={runtime.get('hub_image')}"))
    checks.append(_check("migration_declared", isinstance(runtime.get("migration_executed"), bool),
                         "migration_executed must be explicit true/false"))
    checks.append(_check("schema_aligned_after",
                         _is_strict_int(manifest.get("schema_version"), minimum=1)
                         and _is_strict_int(runtime.get("schema_version_after"), minimum=1)
                         and runtime.get("schema_version_after") == manifest.get("schema_version"),
                         f"manifest schema={manifest.get('schema_version')} "
                         f"after={runtime.get('schema_version_after')}"))
    before, after = runtime.get("schema_version_before"), runtime.get("schema_version_after")
    # B4: schema_before typed at section layer, same as schema_after;
    # garbage/bool/float must FAIL here, not only downstream.
    checks.append(_check("schema_before_typed",
                         before is None
                         or _is_strict_int(before, minimum=1),
                         f"schema_before={before!r} must be strict int >= 1 or None"))
    if _is_strict_int(before, minimum=1) \
            and _is_strict_int(after, minimum=1) and before != after:
        checks.append(_check("schema_change_explained", runtime.get("migration_executed") is True,
                             "schema changed but migration_executed is not true"))
    return _verdict(checks, ev)


def verify_cleanup(scan):
    """C5: residue scan verdict. Unscanned != clean."""
    scan = scan if isinstance(scan, dict) else {}
    checks, ev = [], {}
    for key in ("containers", "volumes", "temp_dirs", "networks"):
        v = scan.get(key)
        ev[key] = v
        checks.append(_check(f"cleanup_{key}", isinstance(v, list) and not v,
                             f"residual {key}: {v}" if v else
                             ("not scanned" if not isinstance(v, list) else f"no residual {key}")))
    checks.append(_check("cleanup_scanned_at",
                         _parse_ts(scan.get("scanned_at")) is not None,
                         "parseable scan timestamp required"))
    ev["scanned_at"] = scan.get("scanned_at")
    return _verdict(checks, ev)


def verify_manifest_trust(computed_sha256, archived_sha256, same_source):
    """C6: manifest hash archived via a separate route (post/card) and compared.

    Same-source object+manifest: checksum only detects corruption, not
    tampering -- that limitation is always annotated in evidence.
    """
    annotation = ("same-source: checksum detects corruption only, not tampering"
                  if same_source else
                  "manifest hash archived via separate route and compared")
    checks = [
        _check("manifest_hash_archived", is_sha256(archived_sha256),
               "archived manifest sha256 (separate route) required"),
        _check("manifest_hash_matches",
               is_sha256(computed_sha256) and computed_sha256 == archived_sha256,
               f"computed={computed_sha256} archived={archived_sha256}"),
        _check("manifest_source_declared", isinstance(same_source, bool),
               "same_source must be explicit true/false"),
    ]
    return _verdict(checks, {"manifest_sha256": computed_sha256,
                             "archived_manifest_sha256": archived_sha256,
                             "same_source": same_source, "trust_annotation": annotation})


# -------------------------------------------------------------------- smoke
def verify_smoke(steps, declarations):
    """C3: four smoke steps, isolated test account/agent, no real password."""
    steps = steps if isinstance(steps, dict) else {}
    declarations = declarations if isinstance(declarations, dict) else {}
    checks, ev = [], {"steps": {s: steps.get(s) for s in SMOKE_STEPS},
                      "declarations": dict(declarations)}
    for s in SMOKE_STEPS:
        ok = steps.get(s) is True or steps.get(s) == "PASS"
        checks.append(_check(f"smoke_{s}", ok, f"{s}={steps.get(s)!r}"))
    checks.append(_check("smoke_isolated_account",
                         declarations.get("account_type") == "isolated_test",
                         f"account_type={declarations.get('account_type')!r}"))
    checks.append(_check("smoke_isolated_agent",
                         declarations.get("agent_type") == "isolated_test",
                         f"agent_type={declarations.get('agent_type')!r}"))
    checks.append(_check("smoke_no_real_password",
                         declarations.get("real_password_used") is False,
                         "real_password_used must be explicitly false"))
    ext = declarations.get("external_dependencies")
    if set(declarations) != {"account_type", "agent_type",
                             "real_password_used",
                             "external_dependencies"}:
        ext = None  # unknown declaration keys: fail closed
    checks.append(_check("smoke_external_deps_declared",
                         isinstance(ext, list)
                         and all(isinstance(d, dict)
                                 and set(d) == {"name", "mode"}
                                 and isinstance(d.get("name"), str)
                                 and bool(d["name"].strip())
                                 and d.get("mode") in ("mocked", "not_required")
                                 for d in ext),
                         "external deps must be [] or [{name, mode: mocked|not_required}]"))
    return _verdict(checks, ev)


def _evidence_sane(name, ev):
    """Typed sanity for PASS evidence (B1): required keys alone are
    not enough -- values must be the shapes the verifier emits, in
    range, and internally consistent (recomputable from raw fields).
    Evidence a verifier could never emit must not aggregate PASS."""
    def non_empty_str(v):
        return isinstance(v, str) and bool(v.strip())
    def num(v):
        return (isinstance(v, (int, float)) and not isinstance(v, bool)
                and v == v and abs(v) != float("inf"))
    def id_ok(v):
        return _is_strict_int(v) or non_empty_str(v)
    if name == "manifest":
        return (non_empty_str(ev["backup_object"])
                and isinstance(ev["backup_created_at"], str)
                and _parse_ts(ev["backup_created_at"]) is not None
                and is_sha256(ev["object_sha256"])
                and _is_strict_int(ev["file_count"], minimum=1)
                and isinstance(ev["core_table_counts"], dict)
                and set(ev["core_table_counts"]) == set(CORE_TABLES)
                and all(_is_count(ev["core_table_counts"][t])
                        for t in CORE_TABLES)
                and _is_count(ev["shared_files_count"]))
    if name == "sample":
        sampled = ev["sampled_ids"]
        return ((isinstance(ev["seed"], (int, str))
                 and not isinstance(ev["seed"], bool)
                 and (not isinstance(ev["seed"], str)
                      or bool(ev["seed"].strip())))
                and _strict_equal(ev["fields"], list(SAMPLE_FIELDS))
                and _is_strict_int(ev["sample_size"])
                and ev["sample_size"] == SAMPLE_SIZE
                and _is_strict_int(ev["population"], minimum=1)
                and non_empty_str(ev["population_note"])
                and isinstance(sampled, list)
                and all(id_ok(v) for v in sampled)
                and len(sampled) == min(SAMPLE_SIZE, ev["population"])
                and len({(type(v).__name__, v) for v in sampled})
                == len(sampled)
                and _is_strict_int(ev["diff_count"])
                and ev["diff_count"] == 0 and ev["diffs"] == [])
    if name == "secrets":
        return (_is_count(ev["secrets_metadata_rows"])
                and ev["vault_decrypt"]
                == f"{ev['secrets_metadata_rows']}/{ev['secrets_metadata_rows']}")
    if name == "production_zero":
        base = ev["baseline"]
        return (isinstance(base, dict)
                and set(base) == {"max_id", "captured_at"}
                and _is_count(base["max_id"])
                and _parse_ts(base["captured_at"]) is not None
                and ev["drill_source"] == DRILL_SOURCE
                and isinstance(ev["known_non_drill_sources"], list)
                and all(isinstance(x, str) and x.strip() == x and x
                        for x in ev["known_non_drill_sources"])
                and len(set(ev["known_non_drill_sources"]))
                == len(ev["known_non_drill_sources"])
                and DRILL_SOURCE not in ev["known_non_drill_sources"]
                and _is_strict_int(ev["drill_new_count"])
                and ev["drill_new_count"] == 0 and ev["drill_new_ids"] == []
                and isinstance(ev["non_drill_new_by_source"], dict)
                and all(k in ev["known_non_drill_sources"]
                        and _is_strict_int(v, minimum=1)
                        for k, v in ev["non_drill_new_by_source"].items())
                and _is_strict_int(ev["non_drill_new_count"])
                and ev["non_drill_new_count"]
                == sum(ev["non_drill_new_by_source"].values())
                and ev["unattributed_new_ids"] == [])
    if name == "timing":
        raw = ev["raw_timestamps"]
        if not (isinstance(raw, dict)
                and {"backup_created_at", "prev_backup_created_at",
                     "drill_start", "download_start", "smoke_complete",
                     "object_created_at"} <= set(raw)
                and set(raw) <= {"backup_created_at",
                                 "prev_backup_created_at", "drill_start",
                                 "download_start", "smoke_complete",
                                 "object_created_at", "key_wait_seconds",
                                 "key_wait_start", "key_wait_end"}
                # B1: thresholds pinned to verifier constants.
                and num(ev["rto_threshold_seconds"])
                and ev["rto_threshold_seconds"] == RTO_THRESHOLD_SECONDS
                and num(ev["rpo_threshold_seconds"])
                and ev["rpo_threshold_seconds"] == RPO_THRESHOLD_SECONDS
                and num(ev["rto_download_to_smoke_seconds"])
                and num(ev["rpo_seconds"])
                and num(ev["adjacent_backup_interval_seconds"])
                and num(ev["key_wait_seconds"])
                and num(ev["rto_incl_key_wait_seconds"])):
            return False
        # B1: parse raw timestamps and recompute every derived value;
        # garbage raw values or inconsistent/negative seconds FAIL.
        parsed = {k: _parse_ts(raw.get(k)) for k in (
            "backup_created_at", "prev_backup_created_at", "drill_start",
            "download_start", "smoke_complete", "object_created_at")}
        if any(v is None for v in parsed.values()):
            return False
        kw_forms = []
        if raw.get("key_wait_seconds") is not None:
            if not num(raw["key_wait_seconds"]) \
                    or raw["key_wait_seconds"] < 0:
                return False
            kw_forms.append(float(raw["key_wait_seconds"]))
        if raw.get("key_wait_start") is not None \
                or raw.get("key_wait_end") is not None:
            kw_start = _parse_ts(raw.get("key_wait_start"))
            kw_end = _parse_ts(raw.get("key_wait_end"))
            if kw_start is None or kw_end is None or kw_end < kw_start:
                return False
            kw_forms.append((kw_end - kw_start).total_seconds())
        if not kw_forms or len(set(kw_forms)) != 1:
            return False
        rto = (parsed["smoke_complete"]
               - parsed["download_start"]).total_seconds()
        rpo = (parsed["drill_start"]
               - parsed["backup_created_at"]).total_seconds()
        gap = (parsed["backup_created_at"]
               - parsed["prev_backup_created_at"]).total_seconds()
        key_wait = kw_forms[0]
        return (ev["rto_download_to_smoke_seconds"] == rto
                and ev["rpo_seconds"] == rpo
                and ev["adjacent_backup_interval_seconds"] == gap
                and ev["key_wait_seconds"] == key_wait
                and ev["rto_incl_key_wait_seconds"] == rto + key_wait
                and 0 <= rto <= RTO_THRESHOLD_SECONDS
                and 0 <= rpo <= RPO_THRESHOLD_SECONDS
                and 0 < gap <= RPO_THRESHOLD_SECONDS
                and key_wait >= 0
                and rto + key_wait <= RTO_THRESHOLD_SECONDS
                and abs((parsed["object_created_at"]
                         - parsed["backup_created_at"]).total_seconds())
                <= 300)
    if name == "version":
        return (non_empty_str(ev["manifest_hub_image"])
                and ev["runtime_hub_image"] == ev["manifest_hub_image"]
                and _is_strict_int(ev["manifest_schema_version"], minimum=1)
                and _is_strict_int(ev["schema_after"], minimum=1)
                and ev["schema_after"] == ev["manifest_schema_version"]
                and (ev["schema_before"] is None
                     or _is_strict_int(ev["schema_before"], minimum=1))
                and isinstance(ev["migration_executed"], bool)
                and (ev["schema_before"] is None
                     or ev["schema_before"] == ev["schema_after"]
                     or ev["migration_executed"] is True))
    if name == "cleanup":
        return (all(ev[k] == [] for k in
                    ("containers", "volumes", "temp_dirs", "networks"))
                and _parse_ts(ev["scanned_at"]) is not None)
    if name == "manifest_trust":
        annotation = ("same-source: checksum detects corruption only, "
                      "not tampering" if ev["same_source"] is True else
                      "manifest hash archived via separate route "
                      "and compared" if ev["same_source"] is False
                      else None)
        return (is_sha256(ev["manifest_sha256"])
                and ev["archived_manifest_sha256"] == ev["manifest_sha256"]
                and isinstance(ev["same_source"], bool)
                and ev["trust_annotation"] == annotation)
    if name == "smoke":
        decl = ev["declarations"]
        return (isinstance(ev["steps"], dict)
                and set(ev["steps"]) == set(SMOKE_STEPS)
                and all(v is True or v == "PASS"
                        for v in ev["steps"].values())
                and isinstance(decl, dict)
                and set(decl) == {"account_type", "agent_type",
                                  "real_password_used",
                                  "external_dependencies"}
                and decl.get("account_type") == "isolated_test"
                and decl.get("agent_type") == "isolated_test"
                and decl.get("real_password_used") is False
                and isinstance(decl.get("external_dependencies"), list)
                and all(isinstance(d, dict)
                        and set(d) == {"name", "mode"}
                        and non_empty_str(d.get("name"))
                        and d.get("mode") in ("mocked", "not_required")
                        for d in decl["external_dependencies"]))
    return False

def aggregate(verdicts):
    """Whole-drill verdict from section verdicts; also R-03 guard.

    B1 root fix: PASS requires exactly the registry sections, each
    with exactly an allowed verifier-emitted check-name set, no
    duplicate check names, status agreeing with its checks, exactly
    the section evidence-key allowlist, and typed-sane evidence.
    Honest FAIL/UNKNOWN sections (registry-subset check names, no
    duplicates) propagate their status. Anything fabricated,
    malformed, missing, extra or self-contradictory FAILs.
    """
    checks, ev = [], {}
    if not isinstance(verdicts, dict):
        verdicts = {}
    missing = sorted(set(SECTION_REGISTRY) - set(verdicts))
    extra = sorted(set(verdicts) - set(SECTION_REGISTRY))
    checks.append(_check(
        "required_sections", not missing and not extra,
        f"missing sections: {missing}; unknown sections: {extra}"
        if (missing or extra)
        else f"all {len(SECTION_REGISTRY)} required sections present"))
    for name in sorted(SECTION_REGISTRY):
        if name not in verdicts:
            continue
        spec = SECTION_REGISTRY[name]
        allowed_names = set().union(*spec["checks"]) \
            | _EARLY_FAIL_CHECKS.get(name, frozenset())
        v = verdicts[name]
        well_formed = isinstance(v, dict) \
            and set(v) == {"status", "checks", "evidence"} \
            and v.get("status") in _VERDICT_STATUSES \
            and isinstance(v.get("checks"), list) and bool(v["checks"]) \
            and isinstance(v.get("evidence"), dict) \
            and all(isinstance(c, dict)
                    and set(c) == {"name", "status", "detail"}
                    and c.get("status") in _VERDICT_STATUSES
                    and isinstance(c.get("name"), str) and bool(c["name"])
                    and isinstance(c.get("detail"), str)
                    for c in v["checks"])
        if not well_formed:
            checks.append(_check(name, False, "malformed section verdict"))
            ev[name] = v["evidence"] if isinstance(v, dict) \
                and isinstance(v.get("evidence"), dict) else {}
            continue
        section_checks = v["checks"]
        names = [c["name"] for c in section_checks]
        derived = ("FAIL" if any(c["status"] == "FAIL" for c in section_checks)
                   else "UNKNOWN" if any(c["status"] == "UNKNOWN"
                                         for c in section_checks)
                   else "PASS")
        problems = []
        if len(names) != len(set(names)):
            problems.append("duplicate check names")
        if not set(names) <= allowed_names:
            problems.append(
                f"check names not in verifier registry: "
                f"{sorted(set(names) - allowed_names)}")
        if v["status"] != derived:
            problems.append(
                f"status {v['status']} contradicts checks ({derived})")
        if derived == "PASS":
            if frozenset(names) not in spec["checks"]:
                problems.append(
                    "PASS check-name set is not a verifier-emitted set: "
                    f"{sorted(names)}")
            if set(v["evidence"]) != set(spec["evidence"]):
                problems.append(
                    "evidence keys != allowlist: "
                    f"missing={sorted(set(spec['evidence']) - set(v['evidence']))} "
                    f"extra={sorted(set(v['evidence']) - set(spec['evidence']))}")
            elif not _evidence_sane(name, v["evidence"]):
                problems.append("evidence values fail typed sanity")
        passed = sum(1 for c in section_checks if c["status"] == "PASS")
        if problems:
            checks.append(_check(
                name, False,
                f"{passed}/{len(section_checks)} checks PASS; "
                + "; ".join(problems)))
        elif derived in ("FAIL", "UNKNOWN"):
            checks.append({"name": name, "status": derived,
                           "detail": f"{passed}/{len(section_checks)} checks PASS"})
        else:
            checks.append(_check(
                name, True,
                f"{passed}/{len(section_checks)} checks PASS, "
                "registry check set + evidence allowlist verified"))
        ev[name] = v["evidence"]
    forbidden = find_forbidden_keys(ev)
    checks.append(_check("evidence_no_secret_values", not forbidden,
                         f"forbidden keys in evidence: {forbidden}" if forbidden
                         else "no secret/password/key fields in evidence"))
    return _verdict(checks, ev)
