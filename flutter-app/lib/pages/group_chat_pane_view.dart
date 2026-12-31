part of 'group_chat_pane.dart';

/// 群会话面板 (§5): 时间线 (主人消息、各成员回复带头像与名字、"已投递未回复"、
/// 失败系统行) + 支持 @ 选成员的输入框; 成员回复菜单里有"转交给…"
/// (只对 completed 任务可点)。v0.1 群里不发文件。
///
/// 实时: 不新开 EventStream、不新增轮询; Agents 页收到 group.* / task.*
/// 后防抖 300ms 刷新并递增 [refreshTick], 面板随之重读时间线。
class GroupChatPane extends ConsumerStatefulWidget {
  const GroupChatPane({
    super.key,
    required this.chat,
    required this.agents,
    required this.vendorFor,
    required this.refreshTick,
    required this.fallbackPolling,
    required this.onChanged,
    required this.onDeleted,
  });

  final GroupChat chat;
  final List<Agent> agents;
  final String? Function(String agentId) vendorFor;
  final int refreshTick;
  final bool fallbackPolling;

  /// 群信息有变 (改名 / 成员 / Pin), 让 Agents 页刷新群列表。
  final VoidCallback onChanged;
  final VoidCallback onDeleted;

  @override
  ConsumerState<GroupChatPane> createState() => _GroupChatPaneState();
}

class _GroupChatPaneState extends ConsumerState<GroupChatPane> {
  final TextEditingController _input = TextEditingController();
  final ScrollController _scroll = ScrollController();
  final List<String> _mentions = <String>[];
  List<GroupTimelineEntry> _entries = <GroupTimelineEntry>[];
  bool _loading = true;
  String? _error;
  // 乐观发送 (#pbluyv): 本地气泡先上屏; 投递串行排队保序, 渲染不等。
  final List<GroupLocalSend> _localSends = <GroupLocalSend>[];
  Future<void> _sendChain = Future<void>.value();
  // timeline 在途合并: SSE/回声重复触发只标 dirty 补跑一次,
  // 慢读不叠发占连接池 (聊天转圈根修)。
  final LoadCoalescer _loadCoalescer = LoadCoalescer();
  // 本地改名结果: 页头标题立即更新, 不等 SSE / 列表刷新回推。
  GroupChat? _localChat;
  // 消息标记 (已编辑/撤回删除/Pin): 旧 Hub 无 states 路由时保持空。
  GroupMessageStates _states = const GroupMessageStates();
  bool _searching = false;
  final TextEditingController _search = TextEditingController();
  String _searchQuery = '';
  GroupTimelineEntry? _quote;
  bool _uploading = false;
  bool _refreshing = false;

  GroupChat get _chat {
    final GroupChat? local = _localChat;
    return (local != null && local.chatId == widget.chat.chatId)
        ? local
        : widget.chat;
  }

  String _nameOf(String agentId) {
    if (agentId == kMentionAllId) return tr('全体');
    for (final GroupChatMember m in _chat.members) {
      if (m.agentId == agentId) return m.displayName;
    }
    for (final GroupChatMember m in _chat.removedMembers) {
      if (m.agentId == agentId) return m.displayName;
    }
    return agentId;
  }

  /// 发送前显示的收件人数: @全体 按展开后的全体 Active 现成员计,
  /// @ 了就是被 @ 的人, 否则是全部 Active 现成员
  /// (非 Active 的 Hub 会标 skipped 并写明原因)。
  int get _recipientCount =>
      _mentions.contains(kMentionAllId) || _mentions.isEmpty
          ? _chat.members.where((GroupChatMember m) => m.isActiveAgent).length
          : _mentions.length;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _load());
  }

  @override
  void didUpdateWidget(GroupChatPane oldWidget) {
    super.didUpdateWidget(oldWidget);
    // 本地改名结果的作废 (单一作废点, 修法 (a) 追平清除):
    // - 换群, 或别处改名推回了不同名字: 作废, 以外层为准。
    // - 外层已追平本地新名 (widget.chat.name == _localChat.name): 作废,
    //   否则整对象遮蔽会把 members / pinnedAt / status 冻结在改名那一刻,
    //   之后同名的成员增减推送永远进不来 (@ 剪枝 / @ 候选 / 发送 targets /
    //   页头成员行全冻)。清掉后成员面以外层推回对象为准, 即正确收敛,
    //   哪怕推回的是同新名但成员较旧的对象。
    // - 竞态: 改名 A→B 后外层先推回改名前旧对象 (名字仍 A, 与本地 B 不同):
    //   不清, 标题保持本地新名不闪回旧名, 等外层追平 B 再清。
    if (oldWidget.chat.chatId != widget.chat.chatId ||
        (_localChat != null &&
            widget.chat.name != oldWidget.chat.name &&
            widget.chat.name != _localChat!.name) ||
        (_localChat != null && widget.chat.name == _localChat!.name)) {
      _localChat = null;
    }
    if (oldWidget.refreshTick != widget.refreshTick) _load();
    // 被移出的成员不能再被 @。
    final Set<String> ids =
        _chat.members.map((GroupChatMember m) => m.agentId).toSet();
    _mentions
        .removeWhere((String id) => id != kMentionAllId && !ids.contains(id));
  }

  @override
  void dispose() {
    _input.dispose();
    _search.dispose();
    _scroll.dispose();
    super.dispose();
  }

  void _scrollToBottom() {
    // 长列表 (#pbluyv): ListView 对屏外子项先估算 maxScrollExtent,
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

  Future<void> _load() => _loadCoalescer.run(_loadOnce);

  Future<void> _loadOnce(int generation) async {
    final String chatId = _chat.chatId;
    try {
      final ApiClient api = ref.read(apiClientProvider);
      final List<GroupTimelineEntry> entries =
          await api.getGroupTimeline(chatId, limit: _searching ? 500 : null);
      // 期间有更新请求或已切群: 本次快照已旧, 丢弃等补跑,
      // 不覆盖新数据。
      if (!mounted ||
          _chat.chatId != chatId ||
          !_loadCoalescer.isCurrent(generation)) {
        return;
      }
      setState(() {
        _entries = entries;
        _loading = false;
        _error = null;
        final List<GroupLocalSend> kept =
            reconcileGroupLocalSends(_localSends, entries);
        _localSends
          ..clear()
          ..addAll(kept);
      });
      _scrollToBottom();
      // 消息标记后到后补, 不挡时间线落屏与补跑 (旧 Hub 无此路由
      // 时保持现状); 过期代际的标记不覆盖新快照。
      unawaited(() async {
        try {
          final GroupMessageStates states =
              await api.getGroupMessageStates(chatId);
          if (!mounted ||
              _chat.chatId != chatId ||
              !_loadCoalescer.isCurrent(generation)) {
            return;
          }
          setState(() => _states = states);
        } catch (_) {
          // 旧 Hub 无 states 路由: 标记保持现状。
        }
      }());
    } catch (e) {
      if (!mounted ||
          _chat.chatId != chatId ||
          !_loadCoalescer.isCurrent(generation)) {
        return;
      }
      setState(() {
        _loading = false;
        _error = _errorText(e, tr('加载群消息失败, 请重试'));
      });
    }
  }

  Future<void> _pickMention() async {
    final List<GroupChatMember> choices = _chat.members
        .where((GroupChatMember m) => !_mentions.contains(m.agentId))
        .toList();
    final bool canPickAll = !_mentions.contains(kMentionAllId);
    if (choices.isEmpty && !canPickAll) return;
    final String? picked = await showDialog<String>(
      context: context,
      builder: (BuildContext ctx) => SimpleDialog(
        title: Text(tr('@ 选成员')),
        children: <Widget>[
          if (canPickAll)
            SimpleDialogOption(
              onPressed: () => Navigator.of(ctx).pop(kMentionAllId),
              child: Text(tr('@全体 (urgent 唤醒全员)')),
            ),
          for (final GroupChatMember m in choices)
            SimpleDialogOption(
              onPressed: () => Navigator.of(ctx).pop(m.agentId),
              child: AgentIdentityRow(
                name: m.displayName,
                product: m.product,
                vendor: widget.vendorFor(m.agentId) ?? m.product,
              ),
            ),
        ],
      ),
    );
    if (picked == null || !mounted) return;
    setState(() => _mentions.add(picked));
  }

  /// 在输入框末尾敲 "@" 时直接弹出选人, 选中后去掉这个 "@"。
  void _onInputChanged(String value) {
    if (value.endsWith('@')) {
      _input.text = value.substring(0, value.length - 1);
      _input.selection = TextSelection.collapsed(offset: _input.text.length);
      _pickMention();
    }
  }

  /// 点击发送立即本地上屏 (#pbluyv): 气泡同帧出现 (发送中) 并滚到底,
  /// 输入框与 @ 立即清空可继续打字; 投递在后台串行排队, Hub 确认转
  /// 已发送, 回声按 client key 对账撤气泡, 失败标失败可重试 (同键)。
  String _senderLabel(GroupTimelineEntry e) {
    if (e.isMessage) {
      if (e.isOwnMessage) return tr('我');
      return e.senderDisplayName.isEmpty
          ? _nameOf(e.senderAgentId)
          : e.senderDisplayName;
    }
    return e.displayName;
  }

  void _send() {
    final String raw = _input.text.trim();
    if (raw.isEmpty) return;
    final GroupTimelineEntry? quote = _quote;
    String text = raw;
    if (quote != null) {
      String excerpt = quote.text.replaceAll('\n', ' ').trim();
      if (excerpt.length > 80) excerpt = '${excerpt.substring(0, 80)}…';
      text = '> ${_senderLabel(quote)}: $excerpt\n$raw';
    }
    if (text.length > kGroupTextMaxLength) {
      _snack(context, trf('单条消息最多 {0} 字', <Object?>[kGroupTextMaxLength]));
      return;
    }
    final GroupLocalSend local = GroupLocalSend(
      localId: newDispatchKey(),
      text: text,
      mentions: List<String>.of(_mentions),
      replyTo: quote?.entryId,
    );
    setState(() {
      _localSends.add(local);
      _input.clear();
      _mentions.clear();
      _quote = null;
    });
    _scrollToBottom();
    _enqueueDeliver(local);
  }

  void _retryLocal(GroupLocalSend local) {
    if (local.state != LocalSendState.failed) return;
    setState(() {
      local.state = LocalSendState.sending;
      local.error = null;
    });
    _enqueueDeliver(local);
  }

  void _enqueueDeliver(GroupLocalSend local) {
    _sendChain = _sendChain.then((_) => _deliver(local));
  }

  Future<void> _deliver(GroupLocalSend local) async {
    try {
      final ApiClient api = ref.read(apiClientProvider);
      final GroupMessageSendResult result =
          await _withRetry<GroupMessageSendResult>(
        () => local.replyTo == null
            ? api.sendGroupMessage(
                _chat.chatId,
                text: local.text,
                mentions: local.mentions,
                clientIdempotencyKey: local.localId,
              )
            : api.sendGroupMessageWithReply(
                _chat.chatId,
                text: local.text,
                mentions: local.mentions,
                clientIdempotencyKey: local.localId,
                replyTo: local.replyTo!,
              ),
      );
      if (!mounted) return;
      local.serverGroupMessageId = result.groupMessageId;
      setState(() {
        local.state = LocalSendState.sent;
        local.error = null;
        // 回声可能已先到 (SSE 刷新): 立刻对账, 不等下一次加载。
        final List<GroupLocalSend> kept =
            reconcileGroupLocalSends(_localSends, _entries);
        _localSends
          ..clear()
          ..addAll(kept);
      });
      final List<GroupDelivery> skipped =
          result.deliveries.where((GroupDelivery d) => d.skipped).toList();
      if (skipped.isNotEmpty) {
        _snack(
            context,
            trf('未投递: {0}', <Object?>[
              skipped
                  .map((GroupDelivery d) =>
                      '${_nameOf(d.agentId)} (${d.reason ?? tr('不可投')})')
                  .join(listSeparator)
            ]));
      }
      // 回声拉取不进发送链: 链只串行 POST, 下一条立即发,
      // 不等 timeline 回来 (慢链路下曾排队数秒一直转圈)。
      unawaited(_load());
    } on ApiException catch (e) {
      // 失败回滚为失败气泡 (不消失、不双显): 错误写在气泡上, 点重试
      // 复用同 client key; 若其实已落 Hub, 回声对账会收走它。
      _markLocalFailed(local, _errorText(e, tr('发送失败, 请重试')));
    } catch (_) {
      _markLocalFailed(local, tr('发送失败, 请重试'));
    }
  }

  void _markLocalFailed(GroupLocalSend local, String message) {
    if (!mounted) return;
    setState(() {
      local.state = LocalSendState.failed;
      local.error = message;
    });
  }

  Future<void> _handoff(GroupTimelineEntry reply) async {
    final String? taskId = reply.taskId;
    if (taskId == null) return;
    final List<GroupChatMember> targets = _chat.members
        .where((GroupChatMember m) =>
            m.agentId != reply.agentId && m.isActiveAgent)
        .toList();
    if (targets.isEmpty) {
      _snack(context, tr('没有可转交的其他 Active 成员'));
      return;
    }
    final _HandoffChoice? choice = await showDialog<_HandoffChoice>(
      context: context,
      builder: (_) => _HandoffDialog(from: reply, targets: targets),
    );
    if (choice == null || !mounted) return;
    final String key = newDispatchKey();
    try {
      await _withRetry<Map<String, dynamic>>(
        () => ref.read(apiClientProvider).createGroupHandoff(
              _chat.chatId,
              fromTaskId: taskId,
              toAgentId: choice.agentId,
              note: choice.note,
              clientIdempotencyKey: key,
            ),
      );
      if (!mounted) return;
      _snack(context, trf('已转交给 {0}', <Object?>[_nameOf(choice.agentId)]));
      await _load();
    } catch (e) {
      if (mounted) _snack(context, _errorText(e, tr('转交失败, 请重试')));
    }
  }

  Future<void> _manualRefresh() async {
    if (_refreshing) return;
    setState(() => _refreshing = true);
    try {
      await _load();
    } finally {
      if (mounted) setState(() => _refreshing = false);
    }
  }

  /// 发文件: 上传共享文件库 -> 带 file_id 标记的群消息 (乐观气泡同渲染
  /// 文件卡)。上传成功但发消息失败时文件已在库里, 错误里带 file_id。
  Future<void> _sendFile() async {
    if (_uploading) return;
    final FilePickerResult? picked;
    try {
      picked = await FilePicker.platform
          .pickFiles(allowMultiple: false, withData: true);
    } catch (_) {
      if (mounted) _snack(context, tr('发文件失败: 无法打开文件选择'));
      return;
    }
    if (picked == null || picked.files.isEmpty || !mounted) return;
    final PlatformFile file = picked.files.single;
    const int maxBytes = 25 * 1024 * 1024;
    if (file.size > maxBytes) {
      _snack(
          context,
          trf('发文件失败: 文件超过 {0} 上限 ({1})', <Object?>[
            formatFileSize(maxBytes),
            formatFileSize(file.size),
          ]));
      return;
    }
    final Uint8List? bytes = file.bytes;
    if (bytes == null) {
      _snack(context, tr('发文件失败: 无法读取文件内容'));
      return;
    }
    setState(() => _uploading = true);
    try {
      final SharedFile saved =
          await ref.read(apiClientProvider).uploadSharedFile(
                name: file.name,
                bytes: bytes,
                contentType: uploadMimeFor(file.name),
              );
      if (!mounted) return;
      final String text = buildGroupFileMessage(
        name: saved.name.isEmpty ? file.name : saved.name,
        size: saved.size == 0 ? bytes.length : saved.size,
        fileId: saved.fileId,
        caption: _input.text,
      );
      if (text.length > kGroupTextMaxLength) {
        _snack(context,
            trf('文件已上传 (file_id={0}), 附言太长未发送', <Object?>[saved.fileId]));
        return;
      }
      final GroupLocalSend local = GroupLocalSend(
        localId: newDispatchKey(),
        text: text,
        mentions: List<String>.of(_mentions),
      );
      setState(() {
        _localSends.add(local);
        _input.clear();
        _mentions.clear();
      });
      _scrollToBottom();
      _enqueueDeliver(local);
    } catch (e) {
      if (mounted) {
        _snack(context, _errorText(e, tr('发文件失败, 请重试')));
      }
    } finally {
      if (mounted) setState(() => _uploading = false);
    }
  }

  Future<void> _previewSharedRef(GroupFileRef file) async {
    try {
      final Uint8List bytes =
          await ref.read(apiClientProvider).downloadSharedFile(file.fileId);
      if (!mounted) return;
      await showGroupFilePreview(context,
          name: file.name, bytes: bytes, contentType: uploadMimeFor(file.name));
    } catch (e) {
      if (mounted) {
        _snack(context, _errorText(e, tr('预览失败: 文件已删除或不存在')));
      }
    }
  }

  Future<void> _editEntry(GroupTimelineEntry entry) async {
    final String? mid = entry.groupMessageId;
    if (mid == null) return;
    final String? text = await showDialog<String>(
      context: context,
      builder: (_) => _EditGroupMessageDialog(initial: entry.text),
    );
    if (text == null || text.trim().isEmpty || !mounted) return;
    try {
      await ref
          .read(apiClientProvider)
          .editGroupMessage(_chat.chatId, mid, text);
      if (!mounted) return;
      _snack(context, tr('已编辑 (已投递的任务保留原文)'));
      await _load();
    } catch (e) {
      if (mounted) _snack(context, _errorText(e, tr('编辑失败, 请重试')));
    }
  }

  Future<void> _deleteEntry(GroupTimelineEntry entry, String mode) async {
    final String? mid = entry.groupMessageId;
    if (mid == null) return;
    final bool recall = mode == 'recall';
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(recall ? tr('撤回消息') : tr('删除消息')),
        content: Text(recall
            ? tr('撤回后群里只留一条"已撤回"标记; 已投递的任务保留原文。')
            : tr('删除后这条消息从群时间线消失; 已投递的任务保留原文。')),
        actions: <Widget>[
          TextButton(
              onPressed: () => Navigator.of(ctx).pop(false),
              child: Text(tr('取消'))),
          FilledButton(
              onPressed: () => Navigator.of(ctx).pop(true),
              child: Text(recall ? tr('撤回') : tr('删除'))),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    try {
      await ref
          .read(apiClientProvider)
          .deleteGroupMessage(_chat.chatId, mid, mode: mode);
      if (!mounted) return;
      _snack(context, recall ? tr('已撤回') : tr('已删除'));
      await _load();
    } catch (e) {
      if (mounted) {
        _snack(
            context, _errorText(e, recall ? tr('撤回失败, 请重试') : tr('删除失败, 请重试')));
      }
    }
  }

  Future<void> _togglePinEntry(GroupTimelineEntry entry) async {
    final bool pinned = _states.pinned.contains(entry.entryId);
    try {
      final ApiClient api = ref.read(apiClientProvider);
      if (pinned) {
        await api.unpinGroupMessage(_chat.chatId, entry.entryId);
      } else {
        await api.pinGroupMessage(_chat.chatId, entry.entryId);
      }
      if (!mounted) return;
      _snack(context, pinned ? tr('已取消 Pin') : tr('已 Pin 到群内'));
      await _load();
    } catch (e) {
      if (mounted) _snack(context, _errorText(e, tr('Pin 操作失败, 请重试')));
    }
  }

  void _onEntryAction(GroupTimelineEntry entry, String action) {
    switch (action) {
      case 'copy':
        Clipboard.setData(ClipboardData(text: entry.text));
        _snack(context, tr('已复制'));
      case 'quote':
        setState(() => _quote = entry);
      case 'edit':
        _editEntry(entry);
      case 'recall':
        _deleteEntry(entry, 'recall');
      case 'delete':
        _deleteEntry(entry, 'delete');
      case 'pin':
        _togglePinEntry(entry);
      case 'handoff':
        _handoff(entry);
    }
  }

  Future<void> _openInfo() async {
    await showDialog<void>(
      context: context,
      builder: (_) => GroupChatInfoDialog(
        chat: _chat,
        agents: widget.agents,
        vendorFor: widget.vendorFor,
      ),
    );
    widget.onChanged();
  }

  Future<void> _rename() async {
    final GroupChat? updated = await renameGroupChatFlow(context, ref, _chat);
    if (updated == null || !mounted) return;
    setState(() => _localChat = updated);
    widget.onChanged();
  }

  Future<void> _onHeaderMenu(String choice) async {
    if (choice == 'rename') {
      await _rename();
    } else if (choice == 'refresh') {
      await _manualRefresh();
    } else if (choice == 'search') {
      setState(() => _searching = true);
      await _load();
    } else if (choice == 'info') {
      await _openInfo();
    } else if (choice == 'delete') {
      final bool deleted = await deleteGroupChatFlow(context, ref, _chat);
      if (deleted) widget.onDeleted();
    }
  }

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    // delete 模式条目隐藏; recall 留墓碑; 搜索时只留命中。
    final List<GroupTimelineEntry> visible = _entries.where((e) {
      if (_states.deleted[e.entryId] == 'delete') return false;
      if (_searching && _searchQuery.trim().isNotEmpty) {
        return groupEntryMatches(e, _searchQuery, _nameOf);
      }
      return true;
    }).toList();
    final List<GroupTimelineEntry> pinnedEntries = _entries
        .where((e) =>
            _states.pinned.contains(e.entryId) &&
            _states.deleted[e.entryId] == null)
        .toList();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        Padding(
          padding: const EdgeInsets.all(AppSpacing.md),
          child: Row(
            children: <Widget>[
              const GroupAvatar(size: 40),
              const SizedBox(width: AppSpacing.md),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Row(
                      children: <Widget>[
                        Flexible(
                          child: Text(_chat.name,
                              key: const Key('group-header-name'),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: theme.textTheme.titleMedium),
                        ),
                        IconButton(
                          key: const Key('group-rename-button'),
                          tooltip: tr('改名'),
                          visualDensity: VisualDensity.compact,
                          icon: const Icon(Icons.edit_outlined, size: 16),
                          onPressed: _rename,
                        ),
                      ],
                    ),
                    Text(
                      trf('{0} 个成员 · ', <Object?>[_chat.members.length]) +
                          '${_chat.members.map((GroupChatMember m) => m.displayName).join(listSeparator)}',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.labelMedium,
                    ),
                  ],
                ),
              ),
              if (widget.fallbackPolling)
                Padding(
                  padding: const EdgeInsets.only(right: AppSpacing.sm),
                  child: Text(tr('离线-轮询中'), style: theme.textTheme.labelMedium),
                ),
              IconButton(
                key: const Key('group-search-button'),
                tooltip: tr('搜索消息'),
                icon: const Icon(Icons.search),
                onPressed: () {
                  setState(() => _searching = !_searching);
                  if (_searching) _load();
                },
              ),
              IconButton(
                key: const Key('group-refresh-button'),
                tooltip: tr('手动刷新'),
                icon: _refreshing
                    ? const SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(strokeWidth: 2))
                    : const Icon(Icons.refresh),
                onPressed: _refreshing ? null : _manualRefresh,
              ),
              PopupMenuButton<String>(
                tooltip: tr('更多'),
                icon: const Icon(Icons.more_horiz),
                onSelected: _onHeaderMenu,
                itemBuilder: (_) => <PopupMenuEntry<String>>[
                  PopupMenuItem<String>(
                      key: const Key('group-menu-rename'),
                      value: 'rename',
                      child: Text(tr('改名'))),
                  PopupMenuItem<String>(
                      value: 'refresh', child: Text(tr('手动刷新'))),
                  PopupMenuItem<String>(
                      value: 'search', child: Text(tr('搜索消息'))),
                  PopupMenuItem<String>(value: 'info', child: Text(tr('群聊信息'))),
                  PopupMenuItem<String>(
                      value: 'delete', child: Text(tr('删除群聊'))),
                ],
              ),
            ],
          ),
        ),
        const Divider(),
        if (_searching)
          Padding(
            padding: const EdgeInsets.fromLTRB(
                AppSpacing.md, AppSpacing.xs, AppSpacing.md, AppSpacing.xs),
            child: Row(
              children: <Widget>[
                Expanded(
                  child: TextField(
                    key: const Key('group-message-search'),
                    controller: _search,
                    autofocus: true,
                    decoration: InputDecoration(
                      isDense: true,
                      prefixIcon: const Icon(Icons.search, size: 18),
                      hintText: tr('搜索本群消息 (正文 / 发送者)'),
                    ),
                    onChanged: (String v) => setState(() => _searchQuery = v),
                  ),
                ),
                const SizedBox(width: AppSpacing.sm),
                Text(
                    trf('{0} 条匹配', <Object?>[
                      _searchQuery.trim().isEmpty
                          ? _entries.length
                          : visible.length
                    ]),
                    style: theme.textTheme.labelMedium),
                IconButton(
                  tooltip: tr('关闭搜索'),
                  icon: const Icon(Icons.close, size: 18),
                  onPressed: () => setState(() {
                    _searching = false;
                    _search.clear();
                    _searchQuery = '';
                  }),
                ),
              ],
            ),
          ),
        if (pinnedEntries.isNotEmpty)
          Container(
            key: const Key('group-pinned-bar'),
            padding: const EdgeInsets.fromLTRB(
                AppSpacing.md, AppSpacing.xs, AppSpacing.md, AppSpacing.xs),
            color: AppColors.accentMuted,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                for (final GroupTimelineEntry e in pinnedEntries)
                  InkWell(
                    onTap: () => _togglePinEntry(e),
                    child: Row(
                      children: <Widget>[
                        const Icon(Icons.push_pin,
                            size: 14, color: AppColors.accent),
                        const SizedBox(width: AppSpacing.xs),
                        Expanded(
                          child: Text(
                            '${_senderLabel(e)}: ${e.text.replaceAll('\n', ' ')}',
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: theme.textTheme.labelMedium,
                          ),
                        ),
                        Text(tr('点按取消 Pin'),
                            style: theme.textTheme.labelMedium),
                      ],
                    ),
                  ),
              ],
            ),
          ),
        Expanded(
          child: _loading && _entries.isEmpty && _localSends.isEmpty
              ? const Center(child: CircularProgressIndicator())
              : (_error != null && _entries.isEmpty && _localSends.isEmpty)
                  ? Center(child: Text(_error!))
                  : visible.isEmpty && _localSends.isEmpty
                      ? Center(
                          child: Text(
                              _searching && _searchQuery.trim().isNotEmpty
                                  ? tr('没有匹配的消息')
                                  : tr('还没有消息, 发一条给全员或 @ 某个成员'),
                              style: theme.textTheme.labelMedium))
                      : ListView(
                          key: const Key('group-message-list'),
                          controller: _scroll,
                          padding: const EdgeInsets.all(AppSpacing.md),
                          children: <Widget>[
                            for (final List<GroupTimelineEntry> run
                                in groupAckRuns(visible))
                              if (run.first.isAck)
                                _GroupAckStatusLine(run: run, nameOf: _nameOf)
                              else
                                _GroupEntryView(
                                  entry: run.first,
                                  nameOf: _nameOf,
                                  vendorFor: widget.vendorFor,
                                  isEdited: _states.edited
                                      .containsKey(run.first.entryId),
                                  isPinned: _states.pinned
                                      .contains(run.first.entryId),
                                  deletedMode:
                                      _states.deleted[run.first.entryId],
                                  onAction: (String a) =>
                                      _onEntryAction(run.first, a),
                                  onFileTap: _previewSharedRef,
                                ),
                            for (final GroupLocalSend local in _localSends)
                              _GroupLocalSendBubble(
                                key: ValueKey<String>(local.localId),
                                local: local,
                                nameOf: _nameOf,
                                onRetry: () => _retryLocal(local),
                              ),
                          ],
                        ),
        ),
        const Divider(),
        if (_quote != null)
          Padding(
            padding: const EdgeInsets.fromLTRB(
                AppSpacing.md, AppSpacing.xs, AppSpacing.md, 0),
            child: InputChip(
              key: const Key('group-quote-chip'),
              avatar: const Icon(Icons.format_quote, size: 16),
              label: Text(
                trf('引用 {0}: {1}', <Object?>[
                  _senderLabel(_quote!),
                  _quote!.text.replaceAll('\n', ' '),
                ]),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
              onDeleted: () => setState(() => _quote = null),
            ),
          ),
        if (_mentions.isNotEmpty)
          Padding(
            padding: const EdgeInsets.fromLTRB(
                AppSpacing.md, AppSpacing.xs, AppSpacing.md, 0),
            child: Wrap(
              spacing: AppSpacing.xs,
              runSpacing: AppSpacing.xs,
              children: <Widget>[
                for (final String id in _mentions)
                  InputChip(
                    label: Text('@${_nameOf(id)}'),
                    onDeleted: () => setState(() => _mentions.remove(id)),
                  ),
              ],
            ),
          ),
        Padding(
          padding: const EdgeInsets.fromLTRB(
              AppSpacing.md, AppSpacing.xs, AppSpacing.md, 0),
          child: Text(trf('将投递给 {0} 个成员', <Object?>[_recipientCount]),
              style: theme.textTheme.labelMedium),
        ),
        Padding(
          padding: const EdgeInsets.all(AppSpacing.sm),
          child: Row(
            children: <Widget>[
              IconButton(
                tooltip: tr('@ 选成员'),
                onPressed: _pickMention,
                icon: const Icon(Icons.alternate_email),
              ),
              IconButton(
                key: const Key('group-attach-button'),
                tooltip: tr('发文件'),
                onPressed: _uploading ? null : _sendFile,
                icon: _uploading
                    ? const SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(strokeWidth: 2))
                    : const Icon(Icons.attach_file),
              ),
              Expanded(
                child: TextField(
                  controller: _input,
                  minLines: 1,
                  maxLines: 4,
                  decoration: InputDecoration(
                    isDense: true,
                    hintText: trf('发到「{0}」, 输入 @ 选成员', <Object?>[_chat.name]),
                  ),
                  onChanged: _onInputChanged,
                  onSubmitted: (_) => _send(),
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              FilledButton(
                onPressed: _send,
                child: Text(tr('发送')),
              ),
            ],
          ),
        ),
      ],
    );
  }
}
