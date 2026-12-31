part of 'connector_cloud_sync_test.dart';

// move-only 拆分: 共享假存储/假 API/种子 helper (原文件 11-534 行逐字搬移)。
class _MemorySecretStore implements SecretStore {
  final Map<String, String> data = <String, String>{};

  /// 读空竞态模拟: key 前 N 次读正常, 之后读空 (B-REPUSH-R5)。
  final Map<String, int> nullAfterReads = <String, int>{};
  final Map<String, int> _readCounts = <String, int>{};
  @override
  Future<String?> read(String key) async {
    final int count = (_readCounts[key] ?? 0) + 1;
    _readCounts[key] = count;
    final int? limit = nullAfterReads[key];
    if (limit != null && count > limit) return null;
    return data[key];
  }
  @override
  Future<void> write(String key, String value) async => data[key] = value;
  @override
  Future<void> delete(String key) async => data.remove(key);
  @override
  Future<List<String>> keys() async => data.keys.toList();
}

/// 假 Hub 密钥库: 值存原文, 详情按服务端白名单回显元数据,
/// key 只报 passwordSet 不回显 (镜像 secret_vault 语义)。
/// #342 双记录镜像 (v1.4 + 服务端 C1/C4): PUT 凭据/墓碑 ensure
/// cleared marker, PUT 墓碑服务端赋 tomb_stamp, DELETE 墓碑
/// fold 成水位, DELETE cleared 拒绝, 凭据详情 join 墓碑对,
/// backfillDone=false 时首次连接器访问 fence/real 化遗留身份。
class _FakeApi extends ApiClient {
  _FakeApi() : super(authStore: AuthStore());
  final Map<String, String> vault = <String, String>{};
  final Map<String, List<String>> grants = <String, List<String>>{};
  final Set<String> expiredNames = <String>{};
  bool down = false;
  int listCalls = 0;
  int putCalls = 0;

  /// 服务端时钟: 每次 PUT 推进 1 秒并记 updated_at (版本权威)。
  DateTime serverNow = DateTime.utc(2026, 12, 19);
  final Map<String, DateTime> updatedAt = <String, DateTime>{};
  final Set<String> failPutNames = <String>{};
  final Set<String> failDeleteNames = <String>{};
  void Function(String name)? onPut;
  void Function()? onList;

  /// backfill 完成标记 (C4): 默认 true = 新服务端已封口,
  /// 直种条目按 ensure-on-put 口径补 marker (见 listSecrets)。
  /// 置 false 模拟遗留库: 首次连接器访问 (列表含连接器记录 /
  /// 连接器名 PUT/DELETE/详情) 触发 backfill, 凭据身份 fence、
  /// 墓碑身份 real 化, 之后置 true; 纯普通密钥访问不触发不封口。
  bool backfillDone = true;

  /// 最近一次 backfill 的 fence 戳, 供测试断言; 未跑过为 null。
  int? lastBackfillStamp;

  static const Set<String> _echo = <String>{
    'label',
    'stable_id',
    'identities',
    'connected_at',
    'base_url',
    'version',
    'fingerprint',
    'deleted',
    // 墓碑对 join/回显字段 (C1): 凭据详情 join 与 pair 记录
    // 自身详情都回显, 显式 null 也是分量 (known-null marker)。
    'tomb_stamp',
    'cleared_stamp',
    'cleared_kind',
    'pair_known',
  };

  /// 允许回显显式 null 的字段: 其余字段 null 不进 fields,
  /// 与现行回显口径一致; pair 四字段 null 必须可见, 客户端
  /// 靠 containsKey('pair_known') 判 join 在场、靠显式 null
  /// 区分 known-null 与字段缺失。
  static const Set<String> _nullEcho = <String>{
    'tomb_stamp',
    'cleared_stamp',
    'cleared_kind',
    'pair_known',
  };

  /// 连接器三类名本地解析: kind + 身份键 (转义段原样拼接,
  /// fake 不反转义, 同身份三记录共享 pairKey)。
  static ({String kind, String pairKey})? _parseConnectorName(
    String name,
  ) {
    final List<String> parts = name.split('.');
    if (parts.length != 3) return null;
    final String? kind = switch (parts.first) {
      'connector' => 'credential',
      'connector-tombstone' => 'tombstone',
      'connector-cleared' => 'cleared',
      _ => null,
    };
    if (kind == null) return null;
    return (kind: kind, pairKey: '${parts[1]}.${parts[2]}');
  }

  static String _tombstoneNameFor(String pairKey) =>
      'connector-tombstone.$pairKey';

  static String _clearedNameFor(String pairKey) =>
      'connector-cleared.$pairKey';

  static Map<String, Object?>? _decodeMap(String? raw) {
    if (raw == null) return null;
    Object? decoded;
    try {
      decoded = jsonDecode(raw);
    } catch (_) {
      return null;
    }
    if (decoded is! Map) return null;
    return <String, Object?>{
      for (final MapEntry<dynamic, dynamic> e in decoded.entries)
        '${e.key}': e.value as Object?,
    };
  }

  /// 身份字段同步: 只覆写来源里在场的字符串值, 不擦除旧值
  /// (服务端 ensure/fold 只同步身份字段, 水位不动, C1)。
  static void _syncIdentity(
    Map<String, Object?> target,
    Map<String, Object?>? source,
  ) {
    if (source == null) return;
    for (final String key in const <String>[
      'label',
      'stable_id',
      'identities',
    ]) {
      final Object? value = source[key];
      if (value is String) target[key] = value;
    }
  }

  /// ensure cleared marker (C1): cleared absent 同事务建
  /// known-null marker; 已有水位永不覆盖, 只同步身份字段。
  void _ensureClearedMarker(
    String pairKey,
    Map<String, Object?>? identitySource,
  ) {
    final String name = _clearedNameFor(pairKey);
    final Map<String, Object?>? existing = _decodeMap(vault[name]);
    if (existing != null) {
      _syncIdentity(existing, identitySource);
      vault[name] = jsonEncode(existing);
      return;
    }
    if (vault.containsKey(name)) return; // 损坏行不覆盖, fail-closed 归服务端。
    final Map<String, Object?> marker = <String, Object?>{
      'cleared_stamp': null,
      'cleared_kind': null,
    };
    _syncIdentity(marker, identitySource);
    vault[name] = jsonEncode(marker);
    updatedAt[name] = serverNow;
  }

  /// 抬升水位 (fold/入参戳): cleared = max(旧水位, stamp),
  /// kind 按入参 (fold 传 real); stamp 为 null 时只 ensure。
  void _raiseCleared(
    String pairKey,
    int? stamp,
    String? kind,
    Map<String, Object?>? identitySource,
  ) {
    final String name = _clearedNameFor(pairKey);
    final Map<String, Object?> cleared =
        _decodeMap(vault[name]) ??
        <String, Object?>{'cleared_stamp': null, 'cleared_kind': null};
    final Object? oldStamp = cleared['cleared_stamp'];
    if (stamp != null && (oldStamp is! int || stamp > oldStamp)) {
      cleared['cleared_stamp'] = stamp;
    }
    if (cleared['cleared_stamp'] is int && kind != null) {
      // real 不回退 fence 的反向 (fence 覆 real) 在 fake 不发生:
      // 调用方只传 real; 已有 real 时保持 real。
      if (cleared['cleared_kind'] != 'real' || kind == 'real') {
        cleared['cleared_kind'] = kind;
      }
    }
    _syncIdentity(cleared, identitySource);
    vault[name] = jsonEncode(cleared);
    updatedAt.putIfAbsent(name, () => serverNow);
  }

  /// fold (C1): cleared 升 max(旧水位, 被清 tomb_stamp) 且
  /// kind=real, 删墓碑行, eff 证据不丢。tomb_stamp 缺失的直种
  /// 墓碑回退行 updated_at ms (服务端不变量 tomb_stamp ==
  /// updated_at); 两者皆缺时水位保持旧值/marker, 不编戳。
  void _foldTombstone(String pairKey) {
    final String tombName = _tombstoneNameFor(pairKey);
    final Map<String, Object?>? tomb = _decodeMap(vault[tombName]);
    final Object? rawStamp = tomb?['tomb_stamp'];
    final int? tombStamp = rawStamp is int
        ? rawStamp
        : updatedAt[tombName]?.millisecondsSinceEpoch;
    _raiseCleared(pairKey, tombStamp, 'real', tomb);
    vault.remove(tombName);
    grants.remove(tombName);
    updatedAt.remove(tombName);
    expiredNames.remove(tombName);
  }

  /// backfill (C4 懒触发): backfillDone 已 true 直接返回;
  /// force=false (列表) 时库中无连接器记录不触发不封口,
  /// force=true (连接器名 PUT/DELETE/详情) 必触发封口。
  /// 分格: 墓碑在场无 cleared -> {tomb_stamp, real} (凭据同
  /// 在场亦此格, eff 不变); 仅凭据在场无 cleared ->
  /// {backfillStamp, migrationFence}; cleared 已在场不动
  /// (fake 不镜像原地规范化清 grants/expiry)。
  /// backfillStamp = max(serverNow ms, 全库 updated_at 最大
  /// ms + 1), 严格大于一切 backfill 前可观测戳; serverNow
  /// 推进到该戳, 后续 PUT 戳严格大于 fence。
  void _maybeBackfill({required bool force}) {
    if (backfillDone) return;
    final Set<String> pairKeys = <String>{};
    for (final String name in vault.keys) {
      final parsed = _parseConnectorName(name);
      if (parsed != null) pairKeys.add(parsed.pairKey);
    }
    if (pairKeys.isEmpty && !force) return;
    int stamp = serverNow.millisecondsSinceEpoch;
    for (final DateTime at in updatedAt.values) {
      final int candidate = at.millisecondsSinceEpoch + 1;
      if (candidate > stamp) stamp = candidate;
    }
    lastBackfillStamp = stamp;
    final DateTime stampTime = DateTime.fromMillisecondsSinceEpoch(
      stamp,
      isUtc: true,
    );
    if (stampTime.isAfter(serverNow)) serverNow = stampTime;
    for (final String pairKey in pairKeys) {
      final String clearedName = _clearedNameFor(pairKey);
      if (vault.containsKey(clearedName)) continue;
      final String tombName = _tombstoneNameFor(pairKey);
      if (vault.containsKey(tombName)) {
        final Map<String, Object?>? tomb = _decodeMap(vault[tombName]);
        final Object? rawStamp = tomb?['tomb_stamp'];
        final int? tombStamp = rawStamp is int
            ? rawStamp
            : updatedAt[tombName]?.millisecondsSinceEpoch;
        _raiseCleared(pairKey, tombStamp, 'real', tomb);
      } else {
        final Map<String, Object?>? cred = _decodeMap(
          vault['connector.$pairKey'],
        );
        final Map<String, Object?> fence = <String, Object?>{
          'cleared_stamp': stamp,
          'cleared_kind': 'migrationFence',
        };
        _syncIdentity(fence, cred);
        vault[clearedName] = jsonEncode(fence);
        updatedAt[clearedName] = stampTime;
      }
    }
    backfillDone = true;
  }

  /// 直种凭据补 marker: 既有测试直种 vault 凭据条目绕过 PUT,
  /// backfillDone=true 下列表时为缺 cleared 记录的凭据身份
  /// ensure known-null marker, 模拟服务端 ensure-on-put (C1),
  /// 否则直种身份会被新客户端读作 pair 未知 fail-closed。
  /// 直种 tombstone 无 cleared 不补: pairKnown 靠 tombstone
  /// 在场 (客户端快照口径), eff = tombStamp 不受影响。
  void _ensureSeededCredentialMarkers() {
    for (final String name in vault.keys.toList()) {
      final parsed = _parseConnectorName(name);
      if (parsed == null || parsed.kind != 'credential') continue;
      if (!vault.containsKey(_clearedNameFor(parsed.pairKey))) {
        _ensureClearedMarker(parsed.pairKey, _decodeMap(vault[name]));
      }
    }
  }

  @override
  Future<List<SecretEntry>> listSecrets() async {
    listCalls++;
    onList?.call();
    if (down) throw Exception('hub down');
    // 服务端列表含连接器记录时触发 backfill 并重列, 本次响应
    // 即带 cleared 记录 (C4); 已封口则直种凭据补 marker。
    _maybeBackfill(force: false);
    if (backfillDone) _ensureSeededCredentialMarkers();
    return vault.keys
        .map(
          (String n) => SecretEntry(
            name: n,
            agentIds: grants[n] ?? const <String>[],
            expired: expiredNames.contains(n),
            updatedAt: updatedAt[n],
          ),
        )
        .toList();
  }

  @override
  Future<SecretDetail> getSecretDetail(String name) async {
    if (down) throw Exception('hub down');
    final parsed = _parseConnectorName(name);
    if (parsed != null) _maybeBackfill(force: true);
    final String? raw = vault[name];
    if (raw == null) {
      // 镜像真实 ApiClient: 不存在带 404 状态码, 客户端
      // detailTriple 靠它区分 absent 与读失败 (M1-1)。
      throw ApiException.fromStatusCode(statusCode: 404);
    }
    Object? decoded;
    try {
      decoded = jsonDecode(raw);
    } catch (_) {
      decoded = null;
    }
    if (decoded is! Map) {
      return SecretDetail(name: name, passwordSet: true);
    }
    final Map<String, Object?> fields = <String, Object?>{
      for (final MapEntry<dynamic, dynamic> e in decoded.entries)
        if (_echo.contains(e.key) &&
            (e.value is String ||
                e.value is int ||
                e.value is bool ||
                (e.value == null && _nullEcho.contains(e.key))))
          e.key as String: e.value as Object?,
    };
    if (parsed != null && parsed.kind == 'tombstone') {
      // 直种墓碑缺 tomb_stamp 时按服务端不变量
      // (行 updated_at == tomb_stamp) 补回显, 模拟服务端形状。
      if (fields['tomb_stamp'] is! int && updatedAt[name] != null) {
        fields['tomb_stamp'] =
            updatedAt[name]!.millisecondsSinceEpoch;
      }
    }
    if (parsed != null && parsed.kind == 'credential') {
      // 详情 join 墓碑对 (C1): 四字段显式 null 一次返回,
      // pair_known = 任一 pair 记录在场。
      final String tombName = _tombstoneNameFor(parsed.pairKey);
      final String clearedName = _clearedNameFor(parsed.pairKey);
      final bool tombPresent = vault.containsKey(tombName);
      final bool clearedPresent = vault.containsKey(clearedName);
      final Object? rawTombStamp = _decodeMap(vault[tombName])?['tomb_stamp'];
      final Map<String, Object?>? cleared = _decodeMap(vault[clearedName]);
      final Object? rawClearedStamp = cleared?['cleared_stamp'];
      final Object? rawClearedKind = cleared?['cleared_kind'];
      fields['tomb_stamp'] = !tombPresent
          ? null
          : rawTombStamp is int
          ? rawTombStamp
          : updatedAt[tombName]?.millisecondsSinceEpoch;
      fields['cleared_stamp'] = rawClearedStamp is int
          ? rawClearedStamp
          : null;
      fields['cleared_kind'] =
          (rawClearedKind == 'real' ||
              rawClearedKind == 'migrationFence')
          ? rawClearedKind
          : null;
      fields['pair_known'] = tombPresent || clearedPresent;
    }
    return SecretDetail(
      name: name,
      structured: true,
      fields: fields,
      passwordSet: decoded['key'] is String &&
          (decoded['key'] as String).isNotEmpty,
    );
  }

  @override
  Future<SecretEntry> putSecret({
    required String name,
    required String value,
    List<String>? agentIds,
    bool keepSensitiveFields = false,
    int? validityDays,
    bool validityTouched = false,
  }) async {
    if (down || failPutNames.contains(name)) {
      throw Exception('hub down');
    }
    putCalls++;
    final parsed = _parseConnectorName(name);
    // 连接器写先 backfill 再处理本次写 (C4): 新身份不被
    // fence 抢跑, PUT 后 ensure 的是 known-null marker。
    if (parsed != null) _maybeBackfill(force: true);
    serverNow = serverNow.add(const Duration(seconds: 1));
    updatedAt[name] = serverNow;
    if (parsed != null && parsed.kind == 'tombstone') {
      final Map<String, Object?>? map = _decodeMap(value);
      if (map != null && map['deleted'] == false) {
        // PUT tombstone deleted=false 同 fold (C1): 入参
        // cleared_stamp 参与 max, 墓碑行删, 列表无此行。
        final Object? inputStamp = map['cleared_stamp'];
        if (inputStamp is int) {
          _raiseCleared(parsed.pairKey, inputStamp, 'real', map);
        }
        if (vault.containsKey(name)) {
          _foldTombstone(parsed.pairKey);
        } else {
          _ensureClearedMarker(parsed.pairKey, map);
          updatedAt.remove(name);
        }
      } else if (map != null) {
        // 服务端赋戳: tomb_stamp = 行 updated_at ms,
        // version 同步为 tomb_stamp, 客户端入参戳不采信。
        // (真实服务端为 max(now, eff+1); fake 每 PUT 推进
        // 1 秒, 连续写天然严格递增, 口径见文末差异。)
        final int stamp = serverNow.millisecondsSinceEpoch;
        map['deleted'] = true;
        map['tomb_stamp'] = stamp;
        map['version'] = stamp;
        vault[name] = jsonEncode(map);
        _ensureClearedMarker(parsed.pairKey, map);
      } else {
        vault[name] = value;
        _ensureClearedMarker(parsed.pairKey, null);
      }
    } else if (parsed != null && parsed.kind == 'credential') {
      vault[name] = value;
      _ensureClearedMarker(parsed.pairKey, _decodeMap(value));
    } else {
      // 普通密钥与直写 cleared 原样存: 直写 cleared 非客户端
      // 路径, fake 不镜像服务端单调拒绝 (差异见文末)。
      vault[name] = value;
    }
    onPut?.call(name);
    if (agentIds != null) grants[name] = agentIds;
    return SecretEntry(name: name, agentIds: grants[name] ?? const <String>[]);
  }

  @override
  Future<void> deleteSecret(String name) async {
    if (down || failDeleteNames.contains(name)) {
      // 镜像真实 ApiClient: 非 404 错误带状态码 (B-DELETE-RETRY-R5)。
      throw ApiException.fromStatusCode(statusCode: 500);
    }
    final parsed = _parseConnectorName(name);
    if (parsed != null) _maybeBackfill(force: true);
    if (parsed != null && parsed.kind == 'cleared') {
      // cleared 行禁删 (C1): 水位记录服务端管理, 拒绝删除,
      // 不冒充 404 不存在。
      throw ApiException.fromStatusCode(statusCode: 409);
    }
    if (parsed != null && parsed.kind == 'tombstone') {
      if (!vault.containsKey(name)) {
        throw ApiException.fromStatusCode(statusCode: 404);
      }
      // DELETE 墓碑 fold 化 (C1): 旧客户端裸删也留水位。
      _foldTombstone(parsed.pairKey);
      return;
    }
    if (vault.remove(name) == null) {
      throw ApiException.fromStatusCode(statusCode: 404);
    }
    grants.remove(name);
    updatedAt.remove(name);
    expiredNames.remove(name);
  }
}

ThirdPartyConnectorStore _store(_MemorySecretStore secrets, _FakeApi api) {
  return ThirdPartyConnectorStore(
    secrets: secrets,
    cloudSync: ConnectorCloudSync(api),
  );
}

void _seedLocal(
  _MemorySecretStore secrets, {
  String connector = 'github',
  String accountId = 'a1',
  String key = 'tok-old',
  String? label = 'me',
  String? stableId,
  String at = '2026-12-19T00:00:00.000',
  List<String> identities = const <String>[],
  String? cloudFingerprint,
}) {
  secrets.data['third_party_connector.$connector.accounts'] = jsonEncode(
    <Map<String, Object?>>[
      <String, Object?>{
        'id': accountId,
        if (label != null) 'label': label,
        if (stableId != null) 'stableId': stableId,
        if (identities.isNotEmpty) 'identities': identities,
        if (cloudFingerprint != null)
          'cloudFingerprint': cloudFingerprint,
        'at': at,
      },
    ],
  );
  secrets.data['third_party_connector.$connector.account.$accountId.key'] =
      key;
}

/// #342 迁移 fixture: 直种 cleared known-null marker, 模拟
/// 服务端已知的身份 (ensure-on-put 已建 marker, 凭据良性
/// 缺席)。无 marker 的纯本机身份 pair absent 未知, list
/// 零 Push 降级, 须显式保存救回 (行为变更 3), 不再靠
/// list 首推; 旧测试靠首推建云条目的前置改由此模拟新世界。
void _seedKnownNullMarker(
  _FakeApi api, {
  String connector = 'github',
  String accountId = 'a1',
  String? stableId,
  List<String> identities = const <String>[],
}) {
  api.vault[ConnectorCloudSync.clearedName(connector, accountId)] =
      jsonEncode(<String, Object?>{
    'cleared_stamp': null,
    'cleared_kind': null,
    if (stableId != null) 'stable_id': stableId,
    if (identities.isNotEmpty) 'identities': identities.join('\n'),
  });
}

Future<ThirdPartyConnection> _github(ThirdPartyConnectorStore store) async {
  final List<ThirdPartyConnection> list = await store.listConnections();
  return list.firstWhere((ThirdPartyConnection c) => c.def.id == 'github');
}
