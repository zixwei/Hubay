part of 'tasks_page.dart';

mixin _TasksPageFleetNavMixin on _TasksPageStateCore {
  /// 在场 chip 点开成员: 列该成员持有/待接手/派单/验收的卡,
  /// 点卡开关联 Hub 任务详情 (无关联时明示)。
  void _openFleetMember(FleetPresenceEntry entry) {
    final List<FleetTask> mine = _fleet.tasks
        .where((FleetTask t) =>
            t.holder == entry.agentId ||
            t.assignee == entry.agentId ||
            t.dispatcher == entry.agentId ||
            t.reviewer == entry.agentId)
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
                        entry.name.isEmpty ? entry.agentId : entry.name,
                        fleetPresenceLabel(entry.state),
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
                        itemBuilder: (BuildContext c, int i) {
                          final FleetTask t = mine[i];
                          return ListTile(
                            title: Text(
                                t.title.isEmpty ? t.taskId : t.title),
                            subtitle: Text(
                                '${t.taskId} · ${t.statusLabel ?? t.status}'),
                            trailing: const Icon(Icons.chevron_right),
                            onTap: () {
                              Navigator.of(sheetContext).pop();
                              final String? hubId = t.hubTaskId;
                              if (hubId != null && hubId.isNotEmpty) {
                                _openHubTask(hubId);
                              } else {
                                ScaffoldMessenger.of(context).showSnackBar(
                                    SnackBar(
                                        content: Text(tr(
                                            '这张卡没有关联 Hub 任务'))));
                              }
                            },
                          );
                        },
                      ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Future<void> _openHubTask(String hubTaskId) async {
    await Navigator.of(context).push(
      MaterialPageRoute(builder: (_) => TaskDetailPage(taskId: hubTaskId)),
    );
    if (mounted) _loadTasks(showSpinner: false);
  }

  FleetBoardView? get _deepLinkView {
    if (widget.initialView != null) return widget.initialView;
    try {
      return fleetViewFromName(Uri.base.queryParameters['view']);
    } catch (_swE, _swSt) { logSwallowed('tasks_page.dart', _swE, _swSt);
      return null;
    }
  }

  Future<void> _openNewFleetCardDialog() async {
    final titleCtl = TextEditingController();
    final acceptanceCtl = TextEditingController();
    final idCtl = TextEditingController(
        text: 'T-${DateTime.now().millisecondsSinceEpoch % 100000}');
    String? hubTaskId;
    String? assignee;
    String? reviewer = 'user';
    final members = <String>{
      for (final h in _fleet.heartbeats) h.role,
      'muse', 'xuse', 'wuse', 'guse',
    }.toList();
    final ok = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => StatefulBuilder(
        builder: (context, setLocal) => AlertDialog(
          title: Text(tr('新建任务卡')),
          content: SingleChildScrollView(
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              TextField(controller: titleCtl, decoration: InputDecoration(labelText: tr('标题'))),
              TextField(controller: acceptanceCtl, decoration: InputDecoration(labelText: tr('验收标准 (可空)'))),
              TextField(controller: idCtl, decoration: InputDecoration(labelText: tr('卡号 (如 T-101)'))),
              DropdownButtonFormField<String?>(
                value: hubTaskId,
                decoration: InputDecoration(labelText: tr('关联 Hub 任务 (可空)')),
                items: [
                  DropdownMenuItem<String?>(value: null, child: Text(tr('不关联'))),
                  for (final t in _tasks)
                    DropdownMenuItem<String?>(value: t.taskId, child: Text(t.title.isEmpty ? t.taskId : t.title, overflow: TextOverflow.ellipsis)),
                ],
                onChanged: (v) => setLocal(() => hubTaskId = v),
              ),
              DropdownButtonFormField<String?>(
                value: assignee,
                decoration: const InputDecoration(),
                items: [
                  DropdownMenuItem<String?>(value: null, child: Text(tr('等人接的任务'))),
                  for (final m in members)
                    DropdownMenuItem<String?>(
                        value: m,
                        child: AgentIdentityRow(name: m, vendor: m)),
                ],
                onChanged: (v) => setLocal(() => assignee = v),
              ),
              DropdownButtonFormField<String?>(
                value: reviewer,
                decoration: InputDecoration(labelText: tr('验收人')),
                items: [
                  DropdownMenuItem<String?>(value: 'user', child: Text(tr('主人'))),
                  for (final m in members)
                    DropdownMenuItem<String?>(
                        value: m,
                        child: AgentIdentityRow(name: m, vendor: m)),
                ],
                onChanged: (v) => setLocal(() => reviewer = v),
              ),
            ]),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(dialogContext, false), child: Text(tr('取消'))),
            FilledButton(onPressed: () => Navigator.pop(dialogContext, true), child: Text(tr('建卡'))),
          ],
        ),
      ),
    );
    if (ok != true || !mounted) return;
    try {
      await ref.read(apiClientProvider).createFleetTask(
            taskId: idCtl.text.trim(),
            title: titleCtl.text.trim(),
            hubTaskId: hubTaskId,
            assignee: assignee,
            reviewer: reviewer,
            acceptance: acceptanceCtl.text.trim(),
          );
      await _loadTasks(showSpinner: false);
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(tr('任务卡已建'))));
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(trf('建卡失败: {0}', <Object?>[e]))));
      }
    }
  }
}
