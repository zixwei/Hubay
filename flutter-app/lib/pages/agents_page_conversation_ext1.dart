part of 'agents_page.dart';

// ignore_for_file: invalid_use_of_protected_member

extension _AgentsPageConversationExt1 on _ConversationPaneState {
  String get _agentId => widget.agent.agentId;

  /// 群任务判定: 本租户群聊映射的任务 (来自 GET /group-chats 的 task_ids);
  /// 另兜底 group_id 以 "gc-" 开头的任务 (已删群的映射不再出现在列表里)。
  bool _isGroupTask(TaskItem t) =>
      widget.excludedTaskIds.contains(t.taskId) ||
      (t.groupId?.startsWith('gc-') ?? false);

  TaskItem? get _current {
    final List<TaskItem> candidates = widget.tasks
        .where((TaskItem t) =>
            t.agentId == _agentId &&
            (t.status == 'working' || t.status == 'submitted') &&
            !_isGroupTask(t) &&
            isDirectConversationTask(t, _agentId))
        .toList();
    if (candidates.isEmpty) return null;
    candidates.sort((TaskItem a, TaskItem b) =>
        (b.createdAt ?? DateTime(0)).compareTo(a.createdAt ?? DateTime(0)));
    return candidates.first;
  }

  List<TaskItem> get _dispatched {
    final List<TaskItem> list = widget.tasks
        .where((TaskItem t) => t.createdByAgentId == _agentId)
        .toList();
    list.sort((TaskItem a, TaskItem b) =>
        (b.createdAt ?? DateTime(0)).compareTo(a.createdAt ?? DateTime(0)));
    return list;
  }

  void _openTaskDetail(String taskId) {
    Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => TaskDetailPage(taskId: taskId),
      ),
    );
  }

  String _messageText(TaskMessage m) => (m.payload['text'] ?? '').toString();

  Future<void> _messageMenu(TaskMessage m, Offset position) async {
    final bool mine = m.senderAgentId == 'console';
    final RenderBox overlay =
        Overlay.of(context).context.findRenderObject()! as RenderBox;
    final String? choice = await showMenu<String>(
      context: context,
      position: RelativeRect.fromRect(
        position & const Size(1, 1),
        Offset.zero & overlay.size,
      ),
      items: <PopupMenuEntry<String>>[
        PopupMenuItem<String>(value: 'copy', child: Text(tr('复制'))),
        PopupMenuItem<String>(value: 'quote', child: Text(tr('引用'))),
        if (mine) PopupMenuItem<String>(value: 'edit', child: Text(tr('编辑'))),
        if (mine) PopupMenuItem<String>(value: 'recall', child: Text(tr('撤回'))),
      ],
    );
    if (!mounted || choice == null) return;
    final String text = _messageText(m);
    if (choice == 'copy') {
      await Clipboard.setData(ClipboardData(text: text));
      _snack(tr('已复制'));
    } else if (choice == 'quote') {
      final String quoted =
          text.split('\n').map((String l) => '> $l').join('\n');
      setState(() {
        _input.text =
            _input.text.isEmpty ? '$quoted\n' : '${_input.text}\n$quoted\n';
        _input.selection = TextSelection.collapsed(offset: _input.text.length);
      });
    } else if (choice == 'edit') {
      await _editMessage(m);
    } else if (choice == 'recall') {
      await _recallMessage(m);
    }
  }

  Future<void> _editMessage(TaskMessage m) async {
    final TextEditingController ctrl =
        TextEditingController(text: _messageText(m));
    final String? next = await showDialog<String>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(tr('编辑消息')),
        content: TextField(
          controller: ctrl,
          autofocus: true,
          minLines: 1,
          maxLines: 5,
          decoration: InputDecoration(hintText: tr('Hub 无消息编辑接口时, 将发送一条更正消息')),
        ),
        actions: <Widget>[
          TextButton(
              onPressed: () => Navigator.of(ctx).pop(), child: Text(tr('取消'))),
          FilledButton(
              onPressed: () => Navigator.of(ctx).pop(ctrl.text.trim()),
              child: Text(tr('保存'))),
        ],
      ),
    );
    ctrl.dispose();
    if (next == null || next.isEmpty || !mounted) return;
    final TaskItem? task = _current;
    if (task == null) return;
    try {
      final bool real = await ref.read(apiClientProvider).editTaskMessage(
            task.taskId,
            m.messageId,
            agentId: _agentId,
            newText: next,
          );
      _snack(real ? tr('已编辑') : tr('已发送更正消息 (原消息保留)'));
      await _loadMessages();
    } on ApiException catch (e) {
      _snack(trf('编辑失败: {0}', <Object?>[e.message]));
    }
  }

  Future<void> _recallMessage(TaskMessage m) async {
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(tr('撤回这条消息?')),
        content: Text(tr('Hub 无消息删除接口时, 将发送撤回通知并在本机隐藏原消息。')),
        actions: <Widget>[
          TextButton(
              onPressed: () => Navigator.of(ctx).pop(false),
              child: Text(tr('取消'))),
          FilledButton(
              onPressed: () => Navigator.of(ctx).pop(true),
              child: Text(tr('撤回'))),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    final TaskItem? task = _current;
    if (task == null) return;
    try {
      final bool real = await ref.read(apiClientProvider).recallTaskMessage(
            task.taskId,
            m.messageId,
            agentId: _agentId,
          );
      setState(() => _recalledIds.add(m.messageId));
      _snack(real ? tr('已撤回') : tr('已发送撤回通知, 原消息已隐藏'));
      await _loadMessages();
    } on ApiException catch (e) {
      _snack(trf('撤回失败: {0}', <Object?>[e.message]));
    }
  }

  bool _isNearBottom() {
    if (!_scroll.hasClients) return true;
    return (_scroll.position.maxScrollExtent - _scroll.offset) <= 80.0;
  }

  void _scrollToBottom() {
    // 长会话 (#pbluyv): ListView 对屏外子项先估算 maxScrollExtent,
    // 跳过去后真值还会修正 (实测差 16px), 故连跳两帧落到真底部。
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || !_scroll.hasClients) return;
      _scroll.jumpTo(_scroll.position.maxScrollExtent);
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted && _scroll.hasClients) {
          _scroll.jumpTo(_scroll.position.maxScrollExtent);
        }
      });
    });
  }

  Future<void> _loadMessages({bool forceScroll = false}) {
    _pendingForceScroll = _pendingForceScroll || forceScroll;
    return _loadCoalescer.run((int generation) {
      final bool pendingForceScroll = _pendingForceScroll;
      _pendingForceScroll = false;
      return _loadMessagesOnce(generation, forceScroll: pendingForceScroll);
    });
  }

  Future<void> _loadMessagesOnce(int generation,
      {bool forceScroll = false}) async {
    final TaskItem? task = _current;
    if (task == null) {
      if (mounted) setState(() => _messages = <TaskMessage>[]);
      return;
    }
    final bool wasNearBottom = _isNearBottom();
    final int prevCount = _messages.length;
    try {
      final List<TaskMessage> msgs =
          await ref.read(apiClientProvider).listTaskMessages(task.taskId);
      final List<TaskMessage> direct =
          directConversationMessages(msgs, _agentId);
      msgs
        ..clear()
        ..addAll(direct);
      msgs.sort((TaskMessage a, TaskMessage b) =>
          (a.createdAt ?? DateTime(0)).compareTo(b.createdAt ?? DateTime(0)));
      // 期间有更新请求 (含切任务): 本次快照已旧, 丢弃等补跑;
      // 滚底意图交还给补跑那次, 不丢。
      if (!mounted) return;
      if (_current?.taskId != task.taskId ||
          !_loadCoalescer.isCurrent(generation)) {
        _pendingForceScroll = _pendingForceScroll || forceScroll;
        return;
      }
      final bool shouldScroll = forceScroll ||
          !_hasInitialScroll ||
          (msgs.length > prevCount && wasNearBottom);
      setState(() {
        _messages = msgs;
        _error = null;
        final List<LocalSend> kept = reconcileLocalSends(_localSends, msgs);
        _localSends
          ..clear()
          ..addAll(kept);
      });
      if (shouldScroll) {
        _hasInitialScroll = true;
        _scrollToBottom();
      }
    } catch (e) {
      if (!mounted) return;
      if (!_loadCoalescer.isCurrent(generation)) {
        _pendingForceScroll = _pendingForceScroll || forceScroll;
        return;
      }
      setState(
          () => _error = e is ApiException ? e.message : tr('加载消息失败, 请重试'));
    }
  }

  void _snack(String text) {
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
  }

  /// 点击发送立即本地上屏 (#udc1vb): 气泡同帧出现 (发送中), 输入框
  /// 立即清空可继续打字; 投递在后台串行排队, Hub 确认转已发送,
  /// 失败标失败可重试。localId 作幂等键, 重试/回声都不双显。
  void _send() {
    final String text = _input.text.trim();
    if (text.isEmpty || _uploading) return;
    final TaskItem? task = _current;
    final LocalSend local = LocalSend(
      localId: newDispatchKey(),
      text: text,
      dispatchNewTask: task == null,
      taskId: task?.taskId,
    );
    setState(() {
      _localSends.add(local);
      _input.clear();
    });
    WidgetsBinding.instance.addPostFrameCallback((_) {
      local.localRenderMs = local.clock.elapsedMilliseconds;
      if (mounted) setState(() {});
      _scrollToBottom();
    });
    _enqueueDeliver(local);
  }

  void _retryLocal(LocalSend local) {
    if (local.state != LocalSendState.failed) return;
    setState(() {
      local.state = LocalSendState.sending;
      local.error = null;
    });
    _enqueueDeliver(local);
  }

  void _enqueueDeliver(LocalSend local) {
    _sendChain = _sendChain.then((_) => _deliver(local));
  }

  Future<bool> _taskBecameShared(ApiClient api, String taskId) async {
    try {
      final List<TaskMessage> raw = await api.listTaskMessages(taskId);
      return hasThirdPartyMessage(raw, _agentId);
    } catch (_) {
      return true; // 复核不可用 fail-closed: 改建新任务
    }
  }

  /// 有当前任务: 发 task.body; 没有: #k0v13z 一次调用派发 (body + 派发键)。
  Future<void> _deliver(LocalSend local) async {
    final ApiClient api = ref.read(apiClientProvider);
    try {
      if (local.dispatchNewTask) {
        final String title = String.fromCharCodes(local.text.runes.take(20));
        final Map<String, dynamic> request = <String, dynamic>{
          'agent_id': _agentId,
          'title': title,
          'task_class': 'REQUIRED',
          'body': local.text,
          'client_idempotency_key': local.localId,
        };
        TaskItem? created;
        String? errorText;
        for (int attempt = 0; attempt < 2 && created == null; attempt++) {
          try {
            created = await api.createTask(request);
          } on ApiException catch (e) {
            if (e.statusCode != null) {
              errorText = e.message;
              break;
            }
            errorText = tr('派发结果未知, 点重试确认 (同键不会重复建任务)');
          } catch (_) {
            errorText = tr('派发结果未知, 点重试确认 (同键不会重复建任务)');
          }
        }
        if (created == null) {
          _markLocalFailed(local, errorText ?? tr('派发失败'));
          return;
        }
        local.taskId = created.taskId;
      } else if (await _taskBecameShared(api, local.taskId!)) {
        // 发送瞬间第三方已加入: 改建新任务, 不静默发进共享任务。
        local.dispatchNewTask = true;
        local.taskId = null;
        await _deliver(local);
        return;
      } else {
        final TaskMessage sent = await api.sendTaskMessage(
          local.taskId!,
          <String, dynamic>{
            'sender_agent_id': 'console',
            'recipient_agent_id': _agentId,
            'event_type': 'task.body',
            'payload': <String, dynamic>{'text': local.text},
            'idempotency_key': local.localId,
          },
        );
        local.serverMessageId = sent.messageId;
      }
      local.hubConfirmMs = local.clock.elapsedMilliseconds;
      debugPrint('[send-latency] local=${local.localRenderMs}ms '
          'hub=${local.hubConfirmMs}ms');
      if (!mounted) return;
      setState(() {
        local.state = LocalSendState.sent;
        local.error = null;
        // 回声可能已先到 (SSE 刷新): 立刻对账, 不等下一次加载。
        final List<LocalSend> kept =
            reconcileLocalSends(_localSends, _messages);
        _localSends
          ..clear()
          ..addAll(kept);
      });
      // 拉回声对账撤本地气泡, 待回复提示随即接上 (#204)。
      unawaited(_loadMessages(forceScroll: true));
    } on ApiException catch (e) {
      if (e.statusCode == 409 && !local.dispatchNewTask) {
        local.dispatchNewTask = true;
        local.taskId = null;
        await _deliver(local);
        return;
      }
      _markLocalFailed(local, e.message);
    } catch (_) {
      _markLocalFailed(local, tr('发送失败, 请重试'));
    }
  }

}
