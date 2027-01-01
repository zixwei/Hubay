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
