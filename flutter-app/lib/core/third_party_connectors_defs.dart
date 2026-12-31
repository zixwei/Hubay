part of 'third_party_connectors.dart';

enum ThirdPartyCategory {
  communication,
  office,
  development,
  dataPayment,
  ai,
  social,
  design;

  String get label => switch (this) {
        ThirdPartyCategory.communication => tr('通讯'),
        ThirdPartyCategory.office => tr('办公协作'),
        ThirdPartyCategory.development => tr('开发与云'),
        ThirdPartyCategory.dataPayment => tr('数据与支付'),
        ThirdPartyCategory.ai => tr('AI'),
        ThirdPartyCategory.social => tr('社交与内容'),
        ThirdPartyCategory.design => tr('设计'),
      };
}

enum ThirdPartyAuthKind {
  /// 填密钥/令牌即可真连 (已实现校验)。
  apiKey,

  /// 入口先占位, 还不能连。
  comingSoon,
}

class ThirdPartyConnectorDef {
  const ThirdPartyConnectorDef({
    required this.id,
    required this.name,
    required this.description,
    required this.authKind,
    this.category = ThirdPartyCategory.office,
    this.keyHint = '',
    this.keyHelp = '',
    this.logoAsset,
    this.googleSignIn = false,
    this.notionSignIn = false,
    this.googleScope = '',
    this.labelIsIdentity = true,
    this.keyFields = const <ConnectorKeyField>[],
    this.keyJoin = ConnectorKeyJoin.pipe,
    this.tokenTtl,
  });

  final String id;
  final String name;
  final String description;
  final ThirdPartyAuthKind authKind;

  /// 工具页分类分组; 目录内每家显式指定, 默认值只给自定义工具。
  final ThirdPartyCategory category;

  /// 密钥输入框提示 (如去哪里拿密钥), 不含任何真实密钥。
  final String keyHint;
  final String keyHelp;

  /// 官方品牌 logo 资产路径 (assets/connectors/), 深色底可辨。
  final String? logoAsset;

  /// 支持「用 Google 登录连接」一键登录 (Google Workspace / Gmail)。
  final bool googleSignIn;

  /// 支持「用 Notion 登录连接」一键登录 (Notion 官方 OAuth)。
  final bool notionSignIn;

  /// Google 一键登录申请的权限范围 (空 = Workspace 全套只读;
  /// Gmail 只申请 gmail.readonly)。
  final String googleScope;

  /// 校验返回的 label 本身是不是账号身份: YouTube 频道名不是
  /// (同名/改名会误覆盖或重复),
  /// 这类家去重只认稳定身份/同一把密钥, label 只作展示。
  final bool labelIsIdentity;

  /// 复合凭据的多字段表单定义 (第 8 条连接简化): 非空时连接弹窗
  /// 按字段逐格填, 提交时拼回历史整串格式再走原校验/存储,
  /// 存量整串与云端同步格式不变。空 = 单格粘贴。
  final List<ConnectorKeyField> keyFields;

  /// 多字段拼回整串的方式: 竖线 / 冒号 / JSON 对象。
  final ConnectorKeyJoin keyJoin;

  /// 粘贴令牌的大致有效期 (短命 OAuth 访问令牌才标): 健康状态
  /// 按 connectedAt + tokenTtl 提醒可能过期。一键登录可刷新
  /// 的家不标 (null = 不按时间判过期)。只是提醒口径, 不是
  /// 对方服务器的过期裁决, 文案一律说「可能」。
  final Duration? tokenTtl;

  bool get canConnect => authKind == ThirdPartyAuthKind.apiKey;

  /// 有一键登录 (已有官方 OAuth, 不新注册) 时粘贴降为高级折叠。
  bool get hasOneClickLogin => googleSignIn || notionSignIn;
}

/// 复合凭据的一个表单字段。label 是已翻译的展示名;
/// secret 字段用密码框遮蔽; optional 可留空 (拼 JSON 时省略)。
class ConnectorKeyField {
  const ConnectorKeyField(
    this.label, {
    this.secret = true,
    this.optional = false,
    this.jsonKey,
    this.hint,
  });

  final String label;
  final bool secret;
  final bool optional;

  /// JSON 拼串时的键名 (keyJoin == json 时必填)。
  final String? jsonKey;

  /// 输入框提示 (如环境填 live / sandbox)。
  final String? hint;
}

enum ConnectorKeyJoin { pipe, colon, json }

/// 多字段值拼回历史整串: 逐格 trim, 竖线/冒号直拼,
/// JSON 省略空的可选字段。校验与存储仍认整串, 不迁移存量。
String composeConnectorKey(
  ThirdPartyConnectorDef def,
  List<String> values,
) {
  final List<String> trimmed = <String>[
    for (final String v in values) v.trim(),
  ];
  switch (def.keyJoin) {
    case ConnectorKeyJoin.pipe:
      return trimmed.join('|');
    case ConnectorKeyJoin.colon:
      return trimmed.join(':');
    case ConnectorKeyJoin.json:
      final Map<String, String> obj = <String, String>{};
      for (int i = 0; i < def.keyFields.length && i < trimmed.length; i++) {
        final ConnectorKeyField field = def.keyFields[i];
        if (trimmed[i].isEmpty && field.optional) continue;
        obj[field.jsonKey ?? field.label] = trimmed[i];
      }
      return jsonEncode(obj);
  }
}

/// 整串粘贴自动拆格 (老用户照旧格式整串粘进第一格时):
/// 竖线/冒号按前 n-1 个分隔符拆 (末格可含分隔符),
/// JSON 按 jsonKey 取值。拆不出返回 null, 不猜。
List<String>? splitConnectorKey(ThirdPartyConnectorDef def, String whole) {
  final String text = whole.trim();
  if (def.keyFields.isEmpty || text.isEmpty) return null;
  if (def.keyJoin == ConnectorKeyJoin.json) {
    try {
      final Object? decoded = jsonDecode(text);
      if (decoded is! Map) return null;
      // 必填键必须全在且为非空字符串才拆: {} / 无关 JSON / 缺
      // 必填 / 数值型一律不拆, 免得全空结果把各格清掉 (B3)。
      // 可选键可缺; 在场也必须是字符串 (空串按未填)。
      final List<String> parts = <String>[];
      for (final ConnectorKeyField f in def.keyFields) {
        final Object? value = decoded[f.jsonKey ?? f.label];
        if (value == null) {
          if (!f.optional) return null;
          parts.add('');
        } else if (value is String) {
          if (!f.optional && value.trim().isEmpty) return null;
          parts.add(value.trim());
        } else {
          return null;
        }
      }
      return parts;
    } catch (_) {
      return null;
    }
  }
  final String sep = def.keyJoin == ConnectorKeyJoin.pipe ? '|' : ':';
  if (!text.contains(sep)) return null;
  final List<String> parts = <String>[];
  String rest = text;
  for (int i = 0; i < def.keyFields.length - 1; i++) {
    final int at = rest.indexOf(sep);
    if (at < 0) return null;
    parts.add(rest.substring(0, at).trim());
    rest = rest.substring(at + 1);
  }
  parts.add(rest.trim());
  if (parts.any((String v) => v.isEmpty)) return null;
  return parts;
}

/// 连接器账号健康状态 (第 8 条): 只用已有可见字段判定,
/// 不探活不发请求。过期是按 TTL 的提醒口径 (可能过期)。
enum ConnectorAccountHealth {
  ok,
  expiringSoon,
  likelyExpired,
  degraded,
  pendingSync,
}

/// 单账号健康: 云端降级/待同步是已知事实优先于时间推测;
/// 无 connectedAt 或无 TTL 不按时间判, 如实 ok。
ConnectorAccountHealth connectorAccountHealth(
  ThirdPartyConnectorDef def,
  ThirdPartyAccount account, {
  required DateTime now,
}) {
  if (account.cloudDegraded) return ConnectorAccountHealth.degraded;
  if (account.cloudPendingSync) return ConnectorAccountHealth.pendingSync;
  final Duration? ttl = def.tokenTtl;
  final DateTime? at = account.connectedAt;
  if (ttl == null || at == null) return ConnectorAccountHealth.ok;
  final DateTime expiresAt = at.add(ttl);
  if (!now.isBefore(expiresAt)) return ConnectorAccountHealth.likelyExpired;
  // 剩最后 1/4 有效期 (至少提前 15 分钟) 就提醒。
  final Duration quarter =
      Duration(milliseconds: ttl.inMilliseconds ~/ 4);
  final Duration warnWindow = quarter > const Duration(minutes: 15)
      ? quarter
      : const Duration(minutes: 15);
  if (expiresAt.difference(now) <= warnWindow) {
    return ConnectorAccountHealth.expiringSoon;
  }
  return ConnectorAccountHealth.ok;
}

/// 一家连接器的汇总健康: 任一账号可能过期最优先提醒,
/// 其次即将过期, 再其次全降级; 无账号返回 null (未连接)。
ConnectorAccountHealth? connectorHealth(
  ThirdPartyConnection connection, {
  required DateTime now,
}) {
  if (connection.accounts.isEmpty) return null;
  final List<ConnectorAccountHealth> all = <ConnectorAccountHealth>[
    for (final ThirdPartyAccount a in connection.accounts)
      connectorAccountHealth(connection.def, a, now: now),
  ];
  if (all.contains(ConnectorAccountHealth.likelyExpired)) {
    return ConnectorAccountHealth.likelyExpired;
  }
  if (all.contains(ConnectorAccountHealth.expiringSoon)) {
    return ConnectorAccountHealth.expiringSoon;
  }
  if (all.every((ConnectorAccountHealth h) =>
      h == ConnectorAccountHealth.degraded)) {
    return ConnectorAccountHealth.degraded;
  }
  if (all.contains(ConnectorAccountHealth.pendingSync)) {
    return ConnectorAccountHealth.pendingSync;
  }
  return ConnectorAccountHealth.ok;
}

/// 可添加的第三方连接目录。页面按 category 分组展示, 组内保持此顺序。
/// agent 产品 (Gemini/Antigravity/Manus/Cue 等) 不在这里, 见
/// connectable_agents.dart 的 Agents 页目录。
List<ThirdPartyConnectorDef> get thirdPartyConnectorCatalog =>
    <ThirdPartyConnectorDef>[
  ThirdPartyConnectorDef(
    id: 'github',
    category: ThirdPartyCategory.development,
    logoAsset: 'assets/connectors/logo-github.png',
    name: 'GitHub',
    description: tr('仓库、Issue 与 PR'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: 'Personal Access Token',
    keyHelp: tr('在 GitHub 设置里生成 Personal Access Token 后粘贴到这里。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。'),
  ),
  ThirdPartyConnectorDef(
    id: 'google-workspace',
    category: ThirdPartyCategory.office,
    logoAsset: 'assets/connectors/logo-google-workspace.png',
    name: 'Google Workspace',
    description: tr('Gmail、Calendar 与 Drive'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('Google OAuth 访问令牌 (备路)'),
    googleSignIn: true,
    keyHelp:
        tr('推荐点「用 Google 登录连接」: 在浏览器登录 Google 账号即可, ') +
        tr('申请的权限是 Drive、Gmail、Calendar 只读, 连上显示邮箱, ') +
        tr('可再连第二个 Google 账号。也可以粘贴 Google OAuth 访问令牌 ') +
        tr('(access token) 连接: 可用 gcloud auth print-access-token 获取, ') +
        tr('有效期较短, 过期后重新粘贴。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。'),
  ),
  ThirdPartyConnectorDef(
    id: 'gmail',
    category: ThirdPartyCategory.office,
    logoAsset: 'assets/connectors/logo-gmail.png',
    name: 'Gmail',
    description: tr('Google 邮箱 (只读)'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('Google OAuth 访问令牌 (备路)'),
    googleSignIn: true,
    googleScope: 'openid email profile '
        'https://www.googleapis.com/auth/gmail.readonly',
    keyHelp:
        tr('推荐点「用 Google 登录连接」: 在浏览器登录 Google 账号即可, ') +
        tr('只申请 Gmail 只读权限, 连上显示邮箱, 可再连第二个 Google 账号。') +
        tr('也可以粘贴 Google OAuth 访问令牌 (access token) 连接, ') +
        tr('有效期较短, 过期后重新粘贴。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存; ') +
        tr('目前只做连接与账号状态, agent 还不能经 Hubay 读邮件。'),
  ),
  ThirdPartyConnectorDef(
    id: 'notion',
    category: ThirdPartyCategory.office,
    logoAsset: 'assets/connectors/logo-notion.png',
    name: 'Notion',
    description: tr('页面与数据库'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('Notion Integration 令牌 (备路)'),
    notionSignIn: true,
    keyHelp:
        tr('推荐点「用 Notion 登录连接」: 在浏览器登录 Notion 并选要共享的') +
        tr('工作区和页面即可, 可再连第二个工作区。也可以粘贴令牌连接: ') +
        tr('在 notion.so/my-integrations 新建 integration, 复制 ') +
        tr('Internal Integration Secret 粘贴到这里; 再到要用的 Notion 页面 ') +
        tr('右上角「...」>「连接」里把这个 integration 加上。') +
        tr('已粘贴连接的账号不受影响, 继续可用。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。'),
  ),
  ThirdPartyConnectorDef(
    id: 'slack',
    category: ThirdPartyCategory.communication,
    logoAsset: 'assets/connectors/logo-slack.png',
    name: 'Slack',
    description: tr('频道消息'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('Slack Bot / User 令牌'),
    keyHelp:
        tr('在 api.slack.com/apps 新建 app, 在 OAuth & Permissions ') +
        tr('里把 app 装到工作区, 复制 Bot User OAuth Token (xoxb- 开头) ') +
        tr('或 User OAuth Token 粘贴到这里。') +
        tr('官方 OAuth 一键登录需要先注册应用, 后续支持。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。'),
  ),
  ThirdPartyConnectorDef(
    id: 'discord',
    category: ThirdPartyCategory.communication,
    logoAsset: 'assets/connectors/logo-discord.png',
    name: 'Discord',
    description: tr('服务器频道消息 (Bot)'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: 'Discord Bot Token',
    keyHelp:
        tr('在 discord.com/developers/applications 新建应用, 在 Bot 页复制 Bot Token 粘贴到这里, 并把 Bot 邀请进服务器。') +
        tr('不要粘贴个人账号 token。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。') +
        tr('目前只做连接与账号状态, agent 还不能经 Hubay 收发消息。'),
  ),
  ThirdPartyConnectorDef(
    id: 'telegram',
    category: ThirdPartyCategory.communication,
    logoAsset: 'assets/connectors/logo-telegram.png',
    name: 'Telegram',
    description: tr('Bot 消息 (官方 Bot API)'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('Telegram Bot Token (@BotFather)'),
    keyHelp:
        tr('在 Telegram 里找 @BotFather 用 /newbot 建 Bot, 复制它给的 Bot Token 粘贴到这里。') +
        tr('这是官方 Bot API, 连的是 Bot 不是个人账号。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。') +
        tr('目前只做连接与账号状态, agent 还不能经 Hubay 收发消息。'),
  ),
  ThirdPartyConnectorDef(
    id: 'whatsapp',
    category: ThirdPartyCategory.communication,
    logoAsset: 'assets/connectors/logo-whatsapp.png',
    name: 'WhatsApp',
    description: tr('WhatsApp Business (Meta Cloud API)'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: 'phone_number_id:access_token',
    keyJoin: ConnectorKeyJoin.colon,
    keyFields: <ConnectorKeyField>[
      ConnectorKeyField('Phone Number ID', secret: false),
      ConnectorKeyField('Access Token'),
    ],
    keyHelp:
        tr('走 Meta 官方 WhatsApp Cloud API (Business 平台), 不是个人 WhatsApp 账号。') +
        tr('在 Meta 开发者后台 WhatsApp > API Setup 拿到 Phone Number ID 和访问令牌 (建议系统用户长期令牌, 权限 whatsapp_business_messaging / whatsapp_business_management), 按 phone_number_id:access_token 格式粘贴。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。') +
        tr('目前只做连接与账号状态, agent 还不能经 Hubay 收发消息。'),
  ),
  ThirdPartyConnectorDef(
    id: 'zoom',
    category: ThirdPartyCategory.communication,
    logoAsset: 'assets/connectors/logo-zoom.png',
    name: 'Zoom',
    description: tr('会议与用户 (OAuth)'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('Zoom OAuth 访问令牌'),
    tokenTtl: const Duration(hours: 1),
    keyHelp:
        tr('在 marketplace.zoom.us 建 Server-to-Server OAuth 或 OAuth 应用, 用它换到的 OAuth 访问令牌粘贴到这里。') +
        tr('应用需带读用户权限: Server-to-Server 用 user:read:admin, 用户级 OAuth 用 user:read:user。') +
        tr('访问令牌约 1 小时过期, 过期后重新粘贴; 官方 OAuth 一键登录需要先注册应用, 后续支持。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。') +
        tr('目前只做连接与账号状态, agent 还不能经 Hubay 收发消息。'),
  ),
  ThirdPartyConnectorDef(
    id: 'microsoft-365',
    category: ThirdPartyCategory.office,
    logoAsset: 'assets/connectors/logo-microsoft-365.png',
    name: 'Microsoft 365',
    description: tr('Microsoft Graph 账号'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('Microsoft Graph 访问令牌 (User.Read)'),
    tokenTtl: const Duration(hours: 1),
    keyHelp:
        tr('粘贴 Microsoft Graph 访问令牌 (至少 User.Read), 可在 Microsoft Entra 应用或 Graph Explorer 里获取。') +
        tr('令牌会过期, 过期后重新粘贴; 官方 OAuth 一键登录需要先注册应用, 后续支持。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。') +
        tr('目前只做连接与账号状态, agent 还不能经 Hubay 收发消息。'),
  ),
  ThirdPartyConnectorDef(
    id: 'outlook',
    category: ThirdPartyCategory.office,
    logoAsset: 'assets/connectors/logo-outlook.png',
    name: 'Outlook',
    description: tr('Microsoft 邮箱 (Graph)'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('Microsoft Graph 访问令牌 (Mail.ReadBasic)'),
    tokenTtl: const Duration(hours: 1),
    keyHelp:
        tr('粘贴带 Mail.ReadBasic 和 User.Read 的 Microsoft Graph 访问令牌, 可在 Microsoft Entra 应用或 Graph Explorer 里获取。') +
        tr('连接校验只探收件箱文件夹, 只证明 Mail.ReadBasic, 不证明能读邮件正文或附件。') +
        tr('令牌会过期, 过期后重新粘贴; 官方 OAuth 一键登录需要先注册应用, 后续支持。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。') +
        tr('目前只做连接与账号状态, agent 还不能经 Hubay 读邮件。'),
  ),
  ThirdPartyConnectorDef(
    id: 'microsoft-teams',
    category: ThirdPartyCategory.communication,
    logoAsset: 'assets/connectors/logo-microsoft-teams.png',
    name: 'Microsoft Teams',
    description: tr('团队与频道 (Graph)'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('Microsoft Graph 访问令牌 (Team.ReadBasic.All)'),
    tokenTtl: const Duration(hours: 1),
    keyHelp:
        tr('粘贴带 Team.ReadBasic.All 和 User.Read 的 Microsoft Graph 访问令牌, 需要工作/学校账号。') +
        tr('令牌会过期, 过期后重新粘贴; 官方 OAuth 一键登录需要先注册应用, 后续支持。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。') +
        tr('目前只做连接与账号状态, agent 还不能经 Hubay 收发消息。'),
  ),
  ThirdPartyConnectorDef(
    id: 'youtube',
    category: ThirdPartyCategory.social,
    logoAsset: 'assets/connectors/logo-youtube.png',
    name: 'YouTube',
    description: tr('频道与视频 (只读)'),
    authKind: ThirdPartyAuthKind.apiKey,
    // 频道名非唯一、可改名, 只是展示; 去重认频道 id / 邮箱身份。
    labelIsIdentity: false,
    keyHint: tr('Google OAuth 访问令牌 (备路)'),
    googleSignIn: true,
    googleScope: 'openid email profile '
        'https://www.googleapis.com/auth/youtube.readonly',
    keyHelp:
        tr('推荐点「用 Google 登录连接」: 在浏览器登录 Google 账号即可, ') +
        tr('只申请 YouTube 只读权限, 连上显示邮箱, 可再连第二个 Google 账号。') +
        tr('也可以粘贴 Google OAuth 访问令牌 (access token) 连接, ') +
        tr('有效期较短, 过期后重新粘贴。') +
        tr('粘贴令牌校验需要该 Google Cloud 项目已启用 YouTube Data API v3。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。'),
  ),
  ThirdPartyConnectorDef(
    id: 'x',
    category: ThirdPartyCategory.social,
    logoAsset: 'assets/connectors/logo-x.png',
    name: 'X',
    description: tr('帖子与账号 (官方 OAuth, 即将支持)'),
    authKind: ThirdPartyAuthKind.comingSoon,
    keyHelp: tr('官方接入走 OAuth 授权, 需要先注册开发者应用并完成审核, ') +
        tr('还不能连接; 不接受粘贴账号密码或非官方令牌。'),
  ),
  ThirdPartyConnectorDef(
    id: 'instagram',
    category: ThirdPartyCategory.social,
    logoAsset: 'assets/connectors/logo-instagram.png',
    name: 'Instagram',
    description: tr('帖子与账号 (官方 OAuth, 即将支持)'),
    authKind: ThirdPartyAuthKind.comingSoon,
    keyHelp: tr('官方接入走 OAuth 授权, 需要先注册开发者应用并完成审核, ') +
        tr('还不能连接; 不接受粘贴账号密码或非官方令牌。'),
  ),
  ThirdPartyConnectorDef(
    id: 'tiktok',
    category: ThirdPartyCategory.social,
    logoAsset: 'assets/connectors/logo-tiktok.png',
    name: 'TikTok',
    description: tr('视频与账号 (官方 OAuth, 即将支持)'),
    authKind: ThirdPartyAuthKind.comingSoon,
    keyHelp: tr('官方接入走 OAuth 授权, 需要先注册开发者应用并完成审核, ') +
        tr('还不能连接; 不接受粘贴账号密码或非官方令牌。'),
  ),
  ThirdPartyConnectorDef(
    id: 'linkedin',
    category: ThirdPartyCategory.social,
    logoAsset: 'assets/connectors/logo-linkedin.png',
    name: 'LinkedIn',
    description: tr('动态与账号 (官方 OAuth, 即将支持)'),
    authKind: ThirdPartyAuthKind.comingSoon,
    keyHelp: tr('官方接入走 OAuth 授权, 需要先注册开发者应用并完成审核, ') +
        tr('还不能连接; 不接受粘贴账号密码或非官方令牌。'),
  ),
  ThirdPartyConnectorDef(
    id: 'reddit',
    category: ThirdPartyCategory.social,
    logoAsset: 'assets/connectors/logo-reddit.png',
    name: 'Reddit',
    description: tr('帖子与社区 (官方 OAuth, 即将支持)'),
    authKind: ThirdPartyAuthKind.comingSoon,
    keyHelp: tr('官方接入走 OAuth 授权, 需要先注册开发者应用并完成审核, ') +
        tr('还不能连接; 不接受粘贴账号密码或非官方令牌。'),
  ),
  ThirdPartyConnectorDef(
    id: 'postgresql',
    category: ThirdPartyCategory.dataPayment,
    logoAsset: 'assets/connectors/logo-postgresql.png',
    name: 'PostgreSQL',
    description: tr('数据库 (连接串探活)'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('PostgreSQL 连接串'),
    keyHelp:
        tr('粘贴完整连接串, 如 postgresql://用户:密码@主机:5432/数据库。') +
        tr('连接时会真连一次并完成 SCRAM-SHA-256 认证, 通了才保存; ') +
        tr('不会执行任何查询。建议用只读账号, 并加 ?sslmode=require。') +
        tr('连接串加密存入云端 Hub 密钥库, 本机只作缓存; ') +
        tr('目前只做连接与账号状态, agent 还不能经 Hubay 查这个数据库。'),
  ),
  ThirdPartyConnectorDef(
    id: 'mongodb',
    category: ThirdPartyCategory.dataPayment,
    logoAsset: 'assets/connectors/logo-mongodb.png',
    name: 'MongoDB',
    description: tr('数据库 (连接串探活)'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('MongoDB 连接串'),
    keyHelp:
        tr('粘贴标准连接串, 如 mongodb://用户:密码@主机:27017/数据库。') +
        tr('带用户时真连一次并完成 SCRAM-SHA-256 认证, 通了才保存; ') +
        tr('不带用户只验连通, 标签会标 unauthenticated。') +
        tr('不会读任何数据。mongodb+srv:// 暂不支持 (需要 DNS 查询), ') +
        tr('请在 Atlas 的 Connect 里选标准连接串 (standard connection string), ') +
        tr('并按需加 ?tls=true 与 authSource (探活只认 tls/ssl 与 authSource, ') +
        tr('其他连接选项会被忽略, 证书校验不会因此关闭)。建议用只读账号。') +
        tr('连接串加密存入云端 Hub 密钥库, 本机只作缓存; ') +
        tr('目前只做连接与账号状态, agent 还不能经 Hubay 查这个数据库。'),
  ),
  ThirdPartyConnectorDef(
    id: 'supabase',
    category: ThirdPartyCategory.dataPayment,
    logoAsset: 'assets/connectors/logo-supabase.png',
    name: 'Supabase',
    description: tr('项目与数据库'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('Supabase Personal Access Token'),
    keyHelp:
        tr('在 supabase.com/dashboard/account/tokens 生成 Personal ') +
        tr('Access Token (sbp_ 开头) 粘贴到这里, 用官方 Management API 校验。') +
        tr('项目的 anon / service_role 密钥不是这个, 不要粘贴那些。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存; ') +
        tr('目前只做连接与账号状态, agent 还不能经 Hubay 读写 Supabase。'),
  ),
  ThirdPartyConnectorDef(
    id: 'firebase',
    category: ThirdPartyCategory.development,
    logoAsset: 'assets/connectors/logo-firebase.png',
    name: 'Firebase',
    description: tr('Google Firebase 项目'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('Google OAuth 访问令牌 (备路)'),
    tokenTtl: const Duration(hours: 1),
    keyHelp:
        tr('粘贴 Google OAuth 访问令牌 (access token) 连接: 可用 ') +
        tr('gcloud auth print-access-token 获取, 用官方 Firebase ') +
        tr('Management API 校验。有效期较短, 过期后重新粘贴; ') +
        tr('官方 OAuth 一键登录需要先注册应用, 后续支持。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存; ') +
        tr('目前只做连接与账号状态, agent 还不能经 Hubay 读写 Firebase。'),
  ),
  ThirdPartyConnectorDef(
    id: 'stripe',
    category: ThirdPartyCategory.dataPayment,
    logoAsset: 'assets/connectors/logo-stripe.png',
    name: 'Stripe',
    description: tr('支付与账单'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('Stripe 受限密钥 (rk_ 开头)'),
    keyHelp:
        tr('在 Stripe Dashboard 的 Developers > API keys 里新建 ') +
        tr('Restricted key (rk_ 开头), 只给读权限, 粘贴到这里, ') +
        tr('用官方接口校验账号。不要粘贴 pk_ 公开密钥 (校验不了), ') +
        tr('也尽量不要用 sk_ 全权密钥。') +
        tr('密钥加密存入云端 Hub 密钥库, 本机只作缓存; ') +
        tr('目前只做连接与账号状态, agent 还不能经 Hubay 操作 Stripe。'),
  ),
  ThirdPartyConnectorDef(
    id: 'shopify',
    category: ThirdPartyCategory.dataPayment,
    logoAsset: 'assets/connectors/logo-shopify.png',
    name: 'Shopify',
    description: tr('店铺与订单'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('店铺域名|Admin API 令牌'),
    keyFields: <ConnectorKeyField>[
      ConnectorKeyField(tr('店铺域名'),
          secret: false, hint: 'my-store.myshopify.com'),
      ConnectorKeyField('Admin API Token'),
    ],
    keyHelp:
        tr('按「店铺域名|令牌」一格粘贴, 如 my-store.myshopify.com|shpat_xxx。') +
        tr('令牌在店铺后台 Settings > Apps and sales channels > ') +
        tr('Develop apps 里新建自定义应用, 只给需要的读权限后生成 ') +
        tr('Admin API access token。连接时校验域名并真连店铺接口。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存; ') +
        tr('目前只做连接与账号状态, agent 还不能经 Hubay 操作 Shopify。'),
  ),
  ThirdPartyConnectorDef(
    id: 'paypal',
    category: ThirdPartyCategory.dataPayment,
    logoAsset: 'assets/connectors/logo-paypal.png',
    name: 'PayPal',
    description: tr('支付与收款'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('live|Client ID|Secret'),
    keyFields: <ConnectorKeyField>[
      ConnectorKeyField(tr('环境'), secret: false, hint: 'live / sandbox'),
      ConnectorKeyField('Client ID', secret: false),
      ConnectorKeyField('Secret'),
    ],
    keyHelp:
        tr('按「环境|Client ID|Secret」一格粘贴, 环境必须写明 live 或 ') +
        tr('sandbox, 如 live|你的ClientID|你的Secret。凭据在 ') +
        tr('developer.paypal.com 的 Apps & Credentials 里创建应用后获取; ') +
        tr('连接时用官方 OAuth 接口换一次令牌校验, 不做任何交易。') +
        tr('凭据加密存入云端 Hub 密钥库, 本机只作缓存; ') +
        tr('目前只做连接与账号状态, agent 还不能经 Hubay 操作 PayPal。'),
  ),
  ThirdPartyConnectorDef(
    id: 'dropbox',
    category: ThirdPartyCategory.office,
    logoAsset: 'assets/connectors/logo-dropbox.png',
    name: 'Dropbox',
    description: tr('文件与共享文件夹'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('Dropbox 访问令牌'),
    tokenTtl: const Duration(hours: 4),
    keyHelp:
        tr('在 dropbox.com/developers/apps 新建 app, 在 app 的 Settings ') +
        tr('页用 Generated access token 生成访问令牌后粘贴到这里。') +
        tr('这种令牌短期有效 (约 4 小时), 过期后重新生成再粘贴; ') +
        tr('官方 OAuth 一键登录需要先注册应用, 后续支持。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。'),
  ),
  ThirdPartyConnectorDef(
    id: 'airtable',
    category: ThirdPartyCategory.office,
    logoAsset: 'assets/connectors/logo-airtable.png',
    name: 'Airtable',
    description: tr('表格数据库与记录'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('Airtable Personal Access Token'),
    keyHelp:
        tr('在 airtable.com/create/tokens 创建 Personal Access Token, ') +
        tr('勾选需要的权限和 base (建议含 user.email:read, 连上显示邮箱) ') +
        tr('后粘贴到这里。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。'),
  ),
  ThirdPartyConnectorDef(
    id: 'jira',
    category: ThirdPartyCategory.office,
    logoAsset: 'assets/connectors/logo-jira.png',
    name: 'Jira',
    description: tr('项目、Issue 与看板 (Jira Cloud)'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('站点|邮箱|API 令牌'),
    keyFields: <ConnectorKeyField>[
      ConnectorKeyField(tr('站点'),
          secret: false, hint: 'your-site.atlassian.net'),
      ConnectorKeyField(tr('邮箱'), secret: false),
      ConnectorKeyField('API Token'),
    ],
    keyHelp:
        tr('在 id.atlassian.com/manage-profile/security/api-tokens ') +
        tr('创建 API 令牌, 按「站点|邮箱|API 令牌」格式粘贴, 如 ') +
        tr('your-site.atlassian.net|you@example.com|令牌。') +
        tr('只支持 Jira Cloud (atlassian.net 站点); ') +
        tr('整串加密存入云端 Hub 密钥库, 本机只作缓存。'),
  ),
  ThirdPartyConnectorDef(
    id: 'linear',
    category: ThirdPartyCategory.office,
    logoAsset: 'assets/connectors/logo-linear.png',
    name: 'Linear',
    description: tr('Issue、项目与周期'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('Linear Personal API Key'),
    keyHelp:
        tr('在 Linear 的 Settings > Account > Security & access ') +
        tr('里创建 Personal API Key 后粘贴到这里。') +
        tr('密钥加密存入云端 Hub 密钥库, 本机只作缓存。'),
  ),
  ThirdPartyConnectorDef(
    id: 'asana',
    category: ThirdPartyCategory.office,
    logoAsset: 'assets/connectors/logo-asana.png',
    name: 'Asana',
    description: tr('任务与项目'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('Asana Personal Access Token'),
    keyHelp:
        tr('在 Asana 的 My settings > Apps > Manage Developer Apps ') +
        tr('里 Create new token, 复制 Personal Access Token 粘贴到这里。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。'),
  ),
  ThirdPartyConnectorDef(
    id: 'trello',
    category: ThirdPartyCategory.office,
    logoAsset: 'assets/connectors/logo-trello.png',
    name: 'Trello',
    description: tr('看板、列表与卡片'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('API Key|Token'),
    keyFields: <ConnectorKeyField>[
      ConnectorKeyField('API Key'),
      ConnectorKeyField('Token'),
    ],
    keyHelp:
        tr('在 trello.com/power-ups/admin 新建 Power-Up 拿到 API Key, ') +
        tr('再在同一页生成 Token, 按「API Key|Token」格式粘贴。') +
        tr('校验时按 Trello 官方方式把 Key 与 Token 发给 api.trello.com; ') +
        tr('整串加密存入云端 Hub 密钥库, 本机只作缓存。'),
  ),
  ThirdPartyConnectorDef(
    id: 'gitlab',
    category: ThirdPartyCategory.development,
    logoAsset: 'assets/connectors/logo-gitlab.png',
    name: 'GitLab',
    description: tr('仓库、Issue 与 MR (gitlab.com)'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('GitLab Personal Access Token'),
    keyHelp:
        tr('在 gitlab.com/-/user_settings/personal_access_tokens ') +
        tr('创建 Personal Access Token (建议勾 read_api) 后粘贴到这里。') +
        tr('只支持 gitlab.com, 自建实例后续支持。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。'),
  ),
  ThirdPartyConnectorDef(
    id: 'figma',
    category: ThirdPartyCategory.design,
    logoAsset: 'assets/connectors/logo-figma.png',
    name: 'Figma',
    description: tr('设计文件与评论'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('Figma Personal Access Token'),
    keyHelp:
        tr('在 Figma 的 Settings > Security > Personal access tokens ') +
        tr('里生成令牌 (建议勾 current_user:read) 后粘贴到这里。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。'),
  ),
  ThirdPartyConnectorDef(
    id: 'canva',
    category: ThirdPartyCategory.design,
    logoAsset: 'assets/connectors/logo-canva.png',
    name: 'Canva',
    description: tr('设计与品牌模板 (官方 OAuth 待接入)'),
    authKind: ThirdPartyAuthKind.comingSoon,
    keyHelp:
        tr('Canva 官方 Connect API 与 MCP 只走 OAuth, 没有个人 API ') +
        tr('密钥自带路; 需要先在 Developer Portal 注册应用并配置回调 ') +
        tr('才能一键登录, 接入前还不能连接, 不要把 client secret 填进来。'),
  ),
  // CRM/云/DevOps 第 3 批: 只走官方 API 校验。
      ThirdPartyConnectorDef(
        id: 'salesforce',
        category: ThirdPartyCategory.office,
        logoAsset: 'assets/connectors/logo-salesforce.png',
        name: 'Salesforce',
        description: tr('CRM 客户与商机'),
        authKind: ThirdPartyAuthKind.apiKey,
        keyHint: tr('Salesforce 凭据 JSON'),
        tokenTtl: const Duration(hours: 2),
        keyJoin: ConnectorKeyJoin.json,
        keyFields: <ConnectorKeyField>[
          ConnectorKeyField('Instance URL',
              secret: false,
              jsonKey: 'instance_url',
              hint: 'https://your-domain.my.salesforce.com'),
          ConnectorKeyField('Access Token', jsonKey: 'access_token'),
        ],
        keyHelp: tr('Salesforce 官方 OAuth 没有单把密钥: 访问令牌必须和实例地址成对。') +
            tr('粘贴一行 JSON: {"instance_url":"https://你的域名.my.salesforce.com",') +
            tr('"access_token":"..."}。令牌在 Salesforce 官方 OAuth 流程里获取, ') +
            tr('有效期较短, 过期后重新粘贴。官方 OAuth 一键登录需要先注册 Connected App, 后续支持。') +
            tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。'),
      ),
      ThirdPartyConnectorDef(
        id: 'hubspot',
        category: ThirdPartyCategory.office,
        logoAsset: 'assets/connectors/logo-hubspot.png',
        name: 'HubSpot',
        description: tr('CRM 联系人与营销'),
        authKind: ThirdPartyAuthKind.apiKey,
        keyHint: tr('HubSpot Private App 令牌'),
        keyHelp:
            tr('在 HubSpot 设置的 Integrations > Private Apps 里新建 private app, ') +
                tr('勾上 account-info 读取权限, 复制 access token (pat- 开头) 粘贴到这里。') +
                tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。'),
      ),
      ThirdPartyConnectorDef(
        id: 'vercel',
        category: ThirdPartyCategory.development,
        logoAsset: 'assets/connectors/logo-vercel.png',
        name: 'Vercel',
        description: tr('部署与项目'),
        authKind: ThirdPartyAuthKind.apiKey,
        keyHint: tr('Vercel Access Token'),
        keyHelp: tr('在 Vercel 的 Account Settings > Tokens 里新建 token 后粘贴到这里。') +
            tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。'),
      ),
      ThirdPartyConnectorDef(
        id: 'aws',
        category: ThirdPartyCategory.development,
        logoAsset: 'assets/connectors/logo-aws.png',
        name: 'AWS',
        description: tr('云服务与基础设施'),
        authKind: ThirdPartyAuthKind.apiKey,
        keyHint: tr('AWS 凭据 JSON'),
        keyJoin: ConnectorKeyJoin.json,
        keyFields: <ConnectorKeyField>[
          ConnectorKeyField('Access Key ID',
              secret: false, jsonKey: 'access_key_id'),
          ConnectorKeyField('Secret Access Key',
              jsonKey: 'secret_access_key'),
          ConnectorKeyField(tr('Session Token (可选)'),
              optional: true, jsonKey: 'session_token'),
          ConnectorKeyField(tr('Region (可选)'),
              secret: false, optional: true, jsonKey: 'region',
              hint: 'us-east-1'),
        ],
        keyHelp: tr('AWS 没有单把密钥: Access Key 与 Secret 必须成对, 优先用短期凭据。') +
            tr('粘贴一行 JSON: {"access_key_id":"AKIA...","secret_access_key":"...",') +
            tr('"session_token":"可选","region":"us-east-1"}。校验只向官方 STS 问一次身份, ') +
            tr('不创建不修改任何资源。密钥加密存入云端 Hub 密钥库, 本机只作缓存。'),
      ),
      ThirdPartyConnectorDef(
        id: 'azure',
        category: ThirdPartyCategory.development,
        logoAsset: 'assets/connectors/logo-azure.png',
        name: 'Azure',
        description: tr('云服务与订阅'),
        authKind: ThirdPartyAuthKind.apiKey,
        keyHint: tr('Azure 服务主体 JSON'),
        keyJoin: ConnectorKeyJoin.json,
        keyFields: <ConnectorKeyField>[
          ConnectorKeyField('Tenant ID', secret: false, jsonKey: 'tenant_id'),
          ConnectorKeyField('Client ID', secret: false, jsonKey: 'client_id'),
          ConnectorKeyField('Client Secret', jsonKey: 'client_secret'),
          ConnectorKeyField('Subscription ID',
              secret: false, jsonKey: 'subscription_id'),
        ],
        keyHelp: tr('Azure 没有单把密钥: 服务主体需要租户、应用、密钥与订阅四项。') +
            tr('粘贴一行 JSON: {"tenant_id":"...","client_id":"...",') +
            tr('"client_secret":"...","subscription_id":"..."}。') +
            tr('校验先向 Microsoft 官方登录服务换令牌, 再只读查一次订阅。') +
            tr('密钥加密存入云端 Hub 密钥库, 本机只作缓存。'),
      ),
      ThirdPartyConnectorDef(
        id: 'gcp',
        category: ThirdPartyCategory.development,
        logoAsset: 'assets/connectors/logo-gcp.png',
        name: 'Google Cloud',
        description: tr('云服务与项目'),
        authKind: ThirdPartyAuthKind.apiKey,
        keyHint: tr('Google Cloud OAuth 访问令牌'),
        tokenTtl: const Duration(hours: 1),
        keyHelp: tr('粘贴 Google OAuth 访问令牌 (access token) 连接: ') +
            tr('可用 gcloud auth print-access-token 获取, 有效期较短, 过期后重新粘贴。') +
            tr('服务账号 JSON 密钥需要签名换令牌, 即将支持, 现在不要粘贴服务账号 JSON。') +
            tr('令牌需要至少能看到一个项目才能区分账号。') +
            tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。'),
      ),
      ThirdPartyConnectorDef(
        id: 'sentry',
        category: ThirdPartyCategory.development,
        logoAsset: 'assets/connectors/logo-sentry.png',
        name: 'Sentry',
        description: tr('错误监控与问题'),
        authKind: ThirdPartyAuthKind.apiKey,
        keyHint: tr('Sentry Auth Token'),
        keyHelp:
            tr('在 Sentry 的 Settings 里新建 Auth Token, 勾上 org:read 权限后粘贴到这里。') +
                tr('目前只连 sentry.io 云端, 自托管实例即将支持。') +
                tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。'),
      ),
      // AI 媒体第 5 批: 只走官方 API 探活校验。
  // Runway 官方 organization 响应没有稳定账号 id, 剩余额度是可变
  // 业务属性不能当账号身份 (多账号会互相覆盖/重复), 官方给出
  // 稳定 id 前先占位即将支持; 已存条目仍可列出逐个删除 (见 _connection)。
  ThirdPartyConnectorDef(
    id: 'runway',
    category: ThirdPartyCategory.ai,
    logoAsset: 'assets/connectors/logo-runway.png',
    name: 'Runway',
    description: tr('AI 视频生成 (官方 API 无稳定账号标识, 暂未开放连接)'),
    authKind: ThirdPartyAuthKind.comingSoon,
    keyHelp: tr('Runway 官方 organization 接口不返回稳定账号标识, ') +
        tr('剩余额度会变, 不能用来区分多个账号; 为免多账号互相覆盖, ') +
        tr('这里先占位, 官方提供稳定标识后再开放连接。') +
        tr('此前已连接的条目仍在下方列出, 可逐个断开删除。'),
  ),
  ThirdPartyConnectorDef(
    id: 'elevenlabs',
    category: ThirdPartyCategory.ai,
    logoAsset: 'assets/connectors/logo-elevenlabs.png',
    name: 'ElevenLabs',
    description: tr('AI 配音与语音生成 (官方 API)'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('ElevenLabs API 密钥'),
    keyHelp: tr('在 elevenlabs.io 的 API Keys 页生成密钥后粘贴到这里, ') +
        tr('连接时用官方 user 接口校验。') +
        tr('密钥加密存入云端 Hub 密钥库, 本机只作缓存。'),
  ),
  ThirdPartyConnectorDef(
    id: 'suno',
    category: ThirdPartyCategory.ai,
    logoAsset: 'assets/connectors/logo-suno.png',
    name: 'Suno',
    description: tr('AI 音乐生成 (官方公开 API 未开放)'),
    authKind: ThirdPartyAuthKind.comingSoon,
    keyHelp: tr('Suno 官方 API 目前只有 platform.suno.com 合作方内测, ') +
        tr('没有公开文档和自助密钥, 这里先占位; ') +
        tr('不接非官方逆向接口, 官方公开后再开放连接。'),
  ),
  ThirdPartyConnectorDef(
    id: 'kling',
    category: ThirdPartyCategory.ai,
    logoAsset: 'assets/connectors/logo-kling.png',
    name: 'Kling',
    description: tr('AI 视频生成 (官方 API)'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: 'AccessKey:SecretKey',
    keyJoin: ConnectorKeyJoin.colon,
    keyFields: <ConnectorKeyField>[
      ConnectorKeyField('Access Key'),
      ConnectorKeyField('Secret Key'),
    ],
    keyHelp: tr('在 Kling 开发者后台拿到 Access Key 和 Secret Key 后, ') +
        tr('按 AccessKey:SecretKey 的格式粘贴到这里 (中间一个英文冒号), ') +
        tr('连接时本机按官方规则签 JWT 再校验, 不发给第三方。') +
        tr('密钥加密存入云端 Hub 密钥库, 本机只作缓存。'),
  ),
  ThirdPartyConnectorDef(
    id: 'replicate',
    category: ThirdPartyCategory.ai,
    logoAsset: 'assets/connectors/logo-replicate.png',
    name: 'Replicate',
    description: tr('AI 模型运行平台 (官方 API)'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('Replicate API 令牌'),
    keyHelp: tr('在 replicate.com 的 API tokens 页生成令牌后粘贴到这里, ') +
        tr('连接时用官方 account 接口校验并显示账号名。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。'),
  ),
  ThirdPartyConnectorDef(
    id: 'hugging-face',
    category: ThirdPartyCategory.ai,
    logoAsset: 'assets/connectors/logo-hugging-face.png',
    name: 'Hugging Face',
    description: tr('模型与数据集平台 (官方 API)'),
    authKind: ThirdPartyAuthKind.apiKey,
    keyHint: tr('Hugging Face 访问令牌'),
    keyHelp: tr('在 huggingface.co/settings/tokens 生成访问令牌后粘贴到这里, ') +
        tr('只读任务用 Read 令牌即可, 连接时用官方 whoami 接口校验。') +
        tr('令牌加密存入云端 Hub 密钥库, 本机只作缓存。'),
  ),
];

ThirdPartyConnectorDef? thirdPartyDefById(String id) {
  for (final ThirdPartyConnectorDef def in thirdPartyConnectorCatalog) {
    if (def.id == id) return def;
  }
  return null;
}

/// 一个已连接账号的可见状态。绝不携带密钥本身。
