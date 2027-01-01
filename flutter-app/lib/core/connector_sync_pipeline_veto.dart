part of 'connector_sync_pipeline.dart';

/// §2 去重孤儿清理动作 (对齐层产生, 进同一动作清单统一结算):
/// 只删云凭据不写墓碑, 失败保留清单重试不登记意图 (N4 孤儿行)。
SyncAction orphanCleanupAction(IdentityFields identity) => SyncAction(
      kind: WriteActionKind.deleteCredentialOnly,
      identity: identity,
      cell: 'orphan-cleanup',
      fallback: const FallbackDeclaration(
        kind: FallbackKind.retainOrphanForRetry,
        code: 'N4:deleteCredentialOnly-orphan',
      ),
    );

/// §3.4 ClearTombstone 成功后凭据已消失的补墓碑动作:
/// 只写墓碑, 失败登记 delete target=null 作重试载体 (N4/S3-1 统一口径)。
SyncAction writeTombstoneOnlyAfterClearAction(IdentityFields identity) =>
    SyncAction(
      kind: WriteActionKind.writeTombstoneOnly,
      identity: identity,
      cell: 'clear-aftermath',
      fallback: _registerFallback(
        _deleteDraft(identity, null),
        'N4:writeTombstoneOnly-afterClear',
      ),
    );

// ---------------------------------------------------------------------------
// 执行前重查否决谓词 (N2 本机 i/ii/iii + M1 云端 iv/v/vi/vii, 纯比较)
// ---------------------------------------------------------------------------

enum VetoReason {
  /// (i) 本机条目存在性或指纹变化。
  localExistenceOrFingerprintChanged,

  /// (ii) 该身份原始 qid 集变化 (期望外新增/消失)。
  rawQidSetChanged,

  /// (iii) 本机条目身份字段变化。
  identityFieldsChanged,

  /// (iv) 云凭据存在性变化。
  cloudExistenceChanged,

  /// (v) 云凭据指纹变化。
  cloudFingerprintChanged,

  /// (vi) 云详情重读失败/分量缺失 (含 cloudOk 翻转、撕裂对读)。
  cloudRereadFailed,

  /// (vii) 墓碑对逐分量变化 (tombStamp/clearedStamp/clearedKind/pairKnown)。
  tombstonePairChanged,
}

/// 执行前本机重读快照 (只读本机条目与队列, N2)。
class LocalRecheck {
  const LocalRecheck({this.local, this.rawIntentQids = const <int>{}});

  final LocalEntry? local;
  final Set<int> rawIntentQids;
}

/// 执行前云详情重读三元组 (凭据存在性+fp+墓碑对, M1-1/v1.4 一次读返回)。
/// readOk=false 或 tombstonePair 为空按 (vi) 否决, 不得只比读到的分量。
class CloudRecheck {
  const CloudRecheck({
    required this.readOk,
    this.cloud,
    this.tombstonePair,
  });

  const CloudRecheck.failed()
      : readOk = false,
        cloud = null,
        tombstonePair = null;

  final bool readOk;
  final CloudEntry? cloud;
  final TombstonePair? tombstonePair;
}

class VetoResult {
  const VetoResult(this.reasons);

  final Set<VetoReason> reasons;

  bool get vetoed => reasons.isNotEmpty;
  bool get allowed => reasons.isEmpty;
}

bool _setEquals(Set<int> a, Set<int> b) =>
    a.length == b.length && a.containsAll(b);

/// 本机三谓词 (N2): expectedRawIntentQids 为含本轮执行器自身 SetIntent
/// 变化的期望集, 缺省用快照 rawIntentQids; 他身份 qid 变化不入此集不阻塞。
Set<VetoReason> localVetoReasons(
  AccountInput snapshot,
  LocalRecheck reread, {
  Set<int>? expectedRawIntentQids,
}) {
  final reasons = <VetoReason>{};
  final before = snapshot.local;
  final after = reread.local;
  if ((before == null) != (after == null) ||
      (before != null &&
          after != null &&
          before.fingerprint != after.fingerprint)) {
    reasons.add(VetoReason.localExistenceOrFingerprintChanged);
  }
  if (!_setEquals(
    reread.rawIntentQids,
    expectedRawIntentQids ?? snapshot.rawIntentQids,
  )) {
    reasons.add(VetoReason.rawQidSetChanged);
  }
  if (before != null && after != null && before.identity != after.identity) {
    reasons.add(VetoReason.identityFieldsChanged);
  }
  if (before == null && after != null && after.identity != snapshot.identity) {
    reasons.add(VetoReason.identityFieldsChanged);
  }
  return reasons;
}

/// Push 云端四谓词 (M1-1 + v1.4 (vii) 墓碑对逐分量)。
Set<VetoReason> cloudPushVetoReasons(
  AccountInput snapshot,
  CloudRecheck reread,
) {
  if (!reread.readOk || reread.tombstonePair == null) {
    return <VetoReason>{VetoReason.cloudRereadFailed};
  }
  final reasons = <VetoReason>{};
  final before = snapshot.cloud;
  final after = reread.cloud;
  if ((before == null) != (after == null)) {
    reasons.add(VetoReason.cloudExistenceChanged);
  } else if (before != null &&
      after != null &&
      before.fingerprint != after.fingerprint) {
    reasons.add(VetoReason.cloudFingerprintChanged);
  }
  if (reread.tombstonePair != snapshot.tombstonePair) {
    reasons.add(VetoReason.tombstonePairChanged);
  }
  return reasons;
}

/// Push 执行门 (I16): 本机三谓词与云端四谓词任一否决即放弃本轮 Push。
VetoResult pushVeto(
  AccountInput snapshot,
  LocalRecheck localReread,
  CloudRecheck cloudReread, {
  Set<int>? expectedRawIntentQids,
}) =>
    VetoResult(<VetoReason>{
      ...localVetoReasons(
        snapshot,
        localReread,
        expectedRawIntentQids: expectedRawIntentQids,
      ),
      ...cloudPushVetoReasons(snapshot, cloudReread),
    });

/// 破坏性本机/云删动作重查 (N2 适用动作): 只读本机三谓词。
VetoResult destructiveVeto(
  AccountInput snapshot,
  LocalRecheck localReread, {
  Set<int>? expectedRawIntentQids,
}) =>
    VetoResult(
      localVetoReasons(
        snapshot,
        localReread,
        expectedRawIntentQids: expectedRawIntentQids,
      ),
    );

/// ClearTombstone 执行前重查 (C2 + v1.4): 本机三谓词 + 墓碑对整对比较;
/// 重读失败 (vi) 放弃清除重跑, 不只比现戳。
VetoResult clearTombstoneVeto(
  AccountInput snapshot,
  LocalRecheck localReread,
  CloudRecheck cloudReread, {
  Set<int>? expectedRawIntentQids,
}) {
  final reasons = localVetoReasons(
    snapshot,
    localReread,
    expectedRawIntentQids: expectedRawIntentQids,
  );
  if (!cloudReread.readOk || cloudReread.tombstonePair == null) {
    reasons.add(VetoReason.cloudRereadFailed);
  } else if (cloudReread.tombstonePair != snapshot.tombstonePair) {
    reasons.add(VetoReason.tombstonePairChanged);
  }
  return VetoResult(reasons);
}

enum PushVetoDispositionKind {
  notVetoed,

  /// A2 否决: 登记 repush explicitSave (observed=快照 eff) 后重跑 (M1)。
  registerExplicitSaveAndRerun,

  /// A5 否决: 原意图逐字保留重跑 (I14)。
  retainIntentVerbatimAndRerun,

  /// A7/A8 否决: 不登记意图直接重跑 (否决未发生云写)。
  noIntentRerun,

  /// A2 (iii) 身份变化: 旧/新身份均不登记, 降级 identityChanged 重跑 (M1-3(b))。
  noRegisterIdentityChangedRerun,
}

class PushVetoDisposition {
  const PushVetoDisposition({
    required this.kind,
    this.draft,
    this.displayReason,
  });

  final PushVetoDispositionKind kind;

  /// registerExplicitSaveAndRerun 时的登记草案 (仍受 M1-3(a) 复核)。
  final IntentDraft? draft;
  final DegradedReason? displayReason;

  bool get rerun => kind != PushVetoDispositionKind.notVetoed;
}

/// Push 否决处置分格纯函数 (M1 表 + M1-3(b) 例外)。
/// 否决时不执行 SetBaseline、不执行 SetIntent(null), 基线不动 (执行器职责)。
PushVetoDisposition pushVetoDisposition(
  PushSource source,
  AccountInput snapshot,
  VetoResult veto,
) {
  if (veto.allowed) {
    return const PushVetoDisposition(
      kind: PushVetoDispositionKind.notVetoed,
    );
  }
  switch (source) {
    case PushSource.a2ExplicitSave:
      if (veto.reasons.contains(VetoReason.identityFieldsChanged)) {
        return const PushVetoDisposition(
          kind: PushVetoDispositionKind.noRegisterIdentityChangedRerun,
          displayReason: DegradedReason.identityChanged,
        );
      }
      return PushVetoDisposition(
        kind: PushVetoDispositionKind.registerExplicitSaveAndRerun,
        draft: _repushDraft(
          snapshot.identity,
          RepushOrigin.explicitSave,
          snapshot.tombstonePair.effKnown
              ? effTombStamp(snapshot.tombstonePair)
              : null,
        ),
      );
    case PushSource.a5Intent:
      return const PushVetoDisposition(
        kind: PushVetoDispositionKind.retainIntentVerbatimAndRerun,
      );
    case PushSource.a7a8Recovery:
      return const PushVetoDisposition(
        kind: PushVetoDispositionKind.noIntentRerun,
      );
  }
}

/// 新意图登记前复核纯谓词 (M1-3(a) 断开胜): 锁内当前 raw qid 集出现
/// 期望外新增原始意图时不登记本轮意图、不分配 qid, 新增意图原样保留。
/// 适用于一切新登记点 (A2 否决/真失败、A7/A8 recovery、S3-1 载体等);
/// 保留原意图逐字的 A5/A3 失败行不新登记, 不在此列。
bool canRegisterNewIntent({
  required Set<int> expectedRawIntentQids,
  required Set<int> currentRawIntentQids,
}) =>
    currentRawIntentQids.difference(expectedRawIntentQids).isEmpty;

enum ClearAftermathKind {
  /// 凭据仍在: 无后续动作。
  none,

  /// 凭据已消失: 补 WriteTombstoneOnly (v1 §3.4)。
  writeTombstoneOnly,

  /// 重读失败: 登记 delete target=null 重试载体替代计划 SetIntent(null) (S3-1)。
  registerDeleteCarrier,
}

class ClearAftermath {
  const ClearAftermath({required this.kind, this.draft});

  final ClearAftermathKind kind;
  final IntentDraft? draft;
}

/// ClearTombstone 成功后重读处置纯函数 (S3-1 定版, 取代 v1.2 S3 不登记句)。
/// 登记载体仍受 canRegisterNewIntent 复核; 复核不过不覆盖新意图 (M1-3(a))。
ClearAftermath clearTombstoneAftermath(
  IdentityFields identity, {
  required bool rereadOk,
  required bool cloudExists,
}) {
  if (!rereadOk) {
    return ClearAftermath(
      kind: ClearAftermathKind.registerDeleteCarrier,
      draft: _deleteDraft(identity, null),
    );
  }
  if (!cloudExists) {
    return const ClearAftermath(kind: ClearAftermathKind.writeTombstoneOnly);
  }
  return const ClearAftermath(kind: ClearAftermathKind.none);
}
