part of 'fleet_board_pane.dart';

mixin _FleetBoardPaneToolbarMixin on _FleetBoardPaneStateCore {
  // ---------- 搜筛排序 / 工具条 / 批量 (本地真实操作) ----------

  bool _matches(FleetTask t) {
    if (_holderFilter != null &&
        t.holder != _holderFilter &&
        t.assignee != _holderFilter) {
      return false;
    }
    final String q = _query.trim().toLowerCase();
    if (q.isEmpty) return true;
    return t.title.toLowerCase().contains(q) ||
        t.taskId.toLowerCase().contains(q) ||
        (t.holder ?? '').toLowerCase().contains(q) ||
        (t.assignee ?? '').toLowerCase().contains(q) ||
        (t.dispatcher ?? '').toLowerCase().contains(q);
  }

  /// 筛选+排序: default 保持后端/视图原序 (claimable 原序不重排,
  /// B2); 其余排序只在用户显式选择时生效。
  List<FleetTask> _filtered(List<FleetTask> tasks) {
    final List<FleetTask> out = tasks.where(_matches).toList();
    switch (_sort) {
      case 'priority':
        out.sort((FleetTask a, FleetTask b) {
          final int c = b.priority.compareTo(a.priority);
          return c != 0 ? c : a.taskId.compareTo(b.taskId);
        });
      case 'lease':
        out.sort((FleetTask a, FleetTask b) {
          if (a.leaseExpires == null && b.leaseExpires == null) {
            return a.taskId.compareTo(b.taskId);
          }
          if (a.leaseExpires == null) return 1;
          if (b.leaseExpires == null) return -1;
          return a.leaseExpires!.compareTo(b.leaseExpires!);
        });
      case 'title':
        out.sort((FleetTask a, FleetTask b) =>
            (a.title.isEmpty ? a.taskId : a.title)
                .compareTo(b.title.isEmpty ? b.taskId : b.title));
    }
    return out;
  }

  List<String> get _members {
    final Set<String> out = <String>{
      for (final FleetPresenceEntry e in <FleetPresenceEntry>[
        ...widget.board.presenceCore,
        ...widget.board.presenceOthers,
      ])
        if (e.agentId.isNotEmpty) e.agentId,
      for (final FleetTask t in widget.board.tasks) ...<String>[
        if (t.holder != null && t.holder!.isNotEmpty) t.holder!,
        if (t.assignee != null && t.assignee!.isNotEmpty) t.assignee!,
      ],
    };
    return out.toList()..sort();
  }

  Widget _toolbar(BuildContext context) {
    return Wrap(
      spacing: AppSpacing.sm,
      runSpacing: AppSpacing.xs,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: <Widget>[
        SizedBox(
          width: 220,
          child: TextField(
            key: const ValueKey<String>('fleet-search'),
            decoration: InputDecoration(
              isDense: true,
              prefixIcon: const Icon(Icons.search, size: 18),
              hintText: tr('搜标题/卡号/成员'),
            ),
            onChanged: (String v) => setState(() => _query = v),
          ),
        ),
        DropdownButton<String?>(
          key: const ValueKey<String>('fleet-holder-filter'),
          value: _holderFilter,
          hint: Text(tr('全部成员')),
          items: <DropdownMenuItem<String?>>[
            DropdownMenuItem<String?>(
                value: null, child: Text(tr('全部成员'))),
            for (final String m in _members)
              DropdownMenuItem<String?>(value: m, child: Text(m)),
          ],
          onChanged: (String? v) => setState(() => _holderFilter = v),
        ),
        DropdownButton<String>(
          key: const ValueKey<String>('fleet-sort'),
          value: _sort,
          items: <DropdownMenuItem<String>>[
            DropdownMenuItem<String>(
                value: 'default', child: Text(tr('默认序'))),
            DropdownMenuItem<String>(
                value: 'priority', child: Text(tr('优先级'))),
            DropdownMenuItem<String>(
                value: 'lease', child: Text(tr('租约到期'))),
            DropdownMenuItem<String>(
                value: 'title', child: Text(tr('标题'))),
          ],
          onChanged: (String? v) =>
              setState(() => _sort = v ?? 'default'),
        ),
        Tooltip(
          message: widget.onRefresh == null
              ? tr('页面未接刷新通道')
              : tr('刷新任务板'),
          child: IconButton(
            key: const ValueKey<String>('fleet-refresh'),
            icon: _refreshing
                ? const SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(strokeWidth: 2))
                : const Icon(Icons.refresh),
            onPressed: (widget.onRefresh == null || _refreshing)
                ? null
                : () async {
                    setState(() => _refreshing = true);
                    try {
                      await widget.onRefresh!();
                    } catch (e) {
                      if (mounted) {
                        ScaffoldMessenger.of(context).showSnackBar(
                            SnackBar(
                                content:
                                    Text(trf('刷新失败: {0}', <Object?>[e]))));
                      }
                    } finally {
                      if (mounted) setState(() => _refreshing = false);
                    }
                  },
          ),
        ),
        Tooltip(
          message: widget.onCreateTask == null
              ? tr('页面未接建卡通道 (POST /fleet/tasks)')
              : tr('新建任务卡'),
          child: FilledButton.tonal(
            key: const ValueKey<String>('fleet-new-card'),
            style: AppColors.tonalButtonStyle(context),
            onPressed: widget.onCreateTask == null
                ? null
                : () => _showCreateDialog(context),
            child: Text(tr('加卡片')),
          ),
        ),
        OutlinedButton(
          key: const ValueKey<String>('fleet-select-toggle'),
          onPressed: () => setState(() {
            _selecting = !_selecting;
            if (!_selecting) _selected.clear();
          }),
          child: Text(_selecting ? tr('退出多选') : tr('多选')),
        ),
      ],
    );
  }

  Widget _bulkBar(BuildContext context) {
    final List<FleetTask> chosen = widget.board.tasks
        .where((FleetTask t) => _selected.contains(t.taskId))
        .toList();
    final bool hasChannel =
        widget.onBulkTaskAction != null || widget.onTaskAction != null;
    Widget btn(String label, FleetTaskAction action) {
      final bool enabled = chosen.isNotEmpty && hasChannel;
      return Tooltip(
        message: hasChannel ? label : tr('页面未接批量动作通道'),
        child: OutlinedButton(
          key: ValueKey<String>('fleet-bulk-${action.name}'),
          onPressed: enabled ? () => _runBulk(context, action, chosen) : null,
          child: Text(label),
        ),
      );
    }

    return Wrap(
      spacing: AppSpacing.sm,
      runSpacing: AppSpacing.xs,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: <Widget>[
        Text(trf('已选 {0} 张', <Object?>[chosen.length])),
        btn(tr('批量完成'), FleetTaskAction.complete),
        btn(tr('批量取消'), FleetTaskAction.cancel),
        btn(tr('批量改派'), FleetTaskAction.reassign),
        btn(tr('批量催办'), FleetTaskAction.urge),
        TextButton(
          onPressed: () => setState(_selected.clear),
          child: Text(tr('清空选择')),
        ),
      ],
    );
  }

  Future<void> _runBulk(BuildContext context, FleetTaskAction action,
      List<FleetTask> chosen) async {
    String? target;
    String? reason;
    if (action == FleetTaskAction.reassign) {
      target = await _pickMember(context);
      if (target == null || !mounted) return;
    } else if (action != FleetTaskAction.urge) {
      reason = await _confirmReason(
        context,
        action == FleetTaskAction.complete ? tr('批量完成') : tr('批量取消'),
        trf('对已选 {0} 张卡执行, 后端守卫不通过的卡会逐张报错。',
            <Object?>[chosen.length]),
      );
      if (reason == null || !mounted) return;
    }
    setState(() => _busy.addAll(chosen.map((FleetTask t) => t.taskId)));
    int ok = 0;
    final List<String> failed = <String>[];
    try {
      if (widget.onBulkTaskAction != null) {
        await widget.onBulkTaskAction!(action, chosen,
            targetMember: target, reason: reason);
        ok = chosen.length;
      } else {
        for (final FleetTask t in chosen) {
          try {
            await widget.onTaskAction!(FleetTaskActionRequest(
              action: action,
              task: t,
              targetMember: target,
              reason: reason ?? '',
            ));
            ok++;
          } catch (e) {
            failed.add('${t.taskId}: $e');
          }
        }
      }
    } catch (e) {
      failed.add('$e');
    } finally {
      if (mounted) {
        setState(() {
          _busy.removeAll(chosen.map((FleetTask t) => t.taskId));
          if (failed.isEmpty) _selected.clear();
        });
      }
    }
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(failed.isEmpty
            ? trf('批量完成 {0} 张', <Object?>[ok])
            : trf('成功 {0} 张, 失败: {1}',
                <Object?>[ok, failed.join('; ')])),
      ));
    }
  }
}
