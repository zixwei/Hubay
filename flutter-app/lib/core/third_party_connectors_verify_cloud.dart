part of 'third_party_connectors.dart';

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
