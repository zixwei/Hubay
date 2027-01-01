part of 'tasks_page.dart';

mixin _TasksPageSectionsMixin on _TasksPageStateCore {
  bool _personMatch(String? agentId) =>
      _agentFilter == null || agentId == _agentFilter;

  /// 人看三格: 待我决定 / 卡住要我 / 刚完成 (近 24h)。
  /// 一行摘要, 点行展开, 每格最多 5 条; 与点人筛选联动。
  Widget _buildThreeCells() {
    final DateTime cutoff = DateTime.now().subtract(const Duration(hours: 24));
    final List<({String id, String line, String detail})> decide =
        <({String id, String line, String detail})>[
      for (final FleetTask f in _fleet.inReviewTasks)
        if (f.ownerCanReview && _personMatch(f.holder))
          (
            id: 'd-${f.taskId}',
            line: '${f.holder ?? ''} -> ${tr('我')} · ${f.title}',
            detail: f.goal.isEmpty ? f.title : f.goal,
          ),
    ];
    final List<({String id, String line, String detail})> stuck =
        <({String id, String line, String detail})>[
      for (final FleetTask f in _fleet.tasks)
        if (f.status == 'blocked' && _personMatch(f.holder))
          (
            id: 's-${f.taskId}',
            line: '${f.holder ?? ''} · ${f.title}',
            detail: f.blocker.isEmpty ? tr('卡住, 原因未写') : f.blocker,
          ),
      for (final TaskItem task in _tasks)
        if (task.status == 'failed' && _personMatch(task.agentId))
          (
            id: 's-${task.taskId}',
            line: '${task.agentId} · ${task.title}',
            detail: task.failureReason ?? tr('失败, 原因未写'),
          ),
    ];
    final List<TaskItem> done = _tasks
        .where((TaskItem task) =>
            task.status == 'completed' &&
            _personMatch(task.agentId) &&
            (task.updatedAt?.isAfter(cutoff) ?? false))
        .toList()
      ..sort((TaskItem a, TaskItem b) =>
          (b.updatedAt ?? DateTime(1970)).compareTo(a.updatedAt ?? DateTime(1970)));
    final List<({String id, String line, String detail})> doneRows =
        <({String id, String line, String detail})>[
      for (final TaskItem task in done)
        (
          id: 'c-${task.taskId}',
          line: '${task.createdByAgentId ?? ''} -> ${task.agentId} · ${task.title}',
          detail: task.title,
        ),
    ];
    Widget cell(String title, List<({String id, String line, String detail})> rows, String empty) {
      return Card(
        child: Padding(
          padding: const EdgeInsets.all(AppSpacing.sm),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Text('$title (${rows.length})',
                  style: Theme.of(context).textTheme.titleSmall),
              if (rows.isEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 4),
                  child: Text(empty, style: Theme.of(context).textTheme.bodySmall),
                ),
              for (final row in rows.take(5)) ...<Widget>[
                InkWell(
                  onTap: () => setState(() =>
                      _expandedTaskId = _expandedTaskId == row.id ? null : row.id),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(vertical: 4),
                    child: Text(row.line,
                        maxLines: 1, overflow: TextOverflow.ellipsis),
                  ),
                ),
                if (_expandedTaskId == row.id)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 4),
                    child: Text(row.detail,
                        style: Theme.of(context).textTheme.bodySmall),
                  ),
              ],
            ],
          ),
        ),
      );
    }
    return LayoutBuilder(
      builder: (BuildContext context, BoxConstraints c) {
        final List<Widget> cells = <Widget>[
          cell(tr('待我决定'), decide, tr('没有等你决定的')),
          cell(tr('卡住要我'), stuck, tr('没有卡住的')),
          cell(tr('刚完成'), doneRows, tr('近 24 小时没有完成的')),
        ];
        if (c.maxWidth < 720) {
          return Column(children: cells);
        }
        return Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            for (int i = 0; i < cells.length; i++) ...<Widget>[
              if (i > 0) const SizedBox(width: AppSpacing.sm),
              Expanded(child: cells[i]),
            ],
          ],
        );
      },
    );
  }

  /// Hub 任务列表区 (原分类筛选/排序/批量/详情入口不变)。
  Widget _buildHubSection() {
    if (_loading) {
      return const Center(child: CircularProgressIndicator());
    }
    if (_errorMessage != null) {
      return Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(_errorMessage!),
            const SizedBox(height: AppSpacing.md),
            FilledButton(
              onPressed: () => _loadTasks(showSpinner: true),
              child: Text(tr('重试')),
            ),
          ],
        ),
      );
    }
    final List<TaskItem> visible = _visibleTasks;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _buildToolbar(),
        const SizedBox(height: AppSpacing.sm),
        Expanded(
          child: visible.isEmpty
              ? Center(
                  child: Text(_tasks.isEmpty
                      ? tr('暂无任务')
                      : tr('这一类暂无任务')))
              : ListView.separated(
                  itemCount: visible.length,
                  separatorBuilder: (_, __) =>
                      const SizedBox(height: AppSpacing.sm),
                  itemBuilder: (context, index) {
                    final task = visible[index];
                    return _TaskListItem(
                      task: task,
                      selecting: _selecting,
                      selected: _selected.contains(task.taskId),
                      onSelect: (bool? v) => setState(() {
                        if (v == true) {
                          _selected.add(task.taskId);
                        } else {
                          _selected.remove(task.taskId);
                        }
                      }),
                      onAction: (String a) => _taskAction(task, a),
                      onArchive: () => _archiveOne(task, !task.isArchived),
                      onDelete: () => _deleteOne(task),
                      onTap: () async {
                        await Navigator.of(context).push(
                          MaterialPageRoute(
                            builder: (_) =>
                                TaskDetailPage(taskId: task.taskId),
                          ),
                        );
                        _loadTasks(showSpinner: false);
                      },
                    );
                  },
                ),
        ),
      ],
    );
  }
}
