part of 'connector_sync_pipeline.dart';

// ---------------------------------------------------------------------------
// 内部构造助手 (fallback 声明逐行对应 N4 表 + S2/S3-1)
// ---------------------------------------------------------------------------

FallbackDeclaration _registerFallback(IntentDraft draft, String code) =>
    FallbackDeclaration(
      kind: FallbackKind.registerDraft,
      code: code,
      draft: draft,
    );

FallbackDeclaration _retainFallback(String code) => FallbackDeclaration(
      kind: FallbackKind.retainIntentVerbatim,
      code: code,
    );

FallbackDeclaration _retryFallback(String code) => FallbackDeclaration(
      kind: FallbackKind.retryNextRoundNoIntent,
      code: code,
    );

IntentDraft _deleteDraft(IdentityFields identity, String? target) =>
    IntentDraft(
      kind: IntentKind.delete,
      identity: identity,
      targetFingerprint: target,
    );

IntentDraft _repushDraft(
  IdentityFields identity,
  RepushOrigin origin,
  ServerStamp? observed,
) =>
    IntentDraft(
      kind: IntentKind.repush,
      identity: identity,
      observedTombStamp: observed,
      origin: origin,
    );

SyncAction _pushAction(
  AccountInput input,
  String cell,
  PushSource source,
  FallbackDeclaration fallback,
) =>
    SyncAction(
      kind: WriteActionKind.pushCredential,
      identity: input.identity,
      cell: cell,
      fallback: fallback,
      pushSource: source,
    );

SyncAction _clearTombstoneAction(AccountInput input, String cell) =>
    SyncAction(
      kind: WriteActionKind.clearTombstone,
      identity: input.identity,
      cell: cell,
      // N4: Clear 失败无意图登记, 墓碑保留, 下一轮保留格重输出; fold 语义 v1.4。
      fallback: _retryFallback('N4:clearTombstone'),
    );

SyncAction _deleteLocalAction(
  AccountInput input,
  String cell,
  FallbackDeclaration fallback, {
  bool unconditional = false,
  Set<WriteActionKind> requiresSuccessOf = const <WriteActionKind>{},
}) =>
    SyncAction(
      kind: WriteActionKind.deleteLocal,
      identity: input.identity,
      cell: cell,
      fallback: fallback,
      unconditional: unconditional,
      requiresSuccessOf: requiresSuccessOf,
    );

SyncAction _setBaselineAction(
  AccountInput input,
  String cell,
  String fingerprint, {
  Set<WriteActionKind> requiresSuccessOf = const <WriteActionKind>{},
}) =>
    SyncAction(
      kind: WriteActionKind.setBaseline,
      identity: input.identity,
      cell: cell,
      // N4: SetBaseline 失败基线保持旧值, 无新意图, 下一轮相等格重输出。
      fallback: _retryFallback('N4:setBaseline'),
      baselineFingerprint: fingerprint,
      requiresSuccessOf: requiresSuccessOf,
    );

SyncAction _setIntentAction(
  AccountInput input,
  String cell,
  IntentDraft? draft, {
  Set<WriteActionKind> requiresSuccessOf = const <WriteActionKind>{},
}) =>
    SyncAction(
      kind: WriteActionKind.setIntent,
      identity: input.identity,
      cell: cell,
      // N4: SetIntent 落盘失败报持久化错误并计数, 不静默吞错。
      fallback: const FallbackDeclaration(
        kind: FallbackKind.reportPersistenceError,
        code: 'N4:setIntent',
      ),
      intentDraft: draft,
      requiresSuccessOf: requiresSuccessOf,
    );

DisplayAction _degraded(AccountInput input, DegradedReason reason) =>
    DisplayAction(
      kind: DisplayKind.keepLocalDegraded,
      identity: input.identity,
      reason: reason,
    );

DisplayAction _normal(AccountInput input) => DisplayAction(
      kind: DisplayKind.normal,
      identity: input.identity,
    );

DisplayAction _cloudOnly(AccountInput input, DegradedReason? reason) =>
    DisplayAction(
      kind: DisplayKind.cloudOnly,
      identity: input.identity,
      reason: reason,
    );

int _actionRank(WriteActionKind kind) {
  switch (kind) {
    case WriteActionKind.pushCredential:
    case WriteActionKind.clearTombstone:
    case WriteActionKind.writeTombstoneAndDeleteCredential:
    case WriteActionKind.writeTombstoneOnly:
    case WriteActionKind.deleteCredentialOnly:
      return 0; // 云写
    case WriteActionKind.deleteLocal:
      return 1;
    case WriteActionKind.setBaseline:
      return 2;
    case WriteActionKind.setIntent:
      return 3;
  }
}

/// N4 顺序钉死: 云写 -> DeleteLocal -> SetBaseline -> SetIntent (稳定排序)。
List<SyncAction> _ordered(List<SyncAction> writes) {
  final indexed = <MapEntry<int, SyncAction>>[
    for (var i = 0; i < writes.length; i++) MapEntry(i, writes[i]),
  ];
  indexed.sort((a, b) {
    final rank = _actionRank(a.value.kind).compareTo(_actionRank(b.value.kind));
    return rank != 0 ? rank : a.key.compareTo(b.key);
  });
  return indexed.map((entry) => entry.value).toList(growable: false);
}

AdjudicationResult _result(
  String cell,
  List<SyncAction> writes,
  List<DisplayAction> displays, {
  SyncIntent? normalizedIntent,
  int droppedIntentCount = 0,
  bool duplicateQidConflict = false,
  bool countTombstoneAmbiguous = false,
}) =>
    AdjudicationResult(
      cell: cell,
      writes: _ordered(writes),
      displays: displays,
      normalizedIntent: normalizedIntent,
      droppedIntentCount: droppedIntentCount,
      duplicateQidConflict: duplicateQidConflict,
      countTombstoneAmbiguous: countTombstoneAmbiguous,
    );

/// 真实压制证据 (eff 未知时仍可判死): 现戳压制或 real 水位压制 (v1.4 格 9/11/12)。
/// migrationFence 水位不是真实压制, 不在此列。
bool _realSuppression(TombstonePair pair, CloudEntry? cloud) {
  final tomb = pair.tombStamp;
  if (tomb != null && tombstoneSuppresses(tomb, cloud)) return true;
  final cleared = pair.clearedStamp;
  if (pair.clearedKind == ClearedKind.real &&
      cleared != null &&
      tombstoneSuppresses(cleared, cloud)) {
    return true;
  }
  return false;
}

/// 已证实的压制: eff 已知按 eff 判 (v1.4 单点), eff 未知只认真实压制证据。
bool _provenSuppression(AccountInput input) {
  final pair = input.tombstonePair;
  if (pair.effKnown) {
    return tombstoneSuppresses(effTombStamp(pair), input.cloud);
  }
  return _realSuppression(pair, input.cloud);
}

/// 保留格 ClearTombstone 输出条件 (N5 + v1.4): cloud 非空、eff 非空、
/// credStamp >= eff 才输出 (等戳凭据胜); 现戳在场或 fence 待 fold 转 real 时输出,
/// 已 fold 的 real 水位 (现戳空) 不重复输出。执行为 fold 原子写 (v1.4)。
bool _shouldClearTombstone(AccountInput input) {
  final cloud = input.cloud;
  if (cloud == null) return false;
  final eff = effTombStamp(input.tombstonePair);
  if (eff == null) return false;
  if (cloud.serverStamp < eff) return false;
  return input.tombstonePair.tombStamp != null ||
      input.tombstonePair.clearedKind == ClearedKind.migrationFence;
}

List<SyncAction> _maybeClear(AccountInput input, String cell) =>
    _shouldClearTombstone(input)
        ? <SyncAction>[_clearTombstoneAction(input, cell)]
        : const <SyncAction>[];
