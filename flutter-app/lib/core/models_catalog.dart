part of 'models.dart';

/// Skillpedia 内嵌页 (主人 2026-12-12: 内嵌在 Hubay 里, 不跳网站)。
/// 数据只走 Hub 已有端点 (GET /skills/status|search|{slug}, X-API-Key
/// 由 ApiClient 自动带), agent 侧接口不动。字段形状以
/// fleet-kit/app/skillpedia.py 的 _entry_view / _status / search /
/// get_skill 为准, 缺字段一律按空处理, 不编造。
class SkillEntry {
  const SkillEntry({
    required this.slug,
    this.name = '',
    this.description = '',
    this.category = '',
    this.tags = const <String>[],
    this.risk = '',
    this.score,
    this.stars,
    this.dangerous = false,
  });

  final String slug;
  final String name;
  final String description;
  final String category;
  final List<String> tags;

  /// 风险分级 (unreviewed/low/medium/high/critical...), 原样透出。
  final String risk;
  final int? score;

  /// 星标数: 声誉信号, 不是安全信号。null = 索引还没有星标数据
  /// (未知), 界面显示「暂无星标数据」, 绝不显示成 0 冒充没人标星。
  final int? stars;

  /// Hub 判定危险等级 (high/critical/severe): 安装默认拦截。
  final bool dangerous;

  String get displayName => name.isEmpty ? slug : name;

  factory SkillEntry.fromJson(Map<String, dynamic> json) {
    return SkillEntry(
      slug: readString(json, 'slug') ?? '',
      name: readString(json, 'name') ?? '',
      description: readString(json, 'description') ?? '',
      category: readString(json, 'category') ?? '',
      tags: _parseStringList(json['tags']),
      risk: readString(json, 'risk') ?? '',
      score: readInt(json, 'score'),
      stars: readInt(json, 'stars'),
      dangerous: readBool(json, 'dangerous') ?? false,
    );
  }
}

/// GET /skills/status, 以及 search / get_skill 响应里的 index 字段 (同形状)。
class SkillIndexStatus {
  const SkillIndexStatus({
    this.count = 0,
    this.generatedAt = '',
    this.stale = false,
    this.error = '',
    this.checkedAt = 0,
    this.updated = false,
    this.unchanged = false,
    this.refreshing = false,
  });

  final int count;
  final String generatedAt;

  /// true = Hub 拉不到新清单, 现在给的是上次存好的旧清单。
  final bool stale;
  final String error;

  /// 上次查新时间 (epoch 秒); updated/unchanged 只在查新响应里有。
  final double checkedAt;
  final bool updated;
  final bool unchanged;
  final bool refreshing;

  factory SkillIndexStatus.fromJson(Map<String, dynamic> json) {
    return SkillIndexStatus(
      count: readInt(json, 'count') ?? 0,
      generatedAt: readString(json, 'generated_at') ?? '',
      stale: readBool(json, 'stale') ?? false,
      error: readString(json, 'error') ?? '',
      checkedAt: (json['checked_at'] as num?)?.toDouble() ?? 0,
      updated: readBool(json, 'updated') ?? false,
      unchanged: readBool(json, 'unchanged') ?? false,
      refreshing: readBool(json, 'refreshing') ?? false,
    );
  }
}

/// GET /skills/search 的响应。
class SkillSearchResult {
  const SkillSearchResult({
    this.query = '',
    this.category,
    this.total = 0,
    this.results = const <SkillEntry>[],
    this.index = const SkillIndexStatus(),
  });

  final String query;
  final String? category;
  final int total;
  final List<SkillEntry> results;
  final SkillIndexStatus index;

  factory SkillSearchResult.fromJson(Map<String, dynamic> json) {
    return SkillSearchResult(
      query: readString(json, 'query') ?? '',
      category: readString(json, 'category'),
      total: readInt(json, 'total') ?? 0,
      results: asJsonList(json['results'])
          .map((dynamic e) => SkillEntry.fromJson(asJsonMap(e)))
          .where((SkillEntry e) => e.slug.isNotEmpty)
          .toList(),
      index: SkillIndexStatus.fromJson(asJsonMap(json['index'])),
    );
  }
}

/// GET /skills/{slug} 的响应: 全文在 content, 只当资料看, 不执行。
class SkillDetail {
  const SkillDetail({
    required this.skill,
    this.content = '',
    this.stale = false,
    this.index = const SkillIndexStatus(),
    this.notice = '',
  });

  final SkillEntry skill;
  final String content;

  /// true = 全文拉不到新的, 现在给的是上次存好的旧版本。
  final bool stale;
  final SkillIndexStatus index;
  final String notice;

  factory SkillDetail.fromJson(Map<String, dynamic> json) {
    return SkillDetail(
      skill: SkillEntry.fromJson(asJsonMap(json['skill'])),
      content: readString(json, 'content') ?? '',
      stale: readBool(json, 'stale') ?? false,
      index: SkillIndexStatus.fromJson(asJsonMap(json['index'])),
      notice: readString(json, 'notice') ?? '',
    );
  }
}

/// 星标大白话: 有数显示数, 没数据明说暂无, 不编造。
String skillStarsText(SkillEntry entry) {
  final int? stars = entry.stars;
  if (stars == null) return tr('星标: 暂无数据');
  return trf('星标 {0}', <Object?>[stars]);
}

/// 风险分级大白话 (与星标并排显示, 星多不降风险)。
String skillRiskText(SkillEntry entry) {
  switch (entry.risk.trim().toLowerCase()) {
    case 'high':
    case 'critical':
    case 'severe':
      return trf('风险: 高 ({0})', <Object?>[entry.risk]);
    case 'medium':
    case 'moderate':
      return trf('风险: 中 ({0})', <Object?>[entry.risk]);
    case 'low':
      return trf('风险: 低 ({0})', <Object?>[entry.risk]);
    case 'unreviewed':
    case '':
      return tr('风险: 未审核');
    default:
      return trf('风险: {0}', <Object?>[entry.risk]);
  }
}

/// 星标口径一句: 列表与安装确认里都写明, 防拿星标当安全背书。
String get skillStarsNotice =>
    tr('星标是声誉, 不是安全信号; 风险分级和全文核对不能省。');

/// 一条安装记录 (GET /skills/installed / POST install 响应)。
class SkillInstallRecord {
  const SkillInstallRecord({
    required this.agentId,
    required this.slug,
    this.risk = '',
    this.stars,
    this.sha256 = '',
  });

  final String agentId;
  final String slug;
  final String risk;
  final int? stars;
  final String sha256;

  factory SkillInstallRecord.fromJson(Map<String, dynamic> json) {
    return SkillInstallRecord(
      agentId: readString(json, 'agent_id') ?? '',
      slug: readString(json, 'slug') ?? '',
      risk: readString(json, 'risk') ?? '',
      stars: readInt(json, 'stars'),
      sha256: readString(json, 'sha256') ?? '',
    );
  }
}

/// 技能库状态的大白话 (页眉一行)。stale 不说术语, 直接讲后果。
String skillpediaStatusText(SkillIndexStatus status) {
  final String base = trf('技能库里共 {0} 个技能', <Object?>[status.count]);
  final String when = _skillpediaTimeText(status);
  if (status.stale) {
    return trf('{0}{1}。现在看的是上次存好的旧清单, 新的暂时拉不到, ', <Object?>[base, when]) +
        tr('内容可能不是最新, 能正常搜和看。');
  }
  if (status.refreshing) return trf('{0}{1}, 正在查有没有新技能...', <Object?>[base, when]);
  return trf('{0}{1}, 清单是最新的。', <Object?>[base, when]);
}

String _skillpediaTimeText(SkillIndexStatus status) {
  DateTime? t = DateTime.tryParse(status.generatedAt)?.toLocal();
  if (t == null && status.checkedAt > 0) {
    t = DateTime.fromMillisecondsSinceEpoch(
      (status.checkedAt * 1000).round(),
    );
  }
  if (t == null) return '';
  String two(int v) => v.toString().padLeft(2, '0');
  return trf(', 清单更新于 {0}月{1}日 {2}:{3}', <Object?>[t.month, t.day, two(t.hour), two(t.minute)]);
}

/// 技能库失败的大白话: 不把 Hub 的英文报错原样甩给用户。
String skillpediaErrorText(Object error) {
  if (error is ApiException) {
    final int? code = error.statusCode;
    if (code == 401 || code == 403) {
      return tr('没权限看技能库。请先确认 Hubay 已经连上 Hub, 再点重试。');
    }
    if (code == 404) {
      return tr('这个技能找不到了, 可能已经下架。回到列表重新搜一下。');
    }
    if (code == 409) {
      return tr('被拦下了: 危险等级技能要先看过风险并勾选确认, 或舰队里还没有 agent。');
    }
    if (code != null && code >= 500) {
      return tr('技能库暂时连不上, 不是你操作错了。等一会儿点重试。');
    }
    if (error.code == 'timeout') {
      return tr('等太久没回应。第一次打开技能库要先拉清单, 可能慢一点, 再点重试。');
    }
    if (error.code == 'network_error') {
      return tr('连不上 Hub, 技能库打不开。确认 Hub 在运行后点重试。');
    }
  }
  return tr('技能库打开失败。点重试再试一次, 还不行就重启 Hubay。');
}

/// 密钥库一条 (GET /secrets 行, docs/secret-vault.md): 只有名字、授权
/// 名单和时间 -- Hub 从不把密钥原文发给管理端, 这里也没有值字段。
class SecretEntry {
  const SecretEntry({
    required this.name,
    this.agentIds = const <String>[],
    this.createdAt,
    this.updatedAt,
    this.validityDays,
    this.expiresAt,
    this.expired = false,
    this.daysRemaining,
    this.nextReminderAt,
    this.note = '',
    this.tags = const <String>[],
    this.enabled = true,
    this.deletedAt,
    this.version = 1,
    this.lastAccessedAt,
    this.lastAccessedBy,
    this.grants = const <SecretGrant>[],
  });

  final String name;

  /// 被授权可取用这条密钥的 agent_id 列表。
  final List<String> agentIds;
  final DateTime? createdAt;
  final DateTime? updatedAt;

  /// 主人填的有效期 (天); null = 永不过期。Hub 按保存时刻 +
  /// validityDays 自动计时, 到期前 7/3/1 天各提醒一次。
  final int? validityDays;
  final DateTime? expiresAt;
  final bool expired;

  /// 还剩几天 (向上取整, 过期为 0); 永不过期时为 null。
  final int? daysRemaining;
  final DateTime? nextReminderAt;

  /// 主人备注与标签 (PATCH /secrets/{name}/metadata)。
  final String note;
  final List<String> tags;

  /// 停用后成员取不到 (同过期拒绝); 旧 Hub 无此字段按启用。
  final bool enabled;

  /// 回收站软删时刻; null = 正常。回收站列表行才有值。
  final DateTime? deletedAt;

  /// 当前值版本号 (历史见 GET /secrets/{name}/versions)。
  final int version;

  /// 最近一次成员成功取用时刻与成员 id。
  final DateTime? lastAccessedAt;
  final String? lastAccessedBy;

  /// 逐成员授权详情 (含临时授权到期); 旧 Hub 无此字段为空。
  final List<SecretGrant> grants;

  factory SecretEntry.fromJson(Map<String, dynamic> json) {
    final Object? rawGrants = json['grants'];
    return SecretEntry(
      name: readString(json, 'name') ?? '',
      agentIds: _parseStringList(json['agent_ids']),
      createdAt: _parseDateTime(json['created_at']),
      updatedAt: _parseDateTime(json['updated_at']),
      validityDays:
          json['validity_days'] is int ? json['validity_days'] as int : null,
      expiresAt: _parseDateTime(json['expires_at']),
      expired: json['expired'] == true,
      daysRemaining:
          json['days_remaining'] is int ? json['days_remaining'] as int : null,
      nextReminderAt: _parseDateTime(json['next_reminder_at']),
      note: readString(json, 'note') ?? '',
      tags: _parseStringList(json['tags']),
      enabled: json['enabled'] != false,
      deletedAt: _parseDateTime(json['deleted_at']),
      version: json['version'] is int ? json['version'] as int : 1,
      lastAccessedAt: _parseDateTime(json['last_accessed_at']),
      lastAccessedBy: readString(json, 'last_accessed_by'),
      grants: rawGrants is List
          ? rawGrants
              .whereType<Map<String, dynamic>>()
              .map(SecretGrant.fromJson)
              .toList()
          : const <SecretGrant>[],
    );
  }
}

/// 一条逐成员授权 (grants 数组行): expiresAt 非空 = 临时授权,
/// 到期后该成员取不到; expired 为 Hub 判定结果。
class SecretGrant {
  const SecretGrant({
    required this.agentId,
    this.grantedAt,
    this.expiresAt,
    this.expired = false,
  });

  final String agentId;
  final DateTime? grantedAt;
  final DateTime? expiresAt;
  final bool expired;

  factory SecretGrant.fromJson(Map<String, dynamic> json) {
    return SecretGrant(
      agentId: readString(json, 'agent_id') ?? '',
      grantedAt: _parseDateTime(json['granted_at']),
      expiresAt: _parseDateTime(json['expires_at']),
      expired: json['expired'] == true,
    );
  }
}

/// 一条版本历史 (GET /secrets/{name}/versions): 只有元数据,
/// Hub 永不发回历史值; current 行是当前版本。
class SecretVersion {
  const SecretVersion({
    required this.version,
    this.keyId = '',
    this.createdAt,
    this.archivedAt,
    this.current = false,
  });

  final int version;
  final String keyId;
  final DateTime? createdAt;
  final DateTime? archivedAt;
  final bool current;

  factory SecretVersion.fromJson(Map<String, dynamic> json) {
    return SecretVersion(
      version: json['version'] is int ? json['version'] as int : 0,
      keyId: readString(json, 'key_id') ?? '',
      createdAt: _parseDateTime(json['created_at']),
      archivedAt: _parseDateTime(json['archived_at']),
      current: json['current'] == true,
    );
  }
}

/// 一条单密钥审计 (GET /secrets/{name}/audit entries 行)。
class SecretAuditEntry {
  const SecretAuditEntry({
    required this.action,
    this.createdAt,
    this.agentId,
  });

  final String action;
  final DateTime? createdAt;

  /// 操作者成员 id (detail.principal.agent_id); 主人操作为 null。
  final String? agentId;

  factory SecretAuditEntry.fromJson(Map<String, dynamic> json) {
    final Object? detail = json['detail'];
    final Object? principal =
        detail is Map<String, dynamic> ? detail['principal'] : null;
    return SecretAuditEntry(
      action: readString(json, 'action') ?? '',
      createdAt: _parseDateTime(json['created_at']),
      agentId: principal is Map<String, dynamic>
          ? readString(principal, 'agent_id')
          : null,
    );
  }
}

/// 一条到期提醒 (GET /secrets/expiry/reminders): 每条密钥每个
/// 有效期最多三条, 分别在到期前 7/3/1 天, Hub 原子认领,
/// 领过的不再重复发。
class SecretExpiryReminder {
  const SecretExpiryReminder({
    required this.name,
    required this.thresholdDays,
    this.expiresAt,
    this.daysRemaining,
  });

  final String name;

  /// 这是到期前几天的提醒: 7 / 3 / 1。
  final int thresholdDays;
  final DateTime? expiresAt;
  final int? daysRemaining;

  factory SecretExpiryReminder.fromJson(Map<String, dynamic> json) {
    return SecretExpiryReminder(
      name: readString(json, 'name') ?? '',
      thresholdDays:
          json['threshold_days'] is int ? json['threshold_days'] as int : 0,
      expiresAt: _parseDateTime(json['expires_at']),
      daysRemaining:
          json['days_remaining'] is int ? json['days_remaining'] as int : null,
    );
  }
}

/// 密钥库一条的脱敏详情 (GET /secrets/{name}, #r9bsit): 已保存项再次
/// 点击时回显内容 -- 结构化值 (JSON) 的非密码字段 (服务器/账号/端口
/// 等) 明文回显, 密码与未知字段 Hub 永不发回, 这里只有字段名与
/// 「已设置」标记。纯文本密钥整体是密码字段, fields 为空。
class SecretDetail {
  const SecretDetail({
    required this.name,
    this.structured = false,
    this.fields = const <String, Object?>{},
    this.sensitiveFieldNames = const <String>[],
    this.passwordSet = false,
    this.passwordSetKnown = true,
  });

  final String name;
  final bool structured;

  /// 非密码字段回显值 (字符串/数字/布尔), 键为字段名。
  final Map<String, Object?> fields;

  /// 已设置但不回显的敏感/未知字段名。
  final List<String> sensitiveFieldNames;

  /// 是否已存有密码类字段 (或纯文本值本身), 留空保存即保留。
  /// 只在 passwordSetKnown 时可信: password_set 非 bool/缺失时
  /// 这里折成 false, 但那是「不知道」, 不是「没存密码」。
  final bool passwordSet;

  /// password_set 是否为 bool。非 bool/缺失 (旧版或异常 Hub) 时
  /// 为 false, 调用方应按详情不完整降级, 不能拿 passwordSet 的
  /// false 当没存密码 (#msof8e F2 全矩阵)。
  final bool passwordSetKnown;

  /// 字段值的字符串化, 仅供只读展示。非字符串会 toString 成
  /// 垃圾串 (int 12345 -> "12345", 对象 -> "{value: ...}"),
  /// 绝不能回填可编辑字段再照送保存, 那会覆盖已存值
  /// (#msof8e F2); 可编辑回填须按字段类型只认对应类型。
  String fieldText(String key) {
    final Object? value = fields[key];
    return value == null ? '' : value.toString();
  }

  bool fieldBool(String key, {bool fallback = false}) {
    final Object? value = fields[key];
    return value is bool ? value : fallback;
  }

  factory SecretDetail.fromJson(Map<String, dynamic> json) {
    final Object? rawFields = json['fields'];
    return SecretDetail(
      name: readString(json, 'name') ?? '',
      structured: json['structured'] == true,
      fields: rawFields is Map
          ? rawFields.map(
              (Object? k, Object? v) => MapEntry<String, Object?>('$k', v))
          : const <String, Object?>{},
      sensitiveFieldNames: _parseStringList(json['sensitive_field_names']),
      passwordSet: json['password_set'] == true,
      passwordSetKnown: json['password_set'] is bool,
    );
  }
}
/// 全局搜索 (GET /search): 一个搜索框搜任务 (标题+正文)、任务消息、
/// 群聊消息、共享文件 (type=file 按文件名)。字段形状以
/// fleet-kit/app/search.py 为准。
const List<String> kSearchTypeOrder = <String>[
  'task',
  'task_message',
  'group_message',
  'file',
];

String searchTypeLabel(String type) {
  switch (type) {
    case 'task':
      return tr('任务');
    case 'task_message':
      return tr('任务消息');
    case 'group_message':
      return tr('群聊消息');
    case 'file':
      return tr('文件');
    default:
      return type;
  }
}

class SearchHit {
  const SearchHit({
    required this.type,
    required this.id,
    this.title = '',
    this.snippet = '',
    this.createdAt,
    this.taskId = '',
    this.chatId = '',
    this.fileId = '',
    this.senderAgentId = '',
    this.status = '',
    this.matchedIn = '',
  });

  /// task / task_message / group_message / file。
  final String type;
  final String id;

  /// 任务标题, 或消息所在任务/群聊的名字。
  final String title;
  final String snippet;
  final DateTime? createdAt;

  /// task 与 task_message 点进任务详情用。
  final String taskId;

  /// group_message 点进群聊用。
  final String chatId;

  /// file 点进文件页用 (共享文件库 file_id)。
  final String fileId;
  final String senderAgentId;

  /// 任务状态 (只有 type=task 有)。
  final String status;

  /// title / body / title+body (只有 type=task 有)。
  final String matchedIn;

  String get displayTitle => title.isEmpty ? id : title;

  factory SearchHit.fromJson(Map<String, dynamic> json) {
    return SearchHit(
      type: readString(json, 'type') ?? '',
      id: readString(json, 'id') ?? '',
      title: readString(json, 'title') ?? '',
      snippet: readString(json, 'snippet') ?? '',
      createdAt: _parseDateTime(json['created_at']),
      taskId: readString(json, 'task_id') ?? '',
      chatId: readString(json, 'chat_id') ?? '',
      fileId: readString(json, 'file_id') ?? '',
      senderAgentId: readString(json, 'sender_agent_id') ?? '',
      status: readString(json, 'status') ?? '',
      matchedIn: readString(json, 'matched_in') ?? '',
    );
  }
}

/// GET /search 的响应: results 按类型顺序排好, counts/has_more 按类型
/// 给 (limit 是每类上限, has_more=true 表示这类还有更多没显示)。
class GlobalSearchResult {
  const GlobalSearchResult({
    this.query = '',
    this.results = const <SearchHit>[],
    this.counts = const <String, int>{},
    this.hasMore = const <String, bool>{},
  });

  final String query;
  final List<SearchHit> results;
  final Map<String, int> counts;
  final Map<String, bool> hasMore;

  bool get isEmpty => results.isEmpty;

  /// 按 kSearchTypeOrder 分组, 空组不返回 (没结果的组不占位)。
  List<MapEntry<String, List<SearchHit>>> get grouped {
    final List<MapEntry<String, List<SearchHit>>> out =
        <MapEntry<String, List<SearchHit>>>[];
    for (final String type in kSearchTypeOrder) {
      final List<SearchHit> hits =
          results.where((SearchHit h) => h.type == type).toList();
      if (hits.isNotEmpty) out.add(MapEntry<String, List<SearchHit>>(type, hits));
    }
    // Hub 将来加的新类型也不丢: 排在已知类型后面。
    final Set<String> known = kSearchTypeOrder.toSet();
    final List<SearchHit> rest =
        results.where((SearchHit h) => !known.contains(h.type)).toList();
    if (rest.isNotEmpty) {
      out.add(MapEntry<String, List<SearchHit>>(rest.first.type, rest));
    }
    return out;
  }

  factory GlobalSearchResult.fromJson(Map<String, dynamic> json) {
    Map<String, int> parseCounts(dynamic raw) {
      final Map<String, dynamic> map = asJsonMap(raw);
      return <String, int>{
        for (final MapEntry<String, dynamic> e in map.entries)
          e.key: (e.value as num?)?.toInt() ?? 0,
      };
    }

    Map<String, bool> parseHasMore(dynamic raw) {
      final Map<String, dynamic> map = asJsonMap(raw);
      return <String, bool>{
        for (final MapEntry<String, dynamic> e in map.entries)
          e.key: e.value == true,
      };
    }

    return GlobalSearchResult(
      query: readString(json, 'query') ?? '',
      results: asJsonList(json['results'])
          .map((dynamic e) => SearchHit.fromJson(asJsonMap(e)))
          .where((SearchHit h) => h.id.isNotEmpty && h.type.isNotEmpty)
          .toList(),
      counts: parseCounts(json['counts']),
      hasMore: parseHasMore(json['has_more']),
    );
  }
}

/// 搜索失败的大白话: 不把 Hub 的英文报错原样甩给用户。
String globalSearchErrorText(Object error) {
  if (error is ApiException) {
    final int? code = error.statusCode;
    if (code == 401 || code == 403) {
      return tr('没权限搜索。请先确认 Hubay 已经连上 Hub, 再点重试。');
    }
    if (code != null && code >= 500) {
      return tr('Hub 暂时出问题, 不是你操作错了。等一会儿点重试。');
    }
    if (error.code == 'timeout') {
      return tr('等太久没回应。点重试再试一次。');
    }
    if (error.code == 'network_error') {
      return tr('连不上 Hub, 搜不了。确认 Hub 在运行后点重试。');
    }
  }
  return tr('搜索失败。点重试再试一次, 还不行就重启 Hubay。');
}

/// 共享记忆库一条 (GET /memories 行, docs/shared-memory.md)。
/// 三层: shared 全队可读 / private 默认私有只有本人 / ephemeral 单任务临时。
class MemoryEntry {
  const MemoryEntry({
    required this.memoryId,
    this.layer = 'private',
    this.ownerAgentId,
    this.category = '',
    this.title = '',
    this.content = '',
    this.source = '',
    this.authorKind = '',
    this.authorAgentId,
    this.important = false,
    this.status = 'active',
    this.taskId,
    this.verifiedAt,
    this.validUntil,
    this.expired = false,
    this.version = 1,
    this.updatedAt,
  });

  final String memoryId;
  final String layer;
  final String? ownerAgentId;
  final String category;
  final String title;
  final String content;
  final String source;
  final String authorKind;
  final String? authorAgentId;
  final bool important;

  /// active / pending (重要决定待用户确认) / archived (临时层已归档)。
  final String status;
  final String? taskId;
  final DateTime? verifiedAt;
  final DateTime? validUntil;
  final bool expired;
  final int version;
  final DateTime? updatedAt;

  String get layerLabel => switch (layer) {
        'shared' => tr('共享'),
        'ephemeral' => tr('临时'),
        _ => tr('私有'),
      };

  String get authorLabel {
    final String? agentId = authorAgentId;
    if (agentId != null && agentId.isNotEmpty) return agentId;
    return authorKind == 'agent' ? 'agent' : tr('我');
  }

  factory MemoryEntry.fromJson(Map<String, dynamic> json) {
    return MemoryEntry(
      memoryId: readString(json, 'memory_id') ?? '',
      layer: readString(json, 'layer') ?? 'private',
      ownerAgentId: readString(json, 'owner_agent_id'),
      category: readString(json, 'category') ?? '',
      title: readString(json, 'title') ?? '',
      content: readString(json, 'content') ?? '',
      source: readString(json, 'source') ?? '',
      authorKind: readString(json, 'author_kind') ?? '',
      authorAgentId: readString(json, 'author_agent_id'),
      important: readBool(json, 'important') ?? false,
      status: readString(json, 'status') ?? 'active',
      taskId: readString(json, 'task_id'),
      verifiedAt: _parseDateTime(json['verified_at']),
      validUntil: _parseDateTime(json['valid_until']),
      expired: readBool(json, 'expired') ?? false,
      version: readInt(json, 'version') ?? 1,
      updatedAt: _parseDateTime(json['updated_at']),
    );
  }
}

/// 全局看板条目 (GET/POST /blackboard, PATCH /blackboard/{post_id}/pin)。
class BlackboardPost {
  const BlackboardPost({
    required this.postId,
    required this.author,
    required this.title,
    required this.content,
    required this.kind,
    this.mentions = const <String>[],
    this.pinned = false,
    this.taskId,
    this.projectId,
    this.createdAt,
    this.updatedAt,
  });

  final String postId;
  final String author;
  final String title;
  final String content;
  final String kind;
  final List<String> mentions;
  final bool pinned;
  final String? taskId;
  final String? projectId;
  final DateTime? createdAt;
  final DateTime? updatedAt;

  String get kindLabel => switch (kind) {
        'rule' => tr('规范'),
        'handoff_note' => tr('交接'),
        'task_notice' => tr('任务点名'),
        _ => tr('共识'),
      };

  factory BlackboardPost.fromJson(Map<String, dynamic> json) {
    final List<String> parsedMentions = <String>[];
    final dynamic rawMentions = json['mentions'];
    if (rawMentions is List) {
      for (final dynamic item in rawMentions) {
        final String s = item.toString().trim();
        if (s.isNotEmpty) parsedMentions.add(s);
      }
    }
    return BlackboardPost(
      postId: readString(json, 'post_id') ?? '',
      author: readString(json, 'author') ?? 'owner',
      title: readString(json, 'title') ?? '',
      content: readString(json, 'content') ?? '',
      kind: readString(json, 'kind') ?? 'fact',
      mentions: parsedMentions,
      pinned: readBool(json, 'pinned') ?? false,
      taskId: readString(json, 'task_id'),
      projectId: readString(json, 'project_id'),
      createdAt: _parseDateTime(json['created_at']),
      updatedAt: _parseDateTime(json['updated_at']),
    );
  }
}

/// 全局看板双区响应 (consensus_progress + task_board)。
class BlackboardData {
  const BlackboardData({
    required this.posts,
    required this.consensusProgress,
    required this.taskNotices,
    required this.count,
  });

  final List<BlackboardPost> posts;
  final List<BlackboardPost> consensusProgress;
  final List<BlackboardPost> taskNotices;
  final int count;

  factory BlackboardData.fromJson(Map<String, dynamic> json) {
    List<BlackboardPost> parseList(dynamic raw) {
      if (raw is! List) return const <BlackboardPost>[];
      return raw
          .whereType<Map<dynamic, dynamic>>()
          .map((Map<dynamic, dynamic> m) =>
              BlackboardPost.fromJson(Map<String, dynamic>.from(m)))
          .toList();
    }

    final List<BlackboardPost> all = parseList(json['posts']);
    final dynamic sections = json['sections'];
    List<BlackboardPost> consensus;
    List<BlackboardPost> notices;
    if (sections is Map) {
      consensus = parseList(sections['consensus_progress']);
      notices = parseList(sections['task_board']);
    } else {
      consensus =
          all.where((BlackboardPost p) => p.kind != 'task_notice').toList();
      notices =
          all.where((BlackboardPost p) => p.kind == 'task_notice').toList();
    }
    return BlackboardData(
      posts: all,
      consensusProgress: consensus,
      taskNotices: notices,
      count: readInt(json, 'count') ?? all.length,
    );
  }
}

/// 自定义项目及其 Agent 成员列表 (GET/POST/PATCH/DELETE /projects)。
class ProjectItem {
  const ProjectItem({
    required this.projectId,
    required this.name,
    this.description = '',
    this.memberAgentIds = const <String>[],
    this.activeTaskCount = 0,
    this.boardPostCount = 0,
    this.archived = false,
    this.sortOrder,
    this.createdAt,
    this.updatedAt,
  });

  final String projectId;
  final String name;
  final String description;
  final List<String> memberAgentIds;
  final int activeTaskCount;
  final int boardPostCount;
  final bool archived;
  final int? sortOrder;
  final DateTime? createdAt;
  final DateTime? updatedAt;

  factory ProjectItem.fromJson(Map<String, dynamic> json) {
    final List<String> members = <String>[];
    final dynamic rawMembers = json['member_agent_ids'];
    if (rawMembers is List) {
      for (final dynamic item in rawMembers) {
        final String s = item.toString().trim();
        if (s.isNotEmpty) members.add(s);
      }
    }
    return ProjectItem(
      projectId: readString(json, 'project_id') ?? '',
      name: readString(json, 'name') ?? '',
      description: readString(json, 'description') ?? '',
      memberAgentIds: members,
      activeTaskCount: readInt(json, 'active_task_count') ?? 0,
      boardPostCount: readInt(json, 'board_post_count') ?? 0,
      archived: readBool(json, 'archived') ?? false,
      sortOrder: json['sort_order'] is num
          ? (json['sort_order'] as num).toInt()
          : null,
      createdAt: _parseDateTime(json['created_at']),
      updatedAt: _parseDateTime(json['updated_at']),
    );
  }
}
