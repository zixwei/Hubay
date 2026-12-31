part of 'fleet_board_pane.dart';

/// 舰队任务卡 (五视图共用): holder/attempt/租约/心跳/category/
/// 交接/结论标齐; 点卡开详情抽屉 (snapshot/events/attempts)。
class FleetTaskCard extends StatelessWidget {
  const FleetTaskCard({
    super.key,
    required this.task,
    required this.board,
    required this.now,
    this.extraMark,
    this.reviewing = false,
    this.onReview,
    this.onOpenHubTask,
    this.actions = const <Widget>[],
    this.selecting = false,
    this.selected = false,
    this.onToggleSelect,
  });

  final FleetTask task;
  final FleetBoard board;
  final DateTime now;
  final String? extraMark;
  final bool reviewing;
  final void Function(FleetTask task, bool accept)? onReview;
  final void Function(String hubTaskId)? onOpenHubTask;

  /// 状态动作按钮组 (领取/终止/改派/催办等, 由 FleetBoardPane 按
  /// 状态组装; 无通道时为禁用+tooltip, 不做假按钮)。
  final List<Widget> actions;
  final bool selecting;
  final bool selected;
  final void Function(bool? value)? onToggleSelect;

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final FleetHeartbeat? hb = fleetHeartbeatFor(board, task);
    final FleetLeaseView lease = fleetLeaseView(
      task,
      now: now,
      backendLeaseExpired: hb?.leaseExpired ?? false,
      hasHeartbeat: hb != null,
    );
    final Color? leaseColor = switch (lease.state) {
      FleetLeaseState.expired => theme.colorScheme.error,
      FleetLeaseState.dueAwaitingBackend => Colors.amber.shade800,
      FleetLeaseState.dueNoHeartbeat => Colors.amber.shade800,
      _ => null,
    };
    final String? category = fleetCategoryLabel(task.category);
    final List<String> marks = <String>[
      if (extraMark != null) extraMark!,
      if (task.claimFrozen) tr('暂时不能接'),
      if (task.status == 'blocked') tr('卡住'),
      if (task.status == 'suspended') tr('先放一放'),
      if (task.reassignedFrom.isNotEmpty)
        trf('已改派 (原 {0})', <Object?>[task.reassignedFrom.join(', ')]),
      if (task.conclusionStale) tr('结论已过期'),
    ];
    return Card(
      margin: EdgeInsets.zero,
      child: InkWell(
        onTap: () => _showDetail(context),
        child: Padding(
          padding: const EdgeInsets.all(AppSpacing.md),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Row(
                children: <Widget>[
                  if (selecting)
                    Checkbox(
                      key: ValueKey<String>('fleet-select-${task.taskId}'),
                      value: selected,
                      onChanged: onToggleSelect,
                    ),
                  Expanded(
                    child: Text(
                      task.title.isEmpty ? task.taskId : task.title,
                      style: theme.textTheme.titleMedium,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  if (category != null)
                    Chip(
                      label: Text(category),
                      backgroundColor: theme.colorScheme.errorContainer,
                    ),
                  Chip(
                    label: Text(
                        task.statusLabel ?? fleetTaskStatusLabel(task.status)),
                  ),
                ],
              ),
              const SizedBox(height: AppSpacing.xs),
              Text(
                trf('舰队 {0} · 持有人: {1} · 尝试: {2}', <Object?>[
                  task.taskId,
                  task.holder ?? tr('无持有者'),
                  task.currentAttempt ?? '-',
                ]),
                style: theme.textTheme.bodySmall,
              ),
              Text(
                lease.text,
                style: theme.textTheme.bodySmall?.copyWith(color: leaseColor),
              ),
              if (hb != null && hb.line.isNotEmpty)
                Text(
                  hb.overdue
                      ? trf('心跳: {0} (超时未报)', <Object?>[hb.line])
                      : trf('心跳: {0}', <Object?>[hb.line]),
                  style: theme.textTheme.bodySmall,
                )
              else if (task.holder != null && task.holder!.isNotEmpty)
                Text(tr('无心跳记录'), style: theme.textTheme.bodySmall),
              if (task.status == 'pending_handoff') ...<Widget>[
                Text(
                  trf('交接: {0} -> {1}', <Object?>[
                    task.handoffFrom ?? '-',
                    task.assignee ?? '-',
                  ]),
                  style: theme.textTheme.bodySmall,
                ),
                Text(
                  task.handoffAt == null
                      ? fleetAckStageLabel(task.ackStage)
                      : '${fleetWaitingText(task.handoffAt!, now)} · '
                          '${fleetAckStageLabel(task.ackStage)}',
                  style: theme.textTheme.bodySmall,
                ),
              ],
              if (task.dispatcher != null || task.reviewer != null)
                Text(
                  trf('派单: {0} · 验收: {1}', <Object?>[
                    task.dispatcher ?? '-',
                    task.reviewer ?? '-',
                  ]),
                  style: theme.textTheme.bodySmall,
                ),
              if (task.conclusionHead != null || task.conclusionVerdict != null)
                Text(
                  trf('结论: {0} {1}', <Object?>[
                    task.conclusionVerdict ?? '',
                    task.conclusionHead ?? '',
                  ]),
                  style: theme.textTheme.bodySmall,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              for (final String mark in marks)
                Text(mark,
                    style: theme.textTheme.bodySmall
                        ?.copyWith(color: theme.colorScheme.error)),
              if (task.blocker.isNotEmpty && task.blocker != 'none')
                Text(trf('卡点: {0}', <Object?>[task.blocker]),
                    style: theme.textTheme.bodySmall),
              if (task.status == 'in_review' &&
                  onReview != null &&
                  task.ownerCanReview)
                Row(children: <Widget>[
                  FilledButton(
                    onPressed: reviewing ? null : () => onReview!(task, true),
                    child: Text(tr('验收通过')),
                  ),
                  const SizedBox(width: AppSpacing.sm),
                  OutlinedButton(
                    onPressed: reviewing ? null : () => onReview!(task, false),
                    child: Text(tr('退回')),
                  ),
                ])
              else if (task.status == 'in_review')
                Text(
                  trf('等 {0} 验收',
                      <Object?>[task.reviewer ?? task.dispatcher ?? '-']),
                  style: theme.textTheme.bodySmall,
                ),
              if (actions.isNotEmpty) ...<Widget>[
                const SizedBox(height: AppSpacing.sm),
                Wrap(
                  spacing: AppSpacing.sm,
                  runSpacing: AppSpacing.xs,
                  children: actions,
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }

  void _showDetail(BuildContext context) {
    showFleetTaskDetail(
      context,
      task: task,
      board: board,
      now: now,
      onOpenHubTask: onOpenHubTask,
      actions: actions,
    );
  }
}

/// 任务详情抽屉 (卡片/已完成/已作废/成员清单共用): 快照/尝试/
/// 事件 + 状态动作组 (终态含禁用恢复说明与新建副本)。
void showFleetTaskDetail(
  BuildContext context, {
  required FleetTask task,
  required FleetBoard board,
  required DateTime now,
  void Function(String hubTaskId)? onOpenHubTask,
  List<Widget> actions = const <Widget>[],
}) {
  showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    builder: (BuildContext sheetContext) => SafeArea(
      child: SizedBox(
        height: MediaQuery.of(sheetContext).size.height * 0.75,
        child: ListView(
          padding: const EdgeInsets.all(AppSpacing.md),
          children: <Widget>[
            Row(children: <Widget>[
              Expanded(
                child: Text(task.title.isEmpty ? task.taskId : task.title,
                    style: Theme.of(sheetContext).textTheme.titleMedium),
              ),
              IconButton(
                key: const Key('fleet-sheet-close-detail'),
                icon: const Icon(Icons.close),
                tooltip: tr('关闭'),
                onPressed: () => Navigator.of(sheetContext).pop(),
              ),
            ]),
            Text(trf('舰队 {0} · {1}', <Object?>[
              task.taskId,
              task.statusLabel ?? fleetTaskStatusLabel(task.status),
            ])),
            Text(trf('持有人: {0} · 待接手: {1} · 派单: {2} · 验收: {3}',
                <Object?>[
                  task.holder ?? '-',
                  task.assignee ?? '-',
                  task.dispatcher ?? '-',
                  task.reviewer ?? '-',
                ])),
            if (actions.isNotEmpty) ...<Widget>[
              const SizedBox(height: AppSpacing.sm),
              Wrap(
                spacing: AppSpacing.sm,
                runSpacing: AppSpacing.xs,
                children: actions,
              ),
            ],
            if (task.hubTaskId != null && onOpenHubTask != null)
              Align(
                alignment: Alignment.centerLeft,
                child: FilledButton.tonal(
                  style: AppColors.tonalButtonStyle(context),
                  onPressed: () {
                    Navigator.of(sheetContext).pop();
                    onOpenHubTask(task.hubTaskId!);
                  },
                  child: Text(tr('打开关联 Hub 任务')),
                ),
              ),
            FleetCardTemplateSection(task: task),
            const SizedBox(height: AppSpacing.sm),
            Text(tr('快照'),
                style: Theme.of(sheetContext).textTheme.titleSmall),
            if (task.snapshot.isEmpty) Text(tr('暂无快照')),
            for (final MapEntry<String, dynamic> e in task.snapshot.entries)
              if (e.value != null && '${e.value}'.isNotEmpty)
                Text('${e.key}: ${e.value}'),
            const SizedBox(height: AppSpacing.sm),
            Text(trf('尝试 ({0})', <Object?>[task.attempts.length]),
                style: Theme.of(sheetContext).textTheme.titleSmall),
            for (final Map<String, dynamic> a in task.attempts)
              Text('${a['attempt_id'] ?? ''} · ${a['role'] ?? ''} · '
                  '${a['status'] ?? ''}'),
            const SizedBox(height: AppSpacing.sm),
            Text(trf('事件 ({0})', <Object?>[task.events.length]),
                style: Theme.of(sheetContext).textTheme.titleSmall),
            for (final Map<String, dynamic> e in task.events)
              Text('${e['at'] ?? ''} ${e['role'] ?? ''} '
                  '${e['verb'] ?? ''} ${e['detail'] ?? ''}'),
          ],
        ),
      ),
    ),
  );
}
