part of 'fleet_board_pane.dart';

mixin _FleetBoardPaneColumnsMixin on _FleetBoardPaneStateCore {
  Widget _segmented(BuildContext context, FleetBoardViews views) {
    return SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      child: SegmentedButton<FleetBoardView>(
        segments: <ButtonSegment<FleetBoardView>>[
          for (final FleetBoardView v in FleetBoardView.values)
            ButtonSegment<FleetBoardView>(
              value: v,
              label: Text('${_viewLabel(v)} ${_badgeText(v, views)}'),
            ),
        ],
        selected: <FleetBoardView>{_view},
        onSelectionChanged: (Set<FleetBoardView> s) => _select(s.first),
      ),
    );
  }

  Widget _wideColumns(BuildContext context, FleetBoardViews views) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        for (final FleetBoardView v in FleetBoardView.values)
          Expanded(
            child: Padding(
              padding: const EdgeInsets.only(right: AppSpacing.sm),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Text(
                    '${_viewLabel(v)} ${_badgeText(v, views)}',
                    style: Theme.of(context).textTheme.titleSmall,
                  ),
                  const SizedBox(height: AppSpacing.xs),
                  Expanded(child: _viewList(context, views, v)),
                ],
              ),
            ),
          ),
      ],
    );
  }

  /// 单视图列表: 分节标题与卡混排, ListView.builder 懒加载。
  Widget _viewList(
      BuildContext context, FleetBoardViews views, FleetBoardView view) {
    final List<Widget Function()> items = _viewItems(context, views, view);
    return ListView.builder(
      key: PageStorageKey<String>('fleet-view-${fleetViewName(view)}'),
      controller: _controllers[view],
      itemCount: items.length,
      itemBuilder: (BuildContext context, int i) => Padding(
        padding: const EdgeInsets.only(bottom: AppSpacing.sm),
        child: items[i](),
      ),
    );
  }

  Widget _section(String text) => Padding(
        padding: const EdgeInsets.only(top: AppSpacing.xs),
        child: Text(text, style: const TextStyle(fontWeight: FontWeight.w600)),
      );

  Widget _banner(String text) => Card(
        margin: EdgeInsets.zero,
        child: Padding(
          padding: const EdgeInsets.all(AppSpacing.md),
          child: Text(text),
        ),
      );

  Widget _empty(String text) => Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Text(text),
      );

  FleetTaskCard _card(BuildContext context, FleetTask task,
      {String? extraMark}) {
    return FleetTaskCard(
      task: task,
      board: widget.board,
      now: widget.now,
      extraMark: extraMark,
      reviewing:
          widget.bulkReviewing || widget.reviewingIds.contains(task.taskId),
      onReview: widget.onReview,
      onOpenHubTask: widget.onOpenHubTask,
      actions: _cardActions(context, task),
      selecting: _selecting,
      selected: _selected.contains(task.taskId),
      onToggleSelect: (bool? v) => setState(() {
        if (v == true) {
          _selected.add(task.taskId);
        } else {
          _selected.remove(task.taskId);
        }
      }),
    );
  }

  List<Widget Function()> _viewItems(
      BuildContext context, FleetBoardViews views, FleetBoardView view) {
    final FleetBoard board = widget.board;
    switch (view) {
      case FleetBoardView.claimable:
        final FleetFieldState state = board.fieldState('claimable');
        final List<Widget Function()> items = <Widget Function()>[];
        if (state == FleetFieldState.missing) {
          items.add(() => _banner(tr('能不能接还不知道 (Hub 版本过旧), 下面是全部等人接的卡')));
          final List<FleetTask> open = board.tasks
              .where((FleetTask t) => t.status == 'open')
              .toList()
            ..sort((FleetTask a, FleetTask b) => a.taskId.compareTo(b.taskId));
          for (final FleetTask t in _filtered(open)) {
            items.add(() => _card(context, t, extraMark: tr('能不能接还不知道')));
          }
          if (open.isEmpty) items.add(() => _empty(tr('暂无等人接的卡')));
          return items;
        }
        if (state == FleetFieldState.bad &&
            !widget.retainedFields.contains('claimable')) {
          items.add(() => _banner(tr('能不能接的数据异常, 下面是全部等人接的卡')));
          final List<FleetTask> open = board.tasks
              .where((FleetTask t) => t.status == 'open')
              .toList()
            ..sort((FleetTask a, FleetTask b) => a.taskId.compareTo(b.taskId));
          for (final FleetTask t in _filtered(open)) {
            items.add(() => _card(context, t, extraMark: tr('能不能接还不知道')));
          }
          if (open.isEmpty) items.add(() => _empty(tr('暂无等人接的卡')));
          return items;
        }
        if (state == FleetFieldState.bad) {
          items.add(() => _banner(tr('能不能接的数据没拉到最新, 显示上次数据')));
        }
        items.add(() =>
            _section(trf('能接 ({0})', <Object?>[views.claimableTasks.length])));
        if (views.claimableTasks.isEmpty) {
          items.add(() => _empty(tr('暂无能接的卡')));
        }
        for (final FleetTask t in _filtered(views.claimableTasks)) {
          items.add(() => _card(context, t));
        }
        items.add(() =>
            _section(trf('暂时不能接 ({0})', <Object?>[views.unclaimable.length])));
        if (views.unclaimable.isEmpty) {
          items.add(() => _empty(tr('暂无暂时不能接的卡')));
        }
        for (final UnclaimableCard c in views.unclaimable.where((UnclaimableCard c) => _matches(c.task))) {
          final String mark = switch (c.reason) {
            UnclaimableReason.frozen => tr('暂时不能接: 已冻结'),
            UnclaimableReason.blockingRelease =>
              trf('暂时不能接: 等 {0} 先发版', <Object?>[c.blockingId]),
            UnclaimableReason.waitingQuestion => tr('暂时不能接: 等问题定下来'),
            UnclaimableReason.waitingDependency => c.dependencyKnown
                ? trf('暂时不能接: 等 {0} 先做完', <Object?>[c.dependencyId])
                : trf('暂时不能接: 前置任务未知 {0}', <Object?>[c.dependencyId]),
            UnclaimableReason.backendExcluded => tr('暂时不能接 (后端没列入可接清单)'),
          };
          items.add(() => _card(context, c.task, extraMark: mark));
        }
        return items;
      case FleetBoardView.inProgress:
        final List<Widget Function()> items = <Widget Function()>[];
        // B-2: heartbeats 单区 stale 点渲染在进行中视图顶部。
        if (widget.staleFields.contains('heartbeats') ||
            board.fieldState('heartbeats') == FleetFieldState.bad) {
          items.add(() => Card(
                key: const ValueKey<String>('fleet-stale-heartbeats'),
                margin: EdgeInsets.zero,
                child: Padding(
                  padding: const EdgeInsets.all(AppSpacing.md),
                  child: Text('${tr('心跳数据没拉到最新')}•'),
                ),
              ));
        }
        if (views.inProgress.isEmpty && views.unknownStatus.isEmpty) {
          items.add(() => _empty(tr('暂无进行中卡')));
        }
        for (final FleetTask t in _filtered(views.inProgress)) {
          items.add(() => _card(context, t));
        }
        if (views.unknownStatus.isNotEmpty) {
          items.add(() => _section(
              trf('未知状态 ({0})', <Object?>[views.unknownStatus.length])));
          for (final FleetTask t in _filtered(views.unknownStatus)) {
            items.add(() =>
                _card(context, t, extraMark: trf('未知状态: {0}', <Object?>[t.status])));
          }
        }
        return items;
      case FleetBoardView.pendingHandoff:
        if (views.pendingHandoff.isEmpty) {
          return <Widget Function()>[() => _empty(tr('暂无待接手卡'))];
        }
        return <Widget Function()>[
          for (final FleetTask t in _filtered(views.pendingHandoff))
            () => _card(context, t),
        ];
      case FleetBoardView.inReview:
        final List<Widget Function()> items = <Widget Function()>[];
        final int bulkCount = views.inReview
            .where((FleetTask t) =>
                t.ownerCanReview && !widget.reviewingIds.contains(t.taskId))
            .length;
        if (bulkCount > 0 && widget.onBulkReview != null) {
          items.add(() => Align(
                alignment: Alignment.centerLeft,
                child: FilledButton.tonal(
                  style: AppColors.tonalButtonStyle(context),
                  onPressed: widget.bulkReviewing ? null : widget.onBulkReview,
                  child: Text(widget.bulkReviewing
                      ? tr('验收中…')
                      : trf('一键验收 ({0})', <Object?>[bulkCount])),
                ),
              ));
        }
        if (views.inReview.isEmpty) {
          items.add(() => _empty(tr('暂无等验收的卡')));
        }
        for (final FleetTask t in _filtered(views.inReview)) {
          items.add(() => _card(context, t));
        }
        return items;
      case FleetBoardView.owner:
        final FleetFieldState state = board.fieldState('questions');
        if (state == FleetFieldState.missing) {
          return <Widget Function()>[
            () => _banner(tr('待主人决定未知 (Hub 版本过旧)')),
          ];
        }
        if (state == FleetFieldState.bad &&
            !widget.retainedFields.contains('questions')) {
          return <Widget Function()>[() => _banner(tr('待主人决定数据异常'))];
        }
        final List<Widget Function()> items = <Widget Function()>[];
        if (state == FleetFieldState.bad) {
          items.add(() => _banner(tr('待主人决定没拉到最新, 显示上次数据')));
        }
        if (widget.resolveUnsupported) {
          items.add(() => _banner(tr('Hub 版本不支持决议, 请升级 Hub 后再决议')));
        }
        if (views.ownerQuestions.isEmpty) {
          items.add(() => _empty(tr('暂无待主人决定的事')));
        }
        for (final FleetQuestion q in views.ownerQuestions.where((FleetQuestion q) => _query.trim().isEmpty || q.text.toLowerCase().contains(_query.trim().toLowerCase()))) {
          items.add(() => FleetQuestionCard(
                question: q,
                now: widget.now,
                resolving: widget.resolvingIds.contains(q.questionId),
                unsupported: widget.resolveUnsupported,
                onResolve: widget.onResolve,
              ));
        }
        return items;
    }
  }
}
