part of 'main.dart';

/// 主壳: 统一顶栏 (AppTopBar: 品牌 + 当前页 + SSE + 窗口按钮同线)
/// + 左侧窄图标栏 + 内容区 + 光斑背景。
class MainShell extends ConsumerStatefulWidget {
  const MainShell({super.key, this.onCredentialsCleared});

  final VoidCallback? onCredentialsCleared;

  @override
  ConsumerState<MainShell> createState() => _MainShellState();
}

class _MainShellState extends ConsumerState<MainShell> {
  static const int _approvalsNavIndex = 2;
  static List<_NavEntry> get _entries => <_NavEntry>[
    _NavEntry(
        id: 'agents',
        pageIndex: 0,
        label: tr('工作台'),
        icon: Icons.forum_outlined),
    _NavEntry(
        id: 'tasks',
        pageIndex: 1,
        label: tr('任务'),
        icon: Icons.checklist_outlined),
    _NavEntry(
        id: 'approvals',
        pageIndex: 2,
        label: tr('权限'),
        icon: Icons.front_hand_outlined),
    // 账本入口与账本页代码已删 (预算/流水/审计/推送健康/成本汇总
    // 不再可见, 后端预算/成本表亦已按主人批准删除, 见 #464)。
    _NavEntry(
        id: 'assets',
        pageIndex: 3,
        label: tr('存储'),
        icon: Icons.folder_copy_outlined),
    // 合并版导航 (2026-12-18 用户定): 主页只剩 5 个入口。队员
    // 名单管理并入工作台, 连接器改名工具 (工具不会回复, 只能被
    // 队员调用), 不设模型入口 (Hubay 不支持任何模型, 模型是
    // 队员属性), 搜索走顶栏, 记忆在资源页签里。
    _NavEntry(
        id: 'connectors',
        pageIndex: 4,
        label: tr('连接器'),
        icon: Icons.electrical_services_outlined),
    // 首页工作台 (#516/#518, 预览 muse PASS 后写真界面):
    // pageIndex 追加 5 不动既有页索引, 导航默认序置首。
    _NavEntry(
        id: 'home',
        pageIndex: 5,
        label: tr('首页'),
        icon: Icons.home_outlined),
  ];

  late int _selectedIndex;
  int _tasksInitialTab = 0;
  int _assetsInitialTab = 0;

  // 主壳级 SSE: 供标题栏胶囊、Hub 状态行、配对状态、待批准角标、系统通知共用。
  EventStream? _stream;
  StreamSubscription<HubEvent>? _eventSub;
  StreamSubscription<EventStreamStatus>? _statusSub;
  EventStreamStatus _status = EventStreamStatus.connecting;
  Timer? _approvalDebounce;
  Timer? _badgeDebounce;
  int _pendingCount = 0;
  int _unreadCount = 0;
  int _taskCount = 0;
  final BadgeRefreshGate _badgeGate = BadgeRefreshGate();
  final BadgeRefreshGate _approvalGate = BadgeRefreshGate();
  final BadgeRefreshThrottle _navBadgeThrottle = BadgeRefreshThrottle();

  /// 每顶层页的 visit 代际: 切回已保活页时 +1, 无 SSE 页靠
  /// 代际变化静默重拉 (B-FRESH), 不转圈不丢 State。
  final List<int> _visitGenerations = List<int>.filled(6, 0);
  Set<String>? _seenPending;

  final UpdateService _updates = UpdateService();
  Timer? _updateTimer;
  String? _dismissedBannerKey;
  String? _embeddedHubUrl;

  @override
  void initState() {
    super.initState();
    _embeddedHubUrl = embeddedHub.credentials?.hubUrl;
    embeddedHub.addListener(_onEmbeddedHubChanged);
    final String start = appPrefs.value['startPage'] as String? ?? 'agents';
    switch (start) {
      case 'home':
        _selectedIndex = 5;
      case 'tasks':
        _selectedIndex = 1;
        _tasksInitialTab = 0;
      case 'approvals':
        _selectedIndex = _approvalsNavIndex;
      case 'skillpedia':
        // Skillpedia 已降顶栏按钮, 旧偏好落回工作台。
        _selectedIndex = 0;
      case 'ledger':
      case 'budget':
      case 'budgets':
      case 'audit':
      case 'push-health':
        // 账本入口已删, 旧启动页偏好落回工作台。
        _selectedIndex = 0;
      case 'workflows':
        _selectedIndex = 1;
        _tasksInitialTab = 1;
      case 'files':
        _selectedIndex = 3;
        // 存储三分区 0=密钥/1=文件/2=记忆 (#398 B-1)。
        _assetsInitialTab = 1;
      case 'connectors':
      case 'tools':
        _selectedIndex = 4;
      case 'secrets':
        // 密钥管理集成在存储里 (2026-12-22 主人定)。
        _selectedIndex = 3;
        _assetsInitialTab = 0;
      case 'search':
        // 搜索入口已砍, 全局搜索在顶栏; 旧偏好落回工作台。
        _selectedIndex = 0;
      case 'memory':
        // 记忆在存储页签里。
        _selectedIndex = 3;
        _assetsInitialTab = 2;
      default:
        _selectedIndex = 0;
    }
    notificationNavTarget.addListener(_onNotificationNav);
    badgeRefreshSignal.addListener(_onBadgeRefreshRequested);
    _connectStream();
    _refreshApprovals();
    _refreshBadges();
    _updates.addListener(_onUpdateChanged);
    unawaited(_updates.check(autoDownload: appPrefs.value['autoUpdate'] == true));
    // 长开不重启也要查 (#jfkinx): 旧逻辑只在启动查一次, manifest
    // 发布后开着的应用永远不知道。每 30 分钟复查, 开关以当时设置为准。
    _updateTimer = Timer.periodic(kUpdateCheckInterval, (_) {
      unawaited(
          _updates.check(autoDownload: appPrefs.value['autoUpdate'] == true));
    });
    unawaited(() async {
      final String? lastError = await PrefsStore.takeLastUpdateError();
      if (lastError != null && lastError.isNotEmpty && mounted) {
        showGlobalError(lastError);
      }
    }());
  }

  @override
  void dispose() {
    notificationNavTarget.removeListener(_onNotificationNav);
    badgeRefreshSignal.removeListener(_onBadgeRefreshRequested);
    embeddedHub.removeListener(_onEmbeddedHubChanged);
    _updates.removeListener(_onUpdateChanged);
    _updateTimer?.cancel();
    _approvalDebounce?.cancel();
    _badgeDebounce?.cancel();
    unawaited(_eventSub?.cancel());
    unawaited(_statusSub?.cancel());
    unawaited(_stream?.dispose());
    super.dispose();
  }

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
    final List<String> all = _entries.map((_NavEntry e) => e.id).toList();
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
      for (final _NavEntry e in _entries) e.id: e,
    };
    final List<_NavEntry> visible = <_NavEntry>[
      for (final String id in _navOrderIds)
        if (!hidden.contains(id) && byId[id] != null) byId[id]!,
    ];
    return visible.isEmpty ? _entries : visible;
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
                  title: Text(_entries
                      .firstWhere((_NavEntry e) => e.id == id)
                      .label),
                  value: !hidden.contains(id),
                  onChanged: (bool? v) => setLocal(() {
                    if (v == true) {
                      hidden.remove(id);
                    } else if (hidden.length < _entries.length - 1) {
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
    final String? targetId = _entries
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

  int _badgeCountFor(int index) => switch (index) {
        0 => _unreadCount,
        1 => _taskCount,
        _approvalsNavIndex => _pendingCount,
        _ => 0,
      };

  /// 只在应用最小化或挂后台时弹 (§4.13); "仅在空闲时通知" 按"窗口未聚焦"判定。
  Future<void> _notify(String title, String body, String payload) async {
    if (appPrefs.value['desktopNotifications'] != true) return;
    final bool minimized = await windowManager.isMinimized();
    final bool focused = await windowManager.isFocused();
    if (!minimized && focused) return;
    if (appPrefs.value['notifyOnlyWhenIdle'] == true && focused) return;
    try {
      await notifications.show(
        id: Random().nextInt(1 << 30),
        title: title,
        body: body,
        notificationDetails: const NotificationDetails(),
        payload: payload,
      );
    } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
      // 通知通道不可用: 静默, 角标仍在。
    }
  }

  Future<void> _openSettings() async {
    await showDialog<void>(
      context: context,
      builder: (_) => SettingsPanel(
        streamStatus: _status,
        streamError: _stream?.lastError,
        updates: _updates,
        hubMode: embeddedHub.mode,
        // 远程: 重新配对; 内嵌: 改连远程 Hub。保存成功后由启动门按新方式重进。
        onRepair: () async {
          Navigator.of(context, rootNavigator: true).pop();
          await Navigator.of(context).push(MaterialPageRoute<void>(
            builder: (BuildContext ctx) => SettingsPage(
              onCredentialsSaved: () {
                Navigator.of(ctx).pop();
                widget.onCredentialsCleared?.call();
              },
            ),
          ));
        },
        onUseEmbedded: kEmbeddedHubDisabled
            ? null
            : () async {
                if (!await confirmUseEmbeddedHub(context)) return;
                if (!context.mounted) return;
                Navigator.of(context, rootNavigator: true).pop();
                await ref
                    .read(authStoreProvider)
                    .setHubMode(HubMode.embedded);
                widget.onCredentialsCleared?.call();
              },
        onRestartEmbedded: () {
          Navigator.of(context, rootNavigator: true).pop();
          unawaited(embeddedHub.restart());
        },
      ),
    );
  }

  Widget? _updateBanner() {
    final UpdateInfo? info = _updates.available;
    final bool failed = _updates.state == UpdateState.failed;
    if (info == null && !failed) return null;
    // 按版本/错误关横条: 关掉这一版不挡下一版, 新错误也会再出现。
    final String bannerKey =
        info?.version ?? 'failed:${_updates.error ?? ''}';
    if (_dismissedBannerKey == bannerKey) return null;
    final String size = info?.sizeMb == null ? tr('未知') : '${info!.sizeMb}';
    final String text;
    if (info == null) {
      text = trf('检查更新失败: {0}', <Object?>[_updates.error ?? tr('未知原因')]);
    } else if (_updates.state == UpdateState.ready) {
      text = trf('新版本 v{0} 已下载, 重启应用时自动安装; 也可以现在立即更新。', <Object?>[info.version]);
    } else if (failed) {
      text = trf('更新到 v{0} 失败: {1} (当前版本未受影响)', <Object?>[info.version, _updates.error ?? tr('未知原因')]);
    } else if (_updates.error != null) {
      text = trf('有新版本 v{0} 可用。{1}', <Object?>[info.version, _updates.error]);
    } else {
      text = trf('有新版本 v{0} 可用, 应用内直接更新, 不用再重新下载安装包。', <Object?>[info.version]) +
          trf('更新包约 {0} MB, 装好后重启生效。', <Object?>[size]);
    }
    return GlassPanel(
      child: Row(
        children: <Widget>[
          Icon(
            failed && info == null
                ? Icons.error_outline
                : Icons.system_update_alt,
            color: AppColors.accent,
          ),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Text(text, maxLines: 3, overflow: TextOverflow.ellipsis),
          ),
          if (info == null)
            FilledButton(
              onPressed: () => unawaited(_updates.check(
                  autoDownload: appPrefs.value['autoUpdate'] == true)),
              child: Text(tr('重试')),
            )
          else
            FilledButton(
              onPressed: () => showUpdateDialog(context, _updates),
              child: Text(failed ? tr('重试更新') : tr('立即更新')),
            ),
          TextButton(
            onPressed: () =>
                setState(() => _dismissedBannerKey = bannerKey),
            child: Text(tr('关闭')),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    // 高延迟优化: 懒保活, 切回已访问页不重拉不转圈, 未访问
    // 页不 build 不发请求 (见 LazyKeepAliveStack)。
    final Widget page = LazyKeepAliveStack(
      index: _selectedIndex,
      builders: <Widget Function()>[
        () => AgentsPage(topBanner: _updateBanner()),
        () => TasksHubPage(
            initialTab: _tasksInitialTab,
            visitGeneration: _visitGenerations[1]),
        () => const ApprovalsPage(),
        () => AssetsHubPage(
            initialTab: _assetsInitialTab,
            visitGeneration: _visitGenerations[3]),
() => AdminHubPage(visitGeneration: _visitGenerations[4]),
        () => HomeWorkbenchPage(
            visitGeneration: _visitGenerations[5]),
      ],
    );
    // 快捷键切页: Ctrl+1..5 按可见导航序, Ctrl+Tab/Shift+Tab
    // 循环, F11 全屏。文本框里 Ctrl+数字不冲突打字。
    return CallbackShortcuts(
      bindings: <ShortcutActivator, VoidCallback>{
        const SingleActivator(LogicalKeyboardKey.digit1, control: true):
            () => _selectVisibleNav(0),
        const SingleActivator(LogicalKeyboardKey.digit2, control: true):
            () => _selectVisibleNav(1),
        const SingleActivator(LogicalKeyboardKey.digit3, control: true):
            () => _selectVisibleNav(2),
        const SingleActivator(LogicalKeyboardKey.digit4, control: true):
            () => _selectVisibleNav(3),
        const SingleActivator(LogicalKeyboardKey.digit5, control: true):
            () => _selectVisibleNav(4),
        const SingleActivator(LogicalKeyboardKey.digit6, control: true):
            () => _selectVisibleNav(5),
        const SingleActivator(LogicalKeyboardKey.tab, control: true):
            () => _cycleNav(1),
        const SingleActivator(LogicalKeyboardKey.tab,
            control: true, shift: true): () => _cycleNav(-1),
        const SingleActivator(LogicalKeyboardKey.f11): () async {
          try {
            final bool next = !await windowManager.isFullScreen();
            // Tell the native clamp before toggling so fullscreen is
            // never clamped to the work area (#zw471a).
            try {
              await _windowFrameChannel.invokeMethod<void>(
                  'setFullScreen', next);
            } catch (_) {}
            await windowManager.setFullScreen(next);
          } catch (_) {}
        },
      },
      child: Focus(
        autofocus: true,
        child: Scaffold(
      backgroundColor: Colors.transparent,
      body: Stack(
        children: <Widget>[
          Column(
            children: <Widget>[
              // SSE 胶囊与 Hub 状态灯同一套三色判定 (绿/黄/红)。
              ListenableBuilder(
                listenable: Listenable.merge(
                    <Listenable>[embeddedHub, tunnel, appPrefs]),
                builder: (BuildContext context, Widget? child) {
                  final (String label, Color color, String _) =
                      hubStatusView(
                    sse: _status,
                    hubMode: embeddedHub.mode,
                    hubPhase: embeddedHub.phase,
                    tunnelOn: appPrefs.value['remoteTunnel'] == true,
                    tunnelPhase: tunnel.phase,
                  );
                  return AppTopBar(
                    pageTitle: _entries
                        .firstWhere((_NavEntry e) =>
                            e.pageIndex == _selectedIndex)
                        .label,
                    orgName:
                        prefString(appPrefs.value, 'displayName'),
                    sseLabel: label,
                    sseColor: color,
                    onLogoTap: _goWorkbench,
                    onSseTap: _reconnectSse,
                    onOrgTap: _renameOrg,
                    showWindowToggles: true,
                    // 全局搜索入口放顶栏: 左侧栏在最小窗口高 (630) 下
                    // 塞不下第 8 个目的地 (实测溢出约 62px), 顶栏按钮
                    // 任何页面都能点, 才是全局入口。
                    actions: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: <Widget>[
                        // 日间/夜间切换 (主人 2026-12-13 定): 点一下翻转,
                        // 选择记进 prefs['theme'], 设置面板同步。
                        IconButton(
                          key: const Key('theme-toggle-button'),
                          tooltip: Theme.of(context).brightness ==
                                  Brightness.dark
                              ? tr('切换到日间模式')
                              : tr('切换到夜间模式'),
                          iconSize: 20,
                          padding: EdgeInsets.zero,
                          constraints: const BoxConstraints.tightFor(
                              width: 36, height: 32),
                          onPressed: () {
                            final bool dark = Theme.of(context).brightness ==
                                Brightness.dark;
                            updatePref('theme', dark ? 'light' : 'dark')
                                .catchError((Object _) =>
                                    showGlobalError(tr('保存设置失败')));
                          },
                          icon: Icon(
                            Theme.of(context).brightness == Brightness.dark
                                ? Icons.light_mode_outlined
                                : Icons.dark_mode_outlined,
                          ),
                        ),
                        IconButton(
                          key: const Key('skillpedia-button'),
                          tooltip: 'Skillpedia',
                          iconSize: 20,
                          padding: EdgeInsets.zero,
                          constraints: const BoxConstraints.tightFor(
                              width: 36, height: 32),
                          onPressed: () => Navigator.of(context).push(
                            MaterialPageRoute<void>(
                              builder: (_) => const Scaffold(
                                body: SafeArea(child: SkillpediaPage()),
                              ),
                            ),
                          ),
                          icon: const Icon(Icons.auto_stories_outlined),
                        ),
                        IconButton(
                          key: const Key('memory-button'),
                          tooltip: tr('共享记忆库'),
                          iconSize: 20,
                          padding: EdgeInsets.zero,
                          constraints: const BoxConstraints.tightFor(
                              width: 36, height: 32),
                          color: _selectedIndex == 3 &&
                                  _assetsInitialTab == 2
                              ? AppColors.accent
                              : null,
                          onPressed: () {
                            _assetsInitialTab = 2;
                            _selectNav(3);
                          },
                          icon: const Icon(Icons.menu_book_outlined),
                        ),
                        IconButton(
                          key: const Key('global-search-button'),
                          tooltip: tr('全局搜索'),
                          iconSize: 20,
                          padding: EdgeInsets.zero,
                          constraints: const BoxConstraints.tightFor(
                              width: 36, height: 32),
                          onPressed: () => Navigator.of(context).push(
                            MaterialPageRoute<void>(
                              builder: (_) => const SearchPage(),
                            ),
                          ),
                          icon: const Icon(Icons.search),
                        ),
                      ],
                    ),
                  );
                },
              ),
              Expanded(
                child: Row(
                  children: <Widget>[
                    // 自定义导航栏: 拖动排序 + 右键上移/下移/隐藏/
                    // 自定义显隐, 顺序与隐藏存 prefs; Ctrl+1..5 切页。
                    // 导航实底 (液态玻璃八点 #3): 左侧导航栏用
                    // surface 实色, 不铺液金/玻璃。
                    Container(
                      key: const Key('main-nav-rail'),
                      width: 92,
                      color: Theme.of(context).colorScheme.surface,
                      child: Column(
                        children: <Widget>[
                          ReorderableListView.builder(
                            shrinkWrap: true,
                            physics: const NeverScrollableScrollPhysics(),
                            buildDefaultDragHandles: false,
                            itemCount: _visibleEntries.length,
                            onReorder: (int oldIndex, int newIndex) {
                              final List<_NavEntry> visible =
                                  _visibleEntries;
                              int target = newIndex;
                              if (target > oldIndex) target -= 1;
                              if (target == oldIndex) return;
                              final List<String> visibleIds = visible
                                  .map((_NavEntry e) => e.id)
                                  .toList();
                              final String moved =
                                  visibleIds.removeAt(oldIndex);
                              visibleIds.insert(
                                  target.clamp(0, visibleIds.length),
                                  moved);
                              // 并回完整顺序: 隐藏项位置不动。
                              final Set<String> vis =
                                  visibleIds.toSet();
                              int next = 0;
                              final List<String> full = <String>[
                                for (final String id in _navOrderIds)
                                  if (vis.contains(id))
                                    visibleIds[next++]
                                  else
                                    id,
                              ];
                              unawaited(_saveNavPrefs(order: full));
                            },
                            itemBuilder:
                                (BuildContext context, int i) {
                              final _NavEntry entry =
                                  _visibleEntries[i];
                              final bool selected =
                                  entry.pageIndex == _selectedIndex;
                              return ReorderableDragStartListener(
                                key: Key('nav-entry-${entry.id}'),
                                index: i,
                                child: Tooltip(
                                  message:
                                      '${entry.label} (Ctrl+${i + 1})',
                                  child: InkWell(
                                    borderRadius:
                                        BorderRadius.circular(12),
                                    onTap: () =>
                                        _selectNav(entry.pageIndex),
                                    onSecondaryTapDown:
                                        (TapDownDetails d) =>
                                            _showNavMenu(
                                                entry, d.globalPosition),
                                    onLongPress: () => _showNavMenu(
                                        entry,
                                        MediaQuery.of(context)
                                            .size
                                            .center(Offset.zero)),
                                    child: Container(
                                      margin: const EdgeInsets
                                          .symmetric(
                                          horizontal: 8, vertical: 2),
                                      padding: const EdgeInsets
                                          .symmetric(vertical: 8),
                                      decoration: BoxDecoration(
                                        color: selected
                                            ? AppColors.accentMuted
                                            : Colors.transparent,
                                        borderRadius:
                                            BorderRadius.circular(12),
                                      ),
                                      child: Column(
                                        mainAxisSize: MainAxisSize.min,
                                        children: <Widget>[
                                          NavCountBadge(
                                            count: _badgeCountFor(
                                                entry.pageIndex),
                                            child: Icon(entry.icon,
                                                color: selected
                                                    ? AppColors.accent
                                                    : null),
                                          ),
                                          const SizedBox(height: 4),
                                          Text(entry.label,
                                              maxLines: 1,
                                              overflow:
                                                  TextOverflow.ellipsis,
                                              style: Theme.of(context)
                                                  .textTheme
                                                  .labelMedium
                                                  ?.copyWith(
                                                    color: selected
                                                        ? AppColors
                                                            .accent
                                                        : null,
                                                    fontWeight: selected
                                                        ? FontWeight.w700
                                                        : null,
                                                  )),
                                        ],
                                      ),
                                    ),
                                  ),
                                ),
                              );
                            },
                          ),
                          Expanded(
                            child: Align(
                              alignment: Alignment.bottomCenter,
                              child: Padding(
                                padding: const EdgeInsets.only(
                                    bottom: AppSpacing.lg),
                                child: Column(
                                  mainAxisSize: MainAxisSize.min,
                                  children: <Widget>[
                                    ListenableBuilder(
                                      listenable: loginController,
                                      builder: (BuildContext context,
                                          Widget? child) {
                                        final LoginIdentity? identity =
                                            loginController.identity;
                                        return Tooltip(
                                          message: identity == null
                                              ? tr('未登录 (本地模式)')
                                              : (identity
                                                      .maskedEmail.isEmpty
                                                  ? tr('已用 Google 登录')
                                                  : identity.maskedEmail),
                                          child: InkWell(
                                            customBorder:
                                                const CircleBorder(),
                                            onTap: _openSettings,
                                            child: AccountAvatar(
                                              initial:
                                                  identity?.avatarInitial,
                                              imageUrl:
                                                  identity?.avatarUrl,
                                              imageBytes:
                                                  identity?.avatarBytes,
                                              radius: 14,
                                            ),
                                          ),
                                        );
                                      },
                                    ),
                                    const SizedBox(
                                        height: AppSpacing.sm),
                                    _HubStatusLine(status: _status),
                                    const SizedBox(
                                        height: AppSpacing.sm),
                                    IconButton(
                                      tooltip: tr('设置'),
                                      onPressed: _openSettings,
                                      icon: const Icon(
                                          Icons.settings_outlined),
                                    ),
                                  ],
                                ),
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                    Expanded(child: page),
                  ],
                ),
              ),
            ],
          ),
        ],
      ),
        ),
      ),
    );
  }
}

/// Hub 状态灯三态 (主人 2026-12-13 定, 2026-12-15 补):
/// 绿 = 已连接且正常, 后面备注连的是什么 (云端 Hub/隧道/本地 Hub),
/// 不管连隧道还是云, 正常一律绿灯; 红 = 未连接 (Hub 没起来/已停/
/// 启动失败); 黄 = 已连接但无法正常使用 (SSE 重连/断开、Hub 重启中、
/// 隧道异常)。云端模式直连云端 Hub, 本地隧道开关与相位一律不参与
/// 判定 (上云后隧道未启动是正常状态, 不能报黄)。
(String, Color, String) hubStatusView({
  required EventStreamStatus sse,
  required HubMode hubMode,
  required EmbeddedHubPhase hubPhase,
  required bool tunnelOn,
  required TunnelPhase tunnelPhase,
}) {
  final bool hubDown = hubMode == HubMode.embedded &&
      (hubPhase == EmbeddedHubPhase.failed ||
          hubPhase == EmbeddedHubPhase.stopped ||
          hubPhase == EmbeddedHubPhase.idle);
  if (hubDown) {
    return (tr('未连接'), AppColors.statusRed, trf('未连接: {0}', <Object?>[embeddedHubPhaseLabel(hubPhase)]));
  }
  // 连的是什么: 云端直连 / 本地 Hub 经隧道对外 / 纯本地 Hub。
  final String via = hubMode == HubMode.remote
      ? tr('云端')
      : (tunnelOn && tunnelPhase == TunnelPhase.connected ? tr('隧道') : tr('本机服务'));
  if (sse == EventStreamStatus.disconnected) {
    // Hub 在跑但实时连接断了: 已连接但无法正常使用 -> 黄灯。
    return (tr('连接异常'), AppColors.statusAmber, trf('{0} 实时连接已断开', <Object?>[via]));
  }
  if (sse == EventStreamStatus.connecting ||
      (hubMode == HubMode.embedded &&
          (hubPhase == EmbeddedHubPhase.restarting ||
              hubPhase == EmbeddedHubPhase.starting))) {
    return (tr('连接中'), AppColors.statusAmber, trf('{0} 连接中, 请稍等', <Object?>[via]));
  }
  // 隧道判定只管本地模式: 云端模式不跑本地隧道, 开关残留 true
  // 也不能把正常云端直连报成「隧道未启动」黄灯。
  final bool tunnelMatters = hubMode == HubMode.embedded && tunnelOn;
  if (tunnelMatters && tunnelPhase == TunnelPhase.starting) {
    return (tr('隧道连接中'), AppColors.statusAmber, tr('已连接, 远程隧道正在连接'));
  }
  if (tunnelMatters && tunnelPhase == TunnelPhase.off) {
    // 开关开着但隧道没跑起来 (tunnelStatusLabel 的「未启动」):
    // 已连接但外部 agent 进不来, 黄灯, 不能报一切正常。
    return (tr('隧道未启动'), AppColors.statusAmber, tr('已连接, 但远程隧道未启动, 外部队员连不上'));
  }
  if (tunnelMatters &&
      (tunnelPhase == TunnelPhase.failed ||
          tunnelPhase == TunnelPhase.reconnecting)) {
    return (tr('隧道异常'), AppColors.statusAmber, tr('已连接, 但远程隧道异常, 外部队员可能连不上'));
  }
  return (trf('已连接 · {0}', <Object?>[via]), AppColors.statusGreen, trf('已连接 {0}, 一切正常', <Object?>[via]));
}

class _HubStatusLine extends StatelessWidget {
  const _HubStatusLine({required this.status});

  final EventStreamStatus status;

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: Listenable.merge(<Listenable>[embeddedHub, tunnel]),
      builder: (BuildContext context, Widget? child) {
        final (String label, Color color, String tip) = hubStatusView(
          sse: status,
          hubMode: embeddedHub.mode,
          hubPhase: embeddedHub.phase,
          tunnelOn: appPrefs.value['remoteTunnel'] == true,
          tunnelPhase: tunnel.phase,
        );
        return Tooltip(
          message: tip,
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              Container(
                width: 8,
                height: 8,
                decoration:
                    BoxDecoration(shape: BoxShape.circle, color: color),
              ),
              const SizedBox(width: AppSpacing.xs),
              Flexible(
                child: FittedBox(
                  fit: BoxFit.scaleDown,
                  child: Text(label,
                      maxLines: 1,
                      softWrap: false,
                      style: Theme.of(context).textTheme.labelMedium),
                ),
              ),
            ],
          ),
        );
      },
    );
  }
}

/// 五团彩色光斑缓慢漂移 + 细磨砂颗粒; 减少动态时静止。
class _AuroraBackground extends StatefulWidget {
  const _AuroraBackground();

  @override
  State<_AuroraBackground> createState() => _AuroraBackgroundState();
}

class _AuroraBackgroundState extends State<_AuroraBackground>
    with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(
    vsync: this,
    duration: const Duration(seconds: 40),
  );

  // 紫罗兰 + 青蓝光晕 (主人选定配色); 日间米白底上降透明度,
  // 只留淡淡点缀, 不抢主体。
  static const List<Color> _colorsDark = <Color>[
    Color(0x335B4DFF),
    Color(0x2438BDF8),
    Color(0x2B8B5CFF),
    Color(0x1738BDF8),
  ];
  static const List<Color> _colorsLight = <Color>[
    Color(0x1F8B5CFF),
    Color(0x1438BDF8),
    Color(0x178B5CFF),
    Color(0x0F38BDF8),
  ];

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final bool reduce = GlassScope.of(context).reduceMotion;
    if (reduce) {
      _c.stop();
    } else if (!_c.isAnimating) {
      _c.repeat();
    }
    final bool dark = Theme.of(context).brightness == Brightness.dark;
    return AnimatedBuilder(
      animation: _c,
      builder: (BuildContext context, _) => CustomPaint(
        painter: _AuroraPainter(
            reduce ? 0 : _c.value, dark ? _colorsDark : _colorsLight, dark),
      ),
    );
  }
}

class _AuroraPainter extends CustomPainter {
  _AuroraPainter(this.t, this.colors, this.dark);

  final double t;
  final List<Color> colors;
  final bool dark;

  @override
  void paint(Canvas canvas, Size size) {
    // 基底先铺满整窗对角渐变 (带紫调, 非纯黑), 光晕再叠; 下半窗
    // 不再是无光晕的纯平黑, 与上半窗之间没有可感知的分界线。
    final Rect full = Offset.zero & size;
    canvas.drawRect(
      full,
      Paint()
        ..shader = LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: dark
              ? const <Color>[Color(0xFF0B0E20), Color(0xFF070812)]
              : const <Color>[Color(0xFFF9F5EC), Color(0xFFF1E9DA)],
        ).createShader(full),
    );
    // 光晕中心上下交错铺满全高, 半径按长边算, 宽窗也不在中线收口。
    const List<double> centerY = <double>[0.16, 0.84, 0.34, 0.68];
    for (int i = 0; i < colors.length; i++) {
      final double phase = t * 2 * pi + i * 1.26;
      final Offset center = Offset(
        size.width * (0.12 + 0.25 * i + 0.05 * sin(phase)),
        size.height * (centerY[i] + 0.05 * cos(phase)),
      );
      final double r = size.longestSide * 0.52;
      canvas.drawCircle(
        center,
        r,
        Paint()
          ..shader = RadialGradient(colors: <Color>[colors[i], const Color(0x00000000)])
              .createShader(Rect.fromCircle(center: center, radius: r)),
      );
    }
    // 细磨砂颗粒: 固定种子, 不随帧变化。
    final Random rnd = Random(7);
    final Paint grain = Paint()
      ..color = dark ? const Color(0x08FFFFFF) : const Color(0x0A241E33);
    for (int i = 0; i < 500; i++) {
      canvas.drawRect(
        Rect.fromLTWH(rnd.nextDouble() * size.width, rnd.nextDouble() * size.height, 1, 1),
        grain,
      );
    }
  }

  @override
  bool shouldRepaint(_AuroraPainter old) => old.t != t || old.dark != dark;
}
