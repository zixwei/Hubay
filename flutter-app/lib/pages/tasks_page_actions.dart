part of 'tasks_page.dart';

mixin _TasksPageActionsMixin on _TasksPageStateCore {
  int _countFor(_TaskFilter f) =>
      _tasks.where((TaskItem t) => _matches(t, f)).length;

  bool _matches(TaskItem t, _TaskFilter f) {
    switch (f) {
      case _TaskFilter.open:
        return !t.isArchived &&
            (t.status == 'submitted' || t.status == 'working');
      case _TaskFilter.submitted:
        return !t.isArchived && t.status == 'submitted';
      case _TaskFilter.working:
        return !t.isArchived && t.status == 'working';
      case _TaskFilter.completed:
        return !t.isArchived && t.status == 'completed';
      case _TaskFilter.failed:
        return !t.isArchived && t.status == 'failed';
      case _TaskFilter.cancelled:
        return !t.isArchived && t.status == 'cancelled';
      case _TaskFilter.archived:
        return t.isArchived;
      case _TaskFilter.all:
        return true;
    }
  }

  List<TaskItem> get _visibleTasks {
    final List<TaskItem> list = _tasks
        .where((TaskItem t) => _matches(t, _filter))
        .where((TaskItem t) =>
            _agentFilter == null || t.agentId == _agentFilter)
        .toList();
    int byTime(DateTime? a, DateTime? b) =>
        (a ?? DateTime(1970)).compareTo(b ?? DateTime(1970));
    switch (_sort) {
      case 'oldest':
        list.sort((a, b) => byTime(a.createdAt, b.createdAt));
        break;
      case 'updated':
        list.sort((a, b) => byTime(b.updatedAt, a.updatedAt));
        break;
      default:
        // #wff3cu F3: terminal tabs sort by completion (updated_at) desc.
        if (_filter == _TaskFilter.completed ||
            _filter == _TaskFilter.failed ||
            _filter == _TaskFilter.cancelled) {
          list.sort((a, b) => byTime(b.updatedAt, a.updatedAt));
        } else {
          list.sort((a, b) => byTime(b.updatedAt ?? b.createdAt, a.updatedAt ?? a.createdAt));
        }
    }
    return list;
  }

  Future<bool> _confirm(String title, String body) async {
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(title),
        content: Text(body),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(dialogContext, false),
              child: Text(tr('取消'))),
          FilledButton(
              onPressed: () => Navigator.pop(dialogContext, true),
              child: Text(tr('确定'))),
        ],
      ),
    );
    return ok == true;
  }

  Future<void> _archiveOne(TaskItem task, bool archived) async {
    if (!await _confirm(archived ? tr('归档任务') : tr('取消归档'),
        archived ? tr('归档后任务移出未完成列表, 可在已归档里找回。') : tr('任务将回到原分类。'))) {
      return;
    }
    try {
      await ref.read(apiClientProvider).archiveTask(task.taskId,
          archived: archived);
      await _loadTasks(showSpinner: false);
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(trf('操作失败: {0}', <Object?>[e]))));
      }
    }
  }

  Future<void> _deleteOne(TaskItem task) async {
    if (!await _confirm(tr('删除任务'), trf('删除后任务和它的消息一起没了, 不能恢复。确定删除「{0}」?', <Object?>[task.title]))) {
      return;
    }
    try {
      await ref.read(apiClientProvider).deleteTask(task.taskId);
      await _loadTasks(showSpinner: false);
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(trf('删除失败: {0}', <Object?>[e]))));
      }
    }
  }

  Future<void> _taskAction(TaskItem task, String action) async {
    final api = ref.read(apiClientProvider);
    try {
      if (action == 'edit') {
        final ctl = TextEditingController(text: task.title);
        final String? title = await showDialog<String>(
          context: context,
          builder: (ctx) => AlertDialog(
            title: Text(tr('编辑任务')),
            content: TextField(controller: ctl, autofocus: true,
                decoration: InputDecoration(labelText: tr('标题'))),
            actions: [
              TextButton(onPressed: () => Navigator.pop(ctx),
                  child: Text(tr('取消'))),
              FilledButton(
                  onPressed: () => Navigator.pop(ctx, ctl.text.trim()),
                  child: Text(tr('保存'))),
            ],
          ),
        );
        if (title == null || title.isEmpty || title == task.title) return;
        await api.editTask(task.taskId, <String, dynamic>{'title': title});
      } else if (action == 'assign') {
        final agents = await _loadAgents();
        if (!mounted) return;
        final String? agentId = await showDialog<String>(
          context: context,
          builder: (ctx) => SimpleDialog(
            title: Text(tr('改派给')),
            children: [
              for (final a in agents)
                SimpleDialogOption(
                  onPressed: () =>
                      Navigator.pop(ctx, a['agent_id']?.toString()),
                  child: Text(a['name']?.toString() ??
                      a['agent_id']?.toString() ?? ''),
                ),
            ],
          ),
        );
        if (agentId == null || agentId.isEmpty) return;
        await api.assignTask(task.taskId, agentId);
      } else if (action == 'copy') {
        await api.copyTask(task.taskId);
      } else if (action == 'retry') {
        await api.retryTask(task.taskId);
      }
      await _loadTasks(showSpinner: false);
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text(trf('操作失败: {0}', <Object?>[e]))));
      }
    }
  }

  Future<void> _batch(bool delete) async {
    final List<String> ids = _selected.toList();
    if (ids.isEmpty) return;
    final bool archived = _filter != _TaskFilter.archived;
    if (!await _confirm(
        delete ? tr('批量删除') : (archived ? tr('批量归档') : tr('批量取消归档')),
        delete
            ? trf('删除选中的 {0} 个任务? 不能恢复。', <Object?>[ids.length])
            : trf('对选中的 {0} 个任务执行{1}?', <Object?>[ids.length, archived ? tr('归档') : tr('取消归档')]))) {
      return;
    }
    try {
      final api = ref.read(apiClientProvider);
      if (delete) {
        await api.batchDeleteTasks(ids);
      } else {
        await api.batchArchiveTasks(ids, archived: archived);
      }
      setState(() {
        _selected.clear();
        _selecting = false;
      });
      await _loadTasks(showSpinner: false);
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(trf('批量操作失败: {0}', <Object?>[e]))));
      }
    }
  }
}
