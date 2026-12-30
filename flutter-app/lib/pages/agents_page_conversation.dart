part of 'agents_page.dart';

class _ConversationPane extends ConsumerStatefulWidget {
  const _ConversationPane({
    super.key,
    required this.agent,
    required this.state,
    required this.role,
    required this.vendor,
    required this.tasks,
    this.excludedTaskIds = const <String>{},
    required this.refreshTick,
  });

  final Agent agent;
  final AgentState state;
  final String role;
  final String? vendor;
  final List<TaskItem> tasks;

  /// 群聊映射任务: 单聊面板不把它们当当前会话, 否则在单聊里打字会追加进群任务。
  final Set<String> excludedTaskIds;
  final int refreshTick;

  @override
  ConsumerState<_ConversationPane> createState() => _ConversationPaneState();
}

class _ConversationPaneState extends ConsumerState<_ConversationPane> {
  final TextEditingController _input = TextEditingController();
  final ScrollController _scroll = ScrollController();
  List<TaskMessage> _messages = <TaskMessage>[];
  bool _hasInitialScroll = false;
  String? _lastTaskId;
  String? _lastTaskStatus;
  String? _error;
  // 乐观发送 (#udc1vb): 本地气泡先上屏; 投递串行排队保序, 渲染不等。
  final List<LocalSend> _localSends = <LocalSend>[];
  Future<void> _sendChain = Future<void>.value();
  // 消息在途合并 (与群聊同口径): 重复触发只标 dirty 补跑一次,
  // 旧响应晚到丢弃, 慢读不叠发占连接池。
  final LoadCoalescer _loadCoalescer = LoadCoalescer();
  bool _pendingForceScroll = false;
  bool _uploading = false;
  String? _uploadStatus;
  // 派发记录默认折叠 (#n02bww): 不占会话区, 点标题展开。
  bool _dispatchExpanded = false;
  // 单聊消息搜索 + 本地撤回隐藏集 (Hub 无消息删除端点时)。
  bool _msgSearchOpen = false;
  String _msgQuery = '';
  final TextEditingController _msgSearchController = TextEditingController();
  final Set<String> _recalledIds = <String>{};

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

  @override
  void initState() {
    super.initState();
    _lastTaskId = _current?.taskId;
    _lastTaskStatus = _current?.status;
    WidgetsBinding.instance
        .addPostFrameCallback((_) => _loadMessages(forceScroll: true));
  }

  @override
  void didUpdateWidget(_ConversationPane oldWidget) {
    super.didUpdateWidget(oldWidget);
    final TaskItem? cur = _current;
    final bool taskChanged = cur?.taskId != _lastTaskId;
    final bool becameWorking =
        cur != null && cur.status == 'working' && _lastTaskStatus != 'working';
    _lastTaskId = cur?.taskId;
    _lastTaskStatus = cur?.status;
    if (taskChanged) {
      _hasInitialScroll = false;
      _loadMessages(forceScroll: true);
    } else if (oldWidget.refreshTick != widget.refreshTick) {
      _loadMessages(forceScroll: becameWorking && _isNearBottom());
    } else if (becameWorking && _isNearBottom()) {
      _scrollToBottom();
    }
  }

  @override
  void dispose() {
    _input.dispose();
    _msgSearchController.dispose();
    _scroll.dispose();
    super.dispose();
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

  void _markLocalFailed(LocalSend local, String message) {
    if (!mounted) return;
    setState(() {
      local.state = LocalSendState.failed;
      local.error = message;
    });
  }

  /// 发文件 (#ejjauf): 选单个文件 -> (无当前任务先按既有模式派发)
  /// -> 分块上传 -> complete -> 在该任务下发 task.body 通知 agent。
  /// 任一步失败即停并 SnackBar 报错。
  Future<void> _sendFile() async {
    if (_uploading) return;
    final FilePickerResult? picked;
    try {
      picked = await FilePicker.platform
          .pickFiles(allowMultiple: false, withData: true);
    } catch (_) {
      if (mounted) _snack(tr('发文件失败: 无法打开文件选择'));
      return;
    }
    if (picked == null || picked.files.isEmpty || !mounted) return;
    final PlatformFile file = picked.files.single;
    final String fileName = file.name;
    if (file.size > kUploadMaxBytes) {
      _snack(trf('发文件失败: 文件超过 {0} 上限 ',
              <Object?>[formatFileSize(kUploadMaxBytes)]) +
          '(${formatFileSize(file.size)})');
      return;
    }
    final Uint8List? bytes = file.bytes;
    if (bytes == null) {
      _snack(tr('发文件失败: 无法读取文件内容'));
      return;
    }
    if (bytes.length > kUploadMaxBytes) {
      _snack(trf('发文件失败: 文件超过 {0} 上限 ',
              <Object?>[formatFileSize(kUploadMaxBytes)]) +
          '(${formatFileSize(bytes.length)})');
      return;
    }
    setState(() {
      _uploading = true;
      _uploadStatus = trf('准备上传 {0}', <Object?>[fileName]);
    });
    final ApiClient api = ref.read(apiClientProvider);
    String stage = tr('派发');
    try {
      String? taskId = _current?.taskId;
      if (taskId == null) {
        final Map<String, dynamic> request = <String, dynamic>{
          'agent_id': _agentId,
          'title': String.fromCharCodes(fileName.runes.take(20)),
          'task_class': 'REQUIRED',
          'body': trf('发文件: {0}', <Object?>[fileName]),
          'client_idempotency_key': newDispatchKey(),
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
            errorText = tr('派发结果未知, 请稍后在任务列表确认');
          } catch (_) {
            errorText = tr('派发结果未知, 请稍后在任务列表确认');
          }
        }
        if (!mounted) return;
        if (created == null) {
          _snack(trf('发文件失败: {0}', <Object?>[errorText ?? tr('派发失败')]));
          return;
        }
        taskId = created.taskId;
      }
      final String contentType = uploadMimeFor(fileName);
      stage = tr('创建产出物');
      final Map<String, dynamic> artifact = await api.createTaskArtifact(
        taskId,
        <String, dynamic>{
          'content_type': contentType,
          'total_size': bytes.length,
        },
      );
      final dynamic nested = artifact['artifact'];
      final String artifactId = (artifact['artifact_id'] ??
              (nested is Map ? nested['artifact_id'] : null) ??
              '')
          .toString();
      if (artifactId.isEmpty) {
        if (mounted) _snack(tr('发文件失败: Hub 未返回 artifact_id'));
        return;
      }
      final int total = bytes.isEmpty
          ? 1
          : (bytes.length + kUploadChunkBytes - 1) ~/ kUploadChunkBytes;
      for (int index = 0; index < total; index++) {
        final int start = index * kUploadChunkBytes;
        final int end = min(start + kUploadChunkBytes, bytes.length);
        final Uint8List chunk = Uint8List.sublistView(bytes, start, end);
        if (mounted) {
          setState(() => _uploadStatus =
              trf('上传 {0} {1}/{2}', <Object?>[fileName, index + 1, total]));
        }
        stage = trf('上传第 {0}/{1} 块', <Object?>[index + 1, total]);
        await api.uploadTaskArtifactChunk(taskId, artifactId, <String, dynamic>{
          'index': index,
          'sha256': sha256.convert(chunk).toString(),
          'size': chunk.length,
          'lastChunk': index == total - 1,
          'content_type': contentType,
          'data': base64Encode(chunk),
        });
      }
      stage = tr('完成校验');
      final Map<String, dynamic> done =
          await api.completeTaskArtifact(taskId, artifactId);
      final dynamic doneNested = done['artifact'];
      final String status = (done['status'] ??
              (doneNested is Map ? doneNested['status'] : null) ??
              '')
          .toString()
          .toUpperCase();
      if (status.isNotEmpty && status != 'COMPLETED') {
        if (mounted) _snack(trf('发文件失败: 上传未完成 ({0})', <Object?>[status]));
        return;
      }
      stage = tr('通知 agent');
      await api.sendTaskMessage(taskId, <String, dynamic>{
        'sender_agent_id': 'console',
        'recipient_agent_id': _agentId,
        'event_type': 'task.body',
        'payload': <String, dynamic>{
          'text': trf('已发送文件 {0} ({1}, ',
                  <Object?>[fileName, formatFileSize(bytes.length)]) +
              'artifact_id $artifactId)',
        },
      });
    } on ApiException catch (e) {
      if (mounted) _snack(trf('发文件失败 ({0}): {1}', <Object?>[stage, e.message]));
    } catch (_) {
      if (mounted) _snack(trf('发文件失败 ({0}), 请重试', <Object?>[stage]));
    } finally {
      if (mounted) {
        setState(() {
          _uploading = false;
          _uploadStatus = null;
        });
      }
    }
  }

  Future<void> _terminate() async {
    final TaskItem? task = _current;
    if (task == null) return;
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(tr('终止任务')),
        content: Text(trf('确定终止「{0}」吗?', <Object?>[task.title])),
        actions: <Widget>[
          TextButton(
              onPressed: () => Navigator.of(ctx).pop(false),
              child: Text(tr('不终止'))),
          FilledButton(
              onPressed: () => Navigator.of(ctx).pop(true),
              child: Text(tr('终止'))),
        ],
      ),
    );
    if (ok != true) return;
    try {
      await ref.read(apiClientProvider).setTaskStatus(task.taskId,
          <String, dynamic>{'status': 'cancelled', 'reason': tr('控制台终止')});
    } catch (e) {
      if (mounted) _snack(e is ApiException ? e.message : tr('终止任务失败, 请重试'));
    }
  }

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final TaskItem? task = _current;
    final List<TaskItem> dispatched = _dispatched;
    final String name =
        widget.agent.name.isEmpty ? _agentId : widget.agent.name;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        Padding(
          padding: const EdgeInsets.all(AppSpacing.md),
          child: Row(
            children: <Widget>[
              VendorAvatar(vendor: widget.vendor, name: name, size: 40),
              const SizedBox(width: AppSpacing.md),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(name,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: theme.textTheme.titleMedium),
                    Text(widget.role,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: theme.textTheme.labelMedium),
                  ],
                ),
              ),
              _StateBadge(state: widget.state),
              IconButton(
                key: const Key('conversation-message-search-toggle'),
                tooltip: tr('搜索消息'),
                iconSize: 19,
                visualDensity: VisualDensity.compact,
                color: _msgSearchOpen ? AppColors.accent : null,
                onPressed: () => setState(() {
                  _msgSearchOpen = !_msgSearchOpen;
                  if (!_msgSearchOpen) {
                    _msgQuery = '';
                    _msgSearchController.clear();
                  }
                }),
                icon: const Icon(Icons.search),
              ),
            ],
          ),
        ),
        if (_msgSearchOpen)
          Padding(
            padding: const EdgeInsets.fromLTRB(
                AppSpacing.md, 0, AppSpacing.md, AppSpacing.sm),
            child: TextField(
              key: const Key('conversation-message-search-field'),
              controller: _msgSearchController,
              autofocus: true,
              decoration: InputDecoration(
                isDense: true,
                hintText: tr('搜索本会话消息'),
                prefixIcon: const Icon(Icons.search, size: 18),
                suffixIcon: _msgQuery.isEmpty
                    ? null
                    : IconButton(
                        key: const Key('conversation-message-search-clear'),
                        tooltip: tr('清除搜索'),
                        iconSize: 16,
                        padding: EdgeInsets.zero,
                        constraints:
                            const BoxConstraints(minWidth: 28, minHeight: 28),
                        onPressed: () => setState(() {
                          _msgQuery = '';
                          _msgSearchController.clear();
                        }),
                        icon: const Icon(Icons.clear),
                      ),
              ),
              onChanged: (String v) => setState(() => _msgQuery = v),
            ),
          ),
        const Divider(),
        if (task != null)
          Padding(
            padding: const EdgeInsets.symmetric(
                horizontal: AppSpacing.md, vertical: AppSpacing.sm),
            child: InkWell(
              key: const Key('conversation-current-task'),
              onTap: () => _openTaskDetail(task.taskId),
            child: Tooltip(
                message:
                    trf('打开任务 {0} #{1}', <Object?>[task.title, task.taskId]),
              child: Text(
                  trf('当前任务: {0} · {1}',
                      <Object?>[task.title, taskStatusLabel(task.status)]),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: theme.textTheme.labelMedium,
              ),
            ),
          ),
          ),
        Expanded(
          child: task == null && _localSends.isEmpty
              ? Center(
                  child:
                      Text(tr('暂无进行中任务'), style: theme.textTheme.labelMedium))
              : (_error != null && _messages.isEmpty && _localSends.isEmpty)
                  ? Center(child: Text(_error!))
                  : ListView(
                      key: const Key('conversation-message-list'),
                      controller: _scroll,
                      padding: const EdgeInsets.all(AppSpacing.md),
                      children: <Widget>[
                        for (final TaskMessage m in _messages.where(
                            (TaskMessage m) =>
                                !_recalledIds.contains(m.messageId) &&
                                (_msgQuery.trim().isEmpty ||
                                    _messageText(m).toLowerCase().contains(
                                        _msgQuery.trim().toLowerCase()))))
                          _MessageBubble(
                            teammateVendor: widget.vendor,
                            teammateName: name,
                            message: m,
                            fromUser: m.senderAgentId == 'console',
                            onMenu: (Offset pos) => _messageMenu(m, pos),
                          ),
                        if (_msgQuery.trim().isNotEmpty &&
                            !_messages.any((TaskMessage m) => _messageText(m)
                                .toLowerCase()
                                .contains(_msgQuery.trim().toLowerCase())))
                          Padding(
                            padding: const EdgeInsets.all(AppSpacing.md),
                            child: Text(tr('没有匹配的消息'),
                                style: theme.textTheme.labelMedium),
                          ),
                        for (final LocalSend local in _localSends)
                          _LocalSendBubble(
                            key: ValueKey<String>(local.localId),
                            local: local,
                            onRetry: () => _retryLocal(local),
                          ),
                        if (task != null &&
                            _messages.isNotEmpty &&
                            _messages.last.senderAgentId == 'console' &&
                            (task.status == 'working' ||
                                task.status == 'submitted') &&
                            _localSends.isEmpty)
                          _PendingReplyHint(
                            name: name,
                            working: task.status == 'working',
                          ),
                      ],
                    ),
        ),
        if (dispatched.isNotEmpty) ...<Widget>[
          const Divider(),
          InkWell(
            key: const Key('dispatch-records-toggle'),
            onTap: () => setState(() => _dispatchExpanded = !_dispatchExpanded),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(
                  AppSpacing.md, AppSpacing.sm, AppSpacing.md, AppSpacing.sm),
              child: Row(
                children: <Widget>[
                  Icon(
                    _dispatchExpanded ? Icons.expand_less : Icons.expand_more,
                    size: 18,
                  ),
                  const SizedBox(width: AppSpacing.xs),
                  Text(trf('派发记录 ({0})', <Object?>[dispatched.length]),
                      style: theme.textTheme.labelMedium),
                ],
              ),
            ),
          ),
          if (_dispatchExpanded)
            ConstrainedBox(
              constraints: const BoxConstraints(maxHeight: 132),
              child: ListView(
                shrinkWrap: true,
                padding: const EdgeInsets.symmetric(
                    horizontal: AppSpacing.md, vertical: AppSpacing.xs),
                children: <Widget>[
                  for (final TaskItem t in dispatched)
                    InkWell(
                      key: Key('dispatch-record-${t.taskId}'),
                      onTap: () => _openTaskDetail(t.taskId),
                      child: Tooltip(
                        message: trf('打开任务: 派发 {0} · {1} #{2}',
                            <Object?>[t.agentId, t.title, t.taskId]),
                        child: Padding(
                          padding: const EdgeInsets.symmetric(
                              vertical: AppSpacing.xs),
                      child: Text(
                            trf('派发 {0} · {1} #{2} · ',
                                    <Object?>[t.agentId, t.title, t.taskId]) +
                        '${taskStatusLabel(t.status)}',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: theme.textTheme.bodyMedium,
                      ),
                    ),
                      ),
                    ),
                ],
              ),
            ),
        ],
        const Divider(),
        Padding(
          padding: const EdgeInsets.all(AppSpacing.sm),
          child: Row(
            children: <Widget>[
              IconButton(
                tooltip: _uploadStatus ?? tr('发文件'),
                onPressed: _uploading ? null : _sendFile,
                icon: _uploading
                    ? const SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : const Icon(Icons.attach_file),
              ),
              if (_uploadStatus != null)
                ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 160),
                  child: Padding(
                    padding: const EdgeInsets.only(right: AppSpacing.sm),
                    child: Text(_uploadStatus!,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: theme.textTheme.labelMedium),
                  ),
                ),
              Expanded(
                child: TextField(
                  controller: _input,
                  minLines: 1,
                  maxLines: 4,
                  decoration: InputDecoration(
                    isDense: true,
                    hintText: trf('给 {0} 发消息', <Object?>[name]),
                  ),
                  onSubmitted: (_) => _send(),
                ),
              ),
              IconButton(
                tooltip: tr('终止任务'),
                onPressed: task == null ? null : _terminate,
                icon: const Icon(Icons.stop_circle_outlined),
              ),
              FilledButton(
                onPressed: _uploading ? null : _send,
                child: Text(tr('发送')),
              ),
            ],
          ),
        ),
      ],
    );
  }
}

/// 本地乐观气泡 (#udc1vb): 发送中/已发送/失败可重试, 带两段延迟
/// 实测毫秒 (点击->本地显示 / 点击->Hub 确认)。回声对账后撤下,
/// 换成服务端气泡, 不双显。
class _LocalSendBubble extends StatelessWidget {
  const _LocalSendBubble(
      {super.key, required this.local, required this.onRetry});

  final LocalSend local;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final bool failed = local.state == LocalSendState.failed;
    final String status = switch (local.state) {
      LocalSendState.sending => tr('发送中…'),
      LocalSendState.sent => tr('已发送'),
      LocalSendState.failed =>
        trf('发送失败: {0}', <Object?>[local.error ?? tr('请重试')]),
    };
    final String latency = <String>[
      if (local.localRenderMs != null)
        trf('本地显示 {0}ms', <Object?>[local.localRenderMs]),
      if (local.hubConfirmMs != null)
        trf('Hub确认 {0}ms', <Object?>[local.hubConfirmMs]),
    ].join(' · ');
    return Align(
      alignment: Alignment.centerRight,
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: AppLayout.bubbleMaxWidth),
        child: ChatBubbleRow(
          isOwn: true,
          child: Container(
          margin: const EdgeInsets.only(bottom: AppSpacing.sm),
          padding: const EdgeInsets.all(AppSpacing.md),
          decoration: BoxDecoration(
            color: AppColors.accentMuted,
            borderRadius: BorderRadius.circular(AppRadius.md),
            border: Border.all(
              color: failed
                  ? theme.colorScheme.error
                  : AppColors.glassBorder(context),
            ),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Text(tr('我 · 任务'), style: theme.textTheme.labelMedium),
              SelectableText(local.text),
              Row(
                mainAxisSize: MainAxisSize.min,
                children: <Widget>[
                  if (local.state == LocalSendState.sending) ...<Widget>[
                    const SizedBox(
                      width: 12,
                      height: 12,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    ),
                    const SizedBox(width: AppSpacing.xs),
                  ],
                  Flexible(
                    child: Text(
                      latency.isEmpty ? status : '$status · $latency',
                      style: theme.textTheme.labelMedium?.copyWith(
                        color: failed ? theme.colorScheme.error : null,
                      ),
                    ),
                  ),
                  if (failed)
                    TextButton(
                      onPressed: onRetry,
                      child: Text(tr('重试')),
                    ),
                ],
              ),
            ],
          ),
          ),
        ),
      ),
    );
  }
}

/// 等候/处理中提示条: 主人发出最新消息后在气泡底部即时给出反馈,
/// 让用户区分「已送达待接收」与「agent 正在处理中」, 避免误判漏收。
/// 使用静态图标而非无限动画, 保持界面克制且不阻塞测试 pumpAndSettle。
class _PendingReplyHint extends StatelessWidget {
  const _PendingReplyHint({required this.name, required this.working});

  final String name;
  final bool working;

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final Color? color =
        working ? AppColors.accent : theme.textTheme.labelMedium?.color;
    return Align(
      alignment: Alignment.centerLeft,
      child: Container(
        margin:
            const EdgeInsets.only(top: AppSpacing.xs, bottom: AppSpacing.sm),
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.md,
          vertical: AppSpacing.sm,
        ),
        decoration: BoxDecoration(
          color: AppColors.glassFill(context),
          borderRadius: BorderRadius.circular(AppRadius.md),
          border: Border.all(
            color: working ? AppColors.accent : AppColors.glassBorder(context),
          ),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            Icon(
              working ? Icons.hourglass_top_rounded : Icons.schedule_rounded,
              size: 14,
              color: color,
            ),
            const SizedBox(width: AppSpacing.xs),
            Text(
              working
                  ? trf('{0} 正在处理中…', <Object?>[name])
                  : trf('已发送，等待 {0} 接收…', <Object?>[name]),
              style: theme.textTheme.labelMedium?.copyWith(color: color),
            ),
          ],
        ),
      ),
    );
  }
}

/// 消息气泡: 正文取 payload.text, 其余字段按 Hub 返回原样列出;
/// 步骤数 / 时长: Hub meta 字段 (真实计数), 无 meta 不显示。
class _MessageBubble extends StatelessWidget {
  const _MessageBubble(
      {required this.message,
      required this.fromUser,
      this.teammateVendor,
      this.teammateName = '',
      this.onMenu});

  final TaskMessage message;
  final bool fromUser;
  final String? teammateVendor;
  final String teammateName;

  /// 右键/长按消息菜单: 复制/引用/编辑/撤回。
  final void Function(Offset position)? onMenu;

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final dynamic text = message.payload['text'];
    final Map<String, dynamic> extra = Map<String, dynamic>.of(message.payload)
      ..remove('text')
      ..remove('steps')
      ..remove('duration_seconds');
    return Align(
      alignment: fromUser ? Alignment.centerRight : Alignment.centerLeft,
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: AppLayout.bubbleMaxWidth),
        child: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onSecondaryTapDown: onMenu == null
              ? null
              : (TapDownDetails d) => onMenu!(d.globalPosition),
          onLongPressStart: onMenu == null
              ? null
              : (LongPressStartDetails d) => onMenu!(d.globalPosition),
        child: ChatBubbleRow(
          isOwn: fromUser,
          teammateVendor: teammateVendor,
            teammateName:
                teammateName.isEmpty ? message.senderAgentId : teammateName,
          child: Container(
          margin: const EdgeInsets.only(bottom: AppSpacing.sm),
          padding: const EdgeInsets.all(AppSpacing.md),
          decoration: BoxDecoration(
                color: fromUser
                    ? AppColors.accentMuted
                    : AppColors.glassFill(context),
            borderRadius: BorderRadius.circular(AppRadius.md),
            border: Border.all(color: AppColors.glassBorder(context)),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Text(
                <String>[
                  fromUser ? tr('我') : message.senderAgentId,
                  message.eventLabel,
                  if (message.timestampLabel() != null)
                    message.timestampLabel()!,
                ].join(' · '),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: theme.textTheme.labelMedium,
              ),
              if (text != null) SelectableText(text.toString()),
              // 推理过程 / 结果等: 按 Hub 返回的 payload 结构原样列出, 不猜键名。
              for (final MapEntry<String, dynamic> e in extra.entries)
                    Text(
                        '${e.key}: ${e.value is String ? e.value : jsonEncode(e.value)}',
                    style: theme.textTheme.labelMedium),
              if (!fromUser && message.metaLine != null)
                Text(message.metaLine!, style: theme.textTheme.labelMedium),
            ],
          ),
          ),
        ),
      ),
      ),
    );
  }
}

/// 连接 agent (§4.5, 仅 Windows)。返回新 agent_id, 取消返回 null。
/// 编辑成员 (主人 2026-12-13 定): 改显示名/职责, 存 Hub 各处同步;
/// agent_id 不变 (连接不断), 产品名是 agent 自报的, 不在这里改。
