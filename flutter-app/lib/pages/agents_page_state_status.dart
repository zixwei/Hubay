part of 'agents_page.dart';

mixin _AgentsStatusMixin on _AgentsPageStateCore {
  /// "+" 菜单 (§5): 两项并排 "添加成员" (连接流程, 行为不变) / "创建群聊"。
  /// 不新增 "创建 Agent" 文案 (原则 8: Hubay 不造 agent)。
  Future<void> _onAddMenu(String choice) async {
    if (choice == 'member') {
      await _openRegister();
    } else if (choice == 'group') {
      await _openCreateGroup();
    }
  }

  Future<void> _openCreateGroup() async {
    final GroupChat? chat = await showDialog<GroupChat>(
      context: context,
      builder: (_) => CreateGroupChatDialog(agents: _members),
    );
    if (chat == null || !mounted) return;
    await _refreshGroupChats();
    if (!mounted) return;
    _openGroup(chat.chatId);
  }

  /// 右键 (触屏长按同效) 群聊: 改名 / Pin 或 Unpin / 删除群聊。
  Future<void> _showGroupMenu(GroupChat chat, Offset position) async {
    final RenderBox overlay =
        Overlay.of(context).context.findRenderObject()! as RenderBox;
    final String? choice = await showMenu<String>(
      context: context,
      position: RelativeRect.fromRect(
        position & const Size(1, 1),
        Offset.zero & overlay.size,
      ),
      items: <PopupMenuEntry<String>>[
        PopupMenuItem<String>(value: 'rename', child: Text(tr('改名'))),
        PopupMenuItem<String>(
            value: 'pin', child: Text(chat.isPinned ? 'Unpin' : 'Pin')),
        PopupMenuItem<String>(value: 'delete', child: Text(tr('删除群聊'))),
      ],
    );
    if (choice == null || !mounted) return;
    bool changed = false;
    if (choice == 'rename') {
      changed = await renameGroupChatFlow(context, ref, chat) != null;
    } else if (choice == 'pin') {
      changed = await togglePinGroupChatFlow(context, ref, chat);
    } else if (choice == 'delete') {
      changed = await deleteGroupChatFlow(context, ref, chat);
      if (changed && mounted && _openChatId == chat.chatId) {
        setState(() => _openChatId = null);
      }
    }
    if (changed) await _refreshGroupChats();
  }

  /// 本地映射里没有的成员, 用订阅记录的 vendor 补位 (无记录 = 200 + null)。
  Future<void> _fillSubscriptionVendors() async {
    final ApiClient api = ref.read(apiClientProvider);
    for (final Agent agent in _members) {
      final String id = agent.agentId;
      if (_vendorMap.containsKey(id) || _subscriptionLookedUp.contains(id)) {
        continue;
      }
      _subscriptionLookedUp.add(id);
      try {
        final Map<String, dynamic> data = await api.getAgentSubscription(id);
        final dynamic sub = data['subscription'];
        if (sub is Map) {
          final dynamic vendor = sub['vendor'];
          if (vendor is String && vendor.isNotEmpty && mounted) {
            setState(() => _subscriptionVendor[id] = vendor);
          }
        }
      } catch (_) {
        // 取不到订阅就保持字母圆, 不报错。
      }
    }
  }

  String? _vendorFor(String id) {
    final String? mapped = _vendorMap[id] ?? _subscriptionVendor[id];
    if (mapped != null && mapped.isNotEmpty) return mapped;
    for (final Agent a in _members) {
      if (a.agentId == id && a.product.isNotEmpty) return a.product;
    }
    return mapped;
  }

  /// 存储的职责原值 (Hub 为准, 本地旧映射兜底); 没存过返回 null。
  /// 判空/预填只用这个, 不许拿显示文案 (译文) 当哨兵比较:
  /// 英文模式显示 Unknown role, 比较中文哨兵恒假会把译文存成职责。
  String? _rawRoleFor(Agent agent) {
    if (agent.role.isNotEmpty) return agent.role;
    final String? role = _roleMap[agent.agentId];
    if (role != null && role.isNotEmpty) return role;
    return null;
  }

  String _roleFor(Agent agent) {
    final String? raw = _rawRoleFor(agent);
    if (raw != null) return raw;
    if (agent.agentId == VendorStore.defaultMainSlot) {
      return VendorStore.defaultMainSlotRole;
    }
    return tr('角色未知');
  }

  AgentState _stateOf(Agent agent) =>
      deriveAgentState(agent, _tasks, _approvals);

  int _loadOf(Agent agent) => _tasks
      .where(
          (TaskItem t) => t.agentId == agent.agentId && t.status == 'working')
      .length;

  String _statusLine(Agent agent) {
    final SubscriptionReminder reminder = subscriptionReminder(
        agent.subscriptionStatus, agent.subscriptionExpiresAt);
    final String suffix =
        (reminder.level == SubscriptionReminderLevel.expiringSoon ||
            reminder.level == SubscriptionReminderLevel.expired)
        ? ' · ${reminder.text}'
        : '';
    final String quota = _quotaLine(agent);
    return '${_baseStatusLine(agent)}$suffix${quota.isEmpty ? '' : ' · $quota'}';
  }

  String _baseStatusLine(Agent agent) {
    // Realtime step 1: 在线/离线/租约到期以 Hub presence_state 为准。
    if (agent.presenceState == 'lease_expired') {
      return trf('租约已到期: {0} 待退回', <Object?>[agent.leaseAttemptId]);
    }
    // 本体成员无握手证据 = 待握手, 不算已连接, 也不能派活冒充执行;
    // 已握手但会话不在 = 本体已绑定, 只是当前未在线。
    if (agent.isNativePending) {
      return agent.nativeHubCanWake
          ? tr('待本体握手: 未验 OAuth/runner, 还不能派活')
          : tr('待本体握手: 未验 OAuth, Hub 不能主动唤醒它');
    }
    final AgentState state = _stateOf(agent);
    switch (state) {
      case AgentState.running:
        // 运行中必带当前任务 + 最后心跳 (主人 2026-12-27)。
        final String hbLabel = lastHeartbeatLabel(agent);
        final String hbSuffix = hbLabel.isEmpty ? '' : ' · $hbLabel';
        final Iterable<TaskItem> doing = _tasks.where(
          (TaskItem t) => t.agentId == agent.agentId && t.status == 'working',
        );
        if (doing.isNotEmpty) {
          final TaskItem task = doing.first;
          return trf('正在做: {0}',
                  <Object?>[task.title.isEmpty ? task.taskId : task.title]) +
              hbSuffix;
        }
        final String current = currentTaskLabel(agent);
        if (agent.heartbeatStatus.toLowerCase() == 'blocked' &&
            hasFreshHeartbeat(agent)) {
          return (current.isEmpty
                  ? tr('工作中 · 卡住待解')
                  : trf('卡住待解: {0}', <Object?>[current])) +
              hbSuffix;
        }
        if (current.isNotEmpty) {
          return trf('正在做: {0}', <Object?>[current]) + hbSuffix;
        }
        return tr('工作中') + hbSuffix;
      case AgentState.waiting:
        final Iterable<Approval> pending = _approvals.where(
          (Approval a) => a.status == 'pending' && a.target == agent.agentId,
        );
        final String hbLabel = lastHeartbeatLabel(agent);
        final String hbSuffix = hbLabel.isEmpty ? '' : ' · $hbLabel';
        return (pending.isEmpty
                ? tr('还没连上: 发连接码给它')
                : trf('等批准: {0}', <Object?>[pending.first.operation])) +
            hbSuffix;
      case AgentState.offline:
        final String hbLabel = lastHeartbeatLabel(agent);
        final String hbSuffix = hbLabel.isEmpty ? '' : ' · $hbLabel';
        if (agent.status.toLowerCase() == 'unconnected') {
          return tr('未连接');
        }
        if (agent.isDisconnected) return tr('已断开') + hbSuffix;
        if (agent.status.toLowerCase() == 'suspended') {
          return tr('已暂停') + hbSuffix;
        }
        return (agent.isNativeVerified ? tr('本体已握手 · 会话未在线') : tr('离线')) +
            hbSuffix;
      case AgentState.unknown:
        // 状态真实性: 无报告显未知, 过期显截至时间, 不显空闲。
        final DateTime? asOf =
            agent.truthAsOf ?? agent.heartbeatAt ?? agent.lastSeenAt;
        if (agent.presenceState == 'stale' ||
            agent.truthFreshness == 'stale') {
          final String hbLabel = lastHeartbeatLabel(agent);
          return tr('状态已过期') + (hbLabel.isEmpty ? '' : ' · $hbLabel');
        }
        return asOf == null ? tr('状态未知, 等最新报告') : tr('状态未知');
      case AgentState.idle:
        // 旧 working 任务 + 新鲜 idle 释放降空闲时明说, 带最后心跳。
        final bool staleWorking = _tasks.any((TaskItem t) =>
                t.agentId == agent.agentId && t.status == 'working') ||
            ((agent.heartbeatStatus.toLowerCase() == 'working' ||
                    agent.heartbeatStatus.toLowerCase() == 'blocked') &&
                !hasFreshHeartbeat(agent));
        if (staleWorking) {
          final String hbLabel = lastHeartbeatLabel(agent);
          return tr('空闲 · 旧运行状态已过期') + (hbLabel.isEmpty ? '' : ' · $hbLabel');
        }
        final String hbLabel = lastHeartbeatLabel(agent);
        final String hbSuffix = hbLabel.isEmpty ? '' : ' · $hbLabel';
        if (hasActiveLease(agent) && agent.leaseAttemptId.isNotEmpty) {
          return trf('在线 · 持有租约 {0}', <Object?>[agent.leaseAttemptId]) +
              hbSuffix;
        }
        return (agent.presenceState == 'online' ? tr('在线 · 空闲') : tr('空闲')) +
            hbSuffix;
    }
  }

  Agent? _agentById(String? id) {
    if (id == null) return null;
    // 只认真实成员: 主聊槽位或旧会话指向种子时按未连接处理。
    for (final Agent a in _members) {
      if (a.agentId == id) return a;
    }
    return null;
  }

  /// 手动模式列表顺序 = Hub 顺序 (#yta086 拖动排序存 Hub
  /// sort_order, 未排过的按创建时间在后), 不再本地重排, 否则拖完
  /// 落位会被本地规则盖回去。状态/连接时间模式在过滤后本地排
  /// (sortAgentsForMode, 同组保 Hub 手动序) 且禁拖。只看未读在
  /// 手动模式保持未读时间序; 非手动模式以模式序为准, 不叠两套。
  List<Agent> get _listAgents {
    final String q = _query.trim().toLowerCase();
    final ProjectItem? proj = _selectedProject;
    final Set<String>? allowed = proj?.memberAgentIds.toSet();
    final List<Agent> list = _members
        .where((Agent a) => a.agentId != _mainSlotId)
        .where((Agent a) =>
            allowed == null || allowed.contains(a.agentId) || _isConnected(a))
        .where((Agent a) => !_onlyUnread || _unreadOf(a.agentId) > 0)
        .where(
            (Agent a) => _statusFilter == null || _stateOf(a) == _statusFilter)
        .where((Agent a) =>
            q.isEmpty ||
            a.name.toLowerCase().contains(q) ||
            a.agentId.toLowerCase().contains(q) ||
            _roleFor(a).toLowerCase().contains(q))
        .toList();
    final List<Agent> sorted;
    if (_onlyUnread && _sortMode == AgentSortMode.manual) {
      list.sort((Agent a, Agent b) {
        final String la = _unread[a.agentId]?['latest_at']?.toString() ?? '';
        final String lb = _unread[b.agentId]?['latest_at']?.toString() ?? '';
        return lb.compareTo(la);
      });
      sorted = list;
    } else {
      sorted = sortAgentsForMode(list, _sortMode, _stateOf);
    }
    // 成员置顶: 置顶段在前, 段内保原排序 (稳定分区)。
    return <Agent>[
      ...sorted.where((Agent a) => _pinnedIds.contains(a.agentId)),
      ...sorted.where((Agent a) => !_pinnedIds.contains(a.agentId)),
    ];
  }

  /// 拖动手柄落位: 先本地乐观换位, 再把完整成员顺序存 Hub; 存失败
  /// 回滚到拖前顺序并显式报错, 不静默假装已保存。
  Future<void> _onReorderMembers(
      List<Agent> visible, int oldIndex, int newIndex) async {
    // 非手动模式禁拖: UI 不给手柄, 回调再挡一层防误写 Hub。
    if (_sortMode != AgentSortMode.manual) return;
    final List<String> visibleIds =
        visible.map((Agent a) => a.agentId).toList();
    final List<String> newVisible =
        reorderVisibleIds(visibleIds, oldIndex, newIndex);
    if (newVisible.join('^@') == visibleIds.join('^@')) return;
    final List<String> full = mergeReorderedIds(
      _members.map((Agent a) => a.agentId).toList(),
      visibleIds,
      newVisible,
    );
    final List<Agent> previous = _agents;
    final Map<String, Agent> byId = <String, Agent>{
      for (final Agent a in _agents) a.agentId: a,
    };
    setState(() {
      _agents = <Agent>[
        for (final Agent a in previous)
          if (!full.contains(a.agentId)) a,
        for (final String id in full)
          if (byId[id] != null) byId[id]!,
      ];
    });
    try {
      await ref.read(apiClientProvider).reorderAgents(full);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _agents = previous;
        _error = e is ApiException
            ? trf('排序保存失败: {0}', <Object?>[e.message])
            : tr('排序保存失败, 已恢复原顺序, 请重试');
      });
    }
  }

  String get _summaryText {
    final Map<AgentState, int> counts = <AgentState, int>{
      for (final AgentState s in AgentState.values) s: 0,
    };
    for (final Agent a in _members) {
      counts[_stateOf(a)] = counts[_stateOf(a)]! + 1;
    }
    return trf('{0} 运行中 · {1} 空闲 · ',
            <Object?>[counts[AgentState.running], counts[AgentState.idle]]) +
        trf('{0} 等批准 · {1} 离线',
            <Object?>[counts[AgentState.waiting], counts[AgentState.offline]]) +
        trf(' · {0} 未知', <Object?>[counts[AgentState.unknown]]) +
        (_unreadTotal > 0 ? trf(' · {0} 未读', <Object?>[_unreadTotal]) : '');
  }

  Future<void> _setMainSlot(String agentId) async {
    await ref.read(vendorStoreProvider).setMainSlot(agentId);
    if (!mounted) return;
    setState(() => _mainSlotId = agentId);
  }

  /// 切换排序模式: 先内存生效, 再串行写本地持久化 (不写 Hub,
  /// 手动序 sort_order 不受模式切换影响)。
  void _setSortMode(AgentSortMode mode) {
    if (mode == _sortMode) return;
    setState(() => _sortMode = mode);
    final VendorStore store = ref.read(vendorStoreProvider);
    _sortModeWrite = _sortModeWrite.then((_) => store.writeAgentSortMode(mode));
    unawaited(_sortModeWrite);
  }

  void _snack(String text) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
  }

  Future<bool> _confirm(String title, String body, String okLabel) async {
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(title),
        content: Text(body),
        actions: <Widget>[
          TextButton(
              onPressed: () => Navigator.of(ctx).pop(false),
              child: Text(tr('取消'))),
          FilledButton(
              onPressed: () => Navigator.of(ctx).pop(true),
              child: Text(okLabel)),
        ],
      ),
    );
    return ok == true && mounted;
  }
}
