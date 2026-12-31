part of 'third_party_connectors.dart';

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
