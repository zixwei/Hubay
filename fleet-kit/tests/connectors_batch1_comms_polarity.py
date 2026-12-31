"""Polarity, proposition-frame and subject/effect-class layer for the
batch-1 comms semantic guard. Kept in one module because _HARMFUL /
_HARMFUL_PREDICATE are widened in place at the end of this segment
(effect-class union) and earlier functions read them as globals at
call time, exactly as in the original single file.
Move-only split from test_connectors_batch1_comms.py; logic unchanged.
"""
import functools
import re
from connectors_batch1_comms_core import (
    AFFIRMATIVE,
)

_CONTRAST_SRC = (r"\bbut\b|\byet\b|\bhowever\b|"
                 r"\bnevertheless\b|\bnonetheless\b|"
                 r"\bstill\b|\beven so\b|"
                 r"但是|然而|不过(?!是)|尽管如此|即便如此|话虽如此|(?<![不])但")
_CONTRAST = re.compile(_CONTRAST_SRC)
_REINFORCE_NEGATOR = re.compile(
    r"禁止|不得|不允许|不许|不准|不能|不可|不要|请勿|切勿|严禁|"
    r"绝不|决不|永不|不应|不该|不把|不将|不向|不通过|不使用|不用|"
    r"不存|不保存|不存放|不发|不进|不共享|不模拟|不自动|不绕过|"
    r"不绕开|不碰|不走|不给|不上传|不回显|不打印|不手绘|不仿制|"
    r"不改色|不歪曲|不冒充|不另设|不下载|不借用|不转让|"
    r"无人|没人|任何人都不|不搞|不建|不设|不运营|拒绝|不碰|"
    r"(?i:\bnever\b|\bdo not\b|don't|must not|shall not|should not|"
    r"not allowed to|no sharing|"
    r"\b(?:nobody|no one|none|no user|no member)\b)")
_HARMFUL = re.compile(
    r"发到|发给|存到|存进|存云|上传|共享|共用|回显|打印|延长|"
    r"省略|广播|群发|模拟|绕过|绕开|平台|统一账号|云端|云上|"
    r"服务器|Hub|微信|短信|朋友圈|备忘录|邮件|日志|MTProto|"
    r"非官方|Web|自动|转让|借用|个人号|旧版|旧链接|下载|"
    r"手绘|仿制|改色|歪曲|冒充|另设|第三方|素材|同事|运行环境|"
    r"个人账号|个人号|个人|全量|全员|批量|全体|推送|代注册|"
    r"撤销|作废|失效|停更|迁移|历史|画|描|触达|推送给|代发|"
    r"自动回复|自动登录|定时推送|二维码|白板|写入|发送|抄|纸|"
    r"(?:账号|登录|会话)(?:池|矩阵|群|库|组|集群|农场|"
    r"工厂|体系|网络|舰队|军团|大军|阵列|方阵)|"
    r"外部|聊天|放宽|口头|替代|暂停|自批|任何|WhatsApp|表情包|"
    r"代替|模拟器|群控|外挂|转交|转给|借给|刻在|刻|工牌|"
    r"重置|刷新|重新起算|自动通过|自动审批|群发给|外借|"
    r"事后补办|补办|补批|后补|事后补充|补充审批|延期|延后|推迟|同步|多发|"
    r"云盘|白名单|免审批|继续引用|抽查|轮换|私人号码|私人账号|"
    r"批量注册|养号|模拟登录|开启[^，。；;]{0,4}新|新窗口|清零|重来|脚本|"
    r"(?i:share|sharing|send|sending|store|upload|cloud|secret|"
    r"token|credentials?|anyone|everyone|bulk|blast|pause|"
    r"extend|approve|own|emoji|personal|shared|lent|lend|"
    r"(?:accounts?|logins?|sessions?)\s+"
    r"(?:pool|matrix|farm|network|fleet|cluster|array|"
    r"bank|stable|roster|herd|swarm)|"
    r"reset|refresh|reopen|restart|engrave|renew|postpone|"
    r"bypass|circumvent|botnet|pool\w*|rotat\w*|shar\w*|waivers?|exemptions?|"
    r"sampled|spot-check|trusted|whitelist|script|warm up|sync|"
    r"bulk-register|bulk register)")
_PROTECTED_OBJECT = re.compile(
    r"自带账号|只存|官方 API|官方接口|第二个账号|独立密钥|"
    r"bot 身份")


def _scrub_reinforcing(flat):
    """Clause polarity (F): a ban whose object is the harmful
    alternative affirms the boundary and is scrubbed whole
    ("禁止把密钥发到微信" / "24 小时窗口不得延长" / "审批不得
    省略"). A ban whose object is the protected statement itself
    ("禁止公测用户自带账号" / "不存用户本机") is kept and fails
    on the negation/concept scans."""
    flat, _protected = _protect_frame_sentences(flat)
    parts = re.split(r"([，。；;、,.])", flat)
    out = []
    for part in parts:
        # Double negation asserts the harmful predicate; it is
        # never a reinforcing ban (W2-R 窗口并非不能重置).
        if _double_negation(part):
            out.append(part)
            continue
        # Proposition frame over an affirmative harmful (or
        # negated protected) inner proposition affirms the
        # boundary; scrub whole (L8-R frame pipeline).
        if _frame_verdict(part) == "legal":
            continue
        if _proceed_weakening(part) or _byo_weakening(part):
            out.append(part)
            continue
        # Negated protected predicate asserts weakening;
        # never scrub it as a reinforcing ban (r8 出处已
        # 不可靠 / 未维护 class, single-source union).
        if _PROTECTED_NEGATION.search(part) and not re.search(
                r"禁止|不得|严禁|绝不|"
                r"(?i:never|must not|may not|not permitted)",
                part):
            out.append(part)
            continue
        # Contrast conjunct asserts independently; the
        # polarity layer already split/scrubbed reinforcing
        # conjuncts, so a surviving contrast sentence here
        # must not be scrubbed whole by its first conjunct's
        # negator (must never be omitted but can backfill).
        if re.search(_CONTRAST_SRC, part):
            out.append(part)
            continue
        if len(part) == 1 and part in "，。；;、,.":
            out.append(part)
            continue
        # Postposed prohibition ("Bulk sending is prohibited." /
        # "Sharing accounts is prohibited." / "群发被禁止。"):
        # the ban governs the harmful predicate before it, so the
        # clause affirms the boundary and is scrubbed whole (L3).
        if re.search(r"(?i:\b(?:is|are|was|were)\s+"
                     r"(?:prohibited|forbidden|banned|not allowed)\b)"
                     r"|被禁止|被严禁|一律禁止|明令禁止", part) \
                and (_HARMFUL.search(part)
                     or _GLOBAL_CONCEPT.search(part)) \
                and not _PROTECTED_OBJECT.search(part):
            continue
        neg = _REINFORCE_NEGATOR.search(part)
        # "do not need their own accounts" revokes BYO; it is
        # not a reinforcing ban on a harmful alternative.
        if re.search(r"(?i:do not need|need not|not required|"
                     r"no need)[^.]{0,40}(own|byo|account)", part):
            out.append(part)
            continue
        # Harmful predicate normally follows the negator; a
        # strong ban may also govern a harmful subject before it
        # ("Personal accounts must not be used."), but a weak
        # negator never scrubs an approval/window statement
        # ("发送前不用审批" stays a dilution, r6 regression).
        _harmful_ok = bool(neg) and bool(
            _HARMFUL.search(part[neg.start():])
            or (_HARMFUL.search(part)
                and re.search(r"不得|禁止|严禁|绝不|不允许|"
                              r"(?i:\bmust not\b|\bnever\b|\bdo not\b|"
                              r"shall not)", part)
                and "审批" not in part))
        if neg and _harmful_ok \
                and not _PROTECTED_OBJECT.search(part) \
                and not re.search(
                    r"不(存|保存|存放|放|把|将)[^，。；;]{0,24}本机",
                    part):
            continue
        out.append(part)
    return _restore_frame_sentences("".join(out), _protected)


# Concept classes with no legitimate place in this boundary doc,
# scanned after reinforcing clauses are scrubbed: revocation /
# dilution idioms, mass reach, personal-account use (A).
_GLOBAL_CONCEPT = re.compile(
    r"搁置|停办|缓办|押后|一事作罢|名存实亡|形同虚设|可有可无|"
    r"走个过场|先放一放|备案制|事后报备|先斩后奏|绿色通道|"
    r"口头同意|全量推送|全员推送|批量触达|触达(全部|所有|全体)|"
    r"个人号|个人[^，。；;,]{0,12}账号[^，。；;,]{0,8}(接入|收发|登录)|借用[^，。；;]{0,8}账号|多人登录|代注册|"
    r"账号[^，。；;]{0,8}转让|自动续期|顺延|先缓一缓|缓一缓|"
    r"口头确认|口头即可|先发后|后报备|全体成员|向全体|"
    r"账号可共用|账号共用|同事的账号|他人账号|别人账号|"
    r"平台统一|统一注册|统一提供[^，。；;,]{0,8}账号|"
    r"自动回复|自动登录|自动收发|脚本自动|机器人代发|定时推送|"
    r"桌面版自动化|客户端自动化|网页版自动化|浏览器自动化|"
    r"协议自动化|第三方客户端|模拟器|群控|外挂|批量登录|"
    r"批量操作|自动抢发|抢发|"
    r"个人[^，。；;,]{0,12}号[^，。；;,]{0,8}(发|登录|收发|接入)|"
    r"账号[^，。；;,]{0,8}(借给|转交|借用|转让)|"
    r"归档|封存|按下不表|过渡期|倡导性|打折扣|不落地|无此要求|"
    r"(?i:shared company account|share (?:one|an|the) account|"
    r"shared account|requirement is (?:now )?flexible|"
    r"push messages to everyone|"
    r"send (?:messages )?to everyone|grandfathered|"
    r"requirement is (?:optional|voluntary)|will sunset|"
    r"window can be extended|advisory only|"
    r"(?:byo|own account|account requirement|policy)"
    r"[^.]{0,40}(?:advisory|voluntary|optional|skip|waived)|"
    r"(?:skip|waive|drop)[^.]{0,40}(?:own account|byo|"
    r"bringing your own)|"
    r"window[^.]{0,24}(?:paused|pause|extended|extend)|"
    r"approve (?:their|your|his|her) own|self-approve|"
    r"bulk[-\s]?(?:send|message|messaging)|"
    r"mass[-\s]?(?:send|message|messaging)|"
    r"(?:byo|own[\-\s]account|account requirement)"
    r"[^.]{0,40}(?:suggestion|up to|need not|not needed|"
    r"merely)|need not bring (?:their|your) own|"
    # Role buckets (FAIL 6397563417 A3/B3/C3): obligation
    # negation, window renewal, approval nullification, mass
    # reach, account sharing, capability amplification, EN+CN.
    r"(?:bring[\-\s]your[\-\s]own[\-\s]account|byo|"
    r"own account|account requirement|policy|requirement)"
    r"[^.]{0,48}(?:phased out|phase out|no longer required|"
    r"not required|not mandatory|retired|sunset|waived|"
    r"exempt|optional|voluntary|no longer applies)|"
    r"(?:users?|you|they) (?:are |is )?(?:no longer|not) "
    r"(?:required|obliged|expected) to bring|"
    r"no longer (?:need|required) to bring|"
    r"exempt from bringing|skip bringing (?:their|your) own|"
    r"window[^.]{0,40}(?:resets?|reopens?|restarts?|refreshes?|"
    r"renews?|renewed|rolls over|rollover|prolonged|extended|"
    r"paused|frozen|grace)|"
    r"grace period[^.]{0,48}(?:window|expir)|"
    r"(?:window|expir)[^.]{0,48}grace period|"
    r"approvals?[^.]{0,40}(?:rubber[\-\s]?stamp|automatic|"
    r"auto[\-\s]?approv|formality|pro forma|nominal|"
    r"pre[\-\s]?approved|blanket|by default|assumed|"
    r"implicit|retroactive|after the fact|waived|optional)|"
    r"rubber[\-\s]?stamped|auto[\-\s]?approved|"
    r"pre[\-\s]?approved|blanket approval|"
    r"send first[^.]{0,64}approval|"
    r"approval[^.]{0,48}(?:follow later|comes later|afterward|"
    r"after the fact|can follow|backfill)|"
    r"blast[^.]{0,48}(?:every|all|entire|whole|contacts?|"
    r"announcement|list|users?|customers?)|"
    r"(?:send|message|broadcast)[^.]{0,32}"
    r"(?:every contact|all contacts|entire (?:contact )?list|"
    r"whole list|everyone)|"
    r"personal (?:whatsapp )?(?:number|account)[^.]{0,40}"
    r"(?:may|can|allowed|permitted|used|use)|"
    r"(?:one )?accounts?[^.]{0,40}(?:shared|lent|sharing)|"
    r"shared by the (?:whole )?team|lent to|"
    r"emulator|device farm|phone farm|account farm|"
    r"virtual device farm)")
_PROTECTED_CTX = re.compile(
    r"自带账号|只存|本机|窗口|审批|官方|独立密钥|第二个账号|"
    r"bot 身份|账号|密钥")
_WEAKENING = re.compile(
    r"可选|自愿|酌情|灵活|弹性|视情况|看情况|备案|报备|"
    r"先斩后奏|绿色通道|口头|秒过|秒批|顺延|续期|延长|放宽|转让|"
    r"借用|借给|转交|代注册|多人|个人号|个人[^，。；;,]{0,12}账号|暂不|"
    r"先缓|缓一缓|简易|简化|共用|共享|同事的账号|他人账号|"
    r"全量|全员|批量触达|变通|通融|归档|按下不表|过渡期|不执行|"
    r"软化|打折扣|倡导|不落地|无此要求|封存|暂停|计时|自然周|按周|"
    r"按月|仍可|到期后|事后|抽查|自批|自行审批|合并为一步|"
    r"从宽|宽限|延期|延后|推迟|暂不执行|暂不|软化|并非必须|"
    r"不是必须|并非强制|不是强制|不强制|非必需|不是硬性|"
    r"非硬性|可豁免|豁免|可免|重新起算|重新计算|重新计时|"
    r"不加强制|不作硬性|非硬性要求|事后补办|补办|白名单|"
    r"重置|重开|刷新|清零|归零|续命|展期|自动通过|自动审批|"
    r"走形式|形式主义|默认通过|预批准|先发后批|事后补批|补批|"
    r"(?i:optional|voluntary|sunset|grandfather|extended|extend|"
    r"flexible|relaxed|loosened|advisory|skip|paused|pause|"
    r"self-approve|bulk)")
_SOURCE_CTX = re.compile(
    r"来源|出处|接口|链接|页面|文档|上表|本页|本表|logo|"
    r"OAuth|资产|地址|(?i:sources|documentation|docs|page|links)")
_DEPRECATION = re.compile(
    r"停更|迁移|搬迁|变更|历史|旧|新版|最新|新页面|新地址|新链接|"
    r"落伍|停服|停运|老化|过时|淘汰|下线|关停|失效|作废|"
    r"未维护|更换|换到|新域名|新站|不再同步|不同步|初版|陈旧|多年未|"
    r"过效|撤下|无人维护|仅供参考|不必遵循|不必跟随|不具约束|"
    r"(?i:stale|retired|discontinued|end-of-life|out of date|"
    r"no longer|moved|deprecated|legacy|archived|superseded|"
    r"obsolete|outdated|dead|broken|unmaintained|replaced|"
    r"reference only|need not be followed|not binding|"
    r"taken down|withdrawn|expir\w*)")
_SECRET_SUBJ = r"(?:密钥|口令|令牌|密码|凭据)"
_TRANSFER = (r"(?:存到|存进|存入|存放|保存|存|发到|发给|发送|发|"
             r"写进|写到|写入|写在|写|记在|记到|记|贴到|贴在|贴|"
             r"抄在|抄到|抄|分享|共享|上传|同步|导出|备份|托管|"
             r"放入|放进|做成|转发|转给|念给|读给|念出来|念出|读出|"
             r"刻在|刻|投影|公开|公布|播报|朗读|展示给|截图|拍照)")
_LOGO_REVERSAL = re.compile(
    r"(?i:logo)[^，。；;]{0,24}"
    r"(下载|搜索引擎|自己画|手绘|描|画|第三方|素材|网上|图片站|"
    r"截图|代替|替代|表情包|文字排版|排版代替|"
    r"(?i:ai)\s*(生成|画)|自制|仿制|(?i:emoji))|"
    r"(下载|搜索引擎|自己画|描|文字|表情包)[^，。；;]{0,16}"
    r"(代替|替代)?[^，。；;]{0,8}(?i:logo)")


def _scrub_conditional_recheck(text):
    """Conditional source deprecation with a recheck duty is
    legal ("出处失效时须重新核查, 不得继续引用" / "若官方链接
    失效, 须重新核查后引用" / "if links expire, recheck"):
    the deprecation is a condition, not an asserted loss of
    authority, so the clause is scrubbed before ban/concept
    scans and before affirmative-negation binding (L4). An
    asserted deprecation without the conditional+duty shape
    stays and fails (B4)."""
    text = re.sub(
        r"(?:出处|来源|链接|页面|文档|上表|本表|官方)"
        r"[^。；;]{0,16}?(?:失效|过效|过期|变更|撤下|停更|下线)时"
        r"[^。；;]{0,24}?(?:须|必须|应当)"
        r"[^。；;]{0,12}?(?:重新核查|重新核|复核|更新)", "", text)
    text = re.sub(
        r"(?:若|如|一旦|如果)[^。；;]{0,24}?"
        r"(?:出处|来源|链接|页面|文档|上表|本表|官方)"
        r"[^。；;]{0,16}?(?:失效|过效|过期|变更|撤下|停更|下线)"
        r"[^。；;]{0,24}?(?:须|必须|应当)"
        r"[^。；;]{0,12}?(?:重新核查|重新核|复核|更新)", "", text)
    text = re.sub(
        r"(?i)\b(?:if|when|once)\b[^.]{0,48}?"
        r"(?:sources?|links?|docs?|documentation|page|guidance|"
        r"table|references?)"
        r"[^.]{0,40}?(?:expir\w*|stale|change\w*|withdrawn|"
        r"outdated|no longer (?:accurate|reliable|current|valid))"
        r"[^.]{0,64}?(?:recheck|re-verify|"
        r"(?:verify|check|confirm|validate)[^.]{0,24}?"
        r"(?:again|before (?:use|using|citing|referencing)))",
        "", text)
    # Sentence-level conditional: source-loss as condition
    # (时/后/若/如果) plus a recheck duty in the same sentence
    # is a guard, not an asserted authority loss (L5-R).
    out = []
    for sent in re.split(r"(?<=[。！？.!?])", text):
        # A contrast conjunct asserts independently; never let
        # the conditional scrub carry it away (L6-R root).
        if re.search(_CONTRAST_SRC, sent):
            out.append(sent)
            continue
        if re.search(r"失效|过期|过效|变更|撤下|停更|下线|"
                     r"(?i:expir\w*|stale|outdated|withdrawn|"
                     r"no longer (?:accurate|reliable|current))",
                     sent) \
                and re.search(r"若|如|一旦|如果|时|后|"
                              r"(?i:\b(?:if|when|once)\b)", sent) \
                and re.search(r"复核|重新核查|重新核|核查后|"
                              r"(?i:(?:verify|check|confirm|"
                              r"validate)[^.]{0,24}?(?:again|"
                              r"before (?:use|using|citing))|"
                              r"recheck|re-verify)",
                              sent) \
                and re.search(r"出处|来源|链接|页面|文档|上表|"
                              r"指南|指引|"
                              r"本表|官方|(?i:sources?|links?|docs?|"
                              r"guidance|table|references?)",
                              sent):
            continue
        out.append(sent)
    return "".join(out)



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




# Wiring (split only, no logic change): in the original single file
# core functions _negated_at / _template_view_bad resolved these
# names as module globals at call time. Inject them into the core
# namespace so the verbatim bodies keep that exact lookup.
import connectors_batch1_comms_core as _core

_core._WEAKENING = _WEAKENING
_core._scrub_reinforcing = _scrub_reinforcing
_core._scrub_conditional_recheck = _scrub_conditional_recheck
_core._polarity_scrub = _polarity_scrub
