def _as_dict(value, ids, rule="REG-02"):
    """Container type guard (B-CRASH-R46): non-object
    containers cite a closed ID, never crash."""
    if isinstance(value, dict):
        return value
    ids.add(rule)
    return {}


def _schema_ids(name, data):
    ids = set()
    if not isinstance(data, dict):
        return {"FMT-JSON-02"}
    if name == "runway-mcp.json":
        if set(data) != {"mcpServers"}:
            ids.add("REG-02")
        servers = _as_dict(data.get("mcpServers"), ids)
        if set(servers) != {"runway"}:
            ids.add("REG-02")
        srv = _as_dict(servers.get("runway"), ids)
        if set(srv) != {"type", "url"}:
            ids.add("REG-02")
        if srv.get("type") != "http":
            ids.add("FMT-ID-05")
        if srv.get("url") != OFFICIAL_MCP_URL:
            ids.add("REG-02")
        ids |= _url_ids(str(srv.get("url", "")),
                        {"mcp.runwayml.com"})
    elif name in _LOCAL_ID:
        if set(data) != {"mcpServers"}:
            ids.add("REG-02")
        servers = _as_dict(data.get("mcpServers"), ids)
        if set(servers) != {"octopus"}:
            ids.add("REG-02")
        srv = _as_dict(servers.get("octopus"), ids)
        if set(srv) != {"command", "args", "env"}:
            ids.add("REG-02")
        if srv.get("command") != "python3":
            ids.add("FMT-CMD-01")
        args = srv.get("args")
        ids |= _args_ids(args if isinstance(args, list) else [])
        if not (isinstance(args, list) and len(args) == 1
                and isinstance(args[0], str)
                and args[0].endswith(
                    ">/fleet-kit/mcp_server.py")
                and args[0].startswith("<")):
            ids.add("REG-02")
        env = _as_dict(srv.get("env"), ids)
        if set(env) != {"FLEET_HUB_URL", "FLEET_AGENT_ID",
                        "FLEET_AGENT_API_KEY"}:
            ids.add("REG-02")
        for k in env:
            if not _ENV_NAME_RE.fullmatch(str(k)):
                ids.add("FMT-ID-02")
        if env.get("FLEET_AGENT_ID") != _LOCAL_ID[name]:
            ids.add("REG-02")
        agent_id = str(env.get("FLEET_AGENT_ID", ""))
        if len(agent_id) > 32 or not _SLUG_RE.fullmatch(agent_id):
            ids.add("FMT-ID-01")
        hub = env.get("FLEET_HUB_URL")
        if hub != "http://127.0.0.1:8000" \
                and not _is_placeholder(str(hub)):
            ids.add("FMT-ENV-01")
        ids |= _env_value_ids(str(env.get("FLEET_AGENT_API_KEY", "")))
    elif name == "cursor-mcp-remote.json":
        if set(data) != {"mcpServers"}:
            ids.add("REG-02")
        servers = _as_dict(data.get("mcpServers"), ids)
        if set(servers) != {"octopus"}:
            ids.add("REG-02")
        srv = _as_dict(servers.get("octopus"), ids)
        if set(srv) != {"url"}:
            ids.add("REG-02")
        if srv.get("url") != _REMOTE_URL:
            ids.add("REG-02")
        ids |= _url_ids(str(srv.get("url", "")),
                        {"octopus.example.com"})
    elif name == "grok-bot-connector.json":
        if set(data) != {"_comment", "name", "type",
                         "server_url", "http_headers",
                         "oauth_client_id",
                         "oauth_client_secret"}:
            ids.add("REG-02")
        if data.get("name") != "Octopus":
            ids.add("FMT-ID-04")
        if data.get("type") != "Remote HTTPS":
            ids.add("FMT-ID-05")
        if data.get("server_url") != _REMOTE_URL:
            ids.add("REG-02")
        ids |= _url_ids(str(data.get("server_url", "")),
                        {"octopus.example.com"})
        if data.get("http_headers") != {}:
            ids.add("FMT-ID-03")
        if data.get("oauth_client_id") != "" \
                or data.get("oauth_client_secret") != "":
            ids.add("REG-02")
    elif name == "grok-connector.json":
        if set(data) != {"_comment", "name", "type",
                         "server_url", "auth"}:
            ids.add("REG-02")
        if data.get("name") != "Octopus":
            ids.add("FMT-ID-04")
        if data.get("type") != "Custom MCP connector":
            ids.add("FMT-ID-05")
        if data.get("server_url") != _REMOTE_URL:
            ids.add("REG-02")
        ids |= _url_ids(str(data.get("server_url", "")),
                        {"octopus.example.com"})
        if data.get("auth") != _GROK_AUTH:
            ids.add("FMT-ID-05")
    comment = data.get("_comment")
    if comment is not None:
        if not isinstance(comment, str) or len(comment) > 500 \
                or any(ord(c) < 0x20 for c in str(comment)):
            ids.add("FMT-ID-06")
        else:
            ids |= _prose_ids(comment)
    return ids


def _word_case_ok(word):
    """Word case pattern: lower/upper/title/camel with
    segments of length >=2 (JavaScript, PostgreSQL,
    McDonald, iPhone); alternating-case gibberish
    (aBcDeFgHiJ) is not a prose word."""
    if word.islower() or word.isupper() or word.istitle():
        return True
    parts = re.findall(
        r"[A-Z]+(?![a-z])|[A-Z][a-z]+|[a-z]+", word)
    if "".join(parts) != word:
        return False
    return all(len(part) >= 2 for part in parts[1:]) and (
        len(parts[0]) >= 2 or len(parts) > 1)


def _prose_token_ok(token):
    """Comment prose token whitelist (B-FB-R52): word
    (any case pattern above, any length), hyphen/slash/
    dot compounds of words, env identifier, number,
    date, version, numeric expressions (2x2, 16:9,
    50%, a+b), short alphanumeric forms (v2beta,
    base64, sha256), no-userinfo URL; wrap strips
    symmetrically. Credential-shape alphanumeric
    (hunter2x, password1) is not a prose token."""
    t = token.strip(_WRAP_OPEN + _WRAP_CLOSE).rstrip(".,;:!?")
    t = t.strip(_WRAP_OPEN + _WRAP_CLOSE)
    if not t:
        return True
    if re.fullmatch(r"[A-Za-z]+(?:[-'][A-Za-z]+)*", t):
        for w in re.split(r"[-']", t):
            if not _word_case_ok(w):
                return False
            low = w.lower()
            if len(low) >= 12:
                # Long prose words (documentation,
                # configuration) vs alphabet-run /
                # vowel-starved gibberish tokens.
                run = best = 1
                for a, b in zip(low, low[1:]):
                    run = run + 1 if ord(b) - ord(a) == 1 \
                        else 1
                    best = max(best, run)
                vowels = sum(
                    c in "aeiouy" for c in low)
                if best >= 8 or vowels / len(low) < 0.2:
                    return False
        return True
    if re.fullmatch(
            r"[A-Za-z]+(?:/[A-Za-z]+)+", t):
        return all(_word_case_ok(w) for w in t.split("/"))
    if re.fullmatch(
            r"[A-Za-z]+(?:\.[A-Za-z]+)+", t):
        return all(_word_case_ok(w) for w in t.split("."))
    if _ENV_NAME_RE.fullmatch(t):
        return True
    if re.fullmatch(r"\d+", t):
        return True
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", t):
        return True
    if re.fullmatch(r"v\d+(?:\.\d+)*[a-z]*"
                    r"|\d+(?:\.\d+)+", t):
        return True
    if re.fullmatch(
            r"\d+[x\u00d7]\d+|\d+:\d+(?::\d+)?"
            r"|\d+(?:\.\d+)?%|[A-Za-z]\+[A-Za-z]"
            r"|\d+-\d+|\d+/\d+", t):
        return True
    if re.fullmatch(r"[A-Za-z]{1,4}\d+[A-Za-z]{0,2}", t) \
            or re.fullmatch(r"\d+[A-Za-z]{1,3}", t):
        return True
    # Segment compound (B-FB-R53): 2-3 segments joined
    # by - . / , at least one digit segment and one
    # letter segment; letter segments are upper (1-8)
    # or Titlecase (>=3), digit segments 1-4 digits
    # with optional 1-2 letter tail, or digit-led
    # lowercase word segment. Lowercase-led compounds
    # (utf-8, hunter-2) stay credential-shape.
    if len(t) <= 16 and re.fullmatch(
            r"[A-Za-z0-9]+(?:[-./][A-Za-z0-9]+){1,2}", t):
        segs = re.split(r"[-./]", t)
        def _seg_ok(seg):
            if re.fullmatch(r"\d{1,4}[A-Za-z]{0,2}", seg):
                return True
            if re.fullmatch(r"[A-Z]{1,8}", seg):
                return True
            if re.fullmatch(r"[A-Z][a-z]{2,7}", seg):
                return True
            if re.fullmatch(r"\d{1,4}[a-z]{2,}", seg):
                return True
            return False
        if all(_seg_ok(seg) for seg in segs) \
                and any(c.isdigit() for c in t) \
                and any(c.isalpha() for c in t) \
                and not re.fullmatch(r"[a-z]+", segs[0]):
            return True
    if re.fullmatch(
            r"https?://[A-Za-z0-9.-]+(?:/[A-Za-z0-9._~/-]*)?",
            t) and "@" not in t:
        return True
    return False


def _comment_ids(line, pinned_bearer=False):
    ids = _prose_ids(line)
    body = line.lstrip("# ").strip()
    if pinned_bearer and body == (
        'bearer_token_env_var = "OCTOPUS_CODEX_AGENT_KEY"'
    ):
        return ids - {"LBL-04", "FMT-TOML-04"}
    # Comment grammar single pipeline (B-FB-R51): prose
    # token whitelist under an upper/titlecase heading
    # stays legal; env names trigger only in assignment
    # form; placeholder judged on the raw token; an
    # assignment separator (=/->/=>/:=) is itself
    # assignment form and a non-word-case first token
    # judges by value shape. True assignments reject.
    if body.startswith(("http://", "https://")) \
            and _prose_token_ok(body):
        return ids
    for view in _views(body):
        m = re.match(
            r"^[" + re.escape(_WRAP_OPEN) + r"]*"
            r"([A-Za-z0-9_](?:[A-Za-z0-9_\-.]*[A-Za-z0-9_])?)", view)
        if not m:
            continue
        span = _bound_span(view[m.end():])
        if not span:
            continue
        name = m.group(1)
        sep_text = view[m.end():m.end() + span[2]]
        rest = view[m.end() + span[2]:].strip()
        tokens = rest.split()
        if not tokens:
            continue
        raw_first = tokens[0].rstrip(".,;:!?")
        first = _clean_value(tokens[0])
        if _is_placeholder(raw_first) or _is_placeholder(first):
            continue
        if _pwd_path_legal(name, first):
            continue
        header = bool(re.fullmatch(
            r"[A-Za-z]+(?:-[A-Za-z0-9]+)+", name)) and bool(
            re.fullmatch(
                r"\d{4}-\d{2}-\d{2}|v?\d+(\.\d+)+",
                first)) and len(tokens) > 1
        if header:
            continue
        assignment = bool(re.search(
            r"=|->|=>|:=", sep_text)) or any(
            c in sep_text for c in "\u2261\u2254")
        single = len(tokens) == 1
        first_strong = bool(first) and (
            any(c.isdigit() for c in first)
            or any(c in "._~+/=-" for c in first.strip(
                "._~+/=-"))
            or (first.isalpha() and len(first) >= 12))
        # Alternating-case gibberish is value shape;
        # camel/title/lower/upper prose words are not
        # (B-FB-R52: no heading-case, first-token
        # length or titlecase gates).
        mixed = bool(re.fullmatch(r"[A-Za-z]+", first)) \
            and len(first) >= 8 \
            and not _word_case_ok(first)
        heading = name.isupper() or bool(
            re.fullmatch(r"[A-Z][a-z]+", name))
        prose = (
            not assignment
            and not _label_of(name)
            and all(_prose_token_ok(t) for t in tokens)
            and not mixed
            and not (single and first_strong
                     and not _prose_token_ok(first)))
        if prose:
            continue
        if mixed:
            ids.add("FMT-TOML-04")
            continue
        if assignment and not heading \
                and first.isalpha() and len(first) >= 8:
            ids.add("FMT-TOML-04")
            continue
        if _label_of(name):
            if _value_shape(first):
                ids.add("FMT-TOML-04")
            continue
        if assignment:
            if first_strong or mixed or (
                    _value_shape(first) and not (
                        first.isalpha() and first.istitle())) or (
                    len(tokens) >= 2 and all(
                        t.isalpha() and t.islower()
                        for t in tokens)):
                ids.add("FMT-TOML-04")
            continue
        if first_strong or (single and _value_shape(first)) \
                or (len(tokens) >= 2 and all(
                    t.isalpha() and t.islower()
                    for t in tokens)):
            ids.add("FMT-TOML-04")
    return ids


