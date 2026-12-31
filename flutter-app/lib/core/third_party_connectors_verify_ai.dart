part of 'third_party_connectors.dart';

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
