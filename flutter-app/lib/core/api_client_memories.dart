part of 'api_client.dart';

mixin _ApiMemories on _ApiClientCore {
  /// 共享记忆库 (docs/shared-memory.md): 程序端用租户 key 管理三层;
  /// agent 用自己的 key 只见共享层 + 自己的私有/临时。
  Future<List<MemoryEntry>> listMemories({
    String layer = '',
    String query = '',
    bool includeArchived = false,
  }) async {
    final Map<String, dynamic> data = await get(
      '/memories',
      queryParameters: <String, dynamic>{
        if (layer.isNotEmpty) 'layer': layer,
        if (query.isNotEmpty) 'q': query,
        if (includeArchived) 'include_archived': true,
      },
    );
    final dynamic raw = data['memories'];
    if (raw is! List) return const <MemoryEntry>[];
    return raw
        .map((dynamic item) => MemoryEntry.fromJson(asJsonMap(item)))
        .where((MemoryEntry entry) => entry.memoryId.isNotEmpty)
        .toList();
  }

  Future<MemoryEntry> createMemory(Map<String, dynamic> body) async {
    return MemoryEntry.fromJson(await post('/memories', data: body));
  }

  /// 批量导入: items 或 markdown (按标题拆条), 同层同名幂等。
  Future<Map<String, dynamic>> importMemories(
    Map<String, dynamic> body,
  ) async {
    return post('/memories/import', data: body);
  }

  /// 导出全部可见记忆 (items + markdown), 可回导 GitHub。
  Future<Map<String, dynamic>> exportMemories({String layer = ''}) async {
    return get(
      '/memories/export',
      queryParameters: <String, dynamic>{
        if (layer.isNotEmpty) 'layer': layer,
      },
    );
  }

  Future<MemoryEntry> updateMemory(
    String memoryId,
    Map<String, dynamic> body,
  ) async {
    return MemoryEntry.fromJson(
      await patch('/memories/${_enc(memoryId)}', data: body),
    );
  }

  Future<void> deleteMemory(String memoryId) async {
    await delete('/memories/${_enc(memoryId)}');
  }

  /// 确认一条待确认的共享写入 (agent 触碰共享层的写入都排队)。
  Future<MemoryEntry> confirmMemory(String memoryId) async {
    return MemoryEntry.fromJson(
      await post('/memories/${_enc(memoryId)}/confirm',
          data: <String, dynamic>{}),
    );
  }

  /// 拒绝一条待确认的共享写入: 编辑恢复提交前状态, 新建标 rejected。
  Future<MemoryEntry> rejectMemory(String memoryId) async {
    return MemoryEntry.fromJson(
      await post('/memories/${_enc(memoryId)}/reject',
          data: <String, dynamic>{}),
    );
  }

  /// 撤销最近一次已生效写入 (链顺序); 撤销新建时条目消失,
  /// 返回里带 deleted=true, 所以回原始 Map 不解析成条目。
  Future<Map<String, dynamic>> undoMemory(String memoryId) async {
    return post('/memories/${_enc(memoryId)}/undo', data: <String, dynamic>{});
  }

  /// 归档一条记忆 (后端 POST /memories/{id}/archive)。
  Future<MemoryEntry> archiveMemory(String memoryId) async {
    return MemoryEntry.fromJson(
      await post('/memories/${_enc(memoryId)}/archive',
          data: <String, dynamic>{}),
    );
  }

  /// 历史版本列表 (后端 GET /memories/{id}/revisions)。
  Future<List<Map<String, dynamic>>> memoryRevisions(String memoryId) async {
    final Map<String, dynamic> data =
        await get('/memories/${_enc(memoryId)}/revisions');
    final Object? raw = data['revisions'] ?? data['items'] ?? data['history'];
    if (raw is List) {
      return raw.map((dynamic e) => asJsonMap(e)).toList();
    }
    return const <Map<String, dynamic>>[];
  }

  /// 回滚到指定版本 (后端 POST /memories/{id}/rollback)。
  Future<MemoryEntry> rollbackMemory(String memoryId, int version) async {
    return MemoryEntry.fromJson(
      await post('/memories/${_enc(memoryId)}/rollback',
          data: <String, dynamic>{'version': version}),
    );
  }

  /// 类型化接口: 审批与预算。
  Future<List<Approval>> listApprovals(
      {String? status, int limit = 200, int offset = 0}) async {
    final String q = status == null
        ? '?limit=$limit&offset=$offset'
        : '?status=${Uri.encodeQueryComponent(status)}&limit=$limit&offset=$offset';
    final List<dynamic> data = await getList('/approvals$q');
    return data
        .map((dynamic item) => Approval.fromJson(asJsonMap(item)))
        .toList();
  }

  Future<int> pendingApprovalCount() async {
    final Map<String, dynamic> data = await get('/approvals/counts');
    final Object? v = data['pending'];
    return v is num ? v.toInt() : 0;
  }

  Future<Approval> createApproval(Map<String, dynamic> body) async {
    final Map<String, dynamic> data = await post(
      '/approvals',
      data: body,
    );
    requestBadgeRefresh();
    return Approval.fromJson(data);
  }

  Future<Approval> getApproval(String approvalId) async {
    final Map<String, dynamic> data =
        await get('/approvals/${_enc(approvalId)}');
    return Approval.fromJson(data);
  }

  Future<Approval> approveApproval(String approvalId, String reason) async {
    final Map<String, dynamic> data = await post(
      '/approvals/${_enc(approvalId)}/approve',
      data: <String, dynamic>{'reason': reason},
    );
    requestBadgeRefresh();
    return Approval.fromJson(data);
  }

  /// 一键批准例行权限: 服务端一请求批量批准 (操作卡/预算/工作流
  /// 不进批量)。返回 {approved, remaining_pending}。老 Hub 无此
  /// 端点时抛 404 ApiException, 调用方回退逐条批准。
  Future<Map<String, dynamic>> approveAllRoutineApprovals() async {
    final Map<String, dynamic> data =
        await post('/approvals/approve-all-routine', data: <String, dynamic>{});
    requestBadgeRefresh();
    return data;
  }

  Future<Approval> denyApproval(String approvalId, String reason) async {
    final Map<String, dynamic> data = await post(
      '/approvals/${_enc(approvalId)}/deny',
      data: <String, dynamic>{'reason': reason},
    );
    requestBadgeRefresh();
    return Approval.fromJson(data);
  }

  /// 始终允许: 批准这一项并给同一申请人+动作类型设持久授权。
  Future<Approval> alwaysAllowApproval(String approvalId) async {
    final Map<String, dynamic> data = await post(
      '/approvals/${_enc(approvalId)}/always-allow',
      data: <String, dynamic>{},
    );
    return Approval.fromJson(asJsonMap(data['approval']));
  }

  /// 始终允许授权列表。老 Hub 没有这条路由 (404) 时返回空,
  /// 权限页照常显示其余内容。
  Future<List<ApprovalGrant>> listApprovalGrants() async {
    try {
      final Map<String, dynamic> data = await get('/approval-grants');
      final List<dynamic> grants = data['grants'] is List
          ? data['grants'] as List<dynamic>
          : <dynamic>[];
      return grants
          .map((dynamic item) => ApprovalGrant.fromJson(asJsonMap(item)))
          .toList();
    } on ApiException catch (e) {
      if (e.statusCode == 404) return <ApprovalGrant>[];
      rethrow;
    }
  }

  Future<void> revokeApprovalGrant(String grantId) async {
    await delete('/approval-grants/${_enc(grantId)}');
  }
}
