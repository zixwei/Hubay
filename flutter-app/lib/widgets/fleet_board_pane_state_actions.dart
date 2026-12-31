part of 'fleet_board_pane.dart';

mixin _FleetBoardPaneActionsMixin on _FleetBoardPaneStateCore {
  // ---------- 动作派发 / 对话框 ----------

  Future<void> _dispatch(BuildContext context, FleetTaskActionRequest req,
      String okText) async {
    if (widget.onTaskAction == null) return;
    setState(() => _busy.add(req.task.taskId));
    try {
      await widget.onTaskAction!(req);
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(okText)));
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text(trf('操作失败: {0}', <Object?>[e]))));
      }
    } finally {
      if (mounted) setState(() => _busy.remove(req.task.taskId));
    }
  }

  /// 确认+可选原因; 返回 null=取消, ''=确认无原因。
  Future<String?> _confirmReason(
      BuildContext context, String title, String body) async {
    final TextEditingController ctl = TextEditingController();
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext d) => AlertDialog(
        title: Text(title),
        content: Column(mainAxisSize: MainAxisSize.min, children: <Widget>[
          Text(body),
          TextField(
            controller: ctl,
            decoration: InputDecoration(labelText: tr('原因 (可空)')),
          ),
        ]),
        actions: <Widget>[
          TextButton(
              onPressed: () => Navigator.pop(d, false),
              child: Text(tr('取消'))),
          FilledButton(
              onPressed: () => Navigator.pop(d, true),
              child: Text(tr('确认'))),
        ],
      ),
    );
    return ok == true ? ctl.text.trim() : null;
  }

  Future<String?> _pickMember(BuildContext context) async {
    final TextEditingController ctl = TextEditingController();
    return showDialog<String>(
      context: context,
      builder: (BuildContext d) => AlertDialog(
        title: Text(tr('改派给')),
        content: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, children: <Widget>[
            for (final String m in _members)
              ListTile(
                title: Text(m),
                onTap: () => Navigator.pop(d, m),
              ),
            TextField(
              controller: ctl,
              decoration: InputDecoration(labelText: tr('或输入成员 id')),
            ),
          ]),
        ),
        actions: <Widget>[
          TextButton(
              onPressed: () => Navigator.pop(d), child: Text(tr('取消'))),
          FilledButton(
            onPressed: () {
              final String v = ctl.text.trim();
              Navigator.pop(d, v.isEmpty ? null : v);
            },
            child: Text(tr('确认')),
          ),
        ],
      ),
    );
  }

  Future<void> _showCreateDialog(BuildContext context,
      {FleetTask? copyFrom}) async {
    final TextEditingController idCtl = TextEditingController(
        text: 'T-${DateTime.now().millisecondsSinceEpoch % 100000}');
    final TextEditingController titleCtl =
        TextEditingController(text: copyFrom?.title ?? '');
    final TextEditingController assigneeCtl =
        TextEditingController(text: copyFrom?.assignee ?? '');
    final TextEditingController reviewerCtl =
        TextEditingController(text: copyFrom?.reviewer ?? 'user');
    final TextEditingController accCtl = TextEditingController();
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext d) => AlertDialog(
        title: Text(copyFrom == null ? tr('新建任务卡') : tr('新建副本')),
        content: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, children: <Widget>[
            TextField(
                controller: idCtl,
                decoration: InputDecoration(labelText: tr('卡号 (如 T-101)'))),
            TextField(
                controller: titleCtl,
                decoration: InputDecoration(labelText: tr('标题'))),
            TextField(
                controller: assigneeCtl,
                decoration:
                    InputDecoration(labelText: tr('指派给 (空=等人接)'))),
            TextField(
                controller: reviewerCtl,
                decoration: InputDecoration(labelText: tr('验收人'))),
            TextField(
                controller: accCtl,
                decoration:
                    InputDecoration(labelText: tr('验收标准 (可空)'))),
          ]),
        ),
        actions: <Widget>[
          TextButton(
              onPressed: () => Navigator.pop(d, false),
              child: Text(tr('取消'))),
          FilledButton(
              onPressed: () => Navigator.pop(d, true),
              child: Text(tr('建卡'))),
        ],
      ),
    );
    if (ok != true || !mounted || widget.onCreateTask == null) return;
    try {
      await widget.onCreateTask!(FleetTaskDraft(
        taskId: idCtl.text.trim(),
        title: titleCtl.text.trim(),
        assignee:
            assigneeCtl.text.trim().isEmpty ? null : assigneeCtl.text.trim(),
        reviewer:
            reviewerCtl.text.trim().isEmpty ? null : reviewerCtl.text.trim(),
        acceptance: accCtl.text.trim(),
      ));
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(tr('任务卡已建'))));
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text(trf('建卡失败: {0}', <Object?>[e]))));
      }
    }
  }

  Future<void> _showEditDialog(BuildContext context, FleetTask task) async {
    final TextEditingController changeCtl = TextEditingController();
    final TextEditingController impactCtl = TextEditingController();
    final TextEditingController instrCtl = TextEditingController();
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext d) => AlertDialog(
        title: Text(trf('编辑任务 {0}', <Object?>[task.taskId])),
        content: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, children: <Widget>[
            TextField(
                controller: changeCtl,
                decoration:
                    InputDecoration(labelText: tr('改了什么 (必填)'))),
            TextField(
                controller: impactCtl,
                decoration:
                    InputDecoration(labelText: tr('影响范围 (必填)'))),
            TextField(
                controller: instrCtl,
                maxLines: 3,
                decoration: InputDecoration(
                    labelText: tr('新指令原文 (可空, 空=不改指令)'))),
          ]),
        ),
        actions: <Widget>[
          TextButton(
              onPressed: () => Navigator.pop(d, false),
              child: Text(tr('取消'))),
          FilledButton(
              onPressed: () => Navigator.pop(d, true),
              child: Text(tr('提交编辑'))),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    await _dispatch(
      context,
      FleetTaskActionRequest(
        action: FleetTaskAction.edit,
        task: task,
        change: changeCtl.text.trim(),
        impact: impactCtl.text.trim(),
        instructionText: instrCtl.text.trim(),
      ),
      tr('已提交编辑'),
    );
  }

  /// 单卡动作按钮组: 按状态给真实动作; 无通道/无后端一律禁用+tooltip。
  List<Widget> _cardActions(BuildContext context, FleetTask task) {
    final bool busy = _busy.contains(task.taskId);
    final bool has = widget.onTaskAction != null && !busy;
    Widget btn(String label, FleetTaskAction action, String okText,
        {bool confirm = false, String? disabledReason}) {
      final bool enabled = has && disabledReason == null;
      return Tooltip(
        message: disabledReason ??
            (widget.onTaskAction == null
                ? tr('页面未接动作通道')
                : label),
        child: OutlinedButton(
          key: ValueKey<String>('fleet-act-${action.name}-${task.taskId}'),
          onPressed: enabled
              ? () async {
                  String reason = '';
                  if (confirm) {
                    final String? r = await _confirmReason(context, label,
                        trf('{0} {1}?', <Object?>[label, task.taskId]));
                    if (r == null || !mounted) return;
                    reason = r;
                  }
                  if (!context.mounted) return;
                  await _dispatch(
                      context,
                      FleetTaskActionRequest(
                          action: action, task: task, reason: reason),
                      okText);
                }
              : null,
          child: Text(busy ? tr('处理中…') : label),
        ),
      );
    }

    Widget reassignBtn() => Tooltip(
          message: widget.onTaskAction == null
              ? tr('页面未接动作通道')
              : tr('改派'),
          child: OutlinedButton(
            key: ValueKey<String>('fleet-act-reassign-${task.taskId}'),
            onPressed: has
                ? () async {
                    final String? to = await _pickMember(context);
                    if (to == null || !mounted || !context.mounted) return;
                    await _dispatch(
                        context,
                        FleetTaskActionRequest(
                            action: FleetTaskAction.reassign,
                            task: task,
                            targetMember: to),
                        trf('已改派给 {0}', <Object?>[to]));
                  }
                : null,
            child: Text(tr('改派')),
          ),
        );

    Widget editBtn() => Tooltip(
          message: widget.onTaskAction == null
              ? tr('页面未接动作通道 (POST /fleet/tasks/{id}/amend)')
              : tr('编辑'),
          child: OutlinedButton(
            key: ValueKey<String>('fleet-act-edit-${task.taskId}'),
            onPressed: has ? () => _showEditDialog(context, task) : null,
            child: Text(tr('编辑')),
          ),
        );

    Widget deleteBtn() => Tooltip(
          message: tr('后端无删除舰队卡接口 (无 DELETE /fleet 路由), 请用取消代替'),
          child: OutlinedButton(
            key: ValueKey<String>('fleet-act-delete-${task.taskId}'),
            onPressed: null,
            child: Text(tr('删除')),
          ),
        );

    final String claimReason =
        tr('接卡只认 agent 本人 key, 主人身份不能替他接; 页面接 agent 通道后可用');
    switch (task.status) {
      case 'open':
        return <Widget>[
          btn(tr('接这张'), FleetTaskAction.claim, tr('已接下'),
              disabledReason: widget.onTaskAction == null ? claimReason : null),
          reassignBtn(),
          editBtn(),
          btn(tr('取消任务'), FleetTaskAction.cancel, tr('已取消'),
              confirm: true),
          deleteBtn(),
        ];
      case 'pending_handoff':
        return <Widget>[
          btn(tr('接受接手'), FleetTaskAction.acceptHandoff, tr('已接受'),
              disabledReason: widget.onTaskAction == null ? claimReason : null),
          btn(tr('拒绝接手'), FleetTaskAction.rejectHandoff,
              tr('已退回等人接'),
              confirm: true),
          reassignBtn(),
          btn(tr('催办'), FleetTaskAction.urge, tr('已催办')),
          editBtn(),
          btn(tr('取消任务'), FleetTaskAction.cancel, tr('已取消'),
              confirm: true),
        ];
      case 'claimed':
      case 'in_progress':
      case 'blocked':
        return <Widget>[
          btn(tr('终止'), FleetTaskAction.terminate, tr('已终止'),
              confirm: true),
          reassignBtn(),
          btn(tr('催办'), FleetTaskAction.urge, tr('已催办')),
          btn(tr('先放一放'), FleetTaskAction.suspend, tr('已先放一放'),
              confirm: true),
          editBtn(),
        ];
      case 'suspended':
        return <Widget>[
          btn(tr('恢复'), FleetTaskAction.restore, tr('已恢复到等人接')),
          btn(tr('取消任务'), FleetTaskAction.cancel, tr('已取消'),
              confirm: true),
          editBtn(),
          deleteBtn(),
        ];
      case 'in_review':
        return <Widget>[
          btn(tr('完成'), FleetTaskAction.complete, tr('已完成'),
              confirm: true),
          btn(tr('催办'), FleetTaskAction.urge, tr('已催办')),
          btn(tr('取消任务'), FleetTaskAction.cancel, tr('已取消'),
              confirm: true),
          editBtn(),
        ];
      case 'done':
      case 'void':
        return <Widget>[
          Tooltip(
            message: tr('已完成/已取消不能恢复; 需要重做请新建副本'),
            child: OutlinedButton(
              key: ValueKey<String>('fleet-act-restore-${task.taskId}'),
              onPressed: null,
              child: Text(tr('恢复')),
            ),
          ),
          Tooltip(
            message: widget.onCreateTask == null
                ? tr('页面未接建卡通道')
                : tr('以此卡为模板新建'),
            child: OutlinedButton(
              key: ValueKey<String>('fleet-act-copy-${task.taskId}'),
              onPressed: widget.onCreateTask == null
                  ? null
                  : () => _showCreateDialog(context, copyFrom: task),
              child: Text(tr('新建副本')),
            ),
          ),
          deleteBtn(),
        ];
      default:
        return <Widget>[editBtn(), deleteBtn()];
    }
  }
}
