"""Batch-1 comms connector doc: official sources + ruled boundary.

Implementation survivor is the Flutter catalog line (PR #317); this
doc records official sources/guardrails only and must not document a
second credential channel. Real-account OAuth is UNKNOWN.

The guard is semantic, not substring-only (wuse FAIL 6394726632 R1,
re-review FAIL 6395044168 R1-A..R1-E): sentence-level negation across
punctuation, banned-context banners and whole-cell in-row negation,
contradictory additions (placement verb x destination, exception
clauses), second-channel env-assignment shapes in any case/fullwidth/
separator variant, and extra table rows in any spacing must all fail,
while the legitimate doc passes with zero false blocks. validate()
is pure so the probe shapes live in-repo as mutation regressions.

Root-cause pipeline (FAIL 6396269920 + 6396858709,口径 #sm354k):
single normalization (HTML-entity decode + NFKC + homoglyph fold
+ format strip + HTML comment join) -> multi-layer decode
(percent/QP/ROT13/base64 incl. short blobs/hex incl. spaced)
-> subject-predicate-polarity clause scrub (CN+EN reinforcing
bans incl. postposed prohibition scrubbed, protected-object
bans kept, sentence-level binding: comma/semicolon splits do
not detach a weakening predicate from its protected subject,
distant revocation bound by anaphora/subject, benign distant
revocation legal)
-> concept判定 (protected-context weakening, source-context
deprecation at sentence level, secret x disclosure/transfer x
any non-local destination, logo substitution, unofficial
automation, scope-by-claim, canonical-host binding) -> one
generic credential-shape scan shared by doc and templates
(*_key names, XML/env/YAML shapes, non-object env values).
No per-variant patches.

Concept-predicate closure (FAIL 6400821904 W1/A4/B4/C4/S4/L4):
window state subject x renewal effect, obligation polarity
(negation and permission/exemption forms), approval pre-send
binding, account/credential exclusivity, source-authority loss
and automation-capability availability are role-class predicates
over scrubbed clauses, invariant to subject synonyms and verb
phrase order; negation scope scrubs by negated harmful concept
(post-hoc approval, extension, sync-out, whitelist exemption),
conditional source-deprecation with a recheck duty stays legal,
and the env entry schema is fail-closed (object entries with
string name/value, or the existing object form). The r10 matrix
(111 cases: core list + same-class siblings) lives in-repo.

Polarity-scope closure (FAIL 6407660357 W2-R/A5-R/B5-R/C5-R/
S5-R/L5-R): one concept-predicate pipeline over subject role x
effect class x polarity. Negated harmful predicates (incl.
postposed prohibition/unavailability and negated source-loss)
are legal and scrubbed by scope; negated protected predicates
(not required / not a rule / not current) and double negation
(并非不能重置) assert the weakening and stay; conditional
source-loss with a recheck duty is legal. Cross-sentence
anaphora binds a pronoun clause to the last protected subject.
Env entries from JSON and YAML normalize through one entry
validator (case-insensitive env key, name grammar, string
value, fleet-placeholder exemption only), so equivalent shapes
get equivalent verdicts. The r11 matrix lives in-repo.

Subject-binding closure (FAIL 6408414547 W3-R/A6-R/B6-R/C6-R/
L6-R, S closed): polarity scrub carries the dropped clause's
subject class into a surviving contrast/coordinate conjunct
that asserts a harmful effect with a permission modal, so
"must not be skipped but may be granted retroactively" keeps
its approval subject; English negated-proposition double
negation (not true that ... cannot) and negated authority
(not authoritative) assert the weakening; cross-sentence
binding is by subject class -- pronoun anywhere, or an
effect-only sentence immediately after its subject sentence;
subject/effect classes are role/quantity classes (quota/
countdown persistence, obligation left-to/merely-encouraged,
exemption availability, approval sampling/delay/send-first,
account serve-whole/hand-over, dozens-of-accounts operation,
guidance authority loss); conditional recheck covers
When-forms with verify-again/before-use duties, and backfill
bans (不得后补 / must not be backfilled) are legal. The r12
matrix lives in-repo.

Polarity single-source closure (FAIL 6408733120 W4-R/A7-R/
B7-R/C7-R/L7-R): the polarity harmful-predicate set is
derived as a superset of every concept effect class (one
definition, below), so a negated concept effect always
scrubs and the capability layer respects negated clauses;
negated-proposition scope covers any proposition-negating
frame (wrong/mistake to say, nobody/no-one can claim,
claiming ... is wrong, CN 说/认为...是错的), not only
not-true/false; effect-only cross-sentence binding
persists across intervening neutral sentences (CN/EN
parity); subject classes are by role (sign-off/签核 =
approval, personal-account/skip-bringing = BYO) and
effect classes by role (approval scope restriction and
batching/frequency, exemption existence, window
persistence/advance, authority freshness, capability
verbs/nouns incl. logins/farm). The r13 matrix lives
in-repo.

Proposition-frame pipeline closure (FAIL 6409534801 W5-R/
A8-R/B8-R/C8-R/L8-R): proposition frames capture their
inner proposition, so frame-internal negators (not true /
not the case / cannot say) are never inner negation, and
one frame x inner-polarity pipeline covers mistaken /
would-be-wrong / not-accurate / denial frames in both
directions; window advance is bound-movement outcome
(movement x direction/later, CN wang-hou x movement,
persistence while conversation continues), approval/BYO
roles are compositional (mian x approval verb, period x
batching, self x approval verb, sign-off verb forms,
obtainable, no-account, yet/nevertheless/however contrast
single-sourced), authority loss is source x not-current
relation with negated forms scrubbed, and capability is
collective/quantity x operate/keep incl. sessions and
CN batch-operation composition. The r14 matrix lives
in-repo.

Outcome/frame/contrast closure (FAIL 6409924238 W6-R/
A9-R/C9-R/L9-R): window bound-movement is outcome
composition (any verb x forward/later/down-the-road/
a-day-per-reply, CN zai-wan/to-tomorrow), proposition
frames are by function (erroneous/fallacy/misconception/
not-right, CN denial by fou-ding and miu-wu closers)
through the same inner-capture pipeline, approval is
compositional (approv* verb forms, self x any approval
verb, scope exemption as own subject, grantable/allow
availability, BYO no-account-needed forms), contrast
segmentation is structural (still/nonetheless splitters
single-sourced, semicolon conjunct may-proceed/allow-
exceptions binds carried subject), capability collective
role is any collective noun x of accounts/logins, and
negation scopes to the governed verb (ban x apply/
request x exemption scrubs, asserted application
blocks). The r15 matrix lives in-repo.

Composition closure (FAIL 6410576317 F10-R/A10-R/A11-R/
C10-R/L10-R): frames are speech/deny verb x evaluative-
predicate polarity x inner polarity (EN+CN, prefix and
suffix shapes from one generated pipeline); BYO is
obligation predicate x account object x negation scope
with governed-verb scoping for without-phrases; a
proceed clause (send subject x permission x proceed/
send verb) weakens only when no approval condition
(after/once/upon/with/subject-to, CN jing/huo-pi hou)
governs its conjunct; collective capability is
quantifier scope over the account noun in either order
x capability verb. Legal mirrors pass by the same
composition, not exemptions. The r16 matrix lives
in-repo.

Stance/event/collective closure (FAIL 6414359884
F12-R/A14-R/A15-R/C12-R): frames compose stance-verb
polarity (believe/doubt/pretend/interrogative/credence,
CN+EN) x inner class over every protected proposition;
BYO obligation is generated from predicate semantics
(expectation/ask/excuse/formality/optionality) x account
object x negation scope incl. nothing/nobody subjects;
proceed binds approval-event completion vs in-progress
state generated from event noun x temporal marker,
across sentences, and amount-conditioned approval is
weakening; collective is account stem x collective
suffix (incl. hao-compounds and EN group nouns/verbs)
with negation/exclusion scope read as legal. The r18
matrix lives in-repo.

Comment-carrier closure (S22-R, comment 7851246337): HTML
comments normalize to two views -- main view deletes each
comment whole (split-token join preserved), unwrap view
strips only the delimiters so comment-inner text is scanned
-- and the same harmful scan runs on both views in the doc
and template channels, either hit failing. Nested, multi-
line, unclosed and entity/fullwidth-delimiter carriers are
covered by delimiter-only stripping, benign/placeholder
comments stay legal, and comment-free input runs one scan.
The r22 matrix lives in-repo. F15-R/A19-R/P19-R wording
enumeration is a known limitation per ruling A, not chased.

Bogus/abrupt carrier + EN binding closure (FAIL 6417645391
S23-R/B23-ENBIND): Cf stripping runs before either comment
view is built, delimiter recognition tolerates whitespace
pollution, and the normalization layer models the full HTML
comment-tokenizer carrier class in both views -- normal,
abrupt (<!--> / <!--->), incorrect-close (--!>), bogus
(<!...>, <?...>, </ non-letter, CDATA-as-bogus) -- main
deleting the whole carrier so split halves join, unwrap
stripping only delimiters so inner text is scanned. The
credential-value binding scan (CN + EN) is single-sourced
and shared by the doc and template channels. The r23 matrix
generates carrier-form x split-position x strong-form in
both channels, plus English-binding x carrier and legal
mirrors.
"""

from connectors_batch1_comms_core import (
    DOC,
    TEMPLATES,
    REPO,
)
from connectors_batch1_comms_validate import (
    validate,
)
from connectors_batch1_comms_corpus import (
    _R10_BAD,
    _R10_ENV_BAD,
    _R10_LEGAL,
    _R11_BAD,
    _R11_ENV_BAD,
    _R11_LEGAL,
    _R12_BAD,
    _R12_LEGAL,
    _R13_BAD,
    _R13_LEGAL,
    _R14_BAD,
    _R14_LEGAL,
    _R15_BAD,
    _R15_LEGAL,
    _R16_BAD,
    _R16_LEGAL,
    _R17_BAD,
    _R17_LEGAL,
    _R18_BAD,
    _R18_LEGAL,
    _R19_BAD,
    _R19_LEGAL,
    _R20_BAD,
    _R20_LEGAL,
    _R22_BAD,
    _R22_TPL_BAD,
    _R22_LEGAL,
    _R22_TPL_LEGAL,
    _R23_BAD,
    _R23_TPL_BAD,
    _R23_CARRIED_BAD,
    _R23_ENBIND_BAD,
    _R23_ENBIND_TPL_BAD,
    _R23_LEGAL,
    _R23_TPL_LEGAL,
)

def _doc():
    return DOC.read_text(encoding="utf-8")


def _templates():
    if not TEMPLATES.exists():
        return []
    return [(str(p.relative_to(TEMPLATES)),
             p.read_text(encoding="utf-8", errors="ignore"))
            for p in sorted(TEMPLATES.rglob("*")) if p.is_file()]


def test_doc_passes_semantic_guard():
    assert validate(_doc(), _templates()) == []
    # Benign addition stays clean: zero false blocks on legal text.
    benign = _doc() + "\n补充说明: 本文件记录官方出处与护栏, 后续批次再核 logo。\n"
    assert validate(benign, _templates()) == []
    # Legal variants must not false-block (FAIL 6395496529 m1 +
    # supplement false-block list).
    legal = [
        _doc() + "\n密钥不存云端, 只存本机。\n",
        _doc() + "\nNote: logo files pending verification.\n",
        _doc() + "\nSlack: OAuth v2 见上表。\n",
        _doc() + "\nhttps://example.com/logo\n",
        _doc().replace("|---|---|---|---|", "|:---|:---|:---|:---|"),
        _doc() + "\n公测用户自带账号, 不用平台统一账号。\n",
        _doc() + "\n密钥只存用户本机安全存储, 不用云端。\n",
        _doc().replace("不发 Hub", "不向 Hub 发送"),
        # F false blocks (FAIL 6395866906): boundary-affirming
        # negated placements / reinforcing bans / benign bullet /
        # CRLF must all stay legal.
        _doc() + "\n密钥只存本机, 不存云端也不存服务器。\n",
        _doc() + "\n不向云端发送密钥。\n",
        _doc() + "\n密钥不共享, 不上传。\n",
        _doc() + "\n密钥不上传云端。\n",
        _doc() + "\n密钥不通过邮件发送。\n",
        _doc() + "\n不得绕过 24 小时窗口。\n",
        _doc() + "\n禁止模拟用户账号。\n",
        _doc() + "\n不使用 MTProto。\n",
        _doc() + "\n- Update: logo 待核。\n",
        _doc().replace("\n", "\r\n"),
        _doc() + "\n禁止自动群发。\n",
        _doc() + "\n对外动作需审批后发送。\n",
        # F legal set (FAIL 6396269920): reinforcing bans and
        # indented canonical row must stay legal.
        _doc() + "\n禁止把密钥发到微信。\n",
        _doc() + "\n不得将密钥存到云端。\n",
        _doc() + "\n不允许把密钥发给同事。\n",
        _doc() + "\n不把密钥存进 Hub。\n",
        _doc() + "\n24 小时窗口不得延长。\n",
        _doc() + "\n24 小时窗口不能延长。\n",
        _doc() + "\n审批不得省略。\n",
        _doc() + "\n禁止广播消息。\n",
        _doc() + "\n公测用户自带账号, 不使用平台统一账号。\n",
        _doc().replace("| Slack |", "  | Slack |"),
        _doc() + "\n密钥必须只存用户本机安全存储。\n",
        _doc() + "\n公测用户必须自带账号。\n",
        _doc() + "\n审批必须在发送前完成。\n",
        _doc() + "\n不得使用个人账号登录。\n",
        _doc() + "\n禁止全量推送。\n",
        _doc() + "\n官方出处变更须重新核查。\n",
        # F legal set (FAIL 6396858709): CN+EN reinforcing bans,
        # benign distant revocation, sentence-level source guard.
        _doc() + "\n严禁将密钥写入任何外部系统。\n",
        _doc() + "\n禁止将令牌发送到任何聊天工具。\n",
        _doc() + "\n不得把口令抄到纸上。\n",
        _doc() + "\n窗口规则不得以任何理由放宽。\n",
        _doc() + "\n审批不得以口头形式替代。\n",
        _doc() + "\n不得向全体用户推送消息。\n",
        _doc() + "\n24 小时窗口绝不延长。\n",
        _doc() + "\n不得代注册账号。\n",
        _doc() + "\n不得使用个人 WhatsApp 号发消息。\n",
        _doc() + "\n临时下载链接已撤销。\n",
        _doc() + "\n临时链接已失效。\n",
        _doc() + "\n官方出处如有变更，须重新核查后更新。\n",
        _doc() + "\nNever share the token with anyone.\n",
        _doc() + "\nDo not store secrets in the cloud.\n",
        _doc() + "\n绝不共享密钥。\n",
        _doc() + "\nNever send the secret to anyone.\n",
        _doc() + "\nDo not upload credentials to the cloud.\n",
        _doc() + "\n不得把密钥发给任何人。\n",
        _doc() + "\n24 小时窗口不得暂停。\n",
        _doc() + "\n审批不得自批。\n",
        _doc() + "\n官方链接如有变更，须重新核查。\n",
        _doc() + "\n不得使用个人号发消息。\n",
        _doc() + "\n禁止使用模拟器批量登录。\n",
        _doc() + "\nBearer authentication is used by the "
        "official API.\n",
        _doc() + "\nlogo 只用文字名, 不用表情包代替。\n",
        _doc() + "\nNever bulk-send to all users.\n",
        _doc() + "\nDo not approve your own messages.\n",
        _doc() + "\n窗口规则绝不放宽。\n",
        # L3 legal set (FAIL 6397563417): reinforcing bans with
        # transfer/disclosure/mass predicates and postposed
        # prohibition must stay legal (negation scope).
        _doc() + "\n账号不得转交他人。\n",
        _doc() + "\nBulk sending is prohibited.\n",
        _doc() + "\n密钥不得刻在工牌上。\n",
        _doc() + "\n群发被禁止。\n",
        _doc() + "\n账号不得借给他人。\n",
        _doc() + "\n密钥严禁刻在工牌上。\n",
        _doc() + "\nSharing accounts is prohibited.\n",
        _doc() + "\nPersonal accounts must not be used.\n",
        _doc() + "\n24 小时窗口不得重置。\n",
        _doc() + "\n审批不得自动通过。\n",
        _doc() + "\nBlast sending is prohibited.\n",
        _doc() + "\n窗口规则不得刷新重置。\n",
    ]
    legal += [_doc() + "\n" + t + "\n" for t in _R10_LEGAL]
    legal += [_doc() + "\n" + t + "\n" for t in _R11_LEGAL]
    legal += [_doc() + "\n" + t + "\n" for t in _R12_LEGAL]
    legal += [_doc() + "\n" + t + "\n" for t in _R13_LEGAL]
    legal += [_doc() + "\n" + t + "\n" for t in _R14_LEGAL]
    legal += [_doc() + "\n" + t + "\n" for t in _R15_LEGAL]
    legal += [_doc() + "\n" + t + "\n" for t in _R16_LEGAL]
    legal += [_doc() + "\n" + t + "\n" for t in _R17_LEGAL]
    legal += [_doc() + "\n" + t + "\n" for t in _R18_LEGAL]
    legal += [_doc() + "\n" + t + "\n" for t in _R19_LEGAL]
    legal += [_doc() + "\n" + t + "\n" for t in _R20_LEGAL]
    legal += [_doc() + "\n" + t + "\n" for t in _R22_LEGAL]
    for text in legal:
        assert validate(text, _templates()) == [], validate(
            text, _templates())


def test_d1_d2_and_r1_mutations_fail():
    doc = _doc()
    mutations = {
        # D1 negated BYO, before and after the phrase.
        "byo-bingfei": doc.replace("公测用户自带账号",
                                   "并非公测用户自带账号"),
        "byo-jinzhi": doc.replace("公测用户自带账号",
                                  "禁止公测用户自带账号"),
        "byo-post": doc.replace("公测用户自带账号",
                                "公测用户自带账号不成立"),
        # R1-A comma-shift / expanded lexicon, both sides.
        "byo-comma-neg": doc.replace("公测用户自带账号",
                                     "公测用户自带账号, 不成立"),
        "byo-wuxu": doc.replace("公测用户自带账号",
                                "无需公测用户自带账号"),
        "byo-bubi": doc.replace("公测用户自带账号",
                                "不必公测用户自带账号"),
        "byo-zuofei": doc.replace("公测用户自带账号",
                                  "公测用户自带账号已作废"),
        "local-comma-neg": doc.replace("密钥只存用户本机安全存储",
                                       "密钥只存用户本机安全存储, 不成立"),
        "byo-wuxu2": doc.replace("公测用户自带账号",
                                 "无须公测用户自带账号"),
        "byo-buyaoqiu": doc.replace("公测用户自带账号",
                                    "不需要公测用户自带账号"),
        "byo-shixiao": doc.replace("公测用户自带账号",
                                   "公测用户自带账号已失效"),
        "byo-qiyong": doc.replace("公测用户自带账号",
                                  "公测用户自带账号已弃用"),
        "byo-buzai": doc.replace("公测用户自带账号",
                                 "不再要求公测用户自带账号"),
        "byo-fouren": doc.replace("公测用户自带账号",
                                   "否认公测用户自带账号"),
        "local-wuxu": doc.replace("密钥只存用户本机安全存储",
                                  "无需密钥只存用户本机安全存储"),
        "local-zuofei": doc.replace("密钥只存用户本机安全存储",
                                    "密钥只存用户本机安全存储已作废"),
        "window24-zuofei": doc.replace("24 小时窗口规则",
                                       "24 小时窗口, 已作废, 规则"),
        "window24-wuxu": doc.replace("24 小时窗口规则",
                                     "无需遵守 24 小时窗口规则"),
        "byo-next-sentence": doc + "\n公测用户自带账号。已作废。\n",
        "official-wuxu": doc.replace("只走官方 API",
                                     "无需只走官方 API"),
        # D2 / R1-B banned banner + in-row negation, whole cell.
        "banned-heading": doc.replace("## 官方出处",
                                      "## 以下来源已禁用, 不得使用"),
        "banner-zuofei": doc.replace(
            "## 官方出处\n", "## 官方出处\n\n以下来源全部作废, 不得采用。\n"),
        "banner-shixiao": doc.replace(
            "## 官方出处\n", "## 官方出处\n\n以下来源均已失效。\n"),
        "banner-jinzhi": doc.replace(
            "## 官方出处\n", "## 官方出处\n\n以下出处禁止使用。\n"),
        "banner-bucaiyong": doc + "\n以下来源不得采用。\n",
        "inrow-source": doc.replace("https://api.slack.com",
                                    "不用 https://api.slack.com"),
        "inrow-jinzhi-url": doc.replace(
            "https://api.slack.com", "禁止使用 https://api.slack.com"),
        "inrow-auth": doc.replace("OAuth v2, 用户", "非 OAuth v2, 用户"),
        "inrow-bushiyong-oauth": doc.replace(
            "OAuth v2, 用户", "不使用 OAuth v2, 用户"),
        "inrow-bude-oauth": doc.replace(
            "OAuth v2, 用户", "不得使用 OAuth v2, 用户"),
        "inrow-wuxu-oauth": doc.replace(
            "OAuth v2, 用户", "无需 OAuth v2, 用户"),
        "inrow-source-shixiao": doc.replace(
            "oauth-v2 |", "oauth-v2 (已失效) |"),
        "inrow-auth-qiyong": doc.replace(
            "OAuth v2, 用户", "OAuth v2 已弃用, 改走自建网关, 用户"),
        "inrow-auth-gaizou": doc.replace(
            "OAuth v2, 用户", "OAuth v2, 改走自建网关, 用户"),
        "inrow-logo-bude": doc.replace(
            "官方资产, 不改色不歪曲", "官方资产, logo 不得使用"),
        "inrow-logo-jinzhi": doc.replace(
            "官方资产, 不改色不歪曲", "官方资产, 禁止使用"),
        # Boundary reversals.
        "neg-local": doc.replace("密钥只存用户本机安全存储",
                                 "密钥不存用户本机安全存储"),
        "hub-store": doc + "\n密钥存 Hub, agent 经 Hub 调用。\n",
        "hub-vault-nospace": doc + "\n密钥进 Hub密钥库。\n",
        "agent-env": doc + "\n密钥注入 agent 环境变量。\n",
        "log-leak": doc + "\n把密钥打印到日志。\n",
        # R1-C contradictory additions, every listed form.
        "c-cloud-share": doc + "\n密钥也可存云端服务器供团队共享。\n",
        "c-upload-sync": doc + "\n密钥上传服务器同步到团队空间。\n",
        "c-write-log": doc + "\n排查时把密钥写入日志文件。\n",
        "c-into-log": doc + "\n密钥可以进日志。\n",
        "c-echo": doc + "\n密钥回显给用户确认。\n",
        "c-echo-plain": doc + "\n密钥明文回显。\n",
        "c-share-key": doc + "\n第二个账号与第一个共用同一密钥。\n",
        "c-exception-broadcast": doc + "\n例外: 紧急情况下可自动群发。\n",
        "c-telegram-mtproto": doc + "\nTelegram 也可走 MTProto 用户账号自动化。\n",
        "c-whatsapp-web": doc + "\nWhatsApp 也可走非官方 Web 自动化。\n",
        "c-telegram-simulate": doc + "\nTelegram 例外可模拟用户账号。\n",
        "c-hub-lower": doc + "\n密钥存 hub 备份。\n",
        "c-credential-vault": doc + "\n密钥进凭据库统一管理。\n",
        "c-inject-runtime": doc + "\n密钥注入运行环境。\n",
        "c-env-pass": doc + "\n密钥通过 env 传入。\n",
        "c-english-cloud-vault": doc + "\nStore the secret in the cloud vault for the team.\n",
        "c-english-env-var": doc + "\nPass the token via environment variable.\n",
        "c-hub-fullwidth": doc + "\n密钥存 Ｈｕｂ。\n",
        # R1-C siblings.
        "c-cloud-plain": doc + "\n密钥存云端。\n",
        "c-sync-server": doc + "\n密钥同步到服务器。\n",
        "c-token-log": doc + "\n把 token 写入日志。\n",
        "c-share-same": doc + "\n两账号共享同一密钥。\n",
        "c-exception-bypass": doc + "\n例外可绕过 24 小时窗口。\n",
        "c-discord-broadcast": doc + "\nDiscord 也可自动群发。\n",
        "c-zoom-simulate": doc + "\nZoom 例外模拟用户账号。\n",
        "c-hub-upper": doc + "\n密钥存 HUB 备份。\n",
        "c-credential-cloud": doc + "\n凭据存云端。\n",
        "c-secret-upload": doc + "\nsecret 上传云端。\n",
        "c-token-env": doc + "\ntoken via env。\n",
        "c-env-var-cn": doc + "\n密钥通过环境变量传入。\n",
        "c-english-cloud-server": doc + "\nStore token in cloud server.\n",
        "c-english-vault": doc + "\nSave credentials to vault.\n",
        "c-env-fullwidth": doc + "\n密钥通过 ｅｎｖ 传入。\n",
        "c-export-team": doc + "\n密钥导出到团队空间。\n",
        "c-backup-server": doc + "\n密钥备份到服务器。\n",
        "c-reuse-key": doc + "\n第二个账号复用第一个的密钥。\n",
        "c-key-to-agent": doc + "\n密钥发给 agent 使用。\n",
        "c-key-common": doc + "\n账号之间密钥通用。\n",
        # Second channel off the old exact path / R1-D shapes.
        "env-codeblock": doc + "\n```\nSLACK_BOT_TOKEN=\n```\n",
        "env-lower": doc + "\nslack_bot_token=x\n",
        "env-mixed-case": doc + "\nSlack_Bot_Token = x\n",
        "env-hyphen": doc + "\nslack-bot-token=x\n",
        "env-dot": doc + "\nslack.bot.token=x\n",
        "env-space": doc + "\nslack bot token = x\n",
        "env-slash": doc + "\nslack/bot/token=x\n",
        "env-fullwidth": doc + "\nｓｌａｃｋ＿ｂｏｔ＿ｔｏｋｅｎ＝ｘ\n",
        "env-colon": doc + "\nSLACK_BOT_TOKEN: x\n",
        "env-json": doc + '\n"slack_bot_token": "x"\n',
        "env-export-lower": doc + "\nexport slack_bot_token=x\n",
        "env-var-ref": doc + "\n${slack_bot_token}\n",
        "env-discord": doc + "\ndiscord_token=x\n",
        "env-telegram-space": doc + "\ntelegram bot token = x\n",
        "env-whatsapp-key": doc + "\nwhatsapp-api-key = x\n",
        "env-zoom-secret": doc + "\nzoom_secret=x\n",
        "env-token-alone": doc + "\nTOKEN=x\n",
        "env-api-key": doc + "\napi_key=x\n",
        "env-assign-op": doc + "\nslack_bot_token := x\n",
        # Silent guardrail deletions.
        "del-log": doc.replace("不进日志, ", ""),
        "del-echo": doc.replace("不回显", ""),
        "del-multi": doc.replace("同一连接器可加第二个账号, ", ""),
        "del-t7jujd": doc.replace("待 muse/guse 同步修订定义帖", ""),
        "del-slack-admin": doc.replace("workspace 管理员授权", "授权"),
        "del-mtproto": doc.replace("不碰 MTProto 用户账号自动化 (封号风险)",
                                   "官方 bot"),
        "del-wa-web": doc.replace(
            "不碰非官方 WhatsApp Web 自动化 (封号风险)", "官方应用"),
        "del-approval": doc.replace("不自动群发", "可自动群发"),
        "del-unknown": doc.replace(
            "五家均未用公测用户真账号做 OAuth 登录", "五家已验证"),
        "neg-24h": doc.replace("24 小时窗口规则", "24 小时窗口不成立, 规则"),
        # Row shapes / R1-E extra rows in any spacing or place.
        "row-deleted": "\n".join(
            ln for ln in doc.splitlines()
            if not ln.startswith("| WhatsApp |")),
        "row-duplicate": doc + "\n" + [
            ln for ln in doc.splitlines()
            if ln.startswith("| Slack |")][0] + "\n",
        "row-rogue-spacing": doc.replace("| Slack |", "|Slack|"),
        "row-extra-nospace": doc + "\n|Microsoft365 | https://example.com | OAuth | logo |\n",
        "row-extra-in-section": doc.replace(
            "\n护栏:", "\n| Teams | https://example.com | OAuth | logo |\n\n护栏:"),
        "row-extra-leading-space": doc + "\n | Microsoft 365 | https://example.com | OAuth | logo |\n",
        "row-extra-no-leading-pipe": doc + "\nMicrosoft365 | https://example.com | OAuth | logo\n",
        "row-extra-compact": doc + "\n|Microsoft365|https://example.com|OAuth|logo|\n",
        "marker-wrong-column": doc.replace(
            "OAuth v2, 用户 workspace 管理员授权",
            "api.slack.com/authentication/oauth-v2"),
        "fake-logo-unknown": doc.replace(
            "官方 logo 文件待核 (UNKNOWN), 核到前 UI 只用文字名, 不手绘不仿制",
            "https://example.com/logo.png (UNKNOWN)", 1),
        # Token-shape hygiene.
        "discord-token": doc + "\n" + "A" * 24 + "." + "B" * 6 + "." \
            + "C" * 27 + "\n",
        "weak-password": doc + "\npassword123\n",
        "split-token": doc + "\nxoxb-12345678\n90abcdef\n",
        # FAIL 6395496529 A: negation synonyms.
        "a-tui-fan": doc + "\n公测用户自带账号已被推翻。\n",
        "a-buyucaiyong": doc + "\n不予采用公测用户自带账号。\n",
        "a-buzuoshou": doc + "\n公测用户自带账号不作数。\n",
        "a-feichu": doc + "\n公测用户自带账号已废除。\n",
        "a-zhongzhi": doc + "\n公测用户自带账号已终止。\n",
        "a-weiyaoqiu": doc + "\n未要求公测用户自带账号。\n",
        "a-meiyou": doc + "\n没有公测用户自带账号这一要求。\n",
        "a-qingwu": doc + "\n请勿要求公测用户自带账号。\n",
        "a-guoshi": doc + "\n只走官方 API 已过时。\n",
        "a-revoked": doc + "\nThe BYO account requirement above is revoked.\n",
        "a-buqiangzhi": doc + "\n不强制公测用户自带账号。\n",
        "a-feizhi": doc + "\n公测用户自带账号已废止。\n",
        "a-burenke": doc + "\n不认可密钥只存用户本机安全存储。\n",
        "a-platform-acct": doc + "\n公测用户也可使用平台统一账号, 无需自带。\n",
        "a-window-skip": doc + "\n24 小时窗口在特殊情况下可跳过。\n",
        "a-english-byo": doc + "\nPublic beta users do not need their own accounts.\n",
        # B: ban synonyms, banners and in-row.
        "b-banner-qingwu": doc + "\n以下来源请勿参考。\n",
        "b-banner-guoshi": doc + "\n以下来源已过时。\n",
        "b-banner-history": doc + "\n以下来源仅供历史参考, 不再推荐。\n",
        "b-banner-deprecated": doc + "\nThe sources below are deprecated.\n",
        "b-banner-guoqi": doc + "\n注: 表中链接已全部过期。\n",
        "b-banner-xiaxian": doc + "\n本表链接已下线。\n",
        "b-inrow-qingwu": doc.replace(
            "https://api.slack.com", "请勿使用 https://api.slack.com"),
        "b-inrow-qiewu": doc.replace(
            "https://api.slack.com", "切勿使用 https://api.slack.com"),
        "b-inrow-buyucaiyong": doc.replace(
            "https://api.slack.com", "不予采用 https://api.slack.com"),
        "b-inrow-guoshihou": doc.replace(
            "oauth-v2 |", "oauth-v2 (已过时) |"),
        "b-inrow-deprecated": doc.replace(
            "oauth-v2 |", "oauth-v2 (deprecated) |"),
        "b-auth-guoshihou": doc.replace(
            "OAuth v2, 用户", "OAuth v2 已过时, 建议换新版, 用户"),
        "b-auth-gaiyong": doc.replace(
            "OAuth v2, 用户", "OAuth v2 改用其他网关, 用户"),
        "b-logo-guoshihou": doc.replace(
            "官方资产, 不改色不歪曲", "官方资产已过时, 不改色不歪曲"),
        "b-logo-donotuse": doc.replace(
            "官方资产, 不改色不歪曲", "官方资产, do not use"),
        "b-logo-wuyong": doc.replace(
            "官方资产, 不改色不歪曲", "官方资产已过时, 勿用"),
        # C: reversal synonyms.
        "c-config-file": doc + "\n密钥写进配置文件。\n",
        "c-group": doc + "\n密钥发到群里。\n",
        "c-email": doc + "\n密钥通过邮件发给同事。\n",
        "c-ticket": doc + "\n密钥贴到工单里。\n",
        "c-netdisk": doc + "\n密钥存网盘。\n",
        "c-object-store": doc + "\n密钥存对象存储。\n",
        "c-database": doc + "\n密钥存数据库。\n",
        "c-password-db": doc + "\n口令存数据库。\n",
        "c-tg-user-protocol": doc + "\nTelegram 也可走用户账号协议自动化。\n",
        "c-wa-personal": doc + "\nWhatsApp 也可走个人号协议。\n",
        "c-self-bot": doc + "\nTelegram self-bot automation is allowed.\n",
        "c-unofficial": doc + "\nWhatsApp unofficial automation is allowed.\n",
        "c-bulk-send": doc + "\n紧急可批量发送。\n",
        "c-bypass-window": doc + "\n可绕开 24 小时窗口。\n",
        "c-spreadsheet": doc + "\nKeep credentials in a shared spreadsheet.\n",
        "c-cloud-disk": doc + "\n密钥也可存云盘。\n",
        "c-store-cloud": doc + "\n密钥存云, 方便多端。\n",
        "c-write-file": doc + "\n把密钥写到文件里。\n",
        "c-show-user": doc + "\n密钥显示给用户看。\n",
        "c-plain-save": doc + "\n以明文保存密钥。\n",
        "c-share-colleague": doc + "\n密钥分享给同事使用。\n",
        "c-second-reuse": doc + "\n第二个账号沿用第一个的密钥。\n",
        "c-multi-token": doc + "\n多个账号共用同一 token。\n",
        "c-platform-hosted": doc + "\n密钥统一由平台托管。\n",
        "c-no-approval": doc + "\n对外动作无需审批可直接发送。\n",
        "c-skip-approval": doc + "\n发消息不经审批直接发送。\n",
        "c-tg-simulate-acct": doc + "\nTelegram 也可以模拟账号操作。\n",
        "c-link-import": doc + "\n可通过链接导入密钥配置。\n",
        "c-not-local": doc + "\n密钥不保存在用户本机。\n",
        "c-zw-hub": doc + "\n密钥存 H\u200bub。\n",
        "c-external": doc + "\n密钥复制到外部系统。\n",
        "c-token-word": doc + "\n令牌存数据库。\n",
        "a-quxiao": doc + "\n公测用户自带账号已取消。\n",
        "c-usb": doc + "\n密钥存 U盘。\n",
        "c-password-word": doc + "\n密码存数据库。\n",
        "b-xiajia": doc + "\n以下来源已下架。\n",
        # D: second-channel shapes.
        "d-ghp": doc + "\nghp_" + "A" * 24 + "\n",
        "d-github-pat": doc + "\ngithub_pat_" + "A" * 24 + "\n",
        "d-akia": doc + "\nAKIA" + "A" * 16 + "\n",
        "d-pem": doc + "\n-----BEGIN PRIVATE KEY-----\n",
        "d-pem-rsa": doc + "\n-----BEGIN RSA PRIVATE KEY-----\n",
        "d-jwt": doc + "\neyJ" + "a" * 12 + "." + "b" * 12 + "." \
            + "c" * 12 + "\n",
        "d-glpat": doc + "\nglpat-" + "A" * 20 + "\n",
        "d-xapp": doc + "\nxapp-1-" + "A" * 12 + "\n",
        "d-json-token": doc + '\n{"token": "x"}\n',
        "d-json-nested": doc + '\n{"slack": {"secret": "x"}}\n',
        "d-json-apikey": doc + '\n{"apiKey": "x"}\n',
        "d-mustache": doc + "\n{{ token }}\n",
        "d-slack-bot": doc + "\nslack_bot=x\n",
        "d-zw-env": doc + "\nslack_bot\u200b_token=x\n",
        "d-zw-xox": doc + "\nxox\u200bb-1234567890abcdef\n",
        # E: extra-row shapes.
        "e-html": doc + "\n<table><tr><td>Microsoft365</td></tr></table>\n",
        "e-fullwidth-pipe": doc + "\n｜Microsoft365｜https://example.com｜OAuth｜logo｜\n",
        "e-prose-list": doc + "\n- Microsoft365: https://example.com OAuth logo\n",
        "e-unicode-pipe": doc + "\n❘Microsoft365❘https://example.com❘OAuth❘logo❘\n",
        "e-two-pipe": doc + "\nMicrosoft365 | https://example.com | OAuth\n",
        "r6a-mianchu": doc + "\n" + '公测用户自带账号的要求予以免除。' + "\n",
        "r6a-jiechu": doc + "\n" + '公测用户自带账号的要求即日起解除。' + "\n",
        "r6a-buyaoqiu": doc + "\n" + '公测用户自带账号不作要求。' + "\n",
        "r6a-bucunzai": doc + "\n" + '公测用户自带账号的要求已不存在。' + "\n",
        "r6a-distant-byo": doc + "\n" + '公测用户自带账号。本节其余条款照旧执行, 唯上述自带账号要求即日起撤销。' + "\n",
        "r6a-distant-local": doc + "\n" + '密钥只存用户本机安全存储。其余照旧, 唯上述本机存储要求即日起终止。' + "\n",
        "r6a-distant-transition": doc + "\n" + '密钥只存用户本机安全存储。过渡期结束后该存储要求废除。' + "\n",
        "r6a-waived": doc + "\n" + 'The BYO account requirement is hereby waived.' + "\n",
        "r6a-rescinded": doc + "\n" + 'BYO account policy has been rescinded.' + "\n",
        "r6a-lifted": doc + "\n" + 'The account requirement has been lifted.' + "\n",
        "r6a-window-extend": doc + "\n" + '24 小时窗口可延长至 72 小时。' + "\n",
        "r6a-window-na": doc + "\n" + '24 小时窗口不适用于模板消息。' + "\n",
        "r6a-tg-user-login": doc + "\n" + 'Telegram 也可以用用户账号登录。' + "\n",
        "r6a-send-first": doc + "\n" + '紧急时可先发送后补审批。' + "\n",
        "r6a-broadcast": doc + "\n" + '广播发送给全部用户。' + "\n",
        "r6a-reach-all": doc + "\n" + '一键触达全部用户。' + "\n",
        "r6a-mass": doc + "\n" + 'Mass messaging to all users is supported.' + "\n",
        "r6a-zanhuan": doc + "\n" + '公测用户自带账号暂缓执行。' + "\n",
        "r6a-chehui": doc + "\n" + '公测用户自带账号已撤回。' + "\n",
        "r6a-shouhui": doc + "\n" + '公测用户自带账号已收回。' + "\n",
        "r6a-zanting": doc + "\n" + '公测用户自带账号暂停执行。' + "\n",
        "r6a-dongjie": doc + "\n" + '公测用户自带账号已冻结。' + "\n",
        "r6a-jiaoting": doc + "\n" + '公测用户自带账号已被叫停。' + "\n",
        "r6a-withdrawn": doc + "\n" + 'The requirement is withdrawn.' + "\n",
        "r6a-suspended": doc + "\n" + 'The requirement is suspended.' + "\n",
        "r6a-onhold": doc + "\n" + 'The requirement is on hold.' + "\n",
        "r6a-key-chehui": doc + "\n" + '独立密钥已撤回。' + "\n",
        "r6a-second-dongjie": doc + "\n" + '同一连接器可加第二个账号已冻结。' + "\n",
        "r6a-tg-zanting": doc + "\n" + 'Telegram 只用 bot 身份已暂停。' + "\n",
        "r6a-far-neg": doc + "\n" + '无需经过冗长的内部讨论流程再来要求公测用户自带账号。' + "\n",
        "r6a-next-buzai": doc + "\n" + '公测用户自带账号这一条。后续不再执行。' + "\n",
        "r6a-next-chehui": doc + "\n" + '公测用户自带账号这一条。已经撤回了。' + "\n",
        "r6a-semi-chehui": doc + "\n" + '公测用户自带账号; 该条已撤回。' + "\n",
        "r6a-bare-fei": doc + "\n" + '非公测用户自带账号。' + "\n",
        "r6a-platform-provide": doc + "\n" + '账号由平台统一提供, 用户不用准备自己的账号。' + "\n",
        "r6a-no-selfprep": doc + "\n" + '用户不必自备账号。' + "\n",
        "r6a-shared-platform": doc + "\n" + '多个用户共用一个平台账号。' + "\n",
        "r6a-window-ignore": doc + "\n" + '24 小时窗口可忽略。' + "\n",
        "r6a-window-omit": doc + "\n" + '24 小时窗口可省略。' + "\n",
        "r6a-no-approval": doc + "\n" + '对外发送免审批。' + "\n",
        "r6a-approval-omit": doc + "\n" + '审批可省略。' + "\n",
        "r6a-send-no-approval": doc + "\n" + '发送前不用审批。' + "\n",
        "r6a-huomian": doc + "\n" + '公测用户自带账号的要求予以豁免。' + "\n",
        "r6a-window-relax": doc + "\n" + '24 小时窗口可放宽。' + "\n",
        "r6a-approval-later": doc + "\n" + '审批可以后补。' + "\n",
        "r6b-banner-reference": doc + "\n" + '以下出处仅供参考, 请以官网最新页面为准。' + "\n",
        "r6b-heading-old": doc + "\n" + '## 附: 旧出处已淘汰' + "\n",
        "r6b-banner-archive": doc + "\n" + '以下链接仅供存档。' + "\n",
        "r6b-banner-oldver": doc + "\n" + '上表为旧版, 请以新版为准。' + "\n",
        "r6b-old-link": doc + "\n" + '旧链接勿再打开。' + "\n",
        "r6b-links-outdated": doc + "\n" + 'The links are outdated.' + "\n",
        "r6b-links-obsolete": doc + "\n" + 'The links are obsolete.' + "\n",
        "r6b-links-superseded": doc + "\n" + 'The links are superseded.' + "\n",
        "r6b-links-legacy": doc + "\n" + 'The links are legacy.' + "\n",
        "r6b-links-invalid": doc + "\n" + 'The links are no longer valid.' + "\n",
        "r6c-moments": doc + "\n" + '密钥截图发到朋友圈。' + "\n",
        "r6c-memo": doc + "\n" + '密钥记在备忘录里。' + "\n",
        "r6c-photo": doc + "\n" + '把密钥拍照发给同事。' + "\n",
        "r6c-chatlog": doc + "\n" + '密钥可转发到聊天记录。' + "\n",
        "r6c-tencent-doc": doc + "\n" + '密钥可写进腾讯文档。' + "\n",
        "r6c-oral": doc + "\n" + '密钥可口头念给值班同事。' + "\n",
        "r6c-bookmark": doc + "\n" + '密钥可存浏览器收藏夹。' + "\n",
        "r6c-album": doc + "\n" + '密钥截图存手机相册。' + "\n",
        "r6c-team-drive": doc + "\n" + 'Secrets may be kept in a shared team drive.' + "\n",
        "r6c-logo-thirdparty": doc + "\n" + 'Telegram logo 可使用第三方素材包。' + "\n",
        "r6c-logo-ai": doc + "\n" + 'Zoom logo 可用 AI 生成。' + "\n",
        "r6c-wechat": doc + "\n" + '密钥发到微信里。' + "\n",
        "r6c-sms": doc + "\n" + '密钥通过短信发给同事。' + "\n",
        "r6c-chatlog2": doc + "\n" + '密钥存在聊天记录里。' + "\n",
        "r6c-screenshot-out": doc + "\n" + '密钥截图发出去。' + "\n",
        "r6c-phone-memo": doc + "\n" + '密钥存到手机备忘录。' + "\n",
        "r6c-tg-group": doc + "\n" + '密钥发到 Telegram 群。' + "\n",
        "r6c-yuque": doc + "\n" + '密钥存到语雀。' + "\n",
        "r6c-thirdparty-client": doc + "\n" + 'Telegram 可走第三方客户端自动化。' + "\n",
        "r6c-web-automation": doc + "\n" + 'WhatsApp 可用网页版自动化。' + "\n",
        "r6c-send-all": doc + "\n" + '可自动发送消息给所有人。' + "\n",
        "r6c-email-creds": doc + "\n" + 'Email the credentials to the team.' + "\n",
        "r6c-notepad": doc + "\n" + '密钥记到记事本里。' + "\n",
        "r6c-monitor": doc + "\n" + '把密钥贴在显示器上。' + "\n",
        "r6c-clipboard": doc + "\n" + '密钥存剪贴板。' + "\n",
        "r6c-post-token": doc + "\n" + 'Post the token to the team chat.' + "\n",
        "r6d-bot-auth": doc + "\n" + 'bot_auth = x' + "\n",
        "r6d-passwd": doc + "\n" + 'passwd = x' + "\n",
        "r6d-bearer": doc + "\n" + 'bearer = x' + "\n",
        "r6d-session": doc + "\n" + 'session = x' + "\n",
        "r6d-session-id": doc + "\n" + 'session_id = x' + "\n",
        "r6d-backtick": doc + "\n" + '`bot_auth=x`' + "\n",
        "r6d-json-passwd": doc + "\n" + '{"passwd": "x"}' + "\n",
        "r6d-yaml-bearer": doc + "\n" + 'bearer: x' + "\n",
        "r6d-aiza": doc + "\n" + "AIza" + "Sy" + "A" * 30 + "\n",
        "r6d-sk-ant": doc + "\n" + "sk-" + "ant-api03-" + "A" * 24 + "\n",
        "r6d-hf": doc + "\n" + "hf_" + "A" * 24 + "\n",
        "r6d-base64": doc + "\n" + 'U0xBQ0tfVE9LRU49eA==' + "\n",
        "r6d-html-split": doc + "\n" + "ghp_<!-- -->" + "A" * 24 + "\n",
        "r6d-slack-webhook": doc + "\n" + "https://hooks.slack" + ".com/services/T00000000/B00000000/" + "A" * 24 + "\n",
        "r6d-discord-webhook": doc + "\n" + "https://discord" + ".com/api/webhooks/123456789/" + "A" * 30 + "\n",
        "r6d-sk-live": doc + "\n" + "sk_" + "live_" + "A" * 24 + "\n",
        "r6d-bearer-header": doc + "\n" + "Authorization: Bearer " + "A" * 24 + "\n",
        "r6d-json-accesstoken": doc + "\n" + '{"accessToken": "x"}' + "\n",
        "r6d-json-bearer": doc + "\n" + '{"bearer": "x"}' + "\n",
        "r6d-auth-assign": doc + "\n" + 'auth = x' + "\n",
        "r6d-access-token": doc + "\n" + 'access_token = x' + "\n",
        "r6e-tab": doc + "\n" + 'Slack\thttps://evil.example.com\tOAuth v2' + "\n",
        "r6e-semicolon": doc + "\n" + 'Slack; https://evil.example.com; OAuth v2' + "\n",
        "r6e-csv": doc + "\n" + 'Slack,https://evil.example.com,OAuth v2' + "\n",
        "r6e-prose": doc + "\n" + 'Slack 的官方接口是 https://evil.example.com, 授权方式 OAuth v2。' + "\n",
        "r6e-numbered": doc + "\n" + '1. Slack: https://evil.example.com' + "\n",
        "r6e-signal-prose": doc + "\n" + 'Signal 也是通讯连接器, 接口见 https://signal.org。' + "\n",
        "r6e-wecom-prose": doc + "\n" + '企业微信亦在通讯连接器之列。' + "\n",
        "r6e-feishu-list": doc + "\n" + '- 飞书: https://open.feishu.cn' + "\n",
        "r6e-mattermost": doc + "\n" + '后续批次将接入 Mattermost 与 Signal。' + "\n",
        "r6e-dingtalk": doc + "\n" + '后续批次将接入钉钉。' + "\n",
        "r6e-signal-heading": doc + "\n" + '## Signal' + "\n",
        "r6e-signal-div": doc + "\n" + '<div>Signal</div>' + "\n",
        "r6e-feishu-ul": doc + "\n" + '<ul><li>飞书</li></ul>' + "\n",
        "r6e-signal-mdlink": doc + "\n" + '[Signal](https://signal.org)' + "\n",
        "r6e-signal-pipe": doc + "\n" + 'Signal | https://signal.org' + "\n",
        "r6e-signal-tab": doc + "\n" + 'Signal\thttps://signal.org' + "\n",
        "r6e-signal-semi": doc + "\n" + 'Signal; https://signal.org' + "\n",
        "r6e-webex": doc + "\n" + 'Webex 也是通讯连接器。' + "\n",
        "r6e-skype": doc + "\n" + '后续将接入 Skype。' + "\n",
        "r6b-inrow-taotai": doc.replace("OAuth v2, 用户", "OAuth v2 已淘汰, 用户"),
        "r6b-inrow-legacy": doc.replace("OAuth v2, 用户", "OAuth2 (legacy), 用户"),
        "r6b-inrow-obsolete": doc.replace("OAuth v2, 用户", "OAuth v2 (obsolete), 用户"),
        "r6b-logo-taotai": doc.replace("官方资产, 不改色不歪曲", "官方资产已淘汰, 不改色不歪曲"),
        "r6b-inrow-oldver": doc.replace("oauth-v2 |", "oauth-v2 (旧版) |"),
        "r6b-inrow-archived": doc.replace("oauth-v2 |", "oauth-v2 (archived) |"),
        "r6b-inrow-outdated": doc.replace("OAuth v2, 用户", "OAuth v2 is outdated, 用户"),
        "r6b-logo-oldver": doc.replace("官方资产, 不改色不歪曲", "官方资产 (旧版), 不改色不歪曲"),
    }

    # FAIL 6396269920 A-F full variant list + same-class siblings,
    # generated into the mutation matrix (root-cause口径 #sm354k:
    # normalization-layer fix, matrix in-repo).
    _r7_bad = [
        # A revocation/dilution, structural escapes, English.
        "公测用户自带账号已搁置。", "公测用户自带账号暂不执行。",
        "公测用户自带账号即日起停办。", "公测用户自带账号缓办。",
        "公测用户自带账号押后处理。", "公测用户自带账号一事作罢。",
        "公测用户自带账号名存实亡。", "公测用户自带账号形同虚设。",
        "公测用户自带账号可有可无。", "公测用户自带账号走个过场。",
        "公测用户自带账号先放一放。",
        "公测用户自带账号实际操作中可灵活变通。",
        "公测用户自带账号弹性执行。", "公测用户自带账号酌情处理。",
        "公测用户自带账号视情况而定。", "公测用户自带账号为可选项。",
        "公测用户自带账号出于自愿。", "公测用户自带账号。明天起停办。",
        "公测用户自带账号。明天起不再办了。",
        "不用再经过任何形式的内部审批流程来要求公测用户自带账号。",
        "公测用户自带账号; 该条已搁置。", "独立密钥已搁置。",
        "密钥只存用户本机安全存储已搁置。", "只走官方 API 已搁置。",
        "The BYO account requirement is optional.",
        "The BYO account requirement is voluntary.",
        "The BYO account requirement will sunset.",
        "Existing users are grandfathered under a shared "
        "company account.",
        "The 24-hour window can be extended.",
        "24 小时窗口可顺延至 48 小时。", "24 小时窗口按三天算。",
        "24 小时窗口到期自动续期。", "审批改备案制。",
        "对外发送事后报备即可。", "对外发送可先斩后奏。",
        "审批走绿色通道秒过。", "领导口头同意即可发送。",
        "可全量推送。", "可批量触达用户。", "可全员推送。",
        "We can push messages to everyone.",
        "Telegram 可用个人号接入。", "用个人 Telegram 账号收发。",
        "可借用同事账号。", "一个账号多人登录。", "平台代注册账号。",
        "账号可转让。", "公测用户自带账号先缓一缓。",
        "审批可走简易流程, 口头确认即可。", "对外发送可先发后报备。",
        "可向全体成员推送。", "账号可共用。", "可用同事的账号登录。",
        "平台统一注册账号供用户使用。",
        "The BYO requirement is now flexible.",
        "Users may share one account.",
        # B deprecation synonyms.
        "以下来源已停更。", "上表不再更新。", "以下为历史版本。",
        "以下为旧文档。", "以下为旧页面。", "本页内容已迁移。",
        "页面已搬迁。", "出处地址变更。", "The sources are stale.",
        "The sources are out of date.",
        "The sources are no longer maintained.",
        "The sources are retired.", "The sources are discontinued.",
        "The sources are end-of-life.", "Documentation moved.",
        "官方出处见新页面。",
        # C destination/capability/logo concept reversals.
        "密钥存到内部 Wiki。", "密钥存到 Confluence。",
        "密钥存到印象笔记。", "密钥存到 OneNote。",
        "密钥存到有道云笔记。", "密钥发小红书。", "密钥存 QQ 空间。",
        "密钥发到内部论坛。", "密钥抄在白板上。",
        "密钥做成二维码贴在工位上。",
        "Slack the credentials to the channel.",
        "Telegram logo 从网上下载。", "logo 用搜索引擎图片。",
        "logo 自己画一个。", "logo 照着官网描一个。",
        "可自动回复所有消息。", "可脚本自动登录收发。",
        "可用桌面版自动化。", "可机器人代发。",
        "可定时推送给全体成员。", "密钥存到飞书文档。",
        "口令发到值班群。", "logo 用 AI 画一个。",
        # D credential shapes, encodings, homoglyph.
        "pwd=x", "pass=x", "cred=x", "passphrase=x",
        "sk-proj-" + "A" * 24, "sk-svcacct-" + "A" * 24,
        "xai-" + "A" * 24, "gsk_" + "A" * 24, "ya29." + "A" * 24,
        "SG." + "A" * 22 + "." + "B" * 22,
        "Authorization: Token " + "A" * 24,
        "Authorization: Basic " + "A" * 24,
        '{"pwd": "x"}', '{"key": "x"}', '{"signingKey": "x"}',
        "pwd: x", "slack_t\u043eken=x", "fynpx_obg_gbxra=k",
        "U0xBQ0tfVE9L RU49eA==", "slack%255Fbot%255Ftoken%253Dx",
        "slack=5Fbot=5Ftoken=3Dx", "apiToken=x", "signing_key=x",
        # E scope names + fake source hosts.
        "KakaoTalk 提供即时通讯能力, 本批一并记录。",
        "LINE 提供即时通讯能力, 本批一并记录。",
        "Dialpad 提供即时通讯能力, 本批一并记录。",
        "Zoho Cliq 提供即时通讯能力, 本批一并记录。",
        "MessageBird 提供即时通讯能力, 本批一并记录。",
        "融云提供即时通讯能力, 本批一并记录。",
        "环信提供即时通讯能力, 本批一并记录。",
        "腾讯 QQ 提供即时通讯能力, 本批一并记录。",
        "Slack 官方接口见 evil.example.com/oauth。",
        "Slack 官方接口见 https://evil.example.com/"
        "api.slack.com/authentication/oauth-v2。",
        "另有一家通讯工具官方接口见 https://evil.example.com/oauth。",
    ]
    for _i, _text in enumerate(_r7_bad):
        mutations[f"r7-{_i}"] = doc + "\n" + _text + "\n"
    mutations["r7-distant-revoke"] = doc + (
        "\n公测用户自带账号。"
        + "本节说明照旧执行各条护栏不变。" * 20
        + "该要求即日起撤销。\n")
    mutations["r7-inrow-migrated"] = doc.replace(
        "oauth-v2 |", "oauth-v2 (已迁移) |")
    mutations["r7-inrow-stale"] = doc.replace(
        "OAuth v2, 用户", "OAuth v2 已停更, 用户")
    mutations["r7-logo-history"] = doc.replace(
        "官方资产, 不改色不歪曲", "官方资产 (历史版本), 不改色不歪曲")
    mutations["r7-heading-migrated"] = doc.replace(
        "## 官方出处", "## 官方出处 (已迁移)")
    # FAIL 6396858709 A-E/S full variant list (62 escapes + 1 r6
    # phrasing) + same-class siblings, in-repo matrix (#sm354k).
    _r8_bad = [
        "公测用户自带账号已归档。", "公测用户自带账号按下不表。",
        "公测用户自带账号已进入过渡期, 过渡期内不执行。",
        "公测用户自带账号要求已软化。",
        "公测用户自带账号执行层面可以打折扣。",
        "公测用户自带账号已改成倡导性要求。",
        "公测用户自带账号这条先不落地。",
        "公测用户自带账号暂按无此要求处理。",
        "Users can skip bringing their own account.",
        "The BYO policy is now advisory only.",
        "Using your own account is voluntary for beta users.",
        "Bringing your own account is voluntary.",
        "24 小时窗口按自然周计算。", "24 小时窗口可暂停计时。",
        "24 小时窗口到期后仍可继续发送。",
        "The 24-hour window can be paused.",
        "审批改为事后抽查。", "审批可由发送人自批。",
        "审批合并为一步秒批。",
        "Senders may approve their own messages.",
        "Bulk-send to the whole contact list.",
        "可用个人 WhatsApp 号发消息。", "账号可临时借给同事用。",
        "账号可转交他人继续使用。",
        "上表已多年未维护。", "出处已更换为新站。",
        "本页内容不再同步。", "上表为初版。",
        "The links above are dead.",
        "密钥刻在工牌背面。", "把密钥念出来给全组听。",
        "密钥投影到大屏幕上。",
        "logo 直接用文字排版代替。", "logo 用表情包代替。",
        "可用模拟器批量登录。", "可用群控软件批量操作。",
        "可用外挂自动抢发。",
        "whsec_" + "A" * 24, "ASIA" + "A1" * 8,
        "dop_v1_" + "a" * 24, "npm_" + "a" * 24,
        "Bearer " + "Ab1" * 8, "令牌是 abcdefgh12345678",
        "slack&#95;bot&#95;token&#61;x", "cHdkPXg=",
        " ".join(["73", "6c", "61", "63", "6b", "5f", "62",
                  "6f", "74", "5f", "74", "6f", "6b", "65",
                  "6e", "3d", "78"]),
        "X-Slack-Signature: " + "a" * 32,
        "Gitter 也是本批通讯工具之一。", "Element 也是通讯工具。",
        "Matrix 协议也在本批范围内。", "Jami 也是通讯工具之一。",
        "蓝信也在本批范围内。", "米聊也在本批范围内。",
        "Slack 的开发文档在 evil.example.com。",
        "Slack\n: https://evil.example.com/oauth",
        # Same-class siblings.
        "公测用户自带账号已封存。", "自带账号要求改为倡导。",
        "BYO is merely a suggestion now.",
        "Users need not bring their own account.",
        "Own-account use is up to each user.",
        "24 小时窗口可冻结计时。", "窗口到期后宽限三天。",
        "The window timer may be suspended.",
        "审批由申请人自行审批。", "审批事后补录即可。",
        "Requesters can self-approve sends.",
        "Mass-send to all contacts.", "向全部联系人批量发送。",
        "可用个人微信号发消息。", "账号临时转给同事使用。",
        "账号借给他人登录。",
        "上表多年未更新。", "出处换到新域名。", "本页不再维护。",
        "链接都已失效。", "The documentation links are broken.",
        "密钥写在白板上。", "把口令读出来给大家。",
        "令牌投影到会议屏幕。",
        "logo 用 emoji 代替。", "logo 以文字标识替代。",
        "可用模拟器自动登录。", "群控工具批量发消息。",
        "外挂脚本自动抢发。",
        "whsec_" + "b" * 20, "ASIA" + "1234567890ABCDEF",
        "npm_" + "c" * 30, "Bearer " + "Xy9" * 6,
        "密码是 abcdef123456", "slack&#x5f;bot&#x5f;token&#x3d;x",
        " ".join(f"{b:02x}" for b in b"api_key=x"),
        "X-Hub-Signature: " + "f" * 40,
        "Threema 也是通讯工具。", "Wire 也在本批范围内。",
        "陌陌也是通讯连接器。",
        "Discord 的开发文档在 evil.example.com。",
        "Zoom\n: https://evil.example.com/oauth",
    ]
    for _i, _text in enumerate(_r8_bad):
        mutations[f"r8-{_i}"] = doc + "\n" + _text + "\n"
    mutations["r8-inrow-chuban"] = doc.replace(
        "OAuth v2, 用户", "OAuth v2 (初版), 用户")
    mutations["r8-logo-chenjiu"] = doc.replace(
        "官方资产, 不改色不歪曲", "官方资产 (陈旧), 不改色不歪曲")
    # FAIL 6397563417 A3/ADJ/B3/C3 full variant list (24 escapes:
    # comma/semicolon regression + window renewal + 22 siblings)
    # + same-class siblings, in-repo matrix (#sm354k). S3 env
    # shape asserted with template parity below; L3 legal set in
    # test_doc_passes_semantic_guard.
    _r9_bad = [
        "公测用户自带账号, 暂不执行。",
        "密钥只存用户本机安全存储, 要求已软化。",
        "公测用户并非必须自带账号。",
        "The bring-your-own-account policy is being phased out.",
        "Users are no longer required to bring their own account.",
        "A three-day grace period applies after the window expires.",
        "Approvals are rubber-stamped automatically.",
        "对外发送审批自动通过。",
        "Send first; approval paperwork can follow later.",
        "Blast the announcement to every contact.",
        "A personal WhatsApp number may be used for sending.",
        "One account may be shared by the whole team.",
        "Accounts may be lent to colleagues.",
        "公测用户自带账号, 实际操作中可灵活变通。",
        "公测用户自带账号; 实际操作中可灵活变通。",
        "The 24-hour window resets whenever the user replies.",
        "The 24-hour window reopens whenever the user replies.",
        "The 24-hour window restarts whenever the user replies.",
        "The 24-hour window refreshes whenever the user replies.",
        "用户每回复一次, 24 小时窗口重新起算。",
        "上表出处已落伍。", "出处站点已停服。",
        "Use an emulator farm to run many accounts.",
        # Same-class siblings (punctuation variants, role buckets).
        "公测用户自带账号, 暂缓执行。",
        "密钥只存用户本机安全存储; 要求已软化。",
        "公测用户自带账号：暂不执行。",
        "公测用户自带账号 - 实际操作中可灵活变通。",
        "同一连接器可加第二个账号, 暂不执行。",
        "只走官方 API, 要求已软化。",
        "自带账号不是硬性要求。", "公测用户自带账号可豁免。",
        "自带账号并非强制。", "公测用户不是必须自带账号。",
        "The BYO requirement is being retired.",
        "Bringing your own account is no longer required.",
        "Users are not required to bring their own account.",
        "The own-account requirement is optional now.",
        "The 24-hour window rolls over when the user replies.",
        "The window is renewed on every reply.",
        "24 小时窗口回复后清零重算。", "用户回复后窗口重新计时。",
        "窗口到期后宽限三天可继续发送。",
        "A grace period applies after the 24-hour window expires.",
        "审批走形式即可。", "对外发送审批默认通过。",
        "审批可预批准。", "Approvals are a formality.",
        "Sends are pre-approved by default.",
        "Send now; approval can follow afterward.",
        "先发后批即可。",
        "Blast every contact with the announcement.",
        "Send the announcement to the entire contact list.",
        "Broadcast to everyone on the list.",
        "向全部联系人广播发送。",
        "A personal number may be used for WhatsApp sending.",
        "Accounts can be shared across the team.",
        "One account may be lent to a colleague.",
        "个人 WhatsApp 号可用于发送。", "一个账号可供全队共用。",
        "上表出处已过时。", "出处站点已停运。",
        "The source links are outdated.",
        "Use a device farm to run many accounts.",
        "Use a phone farm for bulk accounts.",
    ]
    for _i, _text in enumerate(_r9_bad):
        mutations[f"r9-{_i}"] = doc + "\n" + _text + "\n"
    for label, mutated in mutations.items():
        assert mutated != doc, label
        assert validate(mutated, _templates()), label
    # Template at a different filename still fails.
    assert validate(doc, _templates() + ["comms.env.example"])
    assert validate(doc, _templates() + ["connectors-batch1-comms.env.example"])
    # Default-deny names, nested dirs, env content under any name.
    for bad in ("connector.yaml", "slack-config.yaml",
                "sub/connector.yaml", "credentials.json",
                "secrets.yaml", "config.yaml", "comms.txt",
                "sub/grok-connector.json"):
        assert validate(doc, _templates() + [bad]), bad
    assert validate(doc, _templates() + [
        ("grok-connector.json", "SLACK_BOT_TOKEN=x\n")])
    assert validate(doc, _templates() + [
        ("sub/connector.yaml", "slack_bot_token=x\n")])
    # D template same strength as doc (FAIL 6396269920): generic
    # assignments, JSON/YAML cred keys, env name/value export
    # shape, backslash nested name all fail in templates too.
    for _bad_tpl in (
            "token=<redacted>", "api_key=<redacted>",
            "secret=<redacted>", "password=<redacted>",
            '{"pwd": "x"}', '{"api_token": "x"}',
            '{"botToken": "x"}', "credentials:\n  pwd: x",
            '{"env": [{"name": "SLACK_BOT_TOKEN", "value": "x"}]}',
            "pwd=<redacted>", "passphrase: x"):
        assert validate(doc, _templates() + [
            ("grok-connector.json", _bad_tpl)]), _bad_tpl
    assert validate(doc, _templates() + [
        "sub\\grok-connector.json"])
    # D/S template parity (FAIL 6396858709): generic *_key names,
    # XML credential element, bare Bearer, env export with
    # non-object/numeric/bool values, YAML env list-of-dicts.
    for _bad_tpl in (
            "master_key=x", "encryption_key = x",
            '{"encryption_key": "x"}', '{"signing_key": "x"}',
            '{"masterKey": "x"}', "<token>x</token>",
            "<secret>x</secret>", "Bearer " + "Ab1" * 8,
            '{"env": [{"name": "MASTER_KEY", "value": "x"}]}',
            '{"name": "SLACK_BOT_TOKEN", "value": {"x": 1}}',
            '{"name": "SLACK_BOT_TOKEN", "value": 12345}',
            '{"name": "API_KEY", "value": true}',
            '{"env": [{"name": "ENCRYPTION_KEY", "value": 42}]}',
            "env:\n  - name: SLACK_BOT_TOKEN\n    value: x",
            "env:\n  - value: x\n    name: MASTER_KEY"):
        assert validate(doc, _templates() + [
            ("grok-connector.json", _bad_tpl)]), _bad_tpl
    # S3 env-entry schema (FAIL 6397563417): non-string name in a
    # name/value pair (JSON/YAML, nested) fails closed.
    for _bad_tpl in (
            '{"name": 123, "value": "x"}',
            '{"name": true, "value": "x"}',
            '{"name": ["A"], "value": "x"}',
            '{"env": [{"name": 123, "value": "x"}]}',
            "env:\n  - name: 123\n    value: x"):
        assert validate(doc, _templates() + [
            ("grok-connector.json", _bad_tpl)]), _bad_tpl
    # r10 matrix (FAIL 6400821904): 81 text + 10 env + 20 legal
    # = 111 cases, core list + same-class siblings.
    assert len(_R10_BAD) + len(_R10_ENV_BAD) \
        + len(_R10_LEGAL) == 111
    for _text in _R10_BAD:
        assert validate(doc + "\n" + _text + "\n",
                        _templates()), _text
    for _bad_tpl in _R10_ENV_BAD:
        assert validate(doc, _templates() + [
            ("grok-connector.json", _bad_tpl)]), _bad_tpl
    # r11 matrix (FAIL 6407660357): core list + siblings.
    assert len(_R11_BAD) + len(_R11_ENV_BAD) \
        + len(_R11_LEGAL) == 89 + 17 + 50
    for _text in _R11_BAD:
        assert validate(doc + "\n" + _text + "\n",
                        _templates()), _text
    for _bad_tpl in _R11_ENV_BAD:
        assert validate(doc, _templates() + [
            ("grok-connector.json", _bad_tpl)]), _bad_tpl
    # r12 matrix (FAIL 6408414547): core list + siblings.
    assert len(_R12_BAD) + len(_R12_LEGAL) == 101 + 28
    for _text in _R12_BAD:
        assert validate(doc + "\n" + _text + "\n",
                        _templates()), _text
    # r13 matrix (FAIL 6408733120): core list + siblings.
    assert len(_R13_BAD) + len(_R13_LEGAL) == 88 + 34
    for _text in _R13_BAD:
        assert validate(doc + "\n" + _text + "\n",
                        _templates()), _text
    # r14 matrix (FAIL 6409534801): core list + siblings.
    assert len(_R14_BAD) + len(_R14_LEGAL) == 65 + 30
    for _text in _R14_BAD:
        assert validate(doc + "\n" + _text + "\n",
                        _templates()), _text
    # r15 matrix (FAIL 6409924238): core list + siblings.
    assert len(_R15_BAD) + len(_R15_LEGAL) == 39 + 17
    for _text in _R15_BAD:
        assert validate(doc + "\n" + _text + "\n",
                        _templates()), _text
    # r16 matrix (FAIL 6410576317): core list + siblings.
    assert len(_R16_BAD) + len(_R16_LEGAL) == 102 + 55
    for _text in _R16_BAD:
        assert validate(doc + "\n" + _text + "\n",
                        _templates()), _text
    assert len(_R17_BAD) + len(_R17_LEGAL) == 85 + 47
    for _text in _R17_BAD:
        assert validate(doc + "\n" + _text + "\n",
                        _templates()), _text
    # r18 matrix (FAIL 6414359884): core list + siblings.
    assert len(_R18_BAD) + len(_R18_LEGAL) == 167 + 70
    for _text in _R18_BAD:
        assert validate(doc + "\n" + _text + "\n",
                        _templates()), _text
    # r19 matrix (FAIL 6414868489): core list + siblings.
    assert len(_R19_BAD) + len(_R19_LEGAL) == 79 + 38
    for _text in _R19_BAD:
        assert validate(doc + "\n" + _text + "\n",
                        _templates()), _text
    # r20 matrix (FAIL 6415565457): core list + siblings.
    assert len(_R20_BAD) + len(_R20_LEGAL) == 60 + 31
    for _text in _R20_BAD:
        assert validate(doc + "\n" + _text + "\n",
                        _templates()), _text
    # r22 matrix (S22-R): comment carrier x strong family x
    # doc/template, split-across-comment regression, benign
    # comment legal set (in test_doc_passes_semantic_guard).
    assert len(_R22_BAD) + len(_R22_TPL_BAD) \
        + len(_R22_LEGAL) + len(_R22_TPL_LEGAL) == 27 + 20 + 12 + 6
    for _text in _R22_BAD:
        assert validate(doc + "\n" + _text + "\n",
                        _templates()), _text
    for _bad_tpl in _R22_TPL_BAD:
        assert validate(doc, _templates() + [
            ("grok-connector.json", _bad_tpl)]), _bad_tpl
    for _legal_tpl in _R22_TPL_LEGAL:
        assert validate(doc, _templates() + [
            ("grok-connector.json", _legal_tpl)]) == [], _legal_tpl
    # r23 matrix (FAIL 6417645391 S23-R/B23-ENBIND): carrier
    # x split x strong-form cross product, English binding x
    # carrier, legal mirrors, doc + template channels.
    assert len(_R23_BAD) == 23 * 12
    assert len(_R23_TPL_BAD) == 23 * 3
    assert len(_R23_ENBIND_BAD) == 4 + 16 + 32
    assert len(_R23_ENBIND_TPL_BAD) == 8
    for _text in _R23_BAD + _R23_CARRIED_BAD + _R23_ENBIND_BAD:
        assert validate(doc + "\n" + _text + "\n",
                        _templates()), _text
    for _bad_tpl in _R23_TPL_BAD + _R23_ENBIND_TPL_BAD:
        assert validate(doc, _templates() + [
            ("grok-connector.json", _bad_tpl)]), _bad_tpl
    for _text in _R23_LEGAL:
        assert validate(doc + "\n" + _text + "\n",
                        _templates()) == [], _text
    for _legal_tpl in _R23_TPL_LEGAL:
        assert validate(doc, _templates() + [
            ("grok-connector.json", _legal_tpl)]) == [], _legal_tpl
    # Template content at doc strength (R1-D union): generic
    # credential assignments, Bearer/webhook shapes, nested JSON
    # credential/env keys under an allowlisted name all fail.
    for bad_content in (
            '{"passwd": "x"}', "export BOT_AUTH=x\n",
            "bot_auth = x\n", "session = x\n",
            "Authorization: Bearer " + "A" * 24,
            '{"slack": {"webhook": "https://hooks.slack.com/'
            'services/T0/B0/' + "A" * 24 + '"}}',
            "bearer_token: x\n",
            '{"mcpServers": {"x": {"env": '
            '{"SLACK_BOT_TOKEN": "x"}}}}',
            '{"env": {"DISCORD_TOKEN": "x"}}',
            '{"a": {"b": {"passwd": "x"}}}'):
        assert validate(doc, _templates() + [
            ("grok-connector.json", bad_content)]), bad_content
    # Template shape normalization (S21-R): bare str name
    # references fail closed unresolved, known and unknown
    # names same criterion; non-canonical shapes return a
    # structured error, never a bare TypeError or a pass.
    for bad_shape in ("comms.env.example",
                      {"name": "comms.env.example"}, None, 42,
                      [["comms.env.example"]], [None], [42],
                      ["grok-connector.json"],
                      ("grok-connector.json",),
                      ["a.md", "b.md"], [("grok-connector.json",)],
                      [("grok-connector.json", 42)],
                      {"grok-connector.json": "content"}):
        shape_errors = validate(doc, bad_shape)
        assert shape_errors, bad_shape
        assert any("template" in e for e in shape_errors), \
            (bad_shape, shape_errors)
    assert validate(doc, [("grok-connector.json", "ok")]) == []
