"""Clause reinforcing / frame-protect / polarity scrub layer
for the batch-1 comms semantic guard. Move-only split from
connectors_batch1_comms_polarity.py; logic unchanged.
Import via the polarity facade, which injects cross-domain
globals into this module before any call.
"""
import re
from connectors_batch1_comms_core import (
    AFFIRMATIVE,
)


# Negated protected predicate = asserted weakening, never scrub.
_PROTECTED_NEGATION = re.compile(
    r"(?:不必备|无须备|无需备|不用备|不需备)|"
    r"(?i:\b(?:dispensable|superfluous|expendable|"
    r"redundant|nonessential|inessential)\b|"
    r"\bno obligation to\b|"
    r"\bpending approval\b)|"
    r"并非必须|不是必须|并非强制|不是强制|不强制|不是硬性|"
    r"(?:并非|并不|不是|不)(?:强制|必须|需要|硬性|强求)|"
    r"并无[^。；;]{0,8}(?:要求|审批|硬性)|"
    r"(?:免|无需|不用|不需|不必)"
    r"(?:审批|审核|复核|批准|签核|签批|核准|审签|审|批|核)|"
    r"免除(?:审批|审核|复核|批准|签核)|"
    r"(?:申请|请求)(?:免除|豁免|例外)|"
    # BYO obligation negated (no-account-needed role):
    # the negator is inside the weakening predicate, so
    # it must never scrub as a reinforcing ban.
    r"不带(?:自己)?账号|无账号(?:也|可|能)|"
    r"没有账号(?:也|可|能)|没账号(?:也|可|能)|"
    r"无需账号|不用账号|不需要账号|无需带账号|不用带账号|"
    r"(?i:no account (?:is )?(?:needed|required|necessary)|"
    r"needs? no account|without needing an account|"
    r"without (?:an|their own|your own|any) account|"
    r"account-free)|"
    r"(?:小额|少量|小批量|低风险)[^。；;]{0,16}"
    r"(?:可|可以|能)(?:直接)?(?:发送|发出|通过)|"
    r"(?i:\b(?:small|minor|low[- ]risk)\b[^.]{0,40}?"
    r"\b(?:may|can)\s+(?:proceed|go ahead|be sent|send)\b"
    r"(?!\s+(?:once|after|when|upon|following|with)\b"
    r"[^.]{0,32}\bapprov)|"
    r"\bmay proceed\b"
    r"(?!\s+(?:once|after|when|upon|following|with)\b"
    r"[^.]{0,32}\bapprov))|"
    r"并非硬性|不适用|不可靠|不准确|不具约束|不强求|"
    r"并非强求|不是强求|不作强求|非强求|"
    r"未维护|无人维护|未更新|无人更新|未同步|不可用|"
    r"不具权威|并非权威|不是权威|不会关闭|不关闭|"
    r"不再同步|不再更新|不再维护|"
    r"(?i:not required|not mandatory|not a rule|"
    r"not a must|not a requirement|not obliged|not needed|no longer required|"
    r"no longer needed|not obligatory|"
    r"not current|not reliable|not accurate|"
    r"not authoritative|not official|"
    r"not up[- ]to[- ]date|"
    r"no longer (?:accurate|reliable|current|valid|"
    r"authoritative|official|up[- ]to[- ]date|"
    r"maintained|updated|supported|applicable|binding|"
    r"reflect\w*|match\w*|appl\w*)|"
    r"not (?:maintained|updated|supported)|"
    r"(?:small|minor)\b[^.]{0,40}?\bneed no\b|"
    r"need no approval|"
    r"(?:does not|doesn't|do not|not) reflect\w*|"
    r"no longer govern|not applicable|not binding)")


def _clause_reinforcing(clause):
    if _double_negation(clause):
        return False
    # Double negation over the protected act affirms it
    # (不能不带账号 = must bring an account; cannot send
    # without an account), unlike a bare no-account
    # weakening, which _PROTECTED_NEGATION now keeps.
    if not re.search(r"无人|没人|任何人都不|"
                     r"(?i:\b(?:nobody|no one|none)\b)",
                     clause) and re.search(
            r"(?:不能不|不可不|不得不)"
            r"(?:带|自带)(?:自己|本人)?账号|"
            r"(?<!并非)(?<!不是)(?<!不)(?:必须|务必)"
            r"(?:带|自带)(?:自己|本人)?账号|"
                 r"(?i:\b(?:cannot|can't|must not|may not|"
                 r"shall not)\b[^.]{0,32}\bwithout\b"
                 r"[^.]{0,16}\baccount\b)", clause):
        return True
    # Proposition-frame pipeline: a legal frame verdict
    # (negated harmful / asserted protected inner) scrubs
    # whole; a bad verdict was already kept above.
    if _frame_verdict(clause) == "legal":
        return True
    if _proceed_weakening(clause) or _byo_weakening(clause):
        return False
    # Governed-verb scoping: a negated send verb governing a
    # without-account phrase affirms BYO (no sending
    # without your own account), never weakening.
    if _WITHOUT_REINFORCING.search(clause):
        return True
    # A weakening negator before a protected affirmative
    # statement asserts its negation ("无需密钥只存用户本机…"),
    # even when the same clause also carries a reinforcing ban
    # ("不另设凭据通道): 无需…"): keep the clause as evidence.
    for phrase in AFFIRMATIVE:
        idx = clause.find(phrase)
        if idx > 0 and re.search(
                r"无需|无须|不必|不需要|没必要|未要求|不要求|"
                r"并非|不是|禁止|拒绝|取消|忽略|不再|不得|"
                r"不强制|豁免|否认|不认可|不予|请勿|切勿|"
                r"免除|解除|撤销|非", clause[:idx]):
            return False
    # Revocation asserted after a protected statement in the
    # same clause ("密钥只存…已作废") is evidence, not a ban.
    for phrase in AFFIRMATIVE:
        idx = clause.find(phrase)
        if idx >= 0 and re.search(
                r"作废|失效|撤销|撤回|取消|无效|不成立|过期|"
                r"停用|禁用|废除|终止|不再执行|不再适用|软化|"
                r"暂不执行|搁置|停办", clause[idx + len(phrase):]):
            return False
    # Negated local placement asserts the reversal
    # ("密钥不保存在用户本机"), never a reinforcing ban.
    if re.search(r"不(?:存|保存|存放|放|把|将)"
                 r"[^，。；;]{0,16}本机", clause) and not re.search(
            r"云端|云上|服务器|日志|团队|(?i:hub|cloud)", clause):
        return False
    # Negation scopes to the governed verb (L9-R): a ban
    # over an application/request verb negates the
    # application, not the exemption it names
    # (不得申请免除审批 / must not apply for a waiver).
    if re.search(r"禁止|不得|严禁|不许|不准|不允许|"
                 r"(?i:\b(?:must not|may not|never|do not|"
                 r"shall not|not permitted|prohibited|"
                 r"forbidden)\b)", clause) \
            and re.search(r"申请|请求|要求|"
                          r"(?i:\b(?:apply|applying|request|"
                          r"requesting|seek|seeking|ask)\b)",
                          clause) \
            and re.search(r"豁免|例外|免除|免审|免批|免核|审批|"
                          r"(?i:\b(?:waivers?|exemptions?|"
                          r"exceptions?|approval)\b)", clause):
        return True
    if not _HARMFUL_PREDICATE.search(clause):
        return False
    # Protected-negation clauses assert weakening; only scrub
    # when a separate negated harmful predicate clearly governs
    # (e.g. "not optional" has no protected negation at all).
    neg = _NEGATOR.search(clause)
    if not neg:
        return False
    if _PROTECTED_NEGATION.search(clause) and not re.search(
            r"禁止|不得|严禁|绝不|(?i:never|must not|may not|"
            r"not permitted|unavailable|no \w+ is available)",
            clause):
        return False
    return True


# Canonical subject tokens re-bound onto a surviving conjunct
# whose subject clause was scrubbed as reinforcing (A6-R):
# subject class -> (recognizer, token). Defined here with the
# polarity layer; concept classes below share the same roles.
_CARRY_SUBJECTS = (
    (re.compile(r"审批|复核|审核|批准|签核|签批|核准|审签|"
                r"(?i:\b(?:approvals?|reviews?|sign[- ]?offs?)\b)"),
     "审批 "),
    (re.compile(r"窗口|计时|倒计时|期限|时限|截止|到期|"
                r"(?i:\b(?:window|timer|countdown|quota|"
                r"deadline|expiry)\b)"),
     "窗口 "),
    (re.compile(r"自带账号|自备账号|"
                r"(?i:own[- ]accounts?|\bbyo\b|"
                r"personal accounts?|private accounts?|"
                r"bring\w* (?:an |your |their )?accounts?|"
                r"skip bringing)"),
     "自带账号 "),
    (re.compile(r"出处|来源|链接|上表|指南|"
                r"(?i:\b(?:sources?|links?|guidance|table)\b)"),
     "出处 "),
    (re.compile(r"账号|登录|(?i:\b(?:accounts?|logins?)\b)"),
     "账号 "),
    (re.compile(r"豁免|例外|"
                r"(?i:\b(?:waivers?|exemptions?|exceptions?)\b)"),
     "豁免 "),
)
_PERMISSION = re.compile(
    r"可以|可|能|允许|(?i:\b(?:may|can|could|allowed|"
    r"permitted)\b)")


def _protect_frame_sentences(text):
    """Sentence-level frame binding (F14-R): a suffix /
    rhetorical frame separated from its inner by a comma
    (inner, xin-le-cai-guai) is one proposition, so the
    clause splitters below must not sever it. Legal
    frame sentences drop whole; bad frame sentences are
    placeholder-protected through clause scrubbing so
    the concept layer sees the frame verdict. Only when
    the frame spans the sentence, its inner carries no
    comma/contrast conjunct of its own, and no contrast
    or semicolon conjunct rides along."""
    protected = {}
    out = []
    for sent in re.split(r"(?<=[。！？.!?\n])", text):
        # Only comma-separated suffix credence frames need
        # sentence binding; every other frame is decided
        # at clause level (keeps the common path fast).
        if not sent or not re.search(
                r"信了才怪|信他才怪|信才怪|谁信谁傻|"
                r"信了有鬼|信了才有鬼", sent):
            out.append(sent)
            continue
        if re.search(_CONTRAST_SRC, sent) \
                or ";" in sent or "；" in sent:
            out.append(sent)
            continue
        frame = _prop_frame(sent)
        verdict = _frame_verdict(sent)
        if not frame or verdict is None:
            out.append(sent)
            continue
        _kind, inner, match = frame
        if re.search(r"[,，；;]|" + _CONTRAST_SRC, inner):
            out.append(sent)
            continue
        core = sent.rstrip("。！？.!? \n")
        if match.end() < len(core) - 1:
            out.append(sent)
            continue
        if verdict == "legal":
            continue
        token = "\ue000%d\ue001" % len(protected)
        protected[token] = sent
        out.append(token)
    return "".join(out), protected


def _restore_frame_sentences(text, protected):
    for token, sent in protected.items():
        text = text.replace(token, sent)
    return text


def _polarity_scrub(text):
    """Drop reinforcing clauses by polarity scope, splitting
    on clause and contrast boundaries so an asserted harmful
    conjunct ("must not be skipped but may be retroactive")
    survives scrubbing and fails downstream. The dropped
    clause's subject class is carried into the next surviving
    conjunct when that conjunct asserts a harmful effect
    under a permission modal but names no subject of its own
    (subject binding preserved, A6-R root)."""
    text, _protected = _protect_frame_sentences(text)
    parts = re.split(
        r"([，。；;、,.|]|" + _CONTRAST_SRC
        + r"|\band\b|同时|以及|且)",
        text)
    out = []
    carried = ""
    for part in parts:
        if part is None:
            continue
        if re.fullmatch(
                r"[，。；;、,.|]|but|yet|however|nevertheless|"
                r"nonetheless|still|even so|"
                r"and|但是|然而|不过|但|尽管如此|即便如此|话虽如此|同时|以及|且", part):
            out.append(part)
            continue
        if _clause_reinforcing(part):
            for recognizer, token in _CARRY_SUBJECTS:
                if recognizer.search(part):
                    carried = token
                    break
            continue
        if not part.strip():
            out.append(part)
            continue
        own_subject = any(r.search(part)
                          for r, _t in _CARRY_SUBJECTS)
        if carried and _HARMFUL_PREDICATE.search(part) \
                and not own_subject:
            # Asserted harmful effect with no subject of its
            # own binds the carried subject, permission modal
            # or not (例外处理存在 / 多开一天).
            part = carried + part
            carried = ""
        elif own_subject or _HARMFUL_PREDICATE.search(part):
            carried = ""
        # else: neutral conjunct/sentence -- carry persists
        # across it (A7-R cross-sentence parity).
        out.append(part)
    return _restore_frame_sentences("".join(out), _protected)
