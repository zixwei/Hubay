part of 'models.dart';

/// 投递记录。
class TimelineDelivery {
  const TimelineDelivery({
    this.deliveryId = '',
    this.kind = '',
    this.recipientAgentId = '',
    this.level = '',
    this.status = '',
    this.attempts = 0,
    this.maxAttempts = 0,
    this.nextRetryAt,
    this.ackedAt,
    this.terminal = '',
  });

  final String deliveryId;
  final String kind;
  final String recipientAgentId;
  final String level;
  final String status;
  final int attempts;
  final int maxAttempts;
  final DateTime? nextRetryAt;
  final DateTime? ackedAt;

  /// ACK 终态 (审计页下发 acked/undelivered/pending; 时间线不下发时
  /// 按 status/ackedAt 推导, 与 Hub delivery_terminal 同口径)。
  final String terminal;

  String get terminalState {
    if (terminal.isNotEmpty) return terminal;
    if (status == 'acked' || ackedAt != null) return 'acked';
    if (status == 'undelivered' || status == 'failed' ||
        status == 'exhausted') {
      return 'undelivered';
    }
    return 'pending';
  }

  String get terminalLabel {
    switch (terminalState) {
      case 'acked':
        return tr('已确认');
      case 'undelivered':
        return tr('未送达');
      default:
        return tr('待确认');
    }
  }

  factory TimelineDelivery.fromJson(Map<String, dynamic> json) {
    return TimelineDelivery(
      deliveryId: readString(json, 'delivery_id') ?? '',
      kind: readString(json, 'kind') ?? '',
      recipientAgentId: readString(json, 'recipient_agent_id') ?? '',
      level: readString(json, 'level') ?? '',
      status: readString(json, 'status') ?? '',
      attempts: (json['attempts'] is num)
          ? (json['attempts'] as num).toInt()
          : 0,
      maxAttempts: (json['max_attempts'] is num)
          ? (json['max_attempts'] as num).toInt()
          : 0,
      nextRetryAt: _parseDateTime(json['next_retry_at']),
      ackedAt: _parseDateTime(json['acked_at']),
      terminal: readString(json, 'terminal') ?? '',
    );
  }
}

/// 结果信息。
class TimelineResult {
  const TimelineResult({
    this.eventType,
    this.label,
    this.at,
    this.actor,
    this.detail = const {},
    this.status,
    this.statusLabel,
    this.snapshot,
  });

  final String? eventType;
  final String? label;
  final DateTime? at;
  final String? actor;
  final Map<String, dynamic> detail;
  final String? status;
  final String? statusLabel;
  final TimelineSnapshot? snapshot;

  factory TimelineResult.fromJson(Map<String, dynamic> json) {
    return TimelineResult(
      eventType: readString(json, 'event_type'),
      label: readString(json, 'label'),
      at: _parseDateTime(json['at']),
      actor: readString(json, 'actor'),
      detail: asJsonMap(json['detail']),
      status: readString(json, 'status'),
      statusLabel: readString(json, 'status_label'),
      snapshot: json['snapshot'] is Map
          ? TimelineSnapshot.fromJson(asJsonMap(json['snapshot']))
          : null,
    );
  }
}

/// 快照信息。
class TimelineSnapshot {
  const TimelineSnapshot({
    this.goal = '',
    this.done = const [],
    this.blocker = '',
    this.nextSteps = const [],
    this.updatedAt,
    this.updatedBy = '',
  });

  final String goal;
  final List<String> done;
  final String blocker;
  final List<String> nextSteps;
  final DateTime? updatedAt;
  final String updatedBy;

  factory TimelineSnapshot.fromJson(Map<String, dynamic> json) {
    return TimelineSnapshot(
      goal: readString(json, 'goal') ?? '',
      done: _parseStringList(json['done']),
      blocker: readString(json, 'blocker') ?? '',
      nextSteps: _parseStringList(json['next_steps']),
      updatedAt: _parseDateTime(json['updated_at']),
      updatedBy: readString(json, 'updated_by') ?? '',
    );
  }
}

/// 审计汇总。
class TimelineAuditSummary {
  const TimelineAuditSummary({
    this.count = 0,
    this.latestSeq,
    this.latestAt,
    this.latestHash,
    this.actions = const [],
    this.entries = const [],
  });

  final int count;
  final int? latestSeq;
  final DateTime? latestAt;
  final String? latestHash;
  final List<String> actions;
  final List<TimelineAuditEntry> entries;

  factory TimelineAuditSummary.fromJson(Map<String, dynamic> json) {
    return TimelineAuditSummary(
      count: (json['count'] is num) ? (json['count'] as num).toInt() : 0,
      latestSeq: (json['latest_seq'] is num)
          ? (json['latest_seq'] as num).toInt()
          : null,
      latestAt: _parseDateTime(json['latest_at']),
      latestHash: readString(json, 'latest_hash'),
      actions: _parseStringList(json['actions']),
      entries: (json['entries'] is List)
          ? (json['entries'] as List)
              .map((dynamic item) => TimelineAuditEntry.fromJson(asJsonMap(item)))
              .toList()
          : const [],
    );
  }
}

/// 审计条目。
class TimelineAuditEntry {
  const TimelineAuditEntry({
    this.seq = 0,
    this.action = '',
    this.target = '',
    this.at,
    this.principal = const {},
    this.hashOk,
  });

  final int seq;
  final String action;
  final String target;
  final DateTime? at;
  final Map<String, dynamic> principal;

  /// 本条哈希复算是否对得上 (审计页下发; 时间线摘要不下发时为 null)。
  final bool? hashOk;

  factory TimelineAuditEntry.fromJson(Map<String, dynamic> json) {
    return TimelineAuditEntry(
      seq: (json['seq'] is num) ? (json['seq'] as num).toInt() : 0,
      action: readString(json, 'action') ?? '',
      target: readString(json, 'target') ?? '',
      at: _parseDateTime(json['at']),
      principal: asJsonMap(json['principal']),
      hashOk: json['hash_ok'] is bool ? json['hash_ok'] as bool : null,
    );
  }
}

/// 结果 + 审计页读模型 (GET /tasks/{id}/audit-page, Buildathon
/// #b9f7g0 attempt 4): 结果事件 + 投递结果 + 审计链状态 + 成本三档。
/// 自报成本恒未核 (verified=false), 页面明示, 不与实测合并。
class TaskAuditPage {
  const TaskAuditPage({
    this.taskId = '',
    this.fleetTaskId,
    this.chain = const AuditChainStatus(),
    this.results = const [],
    this.statusLabel,
    this.snapshotDone = const [],
    this.snapshotNextSteps = const [],
    this.attempts = const [],
    this.deliveries = const AuditDeliveries(),
    this.auditEntries = const [],
    this.events = const [],
    this.routerEvents = const [],
    this.nexus = const NexusProofStatus(),
    this.gaps = const [],
    this.exportText = '',
  });

  final String taskId;
  final String? fleetTaskId;
  final AuditChainStatus chain;
  final List<AuditResultEntry> results;
  final String? statusLabel;
  final List<String> snapshotDone;
  final List<String> snapshotNextSteps;
  final List<TimelineAttempt> attempts;
  final AuditDeliveries deliveries;
  final List<TimelineAuditEntry> auditEntries;
  final List<TimelineEntry> events;
  final List<TimelineEntry> routerEvents;
  final NexusProofStatus nexus;
  final List<String> gaps;
  final String exportText;

  factory TaskAuditPage.fromJson(Map<String, dynamic> json) {
    final Map<String, dynamic> resultStatus = asJsonMap(json['result_status']);
    final Map<String, dynamic> snapshot = asJsonMap(resultStatus['snapshot']);
    return TaskAuditPage(
      taskId: readString(json, 'task_id') ?? '',
      fleetTaskId: readString(json, 'fleet_task_id'),
      chain: json['chain'] is Map
          ? AuditChainStatus.fromJson(asJsonMap(json['chain']))
          : const AuditChainStatus(),
      results: (json['results'] is List)
          ? (json['results'] as List)
              .map((dynamic item) =>
                  AuditResultEntry.fromJson(asJsonMap(item)))
              .toList()
          : const [],
      statusLabel: readString(resultStatus, 'status_label') ??
          readString(resultStatus, 'status'),
      snapshotDone: _parseStringList(snapshot['done']),
      snapshotNextSteps: _parseStringList(snapshot['next_steps']),
      attempts: (json['attempts'] is List)
          ? (json['attempts'] as List)
              .map((dynamic item) =>
                  TimelineAttempt.fromJson(asJsonMap(item)))
              .toList()
          : const [],
      deliveries: json['deliveries'] is Map
          ? AuditDeliveries.fromJson(asJsonMap(json['deliveries']))
          : const AuditDeliveries(),
      auditEntries: (json['audit_entries'] is List)
          ? (json['audit_entries'] as List)
              .map((dynamic item) =>
                  TimelineAuditEntry.fromJson(asJsonMap(item)))
              .toList()
          : const [],
      events: (json['events'] is List)
          ? (json['events'] as List)
              .map((dynamic item) => TimelineEntry.fromJson(asJsonMap(item)))
              .toList()
          : const [],
      routerEvents: (json['router_events'] is List)
          ? (json['router_events'] as List)
              .map((dynamic item) => TimelineEntry.fromJson(asJsonMap(item)))
              .toList()
          : const [],
      nexus: json['nexus'] is Map
          ? NexusProofStatus.fromJson(asJsonMap(json['nexus']))
          : const NexusProofStatus(),
      gaps: _parseStringList(json['gaps']),
      exportText: readString(json, 'export_text') ?? '',
    );
  }
}

/// Nexus 证明状态 (GET /nexus/status 与审计页 nexus 区同形)。
/// 密钥与地址永不下发, 这里只有开关与证明留存状态。
class NexusProofStatus {
  const NexusProofStatus({
    this.enabled = false,
    this.configured = false,
    this.proofRecorded = false,
    this.proofAt,
    this.proofHash,
    this.proofSource,
    this.proofSourceAgent,
    this.proofRegisteredAt,
  });

  final bool enabled;
  final bool configured;
  final bool proofRecorded;
  final DateTime? proofAt;
  final String? proofHash;

  /// #fnhoki: registered (agent 登记) / file (本地证明文件); 登记来源
  /// agent 与登记时间, 文件方式为 null。
  final String? proofSource;
  final String? proofSourceAgent;
  final DateTime? proofRegisteredAt;

  String get statusLabel {
    if (proofRecorded) return tr('证明已留存');
    if (configured) return tr('已配置, 待跑证明');
    if (enabled) return tr('已启用未配置');
    return tr('未配置 (coupon 待到)');
  }

  String get proofHashShort {
    final String? h = proofHash;
    if (h == null || h.isEmpty) return '-';
    return h.length > 12 ? h.substring(0, 12) : h;
  }

  factory NexusProofStatus.fromJson(Map<String, dynamic> json) {
    return NexusProofStatus(
      enabled: json['enabled'] == true,
      configured: json['configured'] == true,
      proofRecorded: json['proof_recorded'] == true,
      proofAt: _parseDateTime(json['proof_at']),
      proofHash: readString(json, 'proof_hash'),
      proofSource: readString(json, 'proof_source'),
      proofSourceAgent: readString(json, 'proof_source_agent'),
      proofRegisteredAt: _parseDateTime(json['proof_registered_at']),
    );
  }
}

/// 审计链状态。ok 为 null 表示本轮没有校验结论 (不猜);
/// scope: tenant_chain (全链校验, 主人) / task_entries (本任务条目复算, 成员)。
class AuditChainStatus {
  const AuditChainStatus({
    this.ok,
    this.scope = '',
    this.taskEntryCount = 0,
    this.latestSeq,
    this.latestAt,
    this.latestHash,
    this.brokenAtSeq,
    this.entriesHashOk = false,
  });

  final bool? ok;
  final String scope;
  final int taskEntryCount;
  final int? latestSeq;
  final DateTime? latestAt;
  final String? latestHash;
  final int? brokenAtSeq;

  /// 本任务全部审计条目哈希复算是否全对 (无条目时为 false)。
  final bool entriesHashOk;

  String get statusLabel {
    if (ok == true) return tr('审计链完整');
    if (ok == false) {
      return brokenAtSeq == null ? tr('审计链已断') : trf('审计链已断 (seq {0})', <Object?>[brokenAtSeq]);
    }
    return tr('审计链未校验');
  }

  String get scopeLabel =>
      scope == 'task_entries' ? tr('本任务条目复算') : tr('全链校验');

  factory AuditChainStatus.fromJson(Map<String, dynamic> json) {
    return AuditChainStatus(
      ok: json['ok'] is bool ? json['ok'] as bool : null,
      scope: readString(json, 'scope') ?? '',
      taskEntryCount: (json['task_entry_count'] is num)
          ? (json['task_entry_count'] as num).toInt()
          : 0,
      latestSeq: (json['latest_seq'] is num)
          ? (json['latest_seq'] as num).toInt()
          : null,
      latestAt: _parseDateTime(json['latest_at']),
      latestHash: readString(json, 'latest_hash'),
      brokenAtSeq: (json['broken_at_seq'] is num)
          ? (json['broken_at_seq'] as num).toInt()
          : null,
      entriesHashOk: json['entries_hash_ok'] == true,
    );
  }
}

/// 结果事件 (交付/验收/返工/失败/取消)。
class AuditResultEntry {
  const AuditResultEntry({
    this.seq = 0,
    this.at,
    this.eventType = '',
    this.label = '',
    this.actor = '',
    this.recipient = '',
    this.detail = const {},
  });

  final int seq;
  final DateTime? at;
  final String eventType;
  final String label;
  final String actor;
  final String recipient;
  final Map<String, dynamic> detail;

  String get detailSummary {
    const keys = ['output_ref', 'note', 'summary', 'reason', 'title'];
    final parts = <String>[];
    for (final key in keys) {
      final value = detail[key];
      if (value is String && value.isNotEmpty) {
        parts.add(value);
      }
    }
    return parts.join(' · ');
  }

  factory AuditResultEntry.fromJson(Map<String, dynamic> json) {
    return AuditResultEntry(
      seq: (json['seq'] is num) ? (json['seq'] as num).toInt() : 0,
      at: _parseDateTime(json['at']),
      eventType: readString(json, 'event_type') ?? '',
      label: readString(json, 'label') ?? '',
      actor: readString(json, 'actor') ?? '',
      recipient: readString(json, 'recipient') ?? '',
      detail: asJsonMap(json['detail']),
    );
  }
}

/// 投递结果汇总 (ACK 状态)。
class AuditDeliveries {
  const AuditDeliveries({
    this.total = 0,
    this.acked = 0,
    this.pending = 0,
    this.undelivered = 0,
    this.items = const [],
  });

  final int total;
  final int acked;
  final int pending;
  final int undelivered;
  final List<TimelineDelivery> items;

  factory AuditDeliveries.fromJson(Map<String, dynamic> json) {
    return AuditDeliveries(
      total: (json['total'] is num) ? (json['total'] as num).toInt() : 0,
      acked: (json['acked'] is num) ? (json['acked'] as num).toInt() : 0,
      pending:
          (json['pending'] is num) ? (json['pending'] as num).toInt() : 0,
      undelivered: (json['undelivered'] is num)
          ? (json['undelivered'] as num).toInt()
          : 0,
      items: (json['items'] is List)
          ? (json['items'] as List)
              .map((dynamic item) =>
                  TimelineDelivery.fromJson(asJsonMap(item)))
              .toList()
          : const [],
    );
  }
}

/// 成员的唤醒方式 (GET/PUT /agents/{id}/wake): 新任务/消息/群聊 @ 时
/// Hub 怎么叫醒它。webhook 密钥只写不读, 这里只有 hasWebhookSecret;
/// emailDelivery: enabled = Hub 密钥库已配唤醒发信 (SMTP) 会发提醒邮件;
/// not_configured = 未配发信, 邮箱只是登记。
class AgentWakeChannel {
  const AgentWakeChannel({
    this.email,
    this.webhookUrl,
    this.hasWebhookSecret = false,
    this.emailDelivery = '',
    this.webhookDelivery = '',
    this.minIntervalSeconds,
    this.wakeBudgetMax,
    this.wakeBudgetWindowSeconds,
    this.wakeBudgetUsed,
    this.wakeBudgetRemaining,
    this.updatedAt,
    this.lastWakeAt,
    this.lastStatus,
    this.lastError,
  });

  final String? email;
  final String? webhookUrl;
  final bool hasWebhookSecret;
  final String emailDelivery;

  /// Hub public_view 推送健康字段 (第 11 条): webhook 投递状态、
  /// 最小间隔、窗口预算与最近一次唤醒结果。旧 Hub 缺失为 null/空。
  final String webhookDelivery;
  final int? minIntervalSeconds;
  final int? wakeBudgetMax;
  final int? wakeBudgetWindowSeconds;
  final int? wakeBudgetUsed;
  final int? wakeBudgetRemaining;
  final DateTime? updatedAt;
  final DateTime? lastWakeAt;
  final String? lastStatus;
  final String? lastError;

  bool get hasAny =>
      (email != null && email!.isNotEmpty) ||
      (webhookUrl != null && webhookUrl!.isNotEmpty);

  factory AgentWakeChannel.fromJson(Map<String, dynamic> json) {
    int? readInt(String key) =>
        json[key] is num ? (json[key] as num).toInt() : null;
    return AgentWakeChannel(
      email: readString(json, 'email'),
      webhookUrl: readString(json, 'webhook_url'),
      hasWebhookSecret: json['has_webhook_secret'] == true,
      emailDelivery: readString(json, 'email_delivery') ?? '',
      webhookDelivery: readString(json, 'webhook_delivery') ?? '',
      minIntervalSeconds: readInt('min_interval_seconds'),
      wakeBudgetMax: readInt('wake_budget_max'),
      wakeBudgetWindowSeconds: readInt('wake_budget_window_seconds'),
      wakeBudgetUsed: readInt('wake_budget_used'),
      wakeBudgetRemaining: readInt('wake_budget_remaining'),
      updatedAt: _parseDateTime(json['updated_at']),
      lastWakeAt: _parseDateTime(json['last_wake_at']),
      lastStatus: readString(json, 'last_status'),
      lastError: readString(json, 'last_error'),
    );
  }
}

/// 已配置的连接器信息 (GET /connectors 行: connectors 表全部列 + status)。
class Connector {
  const Connector({
    required this.connectorId,
    this.vendor = '',
    this.apiType = '',
    this.protocolVersion = '',
    this.sdkVersion = '',
    this.connectorVersion = '',
    this.authMethod = '',
    this.endpoint = '',
    this.testEvidence = '',
    this.knownLimits = '',
    this.status = '',
    this.createdAt,
    this.updatedAt,
    this.lastCheckedAt,
    this.lastCheckStatus = '',
    this.lastCheckError = '',
    this.vaultRef = '',
  });

  final String connectorId;
  final String vendor;
  final String apiType;
  final String protocolVersion;
  final String sdkVersion;
  final String connectorVersion;
  final String authMethod;
  final String endpoint;
  final String testEvidence;
  final String knownLimits;
  final String status;
  final DateTime? createdAt;
  final DateTime? updatedAt;
  final DateTime? lastCheckedAt;
  final String lastCheckStatus;
  final String lastCheckError;

  /// 密钥库引用名 (reauth 只存名字, 永不存密钥值)。
  final String vaultRef;

  factory Connector.fromJson(Map<String, dynamic> json) {
    return Connector(
      connectorId: readString(json, 'connector_id') ?? '',
      vendor: readString(json, 'vendor') ?? '',
      apiType: readString(json, 'api_type') ?? '',
      protocolVersion: readString(json, 'protocol_version') ?? '',
      sdkVersion: readString(json, 'sdk_version') ?? '',
      connectorVersion: readString(json, 'connector_version') ?? '',
      authMethod: readString(json, 'auth_method') ?? '',
      endpoint: readString(json, 'endpoint') ?? '',
      testEvidence: readString(json, 'test_evidence') ?? '',
      knownLimits: readString(json, 'known_limits') ?? '',
      status: readString(json, 'status') ?? '',
      createdAt: _parseDateTime(json['created_at']),
      updatedAt: _parseDateTime(json['updated_at']),
      lastCheckedAt: _parseDateTime(json['last_checked_at']),
      lastCheckStatus: readString(json, 'last_check_status') ?? '',
      lastCheckError: readString(json, 'last_check_error') ?? '',
      vaultRef: readString(json, 'vault_ref') ?? '',
    );
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
        'connector_id': connectorId,
        'vendor': vendor,
        'api_type': apiType,
        'protocol_version': protocolVersion,
        'sdk_version': sdkVersion,
        'connector_version': connectorVersion,
        'auth_method': authMethod,
        'endpoint': endpoint,
        'test_evidence': testEvidence,
        'known_limits': knownLimits,
        'status': status,
        'created_at': createdAt?.toIso8601String(),
        'updated_at': updatedAt?.toIso8601String(),
        'last_checked_at': lastCheckedAt?.toIso8601String(),
        'last_check_status': lastCheckStatus,
        'last_check_error': lastCheckError,
        'vault_ref': vaultRef,
      };
}
