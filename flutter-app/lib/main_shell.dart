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
