def _encoded_ids(text, depth):
    """STR-08: base64/hex payloads decoding (<=2) to STR/brand.

    No candidate cap: input is size-bounded upstream
    (<=4096B/file, docs lines), candidates deduped, each
    decode bounded; >64 flooding cannot挤出载荷
    (B-ENC-R46). Decoded bytes scanned via latin1 view so
    non-UTF-8 neighbours do not skip ASCII strong forms.
    """
    ids = set()
    candidates = re.findall(r"[A-Za-z0-9+/=_-]{12,}", text)
    # Whitespace-segmented base64 reassembly.
    for m in re.finditer(
        r"(?<![A-Za-z0-9+/=_-])[A-Za-z0-9+/=_-]{4,}"
        r"(?:[ \t\r\n]+"
        r"[A-Za-z0-9+/=_-]{4,})+", text,
    ):
        compact = re.sub(r"\s+", "", m.group(0))
        if len(compact) >= 12:
            candidates.append(compact)
    candidates += re.findall(r"(?:[0-9A-Fa-f]{2}[:\- ]?){6,}", text)
    for cand in dict.fromkeys(candidates):
        if len(cand.encode()) > 4096:
            ids.add("STR-08")
            continue
        decoded = None
        compact = re.sub(r"[:\- ]", "", cand)
        try:
            if re.fullmatch(r"[0-9A-Fa-f]+", compact) \
                    and len(compact) % 2 == 0 \
                    and len(compact) >= 12:
                decoded = bytes.fromhex(compact)
            else:
                padded = cand.rstrip("=")
                if len(padded) % 4 == 1:
                    continue
                padded += "=" * (-len(padded) % 4)
                decoded = base64.b64decode(
                    padded, altchars=b"-_", validate=False
                )
        except Exception:
            continue
        if not decoded or len(decoded) > 16384:
            if decoded:
                ids.add("STR-08")
            continue
        view = "".join(
            c for c in decoded.decode("latin1") if ord(c) < 128)
        inner = _strong_ids(view, depth + 1)
        tokens = re.split(r"[^A-Za-z0-9]+", view.lower())
        if inner or "midjourney" in tokens or "mj" in tokens:
            ids.add("STR-08")
    return ids


def _second_layer(text):
    """One \\uXXXX / \\UXXXXXXXX replacement layer (M3/M3')."""
    def repl_u(m):
        code = int(m.group(1), 16)
        if 0xD800 <= code <= 0xDFFF:
            return m.group(0)
        return chr(code)

    def repl_big(m):
        code = int(m.group(1), 16)
        if code > 0x10FFFF or 0xD800 <= code <= 0xDFFF:
            return m.group(0)
        return chr(code)

    out = re.sub(r"\\U([0-9A-Fa-f]{8})", repl_big, text)
    out = re.sub(r"\\u([0-9A-Fa-f]{4})", repl_u, out)
    return out


def _percent_view(text):
    if not re.search(r"%[0-9A-Fa-f]{2}", text):
        return None
    view = unquote(text)
    if re.search(r"%[0-9A-Fa-f]{2}", view):
        view = unquote(view)  # depth <=2 total
    return view


_LABEL_SUFFIX_OK = frozenset(
    "value values field fields data text string literal "
    "entry input header content material bytes raw actual "
    "real current plain plaintext cleartext key secret "
    "token password credential".split())
_LABEL_SUFFIX_EXEMPT = frozenset(
    "count type name id length size expires expiry ttl "
    "required policy rule rotation status state format "
    "kind class version env var variable file path url "
    "endpoint provider service account user username "
    "usage limit quota budget cost price description "
    "pattern format docs charset".split())


@functools.lru_cache(maxsize=4096)
def _components(identifier):
    """Identifier componentisation (B-LBL-R48): glue runs
    fold, camel peaks and digit suffixes split."""
    comps = []
    for chunk in _GLUE_RE.split(str(identifier)):
        if not chunk:
            continue
        for part in re.findall(
                r"[A-Z]+(?![a-z])|[A-Z][a-z]+|[a-z\u0001]+"
                r"|[0-9]+",
                chunk):
            comps.append(part.lower())
    return comps


_LABEL_SEQ_CACHE = {}


def _label_seqs(labels):
    key = frozenset(labels)
    if key not in _LABEL_SEQ_CACHE:
        _LABEL_SEQ_CACHE[key] = [
            _LABEL_COMPONENTS.get(label, (label,))
            for label in labels]
    return _LABEL_SEQ_CACHE[key]


def _comp_stems(comp):
    """Plural stem candidates, single point
    (B-LBL-R52): passwords/tokens/keys/cookies fold
    to their singular label component; no plural
    form is enumerated into the label set."""
    stems = {comp}
    if len(comp) > 2 and comp.endswith("s"):
        stems.add(comp[:-1])
    if len(comp) > 4 and comp.endswith("es"):
        stems.add(comp[:-2])
    if len(comp) > 4 and comp.endswith("ies"):
        stems.add(comp[:-3] + "y")
        stems.add(comp[:-3] + "ie")
    return stems


def _label_match(comps, labels):
    """Label component sequence as a contiguous
    subsequence (plural stems same judgement,
    B-LBL-R52); components after it must be numeric
    instance suffixes or value-carrier suffixes, and a
    descriptive suffix (count/type/...) exempts."""
    cache_key = (tuple(comps), frozenset(labels))
    if cache_key in _LABEL_MATCH_CACHE:
        return _LABEL_MATCH_CACHE[cache_key]
    result = _label_match_uncached(comps, labels)
    _LABEL_MATCH_CACHE[cache_key] = result
    return result


_LABEL_MATCH_CACHE = {}


def _comp_matches(seq_comp, stems):
    if seq_comp in stems:
        return True
    # Wildcard residual homoglyph (B-ESC-R53): a
    # component with \u0001 markers matches a label
    # component of equal length at every known letter.
    for stem in stems:
        if "\u0001" in stem and len(stem) == len(seq_comp) \
                and stem.count("\u0001") * 2 <= len(stem) \
                and all(a == "\u0001" or a == b
                        for a, b in zip(stem, seq_comp)):
            return True
    return False


def _label_match_uncached(comps, labels):
    if "".join(comps) in labels:
        return True
    # Component expansion (B-LBL-R53): a glued compound
    # component whose stem is a compound label expands
    # to that label's component sequence, so glued /
    # separated / camel / plural forms share one
    # judgement (clientsecrets == client_secrets).
    expanded = []
    for comp in comps:
        hit = None
        for stem in _comp_stems(comp):
            if stem in _LABEL_COMPONENTS \
                    and stem in labels:
                hit = _LABEL_COMPONENTS[stem]
                break
            if "\u0001" in stem:
                for lab, seq in _LABEL_COMPONENTS.items():
                    if lab in labels and len(lab) == len(stem) \
                            and stem.count("\u0001") * 2 \
                            <= len(stem) and all(
                                a == "\u0001" or a == b
                                for a, b in zip(stem, lab)):
                        hit = seq
                        break
            if hit:
                break
        expanded.extend(hit if hit else (comp,))
    comps = expanded
    if "".join(comps) in labels:
        return True
    stemmed = [_comp_stems(c) for c in comps]
    # Longest label sequence wins: a compound label
    # with metadata suffix (secretaccesskeysCount)
    # must not fall through to its first component.
    for seq in sorted(_label_seqs(labels),
                      key=len, reverse=True):
        n = len(seq)
        for i in range(len(comps) - n + 1):
            if not all(_comp_matches(seq[k], stemmed[i + k])
                       for k in range(n)):
                continue
            suffix = comps[i + n:]
            if suffix and all(
                    c in _LABEL_SUFFIX_EXEMPT
                    for c in suffix):
                if n > 1:
                    return False
                continue
            return True
    return False


