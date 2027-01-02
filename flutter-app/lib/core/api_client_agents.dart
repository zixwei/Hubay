part of 'api_client.dart';

mixin _ApiAgents on _ApiClientCore {

  /// GET /bootstrap: 首屏四分区一次拿齐; 分区坏时回退单端点。
  Future<BootstrapSnapshot> fetchBootstrap() async {
    final dynamic raw = await _cachedGetData(
      '/bootstrap',
      null,
      (Options options, String? etag) async {
        // #jty691 INM0 fix: bootstrap revalidates like every other
        // polling GET; ignoring the retained etag made the main
        // refresh route never 304.
        final Response<dynamic> response = await _request(
          () => _dio.get<dynamic>(
            '/bootstrap',
            options: Options(
              extra: options.extra,
              headers: <String, dynamic>{
                ...?options.headers,
                if (etag != null) 'If-None-Match': etag,
              },
              validateStatus: (int? s) =>
                  s != null && ((s >= 200 && s < 300) || s == 304),
              connectTimeout: ApiClient.bootstrapProbeTimeout,
              sendTimeout: ApiClient.bootstrapProbeTimeout,
              receiveTimeout: ApiClient.bootstrapProbeTimeout,
            ),
          ),
          retryable: false,
        );
        return (
          data: response.data,
          etag: response.headers.value('etag'),
          notModified: response.statusCode == 304,
        );
      },
    );
    final Map<String, dynamic> data = asJsonMap(raw);
    List<T>? section<T>(String name, T Function(Map<String, dynamic>) parse) {
      try {
        final dynamic raw = data[name];
        if (raw is! List) return null;
        return raw.map((dynamic e) => parse(_asListItem(e))).toList();
      } catch (_swE, _swSt) {
        logSwallowed('api_client.dart', _swE, _swSt);
        return null;
      }
    }

    final dynamic needs = data['needs_you'];
    return BootstrapSnapshot(
      agents: section<Agent>('agents', Agent.fromJson),
      tasks: section<TaskItem>('tasks', TaskItem.fromJson),
      groupChats: section<GroupChat>('group_chats', GroupChat.fromJson),
      needsYou: needs is Map ? Map<String, dynamic>.from(needs) : null,
    );
  }

  /// Agents 首屏加载 (B4-R3): 探针与 listApprovals 并发,
  /// 失败分区为 null 并逐区回退单端点。
  /// [probeTimeout] 探针等待上限: 到期按 null 回退。
  Future<AgentsHomeData> loadAgentsHome({
    Duration probeTimeout = ApiClient.bootstrapProbeTimeout,
  }) async {
    Future<BootstrapSnapshot?> probe() {
      return fetchBootstrap()
          .then<BootstrapSnapshot?>(
            (BootstrapSnapshot s) => s,
            onError: (Object _) => null,
          )
          .timeout(probeTimeout, onTimeout: () => null);
    }

    final List<Object?> first = await Future.wait<Object?>(
      <Future<Object?>>[probe(), listApprovals()],
    );
    final BootstrapSnapshot? boot = first[0] as BootstrapSnapshot?;
    final List<Approval> approvals = first[1]! as List<Approval>;
    final List<Object> sections = await Future.wait<Object>(
      <Future<Object>>[
        boot?.agents != null
            ? Future<List<Agent>>.value(boot!.agents)
            : listAgents(),
        boot?.tasks != null
            ? Future<List<TaskItem>>.value(boot!.tasks)
            : listTasks(),
      ],
    );
    return AgentsHomeData(
      agents: sections[0] as List<Agent>,
      tasks: sections[1] as List<TaskItem>,
      approvals: approvals,
    );
  }

  /// 类型化接口: Agents 与连接器。
  Future<List<Agent>> listAgents() async {
    final List<dynamic> data = await getList('/agents');
    return data
        .map((dynamic item) => Agent.fromJson(_asListItem(item)))
        .toList();
  }


  /// 一键连接码: 凭码的 agent 向 Hub 领自己的钥匙 (docs/tunnel-connect.md)。
  ///
  /// 预填成员是 Pending (建档案后首次连接) 时 Hub 生成端回 409
  /// agent_not_approved: 先取消连接把档案转 Unconnected (保留
  /// 档案, 作废旧码/待批准记录) 再重试生成一次, 首次连接不断。
  /// Suspended 取消连接同样被 Hub 拒, 原样抛 409 明确 detail,
  /// 不静默绕过重新批准。重发路径传 recoverPending=false 并在
  /// UI 先做状态门, 不走这条恢复。
  Future<Map<String, dynamic>> createConnectCode({
    String agentId = '',
    String name = '',
    String vendor = '',
    bool recoverPending = true,
  }) async {
    Future<Map<String, dynamic>> mint() => post(
          '/connect-codes',
          data: <String, dynamic>{
            'agent_id': agentId,
            'name': name,
            // 本体产品预填 vendor, redeem 落库 product, Hub 才能按
            // 本体守卫 (禁 API 档冒充, 握手状态) 认它。
            if (vendor.isNotEmpty) 'vendor': vendor,
            'ttl_minutes': ApiClient.connectCodeTtlMinutes,
          },
          // 建成员幂等 (已建好的不会重复建), 链路抖动时自动重试,
          // 不再把"请求超时"红字甩给用户手动点。
          retryable: true,
        );
    try {
      return await mint();
    } on ApiException catch (e) {
      if (!recoverPending ||
          agentId.isEmpty ||
          e.statusCode != 409 ||
          !e.message.startsWith('agent_not_approved')) {
        rethrow;
      }
      try {
        await cancelAgentConnection(agentId);
      } on ApiException {
        // Suspended 等不可取消状态: 抛回生成端的明确 detail,
        // 不让取消连接的 agent_not_connecting 盖掉原因。
        throw e;
      }
      return mint();
    }
  }

  /// 密钥库 (docs/secret-vault.md): 管理端只见名字与授权名单,
  /// Hub 从不把敏感原文发回来; value 只写不读。
  Future<List<SecretEntry>> listSecrets() async {
    final List<dynamic> data = await getList('/secrets');
    return data
        .map((dynamic item) => SecretEntry.fromJson(_asListItem(item)))
        .toList();
  }

  /// 已保存项的脱敏详情 (#r9bsit): 非密码字段回显, 密码字段只有
  /// 「已设置」标记, Hub 不把密码发回管理端。
  Future<SecretDetail> getSecretDetail(String name) async {
    final Map<String, dynamic> data = await get('/secrets/${_enc(name)}');
    return SecretDetail.fromJson(data);
  }

  /// 新增或更新一条密钥; agentIds 非空时同时替换授权名单,
  /// 传 null 表示保持原授权不变。keepSensitiveFields 为 true 时是
  /// 结构化更新: 表单里留空的密码等敏感字段保留已存值, 改账号
  /// 不用重填密码 (#r9bsit)。
  /// validityTouched 为 true 时才带 validity_days: 正整数 = 从这次
  /// 保存起重新计时, null = 永不过期; 不带则保持原计时不变。
  Future<SecretEntry> putSecret({
    required String name,
    required String value,
    List<String>? agentIds,
    bool keepSensitiveFields = false,
    int? validityDays,
    bool validityTouched = false,
  }) async {
    final Map<String, dynamic> data = await post(
      '/secrets',
      data: <String, dynamic>{
        'name': name,
        'value': value,
        if (agentIds != null) 'agent_ids': agentIds,
        if (keepSensitiveFields) 'keep_sensitive_fields': true,
        if (validityTouched) 'validity_days': validityDays,
      },
    );
    return SecretEntry.fromJson(data);
  }

  /// 只改有效期不重填密钥值: 正整数重新计时, null 永不过期。
  Future<SecretEntry> setSecretExpiry(
    String name,
    int? validityDays,
  ) async {
    final Map<String, dynamic> data = await put(
      '/secrets/${_enc(name)}/expiry',
      data: <String, dynamic>{'validity_days': validityDays},
    );
    return SecretEntry.fromJson(data);
  }

  /// 领到期提醒 (到期前 7/3/1 天各一条, 每条只发一次)。
  /// 旧版 Hub 没有这个接口时返回空, 不挡密钥页加载。
  Future<List<SecretExpiryReminder>> fetchSecretExpiryReminders() async {
    try {
      final Map<String, dynamic> data = await get('/secrets/expiry/reminders');
      final Object? raw = data['reminders'];
      if (raw is! List) return const <SecretExpiryReminder>[];
      return raw
          .whereType<Map<String, dynamic>>()
          .map(SecretExpiryReminder.fromJson)
          .toList();
    } catch (_swE, _swSt) {
      logSwallowed('api_client.dart', _swE, _swSt);
      return const <SecretExpiryReminder>[];
    }
  }

  Future<SecretEntry> setSecretGrants(
    String name,
    List<String> agentIds,
  ) async {
    final Map<String, dynamic> data = await put(
      '/secrets/${_enc(name)}/grants',
      data: <String, dynamic>{'agent_ids': agentIds},
    );
    return SecretEntry.fromJson(data);
  }

  /// 改名已保存密钥: 值/授权/有效期保留, Hub 重加密 (AAD 绑名字)。
  Future<SecretEntry> renameSecret(String name, String newName) async {
    final Map<String, dynamic> data = await put(
      '/secrets/${_enc(name)}/rename',
      data: <String, dynamic>{'new_name': newName},
    );
    return SecretEntry.fromJson(data);
  }

  Future<void> deleteSecret(String name) async {
    await delete('/secrets/${_enc(name)}');
  }

  Future<List<Connector>> listConnectors() async {
    final List<dynamic> data = await getList('/connectors');
    return data
        .map((dynamic item) => Connector.fromJson(_asListItem(item)))
        .toList();
  }

  Future<Agent> approveAgent(String agentId) async {
    final Map<String, dynamic> data = await post(
      '/agents/${_enc(agentId)}/approve',
      data: <String, dynamic>{},
    );
    return Agent.fromJson(data);
  }

  /// PATCH /agents/{id}: 主人改成员显示名/职责。agent_id 与产品名
  /// 不变, 连接不断; 名字不能为空, 职责可清空。
  Future<Agent> updateAgentProfile(
    String agentId, {
    required String name,
    required String role,
    List<String>? capabilities,
    String? responseTier,
    bool? canDispatch,
  }) async {
    final Map<String, dynamic> data = await patch(
      '/agents/${_enc(agentId)}',
      data: <String, dynamic>{
        'name': name,
        'role': role,
        if (capabilities != null) 'capabilities': capabilities,
        if (responseTier != null) 'response_tier': responseTier,
        if (canDispatch != null) 'can_dispatch': canDispatch,
      },
    );
    return Agent.fromJson(data);
  }

  /// PUT /agents/order: 拖动排序落位后把完整成员顺序存 Hub (#yta086),
  /// 重启与多端都按这个顺序。返回 Hub 排好的完整 id 顺序。
  Future<List<String>> reorderAgents(List<String> agentIds) async {
    final Map<String, dynamic> data = await put(
      '/agents/order',
      data: <String, dynamic>{'agent_ids': agentIds},
    );
    final dynamic ids = data['agent_ids'];
    return ids is List
        ? ids.map((dynamic e) => e.toString()).toList()
        : <String>[];
  }

  /// POST /agents/{id}/disconnect: 主人断开已连接成员 (立即离线,
  /// agent_key 失效, 记审计; 之后发新连接码可连回)。
  /// 旧版云端 Hub 没有这个接口 (路由 404 "Not Found", 2026-12-15
  /// 实测): 回退到旧接口组合 connect/revoke (吊销全部已发 key) +
  /// suspend (暂停成员), 效果等同断开, 轮换 key 不必等 Hub 升级。
  /// 成员不存在的 404 ("agent not found") 不回退, 原样报错。
  Future<Agent> disconnectAgent(String agentId) async {
    try {
      final Map<String, dynamic> data = await post(
        '/agents/${_enc(agentId)}/disconnect',
        data: <String, dynamic>{},
      );
      return Agent.fromJson(data);
    } on ApiException catch (e) {
      if (e.statusCode != 405 &&
          (e.statusCode != 404 || e.message != 'Not Found')) rethrow;
      await post(
        '/agents/${_enc(agentId)}/connect/revoke',
        data: <String, dynamic>{},
      );
      return suspendAgent(agentId);
    }
  }

  /// POST /agents/{id}/connect/cancel (#j7xnag): 取消连接中/待批准
  /// (Pending) 成员。Hub 同事务作废旧连接码与待批准 agent.admit
  /// 记录, 档案回 Unconnected 可重新去连接; Active/Suspended 返回
  /// 409, 不触碰已连接成员的断开/删除。
  Future<Agent> cancelAgentConnection(String agentId) async {
    final Map<String, dynamic> data = await post(
      '/agents/${_enc(agentId)}/connect/cancel',
      data: <String, dynamic>{},
    );
    return Agent.fromJson(data);
  }

  Future<Agent> suspendAgent(String agentId) async {
    final Map<String, dynamic> data = await post(
      '/agents/${_enc(agentId)}/suspend',
      data: <String, dynamic>{},
    );
    return Agent.fromJson(data);
  }

  /// POST /agents/{id}/connect/revoke: 吊销全部已发连接 key
  /// (重发连接码前先吊旧码/key, 旧码立即失效)。
  Future<int> revokeConnectKeys(String agentId) async {
    final Map<String, dynamic> data = await post(
      '/agents/${_enc(agentId)}/connect/revoke',
      data: <String, dynamic>{},
      // 吊销全部 key 幂等 (再调 revoked=0): 重发连接码第一步
      // 不能因链路抖动/凭据瞬时读空就整条失败。
      retryable: true,
    );
    return (data['revoked'] as num?)?.toInt() ?? 0;
  }

  /// 删除成员: 先试真删除 DELETE /agents/{id}; 旧 Hub 路由不存在
  /// (404/405) 回退 disconnect。true=Hub 真删, false=回退断开。
  Future<bool> deleteAgentMember(String agentId) async {
    try {
      await delete('/agents/${_enc(agentId)}');
      return true;
    } on ApiException catch (e) {
      if (e.statusCode != 405 &&
          (e.statusCode != 404 || e.message != 'Not Found')) rethrow;
      await disconnectAgent(agentId);
      return false;
    }
  }

  Future<List<String>> agentScopes(String agentId) async {
    final Map<String, dynamic> data =
        await get('/agents/${_enc(agentId)}/scopes');
    return ((data['scopes'] as List?) ?? <dynamic>[])
        .map((dynamic e) => e.toString())
        .toList();
  }

  Future<List<String>> setAgentAdmin(String agentId, bool admin) async {
    final Set<String> scopes = (await agentScopes(agentId)).toSet();
    if (admin) {
      scopes.add('admin');
    } else {
      scopes.remove('admin');
    }
    final Map<String, dynamic> data = await patch(
      '/agents/${_enc(agentId)}/scopes',
      data: <String, dynamic>{'scopes': scopes.toList()..sort()},
    );
    return ((data['scopes'] as List?) ?? <dynamic>[])
        .map((dynamic e) => e.toString())
        .toList();
  }

  /// 归档成员: Hub 无成员归档端点, 服务端=suspend; 本地隐藏/恢复
  /// 由客户端归档集管, 取消归档不自动 approve。
  Future<Agent> archiveAgentMember(String agentId) => suspendAgent(agentId);

  /// 非 active 重连第一步: Pending 先 approve, 被拦改走连接码。
  Future<Agent> reconnectAgent(String agentId) => approveAgent(agentId);

  /// 催办: 派一条 REQUIRED 催办任务 (幂等键防连点双派)。
  Future<TaskItem> nudgeAgent(
    String agentId, {
    required String text,
    required String idempotencyKey,
  }) {
    return createTask(<String, dynamic>{
      'agent_id': agentId,
      'title': text.length <= 20 ? text : text.substring(0, 20),
      'task_class': 'REQUIRED',
      'body': text,
      'client_idempotency_key': idempotencyKey,
    });
  }
}
