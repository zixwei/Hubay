part of 'api_client.dart';

/// /bootstrap 首屏快照: 任一分区可为 null (服务端降级或形状
/// 不对), 调用方对 null 分区回退单端点。
class BootstrapSnapshot {
  const BootstrapSnapshot(
      {this.agents, this.tasks, this.groupChats, this.needsYou});
  final List<Agent>? agents;
  final List<TaskItem>? tasks;
  final List<GroupChat>? groupChats;
  final Map<String, dynamic>? needsYou;
}

/// 群消息标记 (GET /group-chats/{id}/messages/states): 编辑时间、
/// 撤回/删除模式、Pin 列表, 按条目 id 索引。模型放这里是因为
/// models.dart 不在本切片可改范围。
class GroupMessageStates {
  const GroupMessageStates({
    this.edited = const <String, String>{},
    this.deleted = const <String, String>{},
    this.pinned = const <String>[],
  });

  final Map<String, String> edited;

  /// message_id -> recall | delete。
  final Map<String, String> deleted;
  final List<String> pinned;

  factory GroupMessageStates.fromJson(Map<String, dynamic> json) {
    Map<String, String> strMap(Object? v) => v is Map
        ? <String, String>{
            for (final MapEntry<dynamic, dynamic> e in v.entries)
              e.key.toString(): e.value.toString(),
          }
        : <String, String>{};
    final Object? pinnedRaw = json['pinned'];
    return GroupMessageStates(
      edited: strMap(json['edited']),
      deleted: strMap(json['deleted']),
      pinned: pinnedRaw is List
          ? pinnedRaw.map((Object? e) => e.toString()).toList()
          : const <String>[],
    );
  }
}

/// Agents 首屏三区结果 (bootstrap 探针 + approvals 并发, 分区回退后)。
class AgentsHomeData {
  const AgentsHomeData({
    required this.agents,
    required this.tasks,
    required this.approvals,
  });
  final List<Agent> agents;
  final List<TaskItem> tasks;
  final List<Approval> approvals;
}
