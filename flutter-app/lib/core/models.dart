import 'dart:convert';

import 'api_client.dart';
import 'errors.dart';
import 'l10n.dart';

export 'upload_helpers.dart' show formatFileSize;

part 'models_timeline.dart';
part 'models_tasks.dart';
part 'models_groups.dart';
part 'models_catalog.dart';
part 'models_groups_part2.dart';
part 'models_groups_part3.dart';

DateTime? _parseDateTime(dynamic value) {
  if (value is String && value.isNotEmpty) {
    return DateTime.tryParse(value);
  }
  return null;
}

List<String> _parseStringList(dynamic value) {
  if (value is List) {
    return value.map((dynamic item) => item.toString()).toList();
  }
  if (value is String && value.isNotEmpty) {
    try {
      final dynamic decoded = jsonDecode(value);
      if (decoded is List) {
        return decoded.map((dynamic item) => item.toString()).toList();
      }
    } on FormatException {
      return <String>[];
    }
  }
  return <String>[];
}


/// 产品副标: 有产品就显示 (名字 muse + 产品 Muse 显示 muse · Muse,
/// 与 xuse · Muse 同格式, 不因名字与产品只差大小写而隐藏);
/// 仅当显示名已带 "· 产品" 后缀时才隐藏, 防重复后缀。
String _productLabel(String displayName, String product) {
  final String label = product.trim();
  if (label.isEmpty) return '';
  String norm(String v) => v
      .trim()
      .toLowerCase()
      .replaceAll(RegExp(r'\s*·\s*'), '·')
      .replaceAll(RegExp(r'\s+'), ' ');
  if (norm(displayName).endsWith('·${norm(label)}')) return '';
  return label;
}

/// 注册到 Hub 的 Agent 信息 (GET /agents 行: 见 fleet-kit/app/storage, agents 表)。
class Agent {
  const Agent({
    required this.agentId,
    this.name = '',
    this.endpoint = '',
    this.capabilities = const <String>[],
    this.status = '',
    this.presence = '',
    this.presenceState = '',
    this.leaseExpiresAt,
    this.leaseTaskId = '',
    this.leaseAttemptId = '',
    this.heartbeatStatus = '',
    this.heartbeatAt,
    this.heartbeatProgress = '',
    this.heartbeatAttemptId = '',
    this.lastSeenAt,
    this.subscriptionStatus = '',
    this.subscriptionExpiresAt,
    this.isDemo = false,
    this.product = '',
    this.role = '',
    this.responseTier = 'realtime',
    this.canDispatch = true,
    this.sortOrder,
    this.createdAt,
    this.disconnectedAt,
    this.nativeHandshakeState = '',
    this.nativeHubCanWake = false,
    this.runtimeLocation = '',
    this.modelName = '',
    this.modelProvider = '',
    this.truthFreshness = '',
    this.truthState = '',
    this.truthAsOf,
    this.truthGeneration, this.workSessionState = '',
    this.workSessionLeaseExpiresAt,
  });

  final String agentId;
  final String name;

  /// agent 自报的产品名 (如 Muse / Cue), 缺失为空串。
  final String product;

  /// 主人定的职责 (Hub agents.role, 编辑成员时改), 缺失为空串。
  final String role;

  /// 响应等级 (Hub agent_adapters, 主人维护): realtime 实时 /
  /// near_realtime 准实时 (Hub 直调 API) / daily 日询 (网页攒批)。
  /// 缺失按 realtime (有自己进程, 推送唤醒)。
  final String responseTier;

  /// #qsbm6z: 主人开关, 该成员能否派活给其他成员 (Hub can_dispatch,
  /// 默认开; 缺失按开, 与 Hub 默认一致)。
  final bool canDispatch;
  /// 主人拖动排序位 (Hub agents.sort_order, #yta086); null = 未排过,
  /// Hub 按创建时间排在已排序成员之后。列表顺序以 Hub 返回为准。
  final int? sortOrder;
  /// 连接时间 (Hub agents.created_at, 注册/连上时刻); 旧 Hub 或
  /// 解析失败为 null。连接时间排序只认它, 不用 lastSeenAt 冒充。
  final DateTime? createdAt;
  /// #jwwcpv: 主人断开该成员的时间 (Hub disconnected_at); null=未断开
  /// 或已用新连接码连回。
  final DateTime? disconnectedAt;

  bool get isDisconnected => disconnectedAt != null;

  /// 本体握手 (Hub native_handshake.state): verified=产品本体已
  /// OAuth/runner 绑定; pending=本体成员已建但未握手, 不算已连接;
  /// not_native/空=普通成员。旧 Hub 缺失按空。
  final String nativeHandshakeState;

  /// Hub 能否经官方 runner 主动触发该本体 (Codex/Grok/Cursor);
  /// ChatGPT/Grok Bot 为 false, 只能等产品会话自己调用。
  final bool nativeHubCanWake;

  /// 队员自报的运行位置 (Hub agents.runtime_location): 'cloud' =
  /// 云端常驻, 'local' = 本地 agent; 空 = 未上报, 不猜。Hubay
  /// 不支持任何模型, 模型只是队员属性, 由队员心跳自报。
  final String runtimeLocation;

  /// 队员自报的本体模型名/厂商 (Hub agents.model_name /
  /// model_provider); 空 = 未上报。
  final String modelName;
  final String modelProvider;

  /// 状态真实性信封 (Hub status_truth): freshness
  /// reported/stale/unknown + as_of + 服务端 generation。
  /// 旧 Hub 缺失为空, 派生按未知处理, 不许默认空闲。
  final String truthFreshness;
  final String truthState;
  final DateTime? truthAsOf;
  final int? truthGeneration;

  /// Work-session lease (Hub work_session_*): expiry -> unknown.
  final String workSessionState;
  final DateTime? workSessionLeaseExpiresAt;

  String get runtimeLabel => switch (runtimeLocation) {
        'cloud' => tr('云端常驻'),
        'local' => tr('本地'),
        _ => tr('未上报'),
      };

  String get modelLabel {
    if (modelName.isEmpty) return tr('未上报');
    return modelProvider.isEmpty ? modelName : '$modelName · $modelProvider';
  }

  bool get isNativePending => nativeHandshakeState == 'pending';
  bool get isNativeVerified => nativeHandshakeState == 'verified';

  String get responseTierLabel => switch (responseTier) {
        'near_realtime' => tr('准实时'),
        'daily' => tr('日询'),
        _ => tr('实时'),
      };

  /// 显示名: 用户给的名字 (预填或 agent 自报), 没有就用 agent_id。
  String get displayName => name.isEmpty ? agentId : name;

  /// 产品副标: 见 _productLabel。
  String get productLabel => _productLabel(displayName, product);
  final String endpoint;
  final List<String> capabilities;
  final String status;
  final String presence;
  /// Realtime step 1: online / offline / lease_expired (Hub 派生)。
  final String presenceState;
  final DateTime? leaseExpiresAt;
  final String leaseTaskId;
  final String leaseAttemptId;
  /// Hub fleet 心跳状态 (G-35): working/blocked/idle/done/lost, 旧 Hub 缺失为空。
  final String heartbeatStatus;
  final DateTime? heartbeatAt;
  /// 心跳自报当前任务一句话 (Hub heartbeat_progress); 主聊忙碌只报
  /// 通用「处理主人任务」不露内容。空 = 没带当前任务, 不许假运行。
  final String heartbeatProgress;
  final String heartbeatAttemptId;
  final DateTime? lastSeenAt;
  /// GET /agents 派生字段, 取值以 Hub 为准 (valid / missing / expired / ...), 缺失为空串。
  final String subscriptionStatus;
  /// GET /agents 派生字段 subscription_expires_at, 缺失为 null。
  final DateTime? subscriptionExpiresAt;
  /// GET /agents 派生字段, 缺失为 false; is_demo 成员照常显示。
  final bool isDemo;

  factory Agent.fromJson(Map<String, dynamic> json) {
    final dynamic rawDemo = json['is_demo'];
    return Agent(
      agentId: readString(json, 'agent_id') ?? '',
      name: readString(json, 'name') ?? '',
      endpoint: readString(json, 'endpoint') ?? '',
      capabilities: _parseStringList(json['capabilities']),
      status: readString(json, 'status') ?? '',
      presence: readString(json, 'presence') ?? '',
      presenceState: readString(json, 'presence_state') ?? '',
      leaseExpiresAt: _parseDateTime(json['lease_expires_at']),
      leaseTaskId: readString(json, 'lease_task_id') ?? '',
      leaseAttemptId: readString(json, 'lease_attempt_id') ?? '',
      heartbeatStatus: readString(json, 'heartbeat_status') ?? '',
      heartbeatAt: _parseDateTime(json['heartbeat_at']),
      heartbeatProgress: readString(json, 'heartbeat_progress') ?? '',
      heartbeatAttemptId: readString(json, 'heartbeat_attempt_id') ?? '',
      lastSeenAt: _parseDateTime(json['last_seen_at']),
      subscriptionStatus: readString(json, 'subscription_status') ?? '',
      subscriptionExpiresAt: _parseDateTime(json['subscription_expires_at']),
      isDemo: rawDemo is bool ? rawDemo : rawDemo is num ? rawDemo != 0 : false,
      product: readString(json, 'product') ?? '',
      role: readString(json, 'role') ?? '',
      responseTier: readString(json, 'response_tier') ?? 'realtime',
      canDispatch: json['can_dispatch'] is bool
          ? json['can_dispatch'] as bool
          : json['can_dispatch'] is num ? (json['can_dispatch'] as num) != 0 : true,
      sortOrder: json['sort_order'] is num ? (json['sort_order'] as num).toInt() : null,
      createdAt: _parseDateTime(json['created_at']),
      disconnectedAt: _parseDateTime(json['disconnected_at']),
      nativeHandshakeState: json['native_handshake'] is Map
          ? (json['native_handshake']['state']?.toString() ?? '')
          : '',
      nativeHubCanWake: json['native_handshake'] is Map &&
          json['native_handshake']['hub_can_wake'] == true,
      runtimeLocation: readString(json, 'runtime_location') ?? '',
      modelName: readString(json, 'model_name') ?? '',
      modelProvider: readString(json, 'model_provider') ?? '',
      truthFreshness: json['status_truth'] is Map
          ? (json['status_truth']['freshness']?.toString() ?? '')
          : '',
      truthState: json['status_truth'] is Map
          ? (json['status_truth']['state']?.toString() ?? '')
          : '',
      truthAsOf: json['status_truth'] is Map
          ? _parseDateTime(json['status_truth']['as_of'])
          : null,
      truthGeneration: json['status_truth'] is Map && json['status_truth']['generation'] is num
          ? (json['status_truth']['generation'] as num).toInt() : null,
      workSessionState: readString(json, 'work_session_state') ?? '',
      workSessionLeaseExpiresAt: _parseDateTime(json['work_session_lease_expires_at']),
    );
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
        'agent_id': agentId,
        'name': name,
        'endpoint': endpoint,
        'capabilities': capabilities,
        'status': status,
        'presence': presence,
        'presence_state': presenceState,
        'lease_expires_at': leaseExpiresAt?.toIso8601String(),
        'lease_task_id': leaseTaskId,
        'lease_attempt_id': leaseAttemptId,
        'heartbeat_status': heartbeatStatus,
        'heartbeat_at': heartbeatAt?.toIso8601String(),
        'heartbeat_progress': heartbeatProgress,
        'heartbeat_attempt_id': heartbeatAttemptId,
        'last_seen_at': lastSeenAt?.toIso8601String(),
        'subscription_status': subscriptionStatus,
        'subscription_expires_at': subscriptionExpiresAt?.toIso8601String(),
        'is_demo': isDemo,
        'product': product,
        'role': role,
        'response_tier': responseTier,
        'can_dispatch': canDispatch,
        'sort_order': sortOrder,
        'created_at': createdAt?.toIso8601String(),
        'disconnected_at': disconnectedAt?.toIso8601String(),
        'work_session_state': workSessionState,
        'work_session_lease_expires_at': workSessionLeaseExpiresAt?.toIso8601String(),
      };
}


/// 任务账本一条 (GET /tasks/{id}/ledger: 派活->接活->交付->验收/返工
/// + ack/重试/未送达, 一条链按 seq 排序)。
class LedgerEntry {
  const LedgerEntry({
    this.seq = 0,
    this.eventType = '',
    this.actor = '',
    this.recipient = '',
    this.createdAt,
  });

  final int seq;
  final String eventType;
  final String actor;
  final String recipient;
  final DateTime? createdAt;

  String get label {
    switch (eventType) {
      case 'dispatched':
        return tr('派活');
      case 'ack':
        return tr('已确认收到');
      case 'claimed':
        return tr('接活');
      case 'message':
        return tr('消息');
      case 'delivered':
        return tr('交付');
      case 'accepted':
        return tr('验收通过');
      case 'rework':
        return tr('返工');
      case 'handoff':
        return tr('交接');
      case 'lease_expired':
        return tr('租约到期退回');
      case 'delivery_retry':
        return tr('未确认, 重试推送');
      case 'delivery_undelivered':
        return tr('未送达');
      case 'released':
        return tr('释放');
      case 'suspended':
        return tr('暂停');
      case 'resumed':
        return tr('恢复');
      case 'blocked':
        return tr('卡住');
      case 'unblocked':
        return tr('解除卡住');
      case 'escalated':
        return tr('升级处理');
      case 'method_banned':
        return tr('方法禁用');
      case 'action_card':
        return tr('行动卡');
      case 'fleet_event':
        return tr('舰队事件');
      case 'failed':
        return tr('失败');
      case 'cancelled':
        return tr('取消');
      default:
        return eventType;
    }
  }

  factory LedgerEntry.fromJson(Map<String, dynamic> json) {
    final dynamic rawSeq = json['seq'];
    return LedgerEntry(
      seq: rawSeq is num ? rawSeq.toInt() : 0,
      eventType: readString(json, 'event_type') ?? '',
      actor: readString(json, 'actor') ?? '',
      recipient: readString(json, 'recipient') ?? '',
      createdAt: _parseDateTime(json['created_at']),
    );
  }
}


/// 派单时间线读模型 (GET /tasks/{id}/timeline, Buildathon #b9f7g0):
/// 账本链 + ACK + 租约/尝试 + 心跳 + 审计/成本摘要一次返回。
/// 生成草稿: AMD Token Lab DeepSeek-V4-Flash; wuse 复核改定。
/// 派单时间线 (GET /tasks/{id}/timeline)。
class TaskTimeline {
  const TaskTimeline({
    this.taskId = '',
    this.fleetTaskId,
    this.hubTaskId,
    this.entries = const [],
    this.lease = const TimelineLease(),
    this.attempts = const [],
    this.heartbeatCurrent,
    this.heartbeatHistory = const [],
    this.ackSummary = const TimelineAckSummary(),
    this.result = const TimelineResult(),
    this.auditSummary = const TimelineAuditSummary(),
    this.gaps = const [],
  });

  final String taskId;
  final String? fleetTaskId;
  final String? hubTaskId;
  final List<TimelineEntry> entries;
  final TimelineLease lease;
  final List<TimelineAttempt> attempts;
  final TimelineHeartbeat? heartbeatCurrent;
  final List<TimelineHeartbeatBeat> heartbeatHistory;
  final TimelineAckSummary ackSummary;
  final TimelineResult result;
  final TimelineAuditSummary auditSummary;
  final List<String> gaps;

  factory TaskTimeline.fromJson(Map<String, dynamic> json) {
    return TaskTimeline(
      taskId: readString(json, 'task_id') ?? '',
      fleetTaskId: readString(json, 'fleet_task_id'),
      hubTaskId: readString(json, 'hub_task_id'),
      entries: (json['entries'] is List)
          ? (json['entries'] as List)
              .map((dynamic item) => TimelineEntry.fromJson(asJsonMap(item)))
              .toList()
          : const [],
      lease: json['lease'] is Map
          ? TimelineLease.fromJson(asJsonMap(json['lease']))
          : const TimelineLease(),
      attempts: (json['attempts'] is List)
          ? (json['attempts'] as List)
              .map((dynamic item) => TimelineAttempt.fromJson(asJsonMap(item)))
              .toList()
          : const [],
      heartbeatCurrent: json['heartbeat_current'] is Map
          ? TimelineHeartbeat.fromJson(asJsonMap(json['heartbeat_current']))
          : null,
      heartbeatHistory: (json['heartbeat_history'] is List)
          ? (json['heartbeat_history'] as List)
              .map((dynamic item) =>
                  TimelineHeartbeatBeat.fromJson(asJsonMap(item)))
              .toList()
          : const [],
      ackSummary: json['ack_summary'] is Map
          ? TimelineAckSummary.fromJson(asJsonMap(json['ack_summary']))
          : const TimelineAckSummary(),
      result: json['result'] is Map
          ? TimelineResult.fromJson(asJsonMap(json['result']))
          : const TimelineResult(),
      auditSummary: json['audit_summary'] is Map
          ? TimelineAuditSummary.fromJson(asJsonMap(json['audit_summary']))
          : const TimelineAuditSummary(),
      gaps: _parseStringList(json['gaps']),
    );
  }
}

/// 时间线条目。
class TimelineEntry {
  const TimelineEntry({
    this.seq = 0,
    this.at,
    this.eventType = '',
    this.category = '',
    this.label = '',
    this.actor = '',
    this.recipient = '',
    this.detail = const {},
  });

  final int seq;
  final DateTime? at;
  final String eventType;
  final String category;
  final String label;
  final String actor;
  final String recipient;
  final Map<String, dynamic> detail;

  /// 从 detail 中提取关键字段生成简短摘要。
  String get detailSummary {
    const keys = [
      'slug',
      'summary',
      'query',
      'reason',
      'risk',
      'title',
      'verb',
      'note',
      'output_ref',
      'progress',
    ];
    final parts = <String>[];
    for (final key in keys) {
      final value = detail[key];
      if (value is String && value.isNotEmpty) {
        parts.add(value);
      }
    }
    return parts.join(' · ');
  }

  factory TimelineEntry.fromJson(Map<String, dynamic> json) {
    return TimelineEntry(
      seq: (json['seq'] is num) ? (json['seq'] as num).toInt() : 0,
      at: _parseDateTime(json['at']),
      eventType: readString(json, 'event_type') ?? '',
      category: readString(json, 'category') ?? '',
      label: readString(json, 'label') ?? '',
      actor: readString(json, 'actor') ?? '',
      recipient: readString(json, 'recipient') ?? '',
      detail: asJsonMap(json['detail']),
    );
  }
}

/// 租约信息。
class TimelineLease {
  const TimelineLease({
    this.holder,
    this.currentAttempt,
    this.leaseExpires,
    this.leaseMinutes,
    this.leaseState = 'none',
    this.secondsRemaining,
  });

  final String? holder;
  final String? currentAttempt;
  final DateTime? leaseExpires;
  final int? leaseMinutes;
  final String leaseState;
  final double? secondsRemaining;

  factory TimelineLease.fromJson(Map<String, dynamic> json) {
    return TimelineLease(
      holder: readString(json, 'holder'),
      currentAttempt: readString(json, 'current_attempt'),
      leaseExpires: _parseDateTime(json['lease_expires']),
      leaseMinutes: (json['lease_minutes'] is num)
          ? (json['lease_minutes'] as num).toInt()
          : null,
      leaseState: readString(json, 'lease_state') ?? 'none',
      secondsRemaining: (json['seconds_remaining'] is num)
          ? (json['seconds_remaining'] as num).toDouble()
          : null,
    );
  }
}

/// 尝试记录。
class TimelineAttempt {
  const TimelineAttempt({
    this.attemptId = '',
    this.role = '',
    this.status = '',
    this.startedAt,
    this.endedAt,
    this.note = '',
  });

  final String attemptId;
  final String role;
  final String status;
  final DateTime? startedAt;
  final DateTime? endedAt;
  final String note;

  factory TimelineAttempt.fromJson(Map<String, dynamic> json) {
    return TimelineAttempt(
      attemptId: readString(json, 'attempt_id') ?? '',
      role: readString(json, 'role') ?? '',
      status: readString(json, 'status') ?? '',
      startedAt: _parseDateTime(json['started_at']),
      endedAt: _parseDateTime(json['ended_at']),
      note: readString(json, 'note') ?? '',
    );
  }
}

/// 心跳信息。
class TimelineHeartbeat {
  const TimelineHeartbeat({
    this.role = '',
    this.status = '',
    this.attemptId = '',
    this.at,
    this.leaseExpires,
    this.progress = '',
    this.overdue = false,
    this.leaseExpired = false,
    this.presenceState = '',
  });

  final String role;
  final String status;
  final String attemptId;
  final DateTime? at;
  final DateTime? leaseExpires;
  final String progress;
  final bool overdue;
  final bool leaseExpired;
  final String presenceState;

  factory TimelineHeartbeat.fromJson(Map<String, dynamic> json) {
    return TimelineHeartbeat(
      role: readString(json, 'role') ?? '',
      status: readString(json, 'status') ?? '',
      attemptId: readString(json, 'attempt_id') ?? '',
      at: _parseDateTime(json['at']),
      leaseExpires: _parseDateTime(json['lease_expires']),
      progress: readString(json, 'progress') ?? '',
      overdue: json['overdue'] == true,
      leaseExpired: json['lease_expired'] == true,
      presenceState: readString(json, 'presence_state') ?? '',
    );
  }
}

/// 心跳历史一拍 (fleet_heartbeat_history 一行, #b9f7g0 尝试 2)。
/// 生成草稿: AMD Token Lab DeepSeek-V4.1-Flash; wuse 复核改定。
class TimelineHeartbeatBeat {
  const TimelineHeartbeatBeat({
    this.seq = 0,
    this.at,
    this.role = '',
    this.status = '',
    this.statusLabel = '',
    this.attemptId,
    this.taskId,
    this.leaseExpires,
    this.progress = '',
  });

  final int seq;
  final DateTime? at;
  final String role;
  final String status;
  final String statusLabel;
  final String? attemptId;
  final String? taskId;
  final DateTime? leaseExpires;
  final String progress;

  /// 状态 + 一句话进度, 如 "工作中 · halfway"。
  String get summary {
    final String label = statusLabel.isNotEmpty ? statusLabel : status;
    if (progress.isEmpty) return label;
    return '$label · $progress';
  }

  factory TimelineHeartbeatBeat.fromJson(Map<String, dynamic> json) {
    return TimelineHeartbeatBeat(
      seq: (json['seq'] is num) ? (json['seq'] as num).toInt() : 0,
      at: _parseDateTime(json['at']),
      role: readString(json, 'role') ?? '',
      status: readString(json, 'status') ?? '',
      statusLabel: readString(json, 'status_label') ?? '',
      attemptId: readString(json, 'attempt_id'),
      taskId: readString(json, 'task_id'),
      leaseExpires: _parseDateTime(json['lease_expires']),
      progress: readString(json, 'progress') ?? '',
    );
  }
}

/// 确认汇总。
class TimelineAckSummary {
  const TimelineAckSummary({
    this.total = 0,
    this.acked = 0,
    this.pending = 0,
    this.undelivered = 0,
    this.firstAckLatencySeconds,
    this.deliveries = const [],
  });

  final int total;
  final int acked;
  final int pending;
  final int undelivered;
  final double? firstAckLatencySeconds;
  final List<TimelineDelivery> deliveries;

  factory TimelineAckSummary.fromJson(Map<String, dynamic> json) {
    return TimelineAckSummary(
      total: (json['total'] is num) ? (json['total'] as num).toInt() : 0,
      acked: (json['acked'] is num) ? (json['acked'] as num).toInt() : 0,
      pending: (json['pending'] is num) ? (json['pending'] as num).toInt() : 0,
      undelivered: (json['undelivered'] is num)
          ? (json['undelivered'] as num).toInt()
          : 0,
      firstAckLatencySeconds: (json['first_ack_latency_seconds'] is num)
          ? (json['first_ack_latency_seconds'] as num).toDouble()
          : null,
      deliveries: (json['deliveries'] is List)
          ? (json['deliveries'] as List)
              .map((dynamic item) => TimelineDelivery.fromJson(asJsonMap(item)))
              .toList()
          : const [],
    );
  }
}
