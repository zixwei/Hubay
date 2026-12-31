part of 'third_party_connectors.dart';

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
