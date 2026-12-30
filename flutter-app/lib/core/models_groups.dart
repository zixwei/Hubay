part of 'models.dart';

// ---------------------------------------------------------------------------
// 群聊 v0.1 (docs/group-chat-spec-v0.1.md §5): 解析方式与上面各类一致, 防御式,
// 字段缺失或类型不符时取默认值, 不抛 TypeError。

bool _parseBool(dynamic value) {
  if (value is bool) return value;
  if (value is num) return value != 0;
  return false;
}

/// 群成员 (GET /group-chats 行的 members / removed_members 元素)。
class GroupChatMember {
  const GroupChatMember({
    required this.agentId,
    this.name = '',
    this.product = '',
    this.status = '',
    this.agentStatus = '',
    this.addedAt,
    this.removedAt,
  });

  final String agentId;
  final String name;
  final String product;

  /// 群内状态: member / removed。
  final String status;

  /// 该 Agent 在 Hub 的准入状态 (Active / Suspended / ...), 缺失为空串。
  final String agentStatus;
  final DateTime? addedAt;
  final DateTime? removedAt;

  String get displayName => name.isEmpty ? agentId : name;
  String get productLabel => _productLabel(displayName, product);
  bool get isActiveAgent => agentStatus.toLowerCase() == 'active';

  factory GroupChatMember.fromJson(Map<String, dynamic> json) {
    return GroupChatMember(
      agentId: readString(json, 'agent_id') ?? '',
      name: readString(json, 'name') ?? '',
      product: readString(json, 'product') ?? '',
      status: readString(json, 'status') ?? '',
      agentStatus: readString(json, 'agent_status') ?? '',
      addedAt: _parseDateTime(json['added_at']),
      removedAt: _parseDateTime(json['removed_at']),
    );
  }
}

/// 群聊 (GET /group-chats 行 / GET /group-chats/{id})。群聊是会话容器, 不是
/// 任务也不是 agent; task_ids 是本群映射的全部任务, 用来把 task.* 事件归到群,
/// 也用来让单聊面板排除群任务。
class GroupChat {
  const GroupChat({
    required this.chatId,
    this.name = '',
    this.status = '',
    this.pinnedAt,
    this.createdAt,
    this.updatedAt,
    this.lastActivityAt,
    this.members = const <GroupChatMember>[],
    this.removedMembers = const <GroupChatMember>[],
    this.taskIds = const <String>[],
    this.openTaskCount = 0,
    this.previewWho = '',
    this.previewText = '',
  });

  final String chatId;
  final String name;
  final String status;
  final DateTime? pinnedAt;
  final DateTime? createdAt;
  final DateTime? updatedAt;
  final DateTime? lastActivityAt;
  final List<GroupChatMember> members;
  final List<GroupChatMember> removedMembers;
  final List<String> taskIds;

  /// 本群映射任务里仍未完成 (submitted/working) 的数量, 删群确认框要显示。
  final int openTaskCount;

  /// 最后一条预览 (last_message_preview.who / .text), 没有时为空串。
  final String previewWho;
  final String previewText;

  bool get isPinned => pinnedAt != null;

  String get preview =>
      previewText.isEmpty ? '' : (previewWho.isEmpty ? previewText : '$previewWho: $previewText');

  factory GroupChat.fromJson(Map<String, dynamic> json) {
    final Map<String, dynamic> preview = asJsonMap(json['last_message_preview']);
    return GroupChat(
      chatId: readString(json, 'chat_id') ?? '',
      name: readString(json, 'name') ?? '',
      status: readString(json, 'status') ?? '',
      pinnedAt: _parseDateTime(json['pinned_at']),
      createdAt: _parseDateTime(json['created_at']),
      updatedAt: _parseDateTime(json['updated_at']),
      lastActivityAt: _parseDateTime(json['last_activity_at']),
      members: _parseMapList(json['members'])
          .map(GroupChatMember.fromJson)
          .toList(),
      removedMembers: _parseMapList(json['removed_members'])
          .map(GroupChatMember.fromJson)
          .toList(),
      taskIds: _parseStringList(json['task_ids']),
      openTaskCount: readInt(json, 'open_task_count') ?? 0,
      previewWho: readString(preview, 'who') ?? '',
      previewText: readString(preview, 'text') ?? '',
    );
  }
}

/// 一条群消息对一个收件成员的投递结果 (deliveries 元素):
/// mode 为 dispatched / appended / skipped, skipped 必带 reason。
class GroupDelivery {
  const GroupDelivery({
    required this.agentId,
    this.mode = '',
    this.taskId,
    this.reason,
  });

  final String agentId;
  final String mode;
  final String? taskId;
  final String? reason;

  bool get skipped => mode == 'skipped';

  factory GroupDelivery.fromJson(Map<String, dynamic> json) {
    return GroupDelivery(
      agentId: readString(json, 'agent_id') ?? '',
      mode: readString(json, 'mode') ?? '',
      taskId: readString(json, 'task_id'),
      reason: readString(json, 'reason'),
    );
  }
}

/// 群时间线条目 (GET /group-chats/{id}/timeline 的 entries 元素)。
/// kind: message = 主人发言; reply = 成员在自己群任务上的回复;
/// system = 群任务失败/取消。
class GroupTimelineEntry {
  const GroupTimelineEntry({
    required this.kind,
    this.entryId = '',
    this.createdAt,
    this.text = '',
    this.groupMessageId,
    this.clientIdempotencyKey,
    this.mentions = const <String>[],
    this.deliveries = const <GroupDelivery>[],
    this.awaitingReplyAgentIds = const <String>[],
    this.ackedAgentIds = const <String>[],
    this.isAck = false,
    this.senderAgentId = '',
    this.senderName = '',
    this.agentId = '',
    this.agentName = '',
    this.memberRemoved = false,
    this.taskId,
    this.taskKind = '',
    this.taskStatus = '',
    this.eventType = '',
    this.inReplyTo,
    this.status = '',
    this.failureReason,
  });

  final String kind;
  final String entryId;
  final DateTime? createdAt;
  final String text;
  final String? groupMessageId;

  /// 发送时的 client key (message 条目): 乐观气泡按它对账撤下 (#pbluyv);
  /// 旧 Hub 不返回时为 null, 前端退回 groupMessageId 对账。
  final String? clientIdempotencyKey;
  final List<String> mentions;
  final List<GroupDelivery> deliveries;

  /// 已投递但还没回复的成员 (只出现在 message 条目上), 不伪造回复。
  final List<String> awaitingReplyAgentIds;

  /// 已投递、已自动 ack、还没实质回复的成员 (message 条目);
  /// 与 awaitingReplyAgentIds 互斥, 实质回复后两边都移出。
  final List<String> ackedAgentIds;

  /// 自动 ack 条目: 状态不是正文, 渲染成紧凑状态行不进气泡。
  /// 旧 Hub 不返回时为 false, 按旧气泡渲染。
  final bool isAck;

  /// message 条目的发送成员 (主人发送为空串)。
  final String senderAgentId;
  final String senderName;
  final String agentId;
  final String agentName;
  final bool memberRemoved;
  final String? taskId;

  /// 映射种类: dispatch / handoff。
  final String taskKind;

  /// 回复所在任务的当前状态 (reply 条目), "转交给…" 只对 completed 可点。
  final String taskStatus;
  final String eventType;
  final String? inReplyTo;

  /// system 条目的任务状态 (failed / cancelled)。
  final String status;
  final String? failureReason;

  bool get isMessage => kind == 'message';
  bool get isReply => kind == 'reply';
  bool get isSystem => kind == 'system';
  bool get isOwnMessage => isMessage && senderAgentId.isEmpty;
  String get displayName => agentName.isEmpty ? agentId : agentName;
  String get senderDisplayName =>
      senderName.isEmpty ? senderAgentId : senderName;

  /// ack 状态行里显示谁已接: reply 用 agent, message 用 sender,
  /// 主人转发的 ack 没有 sender 时从正文不猜名字, 显示空串由界面兜底。
  String get ackDisplayName =>
      isReply ? displayName : senderDisplayName;

  factory GroupTimelineEntry.fromJson(Map<String, dynamic> json) {
    return GroupTimelineEntry(
      kind: readString(json, 'kind') ?? '',
      entryId: readString(json, 'entry_id') ?? '',
      createdAt: _parseDateTime(json['created_at']),
      text: readString(json, 'text') ?? '',
      groupMessageId: readString(json, 'group_message_id'),
      clientIdempotencyKey: readString(json, 'client_idempotency_key'),
      mentions: _parseStringList(json['mentions']),
      deliveries: _parseMapList(json['deliveries'])
          .map(GroupDelivery.fromJson)
          .toList(),
      awaitingReplyAgentIds: _parseStringList(json['awaiting_reply_agent_ids']),
      ackedAgentIds: _parseStringList(json['acked_agent_ids']),
      isAck: _parseBool(json['is_ack']),
      senderAgentId: readString(json, 'sender_agent_id') ?? '',
      senderName: readString(json, 'sender_name') ?? '',
      agentId: readString(json, 'agent_id') ?? '',
      agentName: readString(json, 'agent_name') ?? '',
      memberRemoved: _parseBool(json['member_removed']),
      taskId: readString(json, 'task_id'),
      taskKind: readString(json, 'task_kind') ?? '',
      taskStatus: readString(json, 'task_status') ?? '',
      eventType: readString(json, 'event_type') ?? '',
      inReplyTo: readString(json, 'in_reply_to'),
      status: readString(json, 'status') ?? '',
      failureReason: readString(json, 'failure_reason'),
    );
  }
}

/// 群 Files 条目 (GET /group-chats/{id}/files 行: 产物 _public 形状 + agent_id
/// + link); 下载仍走 GET /tasks/{task_id}/artifacts/{artifact_id}。
class GroupFile {
  const GroupFile({
    required this.artifactId,
    this.taskId = '',
    this.agentId = '',
    this.agentName = '',
    this.contentType = '',
    this.totalSize = 0,
    this.status = '',
    this.link = '',
    this.createdAt,
  });

  final String artifactId;
  final String taskId;
  final String agentId;
  final String agentName;
  final String contentType;
  final int totalSize;
  final String status;
  final String link;
  final DateTime? createdAt;

  factory GroupFile.fromJson(Map<String, dynamic> json) {
    return GroupFile(
      artifactId: readString(json, 'artifact_id') ?? '',
      taskId: readString(json, 'task_id') ?? '',
      agentId: readString(json, 'agent_id') ?? '',
      agentName: readString(json, 'agent_name') ?? '',
      contentType: readString(json, 'content_type') ?? '',
      totalSize: readInt(json, 'total_size') ?? 0,
      status: readString(json, 'status') ?? '',
      link: readString(json, 'link') ?? '',
      createdAt: _parseDateTime(json['created_at']),
    );
  }
}

/// POST /group-chats/{id}/messages 的响应 (stored=false = 同键重发)。
class GroupMessageSendResult {
  const GroupMessageSendResult({
    required this.groupMessageId,
    this.deliveries = const <GroupDelivery>[],
    this.stored = true,
  });

  final String groupMessageId;
  final List<GroupDelivery> deliveries;
  final bool stored;

  factory GroupMessageSendResult.fromJson(Map<String, dynamic> json) {
    final dynamic rawStored = json['stored'];
    return GroupMessageSendResult(
      groupMessageId: readString(json, 'group_message_id') ?? '',
      deliveries: _parseMapList(json['deliveries'])
          .map(GroupDelivery.fromJson)
          .toList(),
      stored: rawStored is bool ? rawStored : true,
    );
  }
}

/// P0 舰队协调 (GET /fleet/board, octopus.fleet): 心跳表一行。
/// 状态五种: working / blocked / idle / done / lost; lost 只能由别人判。
class FleetHeartbeat {
  const FleetHeartbeat({
    required this.role,
    this.status = '',
    this.attemptId,
    this.at,
    this.leaseExpires,
    this.progress = '',
    this.overdue = false,
    this.leaseExpired = false,
    this.line = '',
    this.presenceState = '',
  });

  final String role;
  final String status;
  final String? attemptId;
  final DateTime? at;
  final DateTime? leaseExpires;
  final String progress;

  /// 持有租约却超过 30 分钟没心跳 (Hub 按 P0 常量算好, 客户端不重算)。
  final bool overdue;

  /// 后端判租约已过期 (heartbeat_view.lease_expired, 只有持有中才真)。
  /// 前端过期红标双条件之一 (taskflow 第 3 步 B6)。
  final bool leaseExpired;

  /// 后端拼好的心跳一行 (heartbeat_view.line), 卡面原样呈现。
  final String line;

  /// 租约心跳口径的 presence_state (online/lease_expired/offline),
  /// 不是 presence 条的六态, 两处不混 (B5)。
  final String presenceState;

  factory FleetHeartbeat.fromJson(Map<String, dynamic> json) {
    return FleetHeartbeat(
      role: readString(json, 'role') ?? '',
      status: readString(json, 'status') ?? '',
      attemptId: readString(json, 'attempt_id'),
      at: _parseDateTime(json['at']),
      leaseExpires: _parseDateTime(json['lease_expires']),
      progress: readString(json, 'progress') ?? '',
      overdue: readBool(json, 'overdue') ?? false,
      leaseExpired: readBool(json, 'lease_expired') ?? false,
      line: readString(json, 'line') ?? '',
      presenceState: readString(json, 'presence_state') ?? '',
    );
  }
}

/// P0 任务卡 (与 Hub 任务分开; hubTaskId 为关联的 Hub 任务)。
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
class FleetPresenceEntry {
  const FleetPresenceEntry({
    required this.agentId,
    this.name = '',
    this.state = '',
    this.at,
    this.source,
  });

  final String agentId;
  final String name;
  final String state;
  final DateTime? at;
  final String? source;

  factory FleetPresenceEntry.fromJson(Map<String, dynamic> json) {
    return FleetPresenceEntry(
      agentId: readString(json, 'agent_id') ?? '',
      name: readString(json, 'name') ?? '',
      state: readString(json, 'state') ?? '',
      at: _parseDateTime(json['at']),
      source: readString(json, 'source'),
    );
  }
}

/// 未回清单一行 (GET /fleet/named-acks)。只读呈现, 前端无 ack
/// 入口 (ack 只认 agent key 本人, B8)。
class FleetNamedAck {
  const FleetNamedAck({
    this.namedFor = '',
    this.sender = '',
    this.channel = '',
    this.messageRef = '',
    this.state = '',
    this.createdAt,
    this.remindedAt,
    this.escalatedAt,
  });

  final String namedFor;
  final String sender;
  final String channel;
  final String messageRef;
  final String state;
  final DateTime? createdAt;
  final DateTime? remindedAt;
  final DateTime? escalatedAt;

  factory FleetNamedAck.fromJson(Map<String, dynamic> json) {
    return FleetNamedAck(
      namedFor: readString(json, 'named_for') ?? '',
      sender: readString(json, 'sender') ?? '',
      channel: readString(json, 'channel') ?? '',
      messageRef: readString(json, 'message_ref') ?? '',
      state: readString(json, 'state') ?? '',
      createdAt: _parseDateTime(json['created_at']),
      remindedAt: _parseDateTime(json['reminded_at']),
      escalatedAt: _parseDateTime(json['escalated_at']),
    );
  }
}

/// GET /fleet/board 的只读视图。Hub 未升级 (404) 时用
/// FleetBoard.oldHub (新字段全 missing, 显未知不显 0)。
class FleetBoard {
  const FleetBoard({
    this.tasks = const <FleetTask>[],
    this.heartbeats = const <FleetHeartbeat>[],
    this.actionCards = const <FleetActionCard>[],
    this.inReview = const <String>[],
    this.pendingHandoff = const <String>[],
    this.claimable = const <String>[],
    this.questions = const <FleetQuestion>[],
    this.namedAcksOpen,
    this.namedAcksOldestSeconds,
    this.presenceCore = const <FleetPresenceEntry>[],
    this.presenceOthers = const <FleetPresenceEntry>[],
    this.fieldStates = const <String, FleetFieldState>{},
    this.serverTime,
  });

  static const FleetBoard empty = FleetBoard();

  /// 老 Hub 无 /fleet/board 路由 (404): 五视图骨架常在, 新字段
  /// 全标 missing (B7), 不冒充空板。
  static const FleetBoard oldHub = FleetBoard(
    fieldStates: <String, FleetFieldState>{
      'claimable': FleetFieldState.missing,
      'questions': FleetFieldState.missing,
      'named_acks': FleetFieldState.missing,
      'presence': FleetFieldState.missing,
    },
  );

  final List<FleetTask> tasks;
  final List<FleetHeartbeat> heartbeats;
  final List<FleetActionCard> actionCards;
  final List<String> inReview;
  final List<String> pendingHandoff;

  /// 可领卡 id, 后端优先级序原样 (前端不重排, B2)。
  final List<String> claimable;
  final List<FleetQuestion> questions;

  /// 未回计数/最老秒数: null = 未知 (缺失或坏形状), 不显 0。
  final int? namedAcksOpen;
  final int? namedAcksOldestSeconds;
  final List<FleetPresenceEntry> presenceCore;
  final List<FleetPresenceEntry> presenceOthers;

  /// 单字段形状状态, 键: claimable/questions/named_acks/presence。
  /// 无键 = ok。
  final Map<String, FleetFieldState> fieldStates;

  /// 服务端时间锚 (响应 server_time 字段或 Date 头, B6);
  /// null = 未校准, 页面降级设备时钟并明示。
  final DateTime? serverTime;

  FleetFieldState fieldState(String key) =>
      fieldStates[key] ?? FleetFieldState.ok;

  List<FleetTask> get inReviewTasks =>
      tasks.where((FleetTask t) => t.status == 'in_review').toList();

  List<FleetTask> get pendingHandoffTasks =>
      tasks.where((FleetTask t) => t.status == 'pending_handoff').toList();

  /// 其余任务卡 (待领/挂起/完成/作废等), 任务页也要看得见状态。
  List<FleetTask> get otherTasks => tasks
      .where((FleetTask t) =>
          t.status != 'in_review' &&
          t.status != 'pending_handoff' &&
          t.leaseExpires == null)
      .toList();

  /// 持有租约的任务 (claimed / in_progress / blocked), 按到期时间排序。
  List<FleetTask> get leasedTasks {
    final List<FleetTask> out =
        tasks.where((FleetTask t) => t.leaseExpires != null).toList();
    out.sort((FleetTask a, FleetTask b) =>
        a.leaseExpires!.compareTo(b.leaseExpires!));
    return out;
  }

  FleetHeartbeat? heartbeatFor(String role) {
    final String key = role.trim().toLowerCase();
    for (final FleetHeartbeat h in heartbeats) {
      if (h.role == key) return h;
    }
    return null;
  }

  FleetActionCard? cardForApproval(String approvalId) {
    for (final FleetActionCard c in actionCards) {
      if (c.approvalId == approvalId) return c;
    }
    return null;
  }

  FleetBoard copyWith({
    List<String>? claimable,
    List<FleetQuestion>? questions,
    int? namedAcksOpen,
    int? namedAcksOldestSeconds,
    List<FleetPresenceEntry>? presenceCore,
    List<FleetPresenceEntry>? presenceOthers,
    Map<String, FleetFieldState>? fieldStates,
    DateTime? serverTime,
  }) {
    return FleetBoard(
      tasks: tasks,
      heartbeats: heartbeats,
      actionCards: actionCards,
      inReview: inReview,
      pendingHandoff: pendingHandoff,
      claimable: claimable ?? this.claimable,
      questions: questions ?? this.questions,
      namedAcksOpen: namedAcksOpen ?? this.namedAcksOpen,
      namedAcksOldestSeconds:
          namedAcksOldestSeconds ?? this.namedAcksOldestSeconds,
      presenceCore: presenceCore ?? this.presenceCore,
      presenceOthers: presenceOthers ?? this.presenceOthers,
      fieldStates: fieldStates ?? this.fieldStates,
      serverTime: serverTime ?? this.serverTime,
    );
  }

  factory FleetBoard.fromJson(Map<String, dynamic> json) {
    // B-P1-R2 肢2: degraded 200 不得冒充 settled 空板。tasks 本身
    // 坏形状抛 ApiException 走整板 stale 路 (B7), 不宣称全部处理
    // 完。老 Hub 无 fleet 路由的 404 归 oldHub 在 getFleetBoard
    // 保留, 不经此处。新字段 (claimable/questions/named_acks/
    // presence) 缺失/坏形状按 B7 单字段标 missing/bad, 不整板抛。
    ApiException badFormat() => ApiException(
          statusCode: null,
          code: 'bad_format',
          message: tr('Hub 返回的数据格式错误, 请稍后重试'),
        );
    final Object? rawTasks = json['tasks'];
    if (rawTasks is! List) throw badFormat();
    final List<FleetTask> tasks = <FleetTask>[];
    for (final Object? row in rawTasks) {
      if (row is! Map) throw badFormat();
      final Object? taskId = row['task_id'];
      final Object? status = row['status'];
      if (taskId is! String || taskId.isEmpty) throw badFormat();
      // B7 v3: 单卡 status 坏形状归一未知状态小节不整板 stale;
      // task_id 是身份字段, 坏形状仍整板 stale 不编造卡。
      final Map<String, dynamic> card = asJsonMap(row);
      if (status is! String) card['status'] = '';
      tasks.add(FleetTask.fromJson(card));
    }
    final Set<String> taskIds = tasks.map((FleetTask t) => t.taskId).toSet();
    final Map<String, FleetFieldState> states =
        <String, FleetFieldState>{};

    // B7 v3: in_review/pending_handoff 缺失或坏形状由 tasks
    // status 派生兜底加 stale 点, 不标未知不整板 stale; 字段
    // 正常以字段为准, 与派生不一致以字段为准加 stale 点。
    List<String> idList(String key, String status) {
      final List<String> derived = <String>[
        for (final FleetTask t in tasks)
          if (t.status == status) t.taskId,
      ];
      final Object? raw = json[key];
      if (raw == null) {
        states[key] = FleetFieldState.bad;
        return derived;
      }
      if (raw is! List) {
        states[key] = FleetFieldState.bad;
        return derived;
      }
      final List<String> out = <String>[];
      bool dropped = false;
      for (final Object? e in raw) {
        if (e is String && taskIds.contains(e)) {
          out.add(e);
        } else {
          dropped = true;
        }
      }
      if (dropped || out.toSet().length != derived.toSet().length ||
          !out.toSet().containsAll(derived)) {
        states[key] = FleetFieldState.bad;
      }
      return out;
    }

    // claimable: 缺失 missing / 非数组或元素非字符串 bad (单字段)。
    List<String> claimable = const <String>[];
    if (!json.containsKey('claimable')) {
      states['claimable'] = FleetFieldState.missing;
    } else if (json['claimable'] is List) {
      // B-1 去重保首见序; B7 v3 元素非字符串/id 不在 tasks 集
      // 丢弃加 stale 点, 其余照常。
      final Set<String> seen = <String>{};
      bool dropped = false;
      claimable = <String>[];
      for (final Object? e in json['claimable'] as List) {
        if (e is String && taskIds.contains(e)) {
          if (seen.add(e)) claimable.add(e);
        } else {
          dropped = true;
        }
      }
      if (dropped) states['claimable'] = FleetFieldState.bad;
    } else {
      states['claimable'] = FleetFieldState.bad;
    }

    // questions: 缺失 missing / 非数组或元素非对象 bad。
    List<FleetQuestion> questions = const <FleetQuestion>[];
    if (!json.containsKey('questions')) {
      states['questions'] = FleetFieldState.missing;
    } else if (json['questions'] is List) {
      // B7 v3 元素非对象丢一留余加 stale 点。
      bool dropped = false;
      questions = <FleetQuestion>[];
      for (final Object? e in json['questions'] as List) {
        if (e is Map) {
          questions.add(FleetQuestion.fromJson(asJsonMap(e)));
        } else {
          dropped = true;
        }
      }
      if (dropped) states['questions'] = FleetFieldState.bad;
    } else {
      states['questions'] = FleetFieldState.bad;
    }

    // named_acks_open/oldest: 两字段同组。open 缺失 missing;
    // B-2 规范化层数值范围校验: 必须是非负整数 (有限, 无小数,
    // 不超 2^53-1 精确整数界), 负数/小数/超大/NaN/Infinity
    // 一律 bad, 不截断不渲染。oldest 可为 null (无未回)。
    bool nonNegInt(Object? v) =>
        v is num &&
        v.isFinite &&
        v >= 0 &&
        v <= 9007199254740991 &&
        v == v.truncate();
    int? namedOpen;
    int? namedOldest;
    if (!json.containsKey('named_acks_open')) {
      states['named_acks'] = FleetFieldState.missing;
    } else if (nonNegInt(json['named_acks_open']) &&
        (json['named_acks_oldest_open_seconds'] == null ||
            nonNegInt(json['named_acks_oldest_open_seconds']))) {
      namedOpen = (json['named_acks_open'] as num).toInt();
      final Object? oldest = json['named_acks_oldest_open_seconds'];
      namedOldest = oldest is num ? oldest.toInt() : null;
    } else {
      states['named_acks'] = FleetFieldState.bad;
    }

    // presence: 缺失 missing / 非对象或 core/others 非数组 bad。
    List<FleetPresenceEntry> presenceCore = const <FleetPresenceEntry>[];
    List<FleetPresenceEntry> presenceOthers = const <FleetPresenceEntry>[];
    if (!json.containsKey('presence')) {
      states['presence'] = FleetFieldState.missing;
    } else {
      final Object? rawPresence = json['presence'];
      if (rawPresence is Map &&
          rawPresence['core'] is List &&
          rawPresence['others'] is List) {
        bool dropped = false;
        List<FleetPresenceEntry> entries(Object? v) {
          final List<FleetPresenceEntry> out = <FleetPresenceEntry>[];
          for (final Object? e in v as List) {
            if (e is Map) {
              out.add(FleetPresenceEntry.fromJson(asJsonMap(e)));
            } else {
              dropped = true;
            }
          }
          return out;
        }
        presenceCore = entries(rawPresence['core']);
        presenceOthers = entries(rawPresence['others']);
        if (dropped) states['presence'] = FleetFieldState.bad;
      } else {
        states['presence'] = FleetFieldState.bad;
      }
    }

    // B7 v3: heartbeats/action_cards 缺失缺省空不 stale;
    // 非数组单区 stale (bad), 元素非对象丢弃加 stale 点。
    for (final String key in <String>['heartbeats', 'action_cards']) {
      final Object? raw = json[key];
      if (raw != null &&
          (raw is! List || raw.any((Object? e) => e is! Map))) {
        states[key] = FleetFieldState.bad;
      }
    }
    List<T> list<T>(String key, T Function(Map<String, dynamic>) f) =>
        asJsonList(json[key])
            .whereType<Map>()
            .map((Map e) => f(asJsonMap(e)))
            .toList();
    return FleetBoard(
      tasks: tasks,
      heartbeats: list<FleetHeartbeat>('heartbeats', FleetHeartbeat.fromJson),
      actionCards: list<FleetActionCard>('action_cards', FleetActionCard.fromJson),
      inReview: idList('in_review', 'in_review'),
      pendingHandoff: idList('pending_handoff', 'pending_handoff'),
      claimable: claimable,
      questions: questions,
      namedAcksOpen: namedOpen,
      namedAcksOldestSeconds: namedOldest,
      presenceCore: presenceCore,
      presenceOthers: presenceOthers,
      fieldStates: states,
      serverTime: _parseDateTime(json['server_time']),
    );
  }
}

/// 中文标签: P0 心跳状态。
String fleetHeartbeatLabel(String status) {
  switch (status) {
    case 'working':
      return tr('工作中');
    case 'blocked':
      return tr('卡住');
    case 'idle':
      return tr('空闲');
    case 'done':
      return tr('完成');
    case 'lost':
      return tr('失联');
    default:
      return status;
  }
}

/// 中文标签: P0 任务状态。
String fleetTaskStatusLabel(String status) {
  switch (status) {
    case 'open':
      return tr('等人接');
    case 'pending_handoff':
      return tr('待接手');
    case 'claimed':
      return tr('已有人接');
    case 'in_progress':
      return tr('进行中');
    case 'blocked':
      return tr('卡住');
    case 'in_review':
      return tr('等验收');
    case 'done':
      return tr('完成');
    case 'suspended':
      return tr('先放一放');
    case 'void':
      return tr('已取消');
    default:
      return status;
  }
}

/// 租约剩余时间的大白话 (已过期 / 剩 N 分钟 / 剩 H 小时 M 分)。
String fleetLeaseText(DateTime? expires, {DateTime? now}) {
  if (expires == null) return tr('无租约');
  final DateTime n = (now ?? DateTime.now()).toUtc();
  final Duration left = expires.toUtc().difference(n);
  if (left.isNegative) return tr('租约已过期');
  final int minutes = left.inMinutes;
  if (minutes < 60) return trf('租约剩 {0} 分钟', <Object?>[minutes]);
  return trf('租约剩 {0} 小时 {1} 分', <Object?>[minutes ~/ 60, minutes % 60]);
}
