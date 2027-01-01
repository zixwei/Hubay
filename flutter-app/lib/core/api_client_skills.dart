part of 'api_client.dart';

mixin _ApiSkills on _ApiClientCore {
  /// Skillpedia 内嵌页: 只走 Hub 已有 /skills/* 端点 (X-API-Key 由
  /// _onRequest 自动带, agent key / 租户 key 均可), 不直连 Skillpedia
  /// 网站, agent 侧接口 (MCP search_skills / get_skill) 不动。
  Future<SkillIndexStatus> getSkillpediaStatus({bool check = false}) async {
    final Map<String, dynamic> data = await get(
      '/skills/status',
      queryParameters: check ? <String, dynamic>{'check': true} : null,
    );
    return SkillIndexStatus.fromJson(data);
  }

  /// GET /skills/auto-recommend: 自动推荐勾选状态 (默认关)。
  Future<bool> getAutoRecommend() async {
    final Map<String, dynamic> data = await get('/skills/auto-recommend');
    return data['enabled'] == true;
  }

  /// PUT /skills/auto-recommend: 保存勾选; 勾选才自动推荐技能
  /// (含危险技能, 推荐时带警告标注), 不勾选不自动推荐。
  Future<bool> setAutoRecommend(bool enabled) async {
    final Map<String, dynamic> data = await put(
      '/skills/auto-recommend',
      data: <String, dynamic>{'enabled': enabled},
    );
    return data['enabled'] == true;
  }

  /// POST /skills/refresh: 手动查新 (Hub 条件请求, 失败保留旧清单)。
  Future<SkillIndexStatus> refreshSkillpedia() async {
    final Map<String, dynamic> data = await post('/skills/refresh');
    return SkillIndexStatus.fromJson(data);
  }

  /// GET /skills/search?q=&category=&limit= (limit 1-100)。
  Future<SkillSearchResult> searchSkills({
    String query = '',
    String? category,
    int limit = 30,
  }) async {
    final String cat = (category ?? '').trim();
    final Map<String, dynamic> data = await get(
      '/skills/search',
      queryParameters: <String, dynamic>{
        'q': query.trim(),
        if (cat.isNotEmpty) 'category': cat,
        'limit': limit.clamp(1, 100),
      },
    );
    return SkillSearchResult.fromJson(data);
  }

  /// GET /skills/{slug}: 取技能全文 (Hub 侧缓存 + 完整性校验)。
  Future<SkillDetail> getSkill(String slug) async {
    final Map<String, dynamic> data = await get('/skills/${_enc(slug)}');
    return SkillDetail.fromJson(data);
  }

  /// POST /skills/{slug}/install: 一键安装 (租户 key)。
  /// allAgents=true 装到全舰队 (一处配置全舰队生效), 否则须给 agentId。
  /// 危险等级未 acknowledgeRisk 时 Hub 409 拦截, 错误原样抛给界面。
  Future<List<SkillInstallRecord>> installSkill(
    String slug, {
    String? agentId,
    bool allAgents = false,
    bool acknowledgeRisk = false,
  }) async {
    final Map<String, dynamic> data = await post(
      '/skills/${_enc(slug)}/install',
      data: <String, dynamic>{
        if (agentId != null && agentId.isNotEmpty) 'agent_id': agentId,
        'all_agents': allAgents,
        'acknowledge_risk': acknowledgeRisk,
      },
    );
    return asJsonList(data['installs'])
        .map((dynamic e) => SkillInstallRecord.fromJson(asJsonMap(e)))
        .toList();
  }

  /// GET /skills/installed: 已安装清单 (界面标「已装」用)。
  Future<List<SkillInstallRecord>> listInstalledSkills() async {
    final Map<String, dynamic> data = await get('/skills/installed');
    return asJsonList(data['installs'])
        .map((dynamic e) => SkillInstallRecord.fromJson(asJsonMap(e)))
        .toList();
  }

  /// DELETE /skills/{slug}/install: 卸载 (不带 agentId = 全舰队)。
  Future<int> uninstallSkill(String slug, {String? agentId}) async {
    final String q = (agentId == null || agentId.isEmpty)
        ? ''
        : '?agent_id=${Uri.encodeQueryComponent(agentId)}';
    final Map<String, dynamic> data =
        await delete('/skills/${_enc(slug)}/install$q');
    final Object? removed = data['removed'];
    return removed is num ? removed.toInt() : 0;
  }

  /// GET /search?q=&types=&limit=: 全局搜索任务 (标题+正文)、任务
  /// 消息、群聊消息、共享文件 (按文件名)。limit 是每类上限 (1-100)。
  Future<GlobalSearchResult> globalSearch({
    required String query,
    List<String>? types,
    int limit = 20,
  }) async {
    final Map<String, dynamic> data = await get(
      '/search',
      queryParameters: <String, dynamic>{
        'q': query.trim(),
        if (types != null && types.isNotEmpty) 'types': types.join(','),
        'limit': limit.clamp(1, 100),
      },
    );
    return GlobalSearchResult.fromJson(data);
  }

  // --- 审计 S1b 追加: 看板/材料/任务详情写入口 ---
  // 后端路由已落地 (fleet-kit: PATCH/DELETE /blackboard/{id},
  // PATCH /files/{id}, PATCH /tasks/{id},
  // POST /tasks/{id}/assign); 老 Hub 回 404/405 时调用方仍须
  // 明示「Hub 暂不支持」并禁用入口, 不得假报成功。

  /// PATCH /blackboard/{id}: 编辑共识卡 (title/content/kind)。
  Future<BlackboardPost> updateBlackboardPost(
    String postId, {
    String? title,
    String? content,
    String? kind,
  }) async {
    final Map<String, dynamic> data = await patch(
      '/blackboard/${_enc(postId)}',
      data: <String, dynamic>{
        if (title != null) 'title': title.trim(),
        if (content != null) 'content': content.trim(),
        if (kind != null) 'kind': kind,
      },
    );
    return BlackboardPost.fromJson(data);
  }

  /// DELETE /blackboard/{id}: 删除共识卡。
  Future<void> deleteBlackboardPost(String postId) async {
    await delete('/blackboard/${_enc(postId)}');
  }

  /// GET /files/{id}: 材料元数据 (预览刷新用)。
  Future<SharedFile> getSharedFile(String fileId) async {
    final Map<String, dynamic> data = await get('/files/${_enc(fileId)}');
    return SharedFile.fromJson(data);
  }

  /// PATCH /tasks/{id}: 编辑任务标题/正文 (留空字段不传=不改)。
  Future<TaskItem> updateTask(
    String taskId, {
    String? title,
    String? body,
  }) async {
    final Map<String, dynamic> data = await patch(
      '/tasks/${_enc(taskId)}',
      data: <String, dynamic>{
        if (title != null && title.trim().isNotEmpty) 'title': title.trim(),
        if (body != null && body.trim().isNotEmpty) 'body': body.trim(),
      },
    );
    requestBadgeRefresh();
    return TaskItem.fromJson(data);
  }

  /// POST /tasks/{id}/assign: 未终态任务改派给另一成员
  /// (已完成任务的转交走既有 relay, 语义不同不混用)。
  Future<TaskItem> reassignTask(
    String taskId, {
    required String agentId,
    String? reason,
  }) async {
    final Map<String, dynamic> data = await post(
      '/tasks/${_enc(taskId)}/assign',
      data: <String, dynamic>{
        'agent_id': agentId,
        if (reason != null && reason.trim().isNotEmpty) 'reason': reason.trim(),
      },
    );
    requestBadgeRefresh();
    return TaskItem.fromJson(data);
  }
}
