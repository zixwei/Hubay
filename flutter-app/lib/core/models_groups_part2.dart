part of 'models.dart';

class FleetTask {
  const FleetTask({
    required this.taskId,
    this.title = '',
    this.status = '',
    this.hubStatus,
    this.hubTaskId,
    this.holder,
    this.dispatcher,
    this.reviewer,
    this.assignee,
    this.statusLabel,
    this.currentAttempt,
    this.leaseExpires,
    this.leaseMinutes,
    this.goal = '',
    this.blocker = '',
    this.dependsOn = const <String>[],
    this.unresolved = const <String>[],
    this.category = '',
    this.handoffAt,
    this.handoffFrom,
    this.ackStage = 0,
    this.reassignedFrom = const <String>[],
    this.claimFrozen = false,
    this.priority = 0,
    this.blockingRelease = false,
    this.conclusionHead,
    this.conclusionVerdict,
    this.conclusionStale = false,
    this.instructionText = '',
    this.instructionKind = '',
    this.instructionSource = '',
    this.instructionVersion = 1,
    this.deliverables = const <String>[],
    this.acceptanceCriteria = const <Map<String, dynamic>>[],
    this.nonGoals = const <Map<String, dynamic>>[],
    this.changeLog = const <Map<String, dynamic>>[],
    this.conclusionBy,
    this.conclusionVersion,
    this.sixFieldMalformed = false,
    this.snapshot = const <String, dynamic>{},
    this.attempts = const <Map<String, dynamic>>[],
    this.events = const <Map<String, dynamic>>[],
  });

  final String taskId;
  final String title;

  /// 九态: open 待领 / pending_handoff 待接手 / claimed 已领 /
  /// in_progress 进行中 / blocked 卡住 / in_review 待审 / done 完成 /
  /// suspended 挂起 / void 作废。
  final String status;

  /// Hub 给的中文状态 (旧 Hub 没有时为 null, 本地标签兜底)。
  final String? statusLabel;
  final String? dispatcher;
  final String? reviewer;

  /// 待接手人 (pending_handoff 时只有他能认领)。
  final String? assignee;

  /// 映射到的 Hub 状态 (submitted / working / completed / cancelled)。
  final String? hubStatus;
  final String? hubTaskId;
  final String? holder;
  final String? currentAttempt;
  final DateTime? leaseExpires;
  final int? leaseMinutes;
  final String goal;
  final String blocker;

  /// taskflow 第 3 步卡面字段 (task_view 原样): 依赖/未决 Q/类别/
  /// 交接时刻与来源/ack 阶梯/改派链/领取冻结/结论/快照/尝试/事件。
  final List<String> dependsOn;
  final List<String> unresolved;

  /// 类别枚举 (后端 TASK_CATEGORIES): '' 或 'ordinary' 普通 /
  /// 'payment' 付款 / 'r01' R-01; 未知值按普通不标。
  final String category;
  final DateTime? handoffAt;
  final String? handoffFrom;

  /// 交接 ack 阶梯 (后端 #368): 0 未到 10 分 / 1 已提醒 (10 分) /
  /// 2 查心跳 (20 分) / 3 改派或卡住 (30 分)。
  final int ackStage;
  final List<String> reassignedFrom;
  final bool claimFrozen;

  /// B2 v3 堵版判定字段: priority 坏形状归一 0, blocking_release
  /// 非严格 true 归一 false, 不误判堵版。
  final int priority;
  final bool blockingRelease;
  final String? conclusionHead;
  final String? conclusionVerdict;
  final bool conclusionStale;

  /// 卡模板六字段 (docs/card-template-spec.md, PR #517): 指令/
  /// 交付物/验收标准/不做四创建字段 + 变更记录/结论绑定两
  /// 生命周期字段。后端 task_view 原样下发, 此前模型丢弃,
  /// 真界面无从展示。坏形状归一为空, 不冒充有内容。
  final String instructionText;
  final String instructionKind;
  final String instructionSource;
  final int instructionVersion;
  final List<String> deliverables;
  final List<Map<String, dynamic>> acceptanceCriteria;
  final List<Map<String, dynamic>> nonGoals;
  final List<Map<String, dynamic>> changeLog;
  final String? conclusionBy;
  final int? conclusionVersion;

  /// 六字段原始形状有坏条目 (混合坏条目/非列表/指令非对象等):
  /// 解析时过滤展示, 但必须 fail-closed 判残缺, 不静默当完整
  /// 或旧卡 (#519 post-merge 复核 B1/B2)。
  final bool sixFieldMalformed;

  /// 四创建字段齐全才算六字段卡; 全空是旧卡; 部分有是残缺卡
  /// (规格第 3 节 fail-closed, 界面明示不冒充完整)。
  bool _pairOk(Map<String, dynamic> m, String howKey) =>
      m['text'] is String &&
      (m['text'] as String).trim().isNotEmpty &&
      m[howKey] is String &&
      (m[howKey] as String).trim().isNotEmpty;
  bool get _instructionOk =>
      instructionText.trim().isNotEmpty &&
      ((instructionKind == 'original' &&
              (instructionSource == 'user' || instructionSource == 'owner')) ||
          (instructionKind == 'relay' &&
              instructionSource.trim().isNotEmpty));
  bool get hasSixField =>
      !sixFieldMalformed &&
      _instructionOk &&
      deliverables.isNotEmpty &&
      acceptanceCriteria.isNotEmpty &&
      acceptanceCriteria.every(
          (Map<String, dynamic> c) => _pairOk(c, 'check')) &&
      nonGoals.isNotEmpty &&
      nonGoals.every((Map<String, dynamic> n) => _pairOk(n, 'judge'));
  bool get isLegacyCard =>
      !sixFieldMalformed &&
      instructionText.trim().isEmpty &&
      instructionKind.trim().isEmpty &&
      instructionSource.trim().isEmpty &&
      deliverables.isEmpty &&
      acceptanceCriteria.isEmpty &&
      nonGoals.isEmpty &&
      changeLog.isEmpty &&
      instructionVersion <= 1;
  bool get isPartialSixField => !hasSixField && !isLegacyCard;
  final Map<String, dynamic> snapshot;
  final List<Map<String, dynamic>> attempts;
  final List<Map<String, dynamic>> events;

  /// 主人本人能验收这张待审卡, 与后端 Board._can_close 同口径
  /// (P3): 后端 role_of 主人恒为 'user', 故 dispatcher/reviewer
  /// 只有恰为 'user' 或旧卡两者皆空才收; 'owner'/'主人' 作验收人
  /// 后端会拒, 不给按钮。主人是执行者 (holder 三形) 更严不收,
  /// 不能自验。验收人是别人的卡不进一键验收, 界面明示等谁。
  bool get ownerCanReview {
    if (status != 'in_review') return false;
    String norm(String? v) => (v ?? '').trim().toLowerCase();
    const Set<String> ownerHolders = <String>{'user', 'owner', '主人'};
    if (ownerHolders.contains(norm(holder))) return false;
    // B-P3-R2: 双空只认 raw 双空 (null 或 ''), 空白串不算双空,
    // 与后端 _can_close 双 None 语义对齐 (存储空白保留, 后端拒)。
    final bool bothRawEmpty =
        (dispatcher == null || dispatcher == '') &&
            (reviewer == null || reviewer == '');
    if (bothRawEmpty) return true;
    return norm(dispatcher) == 'user' || norm(reviewer) == 'user';
  }

  factory FleetTask.fromJson(Map<String, dynamic> json) {
    final Map<String, dynamic> snapshot = asJsonMap(json['snapshot']);
    final Map<String, dynamic> conclusion = asJsonMap(json['conclusion']);
    final Map<String, dynamic> instruction = asJsonMap(json['instruction']);
    List<String> strList(Object? v) => v is List
        ? v.whereType<String>().toList()
        : const <String>[];
    List<Map<String, dynamic>> mapList(Object? v) => v is List
        ? v.whereType<Map>().map(asJsonMap).toList()
        : const <Map<String, dynamic>>[];
    // 六字段坏形状检测: 字段在场但形状不对/含坏条目即残缺,
    // 不因过滤后剩下好条目而冒充完整, 也不冒充旧卡。
    bool badStrList(Object? v) =>
        v != null &&
        (v is! List ||
            v.any((Object? e) => e is! String || e.trim().isEmpty));
    bool badMapList(Object? v) =>
        v != null && (v is! List || v.any((Object? e) => e is! Map));
    final Object? rawInstruction = json['instruction'];
    final bool badInstruction = rawInstruction != null &&
        (rawInstruction is! Map ||
            <String>['text', 'kind', 'source'].any((String k) =>
                rawInstruction[k] != null && rawInstruction[k] is! String));
    final bool sixFieldMalformed = badInstruction ||
        badStrList(json['deliverables']) ||
        badMapList(json['acceptance_criteria']) ||
        badMapList(json['non_goals']) ||
        badMapList(json['change_log']);
    return FleetTask(
      taskId: readString(json, 'task_id') ?? '',
      title: readString(json, 'title') ?? '',
      status: readString(json, 'status') ?? '',
      hubStatus: readString(json, 'hub_status'),
      hubTaskId: readString(json, 'hub_task_id'),
      holder: readString(json, 'holder'),
      dispatcher: readString(json, 'dispatcher'),
      reviewer: readString(json, 'reviewer'),
      assignee: readString(json, 'assignee'),
      statusLabel: readString(json, 'status_label'),
      currentAttempt: readString(json, 'current_attempt'),
      leaseExpires: _parseDateTime(json['lease_expires']),
      leaseMinutes: readInt(json, 'lease_minutes'),
      goal: readString(snapshot, 'goal') ?? '',
      blocker: readString(snapshot, 'blocker') ?? '',
      dependsOn: strList(json['depends_on']),
      unresolved: strList(json['unresolved']),
      category: readString(json, 'category') ?? '',
      handoffAt: _parseDateTime(json['handoff_at']),
      handoffFrom: readString(json, 'handoff_from'),
      ackStage: readInt(json, 'ack_stage') ?? 0,
      reassignedFrom: strList(json['reassigned_from']),
      claimFrozen: json['claim_frozen'] == true,
      priority: json['priority'] is num &&
              (json['priority'] as num).isFinite
          ? (json['priority'] as num).toInt()
          : 0,
      blockingRelease: json['blocking_release'] == true,
      conclusionHead: readString(conclusion, 'head'),
      conclusionVerdict: readString(conclusion, 'verdict'),
      conclusionStale: readBool(conclusion, 'stale') ?? false,
      instructionText: readString(instruction, 'text') ?? '',
      instructionKind: readString(instruction, 'kind') ?? '',
      instructionSource: readString(instruction, 'source') ?? '',
      instructionVersion: readInt(json, 'instruction_version') ?? 1,
      deliverables: strList(json['deliverables'])
          .where((String x) => x.trim().isNotEmpty)
          .toList(),
      acceptanceCriteria: mapList(json['acceptance_criteria']),
      nonGoals: mapList(json['non_goals']),
      changeLog: mapList(json['change_log']),
      conclusionBy: readString(conclusion, 'by'),
      conclusionVersion: readInt(conclusion, 'instruction_version'),
      sixFieldMalformed: sixFieldMalformed,
      snapshot: snapshot,
      attempts: mapList(json['attempts']),
      events: mapList(json['events']),
    );
  }
}

/// P0 操作卡: 即 Hub 现有审批 (operation = fleet.action_card)。
class FleetActionCard {
  const FleetActionCard({
    required this.cardId,
    this.approvalId,
    this.kind = '',
    this.action = '',
    this.proposedBy = '',
    this.status = '',
  });

  final String cardId;
  final String? approvalId;
  final String kind;
  final String action;
  final String proposedBy;
  final String status;

  factory FleetActionCard.fromJson(Map<String, dynamic> json) {
    return FleetActionCard(
      cardId: readString(json, 'card_id') ?? '',
      approvalId: readString(json, 'approval_id'),
      kind: readString(json, 'kind') ?? '',
      action: readString(json, 'action') ?? '',
      proposedBy: readString(json, 'proposed_by') ?? '',
      status: readString(json, 'status') ?? '',
    );
  }
}

/// board 单字段形状状态 (taskflow 第 3 步 B7): ok 正常 (含真空) /
/// missing 老 Hub 无此字段 (显未知, 徽标「?」, 不显 0) /
/// bad 字段在但形状坏 (只 stale 该视图, 不整板, 不冒充空)。
enum FleetFieldState { ok, missing, bad }

/// 待主人决定的一条 Q (board.questions 行)。options 是后端 dict
/// (键 -> 文案), recommendation/default_option/resolution 都是键。
class FleetQuestion {
  const FleetQuestion({
    required this.questionId,
    this.text = '',
    this.options = const <String, String>{},
    this.recommendation,
    this.resolverRaw,
    this.reversible = false,
    this.defaultOption,
    this.defaultAt,
    this.resolutionRaw,
    this.expiresAt,
    this.defaultExecuted = false,
    this.escalated = false,
    this.raisedBy = '',
  });

  final String questionId;
  final String text;
  final Map<String, String> options;
  final String? recommendation;

  /// resolver 原值 (可能是非字符串坏形状, 归一判定见
  /// fleet_board_views 的 isOwnerQuestion, 入视图与计数同源)。
  final Object? resolverRaw;
  final bool reversible;
  final String? defaultOption;
  final DateTime? defaultAt;

  /// resolution 原值: null/空串/纯空白归一为未决。
  final Object? resolutionRaw;
  final DateTime? expiresAt;
  final bool defaultExecuted;
  final bool escalated;
  final String raisedBy;

  factory FleetQuestion.fromJson(Map<String, dynamic> json) {
    final Map<String, String> options = <String, String>{};
    final Object? rawOptions = json['options'];
    if (rawOptions is Map) {
      rawOptions.forEach((Object? k, Object? v) {
        if (k is String) options[k] = v?.toString() ?? '';
      });
    }
    return FleetQuestion(
      questionId: readString(json, 'question_id') ?? '',
      text: readString(json, 'text') ?? '',
      options: options,
      recommendation: readString(json, 'recommendation'),
      resolverRaw: json['resolver'],
      // B4 v3 fail-closed: only strict true skips confirmation.
      reversible: json['reversible'] == true,
      defaultOption: readString(json, 'default_option'),
      defaultAt: _parseDateTime(json['default_at']),
      resolutionRaw: json['resolution'],
      expiresAt: _parseDateTime(json['expires_at']),
      defaultExecuted: readBool(json, 'default_executed') ?? false,
      escalated: readBool(json, 'escalated') ?? false,
      raisedBy: readString(json, 'raised_by') ?? '',
    );
  }
}

/// presence 一行 (board.presence core/others): state 六态
/// working/idle/blocked/done/lost/not_connected, 未知原值照显。
