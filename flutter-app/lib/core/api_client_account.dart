part of 'api_client.dart';

mixin _ApiAccount on _ApiClientCore {
  /// 编辑自己发的单聊消息: Hub 无消息编辑端点。先试 PATCH;
  /// 路由不存在回退发 [更正] 消息 (原消息保留)。true=真编辑。
  Future<bool> editTaskMessage(
    String taskId,
    String messageId, {
    required String agentId,
    required String newText,
  }) async {
    try {
      try {
        await post(
          '/tasks/${_enc(taskId)}/messages/${_enc(messageId)}/edit',
          data: <String, dynamic>{'text': newText},
        );
      } on ApiException catch (e) {
        if (e.statusCode != 404 && e.statusCode != 405) rethrow;
        await patch(
          '/tasks/${_enc(taskId)}/messages/${_enc(messageId)}',
          data: <String, dynamic>{
            'payload': <String, dynamic>{'text': newText},
          },
        );
      }
      return true;
    } on ApiException catch (e) {
      if (e.statusCode != 404 && e.statusCode != 405) rethrow;
      await sendTaskMessage(taskId, <String, dynamic>{
        'sender_agent_id': 'console',
        'recipient_agent_id': agentId,
        'event_type': 'task.body',
        'payload': <String, dynamic>{
          'text': '${tr('[更正]')} $newText',
          'corrects_message_id': messageId,
        },
      });
      return false;
    }
  }

  /// 撤回自己发的单聊消息: Hub 无消息删除端点。先试 DELETE;
  /// 路由不存在回退发 [撤回] 通知, 调用方本地隐藏。true=真删。
  Future<bool> recallTaskMessage(
    String taskId,
    String messageId, {
    required String agentId,
  }) async {
    try {
      try {
        await post('/tasks/${_enc(taskId)}/messages/${_enc(messageId)}/delete',
            data: <String, dynamic>{});
      } on ApiException catch (e) {
        if (e.statusCode != 404 && e.statusCode != 405) rethrow;
        await delete('/tasks/${_enc(taskId)}/messages/${_enc(messageId)}');
      }
      return true;
    } on ApiException catch (e) {
      if (e.statusCode != 404 && e.statusCode != 405) rethrow;
      await sendTaskMessage(taskId, <String, dynamic>{
        'sender_agent_id': 'console',
        'recipient_agent_id': agentId,
        'event_type': 'task.body',
        'payload': <String, dynamic>{
          'text': tr('[撤回] 上一条消息已撤回, 请忽略。'),
          'recalls_message_id': messageId,
        },
      });
      return false;
    }
  }

  /// GET /agents/{id}/subscription: 无记录时 200 且 subscription 为 null,
  /// 原样返回整个响应体 (含顶层 subscription_status), 不当 404 处理。
  Future<Map<String, dynamic>> getAgentSubscription(String agentId) async {
    return get('/agents/${_enc(agentId)}/subscription');
  }

  /// GET /billing/plans: 收款门 enabled + 套餐列表。门关时客户端
  /// 禁用购买按钮; 服务端仍须自校验门与套餐, 不信客户端。
  Future<Map<String, dynamic>> getBillingPlans() async {
    return get('/billing/plans');
  }

  /// POST /billing/checkout-session: 只创建支付会话, 本端不真收款。
  /// 请求体按服务端 CheckoutIn: plan/success_url/cancel_url/
  /// idempotency_key; 回跳址由 Hub https 地址拼, Hub 非 https
  /// fail-closed 不发请求。idempotency_key 按购买尝试持久,
  /// 同尝试重试复用同键防重复会话。
  Future<Map<String, dynamic>> createBillingCheckoutSession(
    String plan,
    String idempotencyKey,
  ) async {
    final String hubUrl = await _authStore.readHubUrl();
    final ({String successUrl, String cancelUrl})? urls =
        billingReturnUrls(hubUrl);
    if (urls == null) {
      throw ApiException(
          statusCode: null, message: tr('Hub 地址非 https, 无法创建支付会话'));
    }
    return post(
      '/billing/checkout-session',
      data: buildCheckoutRequest(
        plan: plan,
        successUrl: urls.successUrl,
        cancelUrl: urls.cancelUrl,
        idempotencyKey: idempotencyKey,
      ),
    );
  }

  /// POST /agents/{id}/identity: 把登录身份 (vendor + SHA-256 账号哈希) 绑到
  /// 该成员当前有效的订阅; 已绑定同一身份时 created 为 false (幂等)。
  Future<Map<String, dynamic>> bindAgentIdentity(
    String agentId,
    String vendor,
    String accountRefHash,
  ) async {
    return post(
      '/agents/${_enc(agentId)}/identity',
      data: <String, dynamic>{
        'vendor': vendor,
        'account_ref_hash': accountRefHash
      },
    );
  }

  /// GET /agents/{id}/identity: binding 为 null 表示未绑定 (binding_status: none)。
  Future<Map<String, dynamic>> getAgentIdentity(String agentId) async {
    return get('/agents/${_enc(agentId)}/identity');
  }

  /// POST /agents/{id}/identity/release: 解除该成员的身份绑定。
  Future<Map<String, dynamic>> releaseAgentIdentity(String agentId) async {
    return post('/agents/${_enc(agentId)}/identity/release',
        data: <String, dynamic>{});
  }

  /// GET /agents/{id}/wake: 该成员登记的唤醒邮箱/webhook (密钥不回读)。
  Future<AgentWakeChannel> getAgentWake(String agentId) async {
    final Map<String, dynamic> data =
        await get('/agents/${_enc(agentId)}/wake');
    return AgentWakeChannel.fromJson(data);
  }

  /// PUT /agents/{id}/wake: 部分更新, 传 null 清除该字段; 不传的字段不动。
  /// webhookSecret 为 null 表示不动现有密钥 (清除 webhook 时 Hub 一并清)。
  Future<AgentWakeChannel> updateAgentWake(
    String agentId, {
    required String? email,
    required String? webhookUrl,
    String? webhookSecret,
  }) async {
    final Map<String, dynamic> data = await put(
      '/agents/${_enc(agentId)}/wake',
      data: <String, dynamic>{
        'email': email,
        'webhook_url': webhookUrl,
        if (webhookSecret != null) 'webhook_secret': webhookSecret,
      },
    );
    return AgentWakeChannel.fromJson(data);
  }

  /// GET /events?since=&limit= (REST 补齐, limit 1-500)。
  Future<Map<String, dynamic>> getEvents({int? since, int? limit}) async {
    final Map<String, dynamic> query = <String, dynamic>{
      if (since != null) 'since': since,
      if (limit != null) 'limit': limit.clamp(1, 500),
    };
    return get('/events', queryParameters: query.isEmpty ? null : query);
  }

  /// 首页工作台 (#516/#518): GET /home/tasks 三态纯读投影。
  /// 一次拉全 (cursor 跟随, 上限 5 页 x 200), 前端按
  /// status=in_review 分出待验收列, 一卡只进一列。
  Future<List<HomeTaskItem>> listHomeTasks() async {
    final List<HomeTaskItem> all = <HomeTaskItem>[];
    String? cursor;
    for (int page = 0; page < 5; page++) {
      final Map<String, dynamic> data = await get('/home/tasks',
          queryParameters: <String, dynamic>{
            'limit': 200,
            if (cursor != null) 'cursor': cursor,
          });
      final dynamic items = data['items'];
      if (items is List) {
        all.addAll(items.map(
            (dynamic e) => HomeTaskItem.fromJson(asJsonMap(e))));
      }
      final dynamic next = data['next_cursor'];
      cursor = next is String && next.isNotEmpty ? next : null;
      if (cursor == null) break;
    }
    return all;
  }

  /// POST /home/tasks 派活。Idempotency-Key 由调用方持有:
  /// 同一派活重试复用同 key, 服务端只建一张卡。
  Future<HomeTaskItem> dispatchHomeTask({
    required String text,
    required String idempotencyKey,
    String? assignee,
  }) async {
    final Map<String, dynamic> data = await postWithHeaders('/home/tasks',
        data: <String, dynamic>{
          'text': text,
          if (assignee != null && assignee.isNotEmpty)
            'assignee': assignee,
        },
        headers: <String, String>{'Idempotency-Key': idempotencyKey});
    return HomeTaskItem.fromJson(data);
  }

  /// POST /home/tasks/{id}/review 验收。打回 reason 必填
  /// (服务端 422 兜底); If-Match 带卡 version 防过期覆盖。
  Future<HomeTaskItem> reviewHomeTask({
    required String taskId,
    required bool accepted,
    required String idempotencyKey,
    String reason = '',
    int? version,
  }) async {
    final Map<String, dynamic> data =
        await postWithHeaders('/home/tasks/${_enc(taskId)}/review',
            data: <String, dynamic>{
              'verdict': accepted ? 'accepted' : 'returned',
              if (reason.trim().isNotEmpty) 'reason': reason.trim(),
            },
            headers: <String, String>{
              'Idempotency-Key': idempotencyKey,
              if (version != null) 'If-Match': '$version',
            });
    return HomeTaskItem.fromJson(data);
  }

  /// GET /home/tasks/{id} 验收详情 (#516 s4): 结论/证据链接/
  /// 验收标准/attempt 记录, 验收区点开即看。旧 Hub 无此路由
  /// 时抛 ApiException, 调用方明说失败不空白。
  Future<HomeTaskDetail> getHomeTaskDetail(String taskId) async {
    final Map<String, dynamic> data =
        await get('/home/tasks/${_enc(taskId)}');
    return HomeTaskDetail.fromJson(data);
  }
}
