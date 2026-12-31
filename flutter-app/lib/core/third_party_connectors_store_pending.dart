part of 'third_party_connectors.dart';

/// 身份命中 (B-IDENTITY-R2): 排他命名空间冲突否决优先于
/// 一切命中 (含 accountId 相同): 双方排他身份 (stable:/
/// youtube-channel:) 都有且不相交 = 不同账号, 邮箱等非排他
/// 相交不得越过, 否则同邮箱不同频道 A 的密钥会写进 B 的
/// 云端条目、A 墓碑误杀 B、去重误删 B。与本机去重共用
/// _identityNamespacesConflict 同一裁决; match/墓碑/去重/
/// 认领四处共用本函数。无冲突时: accountId 相同, 或
/// stableId 双方都有且相同, 或 identities 相交。
bool _sameCloudIdentity({
  required String accountId,
  required String? stableId,
  required List<String> identities,
  required String otherAccountId,
  required String? otherStableId,
  required List<String> otherIdentities,
}) {
  final List<String> mine = <String>[
    ...identities,
    if (stableId != null) 'stable:$stableId',
  ];
  final List<String> other = <String>[
    ...otherIdentities,
    if (otherStableId != null) 'stable:$otherStableId',
  ];
  if (_identityNamespacesConflict(mine, other)) return false;
  if (accountId.isNotEmpty && accountId == otherAccountId) return true;
  if (stableId != null && otherStableId != null && stableId == otherStableId) {
    return true;
  }
  return identities.toSet().intersection(otherIdentities.toSet()).isNotEmpty;
}

const String _pendingDeletesKey =
    'third_party_connector.pending_cloud_deletes';

const Map<String, Object?> _pendingCorruptEntry =
    <String, Object?>{
  'connectorId': '*',
  'accountId': '*',
  'corrupt': true,
};

/// qid 解析: 新条目 int; 遗留 'micros-seq' 解析 micros*1000+seq;
/// 'q1' 类解析尾数; 纯数字串解析自身; 无 qid/不可解析遗留条目用
/// 整条 JSON 哈希合成负数 (同条目跨重读稳定, 供 raw qid 集比对与
/// 合并写结算, 不落盘)。
int _parseQid(Map<String, Object?> m) {
  final Object? raw = m['qid'];
  if (raw is int) return raw;
  if (raw is String) {
    final String s = raw.trim();
    final RegExpMatch? microsSeq =
        RegExp(r'^(\d+)-(\d+)$').firstMatch(s);
    if (microsSeq != null) {
      final int? micros = int.tryParse(microsSeq.group(1)!);
      final int? seq = int.tryParse(microsSeq.group(2)!);
      if (micros != null && seq != null) return micros * 1000 + seq;
    }
    final RegExpMatch? tail = RegExp(r'(\d+)$').firstMatch(s);
    if (tail != null) {
      final int? value = int.tryParse(tail.group(1)!);
      if (value != null) return value;
    }
  }
  return -((jsonEncode(m).hashCode & 0x3fffffff) + 1);
}

_IntentEntry _parseIntentEntry(Map<String, Object?> m) {
  final Object? observed = m['observedTombStamp'];
  return _IntentEntry(
    raw: m,
    qid: _parseQid(m),
    // kind 缺省/未知按 delete 读 (遗留条目形状, 安全侧)。
    kind: m['kind'] == 'repush' ? 'repush' : 'delete',
    connectorId: m['connectorId'] as String,
    accountId: m['accountId'] as String,
    label: m['label'] is String ? m['label'] as String : null,
    stableId: m['stableId'] is String ? m['stableId'] as String : null,
    identities: cleanThirdPartyIdentities(m['identities']),
    targetFingerprint: m['targetFingerprint'] is String
        ? m['targetFingerprint'] as String
        : null,
    observedTombStamp: observed is int
        ? observed
        : (observed is num ? observed.toInt() : null),
    origin: m['origin'] is String ? m['origin'] as String : null,
    corrupt: m['corrupt'] == true,
  );
}

/// IdentityFields 适配单点: stableId 单独字段, identities 传排序后
/// 原始全集 (不含 stable: 派生, 全队一致), channel/email 从
/// identities 抽 youtube-channel:/email: 首条。
IdentityFields _identityFields(
  String? stableId,
  List<String> identities,
) {
  final List<String> sorted = <String>[...identities]..sort();
  String? channel;
  String? email;
  for (final String e in sorted) {
    if (channel == null && e.startsWith('youtube-channel:')) {
      channel = e.substring('youtube-channel:'.length);
    }
    if (email == null && e.startsWith('email:')) {
      email = e.substring('email:'.length);
    }
  }
  return IdentityFields(
    stableId: stableId,
    channel: channel,
    email: email,
    identities: sorted,
  );
}

SyncIntent _toSyncIntent(_IntentEntry e) {
  return SyncIntent(
    kind: e.kind == 'repush' ? IntentKind.repush : IntentKind.delete,
    qid: e.qid,
    identity: _identityFields(e.stableId, e.identities),
    targetFingerprint: e.targetFingerprint,
    observedTombStamp: e.observedTombStamp,
    // 遗留 repush 无 origin: 传 null, 管线按 recovery 读 (安全侧)。
    origin: e.origin == 'explicitSave'
        ? RepushOrigin.explicitSave
        : (e.origin == 'recovery' ? RepushOrigin.recovery : null),
  );
}

bool _entryMatchesCluster(_IntentEntry e, _Cluster c) {
  if (e.corrupt || e.connectorId != c.def.id || e.accountId == '*') {
    return false;
  }
  return _sameCloudIdentity(
    accountId: c.accountId,
    stableId: c.stableId,
    identities: c.identities,
    otherAccountId: e.accountId,
    otherStableId: e.stableId,
    otherIdentities: e.identities,
  );
}

TombstonePair _pairOf(CloudConnectorTombstone t) {
  return TombstonePair(
    tombStamp: t.tombStamp,
    clearedStamp: t.clearedStamp,
    clearedKind: t.clearedKind == 'real'
        ? ClearedKind.real
        : (t.clearedKind == 'migrationFence'
            ? ClearedKind.migrationFence
            : null),
    pairKnown: t.pairKnown,
  );
}

mixin _ThirdPartyStorePending on _ThirdPartyConnectorStoreCore {
  // 本地待删队列 (B-RESURRECT-R2 c/d): Hub 宕机或墓碑 PUT
  // 失败时删除意图落本机, 快照恢复时刷; 刷完前 UI 标待同步。
  // accountId='*' = 批量断开时云端独有条目未知, 刷时展开
  // (本机仍有同 id 条目 = 已重连, 跳过不误杀)。

  // 队列 JSON 损坏不静默丢弃: 以 corrupt 哨兵条目保留,
  // UI 标待同步, 刷队列时原样留存不执行 (不知删谁不乱删)。

  // 待删队列读-改-写串行化 (B-DELETE-R4): 入队/取消与刷队列
  // 尾部合并写共用一条 Future 链, 重读->写之间不被本进程
  // 另一路入队/取消插队覆盖。刷队列主体不持锁 (期间入队/
  // 取消照常落盘, 靠合并写与逐条在队重查收敛)。
  Future<void> _pendingQueueTail = Future<void>.value();

  Future<T> _withPendingQueueLock<T>(Future<T> Function() fn) {
    final Future<T> run = _pendingQueueTail.then((_) => fn());
    _pendingQueueTail = run.then((_) {}, onError: (_) {});
    return run;
  }

  @override
  Future<List<Map<String, Object?>>> _readPendingDeletes() async {
    final String? raw = await _secrets.read(_pendingDeletesKey);
    if (raw == null || raw.trim().isEmpty) return <Map<String, Object?>>[];
    try {
      final Object? decoded = jsonDecode(raw);
      if (decoded is! List) {
        return <Map<String, Object?>>[
          Map<String, Object?>.of(_pendingCorruptEntry),
        ];
      }
      final List<Map<String, Object?>> queue = decoded
          .whereType<Map>()
          .map((Map<dynamic, dynamic> m) => m.map(
                (dynamic k, dynamic v) =>
                    MapEntry<String, Object?>(k.toString(), v),
              ))
          .where((Map<String, Object?> m) =>
              m['connectorId'] is String && m['accountId'] is String)
          .toList();
      // 条目形状坏到被过滤且原队列非空 = 损坏, 同样标哨兵。
      if (queue.isEmpty && decoded.isNotEmpty) {
        return <Map<String, Object?>>[
          Map<String, Object?>.of(_pendingCorruptEntry),
        ];
      }
      return queue;
    } catch (_) {
      return <Map<String, Object?>>[
        Map<String, Object?>.of(_pendingCorruptEntry),
      ];
    }
  }

  // ---------------------------------------------------------------------
  // #342 硬化: 五路径切单一管线。采集 (三读) + 身份聚类在本层,
  // 裁决只走 connector_sync_pipeline.adjudicate, 本层只执行动作清单、
  // 执行前重查、fallback 落盘与展示映射, 不自带裁决分支。
  // 删表: _flushPendingDeletes / repushIfReconnected (含 tombstoneThreat /
  // addRepushIntent / stillQueued) 裁决代码删除, 语义由管线 A3/A5 +
  // 执行器承接; _cancelPendingDeletesFor / _enqueuePendingDelete /
  // _enqueuePendingRepush / _clearPendingRepushFor / _clearPendingRepush
  // 改为下方意图登记/清除原语 (带上下文), 不再各自裁决。
  // ---------------------------------------------------------------------

  /// 计数日志 (无密钥值、无身份值): tombstoneAmbiguous /
  /// supersededByNewIntent / identityChanged / persistenceError /
  /// retainOrphanForRetry。文件现行无日志设施, 用 debugPrint。
  final Map<String, int> _syncCounters = <String, int>{};

  @override
  void _countSync(String name) {
    final int next = (_syncCounters[name] ?? 0) + 1;
    _syncCounters[name] = next;
    debugPrint('[connector-sync] counter $name=$next');
  }





  Future<void> _writePendingDeletes(
    List<Map<String, Object?>> queue,
  ) async {
    if (queue.isEmpty) {
      await _secrets.delete(_pendingDeletesKey);
    } else {
      await _secrets.write(_pendingDeletesKey, jsonEncode(queue));
    }
  }


  /// 意图登记原语 (取代 _enqueuePendingDelete/_enqueuePendingRepush):
  /// 锁内重读, 先过 canRegisterNewIntent 复核 (期望外新增意图不登记,
  /// 断开胜, 记 supersededByNewIntent), 同上下文已存在不重复堆积,
  /// qid 锁内单调分配 max(队列现存解析值, nowMicros)+1。
  /// 返回新/已有 qid; 复核不过返回 null。
  @override
  Future<int?> _registerIntentDraft({
    required _Cluster cluster,
    required IntentDraft draft,
    required Set<int> expectedQids,
  }) {
    return _withPendingQueueLock(() async {
      final List<Map<String, Object?>> queue =
          await _readPendingDeletes();
      final List<_IntentEntry> entries =
          queue.map(_parseIntentEntry).toList();
      final Set<int> current = <int>{};
      for (final _IntentEntry e in entries) {
        if (e.corrupt || e.connectorId != cluster.def.id) continue;
        if (e.accountId == '*') {
          // 快照后新出现的通配断开同样算期望外新增。
          if (!cluster.wildcardQids.contains(e.qid)) current.add(e.qid);
        } else if (_entryMatchesCluster(e, cluster)) {
          current.add(e.qid);
        }
      }
      if (!canRegisterNewIntent(
        expectedRawIntentQids: expectedQids,
        currentRawIntentQids: current,
      )) {
        _countSync('supersededByNewIntent');
        return null;
      }
      final String kindName =
          draft.kind == IntentKind.repush ? 'repush' : 'delete';
      for (final _IntentEntry e in entries) {
        if (e.kind == kindName &&
            _entryMatchesCluster(e, cluster) &&
            e.targetFingerprint == draft.targetFingerprint &&
            e.observedTombStamp == draft.observedTombStamp &&
            e.origin == draft.origin?.name) {
          return e.qid;
        }
      }
      int maxQid = DateTime.now().microsecondsSinceEpoch;
      for (final _IntentEntry e in entries) {
        if (e.qid > maxQid) maxQid = e.qid;
      }
      final int qid = maxQid + 1;
      queue.add(<String, Object?>{
        'qid': qid,
        'kind': kindName,
        'connectorId': cluster.def.id,
        'accountId': cluster.accountId,
        if (cluster.label != null) 'label': cluster.label,
        if (cluster.stableId != null) 'stableId': cluster.stableId,
        if (cluster.identities.isNotEmpty)
          'identities': cluster.identities,
        if (draft.targetFingerprint != null)
          'targetFingerprint': draft.targetFingerprint,
        if (draft.observedTombStamp != null)
          'observedTombStamp': draft.observedTombStamp,
        if (draft.origin != null) 'origin': draft.origin!.name,
      });
      await _writePendingDeletes(queue);
      return qid;
    });
  }

  /// 意图清除原语 (SetIntent(null) 落盘): 锁内合并写, 只结算快照
  /// qid 集, 期间入队的新条目原样保留 (B-DELETE-R4 语义保留)。
  @override
  Future<void> _clearIntentQids(String connectorId, Set<int> qids) {
    if (qids.isEmpty) return Future<void>.value();
    return _withPendingQueueLock(() async {
      final List<Map<String, Object?>> queue =
          await _readPendingDeletes();
      final int before = queue.length;
      queue.removeWhere((Map<String, Object?> m) {
        final _IntentEntry e = _parseIntentEntry(m);
        return !e.corrupt &&
            e.connectorId == connectorId &&
            qids.contains(e.qid);
      });
      if (queue.length != before) await _writePendingDeletes(queue);
    });
  }

  /// 手势取代原语 (取代 _cancelPendingDeletesFor /
  /// _clearPendingRepushFor): 保存手势清同身份 delete 意图, 断开
  /// 手势清同身份 repush 意图; 通配与 corrupt 不动。kind 为 null
  /// 时清该家全部该 kind 意图 (批量断开)。
  @override
  Future<void> _supersedeIntents({
    required String connectorId,
    required String kind,
    String? accountId,
    String? stableId,
    List<String> identities = const <String>[],
  }) {
    return _withPendingQueueLock(() async {
      final List<Map<String, Object?>> queue =
          await _readPendingDeletes();
      final int before = queue.length;
      queue.removeWhere((Map<String, Object?> m) {
        final _IntentEntry e = _parseIntentEntry(m);
        if (e.corrupt ||
            e.connectorId != connectorId ||
            e.kind != kind ||
            e.accountId == '*') {
          return false;
        }
        if (accountId == null) return true;
        return _sameCloudIdentity(
          accountId: accountId,
          stableId: stableId,
          identities: identities,
          otherAccountId: e.accountId,
          otherStableId: e.stableId,
          otherIdentities: e.identities,
        );
      });
      if (queue.length != before) await _writePendingDeletes(queue);
    });
  }

  /// 离线批量断开通配意图登记 (遗留形状 {accountId:'*'},
  /// target=null, 恢复后按 R-LEGACY 展开规则展开)。
  @override
  Future<void> _registerWildcardDelete(String connectorId) {
    return _withPendingQueueLock(() async {
      final List<Map<String, Object?>> queue =
          await _readPendingDeletes();
      final List<_IntentEntry> entries =
          queue.map(_parseIntentEntry).toList();
      final bool exists = entries.any((_IntentEntry e) =>
          !e.corrupt &&
          e.connectorId == connectorId &&
          e.accountId == '*' &&
          e.kind == 'delete');
      if (exists) return;
      int maxQid = DateTime.now().microsecondsSinceEpoch;
      for (final _IntentEntry e in entries) {
        if (e.qid > maxQid) maxQid = e.qid;
      }
      queue.add(<String, Object?>{
        'qid': maxQid + 1,
        'kind': 'delete',
        'connectorId': connectorId,
        'accountId': '*',
      });
      await _writePendingDeletes(queue);
    });
  }
}

/// 队列意图条目解析形 (#342 新结构): {qid:int(新)/string(遗留),
/// kind:'delete'|'repush'(缺省 delete 遗留), connectorId,
/// accountId, label?, stableId?, identities?, targetFingerprint?,
/// observedTombStamp?, origin?}。
class _IntentEntry {
  const _IntentEntry({
    required this.raw,
    required this.qid,
    required this.kind,
    required this.connectorId,
    required this.accountId,
    required this.label,
    required this.stableId,
    required this.identities,
    required this.targetFingerprint,
    required this.observedTombStamp,
    required this.origin,
    required this.corrupt,
  });

  final Map<String, Object?> raw;
  final int qid;
  final String kind;
  final String connectorId;
  final String accountId;
  final String? label;
  final String? stableId;
  final List<String> identities;
  final String? targetFingerprint;
  final int? observedTombStamp;
  final String? origin;
  final bool corrupt;
}

/// 单身份采集簇: local/cloud/墓碑对/intent 对齐结果, 供
/// adjudicate 输入与执行器上下文 (登记身份字段/展示映射)。
class _Cluster {
  _Cluster({
    required this.def,
    required this.cloudOk,
    required this.corrupt,
    required this.wildcardQids,
  });

  final ThirdPartyConnectorDef def;
  final bool cloudOk;
  final bool corrupt;
  final Set<int> wildcardQids;
  final List<({String id, String? stable, List<String> ids})> members =
      <({String id, String? stable, List<String> ids})>[];
  ThirdPartyAccount? localAccount;
  String? localKey;
  final List<ThirdPartyAccount> extraLocals = <ThirdPartyAccount>[];
  CloudConnectorAccount? cloud;
  final List<CloudConnectorAccount> orphanClouds =
      <CloudConnectorAccount>[];
  final List<CloudConnectorTombstone> pairRecords =
      <CloudConnectorTombstone>[];
  final List<_IntentEntry> rawEntries = <_IntentEntry>[];
  final List<SyncIntent> rawIntents = <SyncIntent>[];
  final Set<int> fromWildcardQids = <int>{};
  String? syntheticAccountId;
  String? syntheticLabel;
  String? syntheticStableId;
  List<String> syntheticIdentities = const <String>[];

  String accountId = '';
  String? label;
  String? stableId;
  List<String> identities = const <String>[];
  IdentityFields identityFields = const IdentityFields();
  TombstonePair pair = const TombstonePair.knownEmpty();
  String? pairAccountId;
  final Map<String, TombstonePair> pairByAccountId =
      <String, TombstonePair>{};

  void finalize() {
    for (final CloudConnectorTombstone t in pairRecords) {
      pairByAccountId[t.accountId] =
          _pairOf(t);
    }
    if (pairRecords.isNotEmpty) {
      final List<CloudConnectorTombstone> sorted =
          <CloudConnectorTombstone>[...pairRecords]
            ..sort((CloudConnectorTombstone x, CloudConnectorTombstone y) {
              // eff 最大对; pairKnown=false 未知对排最前 (安全侧)。
              if (x.pairKnown != y.pairKnown) {
                return x.pairKnown ? 1 : -1;
              }
              return (y.eff ?? -1).compareTo(x.eff ?? -1);
            });
      pair = _pairOf(sorted.first);
      pairAccountId = sorted.first.accountId;
    } else if (cloudOk) {
      // 云快照在场但该身份无墓碑对记录: pairKnown=false 未知
      // (双记录皆 absent), 不读作 known-empty。仅本机/意图簇
      // 且云端从未见过该身份时同样未知, 管线 C2 守卫承接;
      // 显式保存 A2 不受守卫挡。
      pair = const TombstonePair.absent();
    }
    final ThirdPartyAccount? local = localAccount;
    final CloudConnectorAccount? cloudAccount = cloud;
    accountId = syntheticAccountId ??
        local?.accountId ??
        cloudAccount?.accountId ??
        pairAccountId ??
        (rawEntries.isNotEmpty
            ? rawEntries.first.accountId
            : (members.isNotEmpty ? members.first.id : ''));
    if (local != null) {
      label = local.accountLabel;
      stableId = local.stableId;
      identities = local.identities;
    } else if (cloudAccount != null) {
      label = cloudAccount.label;
      stableId = cloudAccount.stableId;
      identities = cloudAccount.identities;
    } else if (pairRecords.isNotEmpty) {
      final CloudConnectorTombstone t = pairRecords.firstWhere(
        (CloudConnectorTombstone e) => e.accountId == pairAccountId,
        orElse: () => pairRecords.first,
      );
      label = t.label;
      stableId = t.stableId;
      identities = t.identities;
    } else if (rawEntries.isNotEmpty) {
      label = rawEntries.first.label;
      stableId = rawEntries.first.stableId;
      identities = rawEntries.first.identities;
    } else {
      label = syntheticLabel;
      stableId = syntheticStableId;
      identities = syntheticIdentities;
    }
    identityFields =
        _identityFields(stableId, identities);
    for (final _IntentEntry e in rawEntries) {
      rawIntents.add(_toSyncIntent(e));
    }
  }

  AccountInput toInput(ExplicitAction? explicit) {
    final ThirdPartyAccount? local = localAccount;
    LocalEntry? localEntry;
    if (local != null && localKey != null && localKey!.isNotEmpty) {
      localEntry = LocalEntry(
        identity: _identityFields(
          local.stableId,
          local.identities,
        ),
        accountId: local.accountId,
        fingerprint: ConnectorCloudSync.fingerprintOf(localKey!),
        cloudFingerprint: local.cloudFingerprint,
      );
    }
    CloudEntry? cloudEntry;
    final CloudConnectorAccount? c = cloud;
    if (c != null && cloudOk) {
      cloudEntry = CloudEntry(
        identity: _identityFields(
          c.stableId,
          c.identities,
        ),
        accountId: c.accountId,
        fingerprint: c.fingerprint ?? '',
        serverStamp: c.version,
        expired: c.expired,
        hasGrant: c.agentIds.isNotEmpty,
        badShape:
            !c.usable && !c.expired && c.agentIds.isNotEmpty,
      );
    }
    return AccountInput(
      identity: identityFields,
      local: localEntry,
      cloud: cloudEntry,
      tombstonePair: pair,
      rawIntents: rawIntents,
      explicit: explicit,
      cloudOk: cloudOk,
    );
  }
}

/// 执行器一轮结果 (展示映射与手势入口共用)。
class _ExecOutcome {
  const _ExecOutcome({
    required this.cluster,
    required this.displays,
    required this.deletedLocal,
    required this.cloudDeleted,
    required this.allOk,
    required this.identityChanged,
    required this.baseline,
    required this.cell,
  });

  final _Cluster cluster;
  final List<DisplayAction> displays;
  final bool deletedLocal;
  final bool cloudDeleted;
  final bool allOk;
  final bool identityChanged;
  final String? baseline;
  final String cell;
}


