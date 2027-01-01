part of 'approvals_page.dart';

mixin _ApprovalsLoadMixin on _ApprovalsPageStateCore {
  void _startEventStream() {
    final EventStream stream = widget.eventStream ??
        EventStream(
          authStore: ref.read(authStoreProvider),
        );
    _eventStream = stream;
    _eventSubscription = stream.events.listen((HubEvent event) {
      if (event.type.startsWith('approval.') ||
          event.type.startsWith('agent.') ||
          event.type == 'fleet.decision_needed' ||
          event.type == 'resync') {
        _scheduleRefresh();
      }
    });
    _statusSubscription = stream.status.listen((EventStreamStatus status) {
      if (!mounted) return;
      _fallback.onStatus(status);
    });
    stream.connect();
  }

  void _scheduleRefresh() {
    ref.read(apiClientProvider).invalidateGetCache();
    _refreshDebounce?.cancel();
    _refreshDebounce = Timer(const Duration(milliseconds: 300), () {
      if (!mounted) return;
      _load(silent: true);
    });
  }

  Future<void> _load({bool silent = false}) async {
    final int generation = ++_loadGeneration;
    if (!silent) {
      setState(() {
        _loading = true;
        _error = null;
      });
    }
    try {
      final client = ref.read(apiClientProvider);
      final List<Approval> pending = <Approval>[];
      final Set<String> pendingIds = <String>{};
      for (int page = 0;; page++) {
        final List<Approval> batch = await client.listApprovals(
            status: 'pending', limit: 200, offset: page * 200);
        int added = 0;
        for (final Approval a in batch) {
          if (pendingIds.add(a.approvalId)) {
            pending.add(a);
            added++;
          }
        }
        if (batch.length < 200 || added == 0) break;
      }
      // counts 只校标题数字, 不挡首屏: 后台拉, 到手再刷标题。
      unawaited(() async {
        try {
          final int n = await client.pendingApprovalCount();
          if (mounted && generation == _loadGeneration) {
            setState(() => _serverPendingCount = n);
          }
        } catch (_swE, _swSt) { logSwallowed('approvals_page.dart', _swE, _swSt);}
      }());
      final List<Approval> rest = await client.listApprovals(limit: 200);
      final Set<String> seen = pending.map((Approval a) => a.approvalId).toSet();
      final List<Approval> approvals = <Approval>[
        ...pending,
        ...rest.where((Approval a) => !seen.contains(a.approvalId)),
      ];
      if (!mounted || generation != _loadGeneration) return;
      // 审批到手先渲染。待接入成员是补充信息, 后台加载:
      // /agents 经 Funnel 实测 22-41s, 串行等它曾让已到手的
      // 审批列表整页转圈近一分钟 (2026-12-19 真机)。
      setState(() {
        _approvals = approvals;
        _loading = false;
        _error = null;
        _approvalsLoadedOnce = true;
        _approvalsStale = false;
        // 每轮重启成员加载; 已 settled 的保留上次成功结论防闪烁,
        // 未 settled 的回到 loading (失败不是 settled)。
        if (_membersState != _MembersState.loaded) {
          _membersState = _MembersState.loading;
        }
      });
      unawaited(_loadPendingMembers());
      unawaited(_loadGrants());
      unawaited(_loadPermsExtras());
      // 决策收件箱: 等验收的任务与权限批准同屏 (操作卡详情也靠它)。
      unawaited(_loadFleet());
    } catch (e) {
      if (!mounted || generation != _loadGeneration) return;
      setState(() {
        _loading = false;
        if (silent && _approvalsLoadedOnce) {
          // 静默刷新失败保留已渲染数据, 只标陈旧 (KL1)。
          _approvalsStale = true;
        } else {
          _error = _loadErrorMessage(e);
        }
      });
    }
  }

  Future<void> _loadPendingMembers() async {
    final int generation = ++_membersGeneration;
    try {
      final List<Agent> pendingMembers =
          (await ref.read(apiClientProvider).listAgents())
              .where((Agent a) =>
                  a.status.toLowerCase() == 'pending' &&
                  !kSeedAgentIds.contains(a.agentId))
              .toList();
      if (!mounted || generation != _membersGeneration) return;
      setState(() {
        _pendingMembers = pendingMembers;
        _membersState = _MembersState.loaded;
        _membersStale = false;
      });
    } catch (_swE, _swSt) { logSwallowed('approvals_page.dart', _swE, _swSt);
      if (!mounted || generation != _membersGeneration) return;
      // 成员列表拿不到时仍显示审批记录, 不整页报错; 但未 settled
      // 不得宣称全部处理完。已 settled 的刷新失败保留成员卡,
      // 只标陈旧, 不降级成 failed 与可见卡片矛盾。
      setState(() {
        if (_membersState == _MembersState.loaded) {
          _membersStale = true;
        } else {
          _membersState = _MembersState.failed;
        }
      });
    }
  }

  /// 成员加载失败时只重成员, 不打回已渲染的审批列表。
  void _retryMembers() {
    setState(() => _membersState = _MembersState.loading);
    unawaited(_loadPendingMembers());
  }

  /// 「全部处理完了」只在审批与成员都 settled 且数据不陈旧时成立。
  bool get _allDoneClaimable =>
      !_loading &&
      _error == null &&
      _pendingCount == 0 &&
      _ownerReviewTasks.isEmpty &&
      _membersState == _MembersState.loaded &&
      _fleetLoadedOnce &&
      !_fleetStale &&
      !_approvalsStale &&
      !_membersStale;

  String? get _subtitle {
    if (_loading || _error != null) return null;
    if (_allDoneClaimable) return tr('全部处理完了');
    if (_fleetStale) {
      return tr('等验收的任务没拉到, 可能还有待处理事项');
    }
    if (!_fleetLoadedOnce && _pendingCount == 0) {
      return tr('等验收的任务加载中, 还不能确认全部处理完');
    }
    switch (_membersState) {
      case _MembersState.loading:
        return _pendingCount == 0
            ? tr('待接入成员加载中, 还不能确认全部处理完')
            : tr('待接入成员加载中, 待处理计数可能还会增加');
      case _MembersState.failed:
        return tr('待接入成员没拉到, 可能还有待处理事项');
      case _MembersState.loaded:
        return (_approvalsStale || _membersStale)
            ? tr('列表可能不是最新, 刷新成功后自动更新')
            : null;
    }
  }

  /// 说清真因: 超时是 Hub/中继慢 (SSE 可能仍连着), 不是让用户查网络。
  String _loadErrorMessage(Object e) {
    if (e is ApiException && e.code == 'timeout') {
      return tr('Hub 响应太慢, 加载超时。连接可能仍在, 点重试再拉一次');
    }
    if (e is ApiException && e.code == 'network_error') {
      return tr('连不上 Hub, 审批列表没拉到。点重试再拉一次');
    }
    return e is ApiException ? e.message : tr('加载审批列表失败');
  }
  Future<void> _loadFleet() async {
    final int generation = ++_fleetGeneration;
    try {
      final FleetBoard board = await ref.read(apiClientProvider).getFleetBoard();
      if (!mounted || generation != _fleetGeneration) return;
      setState(() {
        _fleet = board;
        _fleetLoadedOnce = true;
        _fleetStale = false;
      });
    } catch (_swE, _swSt) { logSwallowed('approvals_page.dart', _swE, _swSt);
      if (!mounted || generation != _fleetGeneration) return;
      // P1: 失败标陈旧, 保留已渲染分组, 阻断 all-done 宣称。
      setState(() => _fleetStale = true);
    }
  }

  List<Approval> get _filtered {
    switch (_filter) {
      case _ApprovalFilter.all:
        return _approvals;
      case _ApprovalFilter.pending:
        return _approvals.where((a) => a.status == 'pending').toList();
      case _ApprovalFilter.granted:
        return _approvals.where((a) => a.status == 'granted').toList();
      case _ApprovalFilter.denied:
        return _approvals.where((a) => a.status == 'denied').toList();
      case _ApprovalFilter.needsInfo:
        return _approvals.where((a) => a.status == 'needs_info').toList();
      case _ApprovalFilter.revoked:
        return _approvals.where((a) => a.status == 'revoked').toList();
      case _ApprovalFilter.withdrawn:
        return _approvals.where((a) => a.status == 'withdrawn').toList();
      case _ApprovalFilter.expired:
        return _approvals.where((a) => a.status == 'expired').toList();
    }
  }
}
