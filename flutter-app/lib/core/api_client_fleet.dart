part of 'api_client.dart';

mixin _ApiFleet on _ApiClientCore {
  /// P0 舰队协调: 心跳表、租约、待审任务、操作卡 (GET /fleet/board)。
  /// 老 Hub 没有这条路由 (404) 时返回 oldHub (新字段全 missing,
  /// 五视图显未知不显 0, B7), 页面照常显示其余内容。
  /// 服务端时间锚 (B6): 优先响应 server_time 字段, 其次 Date 头;
  /// 都没有则 serverTime=null, 页面降级设备时钟并明示未校准。
  Future<FleetBoard> getFleetBoard() async {
    try {
      final dynamic raw = await _cachedGetData(
        '/fleet/board',
        null,
        (Options options, String? etag) async {
          final Options opts = options.copyWith(
            headers: <String, dynamic>{
              ...?options.headers,
              if (etag != null) 'If-None-Match': etag,
            },
            validateStatus: (int? s) =>
                s != null && ((s >= 200 && s < 300) || s == 304),
          );
          final Response<dynamic> response = await _request(
            () => _dio.get<dynamic>('/fleet/board', options: opts),
            retryable: true,
            retryReceiveTimeout: false,
          );
          return (
            data: <String, dynamic>{
              '_board': response.data,
              '_date_header': response.headers.value('date'),
            },
            etag: response.headers.value('etag'),
            notModified: response.statusCode == 304,
          );
        },
      );
      final Map<String, dynamic> wrapped = asJsonMap(raw);
      final FleetBoard board =
          FleetBoard.fromJson(asJsonMap(wrapped['_board']));
      if (board.serverTime != null) return board;
      final Object? dateHeader = wrapped['_date_header'];
      DateTime? serverTime;
      if (dateHeader is String && dateHeader.isNotEmpty) {
        try {
          serverTime = HttpDate.parse(dateHeader).toUtc();
        } catch (_swE, _swSt) {
          logSwallowed('api_client.dart', _swE, _swSt);
          serverTime = null;
        }
      }
      return serverTime == null
          ? board
          : board.copyWith(serverTime: serverTime);
    } on ApiException catch (e) {
      if (e.statusCode == 404) return FleetBoard.oldHub;
      rethrow;
    }
  }

  /// 待主人决定决议 (taskflow 第 3 步 B4): POST
  /// /fleet/questions/{id}/resolve, body {option} (选项键)。
  /// 后端只有 Q 指定的 principal 可答 (resolver=user 时 tenant
  /// key 即主人本人, 本 app 正是 tenant 身份), first-answer-wins:
  /// 已决议再答报错 already resolved, 调用方刷新 board 不弹窗。
  /// 老 Hub 无此路由 404, 调用方禁用选项只读呈现。
  Future<Map<String, dynamic>> resolveFleetQuestion(
      String questionId, String option) {
    return post('/fleet/questions/${_enc(questionId)}/resolve',
        data: <String, dynamic>{'option': option});
  }

  /// 未回清单 (B8): GET /fleet/named-acks?state=open。前端是
  /// tenant 身份查全部, 不传 named_for 不冒充 agent; 403 原样抛,
  /// 抽屉显无权不显空清单。只读: 本类故意没有 ack/void 方法
  /// (ack 只认 agent key 本人, 前端代 ack 禁止)。
  Future<List<FleetNamedAck>> listNamedAcks() async {
    final Map<String, dynamic> data = await get('/fleet/named-acks',
        queryParameters: <String, dynamic>{'state': 'open'});
    final Object? raw = data['named_acks'];
    if (raw is! List) return const <FleetNamedAck>[];
    return raw
        .whereType<Map>()
        .map((Map e) => FleetNamedAck.fromJson(asJsonMap(e)))
        .toList();
  }

  /// 新建任务卡 (POST /fleet/tasks, tenant admin)。
  Future<Map<String, dynamic>> createFleetTask({
    required String taskId,
    required String title,
    String? hubTaskId,
    String? assignee,
    String? reviewer,
    String acceptance = '',
  }) {
    return post('/fleet/tasks', data: <String, dynamic>{
      'task_id': taskId,
      'title': title,
      if (hubTaskId != null && hubTaskId.isNotEmpty) 'hub_task_id': hubTaskId,
      if (assignee != null && assignee.isNotEmpty) 'assignee': assignee,
      if (reviewer != null && reviewer.isNotEmpty) 'reviewer': reviewer,
      if (acceptance.isNotEmpty) 'acceptance': acceptance,
    });
  }

  Future<Map<String, dynamic>> reviewFleetTask(String taskId, bool accept) {
    return post('/fleet/tasks/${_enc(taskId)}/review',
        data: <String, dynamic>{'accept': accept});
  }

  // --- 舰队板动作 (audit S1b): 只追加, 路径/字段按 fleet-kit
  // app/main.py 原文。无 DELETE /fleet/tasks/{id} 路由 (已查
  // main.py: 只有 /tasks/{id} 的 Hub 任务删除), 舰队卡删除无
  // 后端, 前端以作废 (transition void) 代替并明示, 不编造接口。

  /// 领取待领/接受待接手: POST /fleet/tasks/{id}/claim。
  /// 后端 _require_fleet_agent: 只认 agent 本人 key, tenant
  /// (主人) 身份调用会被拒, 前端不得冒充 agent 代领; 本方法
  /// 供 agent 身份通道使用, 主人界面领取按钮禁用并说明。
  Future<Map<String, dynamic>> claimFleetTask(String taskId,
      {int? leaseMinutes, String restatement = ''}) {
    return post('/fleet/tasks/${_enc(taskId)}/claim', data: <String, dynamic>{
      if (leaseMinutes != null) 'lease_minutes': leaseMinutes,
      if (restatement.isNotEmpty) 'restatement': restatement,
    });
  }

  /// 改派/交接: POST /fleet/tasks/{id}/handoff {to, note, snapshot}。
  /// 后端只许 holder/dispatcher 交接, 快照 goal/acceptance/
  /// next_steps 缺一拒收 (409), 调用方把错误原样呈现。
  Future<Map<String, dynamic>> handoffFleetTask(String taskId, String to,
      {String note = '', Map<String, dynamic>? snapshot}) {
    return post('/fleet/tasks/${_enc(taskId)}/handoff', data: <String, dynamic>{
      'to': to,
      if (note.isNotEmpty) 'note': note,
      if (snapshot != null && snapshot.isNotEmpty) 'snapshot': snapshot,
    });
  }

  /// 状态迁移: POST /fleet/tasks/{id}/transition {target, reason}。
  /// 后端只放行 suspended (挂起) / void (作废=终止/取消) /
  /// open (挂起恢复, 或待接手拒绝退回待领, 后者只许 dispatcher);
  /// done/void 为终态不可恢复, 其余迁移走专用接口会被拒。
  Future<Map<String, dynamic>> transitionFleetTask(String taskId, String target,
      {String reason = ''}) {
    return post('/fleet/tasks/${_enc(taskId)}/transition',
        data: <String, dynamic>{
          'target': target,
          if (reason.isNotEmpty) 'reason': reason,
        });
  }

  /// 完成: POST /fleet/tasks/{id}/complete {reason} (= review
  /// accept 同守卫, 只许 dispatcher/reviewer, 执行者不能自验)。
  Future<Map<String, dynamic>> completeFleetTask(String taskId,
      {String reason = ''}) {
    return post('/fleet/tasks/${_enc(taskId)}/complete',
        data: <String, dynamic>{
          if (reason.isNotEmpty) 'reason': reason,
        });
  }

  /// 编辑指令: POST /fleet/tasks/{id}/amend {change, impact, ...}。
  /// 只许 dispatcher/reviewer/主人, 执行者与终态卡拒收;
  /// change 与 impact 必填 (后端 min_length=1)。
  Future<Map<String, dynamic>> amendFleetTask(String taskId,
      {required String change,
      required String impact,
      String? instructionText,
      List<String>? deliverables,
      List<String>? unresolved}) {
    return post('/fleet/tasks/${_enc(taskId)}/amend', data: <String, dynamic>{
      'change': change,
      'impact': impact,
      if (instructionText != null && instructionText.isNotEmpty)
        'instruction': <String, dynamic>{
          'text': instructionText,
          'kind': 'original',
          'source': 'user',
        },
      if (deliverables != null) 'deliverables': deliverables,
      if (unresolved != null) 'unresolved': unresolved,
    });
  }

  /// 未回作废: POST /fleet/named-acks/{ref}/void
  /// {named_for, channel, reason}。后端只许 tenant/lead,
  /// 主人身份可作废; 传 named_for 只作废该人一条, 不传作废整条。
  Future<Map<String, dynamic>> voidNamedAck(String messageRef,
      {String? namedFor, String channel = 'hub', String reason = ''}) {
    return post('/fleet/named-acks/${_enc(messageRef)}/void',
        data: <String, dynamic>{
          'channel': channel,
          if (namedFor != null && namedFor.isNotEmpty) 'named_for': namedFor,
          if (reason.isNotEmpty) 'reason': reason,
        });
  }

  /// 未回确认: POST /fleet/named-acks/{ref}/ack {channel}。
  /// 后端 _require_fleet_agent 且只认被点名人本人, tenant
  /// 身份会被拒; 本方法仅供 agent 本人通道, 主人界面不代 ack。
  Future<Map<String, dynamic>> ackNamedAck(String messageRef,
      {String channel = 'hub'}) {
    return post('/fleet/named-acks/${_enc(messageRef)}/ack',
        data: <String, dynamic>{'channel': channel});
  }

  /// GET /dispatch/quota: #303 官方额度快照 (卡4 显示层唯一数据源)。
  /// #303 合入前的 Hub 无此接口会 404, 调用方失败时保持无显示。
  Future<Map<String, dynamic>> getDispatchQuota() async {
    return get('/dispatch/quota');
  }

  /// 已读未读收件箱 (#lag7yd): Hub 按消息粒度存已读, 多端同步。
  Future<Map<String, dynamic>> getUnread() => get('/inbox/unread');

  Future<Map<String, dynamic>> markRead(String agentId) async {
    final Map<String, dynamic> data =
        await post('/inbox/read', data: <String, dynamic>{'agent_id': agentId});
    requestBadgeRefresh();
    return data;
  }

  Future<Map<String, dynamic>> markUnread(String agentId) async {
    final Map<String, dynamic> data = await post('/inbox/unread',
        data: <String, dynamic>{'agent_id': agentId});
    requestBadgeRefresh();
    return data;
  }

  /// 类型化接口: 工作流 (workflow-spec-v0.1)。只读查询 + 新建运行; 推进、
  /// 验收、预算护栏全在 Hub, 客户端不持有任何密钥。
  Future<List<WorkflowTemplate>> listWorkflows() async {
    final List<dynamic> data = await getList('/workflows');
    return data
        .map((dynamic item) => WorkflowTemplate.fromJson(_asListItem(item)))
        .toList();
  }

  /// POST /workflows/templates: 一键添加/导入用户模板 JSON, 坏格式 Hub 拒绝。
  Future<WorkflowTemplate> addWorkflowTemplate(
      Map<String, dynamic> body) async {
    final Map<String, dynamic> data =
        await post('/workflows/templates', data: body);
    return WorkflowTemplate.fromJson(data);
  }

  Future<void> deleteWorkflowTemplate(String workflowId) async {
    await delete('/workflows/${_enc(workflowId)}');
  }

  Future<List<WorkflowRun>> listWorkflowRuns() async {
    final List<dynamic> data = await getList('/workflow-runs');
    return data
        .map((dynamic item) => WorkflowRun.fromJson(_asListItem(item)))
        .toList();
  }

  Future<WorkflowRun> getWorkflowRun(String runId) async {
    final Map<String, dynamic> data =
        await get('/workflow-runs/${_enc(runId)}');
    return WorkflowRun.fromJson(data);
  }

  /// POST /workflows/{id}/runs: body {goal, agents{role: agent_id},
  /// client_idempotency_key}; 同一幂等键重发返回同一个 run, 不会建第二个。
  Future<WorkflowRun> createWorkflowRun(
      String workflowId, Map<String, dynamic> body) async {
    final Map<String, dynamic> data =
        await post('/workflows/${_enc(workflowId)}/runs', data: body);
    return WorkflowRun.fromJson(data);
  }

  Future<WorkflowRun> controlWorkflowRun(String runId, String action) async {
    final Map<String, dynamic> data =
        await post('/workflow-runs/${_enc(runId)}/$action');
    return WorkflowRun.fromJson(data);
  }

  Future<void> deleteWorkflowRun(String runId) async {
    await delete('/workflow-runs/${_enc(runId)}');
  }
}
