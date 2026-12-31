"""Runway/Midjourney doc pins + text normalization.

move-only 拆分自 test_runway_midjourney_connector.py 原 39-480 行
(常量/归一化/doc pin/strict json), 逐字搬移。
"""
import base64
import binascii
import functools
import html
import json
import math
import os
import re
import unicodedata
import zlib
from pathlib import Path
from urllib.parse import unquote, urlparse

import pytest

REPO = Path(__file__).resolve().parents[2]
DOC = REPO / "docs" / "runway-midjourney-connect.md"
TEMPLATES = REPO / "fleet-kit" / "templates"
MCP_TEMPLATE = TEMPLATES / "runway-mcp.json"
ENV_TEMPLATE = TEMPLATES / "runway-dev-api.env.example"
OFFICIAL_MCP_URL = "https://mcp.runwayml.com/mcp"

# The doc may link exactly these official URLs, nothing else: an
# added link, a spoofed host, a nonstandard port, userinfo, or an
# arbitrary path on an official host all change the set and fail.
OFFICIAL_DOC_URLS = {
    "https://mcp.runwayml.com/mcp",
    "https://api.dev.runwayml.com",
    "https://docs.dev.runwayml.com/",
    "https://runway.com/mcp",
    "https://help.runwayml.com/hc/en-us/articles/"
    "51931843164691-Connecting-to-Runway-MCP",
    "https://docs.midjourney.com/hc/en-us/articles/"
    "32013696484109-Community-Guidelines",
    "https://docs.midjourney.com/hc/en-us/articles/"
    "32083055291277-Terms-of-Service",
}
# Hosts named in the doc, with or without a scheme (dev.runwayml.com
# is mentioned bare). A scheme-less spoof host fails this set too.
OFFICIAL_DOC_HOSTS = {
    "mcp.runwayml.com",
    "dev.runwayml.com",
    "api.dev.runwayml.com",
    "docs.dev.runwayml.com",
    "runway.com",
    "help.runwayml.com",
    "docs.midjourney.com",
}

# Exact whole lines (stripped) carrying the guardrails and the
# Midjourney boundary. Rewording or negating any of them fails;
# adding a harmless line elsewhere does not.
EXACT_DOC_LINES = (
    "结论先行: Runway 可以做官方连接器, Midjourney 不能. 两家都不是",
    "就是 Claude Code `.mcp.json` 形状, 远程条目必须带",
    '`"type": "http"`, 只有 url 无 type 会被当 stdio 跳过.',
    "`claude mcp add --transport http runway https://mcp.runwayml.com/mcp`",
    '- Cursor: 远程条目用 url-only 形状 (与仓库既有',
    '`{"mcpServers": {"runway": {"url": "https://mcp.runwayml.com/mcp"}}}`',
    "- MCP 只走 Credits Mode: Pro/Max 的 Unlimited Mode 与 legacy",
    "Explore Mode 在 MCP 里都不适用, app 里免费的 upscale 等生成",
    "经 MCP 也收费. 想不花 credits 只能回 Runway app 用",
    "Unlimited Mode, 不要指望 MCP 免费.",
    "- 客户端审批设逐次确认: 生成前必须经用户逐次确认. 官方说明",
    "这类客户端要改成 Always ask (如 ChatGPT 的插件权限里选",
    "10 次生成; 单次估价超过当前余额 10%, 或累计估价达到用户",
    "2026-12-17 核查: Midjourney 没有公开官方 API, 没有 API key,",
    "自动化交互严格禁止, 违规账号可被封. 出处:",
    "按舰队规则不碰, 也不做逆向或浏览器自动化绕过. 不要用第三方",
    "Midjourney API 中转.",
    "- 用户本人手动在 Midjourney 网页/Discord 生成, 把图片文件发进",
)


EXPECTED_DOC_LINES = (
    '# Runway / Midjourney 连接器评估 (2026-12-17 核查)',
    '结论先行: Runway 可以做官方连接器, Midjourney 不能. 两家都不是',
    'agent 本体 (没有可带入的用户历史会话与任务通道), 所以都不做',
    'Hubay 成员, 只按工具连接器处理: Hubay 里的 agent 调用它生成',
    '媒体, 身份与任务仍在 Hubay.',
    '## Runway: 官方 API + 官方托管 MCP, 公测用户自带账号',
    'Runway 有两条官方路线, 都按公测用户自带账号/密钥设计, 不以任何',
    '单个用户的账号额度为前提, Hubay 不代付, 不共享密钥:',
    '1. 托管 MCP (首选, agent 侧): `https://mcp.runwayml.com/mcp`,',
    'Streamable HTTP, 用户用自己的 Runway 账号 OAuth 登录授权, 无',
    'API key 进配置文件, 生成消耗该用户自己账号的 credits. 首次',
    '调用时由用户本人在浏览器完成授权. OAuth 授权范围含',
    '`api:read_write`: 授权即允许该客户端以你的账号读取并写入/',
    '生成, 只在你信任的客户端里授权, 不用时在 Runway 账号里撤销.',
    '分客户端加法 (不要把一种形状套到所有客户端):',
    '- Claude Code: 模板 `fleet-kit/templates/runway-mcp.json`',
    '就是 Claude Code `.mcp.json` 形状, 远程条目必须带',
    '`"type": "http"`, 只有 url 无 type 会被当 stdio 跳过.',
    '也可以用命令添加:',
    '`claude mcp add --transport http runway https://mcp.runwayml.com/mcp`',
    '- Cursor: 远程条目用 url-only 形状 (与仓库既有',
    '`fleet-kit/templates/cursor-mcp-remote.json` 同形状):',
    '`{"mcpServers": {"runway": {"url": "https://mcp.runwayml.com/mcp"}}}`',
    '- 其他 MCP 客户端: 按该客户端文档选 Streamable HTTP 传输,',
    'URL 只填上面的官方地址.',
    '2. Developer API (备选): 开发者账号在 dev.runwayml.com 自行开通,',
    'API key 由用户自己保管, 只放 Hub 密钥库或 agent 运行环境变量',
    '`RUNWAYML_API_SECRET`, 绝不进聊天, 帖子, 仓库或 Hubay 成员',
    '档案. 占位模板见 `fleet-kit/templates/runway-dev-api.env.example`.',
    '请求 base URL 是 `https://api.dev.runwayml.com`, 每请求带',
    '`Authorization: Bearer <key>` 与',
    '`X-Runway-Version: 2024-11-06` 两个头.',
    '官方文档: https://docs.dev.runwayml.com/ , MCP 产品页:',
    'https://runway.com/mcp , MCP 官方说明:',
    'https://help.runwayml.com/hc/en-us/articles/51931843164691-Connecting-to-Runway-MCP',
    '选型说明 (与并行 PR #313 的口径对齐): Hubay app 目录里的',
    'Runway 连接器走 Developer API key, 密钥存设备安全存储, 供 app',
    '内连接状态与调用; 本文档的托管 MCP 是 agent 侧路线, OAuth 登录,',
    '不存 API key. 两条路消耗的 credits 口径不同 (Dev API 扣开发者',
    '项目余额, MCP 扣 Runway 账号 credits 且只走 Credits Mode),',
    '不要混用同一把 key, 也不要把 Dev API key 填进 MCP 配置.',
    '工具面 (以连接后 list-tools 实时枚举为准, 不写死): whoami,',
    'list_workspaces, show_plans_and_credits, generate_video,',
    'generate_image, edit_video, upscale, generate_speech/music,',
    'get_task 等. 生成是异步任务, 先 get_task 查状态再报成功.',
    '护栏 (credits 是用户自己的钱):',
    '- MCP 只走 Credits Mode: Pro/Max 的 Unlimited Mode 与 legacy',
    'Explore Mode 在 MCP 里都不适用, app 里免费的 upscale 等生成',
    '经 MCP 也收费. 想不花 credits 只能回 Runway app 用',
    'Unlimited Mode, 不要指望 MCP 免费.',
    '- 客户端审批设逐次确认: 生成前必须经用户逐次确认. 官方说明',
    '指出, 有的客户端默认 Allow low-risk 会不经询问就启动生成;',
    '这类客户端要改成 Always ask (如 ChatGPT 的插件权限里选',
    'Always ask), 并在对话里先交代 "Always ask me before you',
    'start any generation with Runway".',
    '- 生成前先 show_plans_and_credits 核余额并报估价; 估价只是',
    '近似, 实际扣费以 Runway 账单为准. 每次生成含重试与重新',
    '生成都收费, 失败重试前先确认上一笔状态.',
    '- 次数/预算阈值 (示例, 用户可改小): 每个工作流默认最多',
    '10 次生成; 单次估价超过当前余额 10%, 或累计估价达到用户',
    '预设预算 (如 500 credits) 时, 停下经用户确认再继续.',
    '熔断防 agent 循环烧 credits.',
    '- 失败或超时不直接重发: 先 get_task / list_recent 确认没生成,',
    '再决定重试, 避免重复扣费.',
    '- 产物 URL 会过期 (官方口径 24-48 小时), 生成完立即下载落盘.',
    '- 模型与套餐可用性以 show_plans_and_credits 与套餐页为准,',
    '不猜套餐门槛, 不擅自换模型.',
    '未实测项 (UNKNOWN): 本模板未用公测用户账号做 OAuth 登录加真实',
    '生成全程验证, 也未在 Cursor / Claude Code 真机客户端逐一实测',
    '加载; 套餐是否含 MCP 以 Runway 官方定价页和用户账号',
    'show_plans_and_credits 结果为准.',
    '## Midjourney: 无公开官方 API, 不做连接器',
    '2026-12-17 核查: Midjourney 没有公开官方 API, 没有 API key,',
    '没有开发者文档; 官方 Community Guidelines 明说不提供 API,',
    '自动化交互严格禁止, 违规账号可被封. 出处:',
    'https://docs.midjourney.com/hc/en-us/articles/32013696484109-Community-Guidelines',
    '与 Terms of Service:',
    'https://docs.midjourney.com/hc/en-us/articles/32083055291277-Terms-of-Service',
    '2025 年的 Enterprise API 只是意向征集, 无文档, 价格与上线时间.',
    '2026-10-10 官方还开过限量 MCP 测试: 申请制, 只面向纯创意/',
    '艺术用途, 明说 not for SaaS products, 不是公开 API/MCP 发布,',
    '不推翻"不做连接器"结论; Hubay 不申请, 不冒充测试资格.',
    '市面上的 Midjourney API 都是第三方非官方自动化, 有封号风险,',
    '按舰队规则不碰, 也不做逆向或浏览器自动化绕过. 不要用第三方',
    'Midjourney API 中转.',
    '替代路径:',
    '- 用户本人手动在 Midjourney 网页/Discord 生成, 把图片文件发进',
    'Hubay 任务, agent 继续加工. 这是唯一合规的 Midjourney 用法.',
    '- 需要程序化生图时走有官方 API/MCP 的服务, 例如上面的 Runway',
    'generate_image, 或其他已连接的官方生图 API.',
    '- 若 Midjourney 日后发布官方 API/MCP 文档, 再按本文件 Runway',
    '同款模式 (用户自带账号, OAuth 优先, credits 护栏) 接入.',
    '守卫定位: 本文件与模板的扫描守卫是纵深提示层, 非权威判定;',
    '残余族以测试文件末尾的限制钉清单 (strict xfail) 为准;',
    '真凭据防护以格式白名单主干为准 (模板本体无 key).',
)


# Unicode confusables skeleton (B-ESC-R53): the closed
# TR39-derived fold map already shipped in the repo
# (app.unicode_fold, generated, consistency-pinned)
# replaces the hand table. ASCII entries are excluded
# (a separator must never fold into a letter); dot
# equivalents stay as separator-class folds for host
# scanning. Residual non-ASCII letters the skeleton
# does not fold (Armenian/Greek visual homoglyphs)
# become a single-char wildcard in label matching
# (_components), so no script is enumerated.
import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.unicode_fold import UNICODE_FOLD_MAP as _FOLD_MAP
_CONFUSABLES = {
    cp: folded for cp, folded in _FOLD_MAP.items()
    if cp > 127 and folded.isalnum()}
_CONFUSABLES.update({
    0x3002: ".", 0xFF0E: ".", 0x2024: ".", 0xFF61: "."})
# mu/micro dual reading: skeleton folds to u, the
# visual reading is m (masterkey). _views adds the
# m-reading as an extra union view when present.
_MU_CHARS = "\u03bc\u00b5"


_ESCAPED_BACKSLASH = "\ue000"
# One escape decoder for every spelling family (B4-3-R1-R1):
# \\u{...}, \\uXXXX, \\xHH, \\UXXXXXXXX and the one-letter
# family all fold to their codepoint here, in one place. No
# per-spelling or per-codepoint separator list exists anywhere
# below: whether a decoded character is a separator is decided
# once, by class, in _is_separator_char.
# Brace escapes take any digit count (B4-3-R1-R1-R1): a JS
# consumer reads \\u{0000006d} as m (leading zeros, value
# <= 0x10FFFF), so the spelling's digit length is not
# enumerated here either -- any count folds to its codepoint,
# and only the value bound keeps \\u{110000} literal.
_ESCAPE_RE = re.compile(
    r"\\\\|\\u\{(?P<ub>[0-9a-fA-F]+)\}"
    r"|\\u(?P<u>[0-9a-fA-F]{4})"
    r"|\\x\{(?P<xb>[0-9a-fA-F]+)\}"
    r"|\\x(?P<x>[0-9a-fA-F]{2})"
    r"|\\U(?P<big>[0-9a-fA-F]{8})"
    r"|\\(?P<oct>[0-7]{3})"
    r'|\\(?P<one>["\\/bfnrtv])'
)
# The one-letter escapes a JSON/JS consumer reads as
# whitespace/control characters (B4-3-R): without these, a
# template value split by a JSON whitespace escape kept its
# letters in the scan stream and split-base64 / m<esc>j forms
# leaked, while the \u000a spelling already blocked.
_JSON_ESCAPES = {
    "n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f",
    "v": "\v", "/": "/", '"': '"',
}
# The escape spelling that may follow an escaped backslash
# (the second layer): same families as _ESCAPE_RE, anchored.
_ESCAPE_SPELLING_RE = re.compile(
    r"u\{([0-9a-fA-F]+)\}|u([0-9a-fA-F]{4})"
    r"|x\{([0-9a-fA-F]+)\}|x([0-9a-fA-F]{2})"
    r"|U([0-9a-fA-F]{8})|([0-7]{3})"
)


def _escape_codepoint(digits):
    """Codepoint of an escape spelling's hex digits, any
    digit count: leading zeros are stripped before the int
    parse, so a 20-digit (or longer) brace spelling folds
    exactly like its short form and an over-range value
    stays over-range instead of overflowing the parse."""
    stripped = digits.lstrip("0") or "0"
    if len(stripped) > 6:
        return 0x110000
    return int(stripped, 16)


def _escape_value(match):
    """Codepoint of one escape match, every spelling
    family (B-ESC-R52): hex brace/plain and 3-digit
    octal fold through the same value bound. The
    spelling regex's octal alternative is group 6."""
    groups = match.groupdict()
    if groups.get("oct"):
        return int(groups["oct"], 8)
    digits = next(
        (groups.get(k) for k in ("ub", "u", "xb", "x", "big")
         if groups.get(k)), None)
    if digits is not None:
        return _escape_codepoint(digits)
    if match.lastindex == 6:
        return int(match.group(6), 8)
    return _escape_codepoint(match.group(match.lastindex))


def _is_separator_char(ch):
    """The single separator classification (B4-3-R1-R1): a
    decoded character that is not alphanumeric is a separator
    -- whitespace of every Unicode flavour (space, tab, LF,
    VT, FF, CR, NEL U+0085, NBSP, U+2003, U+2028, U+3000),
    punctuation, symbols, controls and format characters all
    split a token the same way, however they were spelled.
    An alphanumeric decoded character is letter/digit text."""
    return not ch.isalnum()


def _decode_escapes(text):
    r"""Decode the backslash escape family (\\u{...},
    \\uXXXX, \\xHH, \\UXXXXXXXX, the one-letter
    whitespace/control escapes and \\/ / \\" / \\v) so an
    escaped spelling scans as the character a JSON/JS/Python
    consumer would read. Consumer model, one rule for every
    spelling family and every layer (B4-3-R3, B4-3-R1-R1):
    the spelling after an escaped backslash is decoded to its
    codepoint generically and classified once by
    _is_separator_char -- a separator-producing escape decodes
    through every layer to fixpoint, so \\n, \\u{000a},
    \\u0020, \\x20, \\u0085, \\u00a0, \\u2028,
    \\u3000, \u005cn, %5cn, %255cn and &#92;n all reach the
    separator a second consumer layer would read, at layer 2
    and layer 3 alike, in content and filenames. A
    doubly-escaped letter-producing escape is literal text
    mentioning an escape and stays legal in every spelling
    (\\u006d\\u006a, \\u{6d}\\u{6a}, \\x6d\\x6a),
    protected by a placeholder restored by _normalize after
    the fixpoint loop; only the outermost letter escape
    decodes. Surrogate pairs join."""
    def repl(match):
        if match.group(0) == "\\\\":
            rest = text[match.end():match.end() + 1]
            if rest in _JSON_ESCAPES or rest == "\\":
                # Escaped backslash feeding a one-letter
                # separator escape: emit one backslash and let
                # the fixpoint loop decode it on the next pass.
                return "\\"
            spelling = _ESCAPE_SPELLING_RE.match(
                text, match.end()
            )
            if spelling:
                code = _escape_value(spelling)
                if code <= 0x10FFFF and _is_separator_char(
                    chr(code)
                ):
                    # Separator escape in any spelling (brace,
                    # x, U, space codepoint, Unicode space):
                    # same fixpoint treatment as \\n above.
                    return "\\"
            return _ESCAPED_BACKSLASH
        if match.group("one"):
            return _JSON_ESCAPES[match.group("one")]
        code = _escape_value(match)
        return chr(code) if code <= 0x10FFFF else match.group(0)

    decoded = _ESCAPE_RE.sub(repl, text)
    return re.sub(
        r"([\ud800-\udbff])([\udc00-\udfff])",
        lambda m: chr(
            0x10000
            + ((ord(m.group(1)) - 0xD800) << 10)
            + (ord(m.group(2)) - 0xDC00)
        ),
        decoded,
    )


@functools.lru_cache(maxsize=32)
def _normalize(text):
    """Unified scan-normalisation pipeline (fixed order).

    decode (HTML entities + percent + backslash escapes,
    bounded fixpoint, separator escapes through every layer;
    see _decode_escapes for the consumer model) -> NFKC ->
    NFD combining-mark strip (m + U+0301 scans as m) ->
    format/zero-width drop -> homoglyph fold. Every later
    view (compact, leet, rot13, decode-inspect) is taken over
    this normalised text, never over raw text: rot13 of raw
    text corrupts an escape (\n -> \a) before it can decode
    (B4-3-R1). Fullwidth,
    zero-width-split, homoglyph, Greek-mu and combining-mark
    spellings scan the same as the plain token. This aggressive
    view is for scans only; doc pin identity is conservative
    (see _assert_doc_pin).
    """
    folded = text
    for _ in range(8):
        decoded = _decode_escapes(unquote(html.unescape(folded)))
        if decoded == folded:
            break
        folded = decoded
    folded = folded.replace(_ESCAPED_BACKSLASH, "\\")
    # Skeleton fold both sides of NFKC (B-ESC-R53):
    # enclosed/parenthesised letters expand under NFKC
    # into bracketed forms only the pre-fold catches,
    # and NFKC output may itself be foldable.
    folded = folded.translate(_CONFUSABLES)
    folded = unicodedata.normalize("NFKC", folded)
    folded = unicodedata.normalize("NFD", folded)
    folded = "".join(
        ch for ch in folded
        if unicodedata.category(ch) not in ("Cf", "Mn", "Me")
    )
    folded = unicodedata.normalize("NFC", folded)
    folded = folded.translate(_CONFUSABLES)
    # Residual non-ASCII letters: wildcard marker for
    # label matching (single char, see _components).
    return "".join(
        "\u0001" if ord(ch) > 127 and ch.isalpha() and not (0x2E80 <= ord(ch) <= 0x9FFF or 0xF900 <= ord(ch) <= 0xFAFF) else ch
        for ch in folded)


def _read_doc():
    # Raw text: pin identity is conservative; scans normalise
    # their own view (see _assert_no_false_claims).
    return DOC.read_text(encoding="utf-8")



def _assert_doc_pin(doc):
    """Whole-doc structural pin (conservative identity).

    Non-empty stripped lines, with verbatim duplicates of a legal
    line collapsed to their first occurrence, must equal
    EXPECTED_DOC_LINES exactly. Any appended / reworded / deleted
    / reordered line fails regardless of wording or tokens.
    """
    seen = []
    for line in doc.splitlines():
        stripped = line.strip()
        if stripped and stripped not in seen:
            seen.append(stripped)
    assert seen == list(EXPECTED_DOC_LINES), (
        "doc lines differ from verbatim pin; new/changed lines "
        "must update EXPECTED_DOC_LINES in the same reviewed PR: "
        f"extra={[l for l in seen if l not in EXPECTED_DOC_LINES]!r} "
        f"missing={[l for l in EXPECTED_DOC_LINES if l not in seen]!r}"
    )



def _assert_no_false_claims(raw_doc):
    # The whole-doc pin is the admission rule: any new,
    # reworded, deleted or reordered line fails whatever
    # wording it uses, so no synonym/token blacklist decides
    # admission any more (ruling A: enumeration deleted).
    _assert_doc_pin(raw_doc)


def _strict_json(raw):
    """Parse JSON rejecting duplicate keys and NaN/Infinity constants.

    Python's default parser is last-wins on duplicate keys and accepts
    NaN/Infinity, which strict MCP clients reject or read differently;
    the template must not rely on either leniency.
    """

    def no_duplicates(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(f"duplicate JSON key: {key}")
            obj[key] = value
        return obj

    def no_constants(name):
        raise ValueError(f"non-strict JSON constant: {name}")

    return json.loads(
        raw, object_pairs_hook=no_duplicates, parse_constant=no_constants
    )


