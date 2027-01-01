def _scan_template(name, raw):
    """Return sorted rule IDs rejecting this template file."""
    ids = set()
    if "/" in name or "\\" in name or name in (".", "..") \
            or name not in _REGISTRY:
        ids.add("REG-01")
        if _brand_component(name):
            ids.add("LBL-05")
        # Still strong-scan content for matrix accounting.
        try:
            ids |= _strong_ids(raw.decode("utf-8", "replace"))
        except Exception:
            pass
        return sorted(ids & _RULE_IDS)
    if _brand_component(name):
        ids.add("LBL-05")
    if len(raw) > 4096:
        ids.add("FMT-SIZE-01")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return ["FMT-JSON-01"]
    lines = text.splitlines()
    if len(lines) > 100 or any(
        len(line.encode()) > 512 for line in lines
    ):
        ids.add("FMT-SIZE-01")
    ids |= _strong_ids(text)  # raw double-scan (M3)
    if name.endswith(".json"):
        try:
            data = _strict_json(text)
        except Exception:
            ids.add("FMT-JSON-01")
            return sorted(ids & _RULE_IDS)
        if not isinstance(data, dict):
            ids.add("FMT-JSON-02")
        ids |= _json_shape_ids(data)
        ids |= _schema_ids(name, data)
    elif name == "codex-config.toml":
        if '"""' in text or "'''" in text:
            ids.add("FMT-TOML-03")
        bearer = 0
        for line in lines:
            if line.strip().startswith("#"):
                pinned = line.strip().lstrip("# ").strip() == 'bearer_token_env_var = "OCTOPUS_CODEX_AGENT_KEY"'
                bearer += pinned
                ids |= _comment_ids(line.strip(), pinned)
        if bearer > 1:
            ids.add("FMT-TOML-04")
        if _tomllib is None:
            ids.add("FMT-TOML-01")
        else:
            try:
                data = _tomllib.loads(text)
            except Exception:
                ids.add("FMT-TOML-01")
                data = {}
            if set(data) != {"mcp_servers"}:
                ids.add("FMT-TOML-02")
            servers = _as_dict(data.get("mcp_servers"), ids,
                               "FMT-TOML-02")
            if set(servers) != {"octopus"}:
                ids.add("FMT-TOML-02")
            srv = _as_dict(servers.get("octopus"), ids,
                           "FMT-TOML-02")
            if set(srv) != {"url", "auth"}:
                ids.add("FMT-TOML-02")
            if srv.get("url") != _REMOTE_URL:
                ids.add("REG-02")
            ids |= _url_ids(str(srv.get("url", "")),
                            {"octopus.example.com"})
            if srv.get("auth") != "oauth":
                ids.add("FMT-ID-05")
            for k, v in srv.items():
                if not isinstance(v, str):
                    ids.add("FMT-TOML-04")
                ids |= _parsed_string_ids(k, v)
            # Quoted-key second layer: parsed keys may still
            # carry literal \u/\U sequences.
            for table in (servers, srv):
                for k, v in table.items():
                    view = _second_layer(str(k))
                    if view != str(k) and _label_of(view) \
                            and isinstance(v, str) \
                            and v != "" and not _is_placeholder(
                                _clean_value(v)) \
                            and not _pwd_path_legal(
                                view, _clean_value(v)):
                        ids.add("LBL-04")
    elif name.endswith(".env.example"):
        assignments = []
        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("#"):
                ids |= _comment_ids(stripped)
            else:
                assignments.append(stripped)
        if assignments != ["RUNWAYML_API_SECRET="]:
            ids.add("REG-02")
            for line in assignments:
                m = re.match(r"^([^=:\s]+)\s*[:=]\s*(.*)$", line)
                if m:
                    if not _ENV_NAME_RE.fullmatch(m.group(1)):
                        ids.add("FMT-ID-02")
                    if _label_of(m.group(1)) and not _is_placeholder(
                        m.group(2).strip().strip("\"'")
                    ):
                        ids.add("LBL-04")
                    ids |= _env_value_ids(m.group(2).strip())
    return sorted(ids & _RULE_IDS)


def _assert_template_ok(name, raw):
    ids = _scan_template(name, raw)
    assert not ids, f"{name}: rejected {ids} (value not echoed)"


def _scan_registry_dir(root):
    """Registry + LNK checks over a template directory."""
    ids = set()
    root = Path(root)
    try:
        root_stat = root.lstat()
    except OSError:
        return ["REG-01"]
    if _stat.S_ISLNK(root_stat.st_mode):
        return ["LNK-01"]
    if not _stat.S_ISDIR(root_stat.st_mode):
        return ["REG-01"]
    names = set()
    total = 0
    try:
        entries = sorted(root.iterdir(), key=lambda p: p.name)
    except OSError:
        return ["REG-01"]
    for entry in entries:
        names.add(entry.name)
        try:
            st = entry.lstat()
        except OSError:
            ids.add("LNK-02")
            continue
        if _stat.S_ISLNK(st.st_mode) \
                or not _stat.S_ISREG(st.st_mode):
            ids.add("LNK-01")
            continue
        if st.st_nlink != 1:
            ids.add("LNK-03")
        fd = None
        try:
            flags = os.O_RDONLY
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            fd = os.open(entry, flags)
            fst = os.fstat(fd)
            if not _stat.S_ISREG(fst.st_mode) \
                    or (fst.st_dev, fst.st_ino) != (
                        st.st_dev, st.st_ino):
                ids.add("LNK-02")
            raw = os.read(fd, 65536)
        except OSError:
            ids.add("LNK-02")
            continue
        finally:
            if fd is not None:
                os.close(fd)
        total += len(raw)
        ids.update(_scan_template(entry.name, raw))
    if names != set(_REGISTRY):
        ids.add("REG-01")
    if total > 32768:
        ids.add("FMT-SIZE-01")
    return sorted(ids & _RULE_IDS)

def _doc_ids(doc):
    """Docs full text, line by line: STR + prose binding,
    citing FMT-DOC-01 (B-DOC-R46). Pinned URLs/values stay
    legal (matrix proves)."""
    ids = set()
    for line in doc.splitlines():
        line_ids = _prose_ids(line)
        if line_ids:
            ids |= line_ids
            ids.add("FMT-DOC-01")
    return ids


