def _binding_ids(text):
    """Exact-label binding over the single grammar.

    Identifier candidates parse at every word start with
    symmetric wrap layers; each chunk-boundary prefix is
    component-matched, so glue runs, camel suffixes and
    numeric instance suffixes share one judgement with
    CLI, query and fragment entry points."""
    ids = set()
    _roots = ("api", "secret", "access", "auth", "bearer",
              "refresh", "session", "password", "passwd",
              "passphrase", "token", "credential",
              "authorization", "cookie", "private",
              "client", "shared", "signing", "encryption",
              "master", "otp", "totp", "idtoken", "sig",
              "jwt", "code", "sid", "pass", "pwd", "pw",
              "passcode", "pswd", "cred", "key")
    if not any(root in text.lower() for root in _roots) \
            and "\u0001" not in text \
            and not any(c in text for label in _CN_LABELS
                        for c in label):
        return ids
    for start in range(len(text)):
        if not (text[start].isalnum()
                or text[start] in "_\u0001"):
            continue
        if start and (text[start - 1].isalnum()
                      or text[start - 1] in "_\u0001"):
            continue
        m = _IDENT_RE.match(text, start)
        if not m:
            continue
        ident = m.group(0)
        # Chunk-boundary prefixes of the maximal ident.
        ends = [len(ident)]
        for gm in _GLUE_RE.finditer(ident):
            ends.append(gm.start())
        for end in ends:
            candidate = ident[:end]
            if not _label_match(
                    _components(candidate), _LABELS):
                continue
            bound = _bound_value(text[start + end:])
            if not bound:
                continue
            raw, strict = bound
            token = _clean_value(raw)
            if _is_placeholder(token) or _pwd_path_legal(
                    candidate, token):
                continue
            if token.lower() in ("bearer", "basic"):
                continue
            if _value_shape(token, strict=strict):
                ids.add("LBL-04")
                break
    for label in _CN_LABELS:
        pattern = r"\s*".join(re.escape(c) for c in label)
        for m in re.finditer(pattern, text):
            rest = text[m.end():]
            bound = _bound_value(rest)
            strict = False
            if bound:
                raw, strict = bound
            else:
                sep = re.match(
                    r"[\]\)\}>\"'`]*\s+", rest)
                if not sep:
                    continue
                vm = _VALUE_RE.match(rest[sep.end():])
                if not vm:
                    continue
                raw, strict = vm.group(0), True
            token = _clean_value(raw)
            if not _is_placeholder(token) and _value_shape(
                    token, strict=strict):
                ids.add("LBL-03")
                ids.add("LBL-04")
    # CLI entry: same components, same separator grammar
    # (space tier opted in), same clean value.
    for m in re.finditer(
            r"--?([A-Za-z0-9_](?:[A-Za-z0-9_\-./]*[A-Za-z0-9])?)", text):
        if not _label_match(_components(m.group(1)), _LABELS):
            continue
        bound = _bound_value(text[m.end():], allow_space=True)
        if not bound:
            continue
        token = _clean_value(bound[0])
        if not _is_placeholder(token) \
                and not _pwd_path_legal(m.group(1), token) \
                and _value_shape(token):
            ids.add("LBL-04")
    # Query + fragment entry: ? & ; | # delimiters, same
    # separator grammar, query value terminators.
    for m in re.finditer(
            r"[?&#;|]([A-Za-z0-9_](?:[A-Za-z0-9_\-./]*[A-Za-z0-9])?)", text):
        if not _label_match(_components(m.group(1)),
                            _QUERY_LABELS | _LABELS):
            continue
        bound = _bound_value(text[m.end():],
                             terminators="&;|#\"\'`,")
        if not bound:
            continue
        token = _clean_value(bound[0])
        if not _is_placeholder(token) \
                and not _pwd_path_legal(m.group(1), token) \
                and _value_shape(token):
            ids.add("LBL-02")
            ids.add("LBL-04")
    return ids


def _views(text):
    """Normalisation views for STR+LBL: NFKC (fullwidth
    separators), percent, HTML entity, zero-width/format
    strip, second-layer \\u/\\U, full _normalize
    (escape decode + confusable fold, B-ESC-R52) -- two
    rounds of combos. Each transform is gated on the
    characters it can change, so plain ASCII prose
    stays a single view (B-PERF-R52)."""
    seen = {text}
    frontier = [text]
    for _ in range(2):
        nxt = []
        for view in frontier:
            cands = []
            non_ascii = not view.isascii()
            if non_ascii:
                cands.append(
                    unicodedata.normalize("NFKC", view))
                cands.append("".join(
                    c for c in view
                    if unicodedata.category(c) != "Cf"))
                cands.append(_normalize(view))
                cands.append("".join(
                    "\u0001" if ord(c) > 127 and c.isalpha() and not (0x2E80 <= ord(c) <= 0x9FFF or 0xF900 <= ord(c) <= 0xFAFF)
                    else c for c in view))
                if any(c in view for c in _MU_CHARS):
                    cands.append(_normalize(
                        view.translate(
                            {ord(c): "m" for c in _MU_CHARS})))
            if "&" in view:
                cands.append(html.unescape(view))
            if "\\" in view:
                cands.append(_second_layer(view))
                cands.append(_decode_escapes(view))
                if not non_ascii:
                    cands.append(_normalize(view))
            if "%" in view:
                pct = _percent_view(view)
                if pct is not None:
                    cands.append(pct)
            for cand in cands:
                if cand not in seen:
                    seen.add(cand)
                    nxt.append(cand)
        frontier = nxt
        if not frontier:
            break
    return seen


def _prose_ids(line):
    """Prose: STR + label binding on every view (B-LBL/B-ENC)."""
    ids = set()
    for view in _views(line):
        ids |= _strong_ids(view)
        ids |= _binding_ids(view)
    ids |= _placeholder_inner_ids(line)
    return ids


def _brand_component(text):
    tokens = re.split(r"[^A-Za-z0-9]+", str(text).lower())
    return "midjourney" in tokens or "mj" in tokens


def _url_ids(url, allowed_hosts):
    ids = set()
    if len(url) > 300 or any(
        c in url for c in "%\\ \t\n\r;"
    ):
        ids.add("FMT-URL-07")
    if "@" in url:
        ids.add("FMT-URL-02")
    if "?" in url:
        ids.add("FMT-URL-03")
    if "#" in url:
        ids.add("FMT-URL-04")
    try:
        parsed = urlparse(url)
        _host_probe = parsed.hostname
        _port_probe = parsed.port
    except ValueError:
        # B-CRASH-R48: malformed bracket host cites an ID.
        return ids | {"FMT-URL-05", "FMT-URL-06"}
    if url == "http://127.0.0.1:8000":
        return ids - {"FMT-URL-07"}
    if parsed.scheme != "https":
        ids.add("FMT-URL-01")
    port = _port_probe
    if port not in (None, 443):
        ids.add("FMT-URL-06")
    host = _host_probe or ""
    if host not in allowed_hosts:
        ids.add("FMT-URL-05")
    if len(host) > 253 or any(
        not re.fullmatch(
            r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?", label
        )
        for label in host.split(".")
    ):
        ids.add("FMT-URL-05")
    # Path segment grammar 1..64 (N1.5): empty segments
    # (double slash / trailing slash) reject FMT-URL-07
    # (B-FMT-R47); bare root carries no segment.
    if parsed.path in ("", "/"):
        segments = []
    else:
        segments = parsed.path.split("/")[1:]
    if len(segments) > 8 or len(parsed.path) > 200 or any(
        not re.fullmatch(r"[a-z0-9-]{1,64}", s)
        for s in segments
    ):
        ids.add("FMT-URL-07")
    if _brand_component(host) or any(
        _brand_component(s) for s in segments
    ):
        ids.add("LBL-05")
    return ids


def _args_ids(args):
    ids = set()
    if not isinstance(args, list) or len(args) > 8:
        return {"FMT-ARG-01"}
    for item in args:
        if not isinstance(item, str) or not 1 <= len(item) <= 300:
            ids.add("FMT-ARG-01")
            continue
        if any(ord(c) < 0x20 or ord(c) == 0x7f for c in item):
            ids.add("FMT-ARG-02")
        if "\\" in item or "://" in item or "%" in item \
                or item.startswith("~") or item.startswith("-"):
            ids.add("FMT-ARG-03")
        segments = item.split("/")
        if len(segments) > 8:
            ids.add("FMT-ARG-02")
        for seg in segments:
            if seg in (".", ".."):
                ids.add("FMT-ARG-04")
            elif seg.startswith("<") and seg.endswith(">"):
                inner = seg[1:-1]
                if len(seg) > 80 or "<" in inner \
                        or ">" in inner or not inner.strip() \
                        or any(ord(c) < 0x20 or ord(c) == 0x7f
                               for c in seg):
                    ids.add("FMT-ARG-02")
                ids |= _placeholder_inner_ids(seg)
            elif not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", seg):
                ids.add("FMT-ARG-02")
            if _brand_component(seg):
                ids.add("LBL-05")
    return ids


def _env_value_ids(value):
    if _is_placeholder(value):
        return _strong_ids(str(value)) \
            | _placeholder_inner_ids(str(value))
    return {"FMT-ENV-01"} | _strong_ids(str(value))


def _parsed_string_ids(key, value):
    """Parsed key/value: STR + second layer + percent + LBL."""
    ids = set()
    for text in (str(key), str(value)):
        ids |= _strong_ids(text)
        view = _second_layer(text)
        if view != text:
            ids |= _strong_ids(view)
            if _label_of(view) and not _is_placeholder(str(value)):
                ids.add("LBL-04")
        pct = _percent_view(text)
        if pct is not None:
            ids |= _strong_ids(pct)
    if isinstance(value, str):
        ids |= _prose_ids(value)
    if _label_of(key) and isinstance(value, str) \
            and not _is_placeholder(
                _clean_value(value)) \
            and value != "" and not _pwd_path_legal(
                str(key), _clean_value(value)):
        ids.add("LBL-04")
    if _brand_component(key):
        ids.add("LBL-05")
    return ids


def _json_shape_ids(data):
    ids = set()
    keys = 0

    def walk(node, depth):
        nonlocal keys
        if depth > 6:
            ids.add("FMT-JSON-03")
            return
        if isinstance(node, dict):
            keys += len(node)
            for k, v in node.items():
                if len(str(k)) > 512:
                    ids.add("FMT-JSON-04")
                ids.update(_parsed_string_ids(k, v)
                           if isinstance(v, str)
                           else _strong_ids(str(k)))
                if _brand_component(k):
                    ids.add("LBL-05")
                walk(v, depth + 1)
        elif isinstance(node, list):
            for v in node:
                walk(v, depth + 1)
        elif isinstance(node, str):
            if len(node) > 512:
                ids.add("FMT-JSON-04")
        elif isinstance(node, bool) or node is None:
            ids.add("REG-02")
        elif isinstance(node, (int, float)):
            ids.add("REG-02")

    walk(data, 1)
    if keys > 64:
        ids.add("FMT-JSON-03")
    return ids


