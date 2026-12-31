part of 'agents_page.dart';

mixin _AgentsContactsMixin on _AgentsPageStateCore {
  Widget _buildContacts(
    BuildContext context,
    Agent? slot, {
    required bool boardOpen,
    required VoidCallback onToggleBoard,
  }) {
    final ThemeData theme = Theme.of(context);
    final bool compact = GlassScope.of(context).compact;
    final List<Agent> list = _listAgents;
    final List<GroupChat> chats = _listGroupChats;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        Padding(
          padding: const EdgeInsets.fromLTRB(
              AppSpacing.md, AppSpacing.md, AppSpacing.md, AppSpacing.xs),
          child: _buildSearchRow(context),
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(
              AppSpacing.md, AppSpacing.xs, AppSpacing.md, AppSpacing.xs),
          child: _MainSlot(
            agent: slot,
            hasMembers: _members.isNotEmpty,
            slotId: _mainSlotId,
            vendor: slot == null ? null : _vendorFor(slot.agentId),
            role: slot == null ? '' : _roleFor(slot),
            state: slot == null ? null : _stateOf(slot),
            selected: slot != null &&
                _openChatId == null &&
                _openAgentId == slot.agentId,
            onTap: slot == null
                ? () => _openRegister(initialName: _mainSlotId)
                : () => _openAgent(slot.agentId),
            onEdit: slot == null ? null : () => _openEditMember(slot),
            onCancelConnection:
                slot != null && canCancelAgentConnection(slot)
                    ? () => _cancelConnectionMember(slot)
                    : null,
            // #bs6lfl: 主聊卡片右键与下方 agent 卡片一致, 同走成员菜单。
            onSecondaryTapDown: slot == null
                ? null
                : (TapDownDetails d) => _showMemberMenu(slot, d.globalPosition),
          ),
        ),
        // 计数行合并 (muse 2026-12-26): 计数 + 排序小下拉 +
        // 看板开关同一行, 排序不再独占一行。
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md),
          child: Row(
            children: <Widget>[
              Expanded(
                child: Tooltip(
                  message: _summaryText,
                  child: Text(
                    _summaryText,
                    key: const Key('agent-count-summary'),
                    maxLines: 1,
                    softWrap: false,
                    overflow: TextOverflow.ellipsis,
                    style: theme.textTheme.labelMedium,
                  ),
                ),
              ),
              IconButton(
                key: const Key('agents-manual-refresh'),
                tooltip: tr('手动刷新'),
                iconSize: 18,
                visualDensity: VisualDensity.compact,
                padding: EdgeInsets.zero,
                constraints: const BoxConstraints(minWidth: 28, minHeight: 28),
                onPressed: () async {
                  ref.read(apiClientProvider).invalidateGetCache();
                  await _refresh();
                  _snack(tr('已刷新'));
                },
                icon: const Icon(Icons.refresh),
              ),
              PopupMenuButton<String>(
                key: const Key('agents-status-filter'),
                tooltip: tr('状态筛选'),
                padding: EdgeInsets.zero,
                icon: Icon(
                  _statusFilter == null
                      ? Icons.filter_list
                      : Icons.filter_list_alt,
                  size: 18,
                  color: _statusFilter == null ? null : AppColors.accent,
                ),
                onSelected: (String v) {
                  setState(() {
                    if (v == 'all') {
                      _statusFilter = null;
                    } else if (v == 'archived') {
                      _showArchived = !_showArchived;
                    } else if (v == 'clear') {
                      _statusFilter = null;
                      _onlyUnread = false;
                      _query = '';
                      _searchController.clear();
                    } else {
                      _statusFilter = AgentState.values
                          .firstWhere((AgentState s) => s.name == v);
                    }
                  });
                },
                itemBuilder: (_) => <PopupMenuEntry<String>>[
                  CheckedPopupMenuItem<String>(
                      value: 'all',
                      checked: _statusFilter == null,
                      child: Text(tr('全部状态'))),
                  for (final AgentState s in AgentState.values)
                    CheckedPopupMenuItem<String>(
                        value: s.name,
                        checked: _statusFilter == s,
                        child: Text(agentStateLabel(s))),
                  const PopupMenuDivider(),
                  CheckedPopupMenuItem<String>(
                      value: 'archived',
                      checked: _showArchived,
                      child: Text(
                          trf('显示归档 ({0})', <Object?>[_archivedIds.length]))),
                  PopupMenuItem<String>(
                      value: 'clear', child: Text(tr('清除筛选'))),
                ],
              ),
              IconButton(
                key: const Key('agents-batch-toggle'),
                tooltip: _batchMode ? tr('退出批量选择') : tr('批量选择'),
                iconSize: 18,
                visualDensity: VisualDensity.compact,
                padding: EdgeInsets.zero,
                constraints: const BoxConstraints(minWidth: 28, minHeight: 28),
                color: _batchMode ? AppColors.accent : null,
                onPressed: () => setState(() {
                  _batchMode = !_batchMode;
                  if (!_batchMode) _batchSelected.clear();
                }),
                icon: const Icon(Icons.checklist),
              ),
              AgentSortSelector(
                mode: _sortMode,
                onChanged: _setSortMode,
              ),
              IconButton(
                key: const Key('toggle-global-board-button'),
                tooltip: boardOpen ? tr('收起全局看板') : tr('展开全局看板'),
                iconSize: 18,
                visualDensity: VisualDensity.compact,
                padding: EdgeInsets.zero,
                constraints: const BoxConstraints(minWidth: 28, minHeight: 28),
                color: boardOpen ? AppColors.accent : null,
                onPressed: onToggleBoard,
                icon: Icon(
                    boardOpen ? Icons.dashboard : Icons.dashboard_outlined),
              ),
            ],
          ),
        ),
        // 主人 2026-12-29: 心跳表与成员状态栏重复, 合并删除;
        // 状态灯 + 成员行心跳时间即全部信息, 数据保留给状态判定。
        if (_fallbackPolling)
          Padding(
            padding: const EdgeInsets.fromLTRB(
                AppSpacing.md, AppSpacing.xs, AppSpacing.md, 0),
            child: Text(tr('离线-轮询中'), style: theme.textTheme.labelMedium),
          ),
        if (_error != null)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md),
            child: Row(
              children: <Widget>[
                Expanded(
                  child: Tooltip(
                    message: _error!,
                    child: Text(
                      _error!,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.labelMedium
                          ?.copyWith(color: theme.colorScheme.error),
                    ),
                  ),
                ),
                Magnet(
                  child: InkWell(
                    borderRadius: BorderRadius.circular(AppRadius.small),
                    onTap: () => _refresh(showSpinner: true),
                    child: LiquidMetalSurface(
                      borderRadius: AppRadius.small,
                      child: Padding(
                        padding: const EdgeInsets.symmetric(
                            horizontal: 14, vertical: 6),
                        child: ShinyText(tr('重试'),
                            style: theme.textTheme.labelMedium?.copyWith(
                                color: Colors.white,
                                fontWeight: FontWeight.w600)),
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
        if (_batchMode)
          Padding(
            padding: const EdgeInsets.fromLTRB(
                AppSpacing.md, 0, AppSpacing.md, AppSpacing.xs),
            child: Wrap(
              spacing: AppSpacing.xs,
              runSpacing: AppSpacing.xs,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: <Widget>[
                Text(trf('已选 {0}', <Object?>[_batchSelected.length]),
                    style: theme.textTheme.labelMedium),
                TextButton(
                  onPressed: () => setState(() =>
                      _batchSelected.addAll(list.map((Agent a) => a.agentId))),
                  child: Text(tr('全选当前')),
                ),
                TextButton(
                  onPressed: () => setState(() => _batchSelected.clear()),
                  child: Text(tr('清空')),
                ),
                for (final (String, String) act in <(String, String)>[
                  ('read', tr('标已读')),
                  ('pin', tr('置顶')),
                  ('nudge', tr('催办')),
                  ('code', tr('重发连接码')),
                  ('archive', tr('归档')),
                  ('delete', tr('删除')),
                ])
                  OutlinedButton(
                    key: Key('agents-batch-${act.$1}'),
                    onPressed: _batchSelected.isEmpty
                        ? null
                        : () => _batchAction(act.$1),
                    style: OutlinedButton.styleFrom(
                        visualDensity: VisualDensity.compact),
                    child: Text(act.$2),
                  ),
              ],
            ),
          ),
        Expanded(
          child: _loading && _agents.isEmpty
              ? const Center(child: CircularProgressIndicator())
              : ListView(
                  padding:
                      const EdgeInsets.symmetric(horizontal: AppSpacing.sm),
                  children: <Widget>[
                    // 群聊分区在"成员"上方 (§5), 置顶在前 (Hub 已排序)。
                    if (chats.isNotEmpty) ...<Widget>[
                      _SectionLabel(tr('群聊')),
                      for (final GroupChat g in chats)
                        GroupChatRow(
                          chat: g,
                          selected: g.chatId == _openChatId,
                          compact: compact,
                          onTap: () => _openGroup(g.chatId),
                          onMenu: (Offset p) => _showGroupMenu(g, p),
                        ),
                      _SectionLabel(tr('成员')),
                    ],
                    if (_members.isEmpty && chats.isEmpty && _query.isEmpty)
                      // 空状态: 一个真实 agent 都没连接时说清楚, 不拿
                      // Hub 预置种子冒充成员。
                      Padding(
                        padding: const EdgeInsets.all(AppSpacing.lg),
                        child: Column(
                          children: <Widget>[
                            Text(
                              tr('还没有连接 agent'),
                              textAlign: TextAlign.center,
                              style: theme.textTheme.titleMedium,
                            ),
                            const SizedBox(height: AppSpacing.sm),
                            Text(
                              tr('连接你的第一个 agent 后, 它会出现在这里, ') +
                              tr('你就可以给它派任务了。'),
                              textAlign: TextAlign.center,
                              style: theme.textTheme.labelMedium,
                            ),
                            const SizedBox(height: AppSpacing.md),
                            FilledButton.icon(
                              onPressed: _openRegister,
                              icon: const Icon(Icons.add, size: 18),
                              label: Text(tr('添加成员')),
                            ),
                          ],
                        ),
                      )
                    else if (list.isEmpty)
                      Padding(
                        padding: const EdgeInsets.all(AppSpacing.lg),
                        child: Column(
                          children: <Widget>[
                            Text(
                              _query.isEmpty && _statusFilter == null
                                  ? tr('暂无其他成员')
                                  : tr('没有匹配的成员'),
                          textAlign: TextAlign.center,
                          style: theme.textTheme.labelMedium,
                        ),
                            if (_query.isNotEmpty ||
                                _statusFilter != null ||
                                _onlyUnread)
                              TextButton(
                                key: const Key('agents-clear-filters'),
                                onPressed: () => setState(() {
                                  _query = '';
                                  _searchController.clear();
                                  _statusFilter = null;
                                  _onlyUnread = false;
                                }),
                                child: Text(tr('清除筛选')),
                              ),
                          ],
                        ),
                      ),
                    // 拖动排序 (#yta086): 只有手动模式可拖; 搜索过滤
                    // 时是子集不给拖 (落位语义不清), 状态/连接时间
                    // 模式禁拖; 整卡拖, 无六个点手柄 (#j7xnag)。
                    if (!_batchMode &&
                        _pinnedIds.isEmpty &&
                        _statusFilter == null &&
                        canReorderAgents(
                        mode: _sortMode,
                        query: _query,
                        onlyUnread: _onlyUnread,
                        count: list.length))
                      ReorderableListView.builder(
                        shrinkWrap: true,
                        physics: const NeverScrollableScrollPhysics(),
                        buildDefaultDragHandles: false,
                        proxyDecorator: (Widget child, int index,
                                Animation<double> animation) =>
                            memberReorderProxyDecorator(
                          child,
                          index,
                          animation,
                          reduceMotion: GlassScope.of(context).reduceMotion,
                        ),
                        itemCount: list.length,
                        onReorder: (int oldIndex, int newIndex) => unawaited(
                                _onReorderMembers(list, oldIndex, newIndex)),
                        itemBuilder: (BuildContext context, int index) {
                          final Agent a = list[index];
                          return StaggerIn(
                            key: ValueKey<String>('stagger-${a.agentId}'),
                            index: index,
                            // 整卡即拖 (主人 2026-12-27: 不只手柄/
                            // 长按); 普通点击仍走 _MemberRow 的
                            // onTap 选中, 拖动跟随+落位动画由
                            // ReorderableListView + proxyDecorator
                            // 给, 顺序存 Hub 持久化。非手动模式
                            // 不进此分支, 不触发排序。
                            child: ReorderableDragStartListener(
                              index: index,
                              child: _MemberRow(
                            key: ValueKey<String>(a.agentId),
                            agent: a,
                            vendor: _vendorFor(a.agentId),
                            role: _roleFor(a),
                            state: _stateOf(a),
                            statusLine: _statusLine(a),
                            load: _loadOf(a),
                            unread: _unreadOf(a.agentId),
                            highPriority: _highPriorityOf(a.agentId),
                            selected: a.agentId == _openAgentId,
                            compact: compact,
                            onTap: () => _openAgent(a.agentId),
                            onEdit: () => _openEditMember(a),
                            onCancelConnection: canCancelAgentConnection(a)
                                ? () => _cancelConnectionMember(a)
                                : null,
                            draggable: true,
                                pinned: _pinnedIds.contains(a.agentId),
                                archived: _archivedIds.contains(a.agentId),
                                batchMode: _batchMode,
                                batchChecked:
                                    _batchSelected.contains(a.agentId),
                                onBatchToggle: () => setState(() {
                                  if (!_batchSelected.remove(a.agentId)) {
                                    _batchSelected.add(a.agentId);
                                  }
                                }),
                                onConnect: _isConnected(a)
                                    ? null
                                    : () => _reconnectNonActive(a),
                            onSecondaryTapDown: (TapDownDetails d) =>
                                _showMemberMenu(a, d.globalPosition),
                              ),
                            ),
                          );
                        },
                      )
                    else
                      for (final Agent a in list)
                        _MemberRow(
                          agent: a,
                          vendor: _vendorFor(a.agentId),
                          role: _roleFor(a),
                          state: _stateOf(a),
                          statusLine: _statusLine(a),
                          load: _loadOf(a),
                          unread: _unreadOf(a.agentId),
                          highPriority: _highPriorityOf(a.agentId),
                          selected: a.agentId == _openAgentId,
                          compact: compact,
                          onTap: () => _openAgent(a.agentId),
                          onEdit: () => _openEditMember(a),
                          onCancelConnection: canCancelAgentConnection(a)
                              ? () => _cancelConnectionMember(a)
                              : null,
                          pinned: _pinnedIds.contains(a.agentId),
                          archived: _archivedIds.contains(a.agentId),
                          batchMode: _batchMode,
                          batchChecked: _batchSelected.contains(a.agentId),
                          onBatchToggle: () => setState(() {
                            if (!_batchSelected.remove(a.agentId)) {
                              _batchSelected.add(a.agentId);
                            }
                          }),
                          onConnect: _isConnected(a)
                              ? null
                              : () => _reconnectNonActive(a),
                          onSecondaryTapDown: (TapDownDetails d) =>
                              _showMemberMenu(a, d.globalPosition),
                        ),
                    // 可连接的 agent 入口 (主人 2026-12-22): 默认
                    // 收起只留一个入口, 点开才按厂商列出, 点行走
                    // 各自接入指引; 已连接的照常是上面的成员行。
                    // 搜索有命中时自动展开, 不藏搜索结果。
                    ..._connectableSection(compact),
                    // 空状态里已有添加成员按钮, 底部入口只在有成员时显示。
                    if (_members.isNotEmpty || chats.isNotEmpty)
                      PressScale(
                        onTap: _openRegister,
                        child: Padding(
                          padding: EdgeInsets.all(AppSpacing.md),
                          child: Row(
                            children: <Widget>[
                              Icon(Icons.add,
                                  size: 18, color: AppColors.accent),
                              SizedBox(width: AppSpacing.sm),
                              Text(tr('添加成员'),
                                  style: TextStyle(color: AppColors.accent)),
                            ],
                          ),
                        ),
                      ),
                  ],
                ),
        ),
      ],
    );
  }
}
