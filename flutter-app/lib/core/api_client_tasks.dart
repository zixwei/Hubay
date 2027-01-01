part of 'api_client.dart';

mixin _ApiTasks on _ApiClientCore {
  /// 类型化接口: 任务、消息、产出物。
  Future<List<TaskItem>> listTasks({String? groupId, String? query}) async {
    // Explicit page size: never rely on the server default (B3).
    final String q = (query ?? '').trim();
    String path = (groupId != null && groupId.isNotEmpty)
        ? '/tasks?limit=200&group_id=${Uri.encodeQueryComponent(groupId)}'
        : '/tasks?limit=200';
    if (q.isNotEmpty) path += '&q=${Uri.encodeQueryComponent(q)}';
    final List<dynamic> data = await getList(path);
    return data
        .map((dynamic item) => TaskItem.fromJson(asJsonMap(item)))
        .toList();
  }

  /// 旧 Hub 无 /tasks/counts 时的负缓存: 404 后本实例不再
  /// 试探, 直接回退全量 list, 免得每次角标刷新双倍请求。
  bool _tasksCountsUnsupported = false;

  /// 任务角标计数 (高延迟优化): GET /tasks/counts 只回计数,
  /// 不再为一个角标拉最近 200 条全量任务。口径与
  /// nav_badge.activeTaskCount 一致 (未归档 submitted/working),
  /// 但服务端数全表, 不受 list 的 200 条截断。旧 Hub 404
  /// 回退 list 客户端计数; 其他错误原样抛, 调用方保留旧值。
  Future<int> activeTaskCount() async {
    if (!_tasksCountsUnsupported) {
      try {
        final Map<String, dynamic> data = await get('/tasks/counts');
        final Object? v = data['active'];
        if (v is num) return v.toInt() < 0 ? 0 : v.toInt();
        throw const ApiException(
            statusCode: null, message: 'tasks counts shape');
      } on ApiException catch (e) {
        if (e.statusCode != 404) rethrow;
        _tasksCountsUnsupported = true;
      }
    }
    final List<TaskItem> tasks = await listTasks();
    return tasks
        .where((TaskItem t) => !t.isArchived)
        .where((TaskItem t) => t.status == 'submitted' || t.status == 'working')
        .length;
  }

  Future<TaskItem> getTask(String id) async {
    final Map<String, dynamic> data = await get('/tasks/${_enc(id)}');
    return TaskItem.fromJson(data);
  }

  Future<TaskItem> createTask(Map<String, dynamic> body) async {
    final Map<String, dynamic> data = await post('/tasks', data: body);
    requestBadgeRefresh();
    return TaskItem.fromJson(data);
  }

  /// #wff3cu: 归档/取消归档/删除 (主人钥匙, Hub 记审计)。
  Future<void> archiveTask(String id, {bool archived = true}) async {
    await post('/tasks/${_enc(id)}/${archived ? 'archive' : 'unarchive'}');
    requestBadgeRefresh();
  }

  Future<void> deleteTask(String id) async {
    await delete('/tasks/${_enc(id)}');
    requestBadgeRefresh();
  }

  Future<void> batchArchiveTasks(List<String> ids,
      {bool archived = true}) async {
    await post('/tasks/batch-archive?archived=$archived',
        data: <String, dynamic>{'task_ids': ids});
    requestBadgeRefresh();
  }

  Future<TaskItem> editTask(String id, Map<String, dynamic> body) async {
    final Map<String, dynamic> data =
        await patch('/tasks/${_enc(id)}', data: body);
    return TaskItem.fromJson(data);
  }

  Future<TaskItem> assignTask(String id, String agentId) async {
    final Map<String, dynamic> data = await post('/tasks/${_enc(id)}/assign',
        data: <String, dynamic>{'agent_id': agentId});
    requestBadgeRefresh();
    return TaskItem.fromJson(data);
  }

  Future<TaskItem> copyTask(String id) async {
    final Map<String, dynamic> data = await post('/tasks/${_enc(id)}/copy');
    requestBadgeRefresh();
    return TaskItem.fromJson(data);
  }

  Future<TaskItem> retryTask(String id) async {
    final Map<String, dynamic> data = await post('/tasks/${_enc(id)}/retry');
    requestBadgeRefresh();
    return TaskItem.fromJson(data);
  }

  Future<void> batchDeleteTasks(List<String> ids) async {
    await post('/tasks/batch-delete', data: <String, dynamic>{'task_ids': ids});
    requestBadgeRefresh();
  }

  Future<List<TaskMessage>> listTaskMessages(String taskId) async {
    final List<dynamic> data = await getList('/tasks/${_enc(taskId)}/messages');
    return data
        .map((dynamic item) => TaskMessage.fromJson(asJsonMap(item)))
        .toList();
  }

  Future<List<LedgerEntry>> listTaskLedger(String taskId) async {
    final Map<String, dynamic> data =
        await get('/tasks/${_enc(taskId)}/ledger');
    final dynamic raw = data['ledger'];
    if (raw is! List) return <LedgerEntry>[];
    return raw
        .map((dynamic item) => LedgerEntry.fromJson(asJsonMap(item)))
        .toList();
  }

  /// 派单时间线 (Buildathon #b9f7g0): 账本链 + ACK + 租约/尝试 +
  /// 心跳 + 审计/成本摘要, 一次拉全。
  Future<TaskTimeline> getTaskTimeline(String taskId) async {
    final Map<String, dynamic> data =
        await get('/tasks/${_enc(taskId)}/timeline');
    return TaskTimeline.fromJson(data);
  }

  /// 结果 + 审计页 (Buildathon #b9f7g0 attempt 4): 结果事件 +
  /// 投递结果 + 审计链状态 + 成本三档, 一次拉全。
  Future<TaskAuditPage> getTaskAuditPage(String taskId) async {
    final Map<String, dynamic> data =
        await get('/tasks/${_enc(taskId)}/audit-page');
    return TaskAuditPage.fromJson(data);
  }

  Future<TaskMessage> sendTaskMessage(
      String taskId, Map<String, dynamic> body) async {
    final Map<String, dynamic> data =
        await post('/tasks/${_enc(taskId)}/messages', data: body);
    // Hub 返回 {stored, message}: 解包 message, 否则 message_id 恒空,
    // 乐观气泡没法靠它对账 (#udc1vb)。
    final dynamic message = data['message'];
    return TaskMessage.fromJson(message is Map ? asJsonMap(message) : data);
  }

  Future<TaskItem> relayTask(String taskId, Map<String, dynamic> body) async {
    final Map<String, dynamic> data =
        await post('/tasks/${_enc(taskId)}/relay', data: body);
    requestBadgeRefresh();
    return TaskItem.fromJson(data);
  }

  Future<TaskItem> setTaskStatus(
      String taskId, Map<String, dynamic> body) async {
    final Map<String, dynamic> data =
        await post('/tasks/${_enc(taskId)}/status', data: body);
    requestBadgeRefresh();
    return TaskItem.fromJson(data);
  }

  Future<List<ArtifactMeta>> listTaskArtifacts(String taskId) async {
    final List<dynamic> data =
        await getList('/tasks/${_enc(taskId)}/artifacts');
    return data
        .map((dynamic item) => ArtifactMeta.fromJson(asJsonMap(item)))
        .toList();
  }

  Future<Map<String, dynamic>> readTaskArtifact(
      String taskId, String artifactId) async {
    return get('/tasks/${_enc(taskId)}/artifacts/${_enc(artifactId)}');
  }

  /// POST /tasks/{id}/artifacts (201): body {content_type, total_size}。
  Future<Map<String, dynamic>> createTaskArtifact(
      String taskId, Map<String, dynamic> body) async {
    return post('/tasks/${_enc(taskId)}/artifacts', data: body);
  }

  /// POST /tasks/{id}/artifacts/{artifact_id}/chunks:
  /// body {index, sha256, size, lastChunk, content_type, data(base64)}。
  Future<Map<String, dynamic>> uploadTaskArtifactChunk(
      String taskId, String artifactId, Map<String, dynamic> body) async {
    return post(
      '/tasks/${_enc(taskId)}/artifacts/${_enc(artifactId)}/chunks',
      data: body,
    );
  }

  /// POST /tasks/{id}/artifacts/{artifact_id}/complete。
  Future<Map<String, dynamic>> completeTaskArtifact(
      String taskId, String artifactId) async {
    return post(
      '/tasks/${_enc(taskId)}/artifacts/${_enc(artifactId)}/complete',
      data: <String, dynamic>{},
    );
  }

  /// 共享文件库: GET /files (列表 + 已用额度 + Hub 上限)。
  Future<SharedFilesSnapshot> listSharedFiles({String? projectId}) async {
    final Map<String, dynamic> data =
        await get('/files', queryParameters: <String, dynamic>{
      if (projectId != null && projectId.isNotEmpty) 'project_id': projectId,
    });
    return SharedFilesSnapshot.fromJson(data);
  }

  /// POST /files?name=<文件名>: 原始字节直传 (无 multipart)。
  /// 上限 (单文件 25 MiB / 租户 500 MiB / 1000 个 / 类型白名单) 由 Hub
  /// 强制, 超限返回中文 detail, 经 _mapError 原样展示。
  Future<SharedFile> uploadSharedFile({
    required String name,
    required Uint8List bytes,
    required String contentType,
    String? projectId,
  }) async {
    _invalidateGetCache();
    try {
      final Response<dynamic> response = await _request(
        () => _dio.post<dynamic>(
          '/files',
          queryParameters: <String, dynamic>{
            'name': name,
            if (projectId != null && projectId.isNotEmpty)
              'project_id': projectId,
          },
          data: Stream<List<int>>.fromIterable(<List<int>>[bytes]),
          options: Options(
            headers: <String, dynamic>{
              Headers.contentLengthHeader: bytes.length,
            },
            contentType: contentType,
          ),
        ),
      );
      return SharedFile.fromJson(asJsonMap(response.data));
    } finally {
      // B2-R3c: completion advance in finally, same as
      // deleteSharedFile. An upload that throws may still have
      // been accepted server-side; a GET issued mid-upload must
      // not keep serving pre-upload state after the failure.
      _invalidateGetCache();
    }
  }

  /// POST /files/url: 网页材料按 URL 导入 (Hub 只存链接不抓取)。
  Future<SharedFile> importWebMaterial({
    required String url,
    String title = '',
    String? projectId,
  }) async {
    final Map<String, dynamic> data = await post(
      '/files/url',
      data: <String, dynamic>{
        'url': url,
        'title': title,
        if (projectId != null && projectId.isNotEmpty) 'project_id': projectId,
      },
    );
    return SharedFile.fromJson(data);
  }

  /// GET /files/{id}/download: 按 id 下载原始字节。
  Future<Uint8List> downloadSharedFile(String fileId) async {
    final Response<dynamic> response = await _request(
      () => _dio.get<dynamic>(
        '/files/${_enc(fileId)}/download',
        options: Options(responseType: ResponseType.bytes),
      ),
      // 下载是字节数最大的响应, 中继截断概率最高; GET 幂等,
      // bytes 重放安全, 与 get() 同等重试 (PR #219 复核 F1)。
      retryable: true,
    );
    final dynamic data = response.data;
    if (data is Uint8List) return data;
    if (data is List<int>) return Uint8List.fromList(data);
    throw ApiException(
      statusCode: null,
      code: 'bad_format',
      message: tr('Hub 返回的文件内容格式错误, 请稍后重试'),
    );
  }

  /// DELETE /files/{id}: 删元数据 + 字节。
  Future<void> deleteSharedFile(String fileId) async {
    _invalidateGetCache();
    try {
      await _request(
        () => _dio.delete<dynamic>('/files/${_enc(fileId)}'),
      );
    } finally {
      _invalidateGetCache();
    }
  }

  /// PATCH /files/{id}: 改显示名 (审计第四节文件改名)。
  Future<SharedFile> renameSharedFile(String fileId, String name) async {
    _invalidateGetCache();
    try {
      final Map<String, dynamic> data = await patch(
        '/files/${_enc(fileId)}',
        data: <String, dynamic>{'name': name},
      );
      return SharedFile.fromJson(data);
    } finally {
      _invalidateGetCache();
    }
  }
}
