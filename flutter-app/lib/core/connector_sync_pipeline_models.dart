part of 'connector_sync_pipeline.dart';

/// 服务端戳 (同域可比, v1.4 前提; 本模块不读墙钟)。
typedef ServerStamp = int;

/// 身份字段 (v1 §2: 排他命名空间 stableId/channel, 邮箱相同不构成同一身份)。
/// 对齐聚类在采集层完成; 本模块只用它做意图/动作归属与重查 (iii) 精确比较。
class IdentityFields {
  const IdentityFields({
    this.stableId,
    this.channel,
    this.email,
    this.identities = const <String>[],
  });

  final String? stableId;
  final String? channel;
  final String? email;

  /// 全部带命名空间身份 (如 youtube-channel:/email:/stable:),
  /// 重查 (iii) 身份字段变化以全集精确比较, 不只抽三字段。
  final List<String> identities;

  @override
  bool operator ==(Object other) =>
      other is IdentityFields &&
      other.stableId == stableId &&
      other.channel == channel &&
      other.email == email &&
      _stringListEquals(other.identities, identities);

  @override
  int get hashCode =>
      Object.hash(stableId, channel, email, Object.hashAll(identities));

  @override
  String toString() =>
      'IdentityFields(stableId: $stableId, channel: $channel, email: $email)';
}

bool _stringListEquals(List<String> a, List<String> b) {
  if (a.length != b.length) return false;
  for (var i = 0; i < a.length; i++) {
    if (a[i] != b[i]) return false;
  }
  return true;
}

/// 本机条目快照。connectedAt 只展示、不进裁决, 故不入本类型 (v1 §1.1)。
class LocalEntry {
  const LocalEntry({
    required this.identity,
    required this.fingerprint,
    this.accountId,
    this.cloudFingerprint,
  });

  final IdentityFields identity;
  final String? accountId;

  /// 本机密钥指纹。
  final String fingerprint;

  /// 基线: 上次已确认的云端指纹, 可空 (v1 §1.4)。
  final String? cloudFingerprint;

  String? get baseline => cloudFingerprint;
}

/// 云端凭据条目快照。
class CloudEntry {
  const CloudEntry({
    required this.identity,
    required this.fingerprint,
    required this.serverStamp,
    this.accountId,
    this.expired = false,
    this.hasGrant = true,
    this.badShape = false,
  });

  final IdentityFields identity;
  final String? accountId;
  final String fingerprint;
  final ServerStamp serverStamp;
  final bool expired;
  final bool hasGrant;
  final bool badShape;

  /// 不可用原因; null 表示可用 (A6/A9 展示分流)。
  DegradedReason? get unusableReason {
    if (badShape) return DegradedReason.badShape;
    if (expired) return DegradedReason.expired;
    if (!hasGrant) return DegradedReason.noGrant;
    return null;
  }

  bool get usable => unusableReason == null;
}

/// clearedStamp 种类 (v1.4): real=真实清除水位, migrationFence=backfill 围栏。
enum ClearedKind { real, migrationFence }

/// 墓碑对 (v1.4 M1-1b + 架构补充双记录口径): 存储为双记录
/// (tombstone 条目 + cleared 水位记录), 输入含 pairKnown 标志。
/// pairKnown=false 表示两记录皆 absent = eff 未知 (遗留消失/非法删);
/// pairKnown=true 且 tomb/cleared 皆 null = eff=null 已知, A8 补推照常。
/// migrationFence 同未知格。effKnown = pairKnown 且非 migrationFence;
/// eff 未知走 C2 前置守卫 (零 Push、不 DeleteLocal、降级计数),
/// A2 显式保存除外 (手势 Push 照常, 登记 observed=null)。
class TombstonePair {
  const TombstonePair({
    this.tombStamp,
    this.clearedStamp,
    this.clearedKind,
    this.pairKnown = true,
  });

  /// 已知无墓碑无水位 (v1.4 新建身份初值)。
  const TombstonePair.knownEmpty()
      : tombStamp = null,
        clearedStamp = null,
        clearedKind = null,
        pairKnown = true;

  /// 两记录皆 absent: eff 未知, 严禁读作 eff=null 已知 (架构补充)。
  const TombstonePair.absent()
      : tombStamp = null,
        clearedStamp = null,
        clearedKind = null,
        pairKnown = false;

  /// backfill 围栏: 现戳空, 水位=backfillStamp, eff 未决 (v1.4 格 9)。
  const TombstonePair.migrationFence(ServerStamp backfillStamp)
      : tombStamp = null,
        clearedStamp = backfillStamp,
        clearedKind = ClearedKind.migrationFence,
        pairKnown = true;

  final ServerStamp? tombStamp;
  final ServerStamp? clearedStamp;
  final ClearedKind? clearedKind;

  /// 双记录是否在场可读; false = 两记录皆 absent, eff 未知。
  final bool pairKnown;

  /// eff 是否已决: pairKnown 且非 migrationFence 未决。
  bool get effKnown =>
      pairKnown && clearedKind != ClearedKind.migrationFence;

  @override
  bool operator ==(Object other) =>
      other is TombstonePair &&
      other.tombStamp == tombStamp &&
      other.clearedStamp == clearedStamp &&
      other.clearedKind == clearedKind &&
      other.pairKnown == pairKnown;

  @override
  int get hashCode =>
      Object.hash(tombStamp, clearedStamp, clearedKind, pairKnown);

  @override
  String toString() => 'TombstonePair(tomb: $tombStamp, '
      'cleared: $clearedStamp, kind: $clearedKind, pairKnown: $pairKnown)';
}

/// effTombStamp 单点定义 (v1.4): max(tombStamp, clearedStamp), null 按 -inf。
/// A4/A5/A8/保留格 ClearTombstone/I13 的墓碑输入一律读此值, 不直读现戳;
/// effKnown=false 时调用方必须先走未知守卫, 不得把返回值当已证实水位判死/放行。
ServerStamp? effTombStamp(TombstonePair pair) {
  final tomb = pair.tombStamp;
  final cleared = pair.clearedStamp;
  if (tomb == null) return cleared;
  if (cleared == null) return tomb;
  return tomb > cleared ? tomb : cleared;
}

/// tombstoneSuppresses 单点定义 (v1 §1.5 + v1.4 eff 输入):
/// eff 非空且 (cloud 空或 eff > credStamp) 才压制; 等戳凭据胜。
bool tombstoneSuppresses(ServerStamp? eff, CloudEntry? cloud) {
  if (eff == null) return false;
  if (cloud == null) return true;
  return eff > cloud.serverStamp;
}

enum IntentKind { delete, repush }

/// repush 来源 (v1.1 N1): explicitSave 强制推语义, recovery 套基线规则。
enum RepushOrigin { explicitSave, recovery }

/// 未结算意图 (v1.1 N1 结构定版)。上下文登记时写一次, 重试逐字保留 (I14)。
class SyncIntent {
  const SyncIntent({
    required this.kind,
    required this.qid,
    required this.identity,
    this.targetFingerprint,
    this.observedTombStamp,
    this.origin,
  });

  /// 旧版队列遗留 delete: 无 target, 按 null 核 (R-LEGACY 安全侧)。
  const SyncIntent.legacyDelete({
    required this.qid,
    required this.identity,
  })  : kind = IntentKind.delete,
        targetFingerprint = null,
        observedTombStamp = null,
        origin = null;

  /// 旧版队列遗留 repush: 按 recovery + observed=null 核 (R-LEGACY)。
  const SyncIntent.legacyRepush({
    required this.qid,
    required this.identity,
  })  : kind = IntentKind.repush,
        targetFingerprint = null,
        observedTombStamp = null,
        origin = RepushOrigin.recovery;

  final IntentKind kind;
  final int qid;
  final IdentityFields identity;

  /// 仅 delete: 登记时已知云凭据指纹, 可空。
  final String? targetFingerprint;

  /// 仅 repush: 登记时所见 effTombStamp (v1.4 改 eff), 可空。
  final ServerStamp? observedTombStamp;

  /// 仅 repush; 缺省按 recovery 读 (遗留意图安全侧)。
  final RepushOrigin? origin;

  RepushOrigin get effectiveOrigin => origin ?? RepushOrigin.recovery;

  @override
  bool operator ==(Object other) =>
      other is SyncIntent &&
      other.kind == kind &&
      other.qid == qid &&
      other.identity == identity &&
      other.targetFingerprint == targetFingerprint &&
      other.observedTombStamp == observedTombStamp &&
      other.origin == origin;

  @override
  int get hashCode => Object.hash(
        kind,
        qid,
        identity,
        targetFingerprint,
        observedTombStamp,
        origin,
      );

  @override
  String toString() => 'SyncIntent($kind, qid: $qid, '
      'target: $targetFingerprint, observed: $observedTombStamp, '
      'origin: $origin)';
}

/// 新意图登记草案: qid 由执行器在队列锁内分配 (N7 单调 + M1-3(a) 复核),
/// 管线只声明 kind 与上下文, 不分配 qid。
class IntentDraft {
  const IntentDraft({
    required this.kind,
    required this.identity,
    this.targetFingerprint,
    this.observedTombStamp,
    this.origin,
  });

  final IntentKind kind;
  final IdentityFields identity;
  final String? targetFingerprint;
  final ServerStamp? observedTombStamp;
  final RepushOrigin? origin;

  @override
  bool operator ==(Object other) =>
      other is IntentDraft &&
      other.kind == kind &&
      other.identity == identity &&
      other.targetFingerprint == targetFingerprint &&
      other.observedTombStamp == observedTombStamp &&
      other.origin == origin;

  @override
  int get hashCode => Object.hash(
        kind,
        identity,
        targetFingerprint,
        observedTombStamp,
        origin,
      );

  @override
  String toString() => 'IntentDraft($kind, target: $targetFingerprint, '
      'observed: $observedTombStamp, origin: $origin)';
}
