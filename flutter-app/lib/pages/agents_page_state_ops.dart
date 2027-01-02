part of 'agents_page.dart';

mixin _AgentsOpsMixin on _AgentsPageStateCore {
  /// 未连接/非 active 成员去连接: 打开连接弹窗并预置已有档案,
  /// 直接生成连接码 (不重建档案)。本体未支持成员走普通成员路。
  Future<void> _reconnectMember(Agent agent) async {
    final String? done = await showDialog<String>(
      context: context,
      builder: (_) => _RegisterAgentDialog(
        initialName: agent.displayName,
        existingAgentId: agent.agentId,
        vendor: _vendorFor(agent.agentId),
        productPrefill: agent.product.isEmpty ? null : agent.product,
        allowGenericConnectCode: true,
      ),
    );
    if (done == null || !mounted) return;
    await _refresh();
  }

  /// 重发连接码: 先吊旧 key/码再生成新码并复制完整指令包。
  Future<void> _resendConnectCode(Agent agent) async {
    if (!canResendConnectCode(agent)) {
      _snack(trf('{0} 当前状态 {1}, 先批准/重新连接后再重发连接码',
          <Object?>[agent.displayName, agent.status]));
      return;
    }
    try {
      final ApiClient api = ref.read(apiClientProvider);
      try {
        await api.revokeConnectKeys(agent.agentId);
      } on ApiException catch (e) {
        if (e.statusCode != 404) rethrow;
      }
      final Map<String, dynamic> res = await api.createConnectCode(
        agentId: agent.agentId,
        name: agent.displayName,
        vendor: agent.product,
        recoverPending: false,
      );
      final String code = (res['code'] ?? '').toString();
      if (code.isEmpty) throw StateError('empty code');
      final String? hubUrl =
          await ref.read(authStoreProvider).connectHubUrl(tunnel.url);
      final String pack = hubUrl == null
          ? code
          : buildConnectInstructionPack(
              connectString: buildConnectString(hubUrl, code),
              name: agent.displayName,
              agentId: agent.agentId,
              product: agent.product.isEmpty ? null : agent.product,
            );
      await Clipboard.setData(ClipboardData(text: pack));
      // 只弹 toast 主人看不到码 (2026-12-29 真机反馈): 弹窗明文
      // 显示指令包 + 到期提示, 可再复制; 已自动复制一份。
      if (mounted) {
        await showDialog<void>(
          context: context,
          builder: (BuildContext ctx) => AlertDialog(
            title: Text(trf('把这段指令发给 {0}', <Object?>[agent.displayName])),
            content: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Text(trf('新连接码已生成并复制 (旧码已失效; {0})',
                      <Object?>[connectCodeExpiryHint(res)])),
                  const SizedBox(height: AppSpacing.sm),
                  SelectableText(pack),
                ],
              ),
            ),
            actions: <Widget>[
              CloudEnvKeyButton(agentId: agent.agentId, name: agent.displayName, vendor: agent.product),
              TextButton(
                onPressed: () async {
                  await Clipboard.setData(ClipboardData(text: pack));
                  if (ctx.mounted) Navigator.of(ctx).pop();
                },
                child: Text(tr('复制指令包')),
              ),
              FilledButton(onPressed: () => Navigator.of(ctx).pop(), child: Text(tr('知道了'))),
            ],
          ),
        );
      }
      await _refresh();
    } catch (e) {
      _snack(e is ApiException
          ? trf('重发连接码失败: {0}', <Object?>[e.message])
          : tr('重发连接码失败, 请重试'));
    }
  }

  /// 非 active 重连: 先试 approve, 被拦改走连接码弹窗。
  Future<void> _reconnectNonActive(Agent agent) async {
    // #j7xnag: Unconnected 是取消连接后保留的档案, 不走 approve,
    // 直接生成新连接码重连 (旧码已在取消时作废)。
    if (agent.status.toLowerCase() == 'pending') {
      try {
        await ref.read(apiClientProvider).reconnectAgent(agent.agentId);
        _snack(trf('{0} 已批准接入', <Object?>[agent.displayName]));
        await _refresh();
        return;
      } on ApiException {
        // 准入被订阅/确认拦: 落到连接码正路, 不报死路。
      }
    }
    await _reconnectMember(agent);
  }

  Future<void> _togglePinMember(Agent agent) async {
    setState(() {
      if (!_pinnedIds.remove(agent.agentId)) _pinnedIds.add(agent.agentId);
    });
    await _persistLocalMemberSets();
  }

  Future<void> _archiveMember(Agent agent, {bool archive = true}) async {
    if (archive) {
      if (!await _confirm(
        trf('归档 {0}?', <Object?>[agent.displayName]),
        tr('归档后它会被暂停、不能接活, 并从成员列表隐藏; '
            '可在筛选里打开「显示归档」恢复可见。'),
        tr('归档'),
      )) {
        return;
      }
      try {
        await ref.read(apiClientProvider).archiveAgentMember(agent.agentId);
      } on ApiException catch (e) {
        _snack(trf('归档失败: {0}', <Object?>[e.message]));
        return;
      }
    }
    setState(() {
      if (archive) {
        _archivedIds.add(agent.agentId);
        if (_openAgentId == agent.agentId) _openAgentId = null;
      } else {
        _archivedIds.remove(agent.agentId);
      }
    });
    await _persistLocalMemberSets();
    _snack(archive
        ? trf('已归档 {0}', <Object?>[agent.displayName])
        : trf('已取消归档 {0} (状态以 Hub 为准, 可能仍暂停)', <Object?>[agent.displayName]));
    await _refresh();
  }

  /// 删除成员: Hub 无真删除端点时回退断开+本地隐藏 (见
  /// api_client.deleteAgentMember), 文案如实说明, 不冒充真删。
  Future<void> _deleteMember(Agent agent) async {
    if (!await _confirm(
      trf('删除成员 {0}?', <Object?>[agent.displayName]),
      tr('删除后它会立即离线、连接密钥失效, 并从成员列表移除。'
          'Hub 没有真删除接口时, 档案会以断开状态留在 Hub, '
          '之后发新连接码还能连回。'),
      tr('删除成员'),
    )) {
      return;
    }
    try {
      final bool hard =
          await ref.read(apiClientProvider).deleteAgentMember(agent.agentId);
      setState(() {
        _deletedIds.add(agent.agentId);
        _pinnedIds.remove(agent.agentId);
        _archivedIds.remove(agent.agentId);
        _batchSelected.remove(agent.agentId);
        if (_openAgentId == agent.agentId) _openAgentId = null;
      });
      await _persistLocalMemberSets();
      _snack(hard
          ? trf('已删除 {0}', <Object?>[agent.displayName])
          : trf('已删除 {0} (Hub 无真删除接口, 已断开并移除)', <Object?>[agent.displayName]));
      await _refresh();
    } on ApiException catch (e) {
      _snack(trf('删除失败: {0}', <Object?>[e.message]));
    }
  }


  Future<void> _nudgeMember(Agent agent, {FleetHeartbeat? heartbeat}) async {
    final String detail = heartbeat == null
        ? ''
        : ' (${fleetHeartbeatLabel(heartbeat.status)}'
            '${heartbeat.attemptId == null ? '' : ' · ${heartbeat.attemptId}'})';
    final String text = trf('催办: 请回报当前进度与卡点{0}', <Object?>[detail]);
    if (!await _confirm(
      trf('催办 {0}?', <Object?>[agent.displayName]),
      trf('将给它派一条催办任务: {0}', <Object?>[text]),
      tr('催办'),
    )) {
      return;
    }
    try {
      await ref.read(apiClientProvider).nudgeAgent(
            agent.agentId,
            text: text,
            idempotencyKey: 'nudge-${newDispatchKey()}',
          );
      _snack(trf('已催办 {0}', <Object?>[agent.displayName]));
      await _refresh();
    } on ApiException catch (e) {
      _snack(trf('催办失败: {0}', <Object?>[e.message]));
    }
  }

  /// 批量操作: 对勾选成员逐个执行, 失败计数如实报, 不整批假成功。
  Future<void> _batchAction(String action) async {
    final List<Agent> targets = _allMembers
        .where((Agent a) => _batchSelected.contains(a.agentId))
        .toList();
    if (targets.isEmpty) {
      _snack(tr('先勾选成员'));
      return;
    }
    if (action == 'archive' || action == 'delete') {
      final bool ok = await _confirm(
        action == 'archive'
            ? trf('批量归档 {0} 名成员?', <Object?>[targets.length])
            : trf('批量删除 {0} 名成员?', <Object?>[targets.length]),
        action == 'archive'
            ? tr('归档后它们会被暂停并从列表隐藏, 可恢复可见。')
            : tr('删除后它们会离线、密钥失效并从列表移除。'),
        action == 'archive' ? tr('归档') : tr('删除成员'),
      );
      if (!ok) return;
    }
    int done = 0;
    int failed = 0;
    final List<String> codePacks = <String>[];
    for (final Agent a in targets) {
      try {
        final ApiClient api = ref.read(apiClientProvider);
        switch (action) {
          case 'archive':
            await api.archiveAgentMember(a.agentId);
            _archivedIds.add(a.agentId);
          case 'delete':
            await api.deleteAgentMember(a.agentId);
            _deletedIds.add(a.agentId);
            _pinnedIds.remove(a.agentId);
            _archivedIds.remove(a.agentId);
          case 'read':
            await api.markRead(a.agentId);
          case 'pin':
            _pinnedIds.add(a.agentId);
          case 'nudge':
            await api.nudgeAgent(a.agentId,
                text: tr('催办: 请回报当前进度与卡点'),
                idempotencyKey: 'nudge-${newDispatchKey()}');
          case 'code':
            // Pending/Suspended 的码兑换必死: 跳过计失败, 不生成
            // 死码也不吊旧码 (单成员菜单同样隐藏重发)。
            if (!canResendConnectCode(a)) {
              throw StateError('agent_not_approved: ${a.status}');
            }
            final Map<String, dynamic> res = await api.createConnectCode(
                agentId: a.agentId,
                name: a.displayName,
                vendor: a.product,
                recoverPending: false);
            codePacks.add(
                '${a.displayName}: ${res['code']} (${connectCodeExpiryHint(res)})');
        }
        done++;
      } catch (_) {
        failed++;
      }
    }
    if (codePacks.isNotEmpty) {
      await Clipboard.setData(ClipboardData(text: codePacks.join('\n')));
    }
    setState(() {
      _batchSelected.clear();
      if (_openAgentId != null && _deletedIds.contains(_openAgentId)) {
        _openAgentId = null;
      }
    });
    await _persistLocalMemberSets();
    _snack(failed == 0
        ? trf('批量完成 {0} 名成员{1}',
            <Object?>[done, codePacks.isEmpty ? '' : tr(', 连接码已复制')])
        : trf('批量完成 {0} 名, 失败 {1} 名', <Object?>[done, failed]));
    await _refresh();
    await _refreshUnread();
  }
}
