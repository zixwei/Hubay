part of 'api_client.dart';

mixin _ApiGroups on _ApiClientCore {
  /// 类型化接口: 群聊 v0.1 (docs/group-chat-spec-v0.1.md §3.1)。动作一律
  /// POST 子路径, 只用现有 get/post, 不引入 PATCH/DELETE; 全走租户密钥。
  Future<List<GroupChat>> listGroupChats() async {
    final List<dynamic> data = await getList('/group-chats');
    return data
        .map((dynamic item) => GroupChat.fromJson(_asListItem(item)))
        .toList();
  }

  Future<GroupChat> getGroupChat(String chatId) async {
    final Map<String, dynamic> data = await get('/group-chats/${_enc(chatId)}');
    return GroupChat.fromJson(data);
  }

  /// POST /group-chats: 同一 [clientIdempotencyKey] 重发返回原群 (stored=false)。
  Future<GroupChat> createGroupChat({
    String? name,
    required List<String> agentIds,
    required String clientIdempotencyKey,
  }) async {
    final Map<String, dynamic> data =
        await post('/group-chats', data: <String, dynamic>{
      if (name != null && name.trim().isNotEmpty) 'name': name.trim(),
      'agent_ids': agentIds,
      'client_idempotency_key': clientIdempotencyKey,
    });
    return GroupChat.fromJson(data);
  }

  Future<GroupChat> renameGroupChat(String chatId, String name) async {
    final Map<String, dynamic> data = await post(
      '/group-chats/${_enc(chatId)}/rename',
      data: <String, dynamic>{'name': name},
    );
    return GroupChat.fromJson(data);
  }

  Future<GroupChat> pinGroupChat(String chatId) async {
    final Map<String, dynamic> data = await post(
      '/group-chats/${_enc(chatId)}/pin',
      data: <String, dynamic>{},
    );
    return GroupChat.fromJson(data);
  }

  Future<GroupChat> unpinGroupChat(String chatId) async {
    final Map<String, dynamic> data = await post(
      '/group-chats/${_enc(chatId)}/unpin',
      data: <String, dynamic>{},
    );
    return GroupChat.fromJson(data);
  }

  Future<GroupChat> addGroupChatMember(String chatId, String agentId) async {
    final Map<String, dynamic> data = await post(
      '/group-chats/${_enc(chatId)}/members',
      data: <String, dynamic>{'agent_id': agentId},
    );
    return GroupChat.fromJson(data);
  }

  Future<GroupChat> removeGroupChatMember(String chatId, String agentId) async {
    final Map<String, dynamic> data = await post(
      '/group-chats/${_enc(chatId)}/members/${_enc(agentId)}/remove',
      data: <String, dynamic>{},
    );
    return GroupChat.fromJson(data);
  }

  /// 软删; [cancelOpenTasks] 默认 false (未完成的群任务继续跑)。
  Future<Map<String, dynamic>> deleteGroupChat(
    String chatId, {
    bool cancelOpenTasks = false,
  }) async {
    return post(
      '/group-chats/${_enc(chatId)}/delete',
      data: <String, dynamic>{'cancel_open_tasks': cancelOpenTasks},
    );
  }

  /// 发群消息: 不带 [mentions] = 投给全部现成员; 带 = 只投被 @ 的成员。
  Future<GroupMessageSendResult> sendGroupMessage(
    String chatId, {
    required String text,
    List<String>? mentions,
    required String clientIdempotencyKey,
  }) async {
    final Map<String, dynamic> data = await post(
      '/group-chats/${_enc(chatId)}/messages',
      data: <String, dynamic>{
        'text': text,
        if (mentions != null && mentions.isNotEmpty) 'mentions': mentions,
        'client_idempotency_key': clientIdempotencyKey,
      },
    );
    return GroupMessageSendResult.fromJson(data);
  }

  Future<List<GroupTimelineEntry>> getGroupTimeline(
    String chatId, {
    int? limit,
  }) async {
    final Map<String, dynamic> data = await get(
      '/group-chats/${_enc(chatId)}/timeline',
      // Explicit limit (default 50): truncation stays visible via
      // the contract fields instead of silent server defaults (B3).
      queryParameters: <String, dynamic>{
        'limit': (limit ?? 50).clamp(1, 500),
      },
    );
    final dynamic entries = data['entries'];
    if (entries is! List) return <GroupTimelineEntry>[];
    return entries
        .map((dynamic item) => GroupTimelineEntry.fromJson(asJsonMap(item)))
        .toList();
  }

  Future<List<GroupFile>> listGroupFiles(String chatId) async {
    final List<dynamic> data =
        await getList('/group-chats/${_enc(chatId)}/files');
    return data
        .map((dynamic item) => GroupFile.fromJson(_asListItem(item)))
        .toList();
  }

  /// 转交 (只由主人在群里发起, 规则沿用 /tasks/{id}/relay)。
  Future<Map<String, dynamic>> createGroupHandoff(
    String chatId, {
    required String fromTaskId,
    required String toAgentId,
    String? note,
    required String clientIdempotencyKey,
  }) async {
    return post(
      '/group-chats/${_enc(chatId)}/handoffs',
      data: <String, dynamic>{
        'from_task_id': fromTaskId,
        'to_agent_id': toAgentId,
        if (note != null && note.trim().isNotEmpty) 'note': note.trim(),
        'client_idempotency_key': clientIdempotencyKey,
      },
    );
  }

  /// 带引用发群消息 (reply_to = 被引用条目 id; 后端 GroupMessageIn.reply_to)。
  /// 单独成法不改 sendGroupMessage 签名, 免破既有 fake override。
  Future<GroupMessageSendResult> sendGroupMessageWithReply(
    String chatId, {
    required String text,
    List<String>? mentions,
    required String clientIdempotencyKey,
    required String replyTo,
  }) async {
    final Map<String, dynamic> data = await post(
      '/group-chats/${_enc(chatId)}/messages',
      data: <String, dynamic>{
        'text': text,
        if (mentions != null && mentions.isNotEmpty) 'mentions': mentions,
        'client_idempotency_key': clientIdempotencyKey,
        'reply_to': replyTo,
      },
    );
    return GroupMessageSendResult.fromJson(data);
  }

  /// 群消息标记: 已编辑 / 已撤回删除 (mode) / 已 Pin 的条目 id。
  /// 旧 Hub 无此路由时调用方兜底为空, 不挡时间线。
  Future<GroupMessageStates> getGroupMessageStates(String chatId) async {
    final Map<String, dynamic> data = await get(
      '/group-chats/${_enc(chatId)}/messages/states',
    );
    return GroupMessageStates.fromJson(data);
  }

  /// 编辑自己发的群消息 (后端只许作者; 已投递任务保留旧文案)。
  Future<Map<String, dynamic>> editGroupMessage(
    String chatId,
    String messageId,
    String text,
  ) {
    return post(
      '/group-chats/${_enc(chatId)}/messages/${_enc(messageId)}/edit',
      data: <String, dynamic>{'text': text},
    );
  }

  /// 撤回 (mode=recall, 留墓碑) / 删除 (mode=delete, 隐藏条目) 自己发的群消息。
  Future<Map<String, dynamic>> deleteGroupMessage(
    String chatId,
    String messageId, {
    String mode = 'recall',
  }) {
    return post(
      '/group-chats/${_enc(chatId)}/messages/${_enc(messageId)}/delete',
      data: <String, dynamic>{'mode': mode},
    );
  }

  /// 群内 Pin 一条消息/回复 (entryId = group_message_id 或 reply entry_id)。
  Future<Map<String, dynamic>> pinGroupMessage(
    String chatId,
    String messageId,
  ) {
    return post(
      '/group-chats/${_enc(chatId)}/messages/${_enc(messageId)}/pin',
      data: <String, dynamic>{},
    );
  }

  Future<Map<String, dynamic>> unpinGroupMessage(
    String chatId,
    String messageId,
  ) {
    return post(
      '/group-chats/${_enc(chatId)}/messages/${_enc(messageId)}/unpin',
      data: <String, dynamic>{},
    );
  }

  /// 全局看板 (PR #217): 双区读写与置顶。
  Future<BlackboardData> listBlackboard({
    int limit = 30,
    bool pinnedOnly = false,
    String? projectId,
  }) async {
    final String pid = (projectId ?? '').trim();
    final Map<String, dynamic> data = await get(
      '/blackboard',
      queryParameters: <String, dynamic>{
        'limit': limit.clamp(1, 100),
        if (pinnedOnly) 'pinned_only': true,
        if (pid.isNotEmpty) 'project_id': pid,
      },
    );
    return BlackboardData.fromJson(data);
  }

  Future<Map<String, dynamic>> createBlackboardPost({
    String title = '',
    required String content,
    String kind = 'fact',
    List<String> mentions = const <String>[],
    bool pinned = false,
    String? taskId,
    String? projectId,
    bool notifyMentioned = true,
    String? clientIdempotencyKey,
  }) async {
    final String pid = (projectId ?? '').trim();
    return post(
      '/blackboard',
      data: <String, dynamic>{
        if (title.trim().isNotEmpty) 'title': title.trim(),
        'content': content,
        'kind': kind,
        if (mentions.isNotEmpty) 'mentions': mentions,
        'pinned': pinned,
        if (taskId != null && taskId.isNotEmpty) 'task_id': taskId,
        if (pid.isNotEmpty) 'project_id': pid,
        'notify_mentioned': notifyMentioned,
        if (clientIdempotencyKey != null && clientIdempotencyKey.isNotEmpty)
          'client_idempotency_key': clientIdempotencyKey,
      },
    );
  }

  /// 自定义项目与项目成员 (GET/POST/PATCH/DELETE /projects)。
  Future<List<ProjectItem>> listProjects({bool includeArchived = false}) async {
    final Map<String, dynamic> data = await get(
      '/projects',
      queryParameters:
          includeArchived ? <String, dynamic>{'include_archived': true} : null,
    );
    final dynamic raw = data['projects'];
    if (raw is! List) return const <ProjectItem>[];
    return raw
        .map((dynamic item) => ProjectItem.fromJson(_asListItem(item)))
        .where((ProjectItem p) => p.projectId.isNotEmpty)
        .toList();
  }

  Future<ProjectItem> createProject({
    required String name,
    String description = '',
    List<String> agentIds = const <String>[],
  }) async {
    final Map<String, dynamic> data = await post(
      '/projects',
      data: <String, dynamic>{
        'name': name.trim(),
        'description': description.trim(),
        'agent_ids': agentIds,
      },
    );
    return ProjectItem.fromJson(data);
  }

  Future<ProjectItem> updateProject(
    String projectId, {
    String? name,
    String? description,
    bool? archived,
    List<String>? agentIds,
  }) async {
    final Map<String, dynamic> data = await patch(
      '/projects/${_enc(projectId)}',
      data: <String, dynamic>{
        if (name != null) 'name': name.trim(),
        if (description != null) 'description': description.trim(),
        if (archived != null) 'archived': archived,
        if (agentIds != null) 'agent_ids': agentIds,
      },
    );
    return ProjectItem.fromJson(data);
  }

  /// PUT /projects/order: 项目标签拖动落位后把顺序存 Hub,
  /// 重启与多端都按这个顺序。返回 Hub 排好的完整 id 顺序。
  Future<List<String>> reorderProjects(List<String> projectIds) async {
    final Map<String, dynamic> data = await put(
      '/projects/order',
      data: <String, dynamic>{'project_ids': projectIds},
    );
    final dynamic ids = data['project_ids'];
    return ids is List
        ? ids.map((dynamic e) => e.toString()).toList()
        : <String>[];
  }

  Future<void> deleteProject(String projectId) async {
    await delete('/projects/${_enc(projectId)}');
  }

  Future<BlackboardPost> pinBlackboardPost(
    String postId, {
    required bool pinned,
  }) async {
    final Map<String, dynamic> data = await patch(
      '/blackboard/${_enc(postId)}/pin',
      data: <String, dynamic>{'pinned': pinned},
    );
    return BlackboardPost.fromJson(data);
  }
}
