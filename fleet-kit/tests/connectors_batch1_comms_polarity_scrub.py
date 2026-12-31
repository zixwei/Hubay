"""Reinforcing/conditional scrub layer for the batch-1 comms
semantic guard. Move-only split from
connectors_batch1_comms_polarity.py; logic unchanged.
Import via the polarity facade, which injects the final
(widened) globals into this module before any call.
"""
import re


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
