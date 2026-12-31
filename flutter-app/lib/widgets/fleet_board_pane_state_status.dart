part of 'fleet_board_pane.dart';

mixin _FleetBoardPaneStatusMixin on _FleetBoardPaneStateCore {
  Widget _statusBar(BuildContext context, FleetBoardViews views) {
    final FleetBoard board = widget.board;
    final FleetFieldState namedState = board.fieldState('named_acks');
    final String namedText;
    if (namedState == FleetFieldState.missing) {
      namedText = tr('未回 未知 (Hub 版本过旧)');
    } else if (namedState == FleetFieldState.bad &&
        !widget.retainedFields.contains('named_acks')) {
      namedText = tr('未回 数据异常');
    } else {
      final int count = board.namedAcksOpen ?? 0;
      final int? oldest = board.namedAcksOldestSeconds;
      final String oldestText = (count > 0 && oldest != null)
          ? trf(', 最老 {0}', <Object?>[
              fleetWaitingText(
                widget.now.subtract(Duration(seconds: oldest)),
                widget.now,
              )
            ])
          : '';
      namedText = trf('未回 {0}{1}{2}', <Object?>[
        count,
        oldestText,
        namedState == FleetFieldState.bad ? '•' : '',
      ]);
    }
    return Wrap(
      spacing: AppSpacing.sm,
      runSpacing: AppSpacing.xs,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: <Widget>[
        Tooltip(
          message: (widget.onOpenNamedAcks == null &&
                  widget.namedAcksLoader == null)
              ? tr('页面未接未回清单通道')
              : tr('点开未回清单, 可催办/取消'),
          child: ActionChip(
            key: const ValueKey<String>('fleet-named-acks-chip'),
            avatar: const Icon(Icons.mark_email_unread_outlined, size: 16),
            label: Text(namedText),
            onPressed: widget.onOpenNamedAcks ??
                (widget.namedAcksLoader == null
                    ? null
                    : () => showFleetNamedAcksSheet(
                          context,
                          loader: widget.namedAcksLoader!,
                          expectedCount: board.namedAcksOpen,
                          now: widget.now,
                          onVoid: widget.onVoidNamedAck,
                          onUrge: widget.onUrgeNamedAck,
                        )),
          ),
        ),
        ActionChip(
          label: Text(trf(
              '待主人决定 {0}', <Object?>[_badgeText(FleetBoardView.owner, views)])),
          onPressed: () => _select(FleetBoardView.owner),
        ),
        ActionChip(
          label: Text(trf('已完成 {0}', <Object?>[views.done.length])),
          onPressed: () =>
              _showReadOnlyList(context, tr('已完成'), _filtered(views.done)),
        ),
        ActionChip(
          label: Text(trf('已取消 {0}', <Object?>[views.voided.length])),
          onPressed: () =>
              _showReadOnlyList(context, tr('已取消'), _filtered(views.voided)),
        ),
        if (widget.stale)
          Chip(
            avatar: const Icon(Icons.cloud_off_outlined, size: 16),
            label: Text(tr('等验收的任务没拉到, 可能还有待处理事项')),
          ),
        // B-2: action_cards 单区 stale 点渲染在状态条。
        if (widget.staleFields.contains('action_cards') ||
            board.fieldState('action_cards') == FleetFieldState.bad)
          Chip(
            key: const ValueKey<String>('fleet-stale-action-cards'),
            avatar: const Icon(Icons.cloud_off_outlined, size: 16),
            label: Text('${tr('动作卡数据没拉到最新')}•'),
          ),
        if (!widget.clockCalibrated)
          Chip(
            avatar: const Icon(Icons.schedule_outlined, size: 16),
            label: Text(tr('时钟未校准')),
          ),
      ],
    );
  }

  void _showReadOnlyList(
      BuildContext context, String title, List<FleetTask> tasks) {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      builder: (BuildContext sheetContext) => SafeArea(
        child: SizedBox(
          height: MediaQuery.of(sheetContext).size.height * 0.6,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Padding(
                padding: const EdgeInsets.all(AppSpacing.md),
                child: Row(children: <Widget>[
                  Expanded(
                    child: Text(
                        trf('{0} ({1})', <Object?>[title, tasks.length]),
                        style:
                            Theme.of(sheetContext).textTheme.titleMedium),
                  ),
                  IconButton(
                    key: const Key('fleet-sheet-close-readonly'),
                    icon: const Icon(Icons.close),
                    tooltip: tr('关闭'),
                    onPressed: () => Navigator.of(sheetContext).pop(),
                  ),
                ]),
              ),
              Expanded(
                child: tasks.isEmpty
                    ? Center(child: Text(tr('暂无')))
                    : ListView.builder(
                        itemCount: tasks.length,
                        itemBuilder: (BuildContext c, int i) => ListTile(
                          key: ValueKey<String>(
                              'fleet-terminal-${tasks[i].taskId}'),
                          title: Text(tasks[i].title.isEmpty
                              ? tasks[i].taskId
                              : tasks[i].title),
                          subtitle: Text(tasks[i].taskId),
                          trailing: const Icon(Icons.chevron_right),
                          onTap: () => showFleetTaskDetail(
                            c,
                            task: tasks[i],
                            board: widget.board,
                            now: widget.now,
                            onOpenHubTask: widget.onOpenHubTask,
                            actions: _cardActions(context, tasks[i]),
                          ),
                        ),
                      ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _presenceStrip(BuildContext context) {
    final FleetBoard board = widget.board;
    final FleetFieldState state = board.fieldState('presence');
    if (state == FleetFieldState.missing) {
      return Text(tr('在场状态未知 (Hub 版本过旧)'),
          style: Theme.of(context).textTheme.bodySmall);
    }
    if (state == FleetFieldState.bad &&
        !widget.retainedFields.contains('presence')) {
      return Text(tr('在场状态数据异常'), style: Theme.of(context).textTheme.bodySmall);
    }
    final List<FleetPresenceEntry> all = <FleetPresenceEntry>[
      ...board.presenceCore,
      ...board.presenceOthers,
    ];
    if (all.isEmpty) {
      return Text(tr('暂无在场数据'), style: Theme.of(context).textTheme.bodySmall);
    }
    // core 六人固定序加 others 全显 (Wrap 不横滑藏人, B5)。
    return Wrap(
      spacing: AppSpacing.sm,
      runSpacing: AppSpacing.xs,
      children: <Widget>[
        for (final FleetPresenceEntry e in all)
          ActionChip(
            key: ValueKey<String>('fleet-presence-${e.agentId}'),
            avatar:
                Icon(Icons.circle, size: 10, color: _presenceColor(e.state)),
            label: Text(
              '${e.name.isEmpty ? e.agentId : e.name} '
              '${fleetPresenceLabel(e.state)} · '
              '${e.at == null ? tr('从未上报') : fleetRelativeText(e.at!, widget.now)}',
            ),
            onPressed: () => widget.onOpenMember != null
                ? widget.onOpenMember!(e)
                : _showMemberSheet(context, e),
          ),
      ],
    );
  }

  Color _presenceColor(String state) => switch (state) {
        'working' || 'idle' => Colors.green,
        'blocked' => Colors.amber,
        'lost' || 'not_connected' => Colors.red,
        _ => Colors.grey,
      };

  void _showMemberSheet(BuildContext context, FleetPresenceEntry e) {
    final List<FleetTask> mine = widget.board.tasks
        .where((FleetTask t) =>
            t.holder == e.agentId ||
            t.assignee == e.agentId ||
            t.dispatcher == e.agentId ||
            t.reviewer == e.agentId)
        .toList();
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      builder: (BuildContext sheetContext) => SafeArea(
        child: SizedBox(
          height: MediaQuery.of(sheetContext).size.height * 0.6,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Padding(
                padding: const EdgeInsets.all(AppSpacing.md),
                child: Row(children: <Widget>[
                  Expanded(
                    child: Text(
                      trf('成员 {0} · {1}', <Object?>[
                        e.name.isEmpty ? e.agentId : e.name,
                        fleetPresenceLabel(e.state),
                      ]),
                      style: Theme.of(sheetContext).textTheme.titleMedium,
                    ),
                  ),
                  IconButton(
                    icon: const Icon(Icons.close),
                    tooltip: tr('关闭'),
                    onPressed: () => Navigator.of(sheetContext).pop(),
                  ),
                ]),
              ),
              Expanded(
                child: mine.isEmpty
                    ? Center(child: Text(tr('暂无相关卡')))
                    : ListView.builder(
                        itemCount: mine.length,
                        itemBuilder: (BuildContext c, int i) => ListTile(
                          title: Text(mine[i].title.isEmpty
                              ? mine[i].taskId
                              : mine[i].title),
                          subtitle: Text(trf('{0} · {1} · 持有人 {2}',
                              <Object?>[
                                mine[i].taskId,
                                mine[i].statusLabel ??
                                    fleetTaskStatusLabel(mine[i].status),
                                mine[i].holder ?? '-',
                              ])),
                          onTap: () => showFleetTaskDetail(
                            c,
                            task: mine[i],
                            board: widget.board,
                            now: widget.now,
                            onOpenHubTask: widget.onOpenHubTask,
                            actions: _cardActions(context, mine[i]),
                          ),
                        ),
                      ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
