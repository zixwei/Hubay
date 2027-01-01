_ENCODED_HINT = re.compile(
    r"(?i)(token|secret|password|passwd|passphrase|pwd|cred|"
    r"auth|api[_-]?key|signing|"
    r"slack|discord|telegram|whatsapp|zoom|hub|bearer|session)"
    r"[^a-z0-9]{0,4}[:=]")


def _encoded_channel(text):
    """Base64/hex/URL-encoded credential assignments (R1-D):
    decode candidate blobs and rescan; plain prose blobs whose
    decoding is not a credential assignment stay legal."""
    # Multi-layer percent-decoding (double-encoded assignments).
    layer = text
    for _ in range(3):
        if not re.search(r"%[0-9a-fA-F]{2}", layer):
            break
        layer = urllib.parse.unquote(layer)
        if _ENCODED_HINT.search(layer):
            return True
    # Quoted-printable layer, only when QP escapes are present.
    if re.search(r"=[0-9a-fA-F]{2}", text):
        try:
            plain = quopri.decodestring(
                text.encode("utf-8", "ignore")).decode(
                    "utf-8", "ignore")
        except (ValueError, UnicodeDecodeError):
            plain = ""
        if _ENCODED_HINT.search(plain):
            return True
    # ROT13 layer: plain prose never decodes to a credential
    # assignment; an encoded one does. The assignment operator
    # survives ROT13, so skip texts without one.
    if ("=" in text or ":" in text) and _ENCODED_HINT.search(
            codecs.decode(text, "rot_13")):
        return True
    # Space-split base64: join adjacent base64 chunks, rescan.
    for seq in re.findall(r"(?:[A-Za-z0-9+/=]{4,} )+[A-Za-z0-9+/=]{2,}",
                          text):
        joined = seq.replace(" ", "")
        try:
            plain = base64.b64decode(
                joined + "=" * (-len(joined) % 4),
                validate=False).decode("utf-8")
        except (binascii.Error, ValueError, UnicodeDecodeError):
            continue
        if _ENCODED_HINT.search(plain):
            return True
    for blob in re.findall(r"[A-Za-z0-9+/=_-]{20,}", text):
        raw = blob.strip()
        if not raw.endswith("=") and not (
                any(c.isupper() for c in raw)
                and any(c.islower() for c in raw)
                and any(c.isdigit() for c in raw)):
            continue
        for candidate in (raw, raw + "=" * (-len(raw) % 4)):
            try:
                decoded = base64.b64decode(
                    candidate, altchars=b"-_", validate=False)
            except (binascii.Error, ValueError):
                continue
            try:
                plain = decoded.decode("utf-8")
            except UnicodeDecodeError:
                continue
            if _ENCODED_HINT.search(plain):
                return True
            break
    # Short base64 blobs (cHdkPXg= -> pwd=x): under the 20-char
    # floor, only a decoded credential assignment counts.
    for blob in re.findall(r"[A-Za-z0-9+/]{6,}={1,2}", text):
        try:
            plain = base64.b64decode(blob, validate=True).decode(
                "utf-8")
        except (binascii.Error, ValueError, UnicodeDecodeError):
            continue
        if _ENCODED_HINT.search(plain):
            return True
    # Space-separated hex bytes (73 6c 61 ... -> slack...=x).
    for seq in re.findall(
            r"(?:[0-9a-fA-F]{2} ){7,}[0-9a-fA-F]{2}", text):
        try:
            plain = bytes.fromhex(seq.replace(" ", "")).decode(
                "utf-8")
        except (ValueError, UnicodeDecodeError):
            continue
        if _ENCODED_HINT.search(plain):
            return True
    for blob in re.findall(r"\b[0-9a-fA-F]{24,}\b", text):
        if len(blob) % 2:
            continue
        try:
            plain = bytes.fromhex(blob).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            continue
        if _ENCODED_HINT.search(plain):
            return True
    return False


def _scrub_negated_placement(text):
    """Remove negated-placement spans ("不存云端也不存服务器" /
    "不向云端发送密钥" / "不共享, 不上传" / "不通过邮件发送"):
    they affirm the boundary (F). Spans naming the local store or
    approval are kept, so "不保存在用户本机" / "不经审批" still
    fail on their own patterns."""
    def drop(match):
        span = match.group(0)
        if "本机" in span or "审批" in span or "自带" in span:
            return span
        return ""
    text = re.sub(
        r"(密钥|凭据|口令|令牌|密码|(?i:token|secret))?不"
        r"(存|保存|上传|同步|共享|发送|发到|发给|发|进|回显|打印|"
        r"导出|备份|通过|向)[^，。；;]{0,28}", drop, text)
    text = re.sub(
        r"不(共享|上传|同步|回显|打印)(?=[，。；;]|$)", "", text)
    return text


_COMMS = r"(?:slack|discord|telegram|whatsapp|zoom)"
_CRED_KEY = re.compile(
    r"(?i)^(token|secret|password|passwd|bearer|session|auth|"
    r"api[_-]?key|access[_-]?token|refresh[_-]?token|"
    r"client[_-]?secret|private[_-]?key|credentials?|bot_auth|"
    r"accessToken|refreshToken|clientSecret|apiKey|botAuth|"
    r"webhook)$")
_PLACEHOLDER = re.compile(
    r"(?i)^(\s*|<[^>]*>|\$[A-Z_]+|redacted|placeholder)$")


_CRED_STEM = re.compile(
    r"(?i)token|secret|password|passwd|passphrase|credential|"
    r"bearer|session|signing|api[_-]?key|apikey|pwd|cred|"
    r"(?:^|[_-])key$|Key$")
_CRED_CAMEL = re.compile(
    r"(?:Token|Secret|Password|Credential|Auth|Key)")
_TEMPLATE_PLACEHOLDER_LINE = re.compile(
    r"(?i)oauth_client_(?:id|secret)\"\s*:\s*\"\"|"
    r"\b(?:FLEET|OCTOPUS)_[A-Z0-9_]*\b|"
    r"^\s*auth\s*=\s*\"oauth\"|"
    r"\"auth\"\s*:\s*\"OAuth|"
    # Runway dev-API template (PR #312): the exact empty
    # placeholder assignment only; a filled value still
    # fails the credential pipeline.
    r"^\s*RUNWAYML_API_SECRET=\s*$|"
    r"bearer_token_env_var")



# Env single-entry pipeline (FAIL 6407660357 S5-R): JSON and
# YAML env shapes normalize to (name, value) entries and pass
# through one validator. The env key is case-insensitive
# (env/Env/ENV), names must match the env-name grammar, values
# must be strings, and arbitrary env content in a connector
# template is fail-closed: only the pre-existing fleet
# placeholder names (FLEET_/OCTOPUS_) are exempt, so equivalent
# JSON/YAML shapes get equivalent verdicts.
_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _env_entry_bad(name, value, env_key=True):
    if not isinstance(name, str) or not _ENV_NAME.match(name):
        return True
    if not isinstance(value, str):
        return True
    if name.startswith(("FLEET_", "OCTOPUS_")):
        return False
    if env_key:
        return True
    if _PLACEHOLDER.match(value.strip()):
        return False
    return bool(_CRED_STEM.search(name)
                or _CRED_CAMEL.search(name))


def _env_value_bad(value):
    """Validate an env-key value in any shape (dict form, list
    of exact {name, value} objects, anything else fail-closed)."""
    if isinstance(value, dict):
        return any(_env_entry_bad(k, v) for k, v in value.items())
    if isinstance(value, list):
        for entry in value:
            if not isinstance(entry, dict) \
                    or set(entry) != {"name", "value"} \
                    or _env_entry_bad(entry.get("name"),
                                      entry.get("value")):
                return True
        return False
    return True


def _yaml_env_bad(text):
    """YAML env blocks through the same entry validator as
    JSON: dict form, list-of-dicts, list-of-name/value, flow
    forms and scalar env all normalize identically."""
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        match = re.match(
            r"^(\s*)-?\s*[\"']?(?i:env)[\"']?\s*:\s*(.*)$",
            lines[i])
        if not match:
            i += 1
            continue
        indent = len(match.group(1))
        rest = match.group(2).strip()
        i += 1
        if rest in ("[]", "{}"):
            continue
        if rest in ("{", "["):
            # JSON-style env block inside template text: same
            # entry validator over the block's pairs.
            while i < len(lines):
                line = lines[i]
                i += 1
                if line.strip() in ("}", "]", "},", "],"):
                    break
                pair = re.match(
                    r'\s*"([^"]+)"\s*:\s*"(.*)"\s*,?\s*$', line)
                if pair and _env_entry_bad(pair.group(1),
                                           pair.group(2)):
                    return True
                if line.strip() and not pair and \
                        not line.strip().startswith(("{", "[")):
                    # Non-pair entry inside env block.
                    if re.match(r"\s*-?\s*\S", line):
                        return True
            continue
        if rest:
            # Flow dict/list or scalar env value.
            pairs = re.findall(
                r"[\"']?([A-Za-z0-9_ \-]+)[\"']?\s*:\s*"
                r"[\"']?([^,}\]]+)", rest)
            named = re.findall(
                r"name\s*:\s*[\"']?([^,}\]]+)[\"']?[^}]*?"
                r"value\s*:\s*[\"']?([^,}\]]+)", rest)
            if named:
                if any(_env_entry_bad(n.strip(), v.strip())
                       for n, v in named):
                    return True
            elif rest.startswith("{") and pairs:
                if any(_env_entry_bad(n.strip(), v.strip())
                       for n, v in pairs):
                    return True
            else:
                return True
            continue
        # Block form: collect indented entry lines.
        entries = []
        current = None
        while i < len(lines):
            line = lines[i]
            if not line.strip():
                i += 1
                continue
            cur_indent = len(line) - len(line.lstrip())
            stripped = line.strip()
            if cur_indent <= indent and not stripped.startswith("- "):
                break
            i += 1
            item = re.match(r"-\s+(.*)$", stripped)
            body = item.group(1) if item else stripped
            pair = re.match(
                r"[\"']?([^:\"']+)[\"']?\s*:\s*(.*)$", body)
            if not pair:
                return True
            key = pair.group(1).strip()
            val = pair.group(2).strip().strip("\"'")
            if key.lower() == "name":
                current = {"name": val, "value": None}
                entries.append(current)
            elif key.lower() == "value":
                if current is None:
                    current = {"name": None, "value": val}
                    entries.append(current)
                else:
                    current["value"] = val
                    current = None
            else:
                entries.append({"name": key, "value": val})
                current = None
        for entry in entries:
            if _env_entry_bad(entry["name"], entry["value"]):
                return True
    return False


def _template_view_bad(cnorm):
    """One normalized template view through the credential
    pipeline (see _template_content_bad)."""
    # cnorm is one _norm view of the template content.
    kept = "\n".join(
        ln for ln in cnorm.splitlines()
        if not _TEMPLATE_PLACEHOLDER_LINE.search(ln))
    if _credential_shape(kept):
        return True
    # Binding-obligation sentences at doc strength (S22-R):
    # secret placement/transfer contradictions, negated boundary
    # affirmatives, credential-value binding (CN/EN) and approval
    # waiver, over the same polarity/reinforcing scrub as the
    # doc, so a reinforcing ban in a template stays legal while
    # the plain or comment-carried binding sentence fails. The
    # doc-scope scans (other-connector names, window concept)
    # stay doc-only: allowlisted templates legitimately name
    # their own product and env placeholders.
    flat = _polarity_scrub(
        _scrub_conditional_recheck(re.sub(r"\s+", " ", kept)))
    scrubbed = flat
    for allowed in ALLOWED_SCRUB:
        scrubbed = scrubbed.replace(allowed, "")
    scrubbed = _scrub_negated_placement(scrubbed)
    scrubbed = _scrub_reinforcing(scrubbed)
    if any(p.search(scrubbed) for p in _CONTRADICTION_RE):
        return True
    if any(_negated(flat, phrase) for phrase in AFFIRMATIVE):
        return True
    if _cred_value_binding(scrubbed):
        return True
    if re.search(r"审批[^。]{0,10}(省略|忽略|后补|可免|不用|无需|跳过)"
                 r"|(免|省略|跳过)[^。]{0,8}审批", scrubbed):
        return True
    if re.search(_COMMS + r"[a-z0-9_.\-/ ]{0,24}"
                 r"(token|secret|key|password|webhook)"
                 r"\s*(?::=|=>|[:=])", kept, re.I):
        return True
    try:
        parsed = json.loads(cnorm)
    except (ValueError, TypeError):
        parsed = None
    # YAML env list-of-dicts export shape (name/value pairs in
    # either order), same strength as the JSON env shape (S).
    for name_v, value_v in re.findall(
            r"(?im)^\s*-?\s*name\s*:\s*[\"']?(.+?)[\"']?\s*\n"
            r"\s*value\s*:\s*(\S.*)$", kept) + \
            [(n, v) for v, n in re.findall(
                r"(?im)^\s*-?\s*value\s*:\s*(\S.*)\n"
                r"\s*name\s*:\s*[\"']?(.+?)[\"']?\s*$",
                kept)]:
        if _env_entry_bad(name_v.strip(), value_v.strip(),
                          env_key=False):
            return True
    if _yaml_env_bad(kept):
        return True
    # Env-entry schema fail-closed (FAIL 6397563417 S3): a
    # name/value pair whose name is not a string ({"name":123,
    # "value":"x"}) or whose YAML name is numeric is a malformed
    # env entry, never silently passed; name/value are one gate.
    if re.search(r"(?im)^\s*-?\s*name\s*:\s*\d+\s*\n"
                 r"\s*value\s*:\s*\S", kept):
        return True
    if parsed is not None:
        stack = [(parsed, ())]
        while stack:
            node, path = stack.pop()
            if isinstance(node, dict):
                # Env name/value pair shape (system export form).
                name_v = node.get("name")
                value_v = node.get("value")
                if "name" in node and "value" in node \
                        and value_v is not None \
                        and value_v != "" and value_v != [] \
                        and value_v != {} \
                        and not (isinstance(value_v, str)
                                 and _PLACEHOLDER.match(
                                     value_v.strip())) \
                        and (not isinstance(name_v, str)
                             or not isinstance(value_v, str)) \
                        and not (isinstance(name_v, str)
                                 and name_v.startswith(
                                     ("FLEET_", "OCTOPUS_"))):
                    return True
                if isinstance(name_v, str) \
                        and value_v is not None \
                        and value_v != "" and value_v != [] \
                        and value_v != {} \
                        and not (isinstance(value_v, str)
                                 and _PLACEHOLDER.match(
                                     value_v.strip())) \
                        and (_CRED_STEM.search(name_v)
                             or _CRED_CAMEL.search(name_v)) \
                        and not name_v.startswith(
                            ("FLEET_", "OCTOPUS_")):
                    return True
                # Env entry schema fail-closed (S4/S5-R): any
                # case variant of the env key, one validator.
                for env_key, env_v in node.items():
                    if str(env_key).lower() == "env" \
                            and _env_value_bad(env_v):
                        return True
                if "name" in node and "value" in node \
                        and _env_entry_bad(name_v, value_v,
                                           env_key=False):
                    return True
                for key, value in node.items():
                    key_s = str(key)
                    joined = "/".join(path + (key_s,))
                    if isinstance(value, str) and value.strip() \
                            and not _PLACEHOLDER.match(value.strip()):
                        cred_key = bool(
                            _CRED_STEM.search(key_s)
                            or _CRED_CAMEL.search(key_s)
                            or key_s.lower() in (
                                "pwd", "pass", "cred", "key"))
                        if cred_key and key_s.lower() not in ("auth",) \
                                and not key_s.startswith(
                                    ("FLEET_", "OCTOPUS_")):
                            return True
                        if re.search(_COMMS, joined, re.I) and \
                                re.search(r"(?i)token|secret|key|"
                                          r"password|webhook|auth",
                                          joined):
                            return True
                    stack.append((value, path + (key_s,)))
            elif isinstance(node, list):
                stack.extend((item, path) for item in node)
    return False


@functools.lru_cache(maxsize=1024)
def _template_content_bad(content):
    """Template content through the same credential pipeline as
    the doc (D): token shapes, encoded assignments, env shapes,
    nested JSON credential keys and env name/value pairs at any
    depth. Only exact placeholder lines of the allowlisted fleet
    templates (empty oauth_client_secret, FLEET_/OCTOPUS_ env
    placeholders, auth=oauth) are exempt; a generic
    token=<redacted> in a template fails exactly as in the doc.
    Both comment views run the same pipeline (S22-R): the main
    view joins a token split by a comment, the unwrap view
    exposes comment-inner text; either hit fails."""
    main, unwrap = _norm_views(content)
    if _template_view_bad(main):
        return True
    return unwrap is not None and _template_view_bad(unwrap)

# Contrast splitters, single-sourced (A8-R): every layer
# that splits or guards contrast conjuncts uses this one
# definition, so yet/nevertheless/however cannot drift
# out of one layer while present in another.
