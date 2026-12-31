part of 'agents_page.dart';

mixin _AgentsDataMixin on _AgentsPageStateCore {
  Future<void> _loadLocal() async {
    final VendorStore store = ref.read(vendorStoreProvider);
    final Map<String, String> vendors = await store.readVendorMap();
    final Map<String, String> roles = await store.readRoleMap();
    final String slot = await store.readMainSlot();
    final Map<String, double> paneWidths = await store.readPaneWidths();
    final AgentSortMode sortMode = await store.readAgentSortMode();
    await _loadLocalMemberSets();
    if (!mounted) return;
    setState(() {
      _vendorMap = vendors;
      _roleMap = roles;
      _mainSlotId = slot;
      _contactsWidthOverride = paneWidths['contacts'];
      _boardWidthOverride = paneWidths['board'];
      _sortMode = sortMode;
    });
  }

  Future<void> _loadLocalMemberSets() async {
    try {
      final String? raw = await _AgentsPageStateCore._localStorage.read(key: _AgentsPageStateCore._localStateKey);
      if (raw == null || raw.isEmpty) return;
      final dynamic decoded = jsonDecode(raw);
      if (decoded is! Map) return;
      Set<String> ids(String key) => decoded[key] is List
          ? (decoded[key] as List).map((dynamic e) => e.toString()).toSet()
          : <String>{};
      _pinnedIds = ids('pinned');
      _archivedIds = ids('archived');
      _deletedIds = ids('deleted');
    } catch (_) {
      // 本地集损坏按空处理, 不挡成员列表。
    }
  }

  Future<void> _persistLocalMemberSets() async {
    try {
      await _AgentsPageStateCore._localStorage.write(
        key: _AgentsPageStateCore._localStateKey,
        value: jsonEncode(<String, List<String>>{
          'pinned': _pinnedIds.toList(),
          'archived': _archivedIds.toList(),
          'deleted': _deletedIds.toList(),
        }),
      );
    } catch (_) {
      // 存不上只影响重启恢复, 本次会话内状态照常生效。
    }
  }

  void _startEventStream() {
    final EventStream stream = widget.eventStream ??
        EventStream(
          authStore: ref.read(authStoreProvider),
        );
    _eventStream = stream;
    _eventSubscription = stream.events.listen((HubEvent event) {
      // 与侧栏角标共用同一触发集 (badgeRefreshOnEvent), 防漂移。
      if (badgeRefreshOnEvent(event.type)) {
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
    // SSE event = server state changed; cached GETs are stale.
    ref.read(apiClientProvider).invalidateGetCache();
    _refreshDebounce?.cancel();
    _refreshDebounce = Timer(const Duration(milliseconds: 300), () {
      if (!mounted) return;
      _refresh();
    });
  }

  Future<void> _refresh({bool showSpinner = false}) async {
    if (showSpinner) {
      setState(() {
        _loading = true;
        _error = null;
      });
    }
    try {
      final ApiClient api = ref.read(apiClientProvider);
      // B4-R3: bootstrap 单次短超时探针与 listApprovals 并发
      // (同一 Future.wait), 分区为 null 逐区回退单端点;
      // Hub 不可达时批准列表与回退不被探针重试链拖住。
      final AgentsHomeData home = await api.loadAgentsHome();
      if (!mounted) return;
      setState(() {
        _agents = home.agents;
        _tasks = home.tasks;
        _approvals = home.approvals;
        _loading = false;
        _error = null;
        _refreshTick++;
        final String? autoOpened = _ensureDefaultSelection();
        if (autoOpened != null && _unreadOf(autoOpened) > 0) {
          _pendingAutoMarkReadAgentId = null;
          _markReadIfUnread(autoOpened);
        }
      });
      unawaited(_fillSubscriptionVendors());
      unawaited(_refreshGroupChats());
    unawaited(_refreshProjects());
      unawaited(_refreshDispatchQuota());
      unawaited(_refreshUnread());
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _error = e is ApiException ? e.message : tr('加载成员列表失败, 请重试');
      });
    }
  }

  /// 卡4 官方额度单独拉: #303 未合入的 Hub 无 /dispatch/quota,
  /// 失败保持空表不挡成员列表, 也不显假未知行。
  Future<void> _refreshDispatchQuota() async {
    try {
      final Map<String, dynamic> data =
          await ref.read(apiClientProvider).getDispatchQuota();
      final Map<String, List<QuotaSnapshotView>> out =
          quotaByAgent(parseQuotaSnapshots(data));
      if (mounted) setState(() => _dispatchQuota = out);
    } catch (_) {
      // 旧 Hub 无此接口时保持无官方额度显示。
    }
  }

  Future<void> _refreshUnread() async {
    try {
      final Map<String, dynamic> data =
          await ref.read(apiClientProvider).getUnread();
      final Map<String, Map<String, dynamic>> out =
          <String, Map<String, dynamic>>{};
      for (final dynamic a
          in (data['agents'] as List<dynamic>? ?? <dynamic>[])) {
        if (a is Map && a['agent_id'] != null) {
          out[a['agent_id'].toString()] = Map<String, dynamic>.from(a);
        }
      }
      if (mounted) {
        String? autoMarkId;
        setState(() {
          _unread = out;
          _unreadTotal = (data['total'] as num?)?.toInt() ?? 0;
          if (_pendingAutoMarkReadAgentId != null &&
              _openChatId == null &&
              _openAgentId == _pendingAutoMarkReadAgentId) {
            autoMarkId = _pendingAutoMarkReadAgentId;
            _pendingAutoMarkReadAgentId = null;
          }
        });
        final String? toMark = autoMarkId;
        if (toMark != null) {
          _markReadIfUnread(toMark);
        }
      }
    } catch (_) {
      // 旧 Hub 无收件箱接口时保持无角标。
    }
  }

  int _unreadOf(String agentId) =>
      (_unread[agentId]?['unread'] as num?)?.toInt() ?? 0;

  int _highPriorityOf(String agentId) =>
      (_unread[agentId]?['high_priority'] as num?)?.toInt() ?? 0;

  String _quotaLine(Agent agent) {
    final List<String> parts = <String>[
      trf('响应: {0}', <Object?>[agent.responseTierLabel]),
    ];
    if (agent.capabilities.isNotEmpty) {
      parts.add(trf('能力: {0}', <Object?>[agent.capabilities.join('/')]));
    }
    return parts.join(' · ');
  }

  /// 群聊列表单独拉: 失败只保留旧列表, 不挡成员列表 (Hub 未升级时也不报错)。
  Future<void> _refreshGroupChats() async {
    try {
      final List<GroupChat> chats =
          await ref.read(apiClientProvider).listGroupChats();
      if (!mounted) return;
      String? autoOpened;
      setState(() {
        _groupChats = chats;
        if (_openChatId != null &&
            !chats.any((GroupChat c) => c.chatId == _openChatId)) {
          _openChatId = null; // 别的端删了这个群
        }
        final String? picked = _ensureDefaultSelection();
        autoOpened = picked;
        if (picked != null && _unreadOf(picked) > 0) {
          _pendingAutoMarkReadAgentId = null;
        }
      });
      final String? toMark = autoOpened;
      if (toMark != null) {
        _markReadIfUnread(toMark);
      }
    } catch (_) {
      // 保持现有列表。
    }
  }
}
