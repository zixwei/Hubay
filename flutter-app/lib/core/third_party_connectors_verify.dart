part of 'third_party_connectors.dart';

final Provider<ThirdPartyConnectorStore> thirdPartyConnectorStoreProvider =
    Provider<ThirdPartyConnectorStore>(
      (ref) => ThirdPartyConnectorStore(
        cloudSync: ConnectorCloudSync(ref.read(apiClientProvider)),
      ),
    );

/// GitHub whoami 响应 -> 登录名; 形状不对返回 null。
String? githubAccountLabel(Object? data) {
  if (data is Map) {
    final Object? login = data['login'];
    if (login is String && login.trim().isNotEmpty) return login.trim();
  }
  return null;
}

/// Notion /v1/users/me 响应 -> integration 名 (或 bot 所属人)。
String? notionAccountLabel(Object? data) {
  if (data is Map) {
    final Object? name = data['name'];
    if (name is String && name.trim().isNotEmpty) return name.trim();
    final Object? bot = data['bot'];
    if (bot is Map) {
      final Object? workspace = bot['workspace_name'];
      if (workspace is String && workspace.trim().isNotEmpty) {
        return workspace.trim();
      }
    }
  }
  return null;
}

/// Slack auth.test 响应 -> "工作区 · 用户"; ok 不为 true 返回 null。
String? slackAccountLabel(Object? data) {
  if (data is Map && data['ok'] == true) {
    // 逐段先清洗再拼: 零宽-only 的 team/user 清洗后为空
    // 直接丢弃, 不让分隔符 '·' 冒充 label (m3/m5 耦合,
    // 与 WhatsApp/Zoom 逐段清洗同口径)。
    final String? team =
        cleanThirdPartyLabel(data['team'] is String ? data['team'] as String : null);
    final String? user =
        cleanThirdPartyLabel(data['user'] is String ? data['user'] as String : null);
    final List<String> parts = <String>[
      if (team != null) team,
      if (user != null) user,
    ];
    return parts.isEmpty ? null : parts.join(' · ');
  }
  return null;
}

/// Google userinfo 响应 -> 邮箱 (或姓名)。
String? googleAccountLabel(Object? data) {
  if (data is Map) {
    for (final String field in <String>['email', 'name']) {
      final Object? value = data[field];
      if (value is String && value.trim().isNotEmpty) return value.trim();
    }
  }
  return null;
}

/// Gmail profile 响应 -> 邮箱地址。
String? gmailAccountLabel(Object? data) {
  if (data is Map) {
    final Object? email = data['emailAddress'];
    if (email is String && email.trim().isNotEmpty) return email.trim();
  }
  return null;
}

/// 服务端账号标识净化: 去控制字符与 Cf 格式控制符 (零宽/
/// bidi override 等, 与 cleanThirdPartyLabel 同一集合),
/// 折叠空白, 截断到 80 字。净化后为空返回 null (wuse #317 M4/m5)。
String? sanitizeAccountLabel(String? raw) {
  if (raw == null) return null;
  final StringBuffer out = StringBuffer();
  bool lastSpace = true;
  for (final int rune in raw.runes) {
    if (_isFormatControlRune(rune)) continue;
    if (rune <= 0x20 ||
        (rune >= 0x7F && rune <= 0x9F) ||
        rune == 0x2028 ||
        rune == 0x2029) {
      if (!lastSpace) {
        out.write(' ');
        lastSpace = true;
      }
      continue;
    }
    out.writeCharCode(rune);
    lastSpace = false;
  }
  String cleaned = out.toString().trim();
  if (cleaned.isEmpty) return null;
  final List<int> runes = cleaned.runes.toList();
  if (runes.length > 80) {
    cleaned = String.fromCharCodes(runes.take(80)).trim();
  }
  return cleaned.isEmpty ? null : cleaned;
}

String? _cleanField(Object? value) =>
    value is String ? sanitizeAccountLabel(value) : null;

bool _hasErrorField(Map<dynamic, dynamic> data) =>
    data.containsKey('error') && data['error'] != null;

String? _stringId(Object? value) {
  if (value is! String) return null;
  final String trimmed = value.trim();
  return trimmed.isEmpty ? null : trimmed;
}

/// 令牌归一化: 反复剥掉误粘的 Bearer 前缀 (大小写不敏感)。
/// 只剥前缀, 不改令牌本体 (wuse #317 M3)。
String normalizeBearerToken(String key) {
  String token = key.trim();
  if (token.toLowerCase() == 'bearer') return '';
  while (token.length > 7 &&
      token.substring(0, 7).toLowerCase() == 'bearer ') {
    token = token.substring(7).trim();
  }
  return token;
}

/// 连接入口凭据归一化 (规范化层统一修, 不逐入口打补丁):
/// 通讯类误粘的 Bot/Bearer 前缀先剥掉再进空白/控制字符门,
/// 存的也是归一化后的凭据; Discord 的 Bearer (个人账号令牌)
/// 仍由 discordAuthorization 明确拒绝。格式本身不对的
/// WhatsApp 整串原样返回, 交校验层给格式文案。
String normalizeThirdPartyCredential(String defId, String key) {
  switch (defId) {
    case 'discord':
      return discordAuthorization(key).substring(4);
    case 'zoom':
    case 'microsoft-365':
    case 'outlook':
    case 'microsoft-teams':
      return normalizeBearerToken(key);
    case 'whatsapp':
      final ({String phoneNumberId, String accessToken})? credential =
          parseWhatsAppCredential(key);
      return credential == null
          ? key
          : '${credential.phoneNumberId}:${credential.accessToken}';
    default:
      return key;
  }
}

/// 令牌显式格式预检: 含控制字符/空白一律拒绝, 不靠传输层头
/// 校验兜底, 也不发请求 (wuse #317 M3)。报错不回显令牌。
void _requireCleanToken(String token, String message) {
  if (token.isEmpty ||
      token.codeUnits.any((int c) => c <= 0x20 || c == 0x7F)) {
    throw ThirdPartyConnectException(message);
  }
}

/// Discord /users/@me 响应 -> Bot 用户名。身份门: 必须是 Bot
/// (bot==true) 且有 id 与 username, 否则 null (个人账号/OAuth
/// bearer 响应 bot 不为 true, 一律不认, wuse #317 B1/B2)。
String? discordAccountLabel(Object? data) {
  if (data is! Map || _hasErrorField(data)) return null;
  if (data['bot'] != true) return null;
  final String? id = _stringId(data['id']);
  if (id == null || !RegExp(r'^\d+$').hasMatch(id)) return null;
  return _cleanField(data['username']);
}

/// Discord Authorization 头: 只认 Bot Token, 官方 "Bot " 前缀;
/// 已带 Bot 前缀 (大小写不敏感, 可重复误粘) 归一化; Bearer
/// 前缀是个人账号/OAuth 令牌, 直接拒绝不发请求 (B1/M2)。
String discordAuthorization(String key) {
  String token = key.trim();
  while (token.length > 4 && token.substring(0, 4).toLowerCase() == 'bot ') {
    token = token.substring(4).trim();
  }
  if (token.toLowerCase() == 'bearer' ||
      (token.length > 7 && token.substring(0, 7).toLowerCase() == 'bearer ')) {
    throw ThirdPartyConnectException(
      tr('Discord 只连 Bot, 不要粘贴个人账号 token, 请粘贴 Bot 页的 Bot Token'),
    );
  }
  if (token.toLowerCase() == 'bot') {
    throw ThirdPartyConnectException(
      tr('Discord Bot Token 格式不对, 请粘贴 Bot 页的完整 Bot Token'),
    );
  }
  _requireCleanToken(
    token,
    tr('Discord Bot Token 格式不对, 请粘贴 Bot 页的完整 Bot Token'),
  );
  return 'Bot $token';
}

/// Telegram getMe 响应 -> "@Bot用户名" (或 Bot 显示名)。身份门:
/// ok==true、result 为对象、is_bot==true、有数字 id, 且有
/// username 或 first_name, 否则 null (B2)。
String? telegramAccountLabel(Object? data) {
  if (data is! Map || data['ok'] != true) return null;
  final Object? result = data['result'];
  if (result is! Map || _hasErrorField(result)) return null;
  if (result['is_bot'] != true) return null;
  final Object? id = result['id'];
  if (id is! int || id <= 0) return null;
  final String? username = _cleanField(result['username']);
  if (username != null) return sanitizeAccountLabel('@$username');
  return _cleanField(result['first_name']);
}

/// WhatsApp 复合凭据: "phone_number_id:access_token"。
/// Phone Number ID 是纯数字, 访问令牌取冒号后的全部内容
/// (误粘 Bearer 前缀归一化剥掉)。格式不对返回 null。
({String phoneNumberId, String accessToken})? parseWhatsAppCredential(
  String key,
) {
  final int sep = key.indexOf(':');
  if (sep <= 0) return null;
  final String phoneNumberId = key.substring(0, sep).trim();
  final String accessToken = normalizeBearerToken(key.substring(sep + 1));
  if (!RegExp(r'^\d+$').hasMatch(phoneNumberId) ||
      accessToken.isEmpty ||
      accessToken.codeUnits.any((int c) => c <= 0x20 || c == 0x7F)) {
    return null;
  }
  return (phoneNumberId: phoneNumberId, accessToken: accessToken);
}

/// WhatsApp Cloud API 号码节点响应 -> "认证名 · 展示号码"。
/// 身份门: 无 error、返回 id 与请求 phone_number_id 一致
/// (传 [expectedPhoneNumberId] 时), 且有展示字段, 否则 null,
/// 防账号错绑 (B2)。
String? whatsappAccountLabel(Object? data, {String? expectedPhoneNumberId}) {
  if (data is! Map || _hasErrorField(data)) return null;
  final String? id = _stringId(data['id']);
  if (id == null || !RegExp(r'^\d+$').hasMatch(id)) return null;
  if (expectedPhoneNumberId != null && id != expectedPhoneNumberId) {
    return null;
  }
  final List<String> parts = <String>[
    if (_cleanField(data['verified_name']) != null)
      _cleanField(data['verified_name'])!,
    if (_cleanField(data['display_phone_number']) != null)
      _cleanField(data['display_phone_number'])!,
  ];
  return parts.isEmpty ? null : sanitizeAccountLabel(parts.join(' · '));
}

/// Zoom /v2/users/me 响应 -> 邮箱 (或显示名, 再不行回退 id)。
/// 身份门: 无 error 且 id 在场; 只有 id 无 email 也成功 (B2)。
String? zoomAccountLabel(Object? data) {
  if (data is! Map || _hasErrorField(data)) return null;
  final String? id = _stringId(data['id']);
  if (id == null) return null;
  for (final String field in <String>['email', 'display_name']) {
    final String? value = _cleanField(data[field]);
    if (value != null) return value;
  }
  final List<String> parts = <String>[
    if (_cleanField(data['first_name']) != null)
      _cleanField(data['first_name'])!,
    if (_cleanField(data['last_name']) != null)
      _cleanField(data['last_name'])!,
  ];
  if (parts.isNotEmpty) return sanitizeAccountLabel(parts.join(' '));
  return sanitizeAccountLabel(id);
}

/// Microsoft Graph /me 响应 -> 邮箱 / UPN / 显示名。身份门:
/// 无 error、id 在场、且有身份字段, 否则 null (B2)。
String? microsoftAccountLabel(Object? data) {
  if (data is! Map || _hasErrorField(data)) return null;
  if (_stringId(data['id']) == null) return null;
  for (final String field in <String>[
    'mail',
    'userPrincipalName',
    'displayName',
  ]) {
    final String? value = _cleanField(data[field]);
    if (value != null) return value;
  }
  return null;
}

/// YouTube channels?mine=true 响应 -> 频道名; 无频道返回 null
/// (连接本身仍以 HTTP 200 为准)。
String? youtubeAccountLabel(Object? data) {
  if (data is Map && data['items'] is List) {
    final List<dynamic> items = data['items'] as List<dynamic>;
    if (items.isNotEmpty && items.first is Map) {
      final Object? snippet = (items.first as Map)['snippet'];
      if (snippet is Map) {
        final Object? title = snippet['title'];
        if (title is String && title.trim().isNotEmpty) return title.trim();
      }
    }
  }
  return null;
}

/// YouTube channels?mine=true 响应 -> 展示频道名 + 稳定频道 id
/// 身份; 无频道/id 或 id 坏形状时身份为空 (连接本身仍以
/// HTTP 200 为准, 去重时身份定不了就新增, 不拿频道名覆盖)。
ThirdPartyVerifiedAccount youtubeVerifiedAccount(Object? data) {
  String? channelId;
  if (data is Map && data['items'] is List) {
    final List<dynamic> items = data['items'] as List<dynamic>;
    if (items.isNotEmpty && items.first is Map) {
      final Object? id = (items.first as Map)['id'];
      if (id is String) channelId = cleanThirdPartyStableId(id.trim());
    }
  }
  return ThirdPartyVerifiedAccount(
    label: cleanThirdPartyLabel(youtubeAccountLabel(data)),
    identities: channelId == null
        ? const <String>[]
        : cleanThirdPartyIdentities(
            <String>['youtube-channel:$channelId'],
          ),
  );
}

/// Stripe /v1/account 响应 -> 账号名 (带 live/test 后缀区分环境)。
String? stripeAccountLabel(Object? data) {
  if (data is! Map) return null;
  String? name;
  final Object? settings = data['settings'];
  if (settings is Map && settings['dashboard'] is Map) {
    final Object? display = (settings['dashboard'] as Map)['display_name'];
    if (display is String && display.trim().isNotEmpty) name = display.trim();
  }
  if (name == null && data['business_profile'] is Map) {
    final Object? biz = (data['business_profile'] as Map)['name'];
    if (biz is String && biz.trim().isNotEmpty) name = biz.trim();
  }
  if (name == null) {
    for (final String field in <String>['email', 'id']) {
      final Object? value = data[field];
      if (value is String && value.trim().isNotEmpty) {
        name = value.trim();
        break;
      }
    }
  }
  if (name == null) return null;
  final Object? live = data['livemode'];
  if (live == true) return '$name · live';
  if (live == false) return '$name · test';
  return name;
}

/// Shopify 复合粘贴解析: 「域名|令牌」(也接受空格/换行分隔)。
/// 域名必须是 *.myshopify.com, 否则返回 null (防把令牌发去别处)。
({String domain, String token})? parseShopifyCredential(String raw) {
  final List<String> parts = raw
      .trim()
      .split(RegExp(r'[|\s]+'))
      .where((String part) => part.isNotEmpty)
      .toList();
  if (parts.length != 2) return null;
  String domain = parts[0].toLowerCase();
  domain = domain.replaceFirst(RegExp(r'^https?://'), '');
  if (domain.endsWith('/')) domain = domain.substring(0, domain.length - 1);
  if (!RegExp(r'^[a-z0-9][a-z0-9-]*\.myshopify\.com$').hasMatch(domain)) {
    return null;
  }
  if (parts[1].isEmpty) return null;
  return (domain: domain, token: parts[1]);
}

/// Shopify shop.json 响应 -> 「店名 · 域名」。
String? shopifyAccountLabel(Object? data, String domain) {
  if (data is Map && data['shop'] is Map) {
    final Object? name = (data['shop'] as Map)['name'];
    if (name is String && name.trim().isNotEmpty) {
      return '${name.trim()} · $domain';
    }
  }
  return domain;
}

/// PayPal 复合粘贴解析: 「live|sandbox 必须写明|Client ID|Secret」。
/// 环境不写明或写错返回 null, 不猜 (猜错会拿正式凭据打沙盒或反之)。
({String environment, String clientId, String secret})? parsePayPalCredential(
  String raw,
) {
  final List<String> parts = raw
      .trim()
      .split('|')
      .map((String part) => part.trim())
      .toList();
  if (parts.length != 3) return null;
  final String environment = parts[0].toLowerCase();
  if (environment != 'live' && environment != 'sandbox') return null;
  if (parts[1].isEmpty || parts[2].isEmpty) return null;
  if (parts[1].contains(RegExp(r'\s')) || parts[2].contains(RegExp(r'\s'))) {
    return null;
  }
  return (environment: environment, clientId: parts[1], secret: parts[2]);
}

/// PayPal OAuth 令牌响应 -> 「PayPal live · app_id」。
String? paypalAccountLabel(Object? data, String environment) {
  if (data is Map) {
    final Object? appId = data['app_id'];
    if (appId is String && appId.trim().isNotEmpty) {
      return 'PayPal $environment · ${appId.trim()}';
    }
  }
  return 'PayPal $environment';
}

/// Supabase Management API /v1/projects 响应 (项目列表) -> 标识。
String? supabaseAccountLabel(Object? data) {
  if (data is! List) return null;
  if (data.isEmpty) return trf('Supabase · {0} 个项目', <Object?>[0]);
  String? first;
  final Object? head = data.first;
  if (head is Map) {
    for (final String field in <String>['name', 'ref', 'id']) {
      final Object? value = head[field];
      if (value is String && value.trim().isNotEmpty) {
        first = value.trim();
        break;
      }
    }
  }
  if (first == null) {
    return trf('Supabase · {0} 个项目', <Object?>[data.length]);
  }
  if (data.length == 1) return first;
  return trf('{0} 等 {1} 个项目', <Object?>[first, data.length]);
}

/// Firebase Management API projects 响应 -> 标识。
String? firebaseAccountLabel(Object? data) {
  if (data is! Map || data['results'] is! List) return null;
  final List<dynamic> results = data['results'] as List<dynamic>;
  if (results.isEmpty) return trf('Firebase · {0} 个项目', <Object?>[0]);
  String? first;
  final Object? head = results.first;
  if (head is Map) {
    for (final String field in <String>['displayName', 'projectId']) {
      final Object? value = head[field];
      if (value is String && value.trim().isNotEmpty) {
        first = value.trim();
        break;
      }
    }
  }
  if (first == null) {
    return trf('Firebase · {0} 个项目', <Object?>[results.length]);
  }
  if (results.length == 1) return first;
  return trf('{0} 等 {1} 个项目', <Object?>[first, results.length]);
}

/// 数据库探活错误 -> 界面文案 (不带连接串与服务器原文)。
ThirdPartyConnectException dataPayProbeFailure(
  ThirdPartyConnectorDef def,
  DataPayProbeError error,
) {
  final String message = switch (error) {
    DataPayProbeError.invalidFormat => trf(
      '{0} 连接串格式不对, 请按上面的格式粘贴完整连接串',
      <Object?>[def.name],
    ),
    DataPayProbeError.srvUnsupported => tr(
      'mongodb+srv:// 暂不支持, 请改用标准连接串 mongodb://主机:端口/数据库',
    ),
    DataPayProbeError.authRejected => trf(
      '{0} 拒绝了这个连接串, 请确认用户、密码与数据库没填错',
      <Object?>[def.name],
    ),
    DataPayProbeError.unsupportedAuth => trf(
      '{0} 的认证方式暂不支持, 需要 SCRAM-SHA-256',
      <Object?>[def.name],
    ),
    DataPayProbeError.cleartextRefused => tr(
      '服务器要求明文密码但连接未加密, 已拒绝发送; 请加 sslmode=require',
    ),
    DataPayProbeError.md5Refused => tr(
      '服务器要求 MD5 密码响应但连接未加密, 已拒绝发送; 请加 sslmode=require',
    ),
    DataPayProbeError.tlsUnsupported => trf(
      '{0} 服务器不支持 TLS, 已拒绝明文连接; 确认要明文请显式写 sslmode=disable',
      <Object?>[def.name],
    ),
    DataPayProbeError.unreachable => trf('连不上 {0}, 请检查主机、端口与网络后重试', <Object?>[
      def.name,
    ]),
    DataPayProbeError.serverError => trf('{0} 校验失败, 请稍后重试', <Object?>[
      def.name,
    ]),
  };
  return ThirdPartyConnectException(message);
}

/// Dropbox get_current_account 响应 -> 邮箱 (或姓名)。
String? dropboxAccountLabel(Object? data) {
  if (data is Map) {
    final Object? email = data['email'];
    if (email is String && email.trim().isNotEmpty) return email.trim();
    final Object? name = data['name'];
    if (name is Map) {
      final Object? display = name['display_name'];
      if (display is String && display.trim().isNotEmpty) {
        return display.trim();
      }
    }
  }
  return null;
}

/// 通讯类稳定账号 id (去重键): 与各家 label 身份门同条件,
/// 形状不对返回 null。带家族前缀, 与 label 分开, label 只作展示。
String? discordStableId(Object? data) {
  if (data is! Map || _hasErrorField(data)) return null;
  if (data['bot'] != true) return null;
  final String? id = _stringId(data['id']);
  if (id == null || !RegExp(r'^\d+$').hasMatch(id)) return null;
  return 'discord:user:$id';
}

String? telegramStableId(Object? data) {
  if (data is! Map || data['ok'] != true) return null;
  final Object? result = data['result'];
  if (result is! Map || _hasErrorField(result)) return null;
  if (result['is_bot'] != true) return null;
  final Object? id = result['id'];
  if (id is! int || id <= 0) return null;
  return 'telegram:bot:$id';
}

String? whatsappStableId(Object? data, {String? expectedPhoneNumberId}) {
  if (data is! Map || _hasErrorField(data)) return null;
  final String? id = _stringId(data['id']);
  if (id == null || !RegExp(r'^\d+$').hasMatch(id)) return null;
  if (expectedPhoneNumberId != null && id != expectedPhoneNumberId) {
    return null;
  }
  return 'whatsapp:phone-number-id:$id';
}

String? zoomStableId(Object? data) {
  if (data is! Map || _hasErrorField(data)) return null;
  final String? id = _stringId(data['id']);
  return id == null ? null : 'zoom:user:$id';
}

String? microsoftStableId(Object? data) {
  if (data is! Map || _hasErrorField(data)) return null;
  final String? id = _stringId(data['id']);
  return id == null ? null : 'microsoft:user:$id';
}

/// Slack auth.test 稳定 id: team_id|user_id 都在才认; ok:true
/// 已证明令牌有效, 两者缺失时不拦连接 (label 可空), 只失去
/// 稳定去重键, 不冒充身份确认。
String? slackStableId(Object? data) {
  if (data is! Map || data['ok'] != true) return null;
  final String? teamId = _stringId(data['team_id']);
  final String? userId = _stringId(data['user_id']);
  if (teamId == null || userId == null) return null;
  if (hasBadCredentialChars(teamId) || hasBadCredentialChars(userId)) {
    return null;
  }
  return '$teamId|$userId';
}

/// 身份未确认即拒绝: HTTP 200 但响应认不出账号 (label 或稳定
/// id 任一缺失) 时不许落盘 (wuse #317 B2, 合 main 后与稳定 id
/// 去重口径对齐)。
ThirdPartyVerifiedIdentity _requireIdentity(
  ThirdPartyConnectorDef def,
  String? label,
  String? stableId,
) {
  final String? cleanStableId = cleanThirdPartyStableId(stableId);
  // m8 纵深防御: 判清洗后 label 非空, 不只判入参非 null。
  final String? cleanLabel = sanitizeAccountLabel(label);
  if (cleanLabel == null || cleanStableId == null) {
    throw ThirdPartyConnectException(
      trf('{0} 校验失败: 没确认到账号身份, 请确认令牌没填错后重试', <Object?>[def.name]),
    );
  }
  return ThirdPartyVerifiedIdentity(
    label: cleanLabel,
    stableId: cleanStableId,
  );
}

/// Airtable meta/whoami 响应 -> 邮箱 (需 user.email:read) 或用户 id。
String? airtableAccountLabel(Object? data) {
  if (data is Map) {
    for (final String field in <String>['email', 'id']) {
      final Object? value = data[field];
      if (value is String && value.trim().isNotEmpty) return value.trim();
    }
  }
  return null;
}

/// Jira myself 响应 -> 显示名 (或邮箱)。
String? jiraAccountLabel(Object? data) {
  if (data is Map) {
    for (final String field in <String>['displayName', 'emailAddress']) {
      final Object? value = data[field];
      if (value is String && value.trim().isNotEmpty) return value.trim();
    }
  }
  return null;
}

/// Linear viewer 查询响应 -> 邮箱 (或姓名); GraphQL errors 时 null。
String? linearAccountLabel(Object? data) {
  if (data is Map && data['data'] is Map) {
    final Object? viewer = (data['data'] as Map)['viewer'];
    if (viewer is Map) {
      for (final String field in <String>['email', 'name']) {
        final Object? value = viewer[field];
        if (value is String && value.trim().isNotEmpty) return value.trim();
      }
    }
  }
  return null;
}

/// Asana users/me 响应 (data 包裹) -> 邮箱 (或姓名)。
String? asanaAccountLabel(Object? data) {
  if (data is Map && data['data'] is Map) {
    final Map<dynamic, dynamic> user = data['data'] as Map;
    for (final String field in <String>['email', 'name']) {
      final Object? value = user[field];
      if (value is String && value.trim().isNotEmpty) return value.trim();
    }
  }
  return null;
}

/// Trello members/me 响应 -> "全名 (@用户名)" 或其一。
String? trelloAccountLabel(Object? data) {
  if (data is Map) {
    final Object? fullName = data['fullName'];
    final Object? username = data['username'];
    final String name =
        fullName is String && fullName.trim().isNotEmpty
            ? fullName.trim()
            : '';
    final String user =
        username is String && username.trim().isNotEmpty
            ? username.trim()
            : '';
    if (name.isNotEmpty && user.isNotEmpty) return '$name (@$user)';
    if (user.isNotEmpty) return user;
    if (name.isNotEmpty) return name;
  }
  return null;
}

/// GitLab /user 响应 -> 用户名 (或姓名)。
String? gitlabAccountLabel(Object? data) {
  if (data is Map) {
    for (final String field in <String>['username', 'name']) {
      final Object? value = data[field];
      if (value is String && value.trim().isNotEmpty) return value.trim();
    }
  }
  return null;
}

/// Figma /v1/me 响应 -> 邮箱 (或 handle)。
String? figmaAccountLabel(Object? data) {
  if (data is Map) {
    for (final String field in <String>['email', 'handle']) {
      final Object? value = data[field];
      if (value is String && value.trim().isNotEmpty) return value.trim();
    }
  }
  return null;
}

String? _stableStringId(Object? value) =>
    value is String ? cleanThirdPartyStableId(value) : null;

/// 各家 whoami 响应 -> 稳定账号 id; 形状不对返回 null。
/// 只有 GitLab 官方 id 是数字, 其余家非字符串一律不认。
String? dropboxStableId(Object? data) =>
    data is Map ? _stableStringId(data['account_id']) : null;

String? airtableStableId(Object? data) =>
    data is Map ? _stableStringId(data['id']) : null;

String? jiraStableId(Object? data, String site) {
  if (data is! Map) return null;
  final String? accountId = _stableStringId(data['accountId']);
  return accountId == null ? null : '$site|$accountId';
}

String? linearStableId(Object? data) {
  if (data is Map && data['data'] is Map) {
    final Object? viewer = (data['data'] as Map)['viewer'];
    if (viewer is Map) return _stableStringId(viewer['id']);
  }
  return null;
}

String? asanaStableId(Object? data) {
  if (data is Map && data['data'] is Map) {
    return _stableStringId((data['data'] as Map)['gid']);
  }
  return null;
}

String? trelloStableId(Object? data) =>
    data is Map ? _stableStringId(data['id']) : null;

String? gitlabStableId(Object? data) {
  if (data is Map) {
    final Object? id = data['id'];
    // 只认正整数; 小数/字符串/布尔都不当稳定 id。
    if (id is int && id > 0) return id.toString();
  }
  return null;
}

String? figmaStableId(Object? data) =>
    data is Map ? _stableStringId(data['id']) : null;

/// 第 3 批稳定 id 规范化层: 所有 label/stableId 都从同一组解析
/// 函数派生 (解码后的形状判定 -> 大小写折叠 -> 字符集判定 ->
/// cleanThirdPartyStableId), 不在各入口逐变体打补丁。只认官方
/// 文档形状的字段位置, 不深搜、不捞嵌套/包裹形状里的 id, 也不
/// 把凭据包里自带的值回声当服务器确认。形状不对一律 null,
/// 由 _requireStableIdentity 拒绝落盘。
String? _stableToken(
  Object? value,
  RegExp pattern, {
  bool lowerCase = false,
}) {
  if (value is! String) return null;
  final String folded = lowerCase ? value.toLowerCase() : value;
  if (!pattern.hasMatch(folded)) return null;
  return cleanThirdPartyStableId(folded);
}

/// 共享身份判定规则 (F5-F9, 规范化层单管线): 身份字段在场
/// (键存在且非 null) 但形状坏 -> 拒绝, 回退只许发生在字段
/// 缺失时, 绝不越过损坏字段去捞下一个; 同类身份值出现多处
/// 且不一致 -> 拒绝, 绝不静默挑一个。各家解析都走这一处,
/// 不逐变体打补丁。
bool _hasIdentityField(Map<dynamic, dynamic> map, String key) =>
    map.containsKey(key) && map[key] != null;

({bool present, String? value}) _identityCandidate(
  Map<dynamic, dynamic> map,
  String key,
  RegExp pattern, {
  bool lowerCase = false,
  String? Function(String token)? canonicalize,
}) {
  if (!_hasIdentityField(map, key)) {
    return (present: false, value: null);
  }
  String? value = _stableToken(map[key], pattern, lowerCase: lowerCase);
  if (value != null && canonicalize != null) value = canonicalize(value);
  return (present: true, value: value);
}

/// 同类候选归一: ok=false 表示有在场坏形状或多值不一致
/// (调用方必须整体拒绝, 不能回退别类); ok=true 且 value=null
/// 表示全部缺失 (才许回退); value 非空为唯一一致值。
({bool ok, String? value}) _resolveIdentityCandidates(
  List<({bool present, String? value})> candidates,
) {
  String? result;
  for (final ({bool present, String? value}) candidate in candidates) {
    if (!candidate.present) continue;
    if (candidate.value == null) return (ok: false, value: null);
    if (result != null && result != candidate.value) {
      return (ok: false, value: null);
    }
    result = candidate.value;
  }
  return (ok: true, value: result);
}

/// Salesforce userinfo 响应 -> 邮箱 (或姓名, 只作展示)。
String? salesforceAccountLabel(Object? data) {
  if (data is Map) {
    for (final String field in <String>[
      'email',
      'preferred_username',
      'name',
    ]) {
      final Object? value = data[field];
      if (value is String && value.trim().isNotEmpty) return value.trim();
    }
  }
  return null;
}

/// Salesforce org id 规范形: 18 位形 = 15 位 + 3 位大小写校验
/// 后缀, 规范形取前 15 位, 15/18 两种写法去重到同一条目;
/// 其余长度原样 (形状判定在调用方)。
String _salesforceOrgCanonical(String org) =>
    org.length == 18 ? org.substring(0, 15) : org;

/// Salesforce sub 官方形态解析: 只认 https + salesforce.com /
/// force.com 家族主机 (含 login/test/实例主机) + 无 userinfo +
/// 路径恰为 /id/<orgId>/<userId> (两段均 id 形状, 原始路径段
/// 不许百分号编码) + 无 query/fragment。任一不符返回 null,
/// 不从任意 URL 里捞 org 段。
String? _salesforceSubOrg(Object? sub) {
  if (sub is! String) return null;
  final Uri? uri = Uri.tryParse(sub);
  if (uri == null || uri.scheme != 'https') return null;
  final String host = uri.host.toLowerCase();
  final bool officialHost = host == 'salesforce.com' ||
      host.endsWith('.salesforce.com') ||
      host == 'force.com' ||
      host.endsWith('.force.com');
  if (!officialHost) return null;
  // authority 必须恰为主机或主机:443, userinfo (含空 userinfo
  // 的 @, Uri 规范化会吞掉, 须看原文) 与非 443 端口一律拒绝。
  if (uri.authority != host && uri.authority != '$host:443') return null;
  final int schemeEnd = sub.indexOf('://');
  if (schemeEnd < 0) return null;
  final int rawPathStart = sub.indexOf('/', schemeEnd + 3);
  if (rawPathStart < 0) return null;
  if (sub.substring(schemeEnd + 3, rawPathStart).contains('@')) {
    return null;
  }
  if (uri.hasQuery || uri.hasFragment) return null;
  // 原始路径段判定: Uri.path 会把 %30 这类百分号编码规范化
  // 成明文, 必须看 sub 原文里 authority 之后的原始路径。
  final List<String> rawSegments =
      sub.substring(rawPathStart).split('/');
  if (rawSegments.length != 4 ||
      rawSegments[0].isNotEmpty ||
      rawSegments[1] != 'id') {
    return null;
  }
  final RegExp idShape = RegExp(r'^[A-Za-z0-9_-]+$');
  if (!idShape.hasMatch(rawSegments[2]) ||
      !idShape.hasMatch(rawSegments[3])) {
    return null;
  }
  return _salesforceOrgCanonical(rawSegments[2]);
}

/// Salesforce 稳定 id: organization_id 与 sub 两处同类身份走
/// 共享规则 — 任一在场但形状坏、或两处 org 规范形不一致,
/// 整体拒绝; 只在缺失时才靠另一处。邮箱/姓名只是展示。
String? salesforceStableId(Object? data) {
  if (data is! Map) return null;
  final ({bool present, String? value}) orgField = _identityCandidate(
    data,
    'organization_id',
    RegExp(r'^[A-Za-z0-9_-]+$'),
    canonicalize: _salesforceOrgCanonical,
  );
  final ({bool present, String? value}) subField = (
    present: _hasIdentityField(data, 'sub'),
    value: _salesforceSubOrg(data['sub']),
  );
  final ({bool ok, String? value}) resolved =
      _resolveIdentityCandidates(<({bool present, String? value})>[
    orgField,
    subField,
  ]);
  if (!resolved.ok || resolved.value == null) return null;
  return 'salesforce:org:${resolved.value}';
}

/// HubSpot portalId 规范化: 只接受有限正整数 (数字或纯数字
/// 字符串), num 与字符串统一上限 2^53-1 (以上 double 已不能
/// 精确表示整数), 前导零折叠。Infinity/NaN/小数/0/负数/布尔/
/// 全角数字等坏形状一律 null, 不截断、不合成, 也不让 toInt
/// 抛错逃逸。label 与 stableId 共用这一处判定。
int? hubspotPortalId(Object? data) {
  if (data is! Map) return null;
  const int cap = 9007199254740991; // 2^53-1
  final Object? portalId = data['portalId'];
  if (portalId is num) {
    if (portalId.isFinite &&
        portalId > 0 &&
        portalId <= cap &&
        portalId == portalId.truncate()) {
      return portalId.toInt();
    }
    return null;
  }
  if (portalId is String) {
    final String trimmed = portalId.trim();
    if (RegExp(r'^[0-9]+$').hasMatch(trimmed)) {
      // 先用 BigInt 比上限, 超长数字串不靠 int 解析溢出判定。
      final BigInt? parsed = BigInt.tryParse(trimmed);
      if (parsed != null &&
          parsed > BigInt.zero &&
          parsed <= BigInt.from(cap)) {
        return parsed.toInt();
      }
    }
  }
  return null;
}

/// HubSpot account-info 响应 -> portal 展示标识。
String? hubspotAccountLabel(Object? data) {
  final int? portalId = hubspotPortalId(data);
  return portalId == null ? null : trf('Portal {0}', <Object?>[portalId]);
}

/// HubSpot 稳定 id: 规范化后的 portalId。
String? hubspotStableId(Object? data) {
  final int? portalId = hubspotPortalId(data);
  return portalId == null ? null : 'hubspot:portal:$portalId';
}

/// Vercel /v2/user 响应 user 嵌套迭代展开, 深度帽 8 (最多展开
/// 8 层 user), 超帽/自引用/user 在场但非对象返回 null, 深嵌套
/// 不递归爆栈。返回从顶层到最内层 user 的整条路径, label 与
/// stableId 共用; 身份候选从整条路径收集, 中间层藏的同类 id
/// 与最内层不一致同样拒绝, 不静默挑一层。
List<Map<dynamic, dynamic>>? _vercelUserPath(Object? data) {
  if (data is! Map) return null;
  final List<Map<dynamic, dynamic>> path = <Map<dynamic, dynamic>>[data];
  Map<dynamic, dynamic> current = data;
  while (_hasIdentityField(current, 'user')) {
    if (path.length - 1 == 8) return null;
    final Object? user = current['user'];
    if (user is! Map) return null;
    current = user;
    path.add(current);
  }
  return path;
}

/// Vercel /v2/user 响应 -> 用户名 (或邮箱/姓名, 只作展示);
/// 只有 team 形状时回退 team 名/slug 展示。
String? vercelAccountLabel(Object? data) {
  final List<Map<dynamic, dynamic>>? path = _vercelUserPath(data);
  if (path == null) return null;
  final Map<dynamic, dynamic> userMap = path.last;
  for (final String field in <String>['username', 'email', 'name']) {
    final Object? value = userMap[field];
    if (value is String && value.trim().isNotEmpty) return value.trim();
  }
  for (final Map<dynamic, dynamic> map in path) {
    final Object? team = map['team'];
    if (team is Map) {
      for (final String field in <String>['name', 'slug']) {
        final Object? value = team[field];
        if (value is String && value.trim().isNotEmpty) return value.trim();
      }
    }
  }
  return null;
}

/// Vercel 稳定 id (官方 /v2/user 形状 {"user": {...}}; team
/// 范围令牌的真形状未实测, UNKNOWN, 只按已记录的 team.id /
/// user.teamId 位置回退): user 身份只认 user 位置内的 id,
/// 顶层裸 id / 顶层 teamId 不是文档位置, 在场即拒绝。共享
/// 规则: user.id 在场但形状坏拒绝, 不回退 team; team 候选
/// (各层 team.id 与 user 层 teamId) 任一在场坏形状或多值
/// 不一致拒绝, 即使 user id 合法也不静默挑; team 回退只在
/// user id 缺失时。user 与 team 用不同前缀, 同串不跨类碰撞。
String? vercelStableId(Object? data) {
  final List<Map<dynamic, dynamic>>? path = _vercelUserPath(data);
  if (path == null) return null;
  final Map<dynamic, dynamic> top = path.first;
  if (_hasIdentityField(top, 'id') || _hasIdentityField(top, 'teamId')) {
    return null;
  }
  final RegExp idShape = RegExp(r'^[A-Za-z0-9_-]+$');
  final ({bool ok, String? value}) user = _resolveIdentityCandidates(
    <({bool present, String? value})>[
      for (final Map<dynamic, dynamic> map in path.skip(1))
        _identityCandidate(map, 'id', idShape),
    ],
  );
  if (!user.ok) return null;
  final List<({bool present, String? value})> teamCandidates =
      <({bool present, String? value})>[];
  for (int i = 0; i < path.length; i++) {
    final Map<dynamic, dynamic> map = path[i];
    if (_hasIdentityField(map, 'team')) {
      final Object? team = map['team'];
      if (team is! Map) return null;
      teamCandidates.add(_identityCandidate(team, 'id', idShape));
    }
    if (i > 0) {
      teamCandidates.add(_identityCandidate(map, 'teamId', idShape));
    }
  }
  final ({bool ok, String? value}) team =
      _resolveIdentityCandidates(teamCandidates);
  if (!team.ok) return null;
  if (user.value != null) return 'vercel:user:${user.value}';
  if (team.value != null) return 'vercel:team:${team.value}';
  return null;
}

/// Sentry organizations 首个组织 (列表形状门: 非列表/空列表/
/// 首项非对象一律 null, 不往后捞后面的组织凑身份)。
Map<dynamic, dynamic>? _sentryFirstOrg(Object? data) {
  if (data is List && data.isNotEmpty && data.first is Map) {
    return data.first as Map<dynamic, dynamic>;
  }
  return null;
}

/// Sentry organizations 响应 (列表) -> 第一个组织名 (或 slug,
/// 只作展示)。
String? sentryAccountLabel(Object? data) {
  final Map<dynamic, dynamic>? first = _sentryFirstOrg(data);
  if (first != null) {
    for (final String field in <String>['name', 'slug']) {
      final Object? value = first[field];
      if (value is String && value.trim().isNotEmpty) return value.trim();
    }
    return trf('{0} 个组织', <Object?>[(data as List).length]);
  }
  return null;
}

/// Sentry 组织数字 id 规范化: 正整数或纯数字字符串, 前导零
/// 折叠, num/字符串统一上限 2^53-1。坏形状 null。
String? _sentryOrgNumericId(Object? id) {
  const int cap = 9007199254740991; // 2^53-1
  if (id is int) {
    return id > 0 && id <= cap ? id.toString() : null;
  }
  if (id is String && RegExp(r'^[0-9]+$').hasMatch(id)) {
    final BigInt? parsed = BigInt.tryParse(id);
    if (parsed != null &&
        parsed > BigInt.zero &&
        parsed <= BigInt.from(cap)) {
      return parsed.toString();
    }
  }
  return null;
}

/// Sentry 稳定 id: 每组织单一规范身份 — 数字 id 在场且合法
/// 时用数字 id (改名不换身份), slug 只在 id 缺失时用 (小写
/// 折叠)。共享规则: slug/id 任一在场但形状坏整体拒绝, 不
/// 切换表示法凑身份 (同一组织绝不产生两个稳定 id)。非列表/
/// 空列表拒绝, 组织名只是展示绝不当身份。
String? sentryStableId(Object? data) {
  final Map<dynamic, dynamic>? first = _sentryFirstOrg(data);
  if (first == null) return null;
  final ({bool present, String? value}) slug = _identityCandidate(
    first,
    'slug',
    RegExp(r'^[a-z0-9][a-z0-9_-]*$'),
    lowerCase: true,
  );
  if (slug.present && slug.value == null) return null;
  final bool idPresent = _hasIdentityField(first, 'id');
  final String? numericId =
      idPresent ? _sentryOrgNumericId(first['id']) : null;
  if (idPresent && numericId == null) return null;
  if (numericId != null) return 'sentry:org-id:$numericId';
  if (slug.value != null) return 'sentry:org:${slug.value}';
  return null;
}

/// GCP projects 首个项目 (形状门: 响应非对象、projects 非
/// 列表/空列表、首项非对象一律 null, 不往后捞项目凑身份)。
Map<dynamic, dynamic>? _gcpFirstProject(Object? data) {
  if (data is Map && data['projects'] is List) {
    final List<dynamic> projects = data['projects'] as List<dynamic>;
    if (projects.isNotEmpty && projects.first is Map) {
      return projects.first as Map<dynamic, dynamic>;
    }
  }
  return null;
}

/// Google Cloud projects 响应 -> 第一个项目名 (或项目数,
/// 只作展示; 无可见项目只作展示文案, 不是身份)。
String? gcpAccountLabel(Object? data) {
  if (data is Map && data['projects'] is List) {
    final List<dynamic> projects = data['projects'] as List<dynamic>;
    if (projects.isEmpty) return tr('无可见项目');
    final Map<dynamic, dynamic>? first = _gcpFirstProject(data);
    if (first != null) {
      for (final String field in <String>['name', 'projectId']) {
        final Object? value = first[field];
        if (value is String && value.trim().isNotEmpty) return value.trim();
      }
    }
    return trf('{0} 个项目', <Object?>[projects.length]);
  }
  return null;
}

/// GCP 稳定 id: 服务器返回的首个可见 projectId (小写折叠)。
/// projects 形状不对或无可见项目返回 null 拒绝落盘: 两个不同
/// 令牌绝不塌缩成同一条「无可见项目」条目, 也不拿凭据包里
/// 自带的项目字符串回声当身份 (凭据只有令牌, 无项目字段)。
String? gcpStableId(Object? data) {
  final Map<dynamic, dynamic>? first = _gcpFirstProject(data);
  if (first == null) return null;
  final String? projectId = _stableToken(
    first['projectId'],
    RegExp(r'^[a-z0-9][a-z0-9_-]*$'),
    lowerCase: true,
  );
  return projectId == null ? null : 'gcp:project:$projectId';
}

/// Azure subscription 响应 -> 订阅名 (只作展示)。
String? azureAccountLabel(Object? data) {
  if (data is Map) {
    final Object? name = data['displayName'];
    if (name is String && name.trim().isNotEmpty) return name.trim();
    final Object? id = data['subscriptionId'];
    if (id is String && id.trim().isNotEmpty) return id.trim();
  }
  return null;
}

/// Azure 稳定 id: 只认订阅响应里服务器确认的 tenantId +
/// subscriptionId (小写折叠), 绝不拿凭据包 tenant_id 回声当
/// 身份。subscriptionId 与资源 id (/subscriptions/<id>) 是
/// 同类订阅身份的两个服务器来源, 一起走共享解析器: 任一
/// 在场但形状坏、或两处不一致都整体拒绝, 回退到资源 id
/// 只许发生在 subscriptionId 缺失时 (F9)。服务器订阅与
/// 凭据包请求的订阅不一致、或凭据包 tenant 是 GUID 且与
/// 服务器 tenantId 不一致时同样拒绝 (防代理/串话把别的
/// 账号存进来)。
String? azureStableId(
  Object? data, {
  String? bundleTenantId,
  String? bundleSubscriptionId,
}) {
  if (data is! Map) return null;
  final RegExp idShape = RegExp(r'^[a-z0-9][a-z0-9._-]*$');
  final String? tenantId = _stableToken(
    data['tenantId'],
    idShape,
    lowerCase: true,
  );
  if (tenantId == null ||
      tenantId.split('.').any((String segment) => segment.isEmpty)) {
    return null;
  }
  // 资源 id 候选: 在场 (键存在且非 null) 但不是官方形态
  // /subscriptions/<subscriptionId> 时 value=null, 由共享
  // 解析器整体拒绝, 不靠另一来源蒙混过关。
  String? fromResource;
  final Object? resourceId = data['id'];
  if (resourceId is String) {
    final List<String> segments = resourceId.split('/');
    if (segments.length == 3 &&
        segments[0].isEmpty &&
        segments[1].toLowerCase() == 'subscriptions') {
      fromResource = _stableToken(
        segments[2],
        idShape,
        lowerCase: true,
      );
    }
  }
  final ({bool ok, String? value}) resolved =
      _resolveIdentityCandidates(<({bool present, String? value})>[
    _identityCandidate(data, 'subscriptionId', idShape, lowerCase: true),
    (
      present: _hasIdentityField(data, 'id'),
      value: fromResource,
    ),
  ]);
  if (!resolved.ok || resolved.value == null) return null;
  final String subscriptionId = resolved.value!;
  if (bundleSubscriptionId != null &&
      bundleSubscriptionId.toLowerCase() != subscriptionId) {
    return null;
  }
  if (bundleTenantId != null &&
      RegExp(
        r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-'
        r'[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$',
      ).hasMatch(bundleTenantId) &&
      bundleTenantId.toLowerCase() != tenantId) {
    return null;
  }
  return 'azure:$tenantId|$subscriptionId';
}

/// AWS STS GetCallerIdentity 文档形状解析 (规范化层单管线):
/// 只认 GetCallerIdentityResponse/GetCallerIdentityResult
/// 包装 (xmlns 只许官方 STS 命名空间或缺失), Result 内只许
/// Arn/UserId/Account 各至多一个纯文本元素, 其后只许
/// ResponseMetadata/RequestId。裸 Account、注释/CDATA/HTML
/// 包裹、包装外或 Result 外的 Account、未知元素、实体转义、
/// 错误响应一律 null, 不在任意字符串里捞 Account 标签。
({String account, String? arn})? _awsCallerIdentity(Object? data) {
  if (data is! String) return null;
  if (data.contains('<!--') ||
      data.contains('<![CDATA[') ||
      data.contains('<!DOCTYPE') ||
      data.contains('<Error') ||
      data.contains('ErrorResponse')) {
    return null;
  }
  final RegExpMatch? wrapper = RegExp(
    r'^\s*(?:<\?xml[^>]*\?>\s*)?'
    r'<GetCallerIdentityResponse'
    r'(?:\s+xmlns="https://sts\.amazonaws\.com/doc/2011-06-15/")?>'
    r'\s*<GetCallerIdentityResult>(.*?)</GetCallerIdentityResult>'
    r'\s*(?:<ResponseMetadata>\s*'
    r'(?:<RequestId>[^<&]*</RequestId>\s*)?'
    r'</ResponseMetadata>\s*)?'
    r'</GetCallerIdentityResponse>\s*$',
    dotAll: true,
  ).firstMatch(data);
  if (wrapper == null) return null;
  String rest = wrapper.group(1)!;
  final Map<String, String> fields = <String, String>{};
  for (final String tag in <String>['Arn', 'UserId', 'Account']) {
    final List<RegExpMatch> matches =
        RegExp('<$tag>([^<&]*)</$tag>').allMatches(rest).toList();
    if (matches.length > 1) return null;
    if (matches.length == 1) {
      fields[tag] = matches.single.group(1)!.trim();
      rest = rest.replaceFirst(matches.single.group(0)!, '');
    }
  }
  // Result 内除已认元素外只许空白, 未知/嵌套元素拒绝。
  if (rest.trim().isNotEmpty) return null;
  final String? account = fields['Account'];
  if (account == null || !RegExp(r'^[0-9]{1,12}$').hasMatch(account)) {
    return null;
  }
  final String? arn = fields['Arn'];
  if (arn != null) {
    final RegExpMatch? arnAccount = RegExp(
      r'^arn:[^:\s]+:[^:\s]*:[^:\s]*:([0-9]{1,12}):\S+$',
    ).firstMatch(arn);
    if (arnAccount == null || arnAccount.group(1) != account) return null;
  }
  return (account: account, arn: arn);
}

/// AWS STS GetCallerIdentity XML 响应 -> ARN (或账号, 只作
/// 展示; 与稳定 id 共用同一文档形状解析, 包装外不捞)。
String? awsAccountLabel(Object? data) {
  final ({String account, String? arn})? identity =
      _awsCallerIdentity(data);
  if (identity == null) return null;
  return identity.arn ?? identity.account;
}

/// AWS 稳定 id: 文档包装内唯一的 Account (纯数字, 至多 12
/// 位, 前导零保留), Arn 账号段交叉核对。不拿 Arn 单独凑
/// 身份, 也不拿凭据包 access_key_id 当身份。
String? awsStableId(Object? data) {
  final ({String account, String? arn})? identity =
      _awsCallerIdentity(data);
  return identity == null ? null : 'aws:account:${identity.account}';
}

/// 解析多字段凭据 JSON (Salesforce / AWS / Azure): 必须是 JSON
/// 对象, [required] 字段齐全且为非空字符串, 字段值不许带空白/
/// 控制/零宽字符。非对象/嵌套/非字符串字段一律拒绝, 报错不带
/// 凭据原文。
Map<String, String> parseCredentialBundle(
  ThirdPartyConnectorDef def,
  String key,
  List<String> required,
) {
  Object? decoded;
  try {
    decoded = jsonDecode(key);
  } catch (_) {
    throw ThirdPartyConnectException(
      trf('{0} 凭据不是有效的 JSON, 请按说明粘贴一行 JSON', <Object?>[def.name]),
    );
  }
  if (decoded is! Map) {
    throw ThirdPartyConnectException(
      trf('{0} 凭据不是有效的 JSON, 请按说明粘贴一行 JSON', <Object?>[def.name]),
    );
  }
  final Map<String, String> out = <String, String>{};
  for (final MapEntry<dynamic, dynamic> entry in decoded.entries) {
    if (entry.key is String && entry.value is String) {
      out[entry.key as String] = (entry.value as String).trim();
    }
  }
  for (final String field in required) {
    if ((out[field] ?? '').isEmpty) {
      throw ThirdPartyConnectException(
        trf('{0} 凭据缺少 {1} 字段, 请按说明补齐', <Object?>[def.name, field]),
      );
    }
  }
  for (final MapEntry<String, String> entry in out.entries) {
    const Set<String> credentialFields = <String>{
      'instance_url',
      'access_token',
      'access_key_id',
      'secret_access_key',
      'session_token',
      'region',
      'tenant_id',
      'client_id',
      'client_secret',
      'subscription_id',
    };
    if ((required.contains(entry.key) ||
            credentialFields.contains(entry.key)) &&
        hasBadCredentialChars(entry.value)) {
      throw ThirdPartyConnectException(
        trf('{0} 凭据不是有效的 JSON, 请按说明粘贴一行 JSON', <Object?>[def.name]),
      );
    }
  }
  return out;
}

/// Salesforce instance_url 校验: 只许 https 的 salesforce.com /
/// force.com 官方域名, 防把令牌发去任意地址; userinfo 与非 443
/// 端口明确拒绝, 不靠规范化悄悄吞掉。
String salesforceInstanceBase(ThirdPartyConnectorDef def, String raw) {
  final Uri? uri = Uri.tryParse(raw.trim());
  final String host = uri?.host.toLowerCase() ?? '';
  final bool official = host == 'salesforce.com' ||
      host.endsWith('.salesforce.com') ||
      host == 'force.com' ||
      host.endsWith('.force.com');
  if (uri == null ||
      uri.scheme != 'https' ||
      !official ||
      uri.userInfo.isNotEmpty ||
      (uri.hasPort && uri.port != 443)) {
    throw ThirdPartyConnectException(
      tr('Salesforce instance_url 必须是 https 的 salesforce.com 或 force.com 官方地址'),
    );
  }
  return 'https://$host';
}

/// AWS STS 区域端点主机名, 按分区选后缀: 中国区 (cn-*) 是
/// amazonaws.com.cn, 其余 amazonaws.com; us-east-1 用全球端点。
String awsStsHost(String region) {
  if (region.startsWith('cn-')) return 'sts.$region.amazonaws.com.cn';
  if (region == 'us-east-1') return 'sts.amazonaws.com';
  return 'sts.$region.amazonaws.com';
}

/// Azure 令牌端点 URL: tenant 只许字母/数字/连字符/点, 且不许
/// 空点段 (`.`、`..`、`a..b` 等会被 Uri 规范化改路径), 入 URL
/// 前再 encodeComponent 一次。
String azureTokenUrl(String tenant) {
  if (!RegExp(r'^[A-Za-z0-9.-]+$').hasMatch(tenant) ||
      tenant.split('.').any((String segment) => segment.isEmpty)) {
    throw ThirdPartyConnectException(tr('Azure tenant_id 格式不对'));
  }
  return 'https://login.microsoftonline.com/'
      '${Uri.encodeComponent(tenant)}/oauth2/v2.0/token';
}

String _awsAmzDate(DateTime utc) {
  String two(int n) => n.toString().padLeft(2, '0');
  return '${utc.year}${two(utc.month)}${two(utc.day)}T'
      '${two(utc.hour)}${two(utc.minute)}${two(utc.second)}Z';
}

List<int> _hmacSha256(List<int> key, String data) =>
    Hmac(sha256, key).convert(utf8.encode(data)).bytes;

/// AWS SigV4 Authorization 头 (STS GetCallerIdentity 专用形态):
/// 纯函数, [nowUtc] 注入便于测试对官方签名向量。
String awsSigV4Authorization({
  required String accessKeyId,
  required String secretAccessKey,
  String? sessionToken,
  required String region,
  required String host,
  required String body,
  required DateTime nowUtc,
}) {
  final String amzDate = _awsAmzDate(nowUtc);
  final String dateStamp = amzDate.substring(0, 8);
  final Map<String, String> headers = <String, String>{
    'content-type': 'application/x-www-form-urlencoded',
    'host': host,
    'x-amz-date': amzDate,
    if (sessionToken != null && sessionToken.isNotEmpty)
      'x-amz-security-token': sessionToken,
  };
  final List<String> names = headers.keys.toList()..sort();
  final String canonicalHeaders =
      names.map((String n) => '$n:${headers[n]}\n').join();
  final String signedHeaders = names.join(';');
  final String payloadHash = sha256.convert(utf8.encode(body)).toString();
  final String canonicalRequest =
      'POST\n/\n\n$canonicalHeaders\n$signedHeaders\n$payloadHash';
  final String scope = '$dateStamp/$region/sts/aws4_request';
  final String stringToSign = 'AWS4-HMAC-SHA256\n$amzDate\n$scope\n'
      '${sha256.convert(utf8.encode(canonicalRequest))}';
  List<int> signingKey =
      _hmacSha256(utf8.encode('AWS4$secretAccessKey'), dateStamp);
  signingKey = _hmacSha256(signingKey, region);
  signingKey = _hmacSha256(signingKey, 'sts');
  signingKey = _hmacSha256(signingKey, 'aws4_request');
  final String signature =
      Hmac(sha256, signingKey).convert(utf8.encode(stringToSign)).toString();
  return 'AWS4-HMAC-SHA256 Credential=$accessKeyId/$scope, '
      'SignedHeaders=$signedHeaders, Signature=$signature';
}

/// Runway organization 响应 -> 剩余额度展示; 形状不对返回 null。
/// 额度可变, 只作展示, 绝不作账号身份 (Runway 因此 comingSoon)。
String? runwayAccountLabel(Object? data) {
  if (data is Map) {
    final Object? balance = data['creditBalance'];
    if (balance is num) {
      return trf('剩余额度 {0} credits', <Object?>[balance]);
    }
  }
  return null;
}

/// ElevenLabs user 响应 -> 套餐展示标识。响应里可能带密钥字段,
/// 只挑套餐名, 绝不把密钥字段当标识展示。
String? elevenLabsAccountLabel(Object? data) {
  if (data is Map) {
    final Object? subscription = data['subscription'];
    if (subscription is Map) {
      final Object? tier = subscription['tier'];
      if (tier is String && tier.trim().isNotEmpty) {
        return trf('套餐 {0}', <Object?>[tier.trim()]);
      }
    }
  }
  return null;
}

/// ElevenLabs 稳定 id: 官方 user_id。套餐只是展示值, 两个同
/// 套餐账号靠 user_id 区分; 缺失/形状不对返回 null (拒绝保存)。
String? elevenLabsStableId(Object? data) {
  if (data is! Map) return null;
  final String? userId = _stableStringId(data['user_id']);
  return userId == null ? null : 'elevenlabs:user:$userId';
}

/// Replicate account 响应 -> 用户名 (或显示名, 只作展示)。
String? replicateAccountLabel(Object? data) {
  if (data is Map) {
    for (final String field in <String>['username', 'name']) {
      final Object? value = data[field];
      if (value is String && value.trim().isNotEmpty) return value.trim();
    }
  }
  return null;
}

/// Replicate 稳定 id: 只认 username。name 是可重名的显示名,
/// 缺 username 时返回 null 拒绝保存, 绝不拿 name 当身份
/// (同显示名的异账号会互相覆盖丢密钥)。
String? replicateStableId(Object? data) =>
    data is Map ? _stableStringId(data['username']) : null;

/// Hugging Face whoami-v2 响应 -> 用户名 (或全名/邮箱, 只作展示)。
String? huggingFaceAccountLabel(Object? data) {
  if (data is Map) {
    for (final String field in <String>['name', 'fullname', 'email']) {
      final Object? value = data[field];
      if (value is String && value.trim().isNotEmpty) return value.trim();
    }
  }
  return null;
}

/// Hugging Face 稳定 id: 只认 name (用户名)。fullname/email
/// 只作展示, 缺 name 时返回 null 拒绝保存, 绝不回退展示值。
String? huggingFaceStableId(Object? data) =>
    data is Map ? _stableStringId(data['name']) : null;

/// Kling 凭据拆分: 官方 AccessKey:SecretKey 一对, 中间一个冒号。
/// 格式不对返回 null (调用方给格式提示, 不带凭据原文)。
({String accessKey, String secretKey})? parseKlingCredential(String raw) {
  final int sep = raw.indexOf(':');
  if (sep <= 0 || sep >= raw.length - 1) return null;
  final String accessKey = raw.substring(0, sep).trim();
  final String secretKey = raw.substring(sep + 1).trim();
  if (accessKey.isEmpty || secretKey.isEmpty) return null;
  if (hasBadCredentialChars(accessKey) ||
      hasBadCredentialChars(secretKey)) {
    return null;
  }
  return (accessKey: accessKey, secretKey: secretKey);
}

/// Kling 稳定 id: AccessKey 的 SHA-256 哈希 (不存 AccessKey
/// 原文, 更不掺 SecretKey)。同 AccessKey 重连只更新自己,
/// 换 AccessKey 视为新账号。格式不对返回 null。
String? klingStableId(String rawCredential) {
  final ({String accessKey, String secretKey})? credential =
      parseKlingCredential(rawCredential);
  if (credential == null) return null;
  final String digest =
      sha256.convert(utf8.encode(credential.accessKey)).toString();
  return 'kling:ak:sha256:$digest';
}

/// Kling 官方 JWT: HS256, iss=AccessKey, exp=now+1800, nbf=now-5。
/// 只在本机生成, SecretKey 不进请求、不进日志。
String klingJwtToken(
  String accessKey,
  String secretKey, {
  required int nowSeconds,
}) {
  String segment(Object value) =>
      base64Url.encode(utf8.encode(jsonEncode(value))).replaceAll('=', '');
  final String signingInput =
      '${segment(<String, String>{'alg': 'HS256', 'typ': 'JWT'})}.'
      '${segment(<String, Object>{
        'iss': accessKey,
        'exp': nowSeconds + 1800,
        'nbf': nowSeconds - 5,
      })}';
  final List<int> signature = Hmac(
    sha256,
    utf8.encode(secretKey),
  ).convert(utf8.encode(signingInput)).bytes;
  return '$signingInput.${base64Url.encode(signature).replaceAll('=', '')}';
}

/// Jira 整串凭据「站点|邮箱|API 令牌」拆解。站点只认
/// *.atlassian.net (防把令牌发去任意主机), 格式不对返回 null。
({String site, String email, String token})? jiraCredentialParts(
  String key,
) {
  final List<String> parts = key.split('|');
  if (parts.length != 3) return null;
  String site = parts[0].trim().toLowerCase();
  site = site.replaceFirst(RegExp(r'^https?://'), '');
  site = site.replaceFirst(RegExp(r'/$'), '');
  final String email = parts[1].trim();
  final String token = parts[2].trim();
  // 站点标签须 DNS 合法: 1-63 字符, 不以连字符结尾。
  if (!RegExp(r'^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.atlassian\.net$')
      .hasMatch(site)) {
    return null;
  }
  if (token.isEmpty || hasBadCredentialChars(token)) return null;
  if (hasBadCredentialChars(email)) return null;
  final RegExp emailShape = RegExp(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r'[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?'
    r'(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$',
  );
  if (!emailShape.hasMatch(email)) return null;
  if (email.split('@').last.split('.').last.length < 2) return null;
  return (site: site, email: email, token: token);
}

/// Trello 整串凭据「API Key|Token」拆解, 格式不对返回 null。
({String apiKey, String token})? trelloCredentialParts(String key) {
  final List<String> parts = key.split('|');
  if (parts.length != 2) return null;
  final String apiKey = parts[0].trim();
  final String token = parts[1].trim();
  if (apiKey.isEmpty || token.isEmpty) return null;
  if (hasBadCredentialChars(apiKey) || hasBadCredentialChars(token)) {
    return null;
  }
  return (apiKey: apiKey, token: token);
}

/// 默认校验: 直连对方官方接口, 密钥只进 Authorization 头,
/// 不进 URL、不进日志。唯一例外是 Telegram 官方 Bot API:
/// 官方形式就是把 Bot Token 放在 URL 路径里
/// (https://api.telegram.org/bot<token>/getMe), 没有头形式;
/// 报错与日志仍绝不带令牌。报错文案不带密钥与响应原文。
ThirdPartyVerifiedIdentity _labelIdentity(String? label) =>
    ThirdPartyVerifiedIdentity(label: cleanThirdPartyLabel(label));

/// 第 2 批 8 家 + 第 3 批 7 家 + 第 5 批 4 家: 稳定 id 解析不到
/// 就拒绝落盘, HTTP 200 也不例外
/// (强制门户/代理回 200 坏形状时未验证令牌不得存成已连接)。
ThirdPartyVerifiedIdentity _requireStableIdentity(
  ThirdPartyConnectorDef def,
  String? label,
  String? stableId,
) {
  final String? cleanStableId = cleanThirdPartyStableId(stableId);
  if (cleanStableId == null) {
    throw ThirdPartyConnectException(
      trf('{0} 拒绝了这个密钥, 请确认密钥没填错、没过期', <Object?>[def.name]),
    );
  }
  return ThirdPartyVerifiedIdentity(
    label: cleanThirdPartyLabel(label) ?? cleanStableId,
    stableId: cleanStableId,
  );
}

Future<ThirdPartyVerifiedIdentity> verifyThirdPartyKey(
  ThirdPartyConnectorDef def,
  String key, {
  Dio? dio,
}) async {
  final Dio client =
      dio ??
      Dio(
        BaseOptions(
          connectTimeout: AppConfig.connectTimeout,
          receiveTimeout: AppConfig.receiveTimeout,
          // 状态码自己判, 避免 Dio 异常里带响应体往上冒。
          validateStatus: (int? status) => status != null,
        ),
      );
  try {
    switch (def.id) {
      case 'github':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.github.com/user',
          options: Options(
            headers: <String, String>{
              'Authorization': 'Bearer $key',
              'Accept': 'application/vnd.github+json',
            },
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _labelIdentity(githubAccountLabel(resp.data));
      case 'gmail':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://gmail.googleapis.com/gmail/v1/users/me/profile',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        if (resp.statusCode == 401 || resp.statusCode == 403) {
          throw ThirdPartyConnectException(
            tr('Google 拒绝了这个令牌, 访问令牌可能已过期, 请重新获取后粘贴'),
          );
        }
        _throwForStatus(def, resp.statusCode);
        return _labelIdentity(gmailAccountLabel(resp.data));
      case 'notion':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.notion.com/v1/users/me',
          options: Options(
            headers: <String, String>{
              'Authorization': 'Bearer $key',
              'Notion-Version': '2022-06-28',
            },
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _labelIdentity(notionAccountLabel(resp.data));
      case 'slack':
        final Response<dynamic> resp = await client.post<dynamic>(
          'https://slack.com/api/auth.test',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        // Slack 令牌无效也回 HTTP 200 + ok:false, 必须自己判。
        if (resp.data is! Map || (resp.data as Map)['ok'] != true) {
          throw ThirdPartyConnectException(tr('Slack 拒绝了这个令牌, 请确认令牌没填错、没过期'));
        }
        final String? slackLabel =
            cleanThirdPartyLabel(slackAccountLabel(resp.data));
        final String? slackStable = slackStableId(resp.data);
        // ok:true 但认不出任何身份 (label 与 stable 皆空,
        // 含零宽-only 字段净化后为空): 不落盘, 防重连
        // 追加无身份重复条目 (wuse #317 m3)。任一在场
        // 即放行, 官方响应必带 ids, 合法路径零误拦。
        if (slackLabel == null && slackStable == null) {
          throw ThirdPartyConnectException(
            tr('Slack 校验失败: 没确认到账号身份, 请确认令牌没填错后重试'),
          );
        }
        return ThirdPartyVerifiedIdentity(
          label: slackLabel,
          stableId: slackStable,
        );
      case 'google-workspace':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://www.googleapis.com/oauth2/v3/userinfo',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        if (resp.statusCode == 401 || resp.statusCode == 403) {
          throw ThirdPartyConnectException(
            tr('Google 拒绝了这个令牌, 访问令牌可能已过期, 请重新获取后粘贴'),
          );
        }
        _throwForStatus(def, resp.statusCode);
        return _labelIdentity(googleAccountLabel(resp.data));
      case 'discord':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://discord.com/api/v10/users/@me',
          options: Options(
            headers: <String, String>{
              'Authorization': discordAuthorization(key),
              // Discord 官方要求带 User-Agent, 否则可能被拦。
              'User-Agent':
                  'DiscordBot (https://github.com/zixwei/Hubay, 1.0)',
            },
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireIdentity(
          def,
          discordAccountLabel(resp.data),
          discordStableId(resp.data),
        );
      case 'postgresql':
        try {
          return _labelIdentity(await probePostgres(key));
        } on DataPayProbeException catch (e) {
          throw dataPayProbeFailure(def, e.error);
        }
      case 'mongodb':
        try {
          return _labelIdentity(await probeMongo(key));
        } on DataPayProbeException catch (e) {
          throw dataPayProbeFailure(def, e.error);
        }
      case 'supabase':
        if (!key.startsWith('sbp_')) {
          throw ThirdPartyConnectException(
            tr('这是项目 anon/service_role 密钥, 不是 Personal Access Token (sbp_ 开头)'),
          );
        }
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.supabase.com/v1/projects',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _labelIdentity(supabaseAccountLabel(resp.data));
      case 'firebase':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://firebase.googleapis.com/v1beta1/projects',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        if (resp.statusCode == 401 || resp.statusCode == 403) {
          throw ThirdPartyConnectException(
            tr('Google 拒绝了这个令牌, 访问令牌可能已过期, 请重新获取后粘贴'),
          );
        }
        _throwForStatus(def, resp.statusCode);
        return _labelIdentity(firebaseAccountLabel(resp.data));
      case 'stripe':
        if (key.startsWith('pk_')) {
          throw ThirdPartyConnectException(
            tr('这是 pk_ 公开密钥, 校验不了账号; 请用 rk_ 受限密钥'),
          );
        }
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.stripe.com/v1/account',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _labelIdentity(stripeAccountLabel(resp.data));
      case 'shopify':
        final ({String domain, String token})? credential =
            parseShopifyCredential(key);
        if (credential == null) {
          throw ThirdPartyConnectException(
            tr('格式不对: 请按「店铺域名|令牌」粘贴, 域名须是 *.myshopify.com'),
          );
        }
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://${credential.domain}/admin/api/2024-10/shop.json',
          options: Options(
            headers: <String, String>{
              'X-Shopify-Access-Token': credential.token,
            },
          ),
        );
        if (resp.statusCode == 404) {
          throw ThirdPartyConnectException(tr('找不到这个店铺, 请确认店铺域名没填错'));
        }
        _throwForStatus(def, resp.statusCode);
        return _labelIdentity(shopifyAccountLabel(resp.data, credential.domain));
      case 'paypal':
        final ({String environment, String clientId, String secret})?
        credential = parsePayPalCredential(key);
        if (credential == null) {
          throw ThirdPartyConnectException(
            tr('格式不对: 请按「live|Client ID|Secret」粘贴, 环境写 live 或 sandbox'),
          );
        }
        final String host = credential.environment == 'live'
            ? 'api-m.paypal.com'
            : 'api-m.sandbox.paypal.com';
        final String basic = base64Encode(
          utf8.encode('${credential.clientId}:${credential.secret}'),
        );
        final Response<dynamic> resp = await client.post<dynamic>(
          'https://$host/v1/oauth2/token',
          data: <String, String>{'grant_type': 'client_credentials'},
          options: Options(
            contentType: Headers.formUrlEncodedContentType,
            headers: <String, String>{'Authorization': 'Basic $basic'},
          ),
        );
        if (resp.statusCode == 401 || resp.statusCode == 403) {
          throw ThirdPartyConnectException(
            tr('PayPal 拒绝了这组凭据, 请确认 Client ID、Secret 与环境 (live/sandbox) 对得上'),
          );
        }
        _throwForStatus(def, resp.statusCode);
        if (resp.data is! Map ||
            (resp.data as Map)['access_token'] is! String) {
          throw ThirdPartyConnectException(tr('PayPal 校验失败, 请稍后重试'));
        }
        return _labelIdentity(paypalAccountLabel(resp.data, credential.environment));

      case 'youtube':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://www.googleapis.com/youtube/v3/channels',
          queryParameters: <String, String>{
            'part': 'snippet',
            'mine': 'true',
          },
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        if (resp.statusCode == 401 || resp.statusCode == 403) {
          throw ThirdPartyConnectException(
            tr('Google 拒绝了这个令牌, 访问令牌可能已过期, 请重新获取后粘贴'),
          );
        }
        _throwForStatus(def, resp.statusCode);
        return youtubeVerifiedAccount(resp.data);
      case 'dropbox':
        final Response<dynamic> resp = await client.post<dynamic>(
          'https://api.dropboxapi.com/2/users/get_current_account',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          dropboxAccountLabel(resp.data),
          dropboxStableId(resp.data),
        );
      case 'airtable':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.airtable.com/v0/meta/whoami',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          airtableAccountLabel(resp.data),
          airtableStableId(resp.data),
        );
      case 'jira':
        final ({String site, String email, String token})? parts =
            jiraCredentialParts(key);
        if (parts == null) {
          throw ThirdPartyConnectException(
            tr('Jira 格式不对: 请按 站点|邮箱|API 令牌 粘贴, 如 your-site.atlassian.net|you@example.com|令牌'),
          );
        }
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://${parts.site}/rest/api/3/myself',
          options: Options(
            headers: <String, String>{
              'Authorization':
                  'Basic ${base64Encode(utf8.encode('${parts.email}:${parts.token}'))}',
              'Accept': 'application/json',
            },
          ),
        );
        _throwForStatus(def, resp.statusCode);
        final String? label = jiraAccountLabel(resp.data);
        // 无身份不得用手填站点兜底落盘。
        return _requireStableIdentity(
          def,
          label == null ? null : '$label · ${parts.site}',
          jiraStableId(resp.data, parts.site),
        );
      case 'telegram':
        // 官方 Bot API 形式: token 在 URL 路径里 (见函数头注释)。
        // 先验格式, 避免把任意字符串拼进路径。
        _requireCleanToken(
          key,
          tr('Telegram Bot Token 格式不对, 请粘贴 @BotFather 给的完整令牌'),
        );
        if (!RegExp(r'^\d+:[A-Za-z0-9_-]+$').hasMatch(key)) {
          throw ThirdPartyConnectException(
            tr('Telegram Bot Token 格式不对, 请粘贴 @BotFather 给的完整令牌'),
          );
        }
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.telegram.org/bot$key/getMe',
        );
        if (resp.statusCode == 401 || resp.statusCode == 404) {
          throw ThirdPartyConnectException(
            tr('Telegram 拒绝了这个令牌, 请确认令牌没填错、没被 @BotFather 重置'),
          );
        }
        _throwForStatus(def, resp.statusCode);
        if (resp.data is! Map || (resp.data as Map)['ok'] != true) {
          throw ThirdPartyConnectException(
            tr('Telegram 拒绝了这个令牌, 请确认令牌没填错、没被 @BotFather 重置'),
          );
        }
        return _requireIdentity(
          def,
          telegramAccountLabel(resp.data),
          telegramStableId(resp.data),
        );
      case 'whatsapp':
        final ({String phoneNumberId, String accessToken})? credential =
            parseWhatsAppCredential(key);
        if (credential == null) {
          throw ThirdPartyConnectException(
            tr('WhatsApp 请按 phone_number_id:access_token 格式粘贴 (Meta 官方 Cloud API)'),
          );
        }
        // Meta Graph API 版本钉 v26.0 (2026 年官方示例版);
        // Graph 版本约两年退役, 到期前升版。
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://graph.facebook.com/v26.0/${credential.phoneNumberId}',
          queryParameters: <String, String>{
            'fields': 'id,display_phone_number,verified_name',
          },
          options: Options(
            headers: <String, String>{
              'Authorization': 'Bearer ${credential.accessToken}',
            },
          ),
        );
        if (resp.statusCode == 400) {
          // Graph code 190 = 令牌无效/过期, 指向令牌本身 (M5)。
          final Object? err =
              resp.data is Map ? (resp.data as Map)['error'] : null;
          final Object? errCode = err is Map ? err['code'] : null;
          // code 190 认 int/double/字符串形态 (含带空白),
          // 规范化层一处归一, 不枚举 (wuse #317 m6)。
          final bool tokenInvalid = (errCode is num && errCode == 190) ||
              (errCode is String && num.tryParse(errCode.trim()) == 190);
          if (tokenInvalid) {
            throw ThirdPartyConnectException(
              tr('WhatsApp 令牌无效或已过期, 请重新获取访问令牌后粘贴'),
            );
          }
          throw ThirdPartyConnectException(
            tr('WhatsApp 校验失败, 请确认 Phone Number ID 是这个令牌能访问的号码, 且令牌带 whatsapp_business_messaging / whatsapp_business_management 权限'),
          );
        }
        _throwForStatus(def, resp.statusCode);
        return _requireIdentity(
          def,
          whatsappAccountLabel(
            resp.data,
            expectedPhoneNumberId: credential.phoneNumberId,
          ),
          whatsappStableId(
            resp.data,
            expectedPhoneNumberId: credential.phoneNumberId,
          ),
        );
      case 'zoom':
        final String token = normalizeBearerToken(key);
        _requireCleanToken(token, tr('Zoom 访问令牌格式不对, 请重新粘贴完整令牌'));
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.zoom.us/v2/users/me',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $token'},
          ),
        );
        if (resp.statusCode == 401) {
          throw ThirdPartyConnectException(
            tr('Zoom 拒绝了这个令牌, 访问令牌约 1 小时过期, 请重新获取后粘贴'),
          );
        }
        if (resp.statusCode == 403) {
          throw ThirdPartyConnectException(
            tr('Zoom 令牌缺少读用户权限, Server-to-Server 应用需 user:read:admin, 用户级 OAuth 需 user:read:user'),
          );
        }
        _throwForStatus(def, resp.statusCode);
        return _requireIdentity(
          def,
          zoomAccountLabel(resp.data),
          zoomStableId(resp.data),
        );
      case 'microsoft-365':
        return await _verifyMicrosoftGraph(client, def, key);
      case 'outlook':
        // 除 /me 外再探收件箱文件夹; 该探针最低权限
        // Mail.ReadBasic, 只证明到这一级, 不宣称能读正文 (B3)。
        // 只取文件夹 id/名, 不读邮件内容。
        return await _verifyMicrosoftGraph(
          client,
          def,
          key,
          probePath: '/me/mailFolders/inbox',
          scopeHint: 'Mail.ReadBasic',
        );
      case 'microsoft-teams':
        // 除 /me 外再探已加入团队, 证明令牌真带 Team.ReadBasic.All。
        return await _verifyMicrosoftGraph(
          client,
          def,
          key,
          probePath: '/me/joinedTeams',
          scopeHint: 'Team.ReadBasic.All',
        );
      case 'linear':
        // Linear 个人 API Key 官方要求 Authorization 头直接放密钥,
        // 不加 Bearer 前缀 (Bearer 是 OAuth 令牌的写法)。
        final Response<dynamic> resp = await client.post<dynamic>(
          'https://api.linear.app/graphql',
          data: <String, String>{
            'query': '{ viewer { id name email } }',
          },
          options: Options(
            headers: <String, String>{
              'Authorization': key,
              'Content-Type': 'application/json',
            },
          ),
        );
        _throwForStatus(def, resp.statusCode);
        // GraphQL 失败也可能回 HTTP 200 + errors, 必须自己判:
        // viewer.id 解析不到即拒绝。
        return _requireStableIdentity(
          def,
          linearAccountLabel(resp.data),
          linearStableId(resp.data),
        );
      case 'asana':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://app.asana.com/api/1.0/users/me',
          queryParameters: <String, String>{'opt_fields': 'gid,name,email'},
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          asanaAccountLabel(resp.data),
          asanaStableId(resp.data),
        );
      case 'trello':
        final ({String apiKey, String token})? parts =
            trelloCredentialParts(key);
        if (parts == null) {
          throw ThirdPartyConnectException(
            tr('Trello 格式不对: 请按 API Key|Token 粘贴'),
          );
        }
        // Trello 官方 REST API 只认 key/token 查询参数 (无请求头
        // 写法); 只发给 api.trello.com, 报错不透传请求细节。
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.trello.com/1/members/me',
          queryParameters: <String, String>{
            'key': parts.apiKey,
            'token': parts.token,
            'fields': 'id,username,fullName',
          },
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          trelloAccountLabel(resp.data),
          trelloStableId(resp.data),
        );
      case 'gitlab':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://gitlab.com/api/v4/user',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          gitlabAccountLabel(resp.data),
          gitlabStableId(resp.data),
        );
      case 'figma':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.figma.com/v1/me',
          options: Options(
            headers: <String, String>{'X-Figma-Token': key},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          figmaAccountLabel(resp.data),
          figmaStableId(resp.data),
        );
      case 'salesforce':
        final Map<String, String> bundle = parseCredentialBundle(
          def,
          key,
          <String>['instance_url', 'access_token'],
        );
        final String base =
            salesforceInstanceBase(def, bundle['instance_url']!);
        final Response<dynamic> resp = await client.get<dynamic>(
          '$base/services/oauth2/userinfo',
          options: Options(
            headers: <String, String>{
              'Authorization': 'Bearer ${bundle['access_token']}',
            },
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          salesforceAccountLabel(resp.data),
          salesforceStableId(resp.data),
        );
      case 'hubspot':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.hubapi.com/account-info/v3/details',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        if (resp.statusCode == 403) {
          throw ThirdPartyConnectException(
            tr('HubSpot 拒绝了这个令牌, 请确认 private app 勾上了 account-info 读取权限'),
          );
        }
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          hubspotAccountLabel(resp.data),
          hubspotStableId(resp.data),
        );
      case 'vercel':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.vercel.com/v2/user',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          vercelAccountLabel(resp.data),
          vercelStableId(resp.data),
        );
      case 'sentry':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://sentry.io/api/0/organizations/',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          sentryAccountLabel(resp.data),
          sentryStableId(resp.data),
        );
      case 'gcp':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://cloudresourcemanager.googleapis.com/v1/projects',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        if (resp.statusCode == 401 || resp.statusCode == 403) {
          throw ThirdPartyConnectException(
            tr('Google Cloud 拒绝了这个令牌, 访问令牌可能已过期, 请重新获取后粘贴'),
          );
        }
        _throwForStatus(def, resp.statusCode);
        // 无可见项目: 令牌可能有效, 但没有服务器确认的身份可
        // 区分账号, 拒绝保存, 绝不合成共享的「无可见项目」条目。
        final Object? gcpData = resp.data;
        if (gcpData is Map &&
            gcpData['projects'] is List &&
            (gcpData['projects'] as List).isEmpty) {
          throw ThirdPartyConnectException(
            tr('Google Cloud 令牌没有可见项目, 无法区分账号, 本次没有保存; 请换一个能看到项目的令牌'),
          );
        }
        return _requireStableIdentity(
          def,
          gcpAccountLabel(resp.data),
          gcpStableId(resp.data),
        );
      case 'aws':
        final Map<String, String> bundle = parseCredentialBundle(
          def,
          key,
          <String>['access_key_id', 'secret_access_key'],
        );
        final String region =
            (bundle['region'] ?? '').isEmpty ? 'us-east-1' : bundle['region']!;
        if (!RegExp(r'^[a-z]{2}(-gov)?-[a-z]+-\d$').hasMatch(region)) {
          throw ThirdPartyConnectException(
            tr('AWS region 格式不对, 如 us-east-1'),
          );
        }
        final String host = awsStsHost(region);
        const String body = 'Action=GetCallerIdentity&Version=2011-06-15';
        final DateTime nowUtc = DateTime.now().toUtc();
        final String? sessionToken = bundle['session_token'];
        final Response<dynamic> resp = await client.post<dynamic>(
          'https://$host/',
          data: body,
          options: Options(
            headers: <String, String>{
              'Content-Type': 'application/x-www-form-urlencoded',
              'X-Amz-Date': _awsAmzDate(nowUtc),
              if (sessionToken != null && sessionToken.isNotEmpty)
                'X-Amz-Security-Token': sessionToken,
              'Authorization': awsSigV4Authorization(
                accessKeyId: bundle['access_key_id']!,
                secretAccessKey: bundle['secret_access_key']!,
                sessionToken: sessionToken,
                region: region,
                host: host,
                body: body,
                nowUtc: nowUtc,
              ),
            },
            responseType: ResponseType.plain,
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          awsAccountLabel(resp.data),
          awsStableId(resp.data),
        );
      case 'azure':
        final Map<String, String> bundle = parseCredentialBundle(
          def,
          key,
          <String>[
            'tenant_id',
            'client_id',
            'client_secret',
            'subscription_id',
          ],
        );
        final String tenant = bundle['tenant_id']!;
        final Response<dynamic> tokenResp = await client.post<dynamic>(
          azureTokenUrl(tenant),
          data: <String, String>{
            'grant_type': 'client_credentials',
            'client_id': bundle['client_id']!,
            'client_secret': bundle['client_secret']!,
            'scope': 'https://management.azure.com/.default',
          },
          options: Options(
            contentType: Headers.formUrlEncodedContentType,
          ),
        );
        _throwForStatus(def, tokenResp.statusCode);
        final Object? tokenData = tokenResp.data;
        final Object? accessToken =
            tokenData is Map ? tokenData['access_token'] : null;
        if (accessToken is! String ||
            accessToken.isEmpty ||
            hasBadCredentialChars(accessToken)) {
          throw ThirdPartyConnectException(
            tr('Azure 没有返回访问令牌, 请确认服务主体配置'),
          );
        }
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://management.azure.com/subscriptions/'
          '${Uri.encodeComponent(bundle['subscription_id']!)}'
          '?api-version=2022-12-01',
          options: Options(
            headers: <String, String>{
              'Authorization': 'Bearer $accessToken',
            },
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          azureAccountLabel(resp.data),
          azureStableId(
            resp.data,
            bundleTenantId: bundle['tenant_id'],
            bundleSubscriptionId: bundle['subscription_id'],
          ),
        );
      case 'runway':
        // 官方 organization 响应无稳定账号 id, 剩余额度不能当
        // 身份, 开放连接前不校验不保存 (目录已降即将支持,
        // 这里兜底, 不发任何请求)。
        throw ThirdPartyConnectException(
          tr('Runway 官方接口没有稳定账号标识, 暂未开放连接'),
        );
      case 'elevenlabs':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.elevenlabs.io/v1/user',
          options: Options(
            headers: <String, String>{'xi-api-key': key},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          elevenLabsAccountLabel(resp.data),
          elevenLabsStableId(resp.data),
        );
      case 'kling':
        final ({String accessKey, String secretKey})? credential =
            parseKlingCredential(key);
        if (credential == null) {
          throw ThirdPartyConnectException(
            tr('Kling 要填 AccessKey:SecretKey, 中间一个英文冒号'),
          );
        }
        final String jwt = klingJwtToken(
          credential.accessKey,
          credential.secretKey,
          nowSeconds: DateTime.now().millisecondsSinceEpoch ~/ 1000,
        );
        // 官方任务列表查询探活 (只读, 不创建任务、不花额度)。
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.klingai.com/v1/videos/text2video',
          queryParameters: <String, Object>{'pageNum': 1, 'pageSize': 1},
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $jwt'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        // Kling 业务失败也回 HTTP 200 + code 非 0, 必须自己判。
        if (resp.data is! Map || (resp.data as Map)['code'] != 0) {
          throw ThirdPartyConnectException(
            tr('Kling 拒绝了这对密钥, 请确认 AccessKey 和 SecretKey 没填错'),
          );
        }
        // 无展示名, 身份认 AccessKey 哈希: 同凭据重连不新增。
        return _requireStableIdentity(
          def,
          tr('账号'),
          klingStableId(key),
        );
      case 'replicate':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://api.replicate.com/v1/account',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          replicateAccountLabel(resp.data),
          replicateStableId(resp.data),
        );
      case 'hugging-face':
        final Response<dynamic> resp = await client.get<dynamic>(
          'https://huggingface.co/api/whoami-v2',
          options: Options(
            headers: <String, String>{'Authorization': 'Bearer $key'},
          ),
        );
        _throwForStatus(def, resp.statusCode);
        return _requireStableIdentity(
          def,
          huggingFaceAccountLabel(resp.data),
          huggingFaceStableId(resp.data),
        );
      default:
        throw ThirdPartyConnectException(trf('{0} 即将支持, 还不能连接', <Object?>[def.name]));
    }
  } on ThirdPartyConnectException {
    rethrow;
  } on DioException {
    // 不透传 Dio 异常细节 (可能带请求头), 只给类别文案。
    throw ThirdPartyConnectException(trf('连不上 {0}, 请检查网络后重试', <Object?>[def.name]));
  }
}

void _throwForStatus(ThirdPartyConnectorDef def, int? statusCode) {
  if (statusCode == 200) return;
  if (statusCode == 401 || statusCode == 403) {
    throw ThirdPartyConnectException(trf('{0} 拒绝了这个密钥, 请确认密钥没填错、没过期', <Object?>[def.name]));
  }
  throw ThirdPartyConnectException(
    trf('{0} 校验失败 (HTTP {1}), 请稍后重试', <Object?>[def.name, statusCode ?? tr('未知')]),
  );
}

/// Microsoft Graph 校验: GET /me 拿账号标识; 带 [probePath] 时
/// 再探一个服务专属端点, 证明令牌带对应权限 ([scopeHint]),
/// 否则 Outlook/Teams 会被只有 User.Read 的令牌冒充连上。
Future<ThirdPartyVerifiedIdentity> _verifyMicrosoftGraph(
  Dio client,
  ThirdPartyConnectorDef def,
  String key, {
  String? probePath,
  String scopeHint = '',
}) async {
  final String token = normalizeBearerToken(key);
  _requireCleanToken(
    token,
    trf('{0} 访问令牌格式不对, 请重新粘贴完整令牌', <Object?>[def.name]),
  );
  final Options options = Options(
    headers: <String, String>{'Authorization': 'Bearer $token'},
  );
  final Response<dynamic> resp = await client.get<dynamic>(
    'https://graph.microsoft.com/v1.0/me',
    queryParameters: <String, String>{
      '\$select': 'id,displayName,mail,userPrincipalName',
    },
    options: options,
  );
  if (resp.statusCode == 401 || resp.statusCode == 403) {
    throw ThirdPartyConnectException(
      trf('{0} 拒绝了这个令牌, 访问令牌可能已过期, 请重新获取后粘贴', <Object?>[def.name]),
    );
  }
  _throwForStatus(def, resp.statusCode);
  // /me 身份门先过, 再探服务权限; 200 身份未确认不落盘 (B2)。
  final ThirdPartyVerifiedIdentity identity = _requireIdentity(
    def,
    microsoftAccountLabel(resp.data),
    microsoftStableId(resp.data),
  );
  if (probePath != null) {
    final Response<dynamic> probe = await client.get<dynamic>(
      'https://graph.microsoft.com/v1.0$probePath',
      queryParameters: <String, String>{'\$select': 'id,displayName'},
      options: options,
    );
    if (probe.statusCode == 401 || probe.statusCode == 403) {
      throw ThirdPartyConnectException(
        trf('{0} 令牌缺少 {1} 权限, 请换带这个权限的令牌后重试', <Object?>[
          def.name,
          scopeHint,
        ]),
      );
    }
    _throwForStatus(def, probe.statusCode);
    // 探针 200 也要验形状: Outlook 须 mailFolder id+displayName,
    // Teams 须 value 为列表 (空团队合法), error 形状一律拒绝。
    final Object? probeData = probe.data;
    bool probeOk = false;
    if (probeData is Map && !_hasErrorField(probeData)) {
      if (def.id == 'microsoft-teams') {
        final Object? value = probeData['value'];
        probeOk = value is List && value.every((Object? e) => e is Map);
      } else {
        probeOk = _stringId(probeData['id']) != null &&
            _cleanField(probeData['displayName']) != null;
      }
    }
    if (!probeOk) {
      throw ThirdPartyConnectException(
        trf('{0} 校验失败: 没确认到账号身份, 请确认令牌没填错后重试', <Object?>[def.name]),
      );
    }
  }
  return identity;
}

/// 自定义连接器: 用户自己加的服务 (名称/说明/服务地址/图标)。
/// 定义与密钥都只存本机安全存储; 图标为用户上传图片的 base64
/// (限大小), 没上传时页面用默认专属图标。
