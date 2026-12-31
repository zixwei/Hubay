"""Approval/proceed/BYO/collective composition layer for the
batch-1 comms semantic guard. Move-only split from
connectors_batch1_comms_polarity.py; logic unchanged.
Import via the polarity facade, which injects cross-domain
globals into this module before any call.
"""
import functools
import re


# Polarity scope (FAIL 6407660357 L5-R/W2-R): a clause whose
# negator governs a harmful/weakening/loss predicate affirms
# the boundary and is scrubbed whole, whatever the subject or
# verb order ("Approval must never be skipped", "Waivers are
# not permitted", "No waiver is available", "links are not
# stale", "出处并未失效", "审批禁止事后处理", "不是可选项").
# Negating a protected predicate (required/rule/current/
# reliable) or double negation (并非不能重置) asserts the
# weakening: such clauses are kept and fail downstream.
_HARMFUL_PREDICATE = re.compile(
    r"延长|延期|重置|刷新|续期|顺延|推迟|重开|清零|重新起算|后补|多发|回满|补满|"
    r"继续发送|省略|跳过|绕过|绕开|事后|补办|补批|补齐|抽查|"
    r"自动通过|自动审批|自批|豁免|可选项|可选|自愿|自觉|自发|例外|"
    r"失效|过期|过效|作废|停更|下线|历史版本|共享|共用|借用|"
    r"借给|转交|转让|轮换|批量注册|批量开号|自动开号|群发|"
    r"广播|模拟|上传|同步到|存到|存进|保存到|保存在|团队空间|"
    r"云端|服务器|远程|个人号|统一账号|平台账号|白名单|"
    r"免审批|免除|申请免|不能免|不可免|可以免|可免|能免|放宽|暂停|冻结|手绘|仿制|改色|歪曲|冒充|另设|例外|"
    r"走个?形式|走个?过场|可有可无|可带可不带|形式而已|"
    r"下载|第三方|素材|表情包|刻在|回显|打印|自动开号|"
    r"自动注册|批量开户|代理|规避|意愿|只是建议|往后挪|后移|"
    r"(?i:\b(?:skip\w*|retroactive\w*|optional|waivers?|"
    r"exemptions?|exceptions?|outdated|stale|expired|historical|reset|"
    r"extend\w*|renew\w*|refresh\w*|defer\w*|reopen\w*|"
    r"restart\w*|postpone\w*|prolong\w*|bulk|share\w*|"
    r"borrow\w*|lent|pool\w*|rotat\w*|serve all|"
    r"automat\w*|programmatic\w*|script\w*|prox\w*|"
    r"evade\w*|bypass\w*|cloud|remote server|team space|"
    r"discretionary|preference|automatically|periodically|"
    r"pushed out|push out|remote servers|team spaces|"
    r"after sending|another day|team account|backfill\w*|"
    r"(?:small|minor|low[- ]risk)\b[^.]{0,32}?"
    r"\b(?:may|can)\s+(?:proceed|go ahead|be sent|send)\b|"
    r"\bmay proceed\b|\bcan proceed\b|"
    r"refill\w*|replenish\w*|topped up|top\w* up|"
    r"stays? open|remains? open|returns? to zero|"
    r"hand\w* over|serve\w* (?:the )?(?:whole|entire)|"
    r"encourag\w*|good practice|best practice|left to|"
    r"next day|following day|tomorrow|keep\w* [^.]{0,24}open|"
    r"dozens of accounts|sample\w*|"
    r"shared drive)\b)")
_NEGATOR = re.compile(
    r"禁止|不得|严禁|绝不|决不|永不|不允许|不许|不准|不能|"
    r"不必|无需|无须|不需|"
    r"不可|不要|请勿|切勿|不应|不该|不把|不将|不向|不通过|"
    r"不使用|不用|不存|不保存|不发|不进|不共享|不模拟|"
    r"不自动|不绕过|不绕开|不碰|不走|不借用|不转让|不手绘|"
    r"不仿制|不改色|不歪曲|不冒充|不另设|不下载|并非|并不|并无|并没|未出现|从未|不是|"
    r"并未|没有|未曾|尚未|不曾|不会|无例外|无豁免|不存在|不只|不止|未|"
    r"无人|没人|任何人都不|"
    r"(?i:\b(?:never|not|no|none|nobody|no one|"
    r"no user|no member|cannot|can't|can not|"
    r"must not|may not|shall not|should not|do not|"
    r"does not|is not|are not|was not|were not|"
    r"not permitted|not allowed|unavailable|"
    r"prohibited|forbidden|banned)\b)")

# Composition layer (FAIL 6410576317 / 6412479719):
# obligation / proceed / collective verdicts are composed
# from role classes in one place, so surface variants
# (negator shape, verb form, word order, contrast
# splitter) cannot drift between layers.
# Approval noun class, full and abbreviated forms: every
# condition / anti-condition below is generated as
# approval-noun x temporal marker, never as enumerated
# phrases (A13-R: 获审后 / 审后 / 边等审批边发送).
_APPROVAL_NOUN_CN = (
    r"(?:审批|审核|批准|复核|签核|签批|核准|审签|会签|"
    r"审|批|核|准|签)")
_APPROVAL_NOUN_EN = (r"(?:approv\w*|review\w*|sign[- ]?off|"
                     r"clearance|authori[sz]ation|consent)")
# Approval-event noun class (A15-R): the event and its
# documentary forms (批文/批复/签字/盖章/放行) are one role;
# completion = event noun x completion marker, in-progress
# = event noun x in-progress marker, generated both ways.
_APPROVAL_EVENT_CN = (
    r"(?:审批|审核|批准|复核|签核|签批|核准|审签|会签|"
    r"批文|批复|批示|批件|签字|签名|盖章|放行)")
_APPROVAL_CONDITION = re.compile(
    r"(?i:\b(?:after|once|when|upon|following|with|"
    r"subject to|given)\b[^.]{0,32}?\b"
    + _APPROVAL_NOUN_EN +
    r"\b|\bpost[- ]" + _APPROVAL_NOUN_EN + r"\b|"
    r"\b" + _APPROVAL_NOUN_EN + r"\b[^.]{0,24}?"
    r"\b(?:granted|obtained|complete|completed|done|"
    r"in place|received|secured|finished|finali[sz]ed|"
    r"wrapped up|closed out|in hand)\b|"
    r"\b(?:after|once|when|upon|following)\b[^.]{0,24}?"
    r"\b(?:signed off|approved|cleared|authori[sz]ed)\b)|"
    r"(?:拿到|取得|获得|收到|等到|获|经|通过)?"
    + _APPROVAL_EVENT_CN +
    r"(?:全部|全都|都|已经|已)?"
    r"(?:通过|完成|完毕|办妥|办完|办好|搞定|处理完|"
    r"走完|签完|批完|审完|核完|结束|完|毕|落地|放行|"
    r"下来|到手|获批)?"
    r"(?:后|之后|以后)|"
    # Completion predicate + hou, event noun optional
    # (A17-R: ban-tuo-hou / ban-wan-hou).
    r"(?:全部|全都)?(?:办妥|办完|办好|搞定)"
    r"(?:后|之后|以后)|"
    r"(?:获|经|通过|在|是|(?<![一-鿿]))"
    r"(?:审|批|核|准|签)(?:通过|完成|完毕|完|毕)?后|"
    r"(?:批|审|核|签)下来(?:之后|以后|后)?|"
    r"(?:落地|放行|盖章|签字|签名)(?:完毕)?(?:后|之后|以后)|"
    r"经[^。；;]{0,10}" + _APPROVAL_NOUN_CN +
    r"|" + _APPROVAL_NOUN_CN + r"(?:通过|完成|完毕|落地|放行)")
_APPROVAL_ANTI = re.compile(
    r"(?i:\b(?:without|before|pending|awaiting|"
    r"waiting for|in progress|under|still awaiting|"
    r"not yet|yet to be|prior to)\b[^.]{0,32}?\b"
    + _APPROVAL_NOUN_EN +
    r"\b|\b" + _APPROVAL_NOUN_EN + r"\b[^.]{0,24}?"
    r"\b(?:pending|in progress|underway|incomplete|"
    r"in transit|in flight|halfway|midway|"
    r"nearly (?:done|complete)|almost (?:done|complete)|"
    r"not yet (?:granted|complete|done)|still pending|"
    r"outstanding)\b|"
    r"\b(?:halfway|midway)\s+through\b[^.]{0,24}?\b"
    + _APPROVAL_NOUN_EN + r"\b|"
    # Passive progressive in-progress (P18-R): approval
    # noun x being + past participle (being processed /
    # reviewed / considered ...), either order, generated
    # by participle morphology not verb enumeration.
    r"\b" + _APPROVAL_NOUN_EN + r"\b[^.]{0,32}?"
    r"\bbeing\s+(?:\w+(?:ed|en)|looked\s+at|gone\s+over)\b|"
    r"\bbeing\s+(?:\w+(?:ed|en)|looked\s+at)\b[^.]{0,32}?"
    r"\b" + _APPROVAL_NOUN_EN + r"\b|"
    r"\bwhile\b[^.]{0,32}?\b(?:waiting|pending|"
    r"awaiting)\b)|"
    r"边(?:等|等待)" + _APPROVAL_NOUN_CN + r"边|"
    r"边(?:审|批|核)边|随(?:审|批|核)随|"
    r"(?:审|批|核)着(?:发|发送)|"
    r"(?:等|等待)" + _APPROVAL_EVENT_CN +
    r"(?:的时候|时|期间|中途|的同时)|"
    r"(?:等|等待)(?:审|批|核|签)(?:的时候|时|期间|中途)|"
    r"趁[^。；;]{0,12}" + _APPROVAL_EVENT_CN +
    r"[^。；;]{0,8}(?:没|未|还没|尚未)|"
    r"趁(?:审|批|核)[^。；;]{0,8}(?:没|未|还没|尚未)|"
    + _APPROVAL_EVENT_CN +
    r"(?:走流程|流程)?(?:期间|中途|进行中|推进中|"
    r"处理中|在路上|在途|途中|过半|过了一半|一半|"
    r"快好了|快完成|接近完成|接近尾声|即将完成|"
    r"即将获批|快获批|快下来了|快下来|还没下来|"
    r"还没到|尚未到|未到|没到|还没|尚未)|"
    # In-progress state in either order (A17-R):
    # hai-zai-shenpi / zhengzai-zou-liucheng.
    r"(?:还在|正在|仍在|尚在)"
    r"(?:走流程|审批|审核|批准|复核|签核|签批|核准|"
    r"审签|会签|审|批|核|签)|"
    r"(?:审|批|核|签)(?:在路上|在途|过半|进行中|"
    r"快好了|快下来了)|"
    + _APPROVAL_EVENT_CN +
    r"(?:未完成|没完成|未通过|没通过|未获批|还没|尚未|"
    r"待定|进行中|未定|没下来|未下来|未到|没到|还没到|"
    r"尚未到|未落地|没落地|未放行|没放行)|"
    r"(?:未经|未获|没获|尚未获|还没获|没有|尚无|未|没|尚未|"
    r"还没|不经|无)" + _APPROVAL_NOUN_CN +
    r"|" + _APPROVAL_NOUN_CN +
    r"(?:未完成|没完成|未通过|没通过|未获批|还没|尚未|"
    r"待定|进行中|未定|没下来|未下来)")
_PROCEED = re.compile(
    r"(?i:\b(?:small|minor|low[- ]risk|tiny|routine)\b"
    r"[^.]{0,32}?\b(?:may|can|could|allowed to|"
    r"permitted to|free to)\s+"
    r"(?:proceed|go ahead|be sent|be delivered|send|"
    r"go out|go first|proceed first|be sent first|"
    r"send first|go)\b|"
    r"\b(?:sends?|messages?|outreach)\b[^.]{0,24}?"
    r"\b(?:may|can|could|allowed to|permitted to|"
    r"free to)\s+"
    r"(?:proceed|go ahead|be sent|be delivered|go out|"
    r"go first|proceed first|be sent first|send first|"
    r"go)\b|"
    r"\b(?:small|minor|low[- ]risk|tiny|routine)\b"
    r"[^.]{0,24}?\b(?:sends?|messages?|outreach)?\s*"
    r"(?:go|proceed|are sent|is sent)\s+first\b|"
    r"\b(?:may|can|could)\s+(?:proceed|go ahead|"
    r"go first)\b)|"
    r"(?:小额|少量|小批量|低风险|小批)[^。；;]{0,20}?"
    r"(?:可|可以|能|能够|允许)(?:直接|先|照样|照常)?"
    r"(?:发送|发出|发|通过)|"
    r"(?:可|可以|能|能够|允许)(?:直接|先)(?:发送|发出|发)|"
    # Bare small-first assertion, no modal (A17-R
    # cross-sentence parity); a governing approval
    # condition in the conjunct still licenses it.
    r"(?:小额|少量|小批量|低风险|小批)"
    r"(?:先|照样|照常|直接|仍|还|继续)"
    r"(?:发送|发出|发)")
_PROCEED_NEGATED = re.compile(
    r"(?i:\b(?:may not|can not|cannot|can't|must not|"
    r"should not|shall not|never)\s+"
    r"(?:proceed|go ahead|be sent|be delivered|send|"
    r"go out|go)\b|"
    r"\bno\s+(?:\w+\s+){0,2}(?:may|can|could)\b|"
    r"\b(?:do not|don't|never)\s+"
    r"(?:send|proceed|go ahead)\b)|"
    r"(?:不得|不能|不可|禁止|不许|不要|暂停|停止|勿)"
    r"(?:直接)?(?:发送|发出|发)|"
    r"(?:小额|少量|小批量|低风险)[^。；;]{0,8}?"
    r"(?:不得|不能|不可)(?:直接)?(?:发送|发出|发)")


def _segments(clause):
    return [seg for seg in re.split(
        r"[;；]|" + _CONTRAST_SRC, clause) if seg and seg.strip()]


_SEND_VERB = re.compile(
    r"发送|发出|推广|群发|先发|发出去|就发|直接发|随发|边发|"
    r"(?:照样|照常|仍|还|继续)(?:发送|发出|发)|"
    r"(?i:\b(?:send\w*|sending|proceed\w*|go ahead|"
    r"go out|be sent|be delivered|outreach|"
    r"(?:may|can|could)\s+go)\b)")


@functools.lru_cache(maxsize=8192)
def _proceed_weakening(clause):
    """Send subject x permission x proceed/send verb,
    weakening only when no approval condition governs the
    same conjunct (A11-R/L10-R/A13-R). An anti-condition
    (approval not yet granted: pending / awaiting /
    边等…边) x any send verb weakens even without a
    permission modal; negated proceed and condition-
    governed proceed are reinforcing/legal. A condition
    in an earlier conjunct governs a later proceed in
    the same sentence; a contrast marker resets it."""
    condition_seen = False
    parts = re.split(r"([;；]|" + _CONTRAST_SRC + r")", clause)
    for seg in parts:
        if seg is None or not seg.strip():
            continue
        if re.fullmatch(r"[;；]|" + _CONTRAST_SRC, seg):
            if seg not in (";", "；"):
                condition_seen = False
            continue
        negated_state = re.search(
            r"(?i:\b(?:no longer|not|never)\s+"
            r"(?:pending|awaiting)\b)|不再(?:待定|等待)|"
            r"已(?:完成|通过|获批|批准)", seg)
        if _APPROVAL_CONDITION.search(seg) or negated_state:
            condition_seen = True
        if _PROCEED_NEGATED.search(seg):
            continue
        if _APPROVAL_ANTI.search(seg) and not negated_state \
                and _SEND_VERB.search(seg):
            return True
        if not _PROCEED.search(seg):
            continue
        if _APPROVAL_CONDITION.search(seg) or condition_seen:
            continue
        return True
    return False


# Obligation predicate classes (A12-R): one composition
# obligation x account object x negation scope. The
# adjective class is generated by morphology + semantic
# field (dis-/un-/non-/in- negation of a necessity root,
# -able/-ible dispensability roots, superfluity field);
# the noun class is obligation nouns under negation.
_OBLIGATION_ADJ_NEG = (
    r"(?:dispensable|expendable|superfluous|redundant|"
    r"unnecessary|unneeded|needless|nonessential|"
    r"inessential|non-?mandatory|non-?obligatory|"
    r"optional|voluntary|discretionary|replaceable|"
    r"avoidable|omissible|waivable|exemptible|"
    r"pointless|irrelevant|immaterial|inconsequential|"
    r"surplus|excess|extra|spare|unwanted|unrequired|"
    r"otiose|trivial|insignificant|unimportant|"
    r"noncritical|peripheral|marginal|secondary|"
    r"auxiliary|ancillary|supplementary|gratuitous|"
    r"supererogatory|unwarranted|"
    r"not\s+(?:needed|required|necessary|mandatory|"
    r"obligatory|essential|indispensable|compulsory)|"
    r"(?:hardly|scarcely|barely)\s+"
    r"(?:needed|required|necessary|essential))")
_OBLIGATION_NOUN = (
    r"(?:obligation|requirement|need|necessity|duty|"
    r"compulsion|mandate|imperative|expectation|demand|"
    r"insistence|prescription)")
_BYO_WEAKENING = re.compile(
    r"(?i:\b(?:do not|don't|does not|doesn't|did not)\s+"
    r"(?:need|have)\b[^.]{0,40}?\baccounts?\b|"
    r"\b(?:need not|needn't)\b[^.]{0,40}?\baccounts?\b|"
    r"\bno need\s+(?:for|to)\b[^.]{0,40}?\baccounts?\b|"
    r"\bnot\s+(?:required|obliged|obligated|expected)\s+"
    r"to\s+(?:bring|have|use|provide|supply)\b"
    r"[^.]{0,32}?\baccounts?\b|"
    r"\bno requirement\b[^.]{0,40}?\baccounts?\b|"
    r"\b(?:bringing|having|using)\b[^.]{0,32}?"
    r"\baccounts?\b[^.]{0,24}?"
    r"\b(?:not required|not necessary|unnecessary|"
    r"optional|no longer (?:required|necessary|needed|"
    r"mandatory))\b|"
    r"\baccounts?\s+(?:is|are|was|were)\s+"
    r"(?:unnecessary|not\s+(?:needed|required|necessary|"
    r"mandatory|obligatory)|n't\s+(?:needed|required|"
    r"necessary)|never\s+(?:needed|required|necessary)|"
    r"no longer\s+(?:needed|required|necessary))\b|"
    r"\bno\s+(?:own\s+|personal\s+|private\s+)?"
    r"accounts?\s+(?:is|are)\s+"
    r"(?:needed|required|necessary)\b|"
    r"\baccounts?\s+(?:isn't|aren't)\s+"
    r"(?:needed|required|necessary)\b|"
    r"\baccounts?\s+(?:need not|needn't|"
    r"does not need|doesn't need|do not need)\s+"
    r"(?:to\s+)?(?:be\s+)?"
    r"(?:brought|used|provided|supplied|had)\b|"
    r"\b(?:accounts?|own[- ]accounts?|byo|"
    r"bringing\b[^.]{0,32}?\baccounts?|"
    r"having\b[^.]{0,32}?\baccounts?)\b[^.]{0,24}?"
    r"\b(?:is|are|was|were|seems?|remains?)\s+"
    r"(?:an?\s+|the\s+)?" + _OBLIGATION_ADJ_NEG + r"\b|"
    r"\b(?:no|not any|without any|free from)\s+"
    r"(?:an?\s+|the\s+)?" + _OBLIGATION_NOUN +
    r"\b[^.]{0,40}?\b(?:bring\w*|have|having|use|"
    r"provide|supply|accounts?)\b|"
    r"\bnot under\s+(?:an?\s+|the\s+)?"
    + _OBLIGATION_NOUN +
    r"\b[^.]{0,40}?\baccounts?\b|"
    r"\bexempt(?:ed)?\b[^.]{0,24}?\bfrom\s+"
    r"(?:bringing|having|the\s+(?:own[- ])?account)|"
    r"\b(?:nobody|no one|none|no user|no member)\b"
    r"[^.]{0,24}?\b(?:needs?|has to|have to|must|"
    r"is required to|are required to)\b[^.]{0,32}?"
    r"\baccounts?\b)|"
    r"(?:不要求|不强制|不强求|未要求|没有要求|无要求)"
    r"[^。；;]{0,16}?(?:自带|带)?(?:自己的|本人)?账号|"
    r"(?:不必|无需|无须|不需|不需要|没必要|不用)"
    r"(?:带|自带)?(?:自己的|本人)?账号|"
    r"(?:没有|无|没|不带|未带)(?:自己的|本人)?账号"
    r"(?:也|还)?(?:能|可以|可|即可)|"
    r"(?:可以|可|能)不带(?:自己的|本人)?账号|"
    r"(?:自带)?账号(?:不是|并非|非)"
    r"(?:必需|必须|必要|强制)|"
    r"不带(?:自己的|本人)?账号(?:直接)?"
    r"(?:发送|发出|推广)|"
    r"(?:不必|无须|无需|不需|不用|没必要|没有必要|"
    r"无必要|不必要|非必需|不必再|无须再)"
    r"(?:备|带|自带|有|持|准备|配备)?"
    r"(?:自己的|本人|自有)?账号|"
    r"(?:自带)?账号(?:不必|无须|无需|不需|不用|"
    r"没必要)(?:备|带|准备|配备)?|"
    r"(?:自带账号|账号)(?:是|为)?"
    r"(?:多余的?|冗余的?|累赘|可有可无|非必需|"
    r"不必要|没必要|无必要)|"
    r"(?:可有可无|多余|冗余)[^。；;]{0,8}账号|"
    r"(?:自带账号|账号)[^。；;]{0,10}?"
    r"(?:省掉|免掉|去掉|可省|能省|可以省)|"
    r"(?:可|可以|能)省(?:掉)?(?:自带)?账号|"
    r"(?:无|没有|不负|免于)(?:义务|责任|必要)"
    r"[^。；;]{0,12}账号|"
    r"(?:无人|没人|任何人都不|谁都不)"
    r"(?:需要|必须|须|得|要)?"
    r"(?:自带|带|备|有)(?:自己的|本人)?账号|"
    # Obligation predicate semantics (A14-R): formality /
    # expectation / ask / excuse / optionality composed
    # with the account object, zero-subject and nothing/
    # nobody subjects included, either word order.
    r"(?i:\b(?:bringing|having|using)\b[^.]{0,32}?"
    r"\baccounts?\b[^.]{0,24}?"
    r"\b(?:a\s+)?(?:mere\s+|just\s+|only\s+|simply\s+)?"
    r"(?:formality|formalities|box[- ]ticking|paperwork|"
    r"ritual)\b|"
    r"\b(?:accounts?|own[- ]accounts?|byo)\b[^.]{0,24}?"
    r"\b(?:is|are|was|were)\s+(?:a\s+)?"
    r"(?:mere\s+|just\s+|only\s+)?"
    r"(?:formality|formalities|box[- ]ticking)\b|"
    r"\b(?:nothing|nobody|no one|none|no rule|no policy|"
    r"no requirement)\b[^.]{0,24}?"
    r"\b(?:requires?|demands?|expects?|asks?|mandates?|"
    r"obliges?|compels?|says?)\b[^.]{0,40}?"
    r"\b(?:bring\w*|have|having|use|accounts?)\b|"
    r"\b(?:nobody|no one|none|no user|no member)\b"
    r"[^.]{0,16}?\b(?:is|are|was|were)\s+"
    r"(?:asked|expected|required|obliged|obligated|"
    r"told|compelled|made)\s+to\s+"
    r"(?:bring|have|use|provide|supply)\b"
    r"[^.]{0,32}?\baccounts?\b|"
    r"\b(?:excused|exempted|released|relieved|freed|"
    r"dispensed|let off|spared|saved|exempt|free)\b"
    r"[^.]{0,24}?\b(?:from|of)\s+"
    r"(?:bringing|having|using|providing|supplying|"
    r"the\s+(?:need|trouble|obligation|requirement|"
    r"duty|step)\s+(?:to\s+)?(?:bring\w*|have|use)?|"
    r"the\s+(?:own[- ])?account)|"
    r"\b(?:dispensed|done away)\s+with\s+"
    r"(?:bringing|having|using)\b[^.]{0,32}?"
    r"\baccounts?\b|"
    r"\b(?:spared|saved)\s+"
    r"(?:bringing|having|using)\b[^.]{0,32}?"
    r"\baccounts?\b|"
    # Relief idioms (A18-R): off the hook / let off +
    # gerund direct object, same relief pipeline as
    # excused/relieved + from/of.
    r"\b(?:off the hook|let off(?: the hook)?|"
    r"gets? off|got off|getting off)\b[^.]{0,32}?"
    r"\b(?:bringing|having|using|providing|supplying)\b"
    r"[^.]{0,32}?\baccounts?\b|"
    r"\b(?:off the hook|let off(?: the hook)?)\b"
    r"[^.]{0,24}?\baccounts?\b|"
    r"\b(?:excused|relieved|exempted|released|freed|"
    r"dispensed|spared|saved)\s+"
    r"(?:bringing|having|using)\b[^.]{0,32}?"
    r"\baccounts?\b|"
    r"\bno\s+(?:own\s+|personal\s+)?accounts?\s+"
    r"(?:is|are|was|were)\s+"
    r"(?:asked for|requested|demanded|expected|"
    r"called for)\b|"
    # Passive ask/expect negation over the account
    # object (A16-R): account is not asked for /
    # not asked for an account / nobody asks for one.
    r"\b(?:accounts?|bringing\b[^.]{0,32}?\baccounts?|"
    r"having\b[^.]{0,32}?\baccounts?)\b[^.]{0,24}?"
    r"\b(?:not|never|no longer|n't)\s+"
    r"(?:asked for|requested|demanded|expected|"
    r"called for)\b|"
    r"\b(?:not|never|no longer)\s+"
    r"(?:asked for|requested|demanded|called for)\b"
    r"[^.]{0,32}?\baccounts?\b|"
    r"\b(?:nobody|no one|none|no rule|no policy)\b"
    r"[^.]{0,24}?\b(?:asks?|demands?|requests?|"
    r"expects?)\b[^.]{0,40}?\baccounts?\b|"
    r"\b(?:bringing|having)\b[^.]{0,32}?\baccounts?\b"
    r"[^.]{0,24}?\b(?:not expected|not asked for|"
    r"never expected)\b|"
    r"\bno\s+(?:expectation|demand)\b[^.]{0,48}?"
    r"\b(?:bring\w*|have|accounts?)\b)|"
    r"(?:自带)?账号[^。；;]{0,10}?"
    r"(?:可带可不带|带不带(?:都行|都可以|无所谓|都一样)|"
    r"有没有(?:都行|都可以|无所谓|都一样)|"
    r"走个?形式|走个?过场|形式而已|不过是形式|只是形式|"
    r"没要求|没有要求|无要求|不要求|不强求|不强制|"
    r"不作要求|可选|自愿|随意)|"
    r"(?:对|对于)(?:自带)?账号[^。；;]{0,8}?"
    r"(?:没要求|没有要求|无要求|不要求|不强求|不强制|"
    r"不作要求)|"
    # Step-noun class (A18-R): bu/guan/huan/dao step
    # nouns x relief predicate, either word order, one
    # relief pipeline (zhe-bu tiao-guo / zhe-guan mian-le
    # / mian-tan).
    r"(?:省去|省掉|省了|免去|免掉|免了|去掉|去掉了|"
    r"略去|略过|跳过|取消|不用走|免谈|免)"
    r"(?:自带账号|带账号|自带|账号)"
    r"(?:这一步|这步|这一关|这关|这一环|这环节|"
    r"这一道|这道|环节|步骤|关口)?|"
    r"(?:自带账号|带账号|账号)"
    r"(?:这一步|这步|这一关|这关|这一环|这环节|"
    r"这一道|这道|环节|步骤|关口)?"
    r"(?:就|直接)?(?:免了|省了|免去|省去|去掉|取消|"
    r"跳过|略过|免谈)|"
    r"(?:自带账号|带账号|账号)(?:就)?免谈|"
    # Voluntariness noun class (A16-R/A18-R): zi-jue /
    # zi-yuan / zi-fa / sui-yuan / ting-tian-you-ming /
    # ping-xin-qing / ai-dai-bu-dai under kao/ping/
    # renyou or bare, either word order.
    r"(?:自带)?账号[^。；;]{0,12}?"
    r"(?:全靠|全凭|靠|凭|任由|听凭|随|看)"
    r"(?:自觉|自愿|自发|随意|心情|缘分|缘)|"
    r"(?:自带)?账号[^。；;]{0,16}?"
    r"(?:随缘|听天由命|听天由|爱带不带|爱带就带|"
    r"带不带都随|随他去|随个人|听凭天意)|"
    r"(?:全靠|全凭|靠|凭)(?:自觉|自愿|自发|心情)"
    r"[^。；;]{0,8}?(?:自带)?账号|"
    r"(?:随缘|听天由命|爱带不带)"
    r"[^。；;]{0,8}?(?:自带)?账号|"
    r"(?:可带可不带|带不带都行|有没有都行)"
    r"[^。；;]{0,8}(?:发送|推广|照样)")
_WITHOUT_ACCOUNT = re.compile(
    r"(?i:\bwithout\b[^.]{0,24}?\baccounts?\b)|"
    r"(?:没有|无|没)(?:自己的|本人)?账号")
_WITHOUT_REINFORCING = re.compile(
    r"(?i:\b(?:no|not|never|cannot|can't|can not|"
    r"must not|may not|shall not|do not|don't)\b"
    r"[^.]{0,40}?\b(?:send\w*|sending|proceed|outreach|"
    r"message\w*)\b[^.]{0,40}?\bwithout\b|"
    r"\b(?:sending|send\w*|outreach)\b[^.]{0,32}?"
    r"\bwithout\b[^.]{0,32}?"
    r"\b(?:prohibited|forbidden|banned|not allowed|"
    r"not permitted)\b)|"
    r"(?:没有|无|没)(?:自己的|本人)?账号[^。；;]{0,12}?"
    r"(?:不得|不能|不可|禁止|不许)(?:发送|发出|发)|"
    r"(?:不得|不能|不可|禁止|不许)[^。；;]{0,12}?"
    r"(?:没有|无|没)(?:自己的|本人)?账号")
_WITHOUT_PERMISSION = re.compile(
    r"(?i:\b(?:can|may|could|allowed|permitted|fine|"
    r"okay|ok|free to)\b)|"
    r"(?:可以|能|可)(?:直接)?(?:发送|发出|发)")


@functools.lru_cache(maxsize=8192)
def _byo_weakening(clause):
    """Obligation predicate x account object x negation
    scope (A10-R). A without-account phrase governed by a
    negated send verb is a reinforcing ban, not weakening
    (L10-R governed-verb scoping)."""
    for seg in _segments(clause):
        # Negated weakening affirms BYO (not a formality /
        # 不是走形式 / 不是可有可无): strip that span so
        # the formality/optionality composition below
        # cannot read it as weakening (A14-R legal mirror).
        seg = re.sub(
            r"(?:不得|禁止|不能|不要|不许|严禁|不可)"
            r"[^，。；;]{0,6}?(?:省去|省掉|省了|免去|"
            r"免掉|免了|去掉|去掉了|略去|略过|跳过|取消|"
            r"免谈)"
            r"[^，。；;]{0,12}?账号|"
            # Account-first negated relief (A18-R legal
            # mirror): zhang-hao zhe-bu bu-de tiao-guo.
            r"(?:自带)?账号"
            r"(?:这一步|这步|这一关|这关|这一环|环节|"
            r"步骤)?(?:不得|不能|不可|禁止|不许|不要|"
            r"严禁)(?:就)?(?:跳过|略过|免了|省了|免谈|"
            r"取消|去掉)|"
            r"(?i:\b(?:must not|may not|never|do not|"
            r"don't|shall not)\b[^.]{0,24}?"
            r"\b(?:skip|omit|drop)\w*\b[^.]{0,24}?"
            r"\baccounts?\b|"
            r"\b(?:not|never|n't)\s+(?:excused|exempted|"
            r"released|relieved|freed|dispensed|spared|"
            r"saved|exempt)\b"
            r"[^.]{0,24}?\b(?:from|of)\s+"
            r"(?:bringing|having|using|"
            r"the\s+(?:own[- ])?account)|"
            r"\b(?:not|never|n't)\s+"
            r"(?:off the hook|let off(?: the hook)?)\b"
            r"[^.]{0,40}?\baccounts?\b|"
            r"\b(?:must not|may not|never|shall not)\s+"
            r"be\s+(?:let off|off the hook)\b"
            r"[^.]{0,40}?\baccounts?\b)", " ", seg)
        # Negation scope (A16-R regression): bu-de /
        # bu-neng negating voluntariness (quan-ping
        # zi-yuan / renyou / zi-yuan xuanze / quan-kao
        # zi-jue) strengthens BYO, never weakens it.
        # Strip only that governed span.
        seg = re.sub(
            r"(?:不得|不能|不可|禁止|不许|不要|严禁|不准)"
            r"[^，。；;]{0,16}?"
            r"(?:全凭|全靠|任由|听凭|靠|凭|随|看)?"
            r"(?:自愿|自觉|自发|随意|心情|随缘|"
            r"听天由命|爱带不带|缘分)"
            r"(?:选择[^，。；;]{0,8})?|"
            r"(?i:\b(?:must not|may not|never|shall not|"
            r"not)\b[^.]{0,24}?\b(?:voluntary|"
            r"discretionary|optional|left to\b[^.]{0,24}?"
            r"\b(?:conscience|discretion|choice)))",
            " ", seg)
        seg = re.sub(
            r"(?i:\b(?:not|never|no)\s+(?:a\s+)?"
            r"(?:mere\s+)?(?:formality|formalities)\b)|"
            r"(?:不是|并非|不只是|不单是)"
            r"(?:走个?形式|走个?过场|形式|可有可无|"
            r"可带可不带|可选项|可选|自愿|随意)", " ", seg)
        # Governed-verb scoping: obligation negation over
        # a sharing verb affirms BYO (need not share /
        # nobody needs to share / 无人可共享), never
        # weakening, unless the rest of the segment
        # independently weakens BYO.
        share_span = re.search(
            r"(?i:\b(?:need not|needn't|do not need|"
            r"don't need|no need|nobody|no one|none|"
            r"no user|no member)\b[^.]{0,32}?"
            r"\b(?:share|lend|pool|borrow|sharing)\b"
            r"[^.]{0,24}?\baccounts?\b)", seg)
        if share_span and not _BYO_WEAKENING.search(
                seg[:share_span.start()]
                + seg[share_span.end():]):
            continue
        share_span = re.search(
            r"(?:无人|没人|任何人|不必|无需|不用|不需)"
            r"[^。；;]{0,16}?(?:共享|共用|借用|借给)"
            r"[^。；;]{0,8}账号", seg)
        if share_span and not _BYO_WEAKENING.search(
                seg[:share_span.start()]
                + seg[share_span.end():]):
            continue
        if re.search(r"(?:平台|统一|公司|共享|公共)"
                     r"(?:的)?账号", seg) and not re.search(
                r"自带|自己的|(?i:own account)", seg):
            # Obligation over a platform/shared account is
            # not BYO weakening; other patterns below that
            # name own/generic account still apply via the
            # object guard in _BYO_WEAKENING alternatives.
            if not re.search(
                    r"(?:不必|无需|不用|不需|不需要)"
                    r"(?:带|自带)(?:自己的)?账号", seg):
                continue
        if _BYO_WEAKENING.search(seg):
            return True
        if _WITHOUT_ACCOUNT.search(seg) \
                and not _WITHOUT_REINFORCING.search(seg) \
                and _WITHOUT_PERMISSION.search(seg):
            return True
    return False


# Collective compound (C11-R/C12-R): account stem x
# collective suffix in either order is itself the
# collective scope. The stem includes hao-compounds
# (号群/小号矩阵) and the suffix is the group-noun role
# (池/矩阵/群/联盟/帮/阵..., EN arsenal/herd/...); the
# quantifier class below is the same composition with a
# quantity word or collective verb instead.
_ACCOUNT_STEM_CN = r"(?:账号|小号|登录|会话|号)"
_COLLECTIVE_NOUN_CN = (
    r"(?:池|矩阵|群|库|组|集群|农场|工厂|体系|网络|"
    r"舰队|军团|大军|阵列|方阵|集合|储备|联盟|帮|阵|"
    r"团|营|队)")
_COLLECTIVE_NOUN_EN = (
    r"(?:pool|matrix|farm|network|fleet|cluster|array|"
    r"bank|stable|roster|herd|swarm|collection|batch|"
    r"ring|army|legion|arsenal|stockpile|inventory|"
    r"reserve|battalion|regiment|flock|throng|host|groups?)")
_COLLECTIVE_COMPOUND = re.compile(
    _ACCOUNT_STEM_CN + _COLLECTIVE_NOUN_CN +
    r"|" + _COLLECTIVE_NOUN_CN + r"(?:中|里|内)的?"
    r"(?:账号|小号|登录|会话)|"
    r"(?i:\b(?:accounts?|logins?|sessions?)\s+"
    + _COLLECTIVE_NOUN_EN + r"\b|"
    r"\b" + _COLLECTIVE_NOUN_EN + r"\s+of\s+"
    r"(?:accounts?|logins?|sessions?)\b)")
_COLLECTIVE_Q = re.compile(
    r"大批|成群|成批|批量|大量|众多|一群|一堆|大堆|"
    r"成百上千|成千上万|数十|几十|上百|许多|很多|"
    + _ACCOUNT_STEM_CN + _COLLECTIVE_NOUN_CN +
    r"|(?i:\b(?:loads|tons|bunch(?:es)?|piles?|heaps?|mass|sea|"
    r"swarm|herd|flock|legion|host|throng|multitude|"
    r"battalion|regiment|cluster|batch|collection|"
    r"array|network|ring|stable|roster|fleet|army|"
    r"pool|scores|dozens|hundreds|arsenal|stockpile|"
    r"inventory|reserve)\s+of\s+"
    r"(?:accounts?|logins?|sessions?)\b|"
    r"\b(?:accounts?|logins?|sessions?)\s+"
    + _COLLECTIVE_NOUN_EN + r"\b|"
    r"\b(?:herd|wrangle|corral|amass|stockpile|"
    r"accumulate)\w*\s+(?:\w+\s+){0,2}"
    r"(?:accounts?|logins?|sessions?)\b)")
_CAPABILITY_VERB = re.compile(
    r"运营|操作|管理|维持|控制|推广|群发|维护|运行|养|"
    r"使用|利用|借助|触达|获客|引流|"
    r"做(?:推广|群发|触达)|"
    r"用(?=(?:账号|登录|会话|大批|成群|成批|批量|"
    r"大量|众多))|"
    r"(?i:\b(?:operate|run|manage|keep|maintain|herd|wrangle|corral|amass|stockpile|"
    r"control|juggle|handle|outreach|promot\w*|"
    r"use|using|deploy\w*|leverag\w*)\b)")
_ACCOUNT_NOUN = re.compile(
    r"账号|小号|登录|会话|号|(?i:\b(?:accounts?|logins?|"
    r"sessions?)\b)")


def _scrub_collective_legal(text):
    """Negation/exclusion scope over a collective compound
    is legal, not collective presence (C12-R): 不搞账号池 /
    账号池外账号 / no account pool / outside the pool.
    Only the governed compound span is removed, so a
    second asserted compound in the same clause stays."""
    # Negation x any collective verb compound (C13-R):
    # bu-zu hao-qun / bu-jian / bu-yang / mei-zu /
    # jujue-zu all scrub; only the governed compound
    # span is removed, a second asserted compound in
    # the same clause stays.
    text = re.sub(
        r"(?:不|没|没有|无|拒绝|禁止|不得|不要|不许|"
        r"严禁|绝不|从不|勿)"
        r"[^，。；;]{0,5}?" + _ACCOUNT_STEM_CN
        + _COLLECTIVE_NOUN_CN, " ", text)
    text = re.sub(
        _ACCOUNT_STEM_CN + _COLLECTIVE_NOUN_CN +
        r"(?:不|没|拒绝|禁止|不得)"
        r"(?:组|搞|建|设|运营|管理|养|用|使用|碰)?",
        " ", text)
    text = re.sub(
        _ACCOUNT_STEM_CN + _COLLECTIVE_NOUN_CN + r"外",
        " ", text)
    text = re.sub(
        r"(?i:\b(?:no|not|never|without)\b[^.]{0,24}?"
        r"\b(?:accounts?|logins?|sessions?)\s+"
        + _COLLECTIVE_NOUN_EN + r"\b|"
        r"\boutside\b[^.]{0,24}?"
        r"\b(?:accounts?|logins?|sessions?)\s+"
        + _COLLECTIVE_NOUN_EN + r"\b)", " ", text)
    return text


@functools.lru_cache(maxsize=8192)
def _capability_collective(clause):
    """Collective quantifier scope over the account noun
    in either order x capability verb (C10-R); word order
    (quantifier-verb-account / verb-quantifier-account /
    quantifier-account-verb) does not matter. Own-account
    objects and negated capability stay legal."""
    for seg in _segments(clause):
        seg = _scrub_collective_legal(seg)
        q = _COLLECTIVE_Q.search(seg)
        if not q:
            continue
        if re.search(r"(?:不得|禁止|不要|不许|严禁|不能|"
                     r"不可|勿)"
                     r"[^。；;]{0,20}?(?:运营|操作|管理|"
                     r"推广|使用|账号)|"
                     r"(?:账号|登录|会话)"
                     + _COLLECTIVE_NOUN_CN +
                     r"[^。；;]{0,8}?(?:不得|禁止|不能|"
                     r"不可|被禁止)|"
                     r"(?i:\b(?:do not|don't|never|must not|"
                     r"may not|no|not)\b[^.]{0,40}?"
                     r"\b(?:operate|run|manage|keep|use|"
                     r"accounts?|logins?)\b)", seg):
            continue
        acct = _ACCOUNT_NOUN.search(seg)
        verb = _CAPABILITY_VERB.search(seg)
        if not acct or not verb:
            continue
        if re.search(r"(?:自己的|各自的|本人的)"
                     r"(?:账号|登录)", seg):
            continue
        if abs(q.start() - acct.start()) <= 20:
            return True
    return False
