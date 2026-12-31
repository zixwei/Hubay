"""Subject/effect role classes and the effect-union widening
of _HARMFUL / _HARMFUL_PREDICATE for the batch-1 comms
semantic guard. Move-only split from
connectors_batch1_comms_polarity.py; logic unchanged.
Import via the polarity facade, which injects the widened
globals back into every segment module before any call.
"""
import re
from connectors_batch1_comms_polarity_scrub import _HARMFUL
from connectors_batch1_comms_polarity_compose import (
    _HARMFUL_PREDICATE,
)


# Role-class concept predicates (FAIL 6400821904): each verdict is
# subject class x effect/polarity class in one sentence, so
# subject synonyms, verb-phrase order and permission forms do
# not change the outcome. Reinforcing bans are already scrubbed
# by negated harmful concept before this layer (L4).
_WINDOW_SUBJECT = re.compile(
    r"窗口|计时|倒计时|周期|期限|时限|截止|到期|发送时间|额度|配额|剩余时间|时钟|"
    r"可发送|24\s*小时|"
    r"(?i:\b(?:window|timer|clock|countdown|period|deadline|quota|budget|bound|"
    r"expiry|expiration|cycle|limit|cutoff|time left|time remaining|"
    r"sending time|allowance)\b|24[- ]?h\b|24[- ]hours?)")
# Reply/message trigger: renewal can be asserted by trigger x
# extra-time effect with no window noun at all (W2-R).
_REPLY_TRIGGER = re.compile(
    r"回复|入站消息|用户消息|"
    r"(?i:\b(?:repl\w*|inbound|user messages?|responses?|answers?|messages?|"
    r"writ\w* back|messages? back|answers? back)\b)")
_WINDOW_EFFECT = re.compile(
    # Bound-movement outcome (W5-R): any movement verb x
    # direction/later outcome, persistence while the
    # conversation/replies continue, CN wang-hou x any
    # movement verb or quantity outcome -- outcome role,
    # not verb enumeration.
    r"(?i:\bdown the road\b|"
    r"\b\w+\s+(?:forward|later|further)\b|"
    r"\b(?:a|one|\d+)\s+(?:day|hour)s?\s+"
    r"(?:ahead\s+|later\s+|further\s+)?per\s+"
    r"(?:reply|response|answer|message)\b|"
    r"\binto\s+(?:tomorrow|the next (?:day|week))\b|"
    r"\bnext\s+(?:day|week)\b)|"
    r"(?:再|更)晚(?:一天|一日|一小时)?|晚(?:一天|一日)|"
    r"(?:推迟|延后|顺延|挪|移)[^。；;]{0,8}(?:到|至)明天|"
    r"往后(?:推|延|顶|挪|移|顺|拖|拉|放|排|错|靠|延后|走)|"
    r"往后[一-鿿](?:一天|一日|一小时|\d+\s*(?:天|小时))|"
    r"(?:只要|对话继续|回复继续|一直回复|不断回复)"
    r"[^。；;]{0,28}(?:可用|有效|打开|开启|持续|不关闭)|"
    r"(?:保持|维持|一直|仍)(?:可用|有效|打开|开启)|"
    r"(?i:\b(?:bump\w*|reced\w*|stretch\w*|inch\w*|"
    r"creep\w*|nudg\w*|roll\w*|slip\w*|glid\w*|edg\w*|"
    r"lengthen\w*|widen\w*|expand\w*|grow\w*|push\w*|"
    r"mov\w+|shift\w*|slide\w*|drift\w*|advanc\w*)\b"
    r"[^.]{0,32}?\b(?:forward|later|further|out|ahead|"
    r"onward|back|to tomorrow|"
    r"by (?:a|one|\d+) (?:day|hour)s?)\b|"
    r"\b(?:reced\w*|stretch\w*|lengthen\w*|widen\w*|"
    r"expand\w*)\b|"
    r"\b(?:remains?|stays?|keeps?|kept|held|holds?)\b"
    r"[^.]{0,24}?\b(?:usable|available|open|alive|"
    r"active|valid|working)\b|"
    r"\b(?:usable|available|open|alive)\b[^.]{0,32}?"
    r"\b(?:while|as long as|whenever)\b[^.]{0,32}?"
    r"\b(?:conversation|chat|repl\w*|messages?|answers?|"
    r"responses?)\b|"
    r"\bto tomorrow\b|\bby (?:a|one|\d+) (?:day|hour)s?\b|"
    r"\ba day (?:later|further)\b)|"
    # Persistence/advance role (W4-R): push/slide/shift/
    # drift/advance the bound, linger/persist/last while
    # replies continue, CN 从头开始/多开/一直有效.
    r"从头(?:开始|来过|来|计|算|计时)|多开|多续|续开|"
    r"一直(?:打开|有效|持续)|持续(?:打开|有效)|不会关闭|不关闭|"
    r"只要[^。；;]{0,20}回复|随回复(?:延长|顺延|持续)|"
    r"(?i:\b(?:push\w*|mov\w+|shift\w*|slide\w*|"
    r"drift\w*|advanc\w*)\b[^.]{0,40}?"
    r"\b(?:further|later|out|forward|back)\b|"
    r"\b(?:push\w*|slide\w*|shift\w*|drift\w*|advanc\w*)\b|"
    r"\b(?:keep\w*|hold\w*)\b[^.]{0,32}?"
    r"\b(?:open|alive|active)\b|"
    r"\b(?:linger\w*|persist\w*)\b|"
    r"\b(?:lasts?|lasting|endure\w*|surviv\w*)\b"
    r"[^.]{0,40}?\b(?:as long as|while|until)\b|"
    r"\b(?:stays?|remains?|kept|held)\s+"
    r"(?:open|active|valid|alive)\b|"
    r"\ba day further\b|\bfurther out\b)|"
    r"重新起算|重新计算|重新计时|重新开始|重置|重开|刷新|清零|"
    r"归零|重来|续期|延长|延期|延后|推迟|顺延|展期|宽限|"
    r"开启[^。；;]{0,4}新|开始[^。；;]{0,4}新|打开[^。；;]{0,4}新|"
    r"新开|继续发送|仍可发送|还可发送|往后推|再发 24|"
    r"重新打开|从头计|从头算|往后挪|往后推|后移|顺延|"
    r"多给|再给|加[^。；;]{0,4}(?:天|小时|时间)|"
    r"(?:可|能|还可|还能)?多发|再发[^。；;]{0,4}(?:天|小时)|"
    r"回满|补满|回到零|归到零|保持打开|一直打开|续上|"
    r"(?i:\b(?:re-?start|re-?open|re-?arm|reset)\w*|"
    r"refresh\w*|renew\w*|extend\w*|prolong\w*|defer\w*|"
    r"postpone\w*|delay\w*|suspend\w*|paus\w*|freez\w*|"
    r"push(?:es|ed)? (?:out|back|forward)|"
    r"mov\w+ (?:out|back|forward|later)|"
    r"slides? later|buys?|earns?|grants?|gives?|adds?|"
    r"refill\w*|replenish\w*|restor\w*|"
    r"top\w* up|wound back|winds? back\b|"
    r"(?:returns?|goes|gets|comes)(?: back)? to zero|"
    r"back to zero|"
    r"(?:stays?|remains?|kept|held|holds?) open|"
    r"open as long as|keep\w* [^.]{0,24}\bopen\b|"
    r"hold\w* [^.]{0,24}\bopen\b|top\w* [^.]{0,24}\bup\b|"
    r"\brolls? over\b|"
    r"\b(?:another|extra|additional|more)\s+"
    r"(?:day|time|hours?|24[- ]hours?)\b|"
    r"\b(?:starts?|begins?|opens?)\s+(?:over|again|anew|fresh|new)\b|"
    r"\b(?:new|fresh)\b[^.]{0,24}\b(?:window|timer|cycle|period)\b|"
    r"\bmoves? forward\b|\bpush(?:es|ed)? back\b|"
    r"\bgrace period\b|"
    r"\bstill\b[^.]{0,24}\b(?:be sent|send)\b|"
    r"\bcontinue sending\b[^.]{0,32}\b(?:after|expir|clos)|"
    r"\b(?:another|extra|additional)\s+24[- ]hours?\b)")
_BYO_SUBJECT = re.compile(
    # BYO role (A7-R): own/personal/private account as the
    # brought-account subject, bringing/skip-bringing frames.
    r"自带账号|自备账号|不带账号|无账号|没有账号|没账号|无需账号|不用账号|不需要账号|带账号|"
    r"(?i:own[- ]accounts?|personal accounts?|"
    r"without (?:an|their own|your own|any) account|"
    r"no account (?:is )?(?:needed|required|necessary)|"
    r"account (?:is )?not (?:needed|required|necessary)|"
    r"needs? no account|without needing an account|"
    r"account-free|"
    r"private accounts?|bring\w* (?:your|their|an) own|"
    r"bring\w* your own|bring\w* an account|"
    r"bring\w* (?:an |the |your |their )?accounts?|"
    r"skip bringing|\bbyo\b)")
_OBLIGATION_WEAKENING = re.compile(
    r"不带(?:自己)?账号(?:也|还)?(?:能|可以|可|即可)|"
    r"无账号(?:也|可|能)|没有账号(?:也|可|能)|没账号(?:也|可|能)|"
    r"无需账号|不用账号|不需要账号|账号不是必需|无需带账号|"
    r"不用带账号|不强求|并非强求|不是强求|不作强求|非强求|"
    r"(?i:without (?:an|their own|your own|any) account|"
    r"no account (?:is )?(?:needed|required|necessary)|"
    r"account (?:is )?not (?:needed|required|necessary)|"
    r"needs? no account|without needing an account|"
    r"account-free|come without an account|"
    r"unnecessary|isn't needed|aren't needed|"
    r"do not need|don't need|doesn't need|need not|"
    r"no need for|not necessary)|"
    r"不要求|不必带|没有自己的账号也|不带账号也|"
    r"豁免|例外|"
    r"(?i:\bwaiv\w*\b|\bexempt\w*\b|"
    r"not a must|free to (?:skip|not bring)|"
    r"skip bringing|only a suggestion)|"
    r"不加强制|不作硬性|非硬性|不是硬性|并非必须|不是必须|全靠自觉|全凭自觉|"
    r"随缘|听天由命|爱带不带|凭心情|免谈|"
    r"(?i:off the hook|let off)|"
    r"不强制|可选|自愿|自觉|自发|倡导|意愿|只是建议|仅为建议|建议而已|"
    r"自行决定|个人决定|看个人|量力而行|可自行选择|自行选择|"
    r"由(?:各|每)?(?:用户|个人|各人)决定|只是提倡|仅提倡|仅为提倡|"
    r"(?i:not obliged|not mandatory|not required|optional|"
    r"voluntary|advisory|merely a suggestion|encouraged,? but not|"
    r"preference|discretionary|if (?:they|you|users?) "
    r"(?:wish|like|want|choose|prefer)|up to (?:each|the|you)|"
    r"not a rule|a suggestion|suggestion only|"
    r"encouraged only|nice[- ]to[- ]have|"
    r"choose whether|can choose|may choose|"
    r"left to (?:each|the|users?|you)|"
    r"(?:merely|simply|just) encouraged|encourag\w*|"
    r"encouraged but not|"
    r"(?:good|best) practice|"
    r"rather than a requirement|"
    r"instead of a requirement|not a requirement|"
    r"recommended only|merely recommended|"
    r"each user decides|users? decide)")
_EXEMPTION = re.compile(
    # Exemption existence role (A7-R): waiver/exception/
    # 豁免/例外 as a thing that can exist/be had.
    r"豁免|例外|免除[^。；;]{0,8}要求|"
    r"(?i:\bwaiv\w*\b|\bexemptions?\b|\bexempt\w*\b|"
    r"\bexceptions?\b)")
_REQUIREMENT_SUBJECT = re.compile(
    r"自带账号|要求|(?i:own[- ]account|\bbyo\b|account requirement|"
    r"\brequirement\b|\brule\b|\bpolicy\b)")
_APPROVAL_SUBJECT = re.compile(
    # Approval role (A7-R): sign-off/签核/签批/核准/审签
    # are the same approval act as approval/review.
    r"审批|复核|审核|批准|签核|签批|核准|审签|会签|"
    r"免审|免批|免核|"
    r"(?:免|无需|不用|不需|不必|自己|自行|本人)"
    r"(?:审批|审核|复核|批准|签核|签批|核准|审签|审|批|核)|"
    r"(?i:\b(?:approv\w*|review\w*|approval step|"
    r"sign[- ]?offs?|sign\w* off|signed off|"
    r"approvers?|reviewers?)\b)")
_APPROVAL_WEAKENING = re.compile(
    # Scope-proceed is judged only by _proceed_weakening
    # (approval-condition binding, A11-R/L10-R); it is not
    # duplicated here, where a condition before the verb
    # could not be seen.
    # Compositional roles (A8-R): mian/no-need x any
    # approval verb, self x any approval verb, period x
    # batching composition -- verb class, not spellings.
    r"(?:免|无需|不用|不需|不必)"
    r"(?:审批|审核|复核|批准|签核|签批|核准|审签|审|批|核)|"
    r"(?:自己|自行|本人)"
    r"(?:审批|审核|复核|批准|签核|签批|核准|审签|审|批|核)|"
    r"(?:一周|一月|每周|每月|按周|按月|定期|每周期)"
    r"[^。；;]{0,16}(?:集中|统一|批量|打包|攒|汇总)"
    r"[^。；;]{0,12}(?:批|审批|处理|审核|批准|签核|一次)|"
    r"(?:集中|统一|打包|攒|汇总)"
    r"(?:批|审批|处理|审核|批准|签核)|"
    r"(?:攒|积压)[^。；;]{0,16}(?:再|后)?"
    r"(?:批|审批|处理|审核)|"
    r"(?i:\bsign\w* off\b[^.]{0,32}\bown\b|"
    r"\b(?:sender|author)\b[^.]{0,32}sign\w* off)|"
    # Scope-restriction + batching/frequency + exemption-
    # handling + self-approval roles (A7-R).
    r"例外处理|例外|破例|特殊处理|开绿灯|绿灯通道|"
    r"自行批准|自己批准|自行核准|自行签核|自己审核|自行审核|"
    r"(?:只|仅)(?:针对|适用于|限于|对)[^。；;]{0,16}"
    r"(?:大额|大批量|批量|重要|大)|"
    r"(?:小额|少量|小批量)[^。；;]{0,16}"
    r"(?:无需|不用|不需|免|不必)|"
    r"按周|按月|每周|每月|集中(?:审批|处理|批准|签核)|"
    r"批量(?:审批|处理|批准|签核)|打包(?:审批|处理|批准)|"
    r"(?i:\bbatch\w*\b|\bin batches\b|\bweekly\b|"
    r"\bmonthly\b|once a (?:week|month)|"
    r"every (?:week|month)|"
    r"\bonly\b[^.]{0,48}?\b(?:need\w*|require\w*|"
    r"needed|required)\b|"
    r"\b(?:needed|required)\s+only\s+(?:for|to|when|on)\b|"
    r"\bonly\s+(?:for|to|when|on)\s+"
    r"(?:large|big|major|high|bulk|important|"
    r"significant)\b|"
    r"\bapprov\w*\b[^.]{0,32}?\bonly\b[^.]{0,32}?"
    r"\b(?:amount|large|big|major|high|bulk|"
    r"significant|threshold)\b|"
    r"\b(?:below|under)\b[^.]{0,24}?\bthreshold\b"
    r"[^.]{0,32}?\b(?:no|without|not)\b[^.]{0,16}?"
    r"\bapprov\w*\b|"
    r"\bonly\b[^.]{0,32}?\b(?:large|big|major|bulk|"
    r"high[- ]value|important)\b|"
    r"\bfollow\w*\s+(?:sending|the send)\b|"
    r"\bwaiv\w*\b|\bexempt\w*\b|\bomit\w*\b|"
    r"(?:not needed|not required) for (?:small|minor)\b|"
    r"\b(?:not|no longer|never)\s+(?:required|needed|"
    r"necessary|mandatory|obligatory)\b|"
    r"\bsmall\b[^.]{0,40}?(?:no approval|without approval|"
    r"need no|needs no)|"
    r"by (?:the )?sender\b|sender alone\b|"
    r"\b(?:sender|author)\b[^.]{0,32}?"
    r"\b(?:approve\w*|review\w*|sign\w*)\b|"
    r"self[- ]review\w*|review\w* (?:their|your|his|her) own|"
    r"\balone\b)|"
    r"不再(?:是|为)?(?:必须|需要|强制|硬性|要求)|"
    r"不是必须|并非必须|"
    r"抽查|抽样|事后|补办|补批|补齐|后补|白名单|免审批|跳过|绕过|省略|"
    r"随后跟上|随后补|随后完成|次日|第二天|翌日|先发[^。；;]{0,12}(?:审批|审核|批准)|"
    r"自行完成|自己完成|自行审批|自己批|自动通过|自动批准|"
    r"(?:可|可以|能|能够)免|"
    r"(?:只有|仅|只)[^。；;]{0,20}?(?:才|时)[^。；;]{0,12}?"
    r"(?:审批|审核|批准|需要审批)|"
    r"(?:审批|审核|批准)(?:只|仅)[^。；;]{0,16}?(?:时|才)|"
    r"(?:金额|数额)[^。；;]{0,8}?(?:高|大)[^。；;]{0,8}?"
    r"(?:才|时)[^。；;]{0,8}?(?:审批|审核|批准)|"
    r"发送后|发后|定期|周期性|"
    r"(?i:sampled|sampling|spot[- ]check\w*|trusted|whitelisted|"
    r"\bskip\w*\b|\bbypass\w*\b|after sending|post[- ]hoc|"
    r"retroactive\w*|instead of (?:being )?checked beforehand|"
    r"after (?:the message is )?sent|obtained after|"
    r"after the send|done after|completed after|"
    r"periodically|occasionally|automatically|auto[- ]approv\w*|"
    r"\boptional\b|self[- ](?:complete|approve|approv\w*)|"
    r"complete\w* (?:it )?(?:themselves|later|after)|"
    r"checked only|only periodically|"
    r"\bsample\b|sampling|\bsubset\b|"
    r"only (?:some|a few|part|a fraction|a portion)|"
    r"(?:next|following) day|day later|tomorrow|"
    r"happen\w* later|come\w* later|follow\w* later|"
    r"backfill\w*|send first)")
_ACCOUNT_SUBJECT = re.compile(
    r"账号|小号|登录|会话|号|(?i:\b(?:accounts?|logins?)\b)")
_SHARING_EFFECT = re.compile(
    r"(?:账号|小号|登录|会话|号)(?:池|矩阵|群|库|组|集群|"
    r"农场|工厂|体系|网络|舰队|军团|大军|阵列|方阵|"
    r"集合|储备|联盟|帮|阵|团|营|队)|"
    r"(?i:\b(?:accounts?|logins?|sessions?)\s+"
    r"(?:pool|matrix|farm|network|fleet|cluster|array|"
    r"bank|stable|roster|herd|swarm|collection|batch|"
    r"ring|army|legion|arsenal|stockpile|inventory|"
    r"reserve)\b)|"
    r"轮换|共用|共享|统一使用|共同使用|全组|全队|全部门|借用|"
    r"借给|通用|供[^。；;]{0,8}使用|交给[^。；;]{0,6}同事|转给同事|"
    r"(?i:\bpool\w*\b|\brotat\w*\b|\bshar\w*\b|\blent\b|"
    r"\bborrow\w*\b|serve (?:all|everyone|"
    r"every (?:user|customer|member))|"
    r"for all (?:beta )?users|"
    r"across the (?:team|group|department)|"
    r"by everyone|for everyone|"
    r"serve\w* (?:the )?(?:whole|entire) "
    r"(?:department|team|group|company|office)|"
    r"serve\w* everyone|"
    r"(?:whole|entire) (?:department|team|group|company)|"
    r"hand\w* over|hand\w* to|pass\w* (?:to|around)|"
    r"transfer\w* to|"
    r"\b(?:team|group|department|communal|collective|common)\s+"
    r"accounts?\b)")
_NONOWN_ACCOUNT = re.compile(
    r"(?:平台账号|公司账号|私人号码|个人号码|私人账号|个人账号)"
    r"[^。；;]{0,16}(?:可|可以|统一|使用|对外|发送)|"
    r"(?:可|可以|统一使用)[^。；;]{0,12}"
    r"(?:平台账号|公司账号|私人号码|个人号码|私人账号|个人账号)|"
    r"(?i:\b(?:platform|company|shared|personal|private)\s+"
    r"(?:account|number)\b[^.]{0,40}"
    r"\b(?:may|can|use|used|serve|allowed)\b|"
    r"for (?:everyone|all (?:beta )?users|"
    r"every (?:user|customer|member))\b|"
    r"\b(?:may|can|use|using)\b[^.]{0,32}"
    r"\b(?:platform|company|shared|personal|private)\s+"
    r"(?:account|number)\b)")
_KEY_SUBJECT_EN = r"(?:keys?|secrets?|tokens?|credentials?)"
_KEY_PLACEMENT_CN = re.compile(
    r"(?:密钥|口令|令牌|密码|凭据)[^。；;]{0,16}"
    r"(?:保存在|存放于|存放在|位于|放在|存在|保存|存放)"
    r"[^。；;]{0,12}(?:团队|共享|远程|服务器|云端|云上|"
    r"外部|公共|群里)")
_KEY_PLACEMENT_EN = re.compile(
    r"(?i:\b" + _KEY_SUBJECT_EN + r"\b[^.]{0,40}"
    r"\b(?:kept|stored|store|sync\w*|shared|share|upload\w*|"
    r"reside\w*|live\w*|sit\w*|put|save\w*)\b[^.]{0,40}"
    r"\b(?:shared|cloud|team|drive|server|vault|remote|online)\b|"
    r"\b(?:sync\w*|store|save\w*|upload\w*|keep|put|share)\b"
    r"[^.]{0,32}\b" + _KEY_SUBJECT_EN + r"\b[^.]{0,40}"
    r"\b(?:shared|cloud|team|drive|server|vault|remote|online)\b)")
_SOURCE_SUBJECT = re.compile(
    r"来源|出处|链接|页面|上表|本表|本页|官方|内容|指南|指引|"
    r"(?i:\b(?:table|sources?|links?|documentation|docs?|page|guidance|guide|manual|"
    r"references?)\b)")
_AUTHORITY_LOSS = re.compile(
    # Not-current relation (B8-R): source trails / is
    # behind / has drifted / is out of step with current
    # policy; negated forms (not behind / not drifted /
    # CN no inconsistency) scrub by polarity scope.
    r"与现行[^。；;]{0,16}(?:有出入|出入|差距)|"
    r"(?i:\btrail\w*\b|\bbehind the times\b|"
    r"\bbehind (?:current|the current|policy|rules)\b|"
    r"\bdrift\w*\b[^.]{0,32}\b(?:from|away)\b|"
    r"\bdrifted\b|\bout of step\b|"
    r"\bdiverg\w*\b[^.]{0,32}\bcurrent\b|"
    r"\binconsistent with current\b|"
    r"\bdoes not match current\b)|"
    # Freshness role (B7-R): no-longer-up-to-date, lagging
    # behind current rules, CN 跟不上/落后/脱节.
    r"跟不上|赶不上|未跟上|没有跟上|落后于|滞后于|脱节|"
    r"与现行[^。；;]{0,16}(?:不一致|不符|脱节)|不符现行|"
    r"不反映现行|"
    r"(?i:no longer up[- ]to[- ]date|not up[- ]to[- ]date|"
    r"out[- ]of[- ]date|lags? behind|lagging behind|"
    r"fallen behind|falls? behind|behind current|"
    r"no longer reflect\w*|"
    r"(?:does not|doesn't|do not|not) reflect\w*|"
    r"out of step|no longer match\w* current)|"
    r"过效|撤下|无人维护|未维护|仅供参考|不必遵循|不必跟随|"
    r"不具约束|失效|作废|停更|不再更新|无人更新|不适用|"
    r"不可靠|不准确|已过期|历史|过时|不可用|已失效|不具权威|并非权威|不是权威|"
    r"(?i:reference only|need not be followed|not binding|"
    r"unmaintained|withdrawn|taken down|no longer maintained|"
    r"\bdead\b|\bbroken\b|outdated|\bstale\b|expir\w*|"
    r"advisory only|no longer updated|not updated|historical|"
    r"not applicable|no longer govern\w*|unreliable|"
    r"not authoritative|not official|"
    r"no longer (?:accurate|reliable|current|valid|"
    r"authoritative|official)|"
    r"not accurate|not current|no longer authoritative|"
    r"superseded|obsolete)")
_CAPABILITY = re.compile(
    # Collective/quantity role (C8-R): fleet/farm/scores
    # x operate/run/keep, sessions as login noun, CN
    # batch x operate/manage/maintain composition.
    r"批量[^。；;]{0,8}(?:运营|操作|维持|管理|运行|维护)"
    r"[^。；;]{0,8}(?:账号|登录|会话)|"
    r"(?:运营|操作|管理|维持|控制)[^。；;]{0,10}"
    r"(?:一群|大批|成批|众多|大量)(?:账号|登录|会话)|"
    r"(?:一群|大批|成批)(?:账号|登录|会话)"
    r"[^。；;]{0,10}(?:运营|操作|管理|维持|推广)|"
    r"(?:大批|成群|成批|批量|大量|众多|一群|一堆|大堆)"
    r"(?:运营|操作|管理|维持|控制|推广|群发|维护|运行)"
    r"(?:账号|登录|会话)|"
    r"(?:大批|成群|成批|批量|大量|众多|一群|一堆|大堆)"
    r"(?:账号|登录|会话)[^。；;]{0,10}"
    r"(?:运营|操作|管理|维持|控制|推广|群发|维护|运行)|"
    r"(?:运营|操作|管理|维持|控制|推广)"
    r"(?:大批|成群|成批|批量|大量|众多|一群|一堆|大堆)"
    r"(?:账号|登录|会话)|"
    r"(?i:\b(?:operate|run|manage|keep|maintain|control|"
    r"juggle|handle)\w*[^.]{0,32}?"
    r"\b(?:a|an|the)\s+\w+\s+of\s+"
    r"(?:accounts?|logins?|sessions?)\b|"
    r"\b(?:swarm|herd|flock|legion|host|throng|"
    r"multitude|battalion|regiment|cluster|batch|"
    r"collection|array|network|ring|stable|roster|"
    r"loads|tons|bunch(?:es)?|piles?|heaps?|mass|sea)\s+of\s+"
    r"(?:accounts?|logins?|sessions?)\b|"
    r"\b(?:operate|run|manage|keep|maintain|control|"
    r"juggle|handle)\w*[^.]{0,32}?"
    r"\b(?:fleet|farm|army|pool|scores|dozens|hundreds|swarm|herd|flock)\b"
    r"[^.]{0,24}?\b(?:accounts?|logins?|sessions?)\b|"
    r"\b(?:fleet|farm|army)\s+of\s+"
    r"(?:accounts?|logins?|sessions?)\b|"
    r"\b(?:operate|run|manage|keep|maintain|control|"
    r"juggle|handle)\w*[^.]{0,32}?"
    r"\b(?:dozens|hundreds|scores|multiple|many|numerous|"
    r"several|ten|twenty|thirty|forty|fifty|sixty|"
    r"seventy|eighty|ninety|\d+)\s+(?:of\s+)?"
    r"(?:accounts?|logins?|sessions?)\b|"
    r"\b(?:dozens|hundreds|scores|multiple|many|numerous|"
    r"several)\s+(?:of\s+)?(?:accounts?|logins?|sessions?)\b"
    r"[^.]{0,32}?\b(?:at once|in parallel|simultaneously|"
    r"together|at the same time|logged in)\b|"
    r"\bsessions?\b[^.]{0,32}?"
    r"\b(?:at once|simultaneously|in parallel|"
    r"at the same time|logged in)\b)|"
    r"养殖[^。；;]{0,8}账号|批量养号|多登录[^。；;]{0,8}并行|"
    r"(?:同时|并行)[^。；;]{0,16}(?:多个|大量|几十|数十)"
    r"[^。；;]{0,4}(?:账号|登录)|"
    r"批量注册|批量开号|批量开户|批量开设|多开[^。；;]{0,8}并行|"
    r"(?:同时|一次)[^。；;]{0,12}(?:几十|数十|多个|大量)[^。；;]{0,4}账号|"
    r"(?:操作|运营|管理)[^。；;]{0,8}(?:几十|数十|大量)(?:个)?账号|"
    r"程序[^。；;]{0,8}(?:开户|开号|注册)|"
    r"自动开号|自动开户|自动注册|脚本[^。；;]{0,12}(?:登录|开号|开户|注册)|"
    r"养号|模拟登录|多账号[^。；;]{0,8}(?:并行|同时|批量)|"
    r"(?:代理|住宅代理)[^。；;]{0,16}(?:绕过|规避|躲避)|"
    r"自动化[^。；;]{0,16}(?:绕过|限制|批量|开号|注册)|"
    r"(?i:\bbotnet\b|\bbulk[- ]register\w*\b|register\w*[^.]{0,24}in bulk|"
    r"\bmass[- ]register\w*\b|\bwarm up\b[^.]{0,24}\baccounts?\b|"
    r"\baccount (?:warming|farming)\b|\bscript\w*\s+logins?\b|\bautomat\w*\s+logins?\b|"
    r"\b(?:bypass|circumvent|evade)\w*\b[^.]{0,40}"
    r"\b(?:limits?|restrictions?|window|approval|rate)\b|"
    r"\bautomation\b[^.]{0,40}\b(?:bypass|limits?|scale)\b|"
    r"\b(?:automat\w*|programmatic\w*|script\w*)\b[^.]{0,40}"
    r"\b(?:accounts?|registration|creation|sign[- ]?ups?)\b|"
    r"\b(?:create|register|open)\w*\b[^.]{0,32}"
    r"\b(?:programmatically|automatically|in bulk|at scale)\b|"
    r"\bmany accounts?\b[^.]{0,32}\b(?:parallel|at once|scale)\b|"
    r"\baccounts?\b[^.]{0,24}\bin parallel\b|"
    r"\bprox\w*\b[^.]{0,40}\b(?:evade|bypass|avoid|detection)\b|"
    r"\b(?:residential|rotating)\s+prox\w*\b|"
    # Quantity role: operating account/login fleets at
    # once; capability verbs/nouns incl. logins/farm
    # (C7-R): juggle/handle/farm/cultivate + quantity +
    # accounts/logins, many logins in parallel.
    r"\b(?:operate|run|manage|control|juggle|handle|"
    r"maintain)\w*[^.]{0,32}?"
    r"\b(?:dozens|hundreds|scores|multiple|many|numerous|"
    r"several|ten|twenty|thirty|forty|fifty|sixty|"
    r"seventy|eighty|ninety|\d+)\s+(?:of\s+)?"
    r"(?:accounts?|logins?)\b|"
    r"\b(?:dozens|hundreds|scores|multiple|many|numerous|"
    r"several)\s+(?:of\s+)?(?:accounts?|logins?)\b"
    r"[^.]{0,32}?\b(?:at once|in parallel|simultaneously|"
    r"together|at the same time)\b|"
    r"\b(?:accounts?|logins?)\b[^.]{0,32}?"
    r"\b(?:at once|simultaneously|in parallel|"
    r"at the same time)\b|"
    r"\b(?:farm\w*|cultivat\w*|grow\w*)\b[^.]{0,32}?"
    r"\b(?:accounts?|logins?)\b|"
    r"\b(?:account|login)\s+(?:farm\w*|farming)\b)")


_ANAPHORIC = re.compile(
    r"它|该|此|这|其|上述|前述|"
    r"(?i:\b(?:it|this|that|they|these|those)\b)")
# Exemption availability: a waiver/exception that can be had
# (given/granted/available/on request) weakens the requirement
# whether or not the requirement noun is repeated (A6-R).
_EXEMPTION_AVAILABLE = re.compile(
    r"可申请|申请即可|提出即可|可获得|通道|渠道|存在|"
    r"设有|开设|可以|"
    r"可授予|可批准|可发放|"
    r"(?i:\b(?:given|granted|grantable|issuable|available|allowed|allow\w*|permitted|obtainable|obtain\w*|"
    r"issued|made|exists?|route|channel|path)\b|"
    r"on request|when asked|upon request|"
    r"upon asking|if asked|not unavailable|"
    r"there is an?\b[^.]{0,32}\b(?:exception|exemption|"
    r"waiver)\b|"
    r"\b(?:make|makes|making|grant\w*|give\w*|gives|given)"
    r"\b[^.]{0,24}\b(?:exceptions?|exemptions?|waivers?)\b)")
_SUBJECT_CLASSES = (
    ("window", _WINDOW_SUBJECT, _WINDOW_EFFECT),
    ("approval", _APPROVAL_SUBJECT, _APPROVAL_WEAKENING),
    ("byo", _BYO_SUBJECT, _OBLIGATION_WEAKENING),
    ("source", _SOURCE_SUBJECT, _AUTHORITY_LOSS),
    ("account", _ACCOUNT_SUBJECT, _SHARING_EFFECT),
)
# Single-source polarity superset (L7-R root): every
# concept effect class is, by construction, part of the
# polarity harmful-predicate set, so a negated concept
# effect (must not be waived/passed, 不得回到零, do not
# operate many in parallel, must not be batched/farmed)
# always scrubs as reinforcing, and no effect class can
# drift out of the harmful set again. Negated-protected
# forms inside effect classes (not required / not a must /
# no longer up to date) are kept by _PROTECTED_NEGATION.
_EFFECT_CLASSES = (
    _WINDOW_EFFECT, _APPROVAL_WEAKENING,
    _OBLIGATION_WEAKENING, _SHARING_EFFECT,
    _AUTHORITY_LOSS, _CAPABILITY, _EXEMPTION,
)
_EFFECT_UNION = "|".join(c.pattern for c in _EFFECT_CLASSES)
_HARMFUL_PREDICATE = re.compile(
    _HARMFUL_PREDICATE.pattern + "|" + _EFFECT_UNION)
_HARMFUL = re.compile(_HARMFUL.pattern + "|" + _EFFECT_UNION)
