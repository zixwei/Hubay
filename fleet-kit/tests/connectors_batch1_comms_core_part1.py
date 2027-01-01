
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
