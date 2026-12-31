# Part of agent_connect.py (request_bytes/skills-sync/files); exec'd into the facade
# namespace in order -- not importable standalone. Split
# move-only 2026-12-31; body below is verbatim original.
def request_bytes(method: str, path: str, data: bytes | None = None,
                  content_type: str = "application/octet-stream"):
    """Raw-body sibling of request() for the shared file library:
    upload sends file bytes, download receives them. Returns
    (status, headers, raw_bytes); a non-2xx body is the Hub's JSON
    error (Chinese detail), decoded by the caller."""
    headers = {
        "Content-Type": content_type,
        "serveo-skip-browser-warning": "true",
    }
    if AGENT_KEY:
        headers["X-API-Key"] = AGENT_KEY
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    # 同 request(): GET (下载) 掐连接自动重试, 上传不重试。
    delays = _GET_RETRY_DELAYS if method == "GET" else ()
    attempt = 0
    while True:
        req = urllib.request.Request(
            f"{HUB_URL}{path}", data=data, method=method, headers=headers)
        try:
            # 25 MiB uploads over a tunnel need more than request()'s 30s.
            with opener.open(req, timeout=180) as resp:
                return resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as exc:
            try:
                return exc.code, exc.headers, exc.read()
            except (OSError, http.client.HTTPException, ValueError):
                body = json.dumps(
                    {"detail": f"HTTP {exc.code} (error body unreadable)"}
                ).encode("utf-8")
                return exc.code, exc.headers, body
        except (urllib.error.URLError, http.client.HTTPException,
                ConnectionError, TimeoutError, OSError, EOFError,
                ValueError, zlib.error) as exc:
            if attempt >= len(delays):
                reason = getattr(exc, "reason", exc)
                body = json.dumps(
                    {"detail": f"cannot reach Hub at {HUB_URL}: {reason}"}
                ).encode("utf-8")
                return 0, {}, body
            _retry_sleep(delays[attempt])
            attempt += 1


def _file_error(status: int, raw: bytes) -> int:
    try:
        payload = json.loads(raw.decode("utf-8")) if raw else {}
    except ValueError:
        payload = {"detail": raw.decode("utf-8", errors="replace")}
    return emit(status if status else 502, payload)


def _fmt_size(nbytes) -> str:
    try:
        n = int(nbytes)
    except (TypeError, ValueError):
        return "?"
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


DANGEROUS_RISKS = ("high", "critical", "severe")


def _is_dangerous_risk(risk) -> bool:
    """Mirror of Hub skillpedia.is_dangerous_risk, fail-closed:
    a non-string / blank risk grade counts as dangerous, never as
    safe (str(["high"]) must not slip past the dangerous gate)."""
    if not isinstance(risk, str) or not risk.strip():
        return True
    return risk.strip().lower() in DANGEROUS_RISKS


def cmd_skills_sync(args) -> int:
    """Land my Hub install list locally (owner one-click install).

    GET /skills/installed with my agent key returns only my installs.
    Each skill goes through the exact skills-install path (slug
    whitelist, symlink guards, integrity sha256 check, text only).
    A local copy whose sha256 already matches the Hub snapshot is
    skipped. A changed/missing one is (re)written ONLY if the
    current index still serves exactly what the owner approved:
    the fetched content sha256 must equal the install snapshot
    sha256 and the current risk grade must not be dangerous
    (incl. malformed/non-string) unless the snapshot recorded
    acknowledge_risk. The index moving on after approval (new
    content, risk escalation) blocks the sync instead of silently
    installing the new version; the owner re-installs in Octopus
    to approve it. Skills removed from the Hub list are NOT
    deleted locally (no remote delete of agent files).
    """
    status, data = request("GET", "/skills/installed")
    if status != 200 or args.json:
        return emit(status, data)
    installs = data.get("installs", []) if isinstance(data, dict) else []
    if not isinstance(installs, list):
        # Hub 返回形状畸形 (string/dict/int/null): 不崩, fail-closed。
        print("agent_connect: malformed installs payload "
              f"({type(installs).__name__}); nothing synced",
              file=sys.stderr)
        return 1
    parent = os.path.abspath(
        os.path.expanduser(args.dir or DEFAULT_SKILLS_DIR))
    seen, done, skipped, failed = set(), 0, 0, 0
    for entry in installs:
        if not isinstance(entry, dict):
            print("agent_connect: skipping malformed install entry",
                  file=sys.stderr)
            failed += 1
            continue
        slug = str(entry.get("slug") or "")
        if slug in seen:
            continue  # tenant key sees every agent; land each slug once
        seen.add(slug)
        if not _valid_slug(slug):
            print(f"agent_connect: skipping invalid slug {slug!r}",
                  file=sys.stderr)
            failed += 1
            continue
        want = str(entry.get("sha256") or "").strip().lower()
        ack = entry.get("risk_acknowledged") is True
        if not re.fullmatch(r"[0-9a-f]{64}", want):
            # No snapshot hash = nothing the owner verifiably
            # approved; never fall back to whatever the index
            # serves today.
            print(f"blocked {slug}: install snapshot has no valid "
                  "sha256; not installed. Re-install in Octopus.",
                  file=sys.stderr)
            failed += 1
            continue
        if _is_dangerous_risk(entry.get("risk")) and not ack:
            print(f"blocked {slug}: snapshot risk "
                  f"{entry.get('risk')!r} is dangerous/malformed and "
                  "was never acknowledged; not installed.",
                  file=sys.stderr)
            failed += 1
            continue
        target = os.path.join(parent, slug, "SKILL.md")
        if os.path.isfile(target) and not os.path.islink(target):
            with open(target, "rb") as fh:
                have = hashlib.sha256(fh.read()).hexdigest()
            if have == want:
                print(f"unchanged {slug} (sha256 match)")
                skipped += 1
                continue
        # Missing/stale local copy: re-check the CURRENT index
        # against the approved snapshot before writing anything.
        fstatus, fdata = _fetch_skill(slug)
        if fstatus != 200 or not isinstance(fdata, dict):
            print(f"blocked {slug}: cannot fetch current skill "
                  f"(HTTP {fstatus}); not installed.",
                  file=sys.stderr)
            failed += 1
            continue
        skill = fdata.get("skill") if isinstance(
            fdata.get("skill"), dict) else {}
        content = fdata.get("content")
        current_sha = hashlib.sha256(
            content.encode("utf-8")).hexdigest() \
            if isinstance(content, str) else ""
        integrity = fdata.get("integrity") if isinstance(
            fdata.get("integrity"), dict) else {}
        reasons = []
        if current_sha != want or integrity.get("sha256") != want:
            reasons.append(
                "index content changed since the owner approved "
                f"snapshot sha256 {want[:12]}... (current "
                f"{(current_sha or 'unknown')[:12]}...)")
        if (skill.get("dangerous") is True
                or _is_dangerous_risk(skill.get("risk"))) and not ack:
            reasons.append(
                f"current risk {skill.get('risk')!r} is "
                "dangerous/malformed and was never acknowledged")
        if reasons:
            print(f"blocked {slug}: " + "; ".join(reasons)
                  + "; not installed. Re-install in Octopus to "
                    "approve the current version.",
                  file=sys.stderr)
            failed += 1
            continue
        rc = cmd_skills_install(_SyncArgs(
            slug=slug, dir=parent, force=True,
            snapshot_sha256=want, risk_acknowledged=ack))
        if rc == 0:
            done += 1
        else:
            failed += 1
    print(f"skills-sync: {done} installed/updated, {skipped} unchanged, "
          f"{failed} failed, {len(seen)} in Hub list")
    print("stars = reputation, not safety; risk grades stay in force")
    return 1 if failed else 0


class _SyncArgs:
    """Minimal args namespace for reusing cmd_skills_install.

    snapshot_sha256/risk_acknowledged pin the write to the exact
    content+risk the owner approved, so even a change between the
    sync check above and the install fetch is refused pre-write.
    """

    def __init__(self, slug, dir, force, snapshot_sha256=None,
                 risk_acknowledged=False):
        self.slug = slug
        self.dir = dir
        self.force = force
        self.snapshot_sha256 = snapshot_sha256
        self.risk_acknowledged = risk_acknowledged


def cmd_files_list(args) -> int:
    status, data = request("GET", "/files")
    if status != 200 or args.json:
        return emit(status, data)
    files = data.get("files", []) if isinstance(data, dict) else []
    usage = data.get("usage", {}) if isinstance(data, dict) else {}
    limits = data.get("limits", {}) if isinstance(data, dict) else {}
    print(f"{usage.get('file_count', len(files))} file(s), "
          f"{_fmt_size(usage.get('total_bytes', 0))} used "
          f"(limits: one file <= {_fmt_size(limits.get('max_file_bytes'))}, "
          f"tenant <= {_fmt_size(limits.get('max_tenant_bytes'))} / "
          f"{limits.get('max_tenant_files', '?')} files)")
    for entry in files:
        who = entry.get("uploaded_by_agent_id") or entry.get(
            "uploaded_by_kind") or "?"
        print(f"{entry.get('file_id')}\t{entry.get('name')}\t"
              f"{_fmt_size(entry.get('size'))}\tby {who}\t"
              f"{entry.get('created_at') or ''}")
    if files:
        print("download one with: files download <file_id>")
    return 0


def cmd_files_upload(args) -> int:
    path = os.path.expanduser(args.path)
    if not os.path.isfile(path):
        print(f"agent_connect: no such file: {path}", file=sys.stderr)
        return 2
    name = args.name or os.path.basename(path)
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        print(f"agent_connect: cannot read {path}: {exc}", file=sys.stderr)
        return 1
    content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
    status, _headers, raw = request_bytes(
        "POST", "/files?" + urllib.parse.urlencode({"name": name}),
        data=data, content_type=content_type)
    if not 200 <= status < 300:
        return _file_error(status, raw)
    meta = json.loads(raw.decode("utf-8"))
    print(f"uploaded {meta.get('name')} ({_fmt_size(meta.get('size'))}) "
          f"file_id {meta.get('file_id')} sha256 {meta.get('sha256')}")
    return 0


def cmd_files_download(args) -> int:
    file_id = urllib.parse.quote(args.file_id, safe="")
    status, meta = request("GET", f"/files/{file_id}")
    if status != 200:
        return emit(status, meta)
    # The server-side display name is metadata, never a path: keep only
    # its final component so a crafted name cannot escape the cwd.
    safe_name = os.path.basename(
        str(meta.get("name") or "download").replace("\\", "/")) or "download"
    out = os.path.expanduser(args.out) if args.out else os.path.join(
        os.getcwd(), safe_name)
    if os.path.lexists(out) and not args.force:
        print(f"agent_connect: {out} already exists; "
              "pass --force to overwrite", file=sys.stderr)
        return 1
    status, _headers, raw = request_bytes("GET", f"/files/{file_id}/download")
    if not 200 <= status < 300:
        return _file_error(status, raw)
    digest = hashlib.sha256(raw).hexdigest()
    declared = meta.get("sha256")
    if declared and declared != digest:
        print("agent_connect: downloaded bytes sha256 does not match the "
              "Hub metadata; nothing written", file=sys.stderr)
        return 1
    flags = os.O_WRONLY | os.O_CREAT | (
        os.O_TRUNC if args.force else os.O_EXCL)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(out, flags, 0o644)
    except FileExistsError:
        print(f"agent_connect: {out} already exists; "
              "pass --force to overwrite", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"agent_connect: cannot write {out}: {exc}", file=sys.stderr)
        return 1
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
    except OSError as exc:
        print(f"agent_connect: cannot write {out}: {exc}", file=sys.stderr)
        return 1
    print(f"downloaded {meta.get('name')} -> {out} "
          f"({_fmt_size(len(raw))}, sha256 {digest})")
    return 0


def cmd_files_delete(args) -> int:
    file_id = urllib.parse.quote(args.file_id, safe="")
    return emit(*request("DELETE", f"/files/{file_id}"))


