part of 'agents_page.dart';

mixin _AgentsMenuMixin on _AgentsPageStateCore {
  Future<void> _showMemberMenu(Agent agent, Offset position) async {
    final RenderBox overlay =
        Overlay.of(context).context.findRenderObject()! as RenderBox;
    final String? choice = await showMenu<String>(
      context: context,
      position: RelativeRect.fromRect(
        position & const Size(1, 1),
        Offset.zero & overlay.size,
      ),
      items: <PopupMenuEntry<String>>[
        PopupMenuItem<String>(value: 'status', child: Text(tr('队员状态'))),
        PopupMenuItem<String>(value: 'edit', child: Text(tr('编辑成员'))),
        PopupMenuItem<String>(value: 'main', child: Text(tr('设为主聊'))),
        PopupMenuItem<String>(value: 'wake', child: Text(tr('唤醒方式'))),
        PopupMenuItem<String>(
            value: 'pin',
            child: Text(
                _pinnedIds.contains(agent.agentId) ? tr('取消置顶') : tr('置顶成员'))),
        if (!_isConnected(agent))
          PopupMenuItem<String>(
              value: 'reconnect', child: Text(tr('去连接 / 重连'))),
        if (canResendConnectCode(agent))
          PopupMenuItem<String>(value: 'code', child: Text(tr('重发连接码'))),
        if (canResendConnectCode(agent))
          PopupMenuItem<String>(value: 'cloud-env-key', child: Text(tr('复制云端环境变量 Key'))),
        PopupMenuItem<String>(value: 'nudge', child: Text(tr('催办'))),
        // #j7xnag: 连接中/待批准可取消连接 (后端作废旧码/待批准)。
        if (canCancelAgentConnection(agent))
          PopupMenuItem<String>(value: 'cancel-connect', child: Text(tr('取消连接'))),
        // #jwwcpv: 已连接成员可断开 (二次确认在 _disconnectMember)。
        if (agent.status.toLowerCase() == 'active')
          PopupMenuItem<String>(value: 'disconnect', child: Text(tr('断开连接'))),
        PopupMenuItem<String>(value: 'unread', child: Text(tr('标为未读'))),
        PopupMenuItem<String>(value: 'batch', child: Text(tr('批量选择'))),
        PopupMenuItem<String>(
            value: 'archive',
            child: Text(_archivedIds.contains(agent.agentId)
                ? tr('取消归档')
                : tr('归档成员'))),
        PopupMenuItem<String>(
            value: 'admin', child: Text(tr('设为管理员 / 取消管理员'))),
        PopupMenuItem<String>(value: 'delete', child: Text(tr('删除成员'))),
      ],
    );
    if (choice == 'cancel-connect' && mounted) await _cancelConnectionMember(agent);
    if (choice == 'disconnect' && mounted) await _disconnectMember(agent);
    if (choice == 'pin' && mounted) await _togglePinMember(agent);
    if (choice == 'reconnect' && mounted) await _reconnectNonActive(agent);
    if (choice == 'code' && mounted) await _resendConnectCode(agent);
    if (choice == 'cloud-env-key' && mounted) await issueAndCopyCloudEnvKey(ref: ref, messenger: ScaffoldMessenger.of(context), agentId: agent.agentId, name: agent.displayName, vendor: agent.product, isMounted: () => mounted);
    if (choice == 'nudge' && mounted) await _nudgeMember(agent);
    if (choice == 'archive' && mounted) {
      await _archiveMember(agent,
          archive: !_archivedIds.contains(agent.agentId));
    }
    if (choice == 'admin' && mounted) {
      final api = ref.read(apiClientProvider);
      final bool isAdmin =
          (await api.agentScopes(agent.agentId)).contains('admin');
      await api.setAgentAdmin(agent.agentId, !isAdmin);
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(
            content: Text(!isAdmin ? tr('已设为管理员') : tr('已取消管理员'))));
      }
    }
    if (choice == 'delete' && mounted) await _deleteMember(agent);
    if (choice == 'batch' && mounted) {
      setState(() {
        _batchMode = true;
        _batchSelected.add(agent.agentId);
      });
    }
    if (choice == 'main') await _setMainSlot(agent.agentId);
    if (choice == 'wake' && mounted) await _openWakeChannel(agent);
    if (choice == 'status' && mounted) _showMemberStatus(agent);
    if (choice == 'edit' && mounted) await _openEditMember(agent);
    if (choice == 'unread' && mounted) {
      await ref.read(apiClientProvider).markUnread(agent.agentId);
      await _refreshUnread();
    }
  }

  /// 队员状态卡 (合并版): 名单管理并入工作台后, 点队员右键看
  /// 状态。运行位置与本体模型由队员心跳自报, 未报显示未上报,
  /// Hubay 不猜也不推理。
  void _showMemberStatus(Agent agent) {
    final Iterable<TaskItem> doing = _tasks.where(
      (TaskItem t) => t.agentId == agent.agentId && t.status == 'working',
    );
    final String currentTask = doing.isEmpty
        ? tr('无')
        : (doing.first.title.isEmpty ? doing.first.taskId : doing.first.title);
    final DateTime? heartbeat = latestHeartbeatAt(agent);
    Widget row(String label, String value) => Padding(
          padding: const EdgeInsets.symmetric(vertical: 3),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              SizedBox(width: 110, child: Text(label)),
              Expanded(child: Text(value)),
            ],
          ),
        );
    showDialog<void>(
      context: context,
      builder: (BuildContext dialogContext) => AlertDialog(
        title: Text(agent.displayName),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            row(tr('状态'), _statusLine(agent)),
            row(tr('运行位置'), agent.runtimeLabel),
            row(tr('本体模型'), agent.modelLabel),
            row(tr('当前任务'), currentTask),
            row(tr('最近心跳'), heartbeat?.toLocal().toString() ?? tr('未上报')),
            row(tr('可派活给其他成员'), agent.canDispatch ? tr('是') : tr('否')),
            if ((_dispatchQuota[agent.agentId] ?? const <QuotaSnapshotView>[])
                .isNotEmpty) ...<Widget>[
              const SizedBox(height: 8),
              QuotaSnapshotList(views: _dispatchQuota[agent.agentId]!),
            ],
          ],
        ),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(),
            child: Text(tr('关闭')),
          ),
        ],
      ),
    );
  }

  /// 成员右键菜单「唤醒方式」: 看/改该成员登记的唤醒邮箱与 webhook。
  Future<void> _openWakeChannel(Agent agent) async {
    final ApiClient api = ref.read(apiClientProvider);
    await showDialog<void>(
      context: context,
      builder: (_) => WakeChannelDialog(
        agentName: agent.displayName,
        load: () => api.getAgentWake(agent.agentId),
        save: (String? email, String? webhookUrl, String? secret) =>
            api.updateAgentWake(agent.agentId,
                email: email, webhookUrl: webhookUrl, webhookSecret: secret),
      ),
    );
  }

  /// #j7xnag: 取消连接中/待批准成员。二次确认防误点; Hub 作废
  /// 旧连接码与待批准记录, 档案回未连接, 之后可重新去连接。
  Future<void> _cancelConnectionMember(Agent agent) async {
    if (!await _confirm(
      trf('取消连接 {0}?', <Object?>[agent.displayName]),
      tr('取消后, 已发出的连接码和待批准记录都会失效, '
          '这张卡回到未连接; 之后点「去连接」可重新连接。'),
      tr('取消连接'),
    )) {
      return;
    }
    try {
      await ref.read(apiClientProvider).cancelAgentConnection(agent.agentId);
      if (!mounted) return;
      _snack(trf('已取消连接 {0}', <Object?>[agent.displayName]));
      await _refresh();
    } on ApiException catch (e) {
      if (!mounted) return;
      _snack(trf('取消连接失败: {0}', <Object?>[e.message]));
    }
  }

  /// #jwwcpv: 断开已连接成员。二次确认防误点; 断开后立即离线且
  /// agent_key 失效, 之后重新发连接码可连回同一成员。
  Future<void> _disconnectMember(Agent agent) async {
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext dialogContext) => AlertDialog(
        title: Text(trf('断开 {0}?', <Object?>[agent.displayName])),
        content: Text(tr('断开后它会立即离线, 现在的连接密钥失效, 不能再接活或回报。') +
            tr('之后重新发一个连接码, 还能连回这个成员。')),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(false),
            child: Text(tr('取消')),
          ),
          FilledButton(
            onPressed: () => Navigator.of(dialogContext).pop(true),
            child: Text(tr('断开连接')),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    try {
      await ref.read(apiClientProvider).disconnectAgent(agent.agentId);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(trf('已断开 {0}', <Object?>[agent.displayName]))),
      );
      await _refresh();
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(trf('断开失败: {0}', <Object?>[e.message]))),
      );
    }
  }

  /// 编辑成员: 改显示名/职责存 Hub, agent_id 不变连接不断;
  /// 保存后刷新列表, 主槽/群聊/任务指派都读同一份成员数据。
  Future<void> _openEditMember(Agent agent) async {
    final bool? saved = await showDialog<bool>(
      context: context,
      builder: (_) => _EditMemberDialog(
        agent: agent,
        initialRole: _rawRoleFor(agent) ?? '',
      ),
    );
    if (saved == true && mounted) {
      await _loadLocal();
      await _refresh();
    }
  }

  /// 可连接的 agent 收起入口加展开列表 (主人 2026-12-22)。
  /// 心跳悬浮数值条 (muse FAIL 整改 + AMD DeepSeek 建议):
  /// 状态灯圆点 + 心跳数/超时数一行收起, 点击弹性展开心跳行
  /// (催办保留); 折进计数行下方, 不再左栏底部单独一块。
  List<Widget> _connectableSection(bool compact) {
    final String q = _query.trim().toLowerCase();
    final List<ConnectableAgentDef> matches = connectableAgentCatalog
        .where((ConnectableAgentDef d) =>
            q.isEmpty ||
            d.name.toLowerCase().contains(q) ||
            d.vendorLabel.toLowerCase().contains(q) ||
            d.form.toLowerCase().contains(q))
        .toList();
    final bool expanded = _connectableExpanded || q.isNotEmpty;
    return <Widget>[
      InkWell(
        key: const ValueKey<String>('connectable-agents-entry'),
        onTap: () =>
            setState(() => _connectableExpanded = !_connectableExpanded),
        child: Padding(
          padding: const EdgeInsets.fromLTRB(
              AppSpacing.sm, AppSpacing.sm, AppSpacing.sm, AppSpacing.xs),
          child: Row(
            children: <Widget>[
              Expanded(
                child: Text(
                  trf('可连接的 agent ({0})', <Object?>[matches.length]),
                  style: Theme.of(context).textTheme.labelMedium,
                ),
              ),
              Icon(expanded ? Icons.expand_less : Icons.expand_more, size: 18),
            ],
          ),
        ),
      ),
      if (expanded)
        for (final ConnectableAgentDef def in matches)
          _ConnectableAgentRow(
            def: def,
            compact: compact,
            onTap: () => _openConnectableGuide(def),
          ),
    ];
  }

  /// 「可连接的 agent」入口: 点开看该家接入指引, 指引里可直接添加成员。
  Future<void> _openConnectableGuide(ConnectableAgentDef def) async {
    final String? add = await showDialog<String>(
      context: context,
      builder: (_) => _ConnectableAgentGuideDialog(def: def),
    );
    if (!mounted || add == null) return;
    if (add == 'add' && def.canGenerateConnectCode) {
      await _openRegister(entry: def);
    } else if (add == 'generic') {
      // 本体未支持: 仍可发连接码添加为普通成员 (不预填产品、
      // 不冒充本体, 界面明示非本体)。
      await _openRegister(entry: def, genericMember: true);
    }
  }

  Future<void> _openRegister(
      {ConnectableAgentDef? entry,
      bool genericMember = false,
      String initialName = ''}) async {
    if (entry != null && !entry.canGenerateConnectCode && !genericMember) {
      return;
    }
    final String? newId = await showDialog<String>(
      context: context,
      builder: (_) => _RegisterAgentDialog(
        initialName: entry?.name ?? initialName,
        vendor: genericMember ? null : entry?.id,
        allowGenericConnectCode: genericMember,
        nativeProduct: (!genericMember && entry != null && entry.nativeOnly)
            ? entry.name
            : null,
        // 目录入口把产品名预填进连接码 vendor: redeem 落库 product
        // 以主人预填为准, agent 自报写错也不丢 logo/产品。本体
        // 未支持的入口不预填 (那类入口不该生成连接码冒充本体)。
        productPrefill: (!genericMember &&
                entry != null &&
                entry.bodyStatus != 'unsupported')
            ? entry.name
            : null,
      ),
    );
    if (newId == null || !mounted) return;
    await _loadLocal();
    if (!mounted) return;
    await _refresh();
  }

  void _persistPaneWidths() {
    unawaited(ref.read(vendorStoreProvider).writePaneWidths(<String, double>{
      if (_contactsWidthOverride != null) 'contacts': _contactsWidthOverride!,
      if (_boardWidthOverride != null) 'board': _boardWidthOverride!,
    }));
  }
}
