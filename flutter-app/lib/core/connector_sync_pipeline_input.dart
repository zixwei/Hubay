part of 'connector_sync_pipeline.dart';

/// 本轮显式用户动作 (N3: 仅 P1 保存手势 / P3 断开手势两处可置)。
enum ExplicitAction { save, disconnect }

/// 单身份裁决输入快照 (v1 §1.1, v1.4 墓碑对)。字段须同一次采集:
/// 云 snapshot -> 本机读 -> 队列读 (N2 三读顺序)。
class AccountInput {
  AccountInput({
    required this.identity,
    this.local,
    this.cloud,
    this.tombstonePair = const TombstonePair.knownEmpty(),
    this.rawIntents = const <SyncIntent>[],
    this.explicit,
    this.cloudOk = true,
    Set<int>? rawIntentQids,
  }) : rawIntentQids = rawIntentQids ??
            rawIntents.map((intent) => intent.qid).toSet();

  final IdentityFields identity;
  final LocalEntry? local;
  final CloudEntry? cloud;
  final TombstonePair tombstonePair;

  /// 队列原始意图 (未规范化); adjudicate 入口先过 normalizeIntents (N7)。
  final List<SyncIntent> rawIntents;
  final ExplicitAction? explicit;

  /// 云快照是否可信; false 走 A0 (零云写、零判死, N6)。
  final bool cloudOk;

  /// 快照该身份原始 qid 集 (规范化前), 重查 (ii) 比对基准 (N2)。
  final Set<int> rawIntentQids;
}

enum BaselineVerdict { equal, localRotated, cloudWins }

/// baselineRule 单点定义 (v1 §1.4, A5/A7 共用): 墙钟永不参与,
/// baseline 空且指纹不等永远 cloudWins, 不猜。
BaselineVerdict baselineRule(LocalEntry local, CloudEntry cloud) {
  if (local.fingerprint == cloud.fingerprint) return BaselineVerdict.equal;
  final baseline = local.baseline;
  if (baseline != null && cloud.fingerprint == baseline) {
    return BaselineVerdict.localRotated;
  }
  return BaselineVerdict.cloudWins;
}

/// normalizeIntents 详细结果 (计数供执行器记日志, N7)。
class NormalizeResult {
  const NormalizeResult({
    required this.intent,
    required this.droppedCount,
    required this.duplicateQidConflict,
  });

  final SyncIntent? intent;
  final int droppedCount;
  final bool duplicateQidConflict;
}

/// 意图取代/去重单点 (v1.1 N7): explicit 取代同身份旧意图 (本轮 explicit
/// 直接裁决, 旧意图由结算清除或新登记覆盖); 无 explicit 保留 qid 最大者;
/// 同 qid 冲突条目全部丢弃 (安全侧), 其余再取最大。
NormalizeResult normalizeIntentsDetailed(
  List<SyncIntent> rawIntents,
  ExplicitAction? explicit,
) {
  if (rawIntents.isEmpty) {
    return const NormalizeResult(
      intent: null,
      droppedCount: 0,
      duplicateQidConflict: false,
    );
  }
  if (explicit != null) {
    return NormalizeResult(
      intent: null,
      droppedCount: rawIntents.length,
      duplicateQidConflict: false,
    );
  }
  final qidCounts = <int, int>{};
  for (final intent in rawIntents) {
    qidCounts[intent.qid] = (qidCounts[intent.qid] ?? 0) + 1;
  }
  final survivors = rawIntents
      .where((intent) => qidCounts[intent.qid] == 1)
      .toList(growable: false);
  final duplicateConflict = survivors.length != rawIntents.length;
  if (survivors.isEmpty) {
    return NormalizeResult(
      intent: null,
      droppedCount: rawIntents.length,
      duplicateQidConflict: duplicateConflict,
    );
  }
  var best = survivors.first;
  for (final intent in survivors.skip(1)) {
    if (intent.qid > best.qid) best = intent;
  }
  return NormalizeResult(
    intent: best,
    droppedCount: rawIntents.length - 1,
    duplicateQidConflict: duplicateConflict,
  );
}

/// normalizeIntents 单点入口 (N7 签名): 返回至多一条意图 (I7)。
SyncIntent? normalizeIntents(
  List<SyncIntent> rawIntents,
  ExplicitAction? explicit,
) =>
    normalizeIntentsDetailed(rawIntents, explicit).intent;
