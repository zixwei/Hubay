part of 'models.dart';

/// 任务条目 (GET /tasks 行: tasks 表)。
/// #wff3cu: 任务状态中文名 (submitted/working/completed/failed/cancelled)。
String hubTaskStatusLabel(String status) {
  switch (status) {
    case 'submitted':
      return tr('已派发 · 等 agent 接');
    case 'working':
      return tr('进行中');
    case 'completed':
      return tr('已完成');
    case 'failed':
      return tr('失败');
    case 'cancelled':
      return tr('已取消');
    default:
      // A2: 未知状态不直显英文原值, 内部值收进技术详情。
      return tr('未知状态');
  }
}

class TaskItem {
  const TaskItem({
    required this.taskId,
    this.agentId = '',
    this.title = '',
    this.status = '',
    this.taskClass = '',
    this.groupId,
    this.projectId,
    this.relayedFromTaskId,
    this.createdByAgentId,
    this.participantAgentIds,
    this.attemptCount = 0,
    this.failureReason,
    this.traceId,
    this.createdAt,
    this.updatedAt,
    this.archivedAt,
  });

  final String taskId;
  final String agentId;
  final String title;
  final String status;
  final String taskClass;
  final String? groupId;
  final String? projectId;
  final String? relayedFromTaskId;
  final String? createdByAgentId;
  final List<String>? participantAgentIds;
  final int attemptCount;
  final String? failureReason;
  final String? traceId;
  final DateTime? createdAt;
  final DateTime? updatedAt;
  final DateTime? archivedAt;

  bool get isArchived => archivedAt != null;

  /// #wff3cu: 状态中文名; 未知状态显「未知状态」, 不直显英文原值。
  String get statusLabel => hubTaskStatusLabel(status);

  factory TaskItem.fromJson(Map<String, dynamic> json) {
    return TaskItem(
      taskId: readString(json, 'task_id') ?? '',
      agentId: readString(json, 'agent_id') ?? '',
      title: readString(json, 'title') ?? '',
      status: readString(json, 'status') ?? '',
      taskClass: readString(json, 'task_class') ?? '',
      groupId: readString(json, 'group_id'),
      projectId: readString(json, 'project_id'),
      relayedFromTaskId: readString(json, 'relayed_from_task_id'),
      createdByAgentId: readString(json, 'created_by_agent_id'),
      participantAgentIds: !json.containsKey('participant_agent_ids')
          ? null
          : (json['participant_agent_ids'] is List &&
                  (json['participant_agent_ids'] as List)
                      .every((dynamic e) => e is String)
              ? (json['participant_agent_ids'] as List).cast<String>()
              : <String>[]),
      attemptCount: readInt(json, 'attempt_count') ?? 0,
      failureReason: readString(json, 'failure_reason'),
      traceId: readString(json, 'trace_id'),
      createdAt: _parseDateTime(json['created_at']),
      updatedAt: _parseDateTime(json['updated_at']),
      archivedAt: _parseDateTime(json['archived_at']),
    );
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
        'task_id': taskId,
        'agent_id': agentId,
        'title': title,
        'status': status,
        'task_class': taskClass,
        'group_id': groupId,
        'relayed_from_task_id': relayedFromTaskId,
        'created_by_agent_id': createdByAgentId,
        'attempt_count': attemptCount,
        'failure_reason': failureReason,
        'trace_id': traceId,
        'created_at': createdAt?.toIso8601String(),
        'updated_at': updatedAt?.toIso8601String(),
        'archived_at': archivedAt?.toIso8601String(),
      };
}

/// 任务消息 (GET /tasks/{id}/messages 行: messages 表, payload 已解析为对象, receipt 为回执对象或 null)。
class TaskMessage {
  const TaskMessage({
    required this.messageId,
    this.taskId = '',
    this.senderAgentId = '',
    this.recipientAgentId = '',
    this.eventType = '',
    this.payload = const <String, dynamic>{},
    this.traceId,
    this.correlationId,
    this.receipt,
    this.createdAt,
    this.steps,
    this.durationSeconds,
    this.stepsSource,
    this.durationSource,
    this.idempotencyKey,
  });

  final String messageId;
  final String taskId;
  final String senderAgentId;
  final String recipientAgentId;
  final String eventType;
  final Map<String, dynamic> payload;
  final String? traceId;
  final String? correlationId;
  final Map<String, dynamic>? receipt;
  final DateTime? createdAt;

  /// Hub meta: agent steps in this task up to this message, and
  /// seconds from the task's first message to this one.
  final int? steps;
  final int? durationSeconds;

  /// Provenance (#malx5y): 'reported' = agent self-reported tool
  /// steps / work duration; 'messages' = Hub counted agent messages;
  /// 'elapsed' = wall-clock since first message, waiting included.
  final String? stepsSource;
  final String? durationSource;

  /// 发送方幂等键 (Hub messages.idempotency_key): 本地乐观气泡靠它
  /// 与服务端回声对账去重 (#udc1vb)。
  final String? idempotencyKey;

  /// User-facing kind label. Internal Hub event names such as
  /// `task.body` and `reply` must never be shown in a chat bubble.
  String get eventLabel => switch (eventType) {
        'task.body' => tr('任务'),
        'reply' => tr('回复'),
        'note' => tr('备注'),
        'progress' || 'task.progress' => tr('进度'),
        'result' || 'task.result' || 'delivered' => tr('结果'),
        _ => tr('消息'),
      };

  /// Hub event time in the user's local timezone. Today shows only
  /// HH:mm; another day also shows the date (and year when needed).
  String? timestampLabel({DateTime? now}) {
    final DateTime? created = createdAt;
    if (created == null) return null;
    final DateTime local = created.toLocal();
    final DateTime reference = (now ?? DateTime.now()).toLocal();
    String two(int value) => value.toString().padLeft(2, '0');
    final String time = '${two(local.hour)}:${two(local.minute)}';
    if (local.year == reference.year &&
        local.month == reference.month &&
        local.day == reference.day) {
      return time;
    }
    if (local.year == reference.year) {
      return trf('{0}月{1}日 {2}', <Object?>[local.month, local.day, time]);
    }
    return trf('{0}年{1}月{2}日 {3}', <Object?>[local.year, local.month, local.day, time]);
  }

  /// Bubble footer, e.g. "步骤 3 · 用时 2分05秒". Null when the Hub
  /// sent no meta (old Hub), so the UI shows nothing instead of 未知.
  String? get metaLine {
    if (steps == null && durationSeconds == null) return null;
    final parts = <String>[
      // Only self-reported counts are tool steps; Hub-derived counts
      // are agent messages and must say so (#malx5y).
      if (steps != null)
        stepsSource == 'reported' ? trf('步骤 {0}', <Object?>[steps]) : trf('回复 {0} 条', <Object?>[steps]),
      if (durationSeconds != null)
        durationSource == 'reported'
            ? trf('用时 {0}', <Object?>[_formatDuration(durationSeconds!)])
            : trf('历时 {0}', <Object?>[_formatDuration(durationSeconds!)]),
    ];
    return parts.join(' · ');
  }

  static String _formatDuration(int seconds) {
    if (seconds < 60) return trf('{0}秒', <Object?>[seconds]);
    final m = seconds ~/ 60;
    final s = seconds % 60;
    if (m < 60) return trf('{0}分{1}秒', <Object?>[m, s.toString().padLeft(2, '0')]);
    return trf('{0}时{1}分', <Object?>[m ~/ 60, (m % 60).toString().padLeft(2, '0')]);
  }

  factory TaskMessage.fromJson(Map<String, dynamic> json) {
    final dynamic rawPayload = json['payload'];
    final dynamic rawReceipt = json['receipt'];
    final Map<String, dynamic>? meta = asJsonMap(json['meta']);
    return TaskMessage(
      messageId: readString(json, 'message_id') ?? '',
      taskId: readString(json, 'task_id') ?? '',
      senderAgentId: readString(json, 'sender_agent_id') ?? '',
      recipientAgentId: readString(json, 'recipient_agent_id') ?? '',
      eventType: readString(json, 'event_type') ?? '',
      payload: rawPayload is Map<String, dynamic>
          ? rawPayload
          : asJsonMap(rawPayload),
      traceId: readString(json, 'trace_id'),
      correlationId: readString(json, 'correlation_id'),
      receipt:
          rawReceipt is Map<String, dynamic> ? rawReceipt : asJsonMap(rawReceipt),
      createdAt: _parseDateTime(json['created_at']),
      steps: meta?['steps'] is num ? (meta!['steps'] as num).toInt() : null,
      durationSeconds: meta?['duration_seconds'] is num
          ? (meta!['duration_seconds'] as num).toInt()
          : null,
      stepsSource: readString(meta ?? const <String, dynamic>{},
          'steps_source'),
      durationSource: readString(meta ?? const <String, dynamic>{},
          'duration_source'),
      idempotencyKey: readString(json, 'idempotency_key'),
    );
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
        'message_id': messageId,
        'task_id': taskId,
        'sender_agent_id': senderAgentId,
        'recipient_agent_id': recipientAgentId,
        'event_type': eventType,
        'payload': payload,
        'trace_id': traceId,
        'correlation_id': correlationId,
        'receipt': receipt,
        'created_at': createdAt?.toIso8601String(),
      };
}

/// 审批条目 (GET /approvals 行: approvals 表; status 为 pending/granted/denied)。
class Approval {
  const Approval({
    required this.approvalId,
    this.tenantId = '',
    this.operation = '',
    this.target = '',
    this.status = '',
    this.requestedBy = '',
    this.decidedBy = '',
    this.reason = '',
    this.used = false,
    this.createdAt,
    this.decidedAt,
  });

  final String approvalId;
  final String tenantId;
  final String operation;
  final String target;
  final String status;
  final String requestedBy;
  final String decidedBy;
  final String reason;
  final bool used;
  final DateTime? createdAt;
  final DateTime? decidedAt;

  factory Approval.fromJson(Map<String, dynamic> json) {
    final dynamic rawUsed = json['used'];
    return Approval(
      approvalId: readString(json, 'approval_id') ?? '',
      tenantId: readString(json, 'tenant_id') ?? '',
      operation: readString(json, 'operation') ?? '',
      target: readString(json, 'target') ?? '',
      status: readString(json, 'status') ?? '',
      requestedBy: readString(json, 'requested_by') ?? '',
      decidedBy: readString(json, 'decided_by') ?? '',
      reason: readString(json, 'reason') ?? '',
      used: rawUsed is bool
          ? rawUsed
          : rawUsed is int
              ? rawUsed != 0
              : false,
      createdAt: _parseDateTime(json['created_at']),
      decidedAt: _parseDateTime(json['decided_at']),
    );
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
        'approval_id': approvalId,
        'tenant_id': tenantId,
        'operation': operation,
        'target': target,
        'status': status,
        'requested_by': requestedBy,
        'decided_by': decidedBy,
        'reason': reason,
        'used': used ? 1 : 0,
        'created_at': createdAt?.toIso8601String(),
        'decided_at': decidedAt?.toIso8601String(),
      };
}

/// 始终允许授权: 某申请人+某动作类型以后自动放行, 可撤销。
class ApprovalGrant {
  const ApprovalGrant({
    required this.grantId,
    this.tenantId = '',
    this.requestedBy = '',
    this.operation = '',
    this.createdBy = '',
    this.createdAt,
  });

  final String grantId;
  final String tenantId;
  final String requestedBy;
  final String operation;
  final String createdBy;
  final DateTime? createdAt;

  factory ApprovalGrant.fromJson(Map<String, dynamic> json) {
    return ApprovalGrant(
      grantId: readString(json, 'grant_id') ?? '',
      tenantId: readString(json, 'tenant_id') ?? '',
      requestedBy: readString(json, 'requested_by') ?? '',
      operation: readString(json, 'operation') ?? '',
      createdBy: readString(json, 'created_by') ?? '',
      createdAt: _parseDateTime(json['created_at']),
    );
  }
}

/// 产出物元信息 (GET /tasks/{id}/artifacts 行: _public 形状; 读内容时另带 base64 data 与 sha256)。
class ArtifactMeta {
  const ArtifactMeta({
    required this.artifactId,
    this.taskId = '',
    this.contentType = '',
    this.totalSize = 0,
    this.receivedSize = 0,
    this.chunkCount = 0,
    this.lastChunkReceived = false,
    this.status = '',
    this.sha256,
    this.dataBase64,
    this.createdAt,
    this.updatedAt,
  });

  final String artifactId;
  final String taskId;
  final String contentType;
  final int totalSize;
  final int receivedSize;
  final int chunkCount;
  final bool lastChunkReceived;
  final String status;
  final String? sha256;
  final String? dataBase64;
  final DateTime? createdAt;
  final DateTime? updatedAt;

  factory ArtifactMeta.fromJson(Map<String, dynamic> json) {
    return ArtifactMeta(
      artifactId: readString(json, 'artifact_id') ?? '',
      taskId: readString(json, 'task_id') ?? '',
      contentType: readString(json, 'content_type') ?? '',
      totalSize: readInt(json, 'total_size') ?? 0,
      receivedSize: readInt(json, 'received_size') ?? 0,
      chunkCount: readInt(json, 'chunk_count') ?? 0,
      lastChunkReceived: readBool(json, 'last_chunk_received') ?? false,
      status: readString(json, 'status') ?? '',
      sha256: readString(json, 'sha256'),
      dataBase64: readString(json, 'data'),
      createdAt: _parseDateTime(json['created_at']),
      updatedAt: _parseDateTime(json['updated_at']),
    );
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
        'artifact_id': artifactId,
        'task_id': taskId,
        'content_type': contentType,
        'total_size': totalSize,
        'received_size': receivedSize,
        'chunk_count': chunkCount,
        'last_chunk_received': lastChunkReceived,
        'status': status,
        'sha256': sha256,
        'data': dataBase64,
        'created_at': createdAt?.toIso8601String(),
        'updated_at': updatedAt?.toIso8601String(),
      };
}

/// 共享文件库里的一个文件 (GET /files 行, fleet-kit/app/shared_files.py)。
/// 程序端用租户 key、agent 用 agent key, 同一租户共用一个库。
class SharedFile {
  const SharedFile({
    required this.fileId,
    this.name = '',
    this.contentType = '',
    this.size = 0,
    this.sha256 = '',
    this.uploadedByKind = '',
    this.uploadedByAgentId,
    this.projectId,
    this.sourceUrl = '',
    this.createdAt,
  });

  final String fileId;
  final String name;
  final String contentType;
  final int size;
  final String sha256;

  /// tenant (程序端上传) / agent (某个 agent 上传)。
  final String uploadedByKind;
  final String? uploadedByAgentId;
  final String? projectId;
  final String sourceUrl;
  final DateTime? createdAt;

  bool get isWeb => sourceUrl.isNotEmpty;

  /// 上传者显示名: agent 显示 agent_id, 程序端显示「我」。
  String get uploaderLabel {
    final String? agentId = uploadedByAgentId;
    if (agentId != null && agentId.isNotEmpty) return agentId;
    return uploadedByKind == 'agent' ? 'agent' : tr('我');
  }

  factory SharedFile.fromJson(Map<String, dynamic> json) {
    return SharedFile(
      fileId: readString(json, 'file_id') ?? '',
      name: readString(json, 'name') ?? '',
      contentType: readString(json, 'content_type') ?? '',
      size: readInt(json, 'size') ?? 0,
      sha256: readString(json, 'sha256') ?? '',
      uploadedByKind: readString(json, 'uploaded_by_kind') ?? '',
      uploadedByAgentId: readString(json, 'uploaded_by_agent_id'),
      projectId: readString(json, 'project_id'),
      sourceUrl: readString(json, 'source_url') ?? '',
      createdAt: _parseDateTime(json['created_at']),
    );
  }
}

/// GET /files 全量响应: 文件列表 + 已用额度 + Hub 实际执行的上限。
/// 上限以 Hub 返回为准, 客户端不写死 (老 Hub 没这条路由时页面报错提示)。
class SharedFilesSnapshot {
  const SharedFilesSnapshot({
    this.files = const <SharedFile>[],
    this.fileCount = 0,
    this.totalBytes = 0,
    this.maxFileBytes = 25 * 1024 * 1024,
    this.maxTenantBytes = 500 * 1024 * 1024,
    this.maxTenantFiles = 1000,
    this.allowedExtensions = const <String>[],
  });

  final List<SharedFile> files;
  final int fileCount;
  final int totalBytes;
  final int maxFileBytes;
  final int maxTenantBytes;
  final int maxTenantFiles;
  final List<String> allowedExtensions;

  factory SharedFilesSnapshot.fromJson(Map<String, dynamic> json) {
    final Map<String, dynamic> usage = asJsonMap(json['usage']);
    final Map<String, dynamic> limits = asJsonMap(json['limits']);
    final List<SharedFile> files = _parseMapList(json['files'])
        .map(SharedFile.fromJson)
        .where((SharedFile f) => f.fileId.isNotEmpty)
        .toList();
    return SharedFilesSnapshot(
      files: files,
      fileCount: readInt(usage, 'file_count') ?? files.length,
      totalBytes: readInt(usage, 'total_bytes') ?? 0,
      maxFileBytes: readInt(limits, 'max_file_bytes') ?? 25 * 1024 * 1024,
      maxTenantBytes:
          readInt(limits, 'max_tenant_bytes') ?? 500 * 1024 * 1024,
      maxTenantFiles: readInt(limits, 'max_tenant_files') ?? 1000,
      allowedExtensions: _parseStringList(limits['allowed_extensions']),
    );
  }
}

List<Map<String, dynamic>> _parseMapList(dynamic value) {
  if (value is List) {
    return value.map((dynamic item) => asJsonMap(item)).toList();
  }
  return <Map<String, dynamic>>[];
}

/// 工作流模板里的一步 (GET /workflows 行的 steps 元素, 只取看板要用的字段)。
class WorkflowStepDef {
  const WorkflowStepDef({
    required this.order,
    this.name = '',
    this.role = '',
    this.reviewer = '',
    this.paid = false,
  });

  final int order;
  final String name;
  final String role;

  /// 机械验收通过后复核本步的角色 (acceptance.reviewer); 空串 = 无复核。
  final String reviewer;

  /// 付费步 (budget_guard.paid); Hub 执行前会先建审批, 未批准不派发
  /// (如 comic-4step 的视频、配音步)。缺失按 false, 与 Hub 默认一致。
  final bool paid;

  factory WorkflowStepDef.fromJson(Map<String, dynamic> json) {
    return WorkflowStepDef(
      order: readInt(json, 'order') ?? 0,
      name: readString(json, 'name') ?? '',
      role: readString(json, 'role') ?? '',
      reviewer: readString(asJsonMap(json['acceptance']), 'reviewer') ?? '',
      paid: readBool(asJsonMap(json['budget_guard']), 'paid') ?? false,
    );
  }
}

/// 工作流模板 (GET /workflows 行: Hub 内置模板共 6 个, 客户端不能自定义)。
class WorkflowTemplate {
  const WorkflowTemplate({
    required this.workflowId,
    this.name = '',
    this.version = 0,
    this.steps = const <WorkflowStepDef>[],
    this.createdBy = 'builtin',
  });

  final String workflowId;
  final String name;
  final int version;
  final List<WorkflowStepDef> steps;
  final String createdBy;
  bool get isUserTemplate => createdBy == 'user';

  /// 模板里出现的角色 (先执行角色, 再复核角色), 按首次出现的顺序去重;
  /// 新建运行时每个角色绑一个 Agent (与 Hub 的校验一致, 缺一个 Hub 返回 400)。
  List<String> get roles {
    final List<String> out = <String>[];
    for (final WorkflowStepDef step in steps) {
      if (!out.contains(step.role)) out.add(step.role);
    }
    for (final WorkflowStepDef step in steps) {
      if (step.reviewer.isNotEmpty && !out.contains(step.reviewer)) {
        out.add(step.reviewer);
      }
    }
    return out;
  }

  /// 模板里的付费步骤 (budget_guard.paid), 按模板顺序; 执行前需批准。
  List<WorkflowStepDef> get paidSteps => <WorkflowStepDef>[
        for (final WorkflowStepDef step in steps)
          if (step.paid) step,
      ];

  bool get hasPaidSteps => steps.any((WorkflowStepDef step) => step.paid);

  /// 由 [reviewerRole] 复核的执行角色; 复核 Agent 不能与其中任一执行 Agent 相同。
  List<String> rolesReviewedBy(String reviewerRole) {
    return <String>[
      for (final WorkflowStepDef step in steps)
        if (step.reviewer == reviewerRole) step.role,
    ];
  }

  factory WorkflowTemplate.fromJson(Map<String, dynamic> json) {
    return WorkflowTemplate(
      workflowId: readString(json, 'id') ?? '',
      name: readString(json, 'name') ?? '',
      version: readInt(json, 'version') ?? 0,
      createdBy: readString(json, 'created_by') ?? 'builtin',
      steps: _parseMapList(json['steps'])
          .map(WorkflowStepDef.fromJson)
          .toList(),
    );
  }
}

/// 已通过 sha256 核对、流向下一步的产物 (run.steps[].artifacts 元素)。
class WorkflowArtifactLink {
  const WorkflowArtifactLink({
    required this.artifactId,
    this.taskId = '',
    this.sha256 = '',
    this.contentType = '',
    this.totalSize = 0,
    this.link = '',
  });

  final String artifactId;
  final String taskId;
  final String sha256;
  final String contentType;
  final int totalSize;

  /// Hub 读取路径 GET /tasks/{task_id}/artifacts/{artifact_id}。
  final String link;

  factory WorkflowArtifactLink.fromJson(Map<String, dynamic> json) {
    return WorkflowArtifactLink(
      artifactId: readString(json, 'artifact_id') ?? '',
      taskId: readString(json, 'task_id') ?? '',
      sha256: readString(json, 'sha256') ?? '',
      contentType: readString(json, 'content_type') ?? '',
      totalSize: readInt(json, 'total_size') ?? 0,
      link: readString(json, 'link') ?? '',
    );
  }
}

/// 验收 checklist 的一条结果 (由执行 Agent 在报告里给出, Hub 原样记录)。
class WorkflowChecklistResult {
  const WorkflowChecklistResult({
    required this.item,
    this.passed = false,
    this.note = '',
  });

  final String item;
  final bool passed;
  final String note;

  factory WorkflowChecklistResult.fromJson(Map<String, dynamic> json) {
    return WorkflowChecklistResult(
      item: readString(json, 'item') ?? '',
      passed: readBool(json, 'pass') ?? false,
      note: readString(json, 'note') ?? '',
    );
  }
}

/// run 里一步的状态 (run.steps 元素; status 为 pending / needs_approval /
/// dispatched / awaiting_review / passed / failed)。
class WorkflowStepRun {
  const WorkflowStepRun({
    required this.order,
    this.name = '',
    this.role = '',
    this.agentId = '',
    this.status = '',
    this.attempt = 0,
    this.maxAttempts = 0,
    this.currentTaskId,
    this.taskIds = const <String>[],
    this.approvalId,
    this.failureReason,
    this.artifacts = const <WorkflowArtifactLink>[],
    this.checklist = const <WorkflowChecklistResult>[],
    this.problems = const <String>[],
    this.acceptancePassed,
    this.reviewerRole,
    this.reviewerAgentId,
    this.reviewStatus,
  });

  final int order;
  final String name;
  final String role;
  final String agentId;
  final String status;
  final int attempt;
  final int maxAttempts;
  final String? currentTaskId;
  final List<String> taskIds;
  final String? approvalId;
  final String? failureReason;
  final List<WorkflowArtifactLink> artifacts;
  final List<WorkflowChecklistResult> checklist;
  final List<String> problems;

  /// 最近一次验收是否通过; 还没验收过或正在等待复核为 null。
  final bool? acceptancePassed;

  /// 复核本步的角色与绑定的复核 Agent (无复核为 null)。
  final String? reviewerRole;
  final String? reviewerAgentId;

  /// 最近一次复核状态: pending / granted / denied; 未进入复核为 null。
  final String? reviewStatus;

  factory WorkflowStepRun.fromJson(Map<String, dynamic> json) {
    final Map<String, dynamic> acceptance = asJsonMap(json['acceptance']);
    return WorkflowStepRun(
      order: readInt(json, 'order') ?? 0,
      name: readString(json, 'name') ?? '',
      role: readString(json, 'role') ?? '',
      agentId: readString(json, 'agent_id') ?? '',
      status: readString(json, 'status') ?? '',
      attempt: readInt(json, 'attempt') ?? 0,
      maxAttempts: readInt(json, 'max_attempts') ?? 0,
      currentTaskId: readString(json, 'current_task_id'),
      taskIds: _parseStringList(json['task_ids']),
      approvalId: readString(json, 'approval_id'),
      failureReason: readString(json, 'failure_reason'),
      artifacts: _parseMapList(json['artifacts'])
          .map(WorkflowArtifactLink.fromJson)
          .toList(),
      checklist: _parseMapList(acceptance['checklist'])
          .map(WorkflowChecklistResult.fromJson)
          .toList(),
      problems: _parseStringList(acceptance['problems']),
      acceptancePassed: readBool(acceptance, 'passed'),
      reviewerRole: readString(json, 'reviewer_role'),
      reviewerAgentId: readString(json, 'reviewer_agent_id'),
      reviewStatus: readString(asJsonMap(acceptance['review']), 'status'),
    );
  }
}

/// 工作流运行 (GET /workflow-runs 行; status 为 running / completed / failed /
/// paused / needs_approval, status_reason 说明卡在哪步及原因)。
class WorkflowRun {
  const WorkflowRun({
    required this.runId,
    this.workflowId = '',
    this.workflowName = '',
    this.goal = '',
    this.status = '',
    this.statusReason,
    this.currentStepIndex = 0,
    this.steps = const <WorkflowStepRun>[],
    this.createdAt,
    this.updatedAt,
  });

  final String runId;
  final String workflowId;
  final String workflowName;
  final String goal;
  final String status;
  final String? statusReason;
  final int currentStepIndex;
  final List<WorkflowStepRun> steps;
  final DateTime? createdAt;
  final DateTime? updatedAt;

  WorkflowStepRun? get currentStep =>
      (currentStepIndex >= 0 && currentStepIndex < steps.length)
          ? steps[currentStepIndex]
          : null;

  factory WorkflowRun.fromJson(Map<String, dynamic> json) {
    return WorkflowRun(
      runId: readString(json, 'run_id') ?? '',
      workflowId: readString(json, 'workflow_id') ?? '',
      workflowName: readString(json, 'workflow_name') ?? '',
      goal: readString(json, 'goal') ?? '',
      status: readString(json, 'status') ?? '',
      statusReason: readString(json, 'status_reason'),
      currentStepIndex: readInt(json, 'current_step_index') ?? 0,
      steps: _parseMapList(json['steps'])
          .map(WorkflowStepRun.fromJson)
          .toList(),
      createdAt: _parseDateTime(json['created_at']),
      updatedAt: _parseDateTime(json['updated_at']),
    );
  }
}
