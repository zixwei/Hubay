part of 'tasks_page.dart';

mixin _TasksPageLoadMixin on _TasksPageStateCore {
  void _startEventStream() {
    final EventStream stream = EventStream(
      authStore: ref.read(authStoreProvider),
    );
    _eventStream = stream;
    _eventSubscription = stream.events.listen((HubEvent event) {
      // 任务/产出物相关事件都可能改变列表 (新建、状态变、转交):
      // 防抖后刷新一次。审批/Agent 事件与本页无关, 忽略。
      if (event.type.startsWith('task.') ||
          event.type.startsWith('artifact.') ||
          event.type.startsWith('fleet.') ||
          event.type == 'resync') {
        _scheduleRefresh();
      }
    });
    _statusSubscription = stream.status.listen((EventStreamStatus status) {
      if (!mounted) return;
      setState(() {
        _streamLive = status == EventStreamStatus.connected;
      });
      _fallback.onStatus(status);
    });
    stream.connect();
  }

  void _scheduleRefresh() {
    ref.read(apiClientProvider).invalidateGetCache();
    _refreshDebounce?.cancel();
    _searchDebounce?.cancel();
    _refreshDebounce = Timer(const Duration(milliseconds: 300), () {
      if (!mounted) return;
      _loadTasks(showSpinner: false);
    });
  }

  Future<void> _loadTasks({required bool showSpinner}) async {
    if (showSpinner) {
      setState(() {
        _loading = true;
        _errorMessage = null;
      });
    }
    try {
      final apiClient = ref.read(apiClientProvider);
      final tasks = await apiClient.listTasks(query: _query);
      if (!mounted) return;
      setState(() {
        _tasks = tasks;
        _loading = false;
        _errorMessage = null;
      });
      unawaited(_loadFleet());
    } catch (e) {
      if (!mounted) return;
      final message = e is ApiException ? e.message : tr('加载任务列表失败, 请重试');
      setState(() {
        _loading = false;
        _errorMessage = message;
      });
    }
  }

  /// 任务板单独拉: 失败保留旧数据并标 stale (界面提示没拉到),
  /// 不挡任务列表 (Hub 未升级 404 时为空板, 不标 stale)。
  /// 返回本代是否真的应用了新板 (B-1: 决议 verdict 只许判
  /// 新鲜板, 刷新失败/被新代次取代都算不新鲜)。
  Future<bool> _loadFleet() async {
    final int generation = ++_fleetGeneration;
    if (mounted) setState(() => _fleetRefreshing = true);
    try {
      final FleetBoard board =
          await ref.read(apiClientProvider).getFleetBoard();
      if (!mounted || generation != _fleetGeneration) return false;
      // B7 单字段坏形状保留上次好数据; B6 新 board 重锚时钟。
      final merged = mergeFleetBoard(_fleetLoaded ? _fleet : null, board);
      _clock.anchor(board.serverTime);
      setState(() {
        _fleet = merged.board;
        _fleetStaleFields = merged.staleFields;
        _fleetRetainedFields = merged.retainedFields;
        _fleetStale = false;
        _fleetLoaded = true;
        _fleetRefreshing = false;
      });
      return true;
    } catch (_swE, _swSt) { logSwallowed('tasks_page.dart', _swE, _swSt);
      if (!mounted || generation != _fleetGeneration) return false;
      setState(() {
        _fleetStale = true;
        _fleetRefreshing = false;
      });
      return false;
    }
  }

  /// stale 重试刷新: 任务列表 + 任务板一起重拉 (先失效 GET 缓存,
  /// 不拿 5 秒缓存冒充刷新成功)。
  Future<void> _retryRefresh() async {
    if (_fleetRefreshing) return;
    ref.read(apiClientProvider).invalidateGetCache();
    await Future.wait<void>(<Future<void>>[
      _loadTasks(showSpinner: false),
      _loadFleet(),
    ]);
  }
}
