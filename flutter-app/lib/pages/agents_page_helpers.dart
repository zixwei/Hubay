part of 'agents_page.dart';

/// 状态灯 (主人 2026-12-21 定): 空闲绿, 运行中黄, 离线红;
/// 等批准保持橙, 与运行中黄区分。
Color agentStateColor(AgentState s) {
  switch (s) {
    case AgentState.running:
      return AppColors.statusYellow;
    case AgentState.idle:
      return AppColors.statusGreen;
    case AgentState.waiting:
      return AppColors.statusAmber;
    case AgentState.offline:
      return AppColors.statusRed;
    case AgentState.unknown:
      return AppColors.statusAmber;
  }
}

/// 负载上限 (§4.3: 进行中任务数 / 上限 5)。
const int kAgentLoadLimit = 5;

/// 连接弹窗整条操作 (读安全存储 + 请求 Hub + 写本机记录) 的总超时。
/// Dio 的连接/接收超时只管网络一段: 安全存储读/写挂住时请求根本没
/// 发出, 按钮会一直灰着像卡死 (2026-12-15 Gemini 真机)。整条链
/// 套总超时, 到点给人话错误并复位按钮, 用户可再点一次。
const Duration kConnectDialogTimeout = Duration(seconds: 45);

/// 已存在/超时都算档案已建好, 直接进生成连接码一步 (幂等重试)。
bool connectRegisterCountsAsDone(ApiException e) =>
    e.message.contains('already registered') || e.code == 'timeout';

/// 连接等候态自动确认: 生成连接码后轮询成员列表, 该成员 Active 且
/// last_seen 晚于生成码时刻, 才算它真 redeem 并 heartbeat 过了
/// (redeem 后脚本自动 heartbeat 自检)。档案预建、旧连接的
/// last_seen 早于本次生成码不算, 不拿状态显示冒充连上。边界:
/// 给已在线成员重连时, 它旧连接的 heartbeat 也会刷新 last_seen,
/// 可能提前确认; 那种情况以它在 Hubay 里回话为准。
bool connectWaitConfirmed(Agent? agent, DateTime codeGeneratedAt) {
  if (agent == null) return false;
  if (agent.status.toLowerCase() != 'active') return false;
  final DateTime? seen = agent.lastSeenAt;
  if (seen == null) return false;
  return !seen.isBefore(codeGeneratedAt);
}

/// 1:1 对话只认双方: 参与者集恰为 {console, 对方} 的任务才是单聊。
/// 服务端下发 participant_agent_ids; 旧 Hub 无此字段时退 creator 代理
/// (发送前复核 fail-closed, 见 _deliver)。console 是用户本人身份。
bool isDirectConversationTask(TaskItem t, String agentId) {
  if (agentId.isEmpty || t.agentId != agentId) return false;
  final List<String>? parts = t.participantAgentIds;
  if (parts != null) {
    return parts.isNotEmpty &&
        parts.contains(agentId) &&
        parts.every((String id) => id == 'console' || id == agentId);
  }
  final String? creator = t.createdByAgentId;
  return creator == null || creator == 'console' || creator == agentId;
}

/// 消息对对判定: console->agent / agent->console / agent->agent 旧自收件。
/// 第三方收发、系统信封 console->console、recipient='' 降级族剔除。
bool isDirectMessage(TaskMessage m, String agentId) {
  if (agentId.isEmpty) return false;
  final String from = m.senderAgentId;
  final String to = m.recipientAgentId;
  return (from == 'console' && to == agentId) ||
      (from == agentId && to == 'console') ||
      (from == agentId && to == agentId) ||
      (from == 'console' && to == 'console' && m.eventType == 'task.body');
}

List<TaskMessage> directConversationMessages(
    List<TaskMessage> msgs, String agentId) {
  return msgs.where((TaskMessage m) => isDirectMessage(m, agentId)).toList();
}

/// 发送前复核原始消息集: 任一第三方收发即共享任务, 不得往里发。
bool hasThirdPartyMessage(List<TaskMessage> msgs, String agentId) {
  return msgs.any((TaskMessage m) =>
      (m.senderAgentId.isNotEmpty &&
          m.senderAgentId != 'console' &&
          m.senderAgentId != agentId) ||
      (m.recipientAgentId.isNotEmpty &&
          m.recipientAgentId != 'console' &&
          m.recipientAgentId != agentId));
}

/// 拖动落位 (#yta086): ReorderableListView 的 newIndex 是移除前坐标,
/// 向下拖时要减一。越界/原地不动都原样返回。
List<String> reorderVisibleIds(
    List<String> visibleIds, int oldIndex, int newIndex) {
  final List<String> out = List<String>.of(visibleIds);
  if (oldIndex < 0 || oldIndex >= out.length) return out;
  int target = newIndex;
  if (target > oldIndex) target -= 1;
  target = target.clamp(0, out.length - 1);
  if (target == oldIndex) return out;
  out.insert(target, out.removeAt(oldIndex));
  return out;
}

/// 把可见段的新顺序并回完整成员顺序: 不可见的成员 (主聊槽位) 位置
/// 不动, 可见成员按新顺序填回它们原来占的槽位。存 Hub 的是完整顺序,
/// 多端与重启一致。
List<String> mergeReorderedIds(
    List<String> fullIds, List<String> visibleIds, List<String> newVisibleIds) {
  final Set<String> visible = visibleIds.toSet();
  int next = 0;
  return <String>[
    for (final String id in fullIds)
      if (visible.contains(id)) newVisibleIds[next++] else id,
  ];
}

