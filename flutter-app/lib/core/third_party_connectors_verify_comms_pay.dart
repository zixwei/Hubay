part of 'third_party_connectors.dart';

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
