part of 'task_detail_page.dart';

// ignore_for_file: invalid_use_of_protected_member

extension _TaskDetailPageExt1 on _TaskDetailPageState {
  void _startEventStream() {
    final EventStream stream = EventStream(
      authStore: ref.read(authStoreProvider),
    );
    _eventStream = stream;
    _eventSubscription = stream.events.listen((HubEvent event) {
      // 本连接已按 tasks=<本任务> 过滤, 任何事件 (含 resync) 都说明
      // 本任务有新动态: 防抖后全量刷新一次, 不逐条拼增量。
      _scheduleRefresh();
    });
    _statusSubscription = stream.status.listen((EventStreamStatus status) {
      if (!mounted) return;
      setState(() {
        _streamLive = status == EventStreamStatus.connected;
      });
      _fallback.onStatus(status);
    });
    // PR #51 P2-4: initState 里 REST 快照先于建流, 两者之间变化的事件
    // 原先会丢。以 since=0 建立续传游标: Hub 先登记订阅再回放本任务的
    // 全部事件 (超 500 条发 resync), 回放触发一次防抖刷新, 覆盖快照之后、
    // 订阅生效之前的空窗。
    stream.connect(tasks: <String>[widget.taskId], since: 0);
  }

  void _scheduleRefresh() {
    ref.read(apiClientProvider).invalidateGetCache();
    _refreshDebounce?.cancel();
    _refreshDebounce = Timer(const Duration(milliseconds: 300), () {
      if (!mounted) return;
      _loadTaskDetail(showSpinner: false);
      _loadMessages();
      _loadTimeline();
      _loadArtifacts();
    });
  }

  Future<void> _loadTaskDetail({required bool showSpinner}) async {
    if (showSpinner) {
      setState(() {
        _loadingTask = true;
        _taskError = null;
      });
    }
    try {
      final apiClient = ref.read(apiClientProvider);
      final task = await apiClient.getTask(widget.taskId);
      if (!mounted) return;
      setState(() {
        _task = task;
        _loadingTask = false;
        _taskError = null;
      });
    } catch (e) {
      if (!mounted) return;
      final message = e is ApiException ? e.message : tr('加载任务详情失败, 请重试');
      setState(() {
        _loadingTask = false;
        // 已有旧任务时保留展示, _taskError 作 stale 横幅 + 重试。
        _taskError = message;
      });
    }
  }

  Future<void> _retryRefresh() async {
    ref.read(apiClientProvider).invalidateGetCache();
    await Future.wait<void>(<Future<void>>[
      _loadTaskDetail(showSpinner: false),
      _loadMessages(),
      _loadTimeline(),
      _loadArtifacts(),
    ]);
  }

  bool _isUnsupportedWrite(Object e) =>
      e is ApiException && (e.statusCode == 404 || e.statusCode == 405);

  void _snack(String text) {
    if (mounted) {
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(text)));
    }
  }

  bool get _isTerminal =>
      _task != null &&
      <String>{'completed', 'cancelled', 'failed'}
          .contains(_task!.status.toLowerCase());

  String? get _editBlockReason {
    if (_task == null) return tr('任务未加载');
    if (_editUnsupported) return tr('当前 Hub 暂不支持编辑任务, 升级 Hub 后可用');
    if (_isTerminal) {
      return trf('任务已{0}, 不能再编辑', <Object?>[_task!.statusLabel]);
    }
    if (_busyAction) return tr('操作进行中, 请稍候');
    return null;
  }

  String? get _reassignBlockReason {
    if (_task == null) return tr('任务未加载');
    if (_task!.status.toLowerCase() == 'cancelled' ||
        _task!.status.toLowerCase() == 'failed') {
      return trf('任务已{0}, 不能改派', <Object?>[_task!.statusLabel]);
    }
    if (_task!.status.toLowerCase() != 'completed' &&
        _reassignUnsupported) {
      return tr('当前 Hub 暂不支持改派未完成任务, 升级 Hub 后可用');
    }
    if (_busyAction) return tr('操作进行中, 请稍候');
    return null;
  }

  String? get _terminateBlockReason {
    if (_task == null) return tr('任务未加载');
    if (_isTerminal) {
      return trf('任务已{0}, 无需终止', <Object?>[_task!.statusLabel]);
    }
    if (_busyAction) return tr('操作进行中, 请稍候');
    return null;
  }

  Future<void> _openEditDialog() async {
    final TaskItem? task = _task;
    if (task == null || _editBlockReason != null) return;
    final TextEditingController titleCtl =
        TextEditingController(text: task.title);
    final TextEditingController bodyCtl = TextEditingController();
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(tr('编辑任务')),
        content: SizedBox(
          width: 480,
          child: Column(mainAxisSize: MainAxisSize.min, children: <Widget>[
            TextField(
              key: const Key('task-edit-title'),
              controller: titleCtl,
              decoration: InputDecoration(labelText: tr('标题')),
            ),
            TextField(
              key: const Key('task-edit-body'),
              controller: bodyCtl,
              minLines: 2,
              maxLines: 6,
              decoration:
                  InputDecoration(labelText: tr('正文 (留空不改)')),
            ),
          ]),
        ),
        actions: <Widget>[
          TextButton(
              onPressed: () => Navigator.of(ctx).pop(false),
              child: Text(tr('取消'))),
          FilledButton(
              key: const Key('task-edit-submit'),
              onPressed: () => Navigator.of(ctx).pop(true),
              child: Text(tr('保存'))),
        ],
      ),
    );
    final String title = titleCtl.text.trim();
    final String body = bodyCtl.text.trim();
    titleCtl.dispose();
    bodyCtl.dispose();
    if (ok != true || !mounted) return;
    if (title.isEmpty) {
      _snack(tr('标题不能为空'));
      return;
    }
    setState(() => _busyAction = true);
    try {
      final TaskItem updated = await ref
          .read(apiClientProvider)
          .updateTask(widget.taskId, title: title, body: body);
      if (!mounted) return;
      setState(() => _task = updated);
      _snack(tr('已保存'));
      await _loadTaskDetail(showSpinner: false);
    } catch (e) {
      if (!mounted) return;
      if (_isUnsupportedWrite(e)) {
        setState(() => _editUnsupported = true);
        _snack(tr('当前 Hub 暂不支持编辑任务, 升级 Hub 后可用'));
      } else {
        _snack(trf('保存失败: {0}',
            <Object?>[e is ApiException ? e.message : e]));
      }
    } finally {
      if (mounted) setState(() => _busyAction = false);
    }
  }

  /// 改派: 已完成走既有 relay (新建转交任务); 未终态走
  /// POST /tasks/{id}/reassign (后端未落地时明示不支持)。
  Future<void> _openReassignDialog() async {
    final TaskItem? task = _task;
    if (task == null || _reassignBlockReason != null) return;
    if (task.status.toLowerCase() == 'completed') {
      await _openRelayDialog();
      return;
    }
    List<Map<String, dynamic>> agents;
    try {
      agents = (await _loadAgents())
          .where((Map<String, dynamic> a) =>
              a['agent_id']?.toString() != task.agentId)
          .toList();
    } catch (e) {
      _snack(e is ApiException ? e.message : tr('加载 Agent 列表失败, 请重试'));
      return;
    }
    if (!mounted) return;
    if (agents.isEmpty) {
      _snack(tr('暂无其他可用成员可改派 (仅列出在线成员)'));
      return;
    }
    String? selected = agents.first['agent_id']?.toString();
    final TextEditingController reasonCtl = TextEditingController();
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => StatefulBuilder(
        builder: (BuildContext c, StateSetter setLocal) => AlertDialog(
          title: Text(tr('改派任务')),
          content: SizedBox(
            width: 420,
            child: Column(mainAxisSize: MainAxisSize.min, children: <Widget>[
              DropdownButtonFormField<String>(
                key: const Key('task-reassign-agent'),
                initialValue: selected,
                decoration: InputDecoration(labelText: tr('改派给')),
                items: <DropdownMenuItem<String>>[
                  for (final MapEntry<String, String> o
                      in _agentOptions(agents))
                    DropdownMenuItem<String>(
                        value: o.key, child: Text(o.value)),
                ],
                onChanged: (String? v) => setLocal(() => selected = v),
              ),
              TextField(
                key: const Key('task-reassign-reason'),
                controller: reasonCtl,
                decoration: InputDecoration(labelText: tr('原因 (可空)')),
              ),
            ]),
          ),
          actions: <Widget>[
            TextButton(
                onPressed: () => Navigator.of(ctx).pop(false),
                child: Text(tr('取消'))),
            FilledButton(
                key: const Key('task-reassign-submit'),
                onPressed: selected == null
                    ? null
                    : () => Navigator.of(ctx).pop(true),
                child: Text(tr('确认改派'))),
          ],
        ),
      ),
    );
    final String reason = reasonCtl.text.trim();
    reasonCtl.dispose();
    if (ok != true || selected == null || !mounted) return;
    setState(() => _busyAction = true);
    try {
      final TaskItem updated = await ref.read(apiClientProvider).reassignTask(
            widget.taskId,
            agentId: selected!,
            reason: reason,
          );
      if (!mounted) return;
      setState(() => _task = updated);
      _snack(trf('已改派给 @{0}', <Object?>[selected]));
      await _loadTaskDetail(showSpinner: false);
    } catch (e) {
      if (!mounted) return;
      if (_isUnsupportedWrite(e)) {
        setState(() => _reassignUnsupported = true);
        _snack(tr('当前 Hub 暂不支持改派未完成任务, 升级 Hub 后可用'));
      } else {
        _snack(trf('改派失败: {0}',
            <Object?>[e is ApiException ? e.message : e]));
      }
    } finally {
      if (mounted) setState(() => _busyAction = false);
    }
  }

  Future<void> _loadMessages() async {
    try {
      final apiClient = ref.read(apiClientProvider);
      final messages = await apiClient.listTaskMessages(widget.taskId);
      messages.sort(
        (a, b) => (a.createdAt ?? DateTime.fromMillisecondsSinceEpoch(0))
            .compareTo(b.createdAt ?? DateTime.fromMillisecondsSinceEpoch(0)),
      );
      if (!mounted) return;
      setState(() {
        _messages = messages;
        _messagesError = null;
      });
    } catch (e) {
      if (!mounted) return;
      final message = e is ApiException ? e.message : tr('加载消息失败, 请重试');
      setState(() => _messagesError = message);
    }
  }

  Future<void> _loadTimeline() async {
    try {
      final apiClient = ref.read(apiClientProvider);
      final timeline = await apiClient.getTaskTimeline(widget.taskId);
      if (!mounted) return;
      setState(() => _timeline = timeline);
    } catch (_) {
      // 时间线是辅助区: 拉不到不挡任务详情本身。
    }
  }

  Future<void> _loadArtifacts() async {
    try {
      final apiClient = ref.read(apiClientProvider);
      final artifacts = await apiClient.listTaskArtifacts(widget.taskId);
      if (!mounted) return;
      setState(() {
        _artifacts = artifacts;
        _artifactsError = null;
      });
    } catch (e) {
      if (!mounted) return;
      final message = e is ApiException ? e.message : tr('加载产出物失败, 请重试');
      setState(() => _artifactsError = message);
    }
  }

  Future<void> _sendMessage() async {
    final text = _messageController.text.trim();
    if (text.isEmpty || _task == null) return;
    setState(() => _sending = true);
    try {
      final apiClient = ref.read(apiClientProvider);
      await apiClient.sendTaskMessage(widget.taskId, {
        'sender_agent_id': 'console',
        'recipient_agent_id': _task!.agentId,
        'event_type': 'task.message',
        'payload': {'text': text},
      });
      _messageController.clear();
      await _loadMessages();
    } catch (e) {
      if (!mounted) return;
      final message = e is ApiException ? e.message : tr('发送消息失败, 请重试');
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

}
