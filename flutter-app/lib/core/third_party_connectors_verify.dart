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
