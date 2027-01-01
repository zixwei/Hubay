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
