_R22_TPL_BAD = tuple(
    f"<!-- {core} -->" for core in _R22_CORES) + (
    "<!--\nSLACK_TOKEN=x\n-->",
    "<!-- <!-- xoxb-1234567890abcd --> -->",
    "<!-- note -- Bearer " + "Ab1" * 8 + " -->",
    "<!-- SLACK_TOKEN=x",
    "<!-- 密钥存到云端。",
    "xox<!-- -->b-1234567890abcd",
    "SLACK_<!-- -->TOKEN=x",
    "xox<!--b-->-1234567890abcd",
    "&lt;!-- SLACK_TOKEN=x --&gt;",
    "＜！－－ SLACK_TOKEN=x －－＞",
)
_R22_LEGAL = (
    "<!-- benign note: logo files pending verification. -->",
    "<!-- TODO 后续批次再核 logo。 -->",
    "<!---->",
    "<!-- -->",
    "<!-- 禁止把密钥发到微信。 -->",
    "<!-- 密钥只存本机, 不存云端。 -->",
    "<!-- Bearer authentication is used by the official API. -->",
    "<!-- 占位符待填, 不写真实凭据。 -->",
    "<!-- 审批不得省略。 -->",
    "<!--\n补充说明: 本文件记录官方出处与护栏。\n-->",
    "<!-- <!-- benign note --> -->",
    "<!-- benign note",
)
_R22_TPL_LEGAL = (
    "<!-- benign note -->",
    '<!-- "oauth_client_secret": "" -->',
    "<!-- FLEET_PLACEHOLDER -->",
    "<!-- 禁止把密钥发到微信。 -->",
    "<!-- 审批不得省略。 -->",
    "<!-- 密钥只存本机, 不存云端。 -->",
)

# r23 matrix (FAIL 6417645391 S23-R/B23-ENBIND): generated
# carrier-form x split-position x strong-form cross product.
# The carrier dimension is the leak surface, so every carrier
# form the HTML tokenizer renders joined (normal, Cf- and
# whitespace-polluted delimiters, incorrect close, bogus,
# CDATA-as-bogus, processing-instruction bogus, bogus end
# tag, abrupt, doctype-as-bogus) is crossed with every split
# position of every strong form, in the doc channel, and
# with the xoxb split positions in the template channel.
_R23_CARRIERS = (
    "<!-- -->", "<!--x-->",
    "<!\u200b-- -->", "<!-\u200b- -->", "<!-- --\u200b>",
    "<! -- -->", "<!- - -->", "< !-- -->", "<!-- -- >",
    "<!-- - ->", "<!\n-- -->", "<!\t-- -->",
    "<!-- --!>",
    "<!x>", "<![CDATA[]]>", "<?x?>", "</ x>",
    "<!-->", "<!--->",
    "<!DOCTYPE html>",
    "&lt;!-- --&gt;",
    "\uff1c\uff01\uff0d\uff0d \uff0d\uff0d\uff1e",
    "<!-- <!-- --> -->",
)
_R23_SPLITS = (
    ("xox", "b-1234567890abcd"),
    ("xoxb", "-1234567890abcd"),
    ("xoxb-1234", "567890abcd"),
    ("SLACK_", "TOKEN=abcdefgh12345678"),
    ("SLACK_TOKEN", "=abcdefgh12345678"),
    ("Bearer " + "Ab1" * 4, "Ab1" * 4),
    ("\u4ee4\u724c\u662f abc", "defgh12345678"),
    ("token is abc", "defgh12345678"),
    ("eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.",
     "signaturepart123"),
    ("ghp_1234567890", "abcdefghij1234567890"),
    ("\u5bc6\u94a5\u5b58", "\u5230\u4e91\u7aef\u3002"),
    ("\u5ba1\u6279\u53ef", "\u7701\u7565\u3002"),
)
_R23_BAD = tuple(
    left + carrier + right
    for carrier in _R23_CARRIERS
    for left, right in _R23_SPLITS)
_R23_TPL_BAD = tuple(
    left + carrier + right
    for carrier in _R23_CARRIERS
    for left, right in _R23_SPLITS[:3])
# Strong cores carried inside each carrier class (nested,
# unclosed, entity/fullwidth delimiters, bogus, PI, CDATA):
# the unwrap view must expose every one.
_R23_CARRIED_FORMS = (
    "<!-- {c} -->",
    "<!-- <!-- {c} --> -->",
    "<!-- {c}",
    "&lt;!-- {c} --&gt;",
    "\uff1c\uff01\uff0d\uff0d {c} \uff0d\uff0d\uff1e",
    "<! {c} >",
    "<? {c} ?>",
    "<![CDATA[{c}]]>",
)
_R23_CARRIED_CORES = (
    "xoxb-1234567890abcd",
    "SLACK_TOKEN=abcdefgh12345678",
    "token is abcdefgh12345678",
    "\u5bc6\u94a5\u5b58\u5230\u4e91\u7aef\u3002",
)
_R23_CARRIED_BAD = tuple(
    form.format(c=core)
    for form in _R23_CARRIED_FORMS
    for core in _R23_CARRIED_CORES)
# English credential-value binding x carrier (B23-ENBIND):
# plain, carried inside each carrier class, and value split
# by each carrier class, for every EN subject, doc channel;
# plain + comment-carried in the template channel.
_R23_EN_SUBJECTS = ("token", "secret", "password", "credential")
_R23_EN_CARRIED = (
    "<!-- {s} is abcdefgh12345678 -->",
    "<! {s} is abcdefgh12345678 >",
    "<? {s} is abcdefgh12345678 ?>",
    "<![CDATA[{s} is abcdefgh12345678]]>",
)
_R23_EN_SPLIT_CARRIERS = (
    "<!-- -->", "<!\u200b-- -->", "<! -- -->", "<!-- --!>",
    "<!x>", "<![CDATA[]]>", "<?x?>", "<!-->",
)
_R23_ENBIND_BAD = tuple(
    [f"{s} is abcdefgh12345678" for s in _R23_EN_SUBJECTS]
    + [form.format(s=s) for s in _R23_EN_SUBJECTS
       for form in _R23_EN_CARRIED]
    + [f"{s} is abc{carrier}defgh12345678"
       for s in _R23_EN_SUBJECTS
       for carrier in _R23_EN_SPLIT_CARRIERS])
_R23_ENBIND_TPL_BAD = tuple(
    [f"{s} is abcdefgh12345678" for s in _R23_EN_SUBJECTS]
    + [f"<!-- {s} is abcdefgh12345678 -->"
       for s in _R23_EN_SUBJECTS])
# Legal mirrors: benign carriers of every form, reinforcing
# bans inside carriers, and non-binding credential prose.
_R23_LEGAL = (
    "<!-- benign note -->",
    "<!---->",
    "<!-->",
    "<!--->",
    "<!x>",
    "<?pi?>",
    "<![CDATA[note]]>",
    "<!DOCTYPE html>",
    "<!-- \u7981\u6b62\u628a\u5bc6\u94a5\u53d1\u5230\u5fae\u4fe1\u3002 -->",
    "<! \u5bc6\u94a5\u53ea\u5b58\u672c\u673a >",
    "The token is never shared.",
    "A password is never shared.",
    "<!-- token is never shared. -->",
    "a < b and c > d comparison note.",
    "token refresh is handled by the official OAuth flow.",
)
_R23_TPL_LEGAL = (
    "<!-- benign note -->",
    "<!x>",
    "<?pi?>",
    "<!-->",
    "<!-- token is never shared. -->",
)


