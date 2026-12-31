# Part of agent_connect.py (skills search/get/install/secrets); exec'd into the facade
# namespace in order -- not importable standalone. Split
# move-only 2026-12-31; body below is verbatim original.
def _valid_slug(slug: str) -> bool:
    # The whitelist alone blocks traversal: no "/" or "\\", and "." /
    # ".." cannot match because the first character must be alphanumeric.
    return bool(SLUG_RE.match(slug or ""))


def cmd_skills_search(args) -> int:
    if not 1 <= args.limit <= 100:
        print("agent_connect: --limit must be between 1 and 100",
              file=sys.stderr)
        return 2
    params = {"q": args.query or "", "limit": args.limit}
    if args.category:
        params["category"] = args.category
    status, data = request(
        "GET", "/skills/search?" + urllib.parse.urlencode(params))
    if status != 200 or args.json:
        return emit(status, data)
    results = data.get("results", []) if isinstance(data, dict) else []
    total = data.get("total", len(results)) if isinstance(data, dict) else 0
    index = data.get("index", {}) if isinstance(data, dict) else {}
    header = f"{total} skill(s) found, showing {len(results)}"
    if index.get("stale"):
        header += " (index is a stale cache copy)"
    print(header)
    for entry in results:
        line = str(entry.get("slug") or "?")
        if entry.get("name"):
            line += f"\t{entry['name']}"
        if entry.get("category"):
            line += f" [{entry['category']}]"
        # Stars are reputation, not safety; unknown stays "stars ?",
        # never a fabricated 0. Risk grade always shown next to it.
        stars = entry.get("stars")
        line += f" stars={stars if isinstance(stars, int) else '?'}"
        if entry.get("risk"):
            line += f" risk={entry['risk']}"
        if entry.get("description"):
            line += f" - {entry['description']}"
        print(line)
    if results:
        print("read one with: skills-get <slug>   "
              "install with: skills-install <slug>")
        print("stars = reputation, not safety; check risk + full text")
    return 0


def _fetch_skill(slug: str):
    """(status, payload) for GET /skills/{slug}; slug pre-validated."""
    return request("GET", f"/skills/{urllib.parse.quote(slug, safe='')}")


def cmd_skills_get(args) -> int:
    if not _valid_slug(args.slug):
        print(f"agent_connect: invalid skill slug: {args.slug!r}",
              file=sys.stderr)
        return 2
    status, data = _fetch_skill(args.slug)
    if status != 200 or args.json:
        return emit(status, data)
    content = data.get("content", "") if isinstance(data, dict) else ""
    sys.stdout.write(content)
    if content and not content.endswith("\n"):
        sys.stdout.write("\n")
    return 0


def _install_target_problem(parent: str, target_dir: str,
                            target: str):
    """Why skills-install must not write to this target, or None.

    Checked before the Hub fetch and again right before writing, so a
    symlink swapped in during the fetch is still refused; the open
    itself also uses O_NOFOLLOW where the platform has it.
    """
    if os.path.lexists(parent) and not os.path.isdir(parent):
        return f"--dir {parent} is not a directory"
    if os.path.islink(target_dir):
        return f"refusing to write through symlink {target_dir}"
    if os.path.lexists(target_dir) and not os.path.isdir(target_dir):
        return f"{target_dir} is not a directory"
    # Containment on resolved paths: a symlinked <dir>/<slug> (or any
    # symlinked component below the parent) resolves outside
    # realpath(parent)/<slug> even though abspath looks contained.
    expected = os.path.join(os.path.realpath(parent),
                            os.path.basename(target_dir))
    if os.path.realpath(target_dir) != expected:
        return (f"refusing to write outside {parent}: "
                f"{target_dir} resolves elsewhere")
    if os.path.islink(target):
        return f"refusing to write through symlink {target}"
    if os.path.lexists(target) and not os.path.isfile(target):
        return f"{target} is not a regular file"
    return None


def _pin_install_parent(parent: str):
    """Pin the --dir parent directory before the Hub fetch.

    Returns (fd, None) when pinned, (None, None) when the platform
    cannot pin (no dir_fd/O_NOFOLLOW, e.g. Windows: caller falls
    back to the checked path), or (None, message) on error. Pinning
    only the <slug> directory still left the parent component
    exposed: swapping --dir itself for a symlink after the last
    check redirected a full-path open outside. With the parent fd
    held from before the fetch, slug creation/open/write are all
    relative to it, so a later rename/symlink swap of any path
    component cannot redirect the write. realpath first so an
    intentionally symlinked --dir pins its real directory.
    """
    if not (os.open in os.supports_dir_fd
            and os.mkdir in os.supports_dir_fd
            and hasattr(os, "O_NOFOLLOW")
            and hasattr(os, "O_DIRECTORY")):
        return None, None
    try:
        os.makedirs(parent, exist_ok=True)
    except OSError as exc:
        return None, f"cannot create {parent}: {exc}"
    try:
        fd = os.open(os.path.realpath(parent),
                     os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        return None, f"cannot open {parent}: {exc}"
    return fd, None


def cmd_skills_install(args) -> int:
    if not _valid_slug(args.slug):
        print(f"agent_connect: invalid skill slug: {args.slug!r} "
              "(letters/digits/._- only, no path separators)",
              file=sys.stderr)
        return 2
    # --dir is the parent skills directory; the skill always lands in
    # <dir>/<slug>/SKILL.md (slug is whitelisted, so no traversal).
    parent = os.path.abspath(
        os.path.expanduser(args.dir or DEFAULT_SKILLS_DIR))
    target_dir = os.path.join(parent, args.slug)
    target = os.path.join(target_dir, "SKILL.md")
    problem = _install_target_problem(parent, target_dir, target)
    if problem:
        print(f"agent_connect: {problem}", file=sys.stderr)
        return 1
    if os.path.exists(target) and not args.force:
        print(f"agent_connect: {target} already exists; "
              "pass --force to overwrite", file=sys.stderr)
        return 1
    parent_fd, pin_error = _pin_install_parent(parent)
    if pin_error:
        print(f"agent_connect: {pin_error}", file=sys.stderr)
        return 1
    try:
        return _skills_install_fetch_and_write(
            args, parent, target_dir, target, parent_fd)
    finally:
        if parent_fd is not None:
            os.close(parent_fd)


def _skills_install_fetch_and_write(args, parent, target_dir, target,
                                    parent_fd) -> int:
    status, data = _fetch_skill(args.slug)
    if status != 200:
        return emit(status, data)
    content = data.get("content") if isinstance(data, dict) else None
    if not isinstance(content, str) or not content.strip():
        print("agent_connect: Hub returned no skill content; "
              "nothing written", file=sys.stderr)
        return 1
    raw = content.encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()
    integrity = data.get("integrity") if isinstance(data, dict) else None
    declared = integrity.get("sha256") if isinstance(integrity, dict) \
        else None
    if not isinstance(declared, str) or not declared:
        print("agent_connect: Hub response has no integrity.sha256; "
              "refusing to write unverified content", file=sys.stderr)
        return 1
    if declared != digest:
        print("agent_connect: content sha256 does not match the Hub's "
              "integrity record; nothing written", file=sys.stderr)
        return 1
    # skills-sync pin: the owner approved one snapshot (sha256 +
    # risk ack). If the index moved between the sync check and
    # this fetch, refuse instead of silently landing the new
    # version. Manual skills-install sets no pin and is unchanged.
    snapshot_sha = getattr(args, "snapshot_sha256", None)
    if snapshot_sha:
        if digest != snapshot_sha:
            print("agent_connect: content changed since the owner "
                  "approved this install (snapshot sha256 mismatch); "
                  "nothing written. Re-install in Octopus to "
                  "approve the current version.", file=sys.stderr)
            return 1
        skill = data.get("skill") if isinstance(
            data.get("skill"), dict) else {}
        if (skill.get("dangerous") is True
                or _is_dangerous_risk(skill.get("risk"))) \
                and not getattr(args, "risk_acknowledged", False):
            print("agent_connect: current risk grade is dangerous/"
                  "malformed and was never acknowledged; nothing "
                  "written. Re-install in Octopus to approve it.",
                  file=sys.stderr)
            return 1
    # Re-check after the fetch: the target may have been swapped for a
    # symlink while the request was in flight.
    problem = _install_target_problem(parent, target_dir, target)
    if problem:
        print(f"agent_connect: {problem}", file=sys.stderr)
        return 1
    try:
        if parent_fd is not None:
            # Create <slug> relative to the pinned parent, never by
            # full path: the path may have been swapped for a
            # symlink during the fetch.
            try:
                os.mkdir(args.slug, 0o755, dir_fd=parent_fd)
            except FileExistsError:
                pass
        else:
            os.makedirs(target_dir, exist_ok=True)
    except OSError as exc:
        print(f"agent_connect: cannot create {target_dir}: {exc}",
              file=sys.stderr)
        return 1
    problem = _install_target_problem(parent, target_dir, target)
    if problem:
        print(f"agent_connect: {problem}", file=sys.stderr)
        return 1
    # O_EXCL when not forcing closes the check-then-write race;
    # O_NOFOLLOW (POSIX) makes even a last-instant symlink swap of
    # the file fail instead of writing through it. O_NOFOLLOW only
    # covers the last path component, though: swapping the <slug>
    # directory itself for a symlink between the check above and
    # the open would still write outside, and pinning <slug> by
    # full path still left the parent component exposed. So the
    # parent was pinned before the fetch (parent_fd) and <slug>
    # is opened relative to it, O_NOFOLLOW; SKILL.md is created
    # relative to that slug fd. The fds hold the directory
    # inodes, so a later rename/symlink swap of any path
    # component cannot redirect the write. Platforms without
    # dir_fd/O_NOFOLLOW (Windows) fall back to the checked path.
    # The file is plain text and is never executed by this script.
    flags = os.O_WRONLY | os.O_CREAT | (
        os.O_TRUNC if args.force else os.O_EXCL)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    dir_fd = None
    if parent_fd is not None:
        try:
            dir_fd = os.open(
                args.slug,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                dir_fd=parent_fd)
            pinned = os.fstat(dir_fd)
            current = os.stat(target_dir)
        except OSError as exc:
            if dir_fd is not None:
                os.close(dir_fd)
            print(f"agent_connect: cannot write {target}: {exc}",
                  file=sys.stderr)
            return 1
        if (os.path.islink(target_dir)
                or (pinned.st_dev, pinned.st_ino)
                != (current.st_dev, current.st_ino)):
            os.close(dir_fd)
            print(f"agent_connect: refusing to write through "
                  f"symlink {target_dir}", file=sys.stderr)
            return 1
    try:
        try:
            if dir_fd is not None:
                fd = os.open("SKILL.md", flags, 0o644, dir_fd=dir_fd)
            else:
                fd = os.open(target, flags, 0o644)
        except FileExistsError:
            print(f"agent_connect: {target} already exists; "
                  "pass --force to overwrite", file=sys.stderr)
            return 1
        except OSError as exc:
            print(f"agent_connect: cannot write {target}: {exc}",
                  file=sys.stderr)
            return 1
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(raw)
        except OSError as exc:
            print(f"agent_connect: cannot write {target}: {exc}",
                  file=sys.stderr)
            return 1
        if dir_fd is not None:
            # The write went to the pinned directories; if either
            # path component was swapped mid-write it no longer
            # names the pinned inode, so do not claim an install
            # at target. Both inodes are re-checked: parent and
            # <slug>.
            try:
                pinned_parent = os.fstat(parent_fd)
                current_parent = os.stat(parent)
                pinned = os.fstat(dir_fd)
                current = os.stat(target_dir)
                unchanged = (
                    not os.path.islink(target_dir)
                    and (pinned_parent.st_dev, pinned_parent.st_ino)
                    == (current_parent.st_dev, current_parent.st_ino)
                    and (pinned.st_dev, pinned.st_ino)
                    == (current.st_dev, current.st_ino))
            except OSError:
                unchanged = False
            if not unchanged:
                print(f"agent_connect: {target_dir} changed during "
                      "install; not installed at the target path",
                      file=sys.stderr)
                return 1
    finally:
        if dir_fd is not None:
            os.close(dir_fd)
    print(f"installed {args.slug} -> {target} "
          f"({len(raw)} bytes, sha256 {digest})")
    print("text only, nothing executed; read it before following it")
    return 0


# Secret names the Hub accepts (app/secret_vault.py NAME_PATTERN).
SECRET_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def cmd_secrets_list(args) -> int:
    status, data = request("GET", "/agent/secrets")
    if status != 200 or args.json:
        return emit(status, data)
    for entry in data if isinstance(data, list) else []:
        print(entry.get("name", "?"))
    return 0


def cmd_secrets_get(args) -> int:
    if not SECRET_NAME_RE.match(args.name or ""):
        print(f"agent_connect: invalid secret name: {args.name!r}",
              file=sys.stderr)
        return 2
    status, data = request(
        "GET", f"/agent/secrets/{urllib.parse.quote(args.name, safe='')}")
    if status != 200:
        # Error body carries only the Hub's fixed code, never a value.
        detail = data.get("detail", data) if isinstance(data, dict) else data
        print(f"agent_connect: secrets get failed: HTTP {status} {detail}",
              file=sys.stderr)
        return 1
    value = data.get("value") if isinstance(data, dict) else None
    if not isinstance(value, str):
        print("agent_connect: Hub returned no secret value",
              file=sys.stderr)
        return 1
    # The value goes to stdout only, for the calling process to capture
    # (e.g. KEY=$(agent_connect.py secrets get my-key)). It is never
    # written to a log or state file by this script.
    sys.stdout.write(value)
    if not value.endswith("\n"):
        sys.stdout.write("\n")
    return 0


