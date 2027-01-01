part of 'main.dart';

// ignore_for_file: invalid_use_of_protected_member

extension _MainShellExt1 on _MainShellState {
  void _onUpdateChanged() {
    if (mounted) setState(() {});
  }

  /// 内置 Hub 崩溃自动重启: 提示用户; 重启后端口可能变了, 立即重连 SSE。
  void _onEmbeddedHubChanged() {
    final String? notice = embeddedHub.takeNotice();
    if (notice != null) showGlobalError(notice);
    if (embeddedHub.mode != HubMode.embedded) return;
    // F1: 切换/档案不一致期间凭据为 null, SSE 读不到密钥会
    // 断开并退出重连循环; 清掉记下的 URL, 新 Hub 就绪后即使
    // 端口相同也重连, 不把断开的流留在旧账号上。
    final String? url = embeddedHub.credentials?.hubUrl;
    if (url == null) {
      _embeddedHubUrl = null;
      return;
    }
    if (embeddedHub.phase != EmbeddedHubPhase.ready) return;
    if (url != _embeddedHubUrl ||
        _status == EventStreamStatus.disconnected) {
      _embeddedHubUrl = url;
      _connectStream();
      _refreshApprovals();
      _refreshBadges();
    }
  }

  void _onNotificationNav() {
    final int? target = notificationNavTarget.value;
    if (target == null || !mounted) return;
    _selectNav(target);
    notificationNavTarget.value = null;
  }

  /// 本地变更成功后壳层统一刷新 (#340 B1-R2): ApiClient 共享层
  /// 发 badgeRefreshSignal, 同页不切页角标也对齐; 防抖合并
  /// 连续变更 (批量/连点), 与 SSE 路径共用同一防抖计时器。
  void _onBadgeRefreshRequested() {
    if (!mounted) return;
    _badgeDebounce?.cancel();
    _badgeDebounce = Timer(const Duration(milliseconds: 300), () {
      if (!mounted) return;
      _refreshBadges();
      _refreshApprovals();
    });
  }

  List<String> get _navOrderIds {
    final List<String> saved = prefString(appPrefs.value, 'navOrder')
        .split(',')
        .where((String s) => s.isNotEmpty)
        .toList();
    final List<String> all = _MainShellState._entries.map((_NavEntry e) => e.id).toList();
    final List<String> ordered = <String>[
      ...saved.where(all.contains),
      ...all.where((String id) => !saved.contains(id)),
    ];
    // 首页是新入口: 旧偏好里没有它时默认置首, 用户拖过
    // 顺序 (saved 含 home) 后尊重用户顺序。
    if (!saved.contains('home') && ordered.remove('home')) {
      ordered.insert(0, 'home');
    }
    return ordered;
  }

  Set<String> get _navHiddenIds => prefString(appPrefs.value, 'navHidden')
      .split(',')
      .where((String s) => s.isNotEmpty)
      .toSet();

  /// 可见导航 (自定义顺序 - 隐藏); 全藏时回退全显, 不留空栏。
  List<_NavEntry> get _visibleEntries {
    final Set<String> hidden = _navHiddenIds;
    final Map<String, _NavEntry> byId = <String, _NavEntry>{
      for (final _NavEntry e in _MainShellState._entries) e.id: e,
    };
    final List<_NavEntry> visible = <_NavEntry>[
      for (final String id in _navOrderIds)
        if (!hidden.contains(id) && byId[id] != null) byId[id]!,
    ];
    return visible.isEmpty ? _MainShellState._entries : visible;
  }

  Future<void> _saveNavPrefs(
      {List<String>? order, Set<String>? hidden}) async {
    try {
      if (order != null) await updatePref('navOrder', order.join(','));
      if (hidden != null) {
        await updatePref('navHidden', hidden.join(','));
      }
    } catch (_) {
      showGlobalError(tr('保存导航设置失败'));
    }
    if (mounted) setState(() {});
  }

  Future<void> _moveNav(String id, int delta) async {
    final List<String> order = _navOrderIds;
    final int i = order.indexOf(id);
    final int j = i + delta;
    if (i < 0 || j < 0 || j >= order.length) return;
    order.insert(j, order.removeAt(i));
    await _saveNavPrefs(order: order);
  }

  Future<void> _toggleNavHidden(_NavEntry entry) async {
    final Set<String> hidden = _navHiddenIds;
    if (hidden.contains(entry.id)) {
      hidden.remove(entry.id);
    } else {
      if (_visibleEntries.length <= 1) {
        showGlobalError(tr('至少保留一个导航入口'));
        return;
      }
      hidden.add(entry.id);
      if (_selectedIndex == entry.pageIndex) {
        final _NavEntry next = _visibleEntries
            .firstWhere((_NavEntry e) => e.id != entry.id);
        _selectNav(next.pageIndex);
      }
    }
    await _saveNavPrefs(hidden: hidden);
  }

  /// 导航右键菜单: 上移/下移/隐藏/自定义显隐/恢复默认。
  Future<void> _showNavMenu(_NavEntry entry, Offset position) async {
    final RenderBox overlay =
        Overlay.of(context).context.findRenderObject()! as RenderBox;
    final String? choice = await showMenu<String>(
      context: context,
      position: RelativeRect.fromRect(
        position & const Size(1, 1),
        Offset.zero & overlay.size,
      ),
      items: <PopupMenuEntry<String>>[
        PopupMenuItem<String>(value: 'up', child: Text(tr('上移'))),
        PopupMenuItem<String>(value: 'down', child: Text(tr('下移'))),
        PopupMenuItem<String>(
            value: 'hide', child: Text(tr('隐藏此入口'))),
        PopupMenuItem<String>(
            value: 'custom', child: Text(tr('自定义导航…'))),
        PopupMenuItem<String>(
            value: 'reset', child: Text(tr('恢复默认导航'))),
      ],
    );
    if (!mounted || choice == null) return;
    if (choice == 'up') await _moveNav(entry.id, -1);
    if (choice == 'down') await _moveNav(entry.id, 1);
    if (choice == 'hide') await _toggleNavHidden(entry);
    if (choice == 'custom') await _customizeNav();
    if (choice == 'reset') {
      await _saveNavPrefs(order: <String>[], hidden: <String>{});
    }
  }

  Future<void> _customizeNav() async {
    Set<String> hidden = _navHiddenIds;
    final Set<String>? result = await showDialog<Set<String>>(
      context: context,
      builder: (BuildContext ctx) => StatefulBuilder(
        builder: (BuildContext ctx, StateSetter setLocal) => AlertDialog(
          title: Text(tr('自定义导航')),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              for (final String id in _navOrderIds)
                CheckboxListTile(
                  dense: true,
                  title: Text(_MainShellState._entries
                      .firstWhere((_NavEntry e) => e.id == id)
                      .label),
                  value: !hidden.contains(id),
                  onChanged: (bool? v) => setLocal(() {
                    if (v == true) {
                      hidden.remove(id);
                    } else if (hidden.length < _MainShellState._entries.length - 1) {
                      hidden.add(id);
                    }
                  }),
                ),
              Text(tr('拖动左侧入口可排序, 右键入口也可上移/下移/隐藏。'),
                  style: Theme.of(ctx).textTheme.labelMedium),
            ],
          ),
          actions: <Widget>[
            TextButton(
                onPressed: () => Navigator.of(ctx).pop(),
                child: Text(tr('取消'))),
            FilledButton(
                onPressed: () => Navigator.of(ctx).pop(hidden),
                child: Text(tr('保存'))),
          ],
        ),
      ),
    );
    if (result == null || !mounted) return;
    await _saveNavPrefs(hidden: result);
    if (!_visibleEntries
        .any((_NavEntry e) => e.pageIndex == _selectedIndex)) {
      _selectNav(_visibleEntries.first.pageIndex);
    }
  }

  void _goWorkbench() {
    if (_navHiddenIds.contains('agents')) {
      unawaited(_saveNavPrefs(
          hidden: _navHiddenIds..remove('agents')));
    }
    _selectNav(0);
  }

  void _reconnectSse() {
    _connectStream();
    _refreshBadges();
    _refreshApprovals();
    showGlobalError(tr('正在重连实时连接…'));
  }

  Future<void> _renameOrg() async {
    final TextEditingController ctrl = TextEditingController(
        text: prefString(appPrefs.value, 'displayName'));
    final String? next = await showDialog<String>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(tr('组织名')),
        content: TextField(
          key: const Key('org-rename-field'),
          controller: ctrl,
          autofocus: true,
          decoration: InputDecoration(hintText: tr('给你的 agent 组织起个名字')),
          onSubmitted: (String v) => Navigator.of(ctx).pop(v.trim()),
        ),
        actions: <Widget>[
          TextButton(
              onPressed: () => Navigator.of(ctx).pop(),
              child: Text(tr('取消'))),
          FilledButton(
              onPressed: () => Navigator.of(ctx).pop(ctrl.text.trim()),
              child: Text(tr('保存'))),
        ],
      ),
    );
    ctrl.dispose();
    if (next == null || !mounted) return;
    try {
      await updatePref('displayName', next);
      if (mounted) setState(() {});
    } catch (_) {
      showGlobalError(tr('保存组织名失败'));
    }
  }

  void _selectVisibleNav(int visibleIndex) {
    final List<_NavEntry> visible = _visibleEntries;
    if (visibleIndex < 0 || visibleIndex >= visible.length) return;
    _selectNav(visible[visibleIndex].pageIndex);
  }

  void _cycleNav(int delta) {
    final List<_NavEntry> visible = _visibleEntries;
    int i = visible
        .indexWhere((_NavEntry e) => e.pageIndex == _selectedIndex);
    if (i < 0) i = 0;
    _selectNav(
        visible[(i + delta) % visible.length].pageIndex);
  }

  /// 导航切换刷新角标: 本地 markRead/markUnread/归档/删除不发
  /// SSE 事件, 切页时对齐计数作兜底, 不挂旧数。
  void _selectNav(int index) {
    // 目标被自定义隐藏时先恢复显示 (通知/顶栏入口跳页不落空)。
    final String? targetId = _MainShellState._entries
        .where((_NavEntry e) => e.pageIndex == index)
        .map((_NavEntry e) => e.id)
        .firstOrNull;
    if (targetId != null && _navHiddenIds.contains(targetId)) {
      unawaited(
          _saveNavPrefs(hidden: _navHiddenIds..remove(targetId)));
    }
    // 切回保活页代际+1 静默重拉 (B-FRESH); 角标兜底 15s 节流。
    setState(() {
      if (index != _selectedIndex) _visitGenerations[index]++;
      _selectedIndex = index;
    });
    if (_navBadgeThrottle.tryAcquire(DateTime.now())) {
      _refreshBadges();
      _refreshApprovals();
    }
  }

  void _connectStream() {
    unawaited(_eventSub?.cancel());
    unawaited(_statusSub?.cancel());
    unawaited(_stream?.dispose());
    final EventStream stream = EventStream(authStore: ref.read(authStoreProvider));
    _stream = stream;
    _eventSub = stream.events.listen(_onEvent);
    _statusSub = stream.status.listen((EventStreamStatus s) {
      if (mounted) setState(() => _status = s);
    });
    stream.connect();
  }

  void _onEvent(HubEvent event) {
    ref.read(apiClientProvider).invalidateGetCache();
    // 侧栏角标实时刷新: 触发集与 agents 页未读刷新同源
    // (badgeRefreshOnEvent, 含 approval./fleet.)。
    if (badgeRefreshOnEvent(event.type)) {
      _badgeDebounce?.cancel();
      _badgeDebounce = Timer(const Duration(milliseconds: 300), _refreshBadges);
    }
    if (event.type.startsWith('approval.') || event.type == 'resync') {
      _approvalDebounce?.cancel();
      _approvalDebounce = Timer(const Duration(milliseconds: 300), () {
        _refreshApprovals(notify: event.type == 'approval.requested');
      });
    }
    if (event.type == 'task.status.changed' &&
        event.data['status'] == 'completed' &&
        appPrefs.value['notifyTaskCompleted'] == true) {
      final dynamic title = event.data['title'];
      unawaited(_notify(tr('任务完成'), title is String && title.isNotEmpty
          ? title
          : '${event.data['task_id'] ?? ''}', 'tasks'));
    }
  }

  /// 角标 = GET /approvals 里 pending 条数; 新出现的 pending 在后台时弹系统通知。
  Future<void> _refreshApprovals({bool notify = false}) async {
    _navBadgeThrottle.stamp(DateTime.now());
    final int generation = _approvalGate.begin();
    try {
      final api = ref.read(apiClientProvider);
      // 高延迟优化: 平时只拉 counts 小请求; 首次基线/新
      // pending 通知才拉 list, 且与 counts 并发不再串行等。
      final bool fetchList = shouldFetchPendingList(
          hasBaseline: _seenPending != null, notify: notify);
      final Future<int?> countFuture = () async {
        try {
          return await api.pendingApprovalCount();
        } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
          return null;
        }
      }();
      final Future<List<Approval>?> listFuture = () async {
        if (!fetchList) return null;
        try {
          return await api.listApprovals(status: 'pending', limit: 100);
        } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
          return null;
        }
      }();
      final int? counted = await countFuture;
      final List<Approval>? list = await listFuture;
      if (!_approvalGate.accept(generation)) return;
      final List<Approval> pending = (list ?? const <Approval>[])
          .where((Approval a) => a.status == 'pending')
          .toList();
      final int? totalPending = counted ?? (list == null ? null : pending.length);
      if (totalPending == null) return; // 都失败: 保留旧值
      final Set<String>? seen = _seenPending;
      if (list != null) {
        _seenPending = pending.map((Approval a) => a.approvalId).toSet();
      }
      if (mounted) setState(() => _pendingCount = totalPending);
      if (!notify || seen == null || appPrefs.value['notifyNewApprovals'] != true) {
        return;
      }
      for (final Approval a in pending.where((Approval a) => !seen.contains(a.approvalId))) {
        await _notify(tr('新的待批准项'), '${a.operation} · ${a.target}', 'approvals');
      }
    } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
      // 角标拉取失败: 保留旧值, 不弹错。
    }
  }

  /// 侧栏角标计数: 工作台 = 未读总数 (/inbox/unread total),
  /// 任务 = 未归档 submitted+working, 权限 = pending 审批
  /// (见 _refreshApprovals)。拉取失败保留旧值, 不弹错。
  Future<void> _refreshBadges() async {
    _navBadgeThrottle.stamp(DateTime.now());
    final int generation = _badgeGate.begin();
    final ApiClient api = ref.read(apiClientProvider);
    // 高延迟优化: 未读与任务计数并发, 任务只拉 counts 不拉
    // 全量 list; 任一失败保留该项旧值, 不拖另一项。
    final Future<void> unreadFuture = () async {
      try {
        final Map<String, dynamic> unread = await api.getUnread();
        if (mounted && _badgeGate.accept(generation)) {
          setState(() => _unreadCount = unreadTotalCount(unread));
        }
      } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);}
    }();
    final Future<void> taskFuture = () async {
      try {
        final int count = await api.activeTaskCount();
        if (mounted && _badgeGate.accept(generation)) {
          setState(() => _taskCount = count);
        }
      } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);}
    }();
    await Future.wait(<Future<void>>[unreadFuture, taskFuture]);
  }

}
