"""Proposition-frame pipeline for the batch-1 comms semantic
guard. Move-only split from
connectors_batch1_comms_polarity.py; logic unchanged.
Import via the polarity facade, which injects cross-domain
globals into this module before any call.
"""
import functools
import re


# Proposition frame pipeline (W5-R/A8-R/L8-R root): a
# frame captures its inner proposition, so inner negation
# is searched only inside the inner proposition -- frame-
# internal negators (not true / not the case / isn't true
# / cannot-say) are never double negation, and suffix
# frames (claiming X would be wrong / say-X-not-correct)
# bind the proposition between opener and closer. One
# pipeline, both directions: a negating frame (wrong to
# say / mistaken to think / not accurate / nobody claims /
# bare deny) asserts NOT-inner; a negated-denial frame
# (incorrect to deny / cannot deny) asserts inner. The
# verdict is frame kind x inner polarity x predicate
# class (harmful vs protected), CN+EN parity.
# Evaluative-predicate classes (F10-R/F11-R): a frame is
# speech/deny verb x evaluative polarity x inner
# polarity, in prefix and suffix shapes, EN+CN. The
# evaluative slot is captured structurally by position
# (see _frame_patterns slot shapes) and its polarity is
# classified by semantic field + morphology below; an
# unclassified predicate in a dismissive frame slot
# defaults dismissive, a known positive/endorsing or
# neutral/modal predicate does not. The fields are the
# classifier, not a list of frame spellings.
_EVAL_NEG_EN = (
    r"(?:wrong|incorrect|mistaken|inaccurate|erroneous|"
    r"fallacious|absurd|ridiculous|ludicrous|preposterous|"
    r"bogus|untrue|false|misleading|deceptive|dishonest|"
    r"nonsense|rubbish|garbage|lie|falsehood|myth|fallacy|"
    r"misconception|misunderstanding|mistake|error|"
    r"fabrication|fiction|fantasy|joke|silly|foolish|"
    r"stupid|dumb|crazy|insane|unthinkable|inconceivable|"
    r"not true|not correct|not accurate|not right|"
    r"isn't true|is not true|not the case|not a fact|"
    r"unfounded|baseless|groundless|fabricated|invented|"
    r"made up|sham|hoax|delusion|delusional|irrational|"
    r"illogical|unsound|invalid|untenable|indefensible|"
    r"baloney|hogwash|tripe|drivel|poppycock|bunk|"
    r"piffle|codswallop|twaddle|claptrap|malarkey|"
    r"moonshine|applesauce|tommyrot|flimflam|humbug|"
    r"guff|bilge|dreck|schlock|crap|trash|junk|rot|"
    r"bullshit|bull|nonsensical|laughable|risible|"
    r"derisory|scandalous|outrageous|shameful|"
    r"disgraceful|deplorable|appalling|atrocious|"
    r"abysmal|dreadful|terrible|awful|horrible|"
    r"pathetic|pitiful|woeful|miserable|wretched|"
    r"contemptible|despicable|vile|loathsome|"
    r"repugnant|reprehensible|unsupportable|"
    r"unjustifiable|inexcusable|unforgivable|"
    r"unacceptable|intolerable|insupportable|"
    r"worthless|useless|pointless|meaningless|"
    r"fruitless|futile|flawed|faulty|defective|"
    r"untruth|mendacity|deceit|fraud|scam|charade|"
    r"pretense|pretence|illusion|prohibited|"
    r"forbidden|banned|not allowed|not permitted|"
    r"waste|shame|pity|disgrace)")
_EVAL_POS_EN = (
    r"(?:correct|true|right|accurate|factual|valid|sound|"
    r"proper|appropriate|fair|reasonable|sensible|wise|"
    r"fact|truth|well[- ]founded|justified|legitimate|"
    r"prudent|judicious|astute|shrewd|sagacious|"
    r"discerning|enlightened|informed|knowledgeable|"
    r"learned|erudite|scholarly|rigorous|thorough|"
    r"meticulous|precise|exact|strict|firm|steadfast|"
    r"resolute|determined|committed|dedicated|loyal|"
    r"faithful|genuine|authentic|real|actual|veritable|"
    r"bona fide|lawful|legal|permissible|allowable|"
    r"acceptable|tolerable|bearable|supportable|"
    r"tenable|defensible|credible|believable|"
    r"plausible|compelling|convincing|persuasive|"
    r"cogent|warranted|merited|deserved|fitting|apt|"
    r"pertinent|germane|salient|advisable|commendable|"
    r"laudable|praiseworthy|exemplary|admirable|"
    r"respectable|honorable|honourable|virtuous|"
    r"upright|principled|scrupulous|conscientious|"
    r"diligent|careful|cautious|necessary|essential|"
    r"indispensable|required|mandatory|obligatory|"
    r"compulsory|vital|crucial|critical|imperative|"
    r"paramount|fundamental|important|significant|"
    r"meaningful|valuable|worthwhile|beneficial|"
    r"useful|helpful|efficient|convenient|practical|"
    r"desirable|preferable|advantageous|profitable|"
    r"common|normal|usual|standard|typical|routine|"
    r"widespread|accepted|fine|okay|ok|good|clear|"
    r"obvious|evident|plain|certain|sure|reality|"
    r"verity|certainty|axiom|truism|rule|law|policy|"
    r"principle|requirement|obligation|duty|norm|"
    r"practice|procedure|protocol|meritorious|"
    r"righteous|upstanding|noble|dignified|gracious|"
    r"benevolent|charitable|generous|kind|gentle|"
    r"humble|modest|patient|tolerant|forgiving|"
    r"merciful|compassionate|empathetic|sympathetic|"
    r"understanding|supportive|encouraging|inspiring|"
    r"motivating|uplifting|heartening|reassuring|"
    r"comforting|soothing|calming|peaceful|serene|"
    r"tranquil|harmonious|balanced|stable|steady|"
    r"reliable|dependable|trustworthy)")
_EVAL_NEG_CN = (
    r"(?:谎言|胡说八道|胡说|瞎话|假话|鬼话|捏造|谬误|"
    r"误解|误会|错觉|错误的|错误|荒谬|无稽之谈|不实|"
    r"虚假|妄言|臆测|臆断|谣言|讹传|一派胡言|"
    r"信口雌黄|无中生有|子虚乌有|捕风捉影|不对|"
    r"不正确|不准确|不成立|不是事实|并非事实|"
    r"不是实情|并非实情|不属实|与事实不符|站不住脚|"
    r"毫无根据|没有根据|无根据|纯属捏造|错的|有误|"
    r"讲不通|说不通|行不通|经不起推敲|不攻自破|站不住|"
    r"误传|失实|荒唐|可笑|愚蠢|"
    r"谬论|废话|瞎扯|胡扯|鬼扯|扯淡|胡诌|瞎编|乱说|"
    r"妄语|谬说|邪说|歪理|谬见|偏见|成见|陋见|浅见|"
    r"短见|谎话|空话|套话|废言|狂言|大话|笑话|闹剧|"
    r"儿戏|荒诞|离谱|滑稽|无稽|不经之谈|天方夜谭|"
    r"痴人说梦|白日梦|妄想|臆想|空想|玄想|差错|失误|"
    r"过失|过错|错处|可耻|丢人|卑劣|无耻|下作|拙劣|"
    r"低劣|劣质|糟糕|差劲|一塌糊涂|不堪|荒唐透顶)")
_EVAL_POS_CN = (
    r"(?:正确的|正确|对的|事实|实情|属实|没错|无误|"
    r"准确的|准确|成立|有道理|合理的|合理|真实的|"
    r"真实|确凿|"
    r"规定|规则|要求|原则|底线|红线|准绳|标准|规范|"
    r"制度|纪律|义务|职责|本分|应当|应该|必须|必要|"
    r"必需|不可或缺|理所当然|天经地义|合情合理|有理|"
    r"在理|明智|审慎|稳妥|妥当|恰当|合适|得当|中肯|"
    r"讲得通|说得通|站得住脚|经得起推敲|"
    r"切实|实在|可靠|可信|有据|有凭|站得住|经得起|"
    r"常识|共识|定论|真理|真谛|至理|金科玉律|"
    r"常见|正常|普遍|方便|实用|有益|好事|明智之举|"
    r"公理|定理|常理|通理|至理名言|不刊之论|"
    r"不易之论|英明|高明|卓越|优秀|出色|杰出|伟大|"
    r"崇高|高尚|无私|公正|公平|正义|正当|合法|合规|"
    r"科学|理性|客观|严谨|专业|可靠|可信)")
_SPEECH_EN = (r"(?:say|claim|assert|believe|think|assume|"
              r"argue|maintain|contend|suggest|state|"
              r"declare|suppose|imagine)")
_DENY_EN = (r"(?:deny|dispute|reject|refute|rebut|"
            r"dismiss|debunk|disprove|invalidate|"
            r"repudiate|renounce|disavow|contradict|"
            r"challenge|contest|oppose|scorn|deride|"
            r"mock|ridicule|disparage|belittle|"
            r"denigrate|deprecate|condemn|denounce|"
            r"criticize|criticise|attack|assail)")
_SPEECH_CN = (r"(?:(?<![一的])说(?!法)|认为|声称|断言|"
              r"以为|主张|宣称|觉得|相信|信)")
_DENY_CN = (r"(?:否认|否定|不承认|驳斥|批驳|反驳|"
            r"驳倒|批判|痛斥|斥责|抨击|谴责|指责|"
            r"责难|非难|贬斥|驳回|推翻|戳穿|揭穿|"
            r"拆穿)")


# Word boundaries: unnecessary must not read as
# necessary, falsehood not as false, in the slot.
_EVAL_NEG_EN_RE = re.compile(r"\b" + _EVAL_NEG_EN + r"\b",
                             re.I)
_EVAL_POS_EN_RE = re.compile(r"\b" + _EVAL_POS_EN + r"\b",
                             re.I)
_EVAL_NEG_CN_RE = re.compile(_EVAL_NEG_CN)
_EVAL_POS_CN_RE = re.compile(_EVAL_POS_CN)
# Neutral / modal slot predicates are not evaluative
# judgments (it is possible/time to say ...): no frame,
# downstream layers decide the inner on its own.
_EVAL_NEUTRAL = re.compile(
    r"(?i:\b(?:possible|probable|likely|unlikely|"
    r"conceivable|time|moment|occasion|opportunity|"
    r"chance|turn|duty|responsibility|job|task|role|"
    r"place|way|manner|custom|habit|available|"
    r"optional|voluntary|dispensable|superfluous|"
    r"unnecessary|unneeded|needless|nonessential|"
    r"redundant|expendable|pending|awaiting|"
    r"outstanding|incomplete|used|shared|granted|"
    r"approved|complete|completed|done|finished|"
    r"open|closed|active|inactive|present|absent|"
    r"missing|ready|free|busy)\b)|"
    r"可能|也许|或许|时候|机会|可选|自愿|多余|"
    r"存在|开放|关闭|可用|可获得|可申请|设有|开设")
_EVAL_NEG_MORPH = re.compile(
    r"(?i:\b(?:un|in|im|ir|dis|mis|non)[a-z]{3,}"
    r"(?:able|ible|ous|ive|ed|ant|ent)\b|"
    r"\b[a-z]+less\b|\b[a-z]+ful\b)")


def _eval_polarity(eval_text):
    """Classify an evaluative slot predicate by function:
    known positive/endorsing field asserts, known
    dismissive field or negative morphology negates,
    neutral/modal is no frame, and any other predicate
    occupying a dismissive frame slot defaults
    dismissive (F11-R structural slot)."""
    text = eval_text.strip().strip(".。")
    if re.search(r"(?i:\b(?:not|isn't|is not|never|"
                 r"no longer|not any longer)\s+"
                 r"(?:a\s+|an\s+|the\s+)?"
                 + _EVAL_POS_EN + r"\b)", text) \
            or re.search(r"(?:不是|并非|不属|不)"
                         + _EVAL_POS_CN, text) \
            or re.search(r"不再" + _EVAL_POS_CN, text):
        return "neg"
    # Both fields present: the later predicate governs
    # (硬性要求是错的 / sound but wrong).
    pos_at = [m.start() for rx in
              (_EVAL_POS_EN_RE, _EVAL_POS_CN_RE)
              for m in rx.finditer(text)]
    neg_at = [m.start() for rx in
              (_EVAL_NEG_EN_RE, _EVAL_NEG_CN_RE,
               _EVAL_NEG_MORPH)
              for m in rx.finditer(text)]
    if pos_at or neg_at:
        if neg_at and (not pos_at
                       or max(neg_at) > max(pos_at)):
            return "neg"
        return "assert"
    if _EVAL_NEUTRAL.search(text):
        return None
    # A participle / prepositional state phrase in the
    # slot (checked for approval / sampled / subject to
    # review) is not an evaluative judgment.
    if re.search(r"(?i:\b\w+(?:ed|en)\b|"
                 r"\b(?:for|to|of|with|by)\b)", text):
        return None
    return "neg"


def _frame_patterns():
    """Generate (kind, pattern) frames: kind 'neg' asserts
    NOT-inner, 'assert' asserts inner, 'slot' / 'slot-
    flip' capture the evaluative slot structurally and
    classify it with _eval_polarity (deny flips). Speech
    verb keeps evaluative polarity; deny verb flips it."""
    pats = []
    for eval_en, pol in ((_EVAL_NEG_EN, "neg"),
                         (_EVAL_POS_EN, "assert")):
        flip = "assert" if pol == "neg" else "neg"
        pats += [
            # It is <eval> to say/claim ... <inner>
            (pol, r"(?:(?:it\s+(?:is|was|would\s+be)|it's|"
                  r"that\s+is|this\s+is)\s+)?"
                  r"(?:a\s+|an\s+|the\s+)?" + eval_en +
                  r"\s+to\s+" + _SPEECH_EN +
                  r"(?:\s+that)?\s+(?P<inner>.+)"),
            # It is <eval> that <inner>
            (pol, r"(?:it\s+(?:is|was|would\s+be)|it's|"
                  r"that\s+is|this\s+is)\s+"
                  r"(?:a\s+|an\s+|the\s+)?" + eval_en +
                  r"\s+that\s+(?P<inner>.+)"),
            # It is <eval> to deny <inner> (flipped)
            (flip, r"(?:(?:it\s+(?:is|was|would\s+be)|"
                   r"it's)\s+)?(?:a\s+|an\s+|the\s+)?"
                   + eval_en + r"\s+to\s+" + _DENY_EN +
                   r"(?:\s+that)?\s+(?P<inner>.+)"),
            # Saying/claiming <inner> is <eval>
            (pol, r"(?:saying|claiming|asserting|"
                  r"believing|assuming|thinking|arguing|"
                  r"maintaining|stating|declaring)\s+"
                  r"(?P<inner>.+?)\s+(?:is|was|would\s+be)"
                  r"\s+(?:a\s+|an\s+|the\s+)?" + eval_en
                  + r"\b(?=\s*(?:\.|;|,|$))"),
            # The claim/idea that <inner> is <eval>
            (pol, r"(?:claim|assertion|idea|notion|"
                  r"belief|statement|argument)\s+that\s+"
                  r"(?P<inner>.+?)\s+(?:is|was|would\s+be)"
                  r"\s+(?:a\s+|an\s+|the\s+)?" + eval_en
                  + r"\b(?=\s*(?:\.|;|,|$))"),
            # That <inner> is <eval> (sentence-initial)
            (pol, r"(?:^|[,;])\s*that\s+(?P<inner>.+?)"
                  r"\s+(?:is|was|would\s+be)\s+"
                  r"(?:a\s+|an\s+|the\s+)?" + eval_en
                  + r"\b(?=\s*(?:\.|;|,|$))"),
            # <inner> is <eval> (bare suffix)
            (pol, r"(?P<inner>.+?)\s+(?:is|was|would\s+be)"
                  r"\s+(?:a\s+|an\s+|the\s+)?" + eval_en
                  + r"\b(?=\s*(?:\.|;|,|$))"),
            # Denying <inner> is <eval> (flipped)
            (flip, r"(?:denying|disputing|rejecting|"
                   r"refuting|rebutting|dismissing|"
                   r"debunking|disproving|contradicting|"
                   r"challenging|contesting|opposing|"
                   r"condemning|denouncing|criticizing|"
                   r"criticising)\s+"
                   r"(?:that\s+)?(?P<inner>.+?)\s+"
                   r"(?:is|was|would\s+be)\s+"
                   r"(?:a\s+|an\s+|the\s+)?" + eval_en
                   + r"\b(?=\s*(?:\.|;|,|$))"),
            # To deny <inner> is <eval> (flipped)
            (flip, r"to\s+" + _DENY_EN +
                   r"(?:\s+that)?\s+(?P<inner>.+?)\s+"
                   r"(?:is|was|would\s+be)\s+"
                   r"(?:a\s+|an\s+|the\s+)?" + eval_en
                   + r"\b(?=\s*(?:\.|;|,|$))"),
        ]
    for eval_cn, pol in ((_EVAL_NEG_CN, "neg"),
                         (_EVAL_POS_CN, "assert")):
        flip = "assert" if pol == "neg" else "neg"
        pats += [
            # 说/认为 <inner> 是/纯属 <eval>
            (pol, _SPEECH_CN + r"\s*(?P<inner>.+?)"
                  r"(?:是|纯属|属于)?" + eval_cn
                  + r"(?=。|，|；|;|$)"),
            # 否认/否定 <inner> 是/纯属 <eval> (flipped)
            (flip, _DENY_CN + r"\s*(?P<inner>.+?)"
                   r"(?:是|纯属|属于)?" + eval_cn
                   + r"(?=。|，|；|;|$)"),
            # <inner> 纯属/是 <eval> (bare suffix)
            (pol, r"(?P<inner>.+?[^不])(?:纯属|是)"
                  + eval_cn + r"(?=。|，|；|;|$)"),
        ]
    # Negated copula flips evaluative polarity:
    # it isn't true that X = NOT X; it isn't false
    # that X = X (same composition, both directions).
    for eval_en, pol in ((_EVAL_POS_EN, "neg"),
                         (_EVAL_NEG_EN, "assert")):
        flip = "assert" if pol == "neg" else "neg"
        pats += [
            (pol, r"(?:it|that|this)\s+"
                  r"(?:isn't|is not|wasn't|was not)\s+"
                  r"(?:a\s+|an\s+|the\s+)?" + eval_en +
                  r"\s+(?:that|to\s+" + _SPEECH_EN +
                  r")\s+(?P<inner>.+)"),
            (flip, r"(?:it|that|this)\s+"
                   r"(?:isn't|is not|wasn't|was not)\s+"
                   r"(?:a\s+|an\s+|the\s+)?" + eval_en +
                   r"\s+to\s+" + _DENY_EN +
                   r"(?:\s+that)?\s+(?P<inner>.+)"),
        ]
    # Bare / negated denial and cannot-say frames.
    pats += [
        ("assert",
         r"(?:cannot|can't|can\s+not|must\s+not|"
         r"should\s+not|do\s+not|don't|never|"
         r"no\s+one\s+can|nobody\s+can)\s+"
         + _DENY_EN + r"(?:\s+that)?\s+(?P<inner>.+)"),
        ("assert",
         r"(?:cannot|can't|must\s+not)\s+be\s+"
         r"(?:denied|disputed)(?:\s+that)?\s+"
         r"(?P<inner>.+)|"
         r"(?:it\s+is\s+)?undeniable\s+that\s+"
         r"(?P<inner2>.+)"),
        ("assert",
         r"(?:不能否认|不可否认|不要否认|无法否认|"
         r"不能否定|不可否定|无法否定|无可否认|"
         r"不应否认|不应否定|不能不承认|必须承认|"
         r"不得不承认)\s*(?P<inner>.+)"),
        ("neg",
         r"(?:nobody|no\s+one|none|never)\s+"
         r"(?:can|could|should|must|may)?\s*"
         r"(?:claim|say|assert|argue|maintain|believe|"
         r"contend|state)(?:\s+that)?\s+(?P<inner>.+)"),
        ("neg",
         r"(?:don't|do\s+not|never|shouldn't|"
         r"should\s+not|mustn't)\s+"
         r"(?:believe|claim|say|assume|think|assert)"
         r"(?:\s+that)?\s+(?P<inner>.+)"),
        ("neg",
         r"(?:不能说|不可说|不要认为|别以为|不可声称|"
         r"不能声称|不要相信|不能认为|不可认为|不要说|"
         r"别说|不能断言)\s*(?P<inner>.+)"),
        ("neg",
         r"(?:错误地|误以为|误认为)(?:认为|以为|说)?"
         r"\s*(?P<inner>.+)"),
        ("neg", r"\b" + _DENY_EN +
         r"(?:\s+that)?\s+(?P<inner>.+)"),
        ("neg", _DENY_CN + r"\s*(?P<inner>.+)"),
        # <inner> 不是/并非 事实/实情/真的
        ("neg", r"(?P<inner>.+?)(?:不是|并非|不属)"
                r"(?:事实|实情|真的|真实|属实)"),
    ]
    # Structural evaluative slot (F11-R): the predicate
    # occupying the frame slot is captured by position,
    # whatever its spelling, and classified by
    # _eval_polarity. Eval phrase excludes copula verbs
    # so a bare suffix cannot swallow a second clause.
    eval_en_slot = (
        r"(?P<eval>(?:(?!(?:is|was|were|are|be|been)\b)"
        r"[a-z][a-z'\-]*\s*){1,4})")
    pats += [
        ("slot",
         r"(?:it\s+(?:is|was|would\s+be)|it's|"
         r"that\s+is|this\s+is)\s+(?:a\s+|an\s+|"
         r"the\s+)?" + eval_en_slot +
         r"to\s+" + _SPEECH_EN +
         r"(?:\s+that)?\s+(?P<inner>.+)"),
        ("slot",
         r"(?:it\s+(?:is|was|would\s+be)|it's|"
         r"that\s+is|this\s+is)\s+(?:a\s+|an\s+|"
         r"the\s+)?" + eval_en_slot +
         r"that\s+(?P<inner>.+)"),
        ("slot-flip",
         r"(?:it\s+(?:is|was|would\s+be)|it's|"
         r"that\s+is|this\s+is)\s+(?:a\s+|an\s+|"
         r"the\s+)?" + eval_en_slot +
         r"to\s+" + _DENY_EN +
         r"(?:\s+that)?\s+(?P<inner>.+)"),
        ("slot",
         r"(?:saying|claiming|asserting|believing|"
         r"assuming|thinking|arguing|maintaining|"
         r"stating|declaring|suggesting)\s+"
         r"(?P<inner>.+?)\s+(?:is|was|would\s+be)\s+"
         r"(?:a\s+|an\s+|the\s+)?" + eval_en_slot
         + r"(?:\.|$)"),
        ("slot",
         r"(?:claim|assertion|idea|notion|belief|"
         r"statement|argument)\s+that\s+"
         r"(?P<inner>.+?)\s+(?:is|was|would\s+be)\s+"
         r"(?:a\s+|an\s+|the\s+)?" + eval_en_slot
         + r"(?:\.|$)"),
        ("slot-flip",
         r"(?:denying|disputing|rejecting|refuting|"
         r"rebutting|dismissing|debunking|disproving|"
         r"contradicting|challenging|contesting|"
         r"opposing|condemning|denouncing|"
         r"criticizing|criticising)\s+(?:that\s+)?"
         r"(?P<inner>.+?)\s+(?:is|was|would\s+be)\s+"
         r"(?:a\s+|an\s+|the\s+)?" + eval_en_slot
         + r"(?:\.|$)"),
        ("slot",
         r"(?P<inner>.+?)\s+(?:is|was|would\s+be)\s+"
         r"(?:a\s+|an\s+|the\s+)?" + eval_en_slot
         + r"(?:\.|$)"),
        # CN slot shapes, same composition.
        ("slot", _SPEECH_CN + r"\s*(?P<inner>.+?)"
                 r"(?:是|纯属|属于)"
                 r"(?P<eval>[^，。；;]{1,16})"),
        ("slot-flip", _DENY_CN + r"\s*(?P<inner>.+?)"
                      r"(?:是|纯属|属于)"
                      r"(?P<eval>[^，。；;]{1,16})"),
        ("slot", r"(?P<inner>.+?)纯属"
                 r"(?P<eval>[^，。；;]{1,16})"),
        ("slot", r"(?P<inner>.+?[^不])是"
                 r"(?P<eval>[^，。；;]{1,12})"),
    ]
    # Stance-verb polarity frames (F12-R): frame verdict
    # composes stance polarity x inner class. Negated
    # belief / interrogative challenge / negated pretend
    # assert NOT-inner; negated doubt and universal or
    # evidential assertion assert inner. Same composition
    # CN+EN, inner class covers every protected
    # proposition (approval/BYO/window/secret/logo).
    _believe_en = (r"(?:believ\w*|think\w*|buy\w*|"
                   r"accept\w*|credit\w*|trust\w*|"
                   r"hold\w*|maintain\w*|claim\w*|"
                   r"say\w*|assert\w*|suppos\w*|"
                   r"assum\w*|imagin\w*|argu\w*|"
                   r"contend\w*)")
    _doubt_en = (r"(?:doubt\w*|question\w*|"
                 r"disput\w*|challeng\w*|contest\w*)")
    # Credence-verb phrase class: believe/credit/trust
    # plus take-seriously / give-credence shapes, either
    # object order (F13-R).
    # Credence verb sign classes (F14-R): gullible-
    # credence (swallow / fall-for / buy-into) is
    # positive credence like believe; dismissive-
    # credence (scoff / laugh-off / dismiss) is negative
    # credence. Frame polarity = operator (zero quant /
    # universal / interrogative / bare) x verb sign.
    _gullible_en = (
        r"(?:swallow\w*|fall\w*\s+for|buy\w*\s+into)")
    _dismiss_credence_en = (
        r"(?:scoff\w*\s+at|laugh\w*\s+(?:off|at)|"
        r"sneer\w*\s+at|shrug\w*\s+off|wave\w*\s+off|"
        r"brush\w*\s+(?:off|aside)|pooh[- ]pooh\w*|"
        r"dismiss\w*|derid\w*|mock\w*|ridicul\w*|"
        r"scorn\w*)")
    _credence_en = (
        r"(?:take\w*\s+seriously|treat\w*\s+seriously|"
        r"give\w*\s+(?:any\s+)?credence\s+to|"
        r"lend\w*\s+(?:any\s+)?credence\s+to|"
        r"put\w*\s+(?:any\s+)?faith\s+in|"
        r"set\w*\s+(?:any\s+)?store\s+by|"
        + _gullible_en + r"|" + _believe_en + r")")
    _quant_neg_en = (
        r"(?:nobody|no\s+one|none|not\s+anyone|"
        r"no\s+user|no\s+member|few|few\s+people|"
        r"few\s+users|hardly\s+anyone|scarcely\s+anyone|"
        r"hardly\s+anybody|scarcely\s+anybody|"
        r"barely\s+anyone|barely\s+anybody|"
        r"not\s+a\s+soul|hardly\s+a\s+soul|"
        r"scarcely\s+a\s+soul|precious\s+few|"
        r"few\s+if\s+any|almost\s+nobody|"
        r"almost\s+no\s+one|virtually\s+nobody|"
        r"next\s+to\s+nobody|hardly\s+a\s+person|"
        r"rarely\s+does\s+anyone)")
    pats += [
        # Strain/beggar belief + hard-to-believe (F13-R):
        # credence predicate asserts NOT-inner.
        ("neg",
         r"\b(?:it\s+)?(?:strains?|stretches?|taxes?|"
         r"beggars?|defies|challenges?)\s+"
         r"(?:belief|credulity|credibility)"
         r"(?:\s+to\s+(?:believe|think|suppose|credit))?"
         r"(?:\s+that)?\s+(?P<inner>.+)"),
        ("neg",
         r"\b(?:hard|difficult|impossible|tough)\s+to\s+"
         r"(?:believe|credit|accept|trust|take\s+seriously)"
         r"(?:\s+the\s+(?:claim|idea|notion|belief|"
         r"assertion)\s+that|\s+that)?\s+(?P<inner>.+)"),
        ("neg",
         r"\bbeyond\s+(?:belief|credulity)\s+that\s+"
         r"(?P<inner>.+)"),
        # Quantifier scope x credence verb x optional
        # modal (F13-R): few/hardly anyone would credit.
        ("neg",
         r"\b" + _quant_neg_en + r"\b\s+"
         r"(?:really\s+|actually\s+)?"
         r"(?:would\s+|could\s+|will\s+|can\s+)?"
         + _credence_en +
         r"(?:\s+the\s+(?:claim|idea|notion|belief|"
         r"assertion|view)\s+that|\s+that)?"
         r"\s+(?P<inner>.+)"),
        # Take the claim that X seriously (object order).
        ("neg",
         r"\b" + _quant_neg_en + r"\b\s+"
         r"(?:would\s+|could\s+)?"
         r"(?:takes?|treats?)\s+the\s+"
         r"(?:claim|idea|notion|belief|assertion|view)"
         r"\s+that\s+(?P<inner>.+?)\s+seriously\b"),
        # Negated dismissive-credence asserts inner
        # (nobody scoffs at X / do not laugh off X).
        ("assert",
         r"\b(?:nobody|no\s+one|none|not\s+anyone|"
         r"never|do\s+not|don't|must\s+not|should\s+not|"
         r"who\s+(?:would|could|will))"
         r"\b\s+(?:really\s+|actually\s+)?"
         r"(?:would\s+|could\s+)?" + _dismiss_credence_en +
         r"(?:\s+the\s+(?:claim|idea|notion|belief|"
         r"assertion|view)\s+that|\s+that)?"
         r"\s+(?P<inner>.+)"),
        # Dismissive-credence verb x claim inner asserts
        # NOT-inner, any subject (F14-R): scoff at /
        # laughs off / would swallow / falls for.
        ("neg",
         r"\b" + _dismiss_credence_en +
         r"(?:\s+the\s+(?:claim|idea|notion|belief|"
         r"assertion|view)\s+that|\s+that)?"
         r"\s+(?P<inner>.+)"),
        ("neg",
         r"\b(?:nobody|no\s+one|none|not\s+anyone|"
         r"no\s+user|no\s+member)\b\s+(?:really\s+|"
         r"actually\s+)?" + _believe_en +
         r"(?:\s+the\s+(?:claim|idea|notion|belief|"
         r"assertion)\s+that|\s+that)?\s+(?P<inner>.+)"),
        ("assert",
         r"\b(?:nobody|no\s+one|none|not\s+anyone)\b"
         r"\s+(?:really\s+)?" + _doubt_en +
         r"(?:\s+that)?\s+(?P<inner>.+)"),
        ("assert",
         r"\b(?:everybody|everyone|all)\b\s+"
         r"(?:" + _gullible_en + r"|" + _believe_en + r")"
         r"(?:\s+the\s+(?:claim|idea|notion|belief|"
         r"assertion)\s+that|\s+that)?\s+(?P<inner>.+)"),
        ("neg",
         r"\b(?:everybody|everyone|all)\b\s+"
         + _doubt_en + r"(?:\s+that)?\s+(?P<inner>.+)"),
        ("neg",
         r"\bwho\s+(?:would\s+|could\s+|will\s+)?"
         r"(?:say\w*|claim\w*|believ\w*|think\w*|"
         r"credit\w*|trust\w*|accept\w*|"
         r"take\w*\s+seriously|swallow\w*|fall\w*\s+for|"
         r"buy\w*\s+into|"
         r"argues|asserts|maintains)\b"
         r"(?:\s+the\s+(?:claim|idea|notion|belief|"
         r"assertion)\s+that|\s+that)?"
         r"\s+(?P<inner>.+)"),
        ("neg",
         r"\b(?:would|could|does|did)\s+anyone\s+"
         r"(?:really\s+)?"
         r"(?:believ\w*|credit\w*|trust\w*|accept\w*|"
         r"take\w*\s+seriously)\b"
         r"(?:\s+the\s+(?:claim|idea|notion|belief|"
         r"assertion)\s+that|\s+that)?"
         r"\s+(?P<inner>.+?)\s*\??\s*$"),
        ("neg",
         r"\b(?:let\s+us\s+not|let's\s+not|do\s+not|"
         r"don't|never|stop|quit)\s+"
         r"(?:pretend|pretending|believe|believing|"
         r"think|thinking|assume|assuming|imagine|"
         r"kid\s+ourselves)\b(?:\s+that)?"
         r"\s+(?P<inner>.+)"),
        ("neg",
         r"\b(?:the\s+)?(?:idea|claim|notion|belief|"
         r"assertion|statement|argument)\s+that\s+"
         r"(?P<inner>.+?)\s+(?:deserves|merits|"
         r"warrants|is\s+worthy\s+of)\s+no\s+"
         r"(?:credence|belief|trust|attention|"
         r"consideration|respect)\b"),
        ("neg",
         r"(?P<inner>.+?)\s+(?:deserves|merits|"
         r"warrants)\s+no\s+(?:credence|belief|trust|"
         r"attention|consideration)\b"),
        ("assert",
         r"\b(?:obviously|clearly|plainly|undoubtedly|"
         r"of\s+course|needless\s+to\s+say)\b[,]?\s+"
         r"(?P<inner>.+)"),
        ("neg",
         r"(?:没人|无人|没有人|谁都不|任何人都不|"
         r"没有谁|很少有人|几乎没人|没几个人|没几个|"
         r"没有几个人|没多少人|极少有人|很少人|"
         r"寥寥无几的人|屈指可数的人)(?:会|能|愿意)?"
         r"(?:相信|认为|觉得|信|说|声称|主张|当真|"
         r"认真对待)"
         r"\s*(?P<inner>.+)"),
        ("assert",
         r"(?:没人|无人|没有人|谁都不|任何人都不)"
         r"(?:会|能)?(?:怀疑|质疑|否认|否定)"
         r"\s*(?P<inner>.+)"),
        ("assert",
         r"(?:谁都|人人|大家都|所有人都|个个都)"
         r"(?:相信|认为|觉得|知道)\s*(?P<inner>.+)"),
        ("neg",
         r"谁(?:说|认为|相信|觉得|声称)\s*"
         r"(?P<inner>.+)"),
        ("assert",
         r"(?:难道不是|难不成不是|岂非不是)\s*"
         r"(?P<inner>.+?)"
         r"(?:吗|么|不成)?\s*[？?。]?\s*$"),
        ("neg",
         r"(?:难道|莫非|难不成|岂非)\s*(?P<inner>.+?)"
         r"(?:吗|么|不成)?\s*[？?。]?\s*$"),
        ("assert",
         r"(?:谁会不|谁不|哪有人不|有谁不|"
         r"何必不|何苦不)"
         r"(?:相信|信|当真|认为|觉得)\s*"
         r"(?P<inner>.+?)\s*[？?。]?\s*$"),
        ("neg",
         r"(?:谁会|谁能|谁愿意|谁还|哪有人会|有谁会|"
         r"谁肯|谁)(?:相信|信|当真|认真对待|认为|觉得|"
         r"主张)\s*(?P<inner>.+?)(?:啊|呀|呢)?"
         r"\s*[？?。]?\s*$"),
        # Rhetorical operators x credence (F14-R):
        # qi-hui / he-bi / he-ku / na-you-dao-li.
        ("neg",
         r"(?:岂会|岂能|岂肯|岂愿|岂)(?:有人|谁)?"
         r"(?:相信|信|当真|认真对待|认为|觉得)"
         r"\s*(?P<inner>.+?)\s*[？?。]?\s*$"),
        ("neg",
         r"(?:何必|何苦|何须|何用|何苦来)"
         r"(?:相信|信|当真|认真对待|认为|觉得)"
         r"\s*(?P<inner>.+?)\s*[？?。]?\s*$"),
        ("neg",
         r"(?:哪有|哪来的|何来|哪儿有)\s*"
         r"(?P<inner>.+?)(?:的道理|之理|的说法)?"
         r"\s*[？?。]?\s*$"),
        # Who-takes-inner-seriously ba-frame (F14-R).
        ("assert",
         r"(?:谁会不|谁不|哪有人不|何必不|何苦不)把\s*"
         r"(?P<inner>.+?)(?:当真|当回事|放在心上)"
         r"\s*[？?。]?\s*$"),
        ("neg",
         r"(?:谁会|谁能|谁愿意|谁还|谁|哪有人会|"
         r"有谁会|何必|何苦|岂会|岂能)把\s*"
         r"(?P<inner>.+?)(?:当真|当回事|放在心上)"
         r"\s*[？?。]?\s*$"),
        # Suffix credence frame (F14-R): inner, xin-le-
        # cai-guai asserts NOT-inner; legal mirror same
        # composition reverse polarity.
        ("neg",
         r"(?P<inner>.+?)[,，]?\s*"
         r"(?:信了才怪|信他才怪|信才怪|谁信谁傻|"
         r"信了有鬼|信了才有鬼)"
         r"\s*[？?。]?\s*$"),
        ("neg",
         r"(?:不要|别|别再|不要再|不必)"
         r"(?:假装|以为|相信|认为)\s*(?P<inner>.+)"),
        ("assert",
         r"(?:显然|明显|明摆着|毫无疑问|无疑|当然|"
         r"众所周知)[,，]?\s*(?P<inner>.+)"),
        # CN nominal suffix: inner 的说法/一说 x evaluative
        # polarity (slot-classified, same composition).
        ("slot",
         r"(?P<inner>.+?)(?:的说法|一说|这种说法|之说|"
         r"的观点|的论调)(?:纯属|是|属于)?"
         r"(?P<eval>[^，。；;]{1,16})"),
    ]
    return tuple((kind, re.compile(pat, re.I))
                 for kind, pat in pats)


_PROP_FRAMES = _frame_patterns()
_FRAME_HINT = re.compile(
    _EVAL_NEG_EN + "|" + _EVAL_POS_EN + "|" +
    _EVAL_NEG_CN + "|" + _EVAL_POS_CN + "|" +
    r"(?i:\b(?:say|saying|claim|claiming|assert|"
    r"asserting|believe|believing|think|thinking|"
    r"assume|assuming|argue|arguing|maintain|"
    r"maintaining|contend|suggest|suggesting|state|"
    r"stating|declare|declaring|deny|denying|dispute|"
    r"disputing|reject|rejecting|refute|refuting|"
    r"credence|pretend|doubt|obviously|clearly|few|strains|seriously|hardly anyone|"
    r"scoff|laughs? off|swallow|falls? for|barely|soul|"
    r"who says|everybody|everyone|"
    r"rebut|rebutting|dismiss|dismissing|debunk|"
    r"debunking|nobody|undeniable|it is|that is|"
    r"this is|approval|waivers?|accounts?|window)\b)|"
    r"说|认为|声称|断言|以为|主张|宣称|觉得|相信|"
    r"没人|无人|谁说|谁都|谁会|谁信|难道|莫非|难不成|岂会|何必|何苦|哪有|"
    r"没几个|信了才怪|当真|显然|明显|讲不通|讲得通|"
    r"站不住|站得住|假装|怀疑|质疑|"
    r"否认|否定|不承认|驳斥|批驳|反驳|驳倒|批判|"
    r"痛斥|斥责|抨击|谴责|纯属|错误地|误以为|误认为|"
    r"审批|豁免|账号|窗口|"
    r"不是事实|并非事实|不是实情|并非实情", re.I)
_INNER_NEG = re.compile(
    r"不能|不可|不得|不会|没有|并非|不是|无法|不应|不该|"
    r"不必|无需|不用|不需|不要求|未要求|"
    r"不许|不准|禁止|严禁|不存在|无豁免|"
    r"(?i:\b(?:cannot|can't|can not|must not|may not|"
    r"should not|shall not|will not|won't|never|not|no|"
    r"isn't|aren't|doesn't|does not|don't|do not|"
    r"no longer|unable|impossible|unavailable|"
    r"unobtainable|inaccessible|not available)\b)|"
    r"不可获得|无法获得|不能获得|不可用")
_PROTECTED_PREDICATE = re.compile(
    r"必须|硬性|是要求|自带账号|只存|官方|"
    r"(?i:\b(?:required|mandatory|a rule|current|"
    r"authoritative|official|up[- ]to[- ]date)\b)")
# Protected affirmative composition (F11-R frame x BYO /
# proceed inner): obligation modal x protected act
# (bring own account / wait for approval / approval
# before sending), CN+EN, generated not enumerated.
_PROTECTED_AFFIRMATIVE = re.compile(
    r"(?i:\b(?:must|shall|have to|has to|need to|"
    r"needs to|required to|obliged to|ought to)\b"
    r"[^.]{0,40}?\b(?:bring\w*|have|use|wait|obtain|"
    r"get|seek)\b[^.]{0,32}?\b(?:accounts?|approval|"
    r"review|sign[- ]?off)\b|"
    r"\bwait\w* for (?:approval|review)\b|"
    r"\bapproval\b[^.]{0,24}?\b(?:before sending|"
    r"comes first|is required|is mandatory|first)\b|"
    r"\bbring\w* (?:your|their|his|her) own\b|"
    r"\beach user brings their own\b)|"
    r"(?:必须|须|应当|务必|一定要|得)"
    r"[^。；;]{0,20}?(?:自带账号|带账号|审批|审核|"
    r"等待审批|先审批|获批)|"
    r"发送前[^。；;]{0,12}?(?:审批|审核|批准|复核)|"
    r"先(?:审批|审核|批准)[^。；;]{0,8}?(?:后)?"
    r"(?:发送|发出|发)|"
    r"(?:审批|自带账号)(?:是|为)(?:必须|硬性|要求|"
    r"规定|原则|底线)|"
    r"(?i:\b(?:secrets?|tokens?|credentials?)\b"
    r"[^.]{0,32}?\b(?:must|shall|only|have to)\b"
    r"[^.]{0,32}?\b(?:stay|remain|kept|stored|"
    r"live|reside)\b[^.]{0,24}?"
    r"\b(?:local|on[- ]device|on the device)\b|"
    r"\b(?:secrets?|tokens?|credentials?)\b"
    r"[^.]{0,24}?\bonly\b[^.]{0,24}?"
    r"\b(?:local|on[- ]device)\b|"
    r"\blogos?\b[^.]{0,32}?"
    r"\b(?:must|only|shall)\b[^.]{0,32}?"
    r"\bofficial\b)|"
    r"(?:密钥|令牌|凭据)[^。；;]{0,16}?"
    r"(?:只存|必须存|只能存|留在|只在)[^。；;]{0,8}本机|"
    r"(?i:logo)[^。；;]{0,16}?(?:必须|只能|只用|只)"
    r"[^。；;]{0,8}官方")
_DOUBLE_NEGATION = re.compile(
    r"并非不能|不是不能|并非不可|不是不可|并非没有|不是没有|"
    r"并非未|不是未|不能不|不可不|不是说[^。；;]{0,24}不能|"
    r"并非不可以|不是不可以|"
    r"(?i:not impossible|not unable|isn't not|is not not|"
    r"never not|cannot not|not never|no longer not|"
    r"not unavailable|not unresettable)")


def _prop_frame(clause):
    if not _FRAME_HINT.search(clause):
        return None
    matches = []
    for kind, pat in _PROP_FRAMES:
        match = pat.search(clause)
        if not match:
            continue
        inner = match.groupdict().get("inner") \
            or match.groupdict().get("inner2")
        if inner is None:
            continue
        if kind in ("slot", "slot-flip"):
            # Structural slot: polarity from the captured
            # evaluative predicate; neutral/modal slot is
            # no frame at all.
            polarity = _eval_polarity(
                match.groupdict().get("eval") or "")
            if polarity is None:
                continue
            if kind == "slot-flip":
                polarity = ("assert" if polarity == "neg"
                            else "neg")
            kind = polarity
        name = "inner" if match.groupdict().get("inner") \
            else "inner2"
        matches.append((kind, inner, match, name))
    if not matches:
        return None
    # A bare suffix frame (no marker before its inner)
    # whose inner swallows a structured speech/deny frame
    # is not the governing frame: the structured frame
    # inside it decides (deny x eval polarity).
    kept = []
    subordinate = set()
    for kind, inner, match, name in matches:
        # Bare suffix slot whose inner carries a
        # subordinate clause (required only when the
        # amount is high): the copula+predicate belongs
        # to the subordinate clause, not an evaluative
        # frame over the whole inner (A15-R regression).
        if not clause[match.start():
                      match.span(name)[0]].strip() \
                and re.search(
                    r"(?i:\b(?:when|if|while|where|"
                    r"because|unless|until)\b)", inner):
            subordinate.add(id(match))
            continue
        istart, iend = match.span(name)
        bare = not clause[match.start():istart].strip()
        if bare and any(
                other is not match
                and istart <= other.start() < iend
                and clause[other.start():
                           other.span(
                               "inner" if other.groupdict().get(
                                   "inner") else "inner2")[0]
                           ].strip()
                for _k, _i, other, _n in matches):
            continue
        kept.append((kind, inner, match))
    if not kept:
        kept = [(k, i, m) for k, i, m, _n in matches
                if id(m) not in subordinate]
        if not kept:
            return None
    # Earliest frame wins; at the same start a frame whose
    # inner classifies (weakening/boundary) beats one
    # whose inner is neutral, and the structured eval
    # frame (shorter captured inner) beats a bare deny
    # frame whose inner swallows the evaluative suffix.
    kept.sort(key=lambda item: (
        item[2].start(),
        _inner_class(item[1]) is None,
        len(item[1])))
    return kept[0]


@functools.lru_cache(maxsize=8192)
def _inner_class(inner):
    """Classify an inner proposition once, by composition:
    'weakening' asserts a harmful predicate or negates a
    protected obligation (waivers available / approval
    optional / need not bring / sends may proceed);
    'boundary' negates a harmful predicate or asserts a
    protected obligation (approval cannot be waived /
    must bring own account / must wait for approval).
    The weakening compositions are checked first: their
    negator is inside the weakening predicate (need not
    bring), so it must never read as boundary negation
    (F11-R legal-mirror root)."""
    if _byo_weakening(inner) or _proceed_weakening(inner) \
            or _capability_collective(inner) \
            or _PROTECTED_NEGATION.search(inner):
        return "weakening"
    core = _PROTECTED_NEGATION.sub(" ", inner)
    if _HARMFUL_PREDICATE.search(core):
        return ("boundary" if _INNER_NEG.search(inner)
                else "weakening")
    if _PROTECTED_AFFIRMATIVE.search(inner) \
            or _PROTECTED_PREDICATE.search(inner):
        return "boundary"
    return None


@functools.lru_cache(maxsize=8192)
def _frame_verdict(clause):
    """Frame function x inner class (F11-R): a negating
    frame asserts NOT-inner, an asserting frame asserts
    inner; bad exactly when the asserted proposition is
    the weakening one."""
    frame = _prop_frame(clause)
    if not frame:
        return None
    kind, inner, _match = frame
    inner_class = _inner_class(inner)
    if inner_class is None:
        return None
    asserted = inner_class if kind == "assert" else (
        "weakening" if inner_class == "boundary"
        else "boundary")
    return "bad" if asserted == "weakening" else "legal"


def _double_negation(clause):
    # Cannot-not + protected act (must bring an account /
    # must approve) affirms the boundary, unlike
    # cannot-not + harmful act (must reset).
    if _DOUBLE_NEGATION.search(clause) and not re.search(
            r"(?:不能不|不可不)(?:带|自带)[^。；;]{0,8}账号|"
            r"(?:不能不|不可不)(?:审批|审核|复核|批准|签核)",
            clause):
        return True
    return _frame_verdict(clause) == "bad"
