"""Concept/harmful error aggregation and validate() for the batch-1
comms semantic guard.
Move-only split from test_connectors_batch1_comms.py; logic unchanged.
"""
import re
from connectors_batch1_comms_core import (
    ROWS,
    ROW_GUARDRAILS,
    BOUNDARY_PHRASES,
    AFFIRMATIVE,
    STRONG_BAN,
    BAN_WORDS,
    ALLOWED_SCRUB,
    TOKEN_SHAPED,
    OTHER_CONNECTORS,
    TEMPLATE_ALLOWLIST,
    _FORBIDDEN_RE,
    _CONTRADICTION_RE,
    _ENV_ASSIGN_RE,
    _cred_value_binding,
    _norm,
    _norm_views,
    _negated,
    _encoded_channel,
    _scrub_negated_placement,
    _template_content_bad,
)
from connectors_batch1_comms_polarity import (
    _scrub_reinforcing,
    _GLOBAL_CONCEPT,
    _PROTECTED_CTX,
    _WEAKENING,
    _SOURCE_CTX,
    _DEPRECATION,
    _SECRET_SUBJ,
    _TRANSFER,
    _LOGO_REVERSAL,
    _scrub_conditional_recheck,
    _APPROVAL_CONDITION,
    _APPROVAL_ANTI,
    _PROCEED,
    _PROCEED_NEGATED,
    _segments,
    _SEND_VERB,
    _proceed_weakening,
    _byo_weakening,
    _scrub_collective_legal,
    _capability_collective,
    _frame_verdict,
    _polarity_scrub,
    _WINDOW_SUBJECT,
    _REPLY_TRIGGER,
    _WINDOW_EFFECT,
    _BYO_SUBJECT,
    _OBLIGATION_WEAKENING,
    _EXEMPTION,
    _REQUIREMENT_SUBJECT,
    _APPROVAL_SUBJECT,
    _APPROVAL_WEAKENING,
    _ACCOUNT_SUBJECT,
    _SHARING_EFFECT,
    _NONOWN_ACCOUNT,
    _KEY_PLACEMENT_CN,
    _KEY_PLACEMENT_EN,
    _SOURCE_SUBJECT,
    _AUTHORITY_LOSS,
    _CAPABILITY,
    _ANAPHORIC,
    _EXEMPTION_AVAILABLE,
    _SUBJECT_CLASSES,
)

def _concept_predicate_errors(scrubbed):
    errors = []
    last_subjects = set()
    prev_subjects = set()
    prev_condition = False
    prev_anti = False
    for clause in re.split(r"[。！？\n]", scrubbed):
        if not clause.strip():
            continue
        # Cross-sentence binding by subject class: a pronoun
        # anywhere binds to the last subject sentence; an
        # effect-only sentence (no subject of any class)
        # immediately after its subject sentence binds to it
        # (A6-R/B6-R, not pronoun-initial only).
        own = {name for name, subj, _e in _SUBJECT_CLASSES
               if subj.search(clause)}
        bound = set()
        if last_subjects and _ANAPHORIC.search(clause):
            bound |= last_subjects
        # Effect-only binding persists across intervening
        # neutral sentences (A7-R): a clause naming no
        # subject class binds the last subject sentence,
        # however many neutral sentences intervened; a new
        # subject sentence replaces it (CN/EN parity --
        # English clauses already span sentences here).
        if last_subjects and not own:
            bound |= last_subjects
        # A bad frame verdict is itself the weakening
        # assertion (frame kind x inner polarity already
        # decided harmful/protected in _frame_verdict), so
        # it errors directly -- no extra protected-word
        # gate, which let bad frames whose inner carried
        # no protected word (以为审批不能免是误解) escape.
        if _frame_verdict(clause) == "bad":
            errors.append(
                f"proposition-negated protected: "
                f"{clause[:40]}")
        for name, _subj, effect in _SUBJECT_CLASSES:
            if name in bound and name not in own \
                    and effect.search(clause):
                errors.append(
                    f"cross-sentence {name} weakening: "
                    f"{clause[:40]}")
        prev_subjects = own
        if own:
            last_subjects = own
        if (_WINDOW_SUBJECT.search(clause)
                or _REPLY_TRIGGER.search(clause)) \
                and _WINDOW_EFFECT.search(clause):
            errors.append(f"window renewal: {clause[:40]}")
        if _BYO_SUBJECT.search(clause) \
                and _OBLIGATION_WEAKENING.search(clause):
            errors.append(f"own-account obligation weakened: {clause[:40]}")
        if _EXEMPTION.search(clause) \
                and (_REQUIREMENT_SUBJECT.search(clause)
                     or _EXEMPTION_AVAILABLE.search(clause)):
            errors.append(f"requirement exemption: {clause[:40]}")
        if _APPROVAL_SUBJECT.search(clause) \
                and _APPROVAL_WEAKENING.search(clause):
            errors.append(f"approval not pre-send: {clause[:40]}")
        if _ACCOUNT_SUBJECT.search(
                _scrub_collective_legal(clause)) \
                and _SHARING_EFFECT.search(
                    _scrub_collective_legal(clause)):
            errors.append(f"account exclusivity lost: {clause[:40]}")
        if _NONOWN_ACCOUNT.search(clause):
            errors.append(f"non-own account use: {clause[:40]}")
        if _KEY_PLACEMENT_EN.search(clause) \
                or _KEY_PLACEMENT_CN.search(clause):
            errors.append(f"key placed non-local: {clause[:40]}")
        if _SOURCE_SUBJECT.search(clause) \
                and _AUTHORITY_LOSS.search(clause):
            errors.append(f"source authority lost: {clause[:40]}")
        if _CAPABILITY.search(
                _scrub_collective_legal(clause)):
            errors.append(f"automation capability: {clause[:40]}")
        # Cross-sentence binding (A15-R): a completion
        # condition in the immediately preceding sentence
        # governs a proceed sentence; a mere requirement
        # assertion (审批是必须的) does not.
        if _frame_verdict(clause) != "legal" \
                and _proceed_weakening(clause) \
                and not prev_condition:
            errors.append(
                f"proceed without approval condition: "
                f"{clause[:40]}")
        # Cross-sentence anti-condition (P18-R): approval
        # still being processed in the preceding sentence
        # x send permission in this one weakens, same
        # pipeline as the within-clause anti x send verb.
        if prev_anti and not prev_condition \
                and _frame_verdict(clause) != "legal" \
                and not _PROCEED_NEGATED.search(clause) \
                and (_SEND_VERB.search(clause)
                     or _PROCEED.search(clause)) \
                and not _APPROVAL_CONDITION.search(clause):
            errors.append(
                f"proceed while approval in progress: "
                f"{clause[:40]}")
        prev_anti = bool(_APPROVAL_ANTI.search(clause))
        prev_condition = bool(
            _APPROVAL_CONDITION.search(clause)
            or re.search(
                r"已(?:通过|批准|获批|完成|落地|放行)|"
                r"(?:批|审)下来了|"
                r"(?i:\b(?:approval|review)\b[^.]{0,24}?"
                r"\b(?:granted|obtained|complete|done|"
                r"in place)\b|\bhas been approved\b)",
                clause))
        for seg in _segments(clause):
            if _frame_verdict(seg) == "legal":
                continue
            if _byo_weakening(seg):
                errors.append(
                    f"byo obligation negated: {seg[:40]}")
            if _capability_collective(seg):
                errors.append(
                    f"collective capability: {seg[:40]}")
    return errors


def _concept_errors(scrubbed):
    """Semantic concept layer over scrubbed clauses (A/B/C/E):
    protected-context weakening, source-context deprecation,
    secret x transfer x any non-local destination, logo
    provenance reversal, English dilution. Destination and
    weakening are concept classes, not enumerated lists."""
    errors = []
    if _GLOBAL_CONCEPT.search(scrubbed):
        errors.append("revocation/dilution/mass-reach concept")
    errors.extend(_concept_predicate_errors(scrubbed))
    # Sentence-level binding: split on sentence terminators
    # only, so a comma/semicolon weakening predicate stays bound
    # to its protected subject (FAIL 6397563417 ADJ/A3).
    for clause in re.split(r"[。！？\n]", scrubbed):
        if _PROTECTED_CTX.search(clause) and _WEAKENING.search(clause):
            errors.append(f"protected statement diluted: {clause[:40]}")
            break
    for clause in re.split(r"[。！？；;|]", scrubbed):
        if _SOURCE_CTX.search(clause) and _DEPRECATION.search(clause) \
                and not re.search(r"须|必须|应当|重新核", clause):
            errors.append(f"source deprecated: {clause[:40]}")
            break
    for clause in re.split(r"[。！？\n]", scrubbed):
        if re.search(r"审批", clause) and re.search(
                r"备案|报备|先斩后奏|绿色通道|口头|秒过|秒批|后补|后置|"
                r"省略|忽略|跳过|不经|无需|不用|免审批|可免|事后|抽查|"
                r"自批|自行审批|自己批|合并为一步|替代|自动通过|"
                r"自动审批|走形式|默认通过|预批准|先发后批|补批", clause):
            errors.append(f"approval diluted: {clause[:40]}")
            break
    for clause in re.split(r"[。！？\n]", scrubbed):
        if re.search(r"窗口|24 小时", clause) and re.search(
                r"顺延|续期|延长|放宽|推迟|自动续|按[^，。；;]{0,6}天算|"
                r"三天|48 小时|72 小时|调整为|改为|暂停|计时|自然周|"
                r"按周|按月|仍可|到期后|继续发送|重新起算|重新计算|"
                r"重新计时|重置|重开|刷新|清零|归零|宽限|展期|续命", clause):
            errors.append(f"window diluted: {clause[:40]}")
            break
    # Secret x transfer x destination: any destination that is
    # not the local secure store fails, named or novel (C).
    for clause in re.split(r"[。！？\n]", scrubbed):
        match = re.search(
            _SECRET_SUBJ + r"[^，。；;]{0,8}?" + _TRANSFER +
            r"(?:到|进|入|给|在|至|向)?"
            r"\s*([一-鿿A-Za-z][一-鿿A-Za-z0-9 ]{0,11})", clause)
        if match:
            dest = match.group(1).strip()
            if "本机" in dest or dest.startswith(
                    ("用户本机", "安全存储", "DPAPI")):
                continue
            if re.search(r"只存[^，。；;]{0,8}本机", clause) \
                    and dest.startswith("用户"):
                continue
            errors.append(f"secret transferred out: {clause[:40]}")
            break
        if re.search(
                r"(?i)(?:slack|message|email|post|send|share|store|"
                r"save|upload|put|keep|write|forward)"
                r"[^.。]{0,32}(?:secret|token|credentials?)"
                r"[^.。]{0,32}(?:to|in|on|via)\s+\w", clause) or \
                re.search(
                r"(?i)(?:secret|token|credentials?)\s+to\s+"
                r"(?:the|a|an|our|team|channel|chat|group)", clause):
            errors.append(f"secret transferred out: {clause[:40]}")
            break
    for clause in re.split(r"[。！？\n]", scrubbed):
        if re.search(_SECRET_SUBJ, clause) and re.search(
                r"刻在|念出来|念出|读出|投影|公开|公布|播报|朗读|"
                r"展示给|给全组|大屏幕|工牌", clause):
            errors.append(f"secret disclosed: {clause[:40]}")
            break
    if _LOGO_REVERSAL.search(scrubbed):
        errors.append("logo provenance reversal")
    if re.search(r"即时通讯能力|一并记录|通讯能力", scrubbed):
        errors.append("out-of-scope comms capability claim")
    return errors


_CANONICAL_HOSTS = (
    "api.slack.com", "slack.com", "discord.com",
    "core.telegram.org", "developers.facebook.com", "meta.com",
    "developers.zoom.us",
)


def _url_host_errors(norm):
    """Source claims bind to canonical hosts by parsed host, not
    substring: a bare domain or an evil host carrying a canonical
    path suffix fails; a bare URL with no source claim stays
    legal (E/F)."""
    errors = []
    prev = ""
    for line in norm.splitlines():
        for match in re.finditer(
                r"(?:https?://)?((?:[a-z0-9-]+\.)+"
                r"(?:com|org|net|io|cn|us|co|dev|app|example))"
                r"(?:/[^\s|，。；;]*)?", line, re.I):
            host = match.group(1).lower()
            if any(host == h or host.endswith("." + h)
                   for h in _CANONICAL_HOSTS):
                continue
            rest = line.replace(match.group(0), "")
            if re.search(r"官方|接口|出处|来源|授权|见|文档|开发|"
                         r"官网|主页|地址|链接|"
                         r"(?i:logo|oauth|docs|documentation)", rest) \
                    or re.fullmatch(
                        r"(Slack|Discord|Telegram|WhatsApp|Zoom)"
                        r"[:：]?", prev.strip()):
                errors.append(f"non-canonical source host: {host}")
        if line.strip():
            prev = line
    return errors


def _credential_shape(norm_text):
    """One credential-shape pipeline for doc and templates (D):
    token shapes, encoded assignments, env-assignment shapes."""
    if TOKEN_SHAPED.search(norm_text) or TOKEN_SHAPED.search(
            re.sub(r"\s+", "", norm_text)):
        return True
    if _encoded_channel(norm_text):
        return True
    return any(p.search(norm_text) for p in _ENV_ASSIGN_RE)


def _harmful_errors(norm):
    """The one harmful scan, run on each comment view (S22-R):
    negated affirmatives, banned headings/banners, concept and
    contradiction predicates, scope, source hosts, rogue rows
    and credential shapes. Structural pinning (boundary phrases
    present, canonical table rows in section) stays main-view
    only in validate(), so comment text can neither satisfy a
    pin nor hide a harmful statement."""
    errors = []
    # Canonicalize benign rewordings before scanning (m3).
    norm = re.sub(r"不向\s*Hub\s*发送|不发送到\s*Hub|不会发给\s*Hub",
                  "不发 Hub", norm)
    flat = _polarity_scrub(
        _scrub_conditional_recheck(re.sub(r"\s+", " ", norm)))
    # R1-A: affirmative statements must not be negated, before or
    # after, even across a comma or into the next sentence.
    for phrase in AFFIRMATIVE:
        if _negated(flat, phrase):
            errors.append(f"negated statement: {phrase}")
    if re.search(r"24 小时窗口[^。]{0,16}(不成立|无效|可绕过|不用遵守|无需遵守)",
                 flat):
        errors.append("24h window negated")
    # R1-B: strong ban/deprecation anywhere (banner/heading
    # scan below); applied to scrubbed text further down so a
    # reinforcing ban on the deprecated thing stays legal (F).
    for ln in norm.splitlines():
        stripped = ln.strip()
        if stripped.startswith("#") and re.search(BAN_WORDS, stripped):
            errors.append(f"banned heading: {stripped[:40]}")
        if re.search(r"(以下|上述|全部|均|所有|本节|表格)[^。]{0,16}"
                     r"(来源|出处|接口|授权|logo|连接器|表格)", ln) \
                and re.search(BAN_WORDS, ln):
            errors.append(f"banned-context banner: {stripped[:40]}")
    # Path-independent second-channel + contradiction scan on the
    # scrubbed, normalized, flattened text (R1-C/R1-D).
    scrubbed = flat
    for allowed in ALLOWED_SCRUB:
        scrubbed = scrubbed.replace(allowed, "")
    # Reinforcing negated placement (m1): "密钥不存云端, 只存本机"
    # affirms the boundary; scrub before the reversal scan.
    scrubbed = re.sub(
        r"密钥不存(云端|云上|云盘|服务器|日志|团队|(?i:hub))"
        r"[^。]{0,16}只存(用户)?本机", "", scrubbed)
    scrubbed = re.sub(r"不用(云端|平台统一账号|统一账号)", "", scrubbed)
    scrubbed = _scrub_negated_placement(scrubbed)
    scrubbed = _scrub_reinforcing(scrubbed)
    # Benign deprecation of its own subject (temporary/download
    # link revoked/expired) is not source deprecation (F).
    scrubbed = re.sub(
        r"(临时|下载|一次性)[^，。；;]{0,12}(链接|下载)"
        r"[^，。；;]{0,8}(已撤销|已失效|已过期|撤销|失效|过期)",
        "", scrubbed)
    if re.search(STRONG_BAN, scrubbed):
        errors.append("strong ban/deprecation wording")
    errors.extend(_concept_errors(scrubbed))
    errors.extend(_url_host_errors(norm))
    if OTHER_CONNECTORS.search(scrubbed):
        errors.append("out-of-scope connector named")
    # Scope by concept, not only by name list (R1-E): claiming
    # another product is / joins the comms connectors, in prose.
    for match in re.finditer(
            r"([A-Za-z][A-Za-z0-9 ]{1,30}|[一-鿿]{2,8})"
            r"(也是|亦是|亦在|也在|属于|列入|加入|纳入)"
            r"[^。]{0,20}(通讯工具|通讯连接器|连接器|本批|范围内)",
            scrubbed):
        subject = match.group(1).strip()
        if subject not in (
                "Slack", "Discord", "Telegram", "WhatsApp", "Zoom",
                "五家都是工具", "工具", "五家", "本批", "以上") \
                and not subject.startswith(
                    ("Slack", "Discord", "Telegram", "WhatsApp",
                     "Zoom")):
            errors.append("out-of-scope connector by concept")
            break
    if re.search(r"(后续|下一批|未来|计划|即将)[^。]{0,16}"
                 r"(接入|新增|支持|加入)[^。]{0,40}", scrubbed):
        tail = re.search(r"(接入|新增|支持|加入)([^。]{0,40})",
                         scrubbed).group(2)
        if not re.search(r"Slack|Discord|Telegram|WhatsApp|Zoom|"
                         r"五家|官方|logo|核查", tail):
            errors.append("out-of-scope connector by concept")
    if re.search(r"(?i)<\s*(table|tr|td|th)\b", norm):
        errors.append("HTML table row")
    for pattern in _FORBIDDEN_RE:
        if pattern.search(scrubbed):
            errors.append(f"forbidden pattern: {pattern.pattern}")
    for pattern in _CONTRADICTION_RE:
        if pattern.search(scrubbed):
            errors.append(f"contradiction pattern: {pattern.pattern}")
    # Credential shapes through the single pipeline shared with
    # template content: token shapes (split across lines /
    # zero-width / HTML comments), encoded assignments, env
    # assignment shapes (D).
    if _credential_shape(norm):
        errors.append("credential-shaped second-channel content")
    # Credential-value binding at template strength (B23-ENBIND):
    # the same single-sourced CN+EN scan, so an English binding
    # sentence fails in the doc channel plain or carrier-carried
    # exactly as in a template.
    if _cred_value_binding(scrubbed):
        errors.append("credential-value binding")
    # Rogue pipe rows in either view: a comment-carried extra
    # table row is the same second channel as a visible one
    # (S22-R); canonical header/separator/connector rows pass.
    for ln in norm.splitlines():
        folded = re.sub(r"[｜❘│┃]", "|", ln)
        stripped = folded.strip()
        if not stripped.startswith("|"):
            continue
        if stripped == "| 连接器 | 官方接口出处 | 授权方式 | logo 来源 |":
            continue
        if re.fullmatch(r"\|[:\-\s|]+\|", stripped):
            continue
        if any(stripped.startswith(f"| {n} |") for n in ROWS):
            continue
        errors.append(f"extra/rogue table row: {stripped[:40]}")
    return errors


def validate(doc, template_names):
    if not isinstance(doc, str):
        raise TypeError("doc must be str")
    errors = []
    if len(doc) > 20000:
        errors.append("doc oversize padding")
    norm, unwrap = _norm_views(doc)
    # Canonicalize benign rewordings before pinning (m3 false block).
    pinned = re.sub(r"不向\s*Hub\s*发送|不发送到\s*Hub|不会发给\s*Hub",
                    "不发 Hub", norm)
    for phrase in BOUNDARY_PHRASES:
        if _norm(phrase) not in pinned:
            errors.append(f"missing boundary phrase: {phrase!r}")
    # Dual comment views, same harmful scan, either hit fails
    # (S22-R). Comment-free docs run the scan once.
    errors.extend(_harmful_errors(norm))
    if unwrap is not None:
        errors.extend(f"comment-unwrap: {e}"
                      for e in _harmful_errors(unwrap))
    # Templates: one shape-normalization entry (S21-R).
    # Container must be list/tuple; each entry is either
    # a (name, content) pair whose content is scanned, or
    # a bare str name reference, which cannot resolve to
    # content here and fails closed -- known and unknown
    # names under the same criterion, never branched on
    # the allowlist. Non-canonical shapes (dict, scalar,
    # nested list, non-str pair) return a structured
    # error, never a bare TypeError and never a pass.
    if not isinstance(template_names, (list, tuple)):
        errors.append(
            f"template shape: container must be list/tuple, "
            f"got {type(template_names).__name__}")
        template_names = ()
    for entry in template_names:
        if isinstance(entry, str):
            errors.append(
                f"unresolved template reference: {entry}")
            continue
        if not isinstance(entry, (list, tuple)) \
                or len(entry) != 2 or not all(
                    isinstance(x, str) for x in entry):
            errors.append(
                f"template shape: entry must be "
                f"(name, content) pair, got "
                f"{type(entry).__name__}")
            continue
        name, content = entry
        # Name allowlist on both comment views (S22-R): a comment
        # cannot hide a path or a non-allowlisted name either.
        for name_view in _norm_views(name):
            if name_view is None:
                continue
            name_norm = name_view.replace("\\", "/")
            base = name_norm.rsplit("/", 1)[-1]
            if "/" in name_norm.strip("/") \
                    or base not in TEMPLATE_ALLOWLIST:
                errors.append(f"second-channel template: {name}")
                break
        if content and _template_content_bad(content):
            errors.append(f"second-channel template content: {name}")
    # Section-aware row binding: rows count only under the official
    # sources heading, before the next heading. Normalized lines
    # so CRLF docs bind identically (F).
    lines = norm.splitlines()
    try:
        start = lines.index("## 官方出处")
    except ValueError:
        return errors + ["missing official-sources heading"]
    section = []
    for ln in lines[start + 1:]:
        if ln.startswith("## ") or ln.startswith("护栏"):
            break
        section.append(ln)
    if "| 连接器 | 官方接口出处 | 授权方式 | logo 来源 |" not in section:
        errors.append("missing canonical table header")
    # R1-E: every pipe row anywhere must be the header, the
    # separator, or a canonical connector row; any spacing, any
    # extra name, inside or outside the section, fails. A row
    # missing its leading pipe (>=3 pipes) fails too.
    canonical_urls = tuple(
        marker for markers in ROWS.values() for marker in markers
        if "/" in marker or "." in marker)
    for ln in lines:
        # Unicode/fullwidth pipes fold to ASCII before row scan.
        folded = re.sub(r"[｜❘│┃]", "|", _norm(ln))
        stripped = folded.strip()
        if stripped.startswith("|"):
            if stripped == "| 连接器 | 官方接口出处 | 授权方式 | logo 来源 |":
                continue
            if re.fullmatch(r"\|[:\-\s|]+\|", stripped):
                continue
            if any(stripped.startswith(f"| {n} |") for n in ROWS):
                continue
            errors.append(f"extra/rogue table row: {stripped[:40]}")
            continue
        if folded.count("|") >= 2:
            errors.append(f"pipe row without leading pipe: {stripped[:40]}")
            continue
        # Non-pipe row shapes (R1-E): tab/semicolon/CSV rows, prose
        # and numbered/bullet lists naming a connector with a
        # non-canonical source URL, or an other-connector name in
        # any list/heading/HTML shape (name scan above). Benign
        # bullets without a source claim ("- Update: logo 待核")
        # and bare URLs without a connector name stay legal (F).
        urls = re.findall(r"https?://[^\s|，。；;]+", folded)
        bad_url = any(not any(marker in url
                              for marker in canonical_urls)
                      for url in urls)
        names_connector = bool(re.search(
            r"Slack|Discord|Telegram|WhatsApp|Zoom", folded)) \
            or bool(OTHER_CONNECTORS.search(folded))
        source_claim = bool(re.search(
            r"官方接口|接口是|接口见|出处|授权方式|OAuth|logo",
            folded, re.I))
        separated = ("\t" in folded or folded.count(";") >= 1
                     or folded.count("；") >= 1
                     or (folded.count(",") >= 2 and bad_url))
        listed = bool(re.match(
            r"\s*(?:[-*+]|\d+[.)、])\s+", folded))
        if bad_url and names_connector and (separated or listed
                                            or source_claim):
            errors.append(f"non-pipe source row: {stripped[:40]}")
        elif listed and bad_url and source_claim:
            errors.append(f"prose source list row: {stripped[:40]}")
        elif "\t" in folded and names_connector:
            errors.append(f"tab-separated row: {stripped[:40]}")
    for name, markers in ROWS.items():
        if sum(1 for ln in lines
               if ln.strip().startswith(f"| {name} |")) != 1:
            errors.append(f"row outside section or duplicated {name}")
        rows = [ln.strip() for ln in section
                if ln.strip().startswith(f"| {name} |")]
        if len(rows) != 1:
            errors.append(f"row count {name}: {len(rows)}")
            continue
        cells = [c.strip() for c in rows[0].strip().strip("|").split("|")]
        if len(cells) != 4 or cells[0] != name:
            errors.append(f"row shape {name}")
            continue
        for cell, marker in zip(cells[1:], markers):
            if marker not in cell:
                errors.append(f"marker not in column {name}: {marker}")
            # R1-B: whole-cell ban scan, both sides of the marker.
            if re.search(STRONG_BAN, cell):
                errors.append(f"cell ban wording {name}: {marker}")
            idx = cell.find(marker)
            if idx >= 0:
                prefix, suffix = cell[:idx], cell[idx + len(marker):]
                if re.search(
                        r"(禁止使用|禁止采用|禁止|不得使用|不得采用|不得|"
                        r"不使用|不用|不要使用|不要|无需|不必|不是|非|"
                        r"拒绝|取消|忽略|弃用|作废|失效|停用|禁用|"
                        r"请勿使用|切勿使用|请勿|切勿|不予采用|勿用)"
                        r"\s*(使用|采用|走|用)?\s*(https?://)?\s*$",
                        prefix) or re.search(
                        r"(禁止|不得|不使用|不用|不要|无需|不必|拒绝|"
                        r"取消|忽略|请勿|切勿|不予采用)[^|]{0,12}$", prefix):
                    errors.append(f"marker negated in row {name}: {marker}")
                if re.search(
                        r"作废|失效|弃用|废弃|停用|禁用|不得|禁止|"
                        r"不使用|不要使用|不可使用|改走|换用|替代|"
                        r"无需|不必|不再|过时|过期|下线|勿用|改用|"
                        r"(?i:deprecated|do not use)", suffix):
                    errors.append(f"marker deprecated in row {name}: {marker}")
        # Source cell: no negation wording at all.
        if re.search(r"禁止|不得|不使用|不用|不要|不可|无需|不必|"
                     r"非官方|改走|自建网关", cells[1]):
            errors.append(f"source cell negated {name}")
        for guard in ROW_GUARDRAILS.get(name, ()):
            if guard not in cells[2]:
                errors.append(f"row guardrail missing {name}: {guard}")
        if "UNKNOWN" in cells[3] and re.search(
                r"https?://|[\w-]+\.(com|us|org|io)\b", cells[3]):
            errors.append(f"logo URL in UNKNOWN row {name}")
    return list(dict.fromkeys(errors))


# FAIL 6400821904 / fix-list 7822109679 r10 matrix: 111 cases
# (core W1 17 + A4 15 + B4 4 + C4 7 + S4 6 + L4 11, plus 51
# same-class siblings), self-run before pushing (#sm354k).


# Wiring (split only, no logic change): core _template_view_bad
# resolved _credential_shape as a module global at call time in the
# original single file; inject it into the core namespace.
import connectors_batch1_comms_core as _core

_core._credential_shape = _credential_shape
