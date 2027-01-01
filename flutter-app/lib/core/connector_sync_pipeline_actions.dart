part of 'connector_sync_pipeline.dart';

/// 八种写动作词表 (v1.1 N4 定版)。
enum WriteActionKind {
  pushCredential,
  clearTombstone,
  writeTombstoneAndDeleteCredential,
  writeTombstoneOnly,
  deleteCredentialOnly,
  deleteLocal,
  setBaseline,
  setIntent,
}

/// Push 来源格 (M1 否决处置分格 + fallback 分行)。
enum PushSource { a2ExplicitSave, a5Intent, a7a8Recovery }

/// 写动作失败 fallback 种类 (N4 表 + S2/S3-1 增行)。
enum FallbackKind {
  /// 无 fallback (不应出现于写动作, 保留给完整性)。
  none,

  /// 登记新意图草案 (受 M1-3(a) 登记前复核约束)。
  registerDraft,

  /// 原意图逐字保留重试 (上下文不刷新, I14)。
  retainIntentVerbatim,

  /// 不登记意图, 下一轮同格/保留格重试 (ClearTombstone、SetBaseline、A4 DeleteLocal)。
  retryNextRoundNoIntent,

  /// 去重孤儿保留清理清单下一轮重试并计数 (N4 孤儿行)。
  retainOrphanForRetry,

  /// SetIntent 落盘失败: 报持久化错误并计数, 下一轮按队列实况重裁决。
  reportPersistenceError,
}

/// 管线预声明的失败 fallback: 执行器只照表落盘, 不自带裁决 (N4)。
class FallbackDeclaration {
  const FallbackDeclaration({
    required this.kind,
    required this.code,
    this.draft,
  });

  final FallbackKind kind;

  /// 出处代码, 如 'N4:push-A2'、'S2:deleteLocal-A1'。
  final String code;

  /// kind=registerDraft 时的新意图草案。
  final IntentDraft? draft;

  @override
  String toString() => 'Fallback($code, $kind, draft: $draft)';
}

/// 一条写动作。清单顺序钉死: 云写 -> DeleteLocal -> SetBaseline -> SetIntent (N4)。
class SyncAction {
  const SyncAction({
    required this.kind,
    required this.identity,
    required this.cell,
    required this.fallback,
    this.baselineFingerprint,
    this.intentDraft,
    this.pushSource,
    this.unconditional = false,
    this.requiresSuccessOf = const <WriteActionKind>{},
  });

  final WriteActionKind kind;
  final IdentityFields identity;

  /// 裁决表出处格, 如 'A2'、'A3(ii)'、'A5-expired'。
  final String cell;
  final FallbackDeclaration fallback;

  /// kind=setBaseline 时的新基线指纹。
  final String? baselineFingerprint;

  /// kind=setIntent 时: 非空=登记草案, 空=清除意图 SetIntent(null)。
  final IntentDraft? intentDraft;

  /// kind=pushCredential 时的来源格 (M1 分格)。
  final PushSource? pushSource;

  /// DeleteLocal 是否无条件执行 (A1/A0 显式断开手势语义, N4/N6);
  /// 其余 DeleteLocal 依赖前置云写成功 (I5)。
  final bool unconditional;

  /// 本动作执行前须成功的同清单前置动作种类 (结算依赖, N4)。
  /// SetBaseline/SetIntent 彼此不互阻 (恒尝试), 但受此集约束:
  /// 如 A2 两者均须 Push 成功, Push 失败改走 fallback 登记。
  final Set<WriteActionKind> requiresSuccessOf;

  bool get isCloudWrite =>
      kind == WriteActionKind.pushCredential ||
      kind == WriteActionKind.clearTombstone ||
      kind == WriteActionKind.writeTombstoneAndDeleteCredential ||
      kind == WriteActionKind.writeTombstoneOnly ||
      kind == WriteActionKind.deleteCredentialOnly;

  bool get isSetIntentClear =>
      kind == WriteActionKind.setIntent && intentDraft == null;

  @override
  String toString() => 'SyncAction($cell, $kind, fallback: ${fallback.code})';
}

/// 降级展示原因 (v1 §1.2 + M1-3(b) identityChanged + v1.4 tombstoneAmbiguous
/// + M1-3(a) supersededByNewIntent)。
enum DegradedReason {
  cloudWins,
  expired,
  noGrant,
  badShape,
  pendingSync,
  tombstoneAmbiguous,
  identityChanged,
  supersededByNewIntent,
}

/// 展示类输出 (N4: 与写动作分离, 无结算、无 fallback, 永不触发意图变更)。
enum DisplayKind { keepLocalDegraded, cloudOnly, normal }

class DisplayAction {
  const DisplayAction({
    required this.kind,
    required this.identity,
    this.reason,
  });

  final DisplayKind kind;
  final IdentityFields identity;

  /// keepLocalDegraded 必有; cloudOnly 不可用时有; normal 为空。
  final DegradedReason? reason;

  @override
  String toString() => 'DisplayAction($kind, reason: $reason)';
}

/// adjudicate 输出: 写动作清单 (已按 N4 顺序) + 展示类 + 规范化信息。
class AdjudicationResult {
  const AdjudicationResult({
    required this.cell,
    required this.writes,
    required this.displays,
    required this.normalizedIntent,
    required this.droppedIntentCount,
    required this.duplicateQidConflict,
    this.countTombstoneAmbiguous = false,
  });

  /// 命中的裁决格 (组合格如 'A3(i)->A6')。
  final String cell;
  final List<SyncAction> writes;
  final List<DisplayAction> displays;
  final SyncIntent? normalizedIntent;
  final int droppedIntentCount;
  final bool duplicateQidConflict;

  /// 未知格计数信号 (C2/架构补充): 执行器据此记 tombstoneAmbiguous 计数。
  final bool countTombstoneAmbiguous;

  bool hasKind(WriteActionKind kind) =>
      writes.any((action) => action.kind == kind);

  SyncAction? firstOfKind(WriteActionKind kind) {
    for (final action in writes) {
      if (action.kind == kind) return action;
    }
    return null;
  }

  bool get hasCloudWrite => writes.any((action) => action.isCloudWrite);
}
