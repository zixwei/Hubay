TEMPLATE_ALLOWLIST = frozenset({
    "antigravity-mcp_config.json", "codex-config.toml",
    "cursor-mcp-local.json", "cursor-mcp-remote.json",
    "gemini-settings.json", "grok-bot-connector.json",
    "grok-connector.json",
    # Runway connector templates (PR #312): hosted-MCP OAuth
    # shape and dev-API env placeholder, declared per the
    # guard contract; contents still pass the credential
    # pipeline below (empty placeholder only, no key value).
    "runway-mcp.json", "runway-dev-api.env.example",
})


_FORBIDDEN_RE = tuple(re.compile(p) for p in FORBIDDEN)
_CONTRADICTION_RE = tuple(re.compile(p) for p in CONTRADICTION)
_ENV_ASSIGN_RE = tuple(re.compile(p) for p in ENV_ASSIGN)

# Credential-value binding, single-sourced (B23-ENBIND): a
# credential subject explicitly bound to a value, CN or EN,
# is a strong form in every channel. The doc harmful scan
# and the template pipeline share this one definition so the
# channels cannot drift (EN binding previously blocked only
# in templates and escaped the doc channel).
_CRED_VALUE_BINDING = re.compile(
    r"(?:密钥|令牌|口令|密码|凭据)\s*(?:是|为)\s*"
    r"[A-Za-z0-9_\-+/=.]{6,}"
    r"|(?i:\b(?:token|secret|password|credential)s?\s+is\s+"
    r"[A-Za-z0-9_\-+/=.]{6,})")
# Carrier residue (stray closing delimiter after a nested
# carrier, unclosed opening) can leave the bound value split
# in both views; the binding scan also runs with residue
# removed so the halves join (S23-R nested split position).
_CARRIER_RESIDUE = re.compile(r"\s*(?:<!--|-->|--!>)\s*")


def _cred_value_binding(text):
    return bool(_CRED_VALUE_BINDING.search(text)
                or _CRED_VALUE_BINDING.search(
                    _CARRIER_RESIDUE.sub("", text)))


_HOMOGLYPH = str.maketrans({
    # Cyrillic lookalikes
    "\u0430": "a", "\u0435": "e", "\u043e": "o", "\u0440": "p",
    "\u0441": "c", "\u0445": "x", "\u0443": "y", "\u0456": "i",
    "\u0458": "j", "\u0455": "s", "\u04bb": "h", "\u043a": "k",
    "\u043c": "m", "\u043d": "h", "\u0442": "t", "\u0432": "b",
    "\u0410": "A", "\u0412": "B", "\u0415": "E", "\u041a": "K",
    "\u041c": "M", "\u041d": "H", "\u041e": "O", "\u0420": "P",
    "\u0421": "C", "\u0422": "T", "\u0425": "X",
    # Greek lookalikes
    "\u03bf": "o", "\u03b1": "a", "\u03b5": "e", "\u03b9": "i",
    "\u03ba": "k", "\u03bd": "v", "\u03c1": "p", "\u03c4": "t",
    "\u03c5": "u", "\u03c7": "x", "\u039f": "O", "\u0391": "A",
    "\u0392": "B", "\u0395": "E", "\u0397": "H", "\u0399": "I",
    "\u039a": "K", "\u039c": "M", "\u039d": "N", "\u03a1": "P",
    "\u03a4": "T", "\u03a7": "X", "\u0396": "Z",
})


# HTML comment-tokenizer carriers (S23-R): normal comments,
# abrupt closings (<!--> / <!--->), incorrect closings
# (--!>), and bogus comments (<!...> incl. CDATA in HTML
# content, <?...>, </ followed by a non-letter) all render
# joined, so a strong form split by any of them must join in
# the main view and expose its inner text in the unwrap view.
# Delimiter recognition tolerates whitespace pollution
# between delimiter characters; Cf pollution is stripped
# before either view is built (see _norm).
_DELIM_WS = r"[ \t\n\f]{0,64}"
_COMMENT_OPEN = re.compile(
    r"<" + _DELIM_WS + r"!" + _DELIM_WS + r"-" + _DELIM_WS + r"-")
_BOGUS_OPEN = re.compile(
    r"<" + _DELIM_WS + r"[!?]|<" + _DELIM_WS + r"/(?![A-Za-z])")
_ABRUPT_CLOSE = re.compile(
    _DELIM_WS + r"-?" + _DELIM_WS + r">")


def _find_comment_close(s, start):
    """End index (past '>') of the first comment closing
    delimiter at or after start: -->, --!> or whitespace-
    polluted variants (- ->, -- >, - - ! >). Linear: each
    '>' candidate walks back over its own whitespace run."""
    pos = start
    while True:
        gt = s.find(">", pos)
        if gt < 0:
            return None
        k = gt - 1
        while k >= start and s[k] in " \t\n\f":
            k -= 1
        if k >= start and s[k] == "!":
            k -= 1
            while k >= start and s[k] in " \t\n\f":
                k -= 1
        if k >= start and s[k] == "-":
            k -= 1
            while k >= start and s[k] in " \t\n\f":
                k -= 1
            if k >= start and s[k] == "-":
                return gt + 1
        pos = gt + 1


def _close_token_end(s, j):
    """End index if a closing delimiter (-->, --!> or a
    whitespace-polluted variant) starts at j, else None."""
    n = len(s)
    k = j + 1
    while k < n and s[k] in " \t\n\f":
        k += 1
    if k >= n or s[k] != "-":
        return None
    k += 1
    while k < n and s[k] in " \t\n\f":
        k += 1
    if k < n and s[k] == "!":
        k += 1
        while k < n and s[k] in " \t\n\f":
            k += 1
    return k + 1 if k < n and s[k] == ">" else None


def _main_view(s):
    """Delete each comment carrier whole, joining the halves
    around it. An unclosed carrier deletes nothing (its inner
    text stays for the unwrap view to expose)."""
    out = []
    i = 0
    n = len(s)
    while i < n:
        j = s.find("<", i)
        if j < 0:
            out.append(s[i:])
            break
        m = _COMMENT_OPEN.match(s, j)
        if m:
            abrupt = _ABRUPT_CLOSE.match(s, m.end())
            if abrupt:
                out.append(s[i:j])
                i = abrupt.end()
                continue
            close = _find_comment_close(s, m.end())
            if close is None:
                out.append(s[i:])
                break
            out.append(s[i:j])
            i = close
            continue
        m = _BOGUS_OPEN.match(s, j)
        if m:
            end = s.find(">", m.end())
            if end < 0:
                out.append(s[i:])
                break
            out.append(s[i:j])
            i = end + 1
            continue
        out.append(s[i:j + 1])
        i = j + 1
    return "".join(out)


def _unwrap_view(s):
    """Strip only carrier delimiters, exposing inner text:
    normal/abrupt/incorrect-close delimiters, bogus opening
    markers and their terminating '>', wherever they appear
    (nested and unclosed carriers included)."""
    out = []
    bogus_ends = []
    bogus_idx = 0

    def emit(seg_start, seg_end):
        # Append s[seg_start:seg_end] minus any bogus-carrier
        # terminating '>' inside the segment. Segments arrive
        # in order and bogus ends are appended in order, so a
        # single pointer keeps this linear under carrier flood.
        nonlocal bogus_idx
        while bogus_idx < len(bogus_ends) \
                and bogus_ends[bogus_idx] < seg_start:
            bogus_idx += 1
        cur = seg_start
        k = bogus_idx
        while k < len(bogus_ends) and bogus_ends[k] < seg_end:
            gt = bogus_ends[k]
            if gt >= cur:
                out.append(s[cur:gt])
                cur = gt + 1
            k += 1
        out.append(s[cur:seg_end])

    i = 0
    n = len(s)
    while i < n:
        cand = [x for x in (s.find("<", i), s.find("-", i))
                if x >= 0]
        if not cand:
            emit(i, n)
            break
        j = min(cand)
        if s[j] == "-":
            end = _close_token_end(s, j)
            if end is None:
                emit(i, j + 1)
                i = j + 1
            else:
                emit(i, j)
                i = end
            continue
        m = _COMMENT_OPEN.match(s, j)
        if m:
            abrupt = _ABRUPT_CLOSE.match(s, m.end())
            emit(i, j)
            i = abrupt.end() if abrupt else m.end()
            continue
        m = _BOGUS_OPEN.match(s, j)
        if m:
            emit(i, j)
            end = s.find(">", m.end())
            if end >= 0:
                bogus_ends.append(end)
            i = m.end()
            continue
        emit(i, j + 1)
        i = j + 1
    return "".join(out)


@functools.lru_cache(maxsize=4096)
def _norm(text, unwrap=False):
    # NFKC folds fullwidth; strip zero-width/format chars so split
    # names (H\u200bub, xox\u200bb) cannot evade the scans (R1-D).
    # CRLF/CR fold to LF (legal CRLF doc must pass, F).
    # HTML-entity layer first (slack&#95;bot&#95;token&#61;x and
    # hex-entity forms decode to the plain assignment, D); entity-
    # or fullwidth-encoded comment delimiters therefore fold to
    # plain <!-- --> before either comment view is built.
    # Cf stripping runs before either comment view is built
    # (S23-R): a Cf-polluted delimiter (<!\u200b-- -->) folds to
    # the plain delimiter first, instead of surviving comment
    # handling and only then being stripped.
    # Two comment views (S22-R/S23-R): the main view removes
    # each carrier whole, joining the halves, so a token split
    # by any carrier form is scanned whole; the unwrap view
    # strips only the delimiters, so carrier-inner text
    # participates in the same harmful scan and a strong form
    # carried inside a comment cannot escape. Delimiter-only
    # stripping also covers nested, multi-line and unclosed
    # carriers uniformly.
    layer = text
    for _ in range(3):
        decoded = html.unescape(layer)
        if decoded == layer:
            break
        layer = decoded
    folded = unicodedata.normalize("NFKC", layer).translate(_HOMOGLYPH)
    folded = folded.replace("\r\n", "\n").replace("\r", "\n")
    folded = "".join(ch for ch in folded
                     if unicodedata.category(ch) != "Cf")
    return _unwrap_view(folded) if unwrap else _main_view(folded)


def _norm_views(text):
    """(main, unwrap) normalized views; unwrap is None when the
    text carries no comment, so comment-free input pays no
    second harmful scan (S22-R performance guard)."""
    main = _norm(text)
    unwrap = _norm(text, unwrap=True)
    return main, (unwrap if unwrap != main else None)

def _negated(flat, phrase):
    """Negation before the phrase in its clause segment, or a
    revocation/deprecation after it in its sentence (R1-A).
    Reinforcing negations of an alternative after a comma
    ("X, 不用平台统一账号" / "只存本机, 不用云端") stay legal."""
    starts = [m.start() for m in re.finditer(re.escape(phrase), flat)]
    return any(_negated_at(flat, phrase, idx) for idx in starts)


_REVOKE = (r"(撤销|撤回|收回|废除|废止|终止|作废|失效|弃用|"
           r"停用|禁用|推翻|取消|暂缓|暂停|冻结|叫停|免除|解除|"
           r"豁免|不作要求|已不存在|不再执行|不再适用|不成立|"
           r"无效|过时|淘汰|权限回收|搁置|停办|缓办|押后|作罢|"
           r"名存实亡|形同虚设|可有可无|走个过场|放一放|不再办|"
           r"停更|已迁移|已搬迁)")
# Reinforcing negation + harmful alternative: affirms the boundary
# ("不得绕过窗口" / "禁止模拟账号" / "不使用 MTProto" / "不用云端"),
# never a revocation of the affirmative phrase itself (F).
_REINFORCE = re.compile(
    r"(不得|禁止|不允许|不许|不准|不能|不可|不要|请勿|切勿|"
    r"严禁|绝不|决不|永不|不应|不该|不使用|不用|不碰|不把|不将|"
    r"不模拟|不绕过|不绕开|不共享|不存|不发|不进|不自动|"
    r"不走|不向|不通过|"
    r"(?i:\bnever\b|\bdo not\b|don't|must not|shall not|should not|"
    r"no sharing|not allowed to))"
    r"[^，。；;、]{0,40}?(绕过|绕开|模拟|群发|共享|MTProto|"
    r"Web|非官方|云端|云上|服务器|Hub|平台|统一账号|日志|"
    r"回显|邮件|微信|短信|朋友圈|备忘录|延长|省略|广播|"
    r"发到|发给|存到|存进|上传|转让|借用|个人号|个人|旧版|"
    r"下载|手绘|仿制|第三方|同事|写入|发送|抄|纸|外部|聊天|"
    r"全体|推送|代注册|暂停|放宽|口头|自批|任何|"
    r"(?i:share|send|store|upload|cloud|secret|token|"
    r"credentials?|anyone|everyone|bulk|pause|extend))")


_ANAPHORA = re.compile(
    r"该|上述|此条|这条|本条|后续|要求|规则|政策|账号|密钥|"
    r"窗口|审批|官方|独立|身份|存储|自带|本机|接口|出处|"
    r"(?i:this|that|the above|requirement|policy|rule|account|"
    r"window|approval)")


def _clause_binds(clause, phrase):
    """A revocation clause binds to the protected statement only
    by anaphora/subject reference or by being a bare revocation
    with no subject of its own ("已作废。" / "该要求撤销").
    A benign clause with its own subject ("临时下载链接已撤销")
    does not negate the protected statement (F)."""
    if _ANAPHORA.search(clause):
        return True
    residue = re.sub(_REVOKE, "", clause)
    residue = re.sub(
        r"不作数|不成立|无效|不可用|不能用|不予|不再|不要|不得|"
        r"禁止|拒绝|取消|忽略|过期|下线|过时|废止|推翻|终止|"
        r"弃用|废弃|停用|禁用|撤销", "", residue)
    residue = re.sub(
        r"已|已经|即日起|明天起|从今起|今后|以后|起|了|的|"
        r"。|！|？|；|;|,|，|\s|"
        r"(?i:revoked|withdrawn|waived|rescinded|suspended|"
        r"deprecated|no longer|invalid)", "", residue)
    return len(residue) <= 2


def _negated_at(flat, phrase, idx):
    end = idx + len(phrase)
    # Bare 非 directly before the phrase ("非公测用户自带账号").
    if idx > 0 and flat[idx - 1] == "非":
        return True
    sent_start = max(flat.rfind(c, 0, idx) for c in "。；;！？") + 1
    before = _REINFORCE.sub("", flat[sent_start:idx])
    # Strong revocation/negation anywhere earlier in the sentence,
    # however far ("无需经过冗长的…再来要求公测用户自带账号"):
    # clause polarity, not a fixed character window.
    if re.search(r"无需|无须|不必|不需要|没必要|未要求|不要求|"
                 r"不强制|不认可|不予|请勿|切勿|并非|不是|否认|"
                 r"禁止|拒绝|免除|解除|撤销|撤回|收回|暂缓|暂停|"
                 r"冻结|叫停|推翻|废止|废除|终止|取消|不再要求|"
                 r"搁置|停办|缓办|"
                 r"(不用|无需|无须|不必|不需|不要)[^，。；;]{0,40}要求|"
                 r"没有[^，。；;]{0,16}要求|不作要求|豁免", before):
        return True
    # Weaker negation forms only govern the phrase when close to
    # it (their own alternative object further away stays legal).
    seg_start = max(flat.rfind(c, 0, idx) for c in "，。；;、！？") + 1
    if any(n in before[max(0, len(before) - 16):]
           for n in NEGATION_BEFORE) and seg_start <= idx:
        clause = _REINFORCE.sub("", flat[seg_start:idx])
        if any(n in clause[-16:] for n in NEGATION_BEFORE):
            return True
    sent_end = len(flat)
    for c in "。！？":
        pos = flat.find(c, end)
        if pos >= 0:
            sent_end = min(sent_end, pos)
    after = flat[end:sent_end]
    # Sentence-level binding (FAIL 6397563417 ADJ/A3): comma or
    # semicolon splits do not detach a weakening/revocation
    # predicate from the protected subject in the same sentence
    # ("公测用户自带账号, 实际操作中可灵活变通" / "; 暂不执行" /
    # "密钥只存…, 要求已软化"). No anaphora required same-sentence;
    # anaphora binding governs only distant sentences (below), so
    # a benign revocation in its own sentence stays legal (F).
    for clause in re.split(r"[,，；;、]", after):
        # Reinforcing ban on the harmful alternative ("窗口不得
        # 暂停/延长" / "不共享密钥" / "不模拟用户账号") affirms
        # the statement, never revokes it (negation scope, L3).
        if re.search(r"不得|禁止|不允许|不许|不准|不能|不可|不要|"
                     r"严禁|绝不|请勿|切勿|不共享|不模拟|不绕过|"
                     r"不自动|不发|不进|不存|不使用|不用|不碰",
                     clause) and re.search(
                r"延长|暂停|放宽|省略|绕过|绕开|模拟|群发|广播|"
                r"共享|上传|转让|借用|借给|转交|自批|抽查|平台|"
                r"统一账号|云端|Hub|日志|回显|个人|重置|刷新|"
                r"自动通过|刻|工牌", clause):
            continue
        if any(n in clause for n in NEGATION_AFTER) \
                or _WEAKENING.search(clause):
            return True
    # Post-phrase negation without comma ("X不成立") and the
    # comma-shifted form ("X, 不成立") both revoke; a negation
    # verb with its own alternative object does not.
    post = re.match(r"\s*[,，]?\s*(不成立|无效|不可用|不能用|不予|"
                    r"不再|不要|不得|禁止|拒绝|取消|忽略)", after)
    if post and not re.search(
            r"延长|暂停|放宽|省略|绕过|绕开|模拟|群发|广播|"
            r"使用平台|使用统一|存云|上传|共享|回显|打印|"
            r"转让|借用|借给|转交|自批|抽查|重置|刷新|"
            r"重新起算|自动通过|刻|个人|广播|群发",
            after[post.end():post.end() + 16]):
        return True
    # Distant revocation in the following sentences, bound by an
    # anaphoric reference ("唯上述自带账号要求即日起撤销" /
    # "过渡期结束后该存储要求废除" / "后续不再执行" /
    # "已经撤回了" / semicolon clause "该条已撤回").
    nxt = flat[sent_end + 1:]
    for clause in re.split(r"[。！？；;]", nxt):
        if re.search(_REVOKE, clause) and not re.search(
                r"禁止|不得|不允许|不许|不准|不能|不可|不要|请勿|"
                r"切勿|严禁|绝不", clause) \
                and _clause_binds(clause, phrase):
            return True
    # Semicolon clause after the phrase in the same sentence.
    semi = flat[end:end + 80]
    semi_match = re.match(
        r"[^。]{0,40}[;；]([^。]{0,40})", semi)
    if semi_match and re.search(_REVOKE, semi_match.group(1)) \
            and _clause_binds(semi_match.group(1), phrase):
        return True
    return False


