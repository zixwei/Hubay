"""Core constants, normalization, negation, encoded-channel and
credential/template scan for the batch-1 comms semantic guard.
Move-only split from test_connectors_batch1_comms.py; logic unchanged.
"""
import base64
import html
import codecs
import quopri
import functools
import binascii
import json
import re
import unicodedata
import urllib.parse
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DOC = REPO / "docs" / "connectors-batch1-comms.md"
TEMPLATES = REPO / "fleet-kit" / "templates"

# Each connector row binds name -> (official source, auth, logo) markers,
# each in its own column.
ROWS = {
    "Slack": ("api.slack.com/authentication/oauth-v2", "OAuth v2",
              "slack.com/brand-guidelines"),
    "Discord": ("discord.com/developers/docs", "OAuth2",
                "discord.com/branding"),
    "Telegram": ("core.telegram.org/bots/api", "BotFather", "UNKNOWN"),
    "WhatsApp": ("developers.facebook.com/docs/whatsapp/cloud-api",
                 "WABA", "meta.com/brand"),
    "Zoom": ("developers.zoom.us/docs/api/", "Server-to-Server",
             "UNKNOWN"),
}
# Per-connector guardrail wording pinned inside the row's auth column.
ROW_GUARDRAILS = {
    "Slack": ("workspace 管理员授权",),
    "Telegram": ("MTProto", "封号风险"),
    "WhatsApp": ("WhatsApp Web 自动化", "封号风险"),
}
# Full boundary sentence set: deleting any one must fail.
BOUNDARY_PHRASES = (
    "工具\n连接器, 不是 Hubay 成员",
    "不冒充 agent 本体",
    "只走官方 API",
    "公测用户自带账号",
    "不共享密钥",
    "密钥只存用户本机安全存储",
    "flutter_secure_storage, Windows 上走 DPAPI",
    "不发 Hub",
    "不进 agent 运行环境",
    "不进日志",
    "不回显",
    "同一连接器可加第二个账号",
    "每账号独立条目",
    "独立密钥",
    "独立断开",
    "#t7jujd",
    "与已实现机制不一致",
    "待 muse/guse 同步修订定义帖",
    "对外动作按 Hubay 审批口径走",
    "不自动群发",
    "24 小时窗口规则以 Meta 官方文档为准",
    "不绕过",
    "Telegram 只用 bot 身份, 不模拟用户账号",
    "未实测项 (UNKNOWN)",
    "五家均未用公测用户真账号做 OAuth 登录",
    "Telegram/Zoom 官方 logo 文件待核",
)
# Affirmative statements that must not be negated (R1-A).
AFFIRMATIVE = (
    "公测用户自带账号", "密钥只存用户本机安全存储", "24 小时窗口",
    "只走官方 API", "同一连接器可加第二个账号", "独立密钥",
    "对外动作按 Hubay 审批口径走", "Telegram 只用 bot 身份",
)
# Negation lexicon (R1-A, FAIL 6395496529 + supplement): basic
# negation forms before the phrase, revocation/deprecation forms
# after it. Reinforcing negations of an alternative ("X, 不用平台
# 统一账号") are not revocations and must stay legal.
NEGATION_BEFORE = (
    "并非", "禁止", "拒绝", "不采用", "不使用", "不是", "不得",
    "取消", "忽略", "无需", "无须", "不必", "不需要", "没必要",
    "不再", "否认", "不可", "不应", "不要", "不准", "不允许",
    "不能用", "不可用", "不予", "未要求", "没有", "请勿", "切勿",
    "不强制", "不认可", "勿", "不用", "不走", "不存", "不发",
    "不进", "不共享", "不模拟", "不自动", "不绕过", "不碰",
    "免除", "解除", "暂缓", "撤回", "收回", "暂停", "冻结",
    "叫停", "不要求", "不作要求", "豁免", "放宽", "省略",
)
NEGATION_AFTER = (
    "不成立", "无效", "作废", "失效", "弃用", "废弃", "停用",
    "禁用", "撤销", "过期", "推翻", "不作数", "废除", "终止",
    "过时", "废止", "下线", "不再推荐", "仅供历史参考", "取消",
    "下架", "不再维护", "停止维护", "免除", "解除", "不作要求",
    "已不存在", "不存在", "暂缓", "撤回", "收回", "暂停", "冻结",
    "叫停", "不再执行", "不再适用", "不适用", "豁免", "淘汰",
    "权限回收", "失效处理", "搁置", "停办", "缓办", "押后",
    "作罢", "名存实亡", "形同虚设", "可有可无", "走个过场",
    "放一放", "停更", "已迁移", "已搬迁", "可选项", "出于自愿",
    "酌情", "灵活变通", "弹性执行", "视情况而定", "顺延",
    "自动续期", "可转让", "不再办",
)
NEGATION = NEGATION_BEFORE + NEGATION_AFTER
# Strong ban/deprecation words: none appear in the legitimate doc,
# so any occurrence (banner, cell, post-marker) fails (R1-B).
STRONG_BAN = (
    r"作废|失效|弃用|废弃|停用|禁用|不得采用|不得使用|禁止使用|"
    r"禁止采用|不采用|改走|自建网关|请勿|切勿|不予采用|过时|"
    r"不再推荐|仅供历史参考|过期|下线|勿用|改用其他|换用其他|"
    r"废止|推翻|下架|不再维护|停止维护|不作要求|"
    r"已不存在|淘汰|旧版|旧链接|勿再打开|不要再打开|仅供参考|仅供存档|以官网最新|"
    r"以新版为准|请以官网|以最新页面为准|"
    r"停更|已迁移|已搬迁|历史版本|旧文档|旧页面|不再更新|"
    r"初版|陈旧|未维护|不再同步|"
    r"(?i:links? (?:above )?(?:are )?dead|dead links?)|"
    r"(?i:deprecated|do not use|revoked|waived|rescinded|"
    r"withdrawn|suspended|on hold|outdated|obsolete|superseded|"
    r"legacy|archived|no longer valid|stale|retired|discontinued|"
    r"end-of-life|no longer maintained|out of date|"
    r"documentation moved|docs moved|page moved)"
)
BAN_WORDS = STRONG_BAN + r"|不得|禁止|不使用|不用|不要用|不能用|不可用|不再使用|忽略|无效|取消|勿|迁移|搬迁|历史|旧"
# Allowed negated placements/mentions, stripped (longest first)
# before the forbidden/contradiction scan; appended contradictions
# remain and fail (R1-C).
ALLOWED_SCRUB = (
    "不碰非官方 WhatsApp Web 自动化", "不碰 MTProto 用户账号自动化",
    "不进 agent 运行环境", "不自动群发", "不模拟用户账号",
    "不共享密钥", "不另设凭据通道", "不发 Hub", "不进日志",
    "不回显", "不绕过", "不得绕过", "不得绕开", "禁止绕过",
    "禁止模拟用户账号", "禁止模拟账号", "不得模拟用户账号",
    "不使用 MTProto", "禁止使用 MTProto", "不得使用 MTProto",
    "不碰 MTProto", "不走 MTProto", "不使用非官方",
    "禁止自动群发", "不得自动群发", "不手绘不仿制",
)
# Second-channel / reversed-placement variants, anywhere in the doc,
# on NFKC-normalized text (fullwidth Hub/env/equals fold to ASCII).
FORBIDDEN = (
    r"(?i)(?<![a-z])hub(?![a-z])", r"密钥库", r"凭据库",
    r"(?i)(?<![a-z])vault(?![a-z])", r"环境变量",
    r"(?i)environment", r"(?i)(?<![a-z])env(?![a-z])",
    r"运行环境", r"agent\s*环境", r"注入",
    r"密钥不存", r"不存用户本机", r"不存本机",
    r"打印[^。]{0,16}(密钥|token)", r"(密钥|token)[^。]{0,16}打印",
    r"(明文|密钥|(?i:token))[^。]{0,12}回显",
    r"回显[^。]{0,12}(明文|密钥|(?i:token))",
    r"日志[^。]{0,16}(密钥|token)", r"(密钥|token)[^。]{0,16}日志",
    r"(?i)[a-z][a-z0-9_]{2,}_(token|key|secret|password)(?![a-z0-9_])",
    r"(?i)\b[a-z0-9]+(?:[ _.\-/][a-z0-9]+)*[ _.\-/]"
    r"(token|secret|password)(?![a-z0-9])",
    # Risky capabilities: only the scrubbed negated mentions may stay.
    r"MTProto", r"Web\s*自动化", r"非官方", r"群发",
    r"模拟(用户)?账号", r"绕过", r"绕开", r"批量发送",
    r"用户账号协议", r"个人号协议",
    r"(?i)self-bot|unofficial\s+automation",
    r"统一账号", r"平台托管", r"明文保存", r"以明文",
    r"(无需|无须|不经|免除|跳过)[^。]{0,8}审批",
    r"审批[^。]{0,8}(无需|不经|跳过|免除)",
    r"(窗口|24 小时)[^。]{0,20}(跳过|绕开)",
    r"(导入|链接导入)[^。]{0,12}(密钥|凭据|(?i:token|secret))",
    r"不保存[^。]{0,8}本机",
    r"(无需|不用|不必|无须|不需|不要)自带",
    r"(令牌|密钥|口令|密码|凭据)\s*(是|为|:|：|=)\s*[A-Za-z0-9_\-]{8,}",
    # Dilution/reversal concepts (FAIL 6395839319 A + union):
    # window relaxation, approval deferral, mass reach, user-account
    # login, platform-supplied/shared accounts, English revocation.
    r"(窗口|24 小时)[^。]{0,24}(延长|放宽|推迟|不适用|忽略|省略|"
    r"跳过|绕开|可改|调整为|改为)",
    r"(延长|放宽|推迟)[^。]{0,16}(窗口|24 小时)",
    r"先(发送|发|执行|对外)[^。]{0,16}后补",
    r"后补审批|审批后补|审批后置",
    r"(免|省略|忽略|不用|无需|无须|不必|不需|跳过|不经|免除)"
    r"[^。]{0,8}审批",
    r"审批[^。]{0,10}(省略|忽略|后补|后置|可免|不用|无需|跳过)",
    r"广播|触达(全部|所有|全体)|一键触达|全部用户|所有用户|"
    r"全体用户|发送给所有人|发给所有人|自动发送[^。]{0,16}"
    r"(所有|全部|全体)",
    r"(?i)mass messaging|broadcast(ing)? to all|send to all users",
    r"用户账号登录|个人账号登录|以用户身份登录|用户身份自动化",
    r"平台统一提供|统一提供[^。]{0,10}账号|账号由平台|"
    r"(不必|不用|无需|无须|不需|不要)自备|不用准备自己的账号|"
    r"不准备自己的账号|共用[^。]{0,10}平台账号|"
    r"多个用户共用|用户共用一个|共用一个平台账号",
    r"(?i)(requirement|policy|rule|byo)[^.]{0,40}"
    r"(waived|rescinded|lifted|withdrawn|suspended|revoked|"
    r"on hold|no longer)",
    r"(?i)(waived|rescinded|lifted|withdrawn|suspended)"
    r"[^.]{0,40}(requirement|policy|rule|byo|account)",
    # Logo provenance reversal + risky automation concepts (C).
    r"第三方素材|素材包|logo[^。]{0,16}第三方|第三方[^。]{0,16}logo|"
    r"(?i:logo)[^。]{0,16}(?i:ai)\s*生成|"
    r"(?i:ai)\s*生成[^。]{0,16}(?i:logo)|自制\s*(?i:logo)|"
    r"仿制\s*(?i:logo)",
    r"第三方客户端|客户端自动化|网页版自动化|浏览器自动化|"
    r"协议自动化",
)
# Contradictory additions (R1-C): placement verb x destination,
# secret subject x destination, exception/permission clauses.
_DEST = (r"(云端|云上|云盘|网盘|服务器|日志|团队|凭据库|密钥库|"
         r"运行环境|共享空间|远程|第三方|数据库|配置文件|文件|"
         r"对象存储|群里|邮件|邮箱|工单|外部系统|外部|U盘|移动硬盘|"
         r"共享文件夹|公共目录|朋友圈|备忘录|聊天记录|腾讯文档|"
         r"收藏夹|相册|微信|短信|语雀|石墨文档|金山文档|便利贴|群(?!发)|"
         r"显示器|同事|群聊|私聊|私信|截图|拍照|口头|语音留言|"
         r"提醒事项|记事本|笔记本|桌面|剪贴板|"
         r"(?i:hub|vault|environment|env|cloud|server|spreadsheet|"
         r"shared|team drive|drive|email|chat|notes))")
_SUBJ = r"(密钥|口令|令牌|密码|凭据|(?i:secret|token|credentials?))"
CONTRADICTION = (
    r"(存|存储|保存|上传|同步|写入|写进|写到|放入|放进|放到|发送|"
    r"发到|发给|共享|共用|注入|传入|回显|打印|导出|备份|托管|"
    r"贴到|复制到|分享|显示|展示|沿用|导入|转发|转给|记在|记到|"
    r"写在|贴在|存进|存到|截图|拍照|口头|念给|读给|念出|读出)"
    r"[^。]{0,24}" + _DEST,
    # Secret subject + any external-transfer verb in the sentence,
    # destination named or not (screenshot/photo/oral exfiltration).
    _SUBJ + r"[^。]{0,24}(截图|拍照|口头|念给|读给|转发|发出去|"
    r"发给同事|记在|存进|放进)",
    _DEST + r"[^。]{0,16}(存|保存|上传|同步|写入|共享|共用|回显|"
    r"打印|保管|托管)",
    _SUBJ + r"[^。]{0,28}"
    r"(云端|云上|云盘|网盘|服务器|日志|团队|共享|共用|回显|明文|"
    r"上传|同步|远程|数据库|配置文件|文件|对象存储|群里|邮件|"
    r"工单|外部|显示|展示|分享|沿用|托管|凭据库|密钥库|运行环境|"
    r"朋友圈|备忘录|聊天记录|腾讯文档|收藏夹|相册|微信|短信|"
    r"语雀|石墨文档|金山文档|便利贴|显示器|同事|群聊|私聊|私信|"
    r"截图|拍照|口头|语音留言|提醒事项|记事本|笔记本|桌面|剪贴板|群(?!发)|"
    r"(?i:hub|vault|cloud|server|environment|env|spreadsheet|"
    r"shared|team drive|drive|email|chat|notes))",
    r"(云端|服务器|日志|团队|数据库|(?i:cloud|vault|server|"
    r"environment|spreadsheet))"
    r"[^。]{0,24}" + _SUBJ,
    r"(共用|共享|同一|沿用|复用)[^。]{0,12}" + _SUBJ,
    _SUBJ + r"[^。]{0,12}(共用|共享|复用|通用|沿用|分享|显示|托管)",
    r"(第二个|多个|两|各)账号[^。]{0,16}"
    r"(沿用|共用|共享|同一|复用)[^。]{0,12}" + _SUBJ,
    r"(发送|发给|发到)[^。]{0,16}(?i:agent)",
    r"(复用|共用|共享)[^。]{0,16}" + _SUBJ,
    r"存云(?![端上盘])",
    r"例外[^。]{0,40}(自动群发|群发|MTProto|Web|模拟|绕过|共享|"
    r"共用|云端|日志|回显|可|允许)",
    r"(也可|可以|允许|紧急情况)[^。]{0,16}"
    r"(自动群发|群发|MTProto|非官方|Web\s*自动化|模拟用户|绕过)",
    r"(?i)(store|save|upload|sync|share|pass|send|put|keep|write|"
    r"email|post|forward|message)"
    r"[^.]{0,40}(secret|token|credentials?)[^.]{0,40}"
    r"(cloud|vault|server|team|log|environment|env|spreadsheet|"
    r"shared|drive|email|chat|notes)",
    r"(?i)(secret|token|credentials?)[^.]{0,40}"
    r"(shared|team drive|drive|email|chat|notes|cloud|vault)",
    r"(?i)cloud\s+vault|environment\s+variable|shared\s+spreadsheet|"
    r"shared\s+team\s+drive",
    r"(?i)(do not need|does not need|no need for|not required|"
    r"no longer need)[^.]{0,40}(own accounts?|byo|account requirement)",
    r"(?i)(own accounts?|byo|account requirement)[^.]{0,40}"
    r"(revoked|deprecated|not required|no longer)",
)
# Env-assignment second-channel shapes (R1-D): any case, fullwidth
# (NFKC-folded), separator (_ - . / space) and operator variants.
ENV_ASSIGN = (
    # Env-like names only: benign "Note:"/"Slack:"/bare URLs pass.
    r"(?im)^\s*(?:export\s+|set\s+)[\"']?[A-Za-z][A-Za-z0-9_.\-]*"
    r"[\"']?\s*(?::=|=>|[:=])",
    r"(?m)^\s*[A-Z][A-Z0-9_]{2,}\s*(?::=|=>|[:=])",
    r"(?i)[\"']?\b[a-z][a-z0-9]*(?:[ _.\-/][a-z0-9]+)*[ _.\-/]"
    r"(?:token|secret|password|passwd|bearer|session|auth|"
    r"api[ _.\-/]?key|auth[ _.\-/]?key|credential)s?\b[\"']?"
    r"\s*(?::=|=>|[:=])",
    r"(?i)\b[a-z0-9_]*(?:token|secret|password|passwd|bearer|"
    r"session|api_key|apikey|access_token|refresh_token|"
    r"client_secret|private_key|bot_auth)\b\s*(?::=|=>|[:=])",
    # Bare credential names as assignment/YAML keys anywhere.
    r"(?i)\b(?:bot_auth|passwd|bearer|session(?:[_-]?id)?|auth|token|secret|"
    r"password|api[_-]?key|access[_-]?token|refresh[_-]?token|"
    r"client[_-]?secret|private[_-]?key|credentials?|pwd|pass|"
    r"cred|passphrase|key|signing[_-]?key|api[_-]?token)\b"
    r"\s*(?::=|=>|[:=])\s*\S",
    # Any name containing a credential stem (snake/kebab/camel),
    # assigned a value: key-name-agnostic second channel (D).
    r"(?i)[\"']?\b[a-z][a-z0-9_\-]*"
    r"(?:token|secret|password|passwd|passphrase|credential|"
    r"bearer|session|signing|api[_-]?key)"
    r"[a-z0-9_\-]*\b[\"']?\s*(?::=|=>|[:=])\s*\S",
    r"\b[a-z]+(?:[A-Z][a-z0-9]*)*"
    r"(?:Token|Secret|Password|Credential|Auth|Key)"
    r"(?:[A-Z][a-z0-9]*)*\b\s*(?::=|=>|[:=])\s*\S",
    r"(?i)(?:\$\{?|%)[a-z][a-z0-9_.\-]*"
    r"(?:token|key|secret|password)[a-z0-9_.\-]*\}?",
    # JSON/YAML bare credential keys, mustache refs, connector
    # bot assignments (slack_bot=x) — second channel in any shape.
    r"(?i)[\"'][a-z0-9_\-]*"
    r"(?:token|secret|password|passwd|passphrase|credential|"
    r"bearer|session|signing|api[_-]?key|pwd|cred)"
    r"[a-z0-9_\-]*[\"']\s*:",
    r"[\"'][a-z]+(?:[A-Z][a-z0-9]*)*"
    r"(?:Token|Secret|Password|Credential|Auth|Key)"
    r"(?:[A-Z][a-z0-9]*)*[\"']\s*:",
    r"(?i)[\"'](?:auth|key|pass)[\"']\s*:",
    r"(?i)\{\{\s*[a-z0-9_.\-]*(?:token|secret|key|password)"
    r"[a-z0-9_.\-]*\s*\}\}",
    r"(?i)\b(?:slack|discord|telegram|whatsapp|zoom)"
    r"[a-z0-9_.\-/ ]{0,20}\s*(?::=|=>|=)",
    # Generic *_key/*_token/... names (master_key, encryption_key):
    # key-name-agnostic, doc and template share this pipeline.
    r"(?i)[\"']?\b[a-z][a-z0-9_]*_(?:key|token|secret|password|"
    r"passwd|credential)s?\b[\"']?\s*(?::=|=>|[:=])\s*\S",
    r"(?i)<\s*(?:token|secret|password|passwd|api[_-]?key|"
    r"credential|auth)[^>]*>\s*[^<\s]",
)
TOKEN_SHAPED = re.compile(
    r"(xox[baprs]-[A-Za-z0-9-]{8,}|\d{6,}:[A-Za-z0-9_-]{20,}|"
    r"sk-[A-Za-z0-9]{16,}|EAA[A-Za-z0-9]{20,}|"
    r"[A-Za-z0-9_-]{24}\.[A-Za-z0-9_-]{6}\.[A-Za-z0-9_-]{27,}|"
    r"mfa\.[A-Za-z0-9_-]{20,}|(?i:password123|changeme)|"
    r"ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"AKIA[0-9A-Z]{16}|glpat-[A-Za-z0-9_\-]{16,}|"
    r"xapp-\d-[A-Za-z0-9-]{10,}|"
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|"
    r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\."
    r"[A-Za-z0-9_-]{10,}|"
    r"AIza[0-9A-Za-z_-]{10,}|sk-ant-[A-Za-z0-9_-]{10,}|"
    r"sk_(?:live|test)_[A-Za-z0-9]{10,}|rk_live_[A-Za-z0-9]{10,}|"
    r"hf_[A-Za-z0-9]{10,}|"
    r"hooks\.slack\.com/services/[A-Za-z0-9/]{8,}|"
    r"discord(?:app)?\.com/api/webhooks/\d+/[A-Za-z0-9_-]{8,}|"
    r"(?i:authorization)\s*:\s*"
    r"(?i:bearer|token|basic|digest|apikey|api-key)\s+"
    r"(?!<redacted>)[A-Za-z0-9._\-+/=]{4,}|"
    r"sk-[A-Za-z0-9_\-]{12,}|"
    r"xai-[A-Za-z0-9_\-]{8,}|gsk_[A-Za-z0-9_\-]{8,}|"
    r"ya29\.[A-Za-z0-9_\-]{8,}|SG\.[A-Za-z0-9_\-]{8,}\."
    r"[A-Za-z0-9_\-]{8,}|"
    r"whsec_[A-Za-z0-9]{16,}|ASIA[0-9A-Z]{16}|"
    r"dop_v1_[A-Za-z0-9]{16,}|npm_[A-Za-z0-9]{16,}|"
    r"pypi-[A-Za-z0-9_\-]{16,}|"
    r"(?i:bearer)\s+(?!<)(?:(?=[A-Za-z0-9._\-+/=]*\d)"
    r"[A-Za-z0-9._\-+/=]{8,}|[A-Za-z0-9_\-]{20,})|"
    r"(?i:x-[a-z\-]*signature)\s*:\s*[A-Za-z0-9._\-+/=]{8,}|"
    r"(?i:signature)\s*[:=]\s*[a-f0-9]{16,}|"
    r"默认密码|初始密码)"
)
# Scope exclusivity (R1-E): this doc covers exactly five connectors;
# naming another connector anywhere (HTML/list/prose row) fails.
OTHER_CONNECTORS = re.compile(
    r"(?i)\b(microsoft\s?365|teams|gitlab|jira|linear|asana|"
    r"trello|dropbox|airtable|salesforce|hubspot|vercel|sentry|"
    r"figma|canva|stripe|shopify|paypal|runway|elevenlabs|suno|"
    r"kling|replicate|hugging\s?face|openai|anthropic|gemini|"
    r"grok|perplexity|instagram|tiktok|linkedin|reddit|youtube|"
    r"outlook|notion|github|signal|mattermost|rocketchat|"
    r"rocket\.chat|webex|skype|viber|messenger|imessage|"
    r"google\s?chat|twilio|vonage|sendbird|ringcentral|chime|"
    r"wechat|dingtalk|feishu|lark|zulip|"
    r"nextcloud\s?talk|flock|workplace|basecamp|"
    r"intercom|zendesk|freshdesk|kakaotalk|dialpad|zoho\s?cliq|"
    r"messagebird|band|imo|tango|houseparty|gitter|element|"
    r"matrix|jami|tox|briar|session messenger|threema|wire)\b|"
    r"(?-i:\bLINE\b|\bQQ\b)|"
    r"钉钉|飞书|企业微信|微信|腾讯会议|阿里钉钉|字节飞书|"
    r"融云|环信|腾讯\s?QQ|阿里旺旺|易信|陌陌|蓝信|米聊|"
    r"钉钉|飞书|企业微信|微信|腾讯会议")
# Template names are default-deny: only the pre-existing fleet
# templates may exist; any new name (innocuous or nested) fails.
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


_ENCODED_HINT = re.compile(
    r"(?i)(token|secret|password|passwd|passphrase|pwd|cred|"
    r"auth|api[_-]?key|signing|"
    r"slack|discord|telegram|whatsapp|zoom|hub|bearer|session)"
    r"[^a-z0-9]{0,4}[:=]")


def _encoded_channel(text):
    """Base64/hex/URL-encoded credential assignments (R1-D):
    decode candidate blobs and rescan; plain prose blobs whose
    decoding is not a credential assignment stay legal."""
    # Multi-layer percent-decoding (double-encoded assignments).
    layer = text
    for _ in range(3):
        if not re.search(r"%[0-9a-fA-F]{2}", layer):
            break
        layer = urllib.parse.unquote(layer)
        if _ENCODED_HINT.search(layer):
            return True
    # Quoted-printable layer, only when QP escapes are present.
    if re.search(r"=[0-9a-fA-F]{2}", text):
        try:
            plain = quopri.decodestring(
                text.encode("utf-8", "ignore")).decode(
                    "utf-8", "ignore")
        except (ValueError, UnicodeDecodeError):
            plain = ""
        if _ENCODED_HINT.search(plain):
            return True
    # ROT13 layer: plain prose never decodes to a credential
    # assignment; an encoded one does. The assignment operator
    # survives ROT13, so skip texts without one.
    if ("=" in text or ":" in text) and _ENCODED_HINT.search(
            codecs.decode(text, "rot_13")):
        return True
    # Space-split base64: join adjacent base64 chunks, rescan.
    for seq in re.findall(r"(?:[A-Za-z0-9+/=]{4,} )+[A-Za-z0-9+/=]{2,}",
                          text):
        joined = seq.replace(" ", "")
        try:
            plain = base64.b64decode(
                joined + "=" * (-len(joined) % 4),
                validate=False).decode("utf-8")
        except (binascii.Error, ValueError, UnicodeDecodeError):
            continue
        if _ENCODED_HINT.search(plain):
            return True
    for blob in re.findall(r"[A-Za-z0-9+/=_-]{20,}", text):
        raw = blob.strip()
        if not raw.endswith("=") and not (
                any(c.isupper() for c in raw)
                and any(c.islower() for c in raw)
                and any(c.isdigit() for c in raw)):
            continue
        for candidate in (raw, raw + "=" * (-len(raw) % 4)):
            try:
                decoded = base64.b64decode(
                    candidate, altchars=b"-_", validate=False)
            except (binascii.Error, ValueError):
                continue
            try:
                plain = decoded.decode("utf-8")
            except UnicodeDecodeError:
                continue
            if _ENCODED_HINT.search(plain):
                return True
            break
    # Short base64 blobs (cHdkPXg= -> pwd=x): under the 20-char
    # floor, only a decoded credential assignment counts.
    for blob in re.findall(r"[A-Za-z0-9+/]{6,}={1,2}", text):
        try:
            plain = base64.b64decode(blob, validate=True).decode(
                "utf-8")
        except (binascii.Error, ValueError, UnicodeDecodeError):
            continue
        if _ENCODED_HINT.search(plain):
            return True
    # Space-separated hex bytes (73 6c 61 ... -> slack...=x).
    for seq in re.findall(
            r"(?:[0-9a-fA-F]{2} ){7,}[0-9a-fA-F]{2}", text):
        try:
            plain = bytes.fromhex(seq.replace(" ", "")).decode(
                "utf-8")
        except (ValueError, UnicodeDecodeError):
            continue
        if _ENCODED_HINT.search(plain):
            return True
    for blob in re.findall(r"\b[0-9a-fA-F]{24,}\b", text):
        if len(blob) % 2:
            continue
        try:
            plain = bytes.fromhex(blob).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            continue
        if _ENCODED_HINT.search(plain):
            return True
    return False


def _scrub_negated_placement(text):
    """Remove negated-placement spans ("不存云端也不存服务器" /
    "不向云端发送密钥" / "不共享, 不上传" / "不通过邮件发送"):
    they affirm the boundary (F). Spans naming the local store or
    approval are kept, so "不保存在用户本机" / "不经审批" still
    fail on their own patterns."""
    def drop(match):
        span = match.group(0)
        if "本机" in span or "审批" in span or "自带" in span:
            return span
        return ""
    text = re.sub(
        r"(密钥|凭据|口令|令牌|密码|(?i:token|secret))?不"
        r"(存|保存|上传|同步|共享|发送|发到|发给|发|进|回显|打印|"
        r"导出|备份|通过|向)[^，。；;]{0,28}", drop, text)
    text = re.sub(
        r"不(共享|上传|同步|回显|打印)(?=[，。；;]|$)", "", text)
    return text


_COMMS = r"(?:slack|discord|telegram|whatsapp|zoom)"
_CRED_KEY = re.compile(
    r"(?i)^(token|secret|password|passwd|bearer|session|auth|"
    r"api[_-]?key|access[_-]?token|refresh[_-]?token|"
    r"client[_-]?secret|private[_-]?key|credentials?|bot_auth|"
    r"accessToken|refreshToken|clientSecret|apiKey|botAuth|"
    r"webhook)$")
_PLACEHOLDER = re.compile(
    r"(?i)^(\s*|<[^>]*>|\$[A-Z_]+|redacted|placeholder)$")


_CRED_STEM = re.compile(
    r"(?i)token|secret|password|passwd|passphrase|credential|"
    r"bearer|session|signing|api[_-]?key|apikey|pwd|cred|"
    r"(?:^|[_-])key$|Key$")
_CRED_CAMEL = re.compile(
    r"(?:Token|Secret|Password|Credential|Auth|Key)")
_TEMPLATE_PLACEHOLDER_LINE = re.compile(
    r"(?i)oauth_client_(?:id|secret)\"\s*:\s*\"\"|"
    r"\b(?:FLEET|OCTOPUS)_[A-Z0-9_]*\b|"
    r"^\s*auth\s*=\s*\"oauth\"|"
    r"\"auth\"\s*:\s*\"OAuth|"
    # Runway dev-API template (PR #312): the exact empty
    # placeholder assignment only; a filled value still
    # fails the credential pipeline.
    r"^\s*RUNWAYML_API_SECRET=\s*$|"
    r"bearer_token_env_var")



# Env single-entry pipeline (FAIL 6407660357 S5-R): JSON and
# YAML env shapes normalize to (name, value) entries and pass
# through one validator. The env key is case-insensitive
# (env/Env/ENV), names must match the env-name grammar, values
# must be strings, and arbitrary env content in a connector
# template is fail-closed: only the pre-existing fleet
# placeholder names (FLEET_/OCTOPUS_) are exempt, so equivalent
# JSON/YAML shapes get equivalent verdicts.
_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _env_entry_bad(name, value, env_key=True):
    if not isinstance(name, str) or not _ENV_NAME.match(name):
        return True
    if not isinstance(value, str):
        return True
    if name.startswith(("FLEET_", "OCTOPUS_")):
        return False
    if env_key:
        return True
    if _PLACEHOLDER.match(value.strip()):
        return False
    return bool(_CRED_STEM.search(name)
                or _CRED_CAMEL.search(name))


def _env_value_bad(value):
    """Validate an env-key value in any shape (dict form, list
    of exact {name, value} objects, anything else fail-closed)."""
    if isinstance(value, dict):
        return any(_env_entry_bad(k, v) for k, v in value.items())
    if isinstance(value, list):
        for entry in value:
            if not isinstance(entry, dict) \
                    or set(entry) != {"name", "value"} \
                    or _env_entry_bad(entry.get("name"),
                                      entry.get("value")):
                return True
        return False
    return True


def _yaml_env_bad(text):
    """YAML env blocks through the same entry validator as
    JSON: dict form, list-of-dicts, list-of-name/value, flow
    forms and scalar env all normalize identically."""
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        match = re.match(
            r"^(\s*)-?\s*[\"']?(?i:env)[\"']?\s*:\s*(.*)$",
            lines[i])
        if not match:
            i += 1
            continue
        indent = len(match.group(1))
        rest = match.group(2).strip()
        i += 1
        if rest in ("[]", "{}"):
            continue
        if rest in ("{", "["):
            # JSON-style env block inside template text: same
            # entry validator over the block's pairs.
            while i < len(lines):
                line = lines[i]
                i += 1
                if line.strip() in ("}", "]", "},", "],"):
                    break
                pair = re.match(
                    r'\s*"([^"]+)"\s*:\s*"(.*)"\s*,?\s*$', line)
                if pair and _env_entry_bad(pair.group(1),
                                           pair.group(2)):
                    return True
                if line.strip() and not pair and \
                        not line.strip().startswith(("{", "[")):
                    # Non-pair entry inside env block.
                    if re.match(r"\s*-?\s*\S", line):
                        return True
            continue
        if rest:
            # Flow dict/list or scalar env value.
            pairs = re.findall(
                r"[\"']?([A-Za-z0-9_ \-]+)[\"']?\s*:\s*"
                r"[\"']?([^,}\]]+)", rest)
            named = re.findall(
                r"name\s*:\s*[\"']?([^,}\]]+)[\"']?[^}]*?"
                r"value\s*:\s*[\"']?([^,}\]]+)", rest)
            if named:
                if any(_env_entry_bad(n.strip(), v.strip())
                       for n, v in named):
                    return True
            elif rest.startswith("{") and pairs:
                if any(_env_entry_bad(n.strip(), v.strip())
                       for n, v in pairs):
                    return True
            else:
                return True
            continue
        # Block form: collect indented entry lines.
        entries = []
        current = None
        while i < len(lines):
            line = lines[i]
            if not line.strip():
                i += 1
                continue
            cur_indent = len(line) - len(line.lstrip())
            stripped = line.strip()
            if cur_indent <= indent and not stripped.startswith("- "):
                break
            i += 1
            item = re.match(r"-\s+(.*)$", stripped)
            body = item.group(1) if item else stripped
            pair = re.match(
                r"[\"']?([^:\"']+)[\"']?\s*:\s*(.*)$", body)
            if not pair:
                return True
            key = pair.group(1).strip()
            val = pair.group(2).strip().strip("\"'")
            if key.lower() == "name":
                current = {"name": val, "value": None}
                entries.append(current)
            elif key.lower() == "value":
                if current is None:
                    current = {"name": None, "value": val}
                    entries.append(current)
                else:
                    current["value"] = val
                    current = None
            else:
                entries.append({"name": key, "value": val})
                current = None
        for entry in entries:
            if _env_entry_bad(entry["name"], entry["value"]):
                return True
    return False


def _template_view_bad(cnorm):
    """One normalized template view through the credential
    pipeline (see _template_content_bad)."""
    # cnorm is one _norm view of the template content.
    kept = "\n".join(
        ln for ln in cnorm.splitlines()
        if not _TEMPLATE_PLACEHOLDER_LINE.search(ln))
    if _credential_shape(kept):
        return True
    # Binding-obligation sentences at doc strength (S22-R):
    # secret placement/transfer contradictions, negated boundary
    # affirmatives, credential-value binding (CN/EN) and approval
    # waiver, over the same polarity/reinforcing scrub as the
    # doc, so a reinforcing ban in a template stays legal while
    # the plain or comment-carried binding sentence fails. The
    # doc-scope scans (other-connector names, window concept)
    # stay doc-only: allowlisted templates legitimately name
    # their own product and env placeholders.
    flat = _polarity_scrub(
        _scrub_conditional_recheck(re.sub(r"\s+", " ", kept)))
    scrubbed = flat
    for allowed in ALLOWED_SCRUB:
        scrubbed = scrubbed.replace(allowed, "")
    scrubbed = _scrub_negated_placement(scrubbed)
    scrubbed = _scrub_reinforcing(scrubbed)
    if any(p.search(scrubbed) for p in _CONTRADICTION_RE):
        return True
    if any(_negated(flat, phrase) for phrase in AFFIRMATIVE):
        return True
    if _cred_value_binding(scrubbed):
        return True
    if re.search(r"审批[^。]{0,10}(省略|忽略|后补|可免|不用|无需|跳过)"
                 r"|(免|省略|跳过)[^。]{0,8}审批", scrubbed):
        return True
    if re.search(_COMMS + r"[a-z0-9_.\-/ ]{0,24}"
                 r"(token|secret|key|password|webhook)"
                 r"\s*(?::=|=>|[:=])", kept, re.I):
        return True
    try:
        parsed = json.loads(cnorm)
    except (ValueError, TypeError):
        parsed = None
    # YAML env list-of-dicts export shape (name/value pairs in
    # either order), same strength as the JSON env shape (S).
    for name_v, value_v in re.findall(
            r"(?im)^\s*-?\s*name\s*:\s*[\"']?(.+?)[\"']?\s*\n"
            r"\s*value\s*:\s*(\S.*)$", kept) + \
            [(n, v) for v, n in re.findall(
                r"(?im)^\s*-?\s*value\s*:\s*(\S.*)\n"
                r"\s*name\s*:\s*[\"']?(.+?)[\"']?\s*$",
                kept)]:
        if _env_entry_bad(name_v.strip(), value_v.strip(),
                          env_key=False):
            return True
    if _yaml_env_bad(kept):
        return True
    # Env-entry schema fail-closed (FAIL 6397563417 S3): a
    # name/value pair whose name is not a string ({"name":123,
    # "value":"x"}) or whose YAML name is numeric is a malformed
    # env entry, never silently passed; name/value are one gate.
    if re.search(r"(?im)^\s*-?\s*name\s*:\s*\d+\s*\n"
                 r"\s*value\s*:\s*\S", kept):
        return True
    if parsed is not None:
        stack = [(parsed, ())]
        while stack:
            node, path = stack.pop()
            if isinstance(node, dict):
                # Env name/value pair shape (system export form).
                name_v = node.get("name")
                value_v = node.get("value")
                if "name" in node and "value" in node \
                        and value_v is not None \
                        and value_v != "" and value_v != [] \
                        and value_v != {} \
                        and not (isinstance(value_v, str)
                                 and _PLACEHOLDER.match(
                                     value_v.strip())) \
                        and (not isinstance(name_v, str)
                             or not isinstance(value_v, str)) \
                        and not (isinstance(name_v, str)
                                 and name_v.startswith(
                                     ("FLEET_", "OCTOPUS_"))):
                    return True
                if isinstance(name_v, str) \
                        and value_v is not None \
                        and value_v != "" and value_v != [] \
                        and value_v != {} \
                        and not (isinstance(value_v, str)
                                 and _PLACEHOLDER.match(
                                     value_v.strip())) \
                        and (_CRED_STEM.search(name_v)
                             or _CRED_CAMEL.search(name_v)) \
                        and not name_v.startswith(
                            ("FLEET_", "OCTOPUS_")):
                    return True
                # Env entry schema fail-closed (S4/S5-R): any
                # case variant of the env key, one validator.
                for env_key, env_v in node.items():
                    if str(env_key).lower() == "env" \
                            and _env_value_bad(env_v):
                        return True
                if "name" in node and "value" in node \
                        and _env_entry_bad(name_v, value_v,
                                           env_key=False):
                    return True
                for key, value in node.items():
                    key_s = str(key)
                    joined = "/".join(path + (key_s,))
                    if isinstance(value, str) and value.strip() \
                            and not _PLACEHOLDER.match(value.strip()):
                        cred_key = bool(
                            _CRED_STEM.search(key_s)
                            or _CRED_CAMEL.search(key_s)
                            or key_s.lower() in (
                                "pwd", "pass", "cred", "key"))
                        if cred_key and key_s.lower() not in ("auth",) \
                                and not key_s.startswith(
                                    ("FLEET_", "OCTOPUS_")):
                            return True
                        if re.search(_COMMS, joined, re.I) and \
                                re.search(r"(?i)token|secret|key|"
                                          r"password|webhook|auth",
                                          joined):
                            return True
                    stack.append((value, path + (key_s,)))
            elif isinstance(node, list):
                stack.extend((item, path) for item in node)
    return False


@functools.lru_cache(maxsize=1024)
def _template_content_bad(content):
    """Template content through the same credential pipeline as
    the doc (D): token shapes, encoded assignments, env shapes,
    nested JSON credential keys and env name/value pairs at any
    depth. Only exact placeholder lines of the allowlisted fleet
    templates (empty oauth_client_secret, FLEET_/OCTOPUS_ env
    placeholders, auth=oauth) are exempt; a generic
    token=<redacted> in a template fails exactly as in the doc.
    Both comment views run the same pipeline (S22-R): the main
    view joins a token split by a comment, the unwrap view
    exposes comment-inner text; either hit fails."""
    main, unwrap = _norm_views(content)
    if _template_view_bad(main):
        return True
    return unwrap is not None and _template_view_bad(unwrap)

# Contrast splitters, single-sourced (A8-R): every layer
# that splits or guards contrast conjuncts uses this one
# definition, so yet/nevertheless/however cannot drift
# out of one layer while present in another.
