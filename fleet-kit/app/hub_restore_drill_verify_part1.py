
CORE_TABLES = ("tasks", "agents", "secrets")
# Task fields compared verbatim in the sample (C2: field list written down).
# Bodies are compared in-memory only; evidence records field names, not values.
SAMPLE_FIELDS = (
    "id", "title", "status", "assignee", "created_by",
    "created_at", "updated_at", "details",
)
SAMPLE_SIZE = 20
RTO_THRESHOLD_SECONDS = 4 * 3600
RPO_THRESHOLD_SECONDS = 24 * 3600
# B2: the one exact drill marker. The collector stamps drill-caused
# production mutations with source == origin == DRILL_SOURCE (runbook
# step 8); no alias, substring or case variant is a drill source, and
# any source not exactly this marker or a baseline-declared known
# non-drill source is unattributed (FAIL).
DRILL_SOURCE = "yt6e0n-restore-drill"
DRILL_SOURCES = frozenset({DRILL_SOURCE})
SMOKE_STEPS = ("login", "create_task", "dispatch", "ack")
REQUIRED_MANIFEST_FIELDS = (
    "backup_object", "backup_created_at", "object_sha256", "files",
    "core_table_counts", "shared_files", "hub_image", "schema_version",
)
FORBIDDEN_EVIDENCE_KEYS = frozenset({
    "value", "secret_value", "secret", "password", "private_key",
    "privkey", "token", "api_key", "plaintext", "credential",
    "credentials", "passwd", "authorization", "cookie",
})
_HEX64 = re.compile(r"^[0-9a-f]{64}$")

# B1: verifier-emitted section registry. A section may aggregate to
# PASS only with exactly one of its allowed check-name sets (the sets
# its verifier emits on a success path), no duplicate check names, and
# exactly its evidence-key allowlist with sane typed values. An honest
# FAIL/UNKNOWN section may carry a registry subset (early return);
# fabricated names (e.g. every check named "x") or empty evidence can
# never aggregate to PASS.
SECTION_REGISTRY = {
    "manifest": {
        "checks": (frozenset({"manifest_fields", "object_sha256_format",
                              "object_sha256", "file_sha256",
                              "core_table_counts_exact",
                              "shared_files_manifest"}),),
        "evidence": frozenset({"backup_object", "backup_created_at",
                               "object_sha256", "file_count",
                               "core_table_counts", "shared_files_count"}),
    },
    "sample": {
        "checks": (frozenset({"sample_population_ids", "sample_restored_ids",
                              "sample_field_equality"}),),
        "evidence": frozenset({"seed", "fields", "sample_size", "population",
                               "population_note", "sampled_ids",
                               "diff_count", "diffs"}),
    },
    "secrets": {
        "checks": (frozenset({"secrets_metadata_count",
                              "vault_decrypt_n_of_n"}),),
        "evidence": frozenset({"secrets_metadata_rows", "vault_decrypt"}),
    },
    "production_zero": {
        "checks": (frozenset({"prod_drill_new_zero",
                              "prod_attribution_complete"}),),
        "evidence": frozenset({"baseline", "drill_source",
                               "known_non_drill_sources", "drill_new_count",
                               "drill_new_ids", "non_drill_new_by_source",
                               "non_drill_new_count",
                               "unattributed_new_ids"}),
    },
    "timing": {
        "checks": (frozenset({"timing_timestamps_present",
                              "timing_non_negative", "key_wait_reported",
                              "rto_threshold",
                              "rto_incl_key_wait_threshold", "rpo_threshold",
                              "backup_time_cross_checked",
                              "adjacent_backup_interval"}),),
        "evidence": frozenset({"raw_timestamps", "rto_threshold_seconds",
                               "rpo_threshold_seconds",
                               "rto_download_to_smoke_seconds", "rpo_seconds",
                               "adjacent_backup_interval_seconds",
                               "key_wait_seconds",
                               "rto_incl_key_wait_seconds"}),
    },
    "version": {
        "checks": (frozenset({"hub_image_aligned", "migration_declared",
                              "schema_aligned_after", "schema_before_typed"}),
                   frozenset({"hub_image_aligned", "migration_declared",
                              "schema_aligned_after", "schema_before_typed",
                              "schema_change_explained"})),
        "evidence": frozenset({"manifest_hub_image", "runtime_hub_image",
                               "manifest_schema_version", "schema_before",
                               "schema_after", "migration_executed"}),
    },
    "cleanup": {
        "checks": (frozenset({"cleanup_containers", "cleanup_volumes",
                              "cleanup_temp_dirs", "cleanup_networks",
                              "cleanup_scanned_at"}),),
        "evidence": frozenset({"containers", "volumes", "temp_dirs",
                               "networks", "scanned_at"}),
    },
    "manifest_trust": {
        "checks": (frozenset({"manifest_hash_archived",
                              "manifest_hash_matches",
                              "manifest_source_declared"}),),
        "evidence": frozenset({"manifest_sha256",
                               "archived_manifest_sha256", "same_source",
                               "trust_annotation"}),
    },
    "smoke": {
        "checks": (frozenset({"smoke_login", "smoke_create_task",
                              "smoke_dispatch", "smoke_ack",
                              "smoke_isolated_account",
                              "smoke_isolated_agent",
                              "smoke_no_real_password",
                              "smoke_external_deps_declared"}),),
        "evidence": frozenset({"steps", "declarations"}),
    },
}
# Early-return check names a verifier may emit on a FAIL path; honest
# non-PASS sections must stay within registry union + these.
_EARLY_FAIL_CHECKS = {
    "manifest": frozenset({"manifest_present"}),
    "sample": frozenset({"sample_seed_recorded"}),
    "production_zero": frozenset({"prod_baseline", "prod_events_present"}),
    "timing": frozenset(),
}
REQUIRED_SECTIONS = {name: min(len(s) for s in spec["checks"])
                     for name, spec in SECTION_REGISTRY.items()}
_VERDICT_STATUSES = frozenset({"PASS", "FAIL", "UNKNOWN"})
# Evidence keys that name secret *metadata* (counts/flags/timing), not
# values. Exact-match only; everything else key-like is forbidden.
_FORBIDDEN_ALLOWLIST = frozenset({
    "secrets", "secrets_metadata_rows", "real_password_used",
    "key_wait_seconds", "key_wait_start", "key_wait_end",
    "rto_incl_key_wait_seconds",
})
_FORBIDDEN_TOKENS = frozenset({
    "secret", "password", "passwd", "pwd", "passphrase", "token",
    "credential", "credentials", "private", "plaintext", "cookie",
    "authorization", "bearer", "auth", "session", "ssh",
})
_FORBIDDEN_JOINED = frozenset({
    "value", "apikey", "accesstoken", "refreshtoken", "authtoken",
    "bearertoken", "privatekey", "privkey", "secretvalue", "secretkey",
    "clientsecret", "sharedsecret", "masterkey", "encryptionkey",
    "signingkey", "accesskey", "sshkey", "sessionid",
})


def _is_strict_int(v, *, minimum=None):
    """True int only: bool is not a count, float/str never coerce."""
    return (isinstance(v, int) and not isinstance(v, bool)
            and (minimum is None or v >= minimum))


def _is_count(v):
    return _is_strict_int(v, minimum=0)


def _strict_equal(a, b):
    """Recursive type+value equality: bool/int/float/str never coerce
    (1 != True != 1.0 != "1"); dict/list compared element-wise."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return (set(a) == set(b)
                and all(_strict_equal(a[k], b[k]) for k in a))
    if isinstance(a, (list, tuple)):
        return (len(a) == len(b)
                and all(_strict_equal(x, y) for x, y in zip(a, b)))
    return a == b


def _key_tokens(k):
    # apiKey -> [api, key]; access_token/private-key -> [access, token]...
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(k))
    spaced = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", "_", spaced)
    return [t for t in re.split(r"[^A-Za-z0-9]+", spaced.lower()) if t]


def _is_forbidden_key(k):
    if not isinstance(k, str):
        return True  # evidence keys are strings; anything else is malformed
    tokens = _key_tokens(k)
    joined = "".join(tokens)
    if k in _FORBIDDEN_ALLOWLIST or "_".join(tokens) in _FORBIDDEN_ALLOWLIST:
        return False
    if joined in _FORBIDDEN_JOINED:
        return True
    if any(t in _FORBIDDEN_TOKENS for t in tokens):
        return True
    # Any *Key family: masterKey/encryptionKey/signingKey/accessKey/
    # sshKey/apiKey... (key_wait_* timing keys are allowlisted above).
    if "key" in tokens or joined.endswith("key"):
        return True
    # Concatenated spellings: secretvalue, mypassword, clientsecret...
    return any(frag in joined for frag in
               ("secret", "password", "passphrase", "privatekey",
                "apikey", "accesstoken", "sessionid"))


def _check(name, ok, detail):
    return {"name": name, "status": "PASS" if ok else "FAIL", "detail": detail}


def _verdict(checks, evidence):
    if any(c["status"] == "FAIL" for c in checks):
        status = "FAIL"
    elif any(c["status"] == "UNKNOWN" for c in checks) or not checks:
        status = "UNKNOWN"
    else:
        status = "PASS"
    return {"status": status, "checks": checks, "evidence": evidence}


def is_sha256(v):
    return isinstance(v, str) and bool(_HEX64.match(v.lower())) and v == v.lower()


def find_forbidden_keys(obj, path="$", _seen=None):
    """Return paths of forbidden keys anywhere in evidence (R-03 guard).

    Cycle-safe: a self-referential evidence dict is itself a hit,
    never a recursion crash (B6).
    """
    if _seen is None:
        _seen = set()
    if isinstance(obj, (dict, list, tuple)):
        if id(obj) in _seen:
            return [f"{path}<cycle>"]
        _seen = _seen | {id(obj)}
    hits = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if _is_forbidden_key(k):
                hits.append(f"{path}.{k}")
            hits += find_forbidden_keys(v, f"{path}.{k}", _seen)
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            hits += find_forbidden_keys(v, f"{path}[{i}]", _seen)
    return hits


# ---------------------------------------------------------------- manifest
def _normalize_rel_path(path):
    """One canonical relative path, or None if unsafe/malformed.

    Shared by manifest files and shared_files (B4): "./a", "a//b",
    "a/./b", "a/" are one entry; traversal ("../x", "a/../../x"),
    absolute, drive-letter, backslash and empty paths are refused.
    """
    if not isinstance(path, str) or not path.strip() or "\\" in path \
            or "\x00" in path:
        return None
    text = path.strip()
    if re.match(r"^[A-Za-z]:", text) or posixpath.isabs(text):
        return None
    norm = posixpath.normpath(text)
    if norm in (".", "..") or norm.startswith("../") or posixpath.isabs(norm):
        return None
    return norm


def _normalize_hash_map(mapping):
    """{path: sha256} -> normalized dict, or None on any malformed,
    duplicate-after-normalization, traversal or bad-hash entry."""
    if not isinstance(mapping, dict) or not mapping:
        return None
    out = {}
    for path, digest in mapping.items():
        norm = _normalize_rel_path(path)
        if norm is None or norm in out or not is_sha256(digest):
            return None
        out[norm] = digest
    return out


def _manifest_type_errors(manifest):
    """Typed manifest schema (B4): exact field set, typed values."""
    errors = []
    if set(manifest) != set(REQUIRED_MANIFEST_FIELDS):
        errors.append(
            f"field set {sorted(map(str, manifest))} != "
            f"{sorted(REQUIRED_MANIFEST_FIELDS)}")
    def non_empty_str(name):
        v = manifest.get(name)
        return isinstance(v, str) and bool(v.strip())
    if not non_empty_str("backup_object"):
        errors.append("backup_object must be a non-empty string")
    created = manifest.get("backup_created_at")
    if not isinstance(created, str) or _parse_ts(created) is None:
        errors.append("backup_created_at must be a parseable timestamp string")
    if not is_sha256(manifest.get("object_sha256")):
        errors.append("object_sha256 must be 64 lowercase hex")
    if _normalize_hash_map(manifest.get("files")) is None:
        errors.append("files must be a non-empty {relative path: sha256} "
                      "map with unique normalized paths")
    counts = manifest.get("core_table_counts")
    if not isinstance(counts, dict) or set(counts) != set(CORE_TABLES) \
            or not all(_is_count(counts.get(t)) for t in CORE_TABLES):
        errors.append("core_table_counts must be exact core tables with "
                      "strict-int counts >= 0")
    if not isinstance(manifest.get("shared_files"), list):
        errors.append("shared_files must be a list")
    if not non_empty_str("hub_image"):
        errors.append("hub_image must be a non-empty string")
    if not _is_strict_int(manifest.get("schema_version"), minimum=1):
        errors.append("schema_version must be a strict int >= 1")
    return errors


def verify_manifest(manifest, object_sha256, file_hashes, core_counts, shared_files):
    """C2: comparison source is the backup manifest/snapshot, never prod live.

    manifest: typed dict with exactly REQUIRED_MANIFEST_FIELDS;
    files={relative path: sha256}, core_table_counts={tasks,agents,
    secrets} (secrets = metadata rows only),
    shared_files=[{"path":..,"sha256":..}, ...].
    object_sha256/file_hashes/core_counts/shared_files: measured on restore.
    Garbage types, normalized-duplicate or traversal file paths FAIL
    closed (B4); measured inputs are held to the same schema.
    """
    checks, ev = [], {}
    if not isinstance(manifest, dict):
        return _verdict([_check("manifest_present", False, "manifest missing/not a dict")], ev)
    missing = [f for f in REQUIRED_MANIFEST_FIELDS if f not in manifest]
    type_errors = _manifest_type_errors(manifest) if not missing else []
    checks.append(_check(
        "manifest_fields", not missing and not type_errors,
        f"missing fields: {missing}; type errors: {type_errors}"
        if (missing or type_errors)
        else "all required fields present with typed values"))
    ev["backup_object"] = manifest.get("backup_object")
    ev["backup_created_at"] = manifest.get("backup_created_at")
    if missing:
        return _verdict(checks, ev)

    exp_obj = manifest["object_sha256"]
    checks.append(_check("object_sha256_format", is_sha256(exp_obj) and is_sha256(object_sha256),
                         "sha256 must be 64 lowercase hex"))
    checks.append(_check("object_sha256", is_sha256(exp_obj)
                         and is_sha256(object_sha256)
                         and exp_obj == object_sha256,
                         "object sha256 matches manifest" if exp_obj == object_sha256
                         else f"manifest={exp_obj} measured={object_sha256}"))
    ev["object_sha256"] = object_sha256

    exp_files = _normalize_hash_map(manifest.get("files"))
    got_files = _normalize_hash_map(file_hashes)
    if exp_files is None or got_files is None:
        checks.append(_check(
            "file_sha256", False,
            "files/file_hashes must be non-empty {relative path: sha256} "
            "maps; normalized-duplicate, traversal, absolute or "
            "bad-hash entries are unverifiable"))
        ev["file_count"] = len(exp_files) if exp_files else 0
    else:
        diff = sorted(p for p in set(exp_files) | set(got_files)
                      if exp_files.get(p) != got_files.get(p))
        checks.append(_check("file_sha256", not diff,
                             f"mismatched/missing/extra files: {diff}"
                             if diff else f"{len(exp_files)} files sha256 all match"))
        ev["file_count"] = len(exp_files)

    exp_counts = manifest["core_table_counts"] if isinstance(manifest["core_table_counts"], dict) else {}
    got_counts = core_counts if isinstance(core_counts, dict) else {}
    count_diff = {t: {"manifest": exp_counts.get(t), "restored": got_counts.get(t)}
                  for t in CORE_TABLES if exp_counts.get(t) != got_counts.get(t)
                  or not _is_count(exp_counts.get(t))
                  or not _is_count(got_counts.get(t))}
    if set(exp_counts) != set(CORE_TABLES) or set(got_counts) != set(CORE_TABLES):
        count_diff["<table_set>"] = {"manifest": sorted(map(str, exp_counts)),
                                     "restored": sorted(map(str, got_counts))}
    checks.append(_check("core_table_counts_exact", not count_diff,
                         f"count mismatch: {count_diff}" if count_diff
                         else f"exact: { {t: exp_counts[t] for t in CORE_TABLES} }"))
    ev["core_table_counts"] = {t: got_counts.get(t) for t in CORE_TABLES}

    exp_sf = manifest["shared_files"]
    sf_ok, sf_detail = _shared_files_ok(exp_sf, shared_files)
    checks.append(_check("shared_files_manifest", sf_ok, sf_detail))
    ev["shared_files_count"] = len(exp_sf) if isinstance(exp_sf, list) else None
    return _verdict(checks, ev)


