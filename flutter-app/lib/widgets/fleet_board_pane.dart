import 'package:flutter/material.dart';

import '../core/errors.dart';
import '../core/fleet_board_views.dart';
import '../core/l10n.dart';
import '../core/models.dart';
import '../theme/app_theme.dart';

/// 舰队板卡片动作 (audit S1b)。后端映射 (fleet-kit main.py 原文):
/// claim/acceptHandoff -> POST /fleet/tasks/{id}/claim (agent 本人);
/// rejectHandoff/restore -> transition open; terminate/cancel ->
/// transition void; suspend -> transition suspended; reassign ->
/// POST /fleet/tasks/{id}/handoff; complete -> POST .../complete;
/// edit -> POST .../amend。urge (催办) 后端无接口, 只走页面注入的
/// 真实通道 (如发消息), 未注入时按钮禁用并 tooltip 说明, 不做假按钮。
/// 删除无后端 DELETE /fleet 路由, 界面只给禁用说明并以作废代替。
enum FleetTaskAction {
  claim,
  acceptHandoff,
  rejectHandoff,
  terminate,
  cancel,
  reassign,
  urge,
  complete,
  edit,
  restore,
  suspend,
}

class FleetTaskActionRequest {
  const FleetTaskActionRequest({
    required this.action,
    required this.task,
    this.targetMember,
    this.reason = '',
    this.change = '',
    this.impact = '',
    this.instructionText = '',
  });
  final FleetTaskAction action;
  final FleetTask task;
  final String? targetMember;
  final String reason;
  final String change;
  final String impact;
  final String instructionText;
}

class FleetTaskDraft {
  const FleetTaskDraft({
    required this.taskId,
    required this.title,
    this.assignee,
    this.reviewer,
    this.acceptance = '',
  });
  final String taskId;
  final String title;
  final String? assignee;
  final String? reviewer;
  final String acceptance;
}

typedef FleetTaskActionCallback = Future<void> Function(
    FleetTaskActionRequest request);
typedef FleetBulkTaskActionCallback = Future<void> Function(
  FleetTaskAction action,
  List<FleetTask> tasks, {
  String? targetMember,
  String? reason,
});

/// taskflow 第 3 步前端任务板五视图 (设计 v2 窄补 B1-B8)。
/// 窄屏分段切换单列, 宽屏 (>=1100) 五列并排, 同一数据源同一
/// 卡组件。数据/决议/验收动作由 TasksPage 注入, 本组件只呈现
/// 与本地视图状态 (默认落点只首次, 手动锁定, SSE 不拽视图 B3)。
class FleetBoardPane extends StatefulWidget {
  const FleetBoardPane({
    super.key,
    required this.board,
    required this.loaded,
    required this.now,
    this.stale = false,
    this.staleFields = const <String>{},
    this.retainedFields = const <String>{},
    this.clockCalibrated = true,
    this.initialView,
    this.reviewingIds = const <String>{},
    this.bulkReviewing = false,
    this.onReview,
    this.onBulkReview,
    this.resolvingIds = const <String>{},
    this.resolveUnsupported = false,
    this.onResolve,
    this.onOpenNamedAcks,
    this.onOpenHubTask,
    this.onViewChanged,
    this.onTaskAction,
    this.onBulkTaskAction,
    this.onCreateTask,
    this.onRefresh,
    this.onOpenMember,
    this.namedAcksLoader,
    this.onVoidNamedAck,
    this.onUrgeNamedAck,
  });

  final FleetBoard board;

  /// 首块 board 是否已到达 (默认落点只在首次到达时应用)。
  final bool loaded;

  /// 校准时钟 now (B6), 页面每 30 秒推进重建。
  final DateTime now;

  /// 整板 stale (拉取失败保留旧板)。
  final bool stale;

  /// 单字段坏形状 stale 集与已保留上次好数据集 (B7)。
  final Set<String> staleFields;
  final Set<String> retainedFields;
  final bool clockCalibrated;

  /// 深链视图 (优先于默认落点)。
  final FleetBoardView? initialView;
  final Set<String> reviewingIds;
  final bool bulkReviewing;
  final void Function(FleetTask task, bool accept)? onReview;
  final VoidCallback? onBulkReview;
  final Set<String> resolvingIds;

  /// 老 Hub 无决议接口 (404): 选项禁用只读 (B4)。
  final bool resolveUnsupported;
  final void Function(FleetQuestion question, String option)? onResolve;
  final VoidCallback? onOpenNamedAcks;
  final void Function(String hubTaskId)? onOpenHubTask;
  final void Function(FleetBoardView view)? onViewChanged;

  /// 卡片动作通道 (页面接 api_client 的 fleet 方法后注入)。
  /// 未注入时对应按钮禁用并 tooltip 说明原因, 不做假按钮。
  final FleetTaskActionCallback? onTaskAction;

  /// 批量动作 (完成/取消/改派/催办, muse 定版)。未注入时逐张
  /// 走 onTaskAction; 两者皆无则批量按钮禁用说明。
  final FleetBulkTaskActionCallback? onBulkTaskAction;
  final Future<void> Function(FleetTaskDraft draft)? onCreateTask;
  final Future<void> Function()? onRefresh;

  /// 在场 chip 点开成员回调; 未注入时本地打开成员详情抽屉
  /// (该成员持有/待接手/派单的卡, 点卡开详情)。
  final void Function(FleetPresenceEntry entry)? onOpenMember;

  /// 未回清单加载/作废/催办通道; onOpenNamedAcks 未注入但给了
  /// loader 时, 未回 chip 直接开带作废/催办的清单抽屉。
  final Future<List<FleetNamedAck>> Function()? namedAcksLoader;
  final Future<void> Function(FleetNamedAck ack, String reason)?
      onVoidNamedAck;
  final Future<void> Function(FleetNamedAck ack)? onUrgeNamedAck;

  @override
  State<FleetBoardPane> createState() => _FleetBoardPaneState();
}

class _FleetBoardPaneState extends State<FleetBoardPane> {
  FleetBoardView _view = FleetBoardView.inProgress;
  bool _manual = false;
  String _query = '';
  String? _holderFilter;
  String _sort = 'default';
  bool _selecting = false;
  bool _refreshing = false;
  final Set<String> _selected = <String>{};
  final Set<String> _busy = <String>{};
  bool _defaultApplied = false;
  final Map<FleetBoardView, ScrollController> _controllers =
      <FleetBoardView, ScrollController>{
    for (final FleetBoardView v in FleetBoardView.values) v: ScrollController(),
  };

  @override
  void initState() {
    super.initState();
    if (widget.initialView != null) {
      _view = widget.initialView!;
      _manual = true;
      _defaultApplied = true;
    } else if (widget.loaded) {
      _applyDefault();
    }
  }

  @override
  void didUpdateWidget(FleetBoardPane oldWidget) {
    super.didUpdateWidget(oldWidget);
    // B3: 默认落点只许首次; 之后刷新/计数变化/新 Q 都不拽视图。
    if (!_defaultApplied && !_manual && widget.loaded) {
      _applyDefault();
    }
  }

  void _applyDefault() {
    final FleetBoardViews views = FleetBoardViews.of(widget.board);
    _view =
        views.ownerBadge > 0 ? FleetBoardView.owner : FleetBoardView.inProgress;
    _defaultApplied = true;
  }

  @override
  void dispose() {
    for (final ScrollController c in _controllers.values) {
      c.dispose();
    }
    super.dispose();
  }

  void _select(FleetBoardView view) {
    setState(() {
      _view = view;
      _manual = true;
      _defaultApplied = true;
    });
    widget.onViewChanged?.call(view);
  }

  String _viewLabel(FleetBoardView view) => switch (view) {
        FleetBoardView.claimable => tr('等人接'),
        FleetBoardView.inProgress => tr('进行中'),
        FleetBoardView.pendingHandoff => tr('待接手'),
        FleetBoardView.inReview => tr('等验收'),
        FleetBoardView.owner => tr('待主人决定'),
      };

  /// 徽标文案 (B7): 正常显数字 (含真 0), 缺失显「?」, 坏形状
  /// 保留上次数字加 stale 点, 无上次好数据显「!」。
  String _badgeText(FleetBoardView view, FleetBoardViews views) {
    final String? field = switch (view) {
      FleetBoardView.claimable => 'claimable',
      FleetBoardView.pendingHandoff => 'pending_handoff',
      FleetBoardView.inReview => 'in_review',
      FleetBoardView.owner => 'questions',
      FleetBoardView.inProgress => null,
    };
    if (field == null) return '${views.badgeFor(view)}';
    final FleetFieldState state = widget.board.fieldState(field);
    if (state == FleetFieldState.missing) return '?';
    if (state == FleetFieldState.bad) {
      // B-2: 保留上次好数据或 tasks 派生兜底的字段显数字加
      // stale 点; 无兜底才显「!」。
      final bool derived =
          field == 'pending_handoff' || field == 'in_review';
      return (derived || widget.retainedFields.contains(field))
          ? '${views.badgeFor(view)}•'
          : '!';
    }
    return '${views.badgeFor(view)}';
  }

  @override
  Widget build(BuildContext context) {
    final FleetBoardViews views = FleetBoardViews.of(widget.board);
    return LayoutBuilder(
      builder: (BuildContext context, BoxConstraints constraints) {
        final bool wide = constraints.maxWidth >= 1100;
        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            _toolbar(context),
            const SizedBox(height: AppSpacing.xs),
            if (_selecting) ...<Widget>[
              _bulkBar(context),
              const SizedBox(height: AppSpacing.xs),
            ],
            _statusBar(context, views),
            const SizedBox(height: AppSpacing.xs),
            _presenceStrip(context),
            const SizedBox(height: AppSpacing.sm),
            if (wide)
              Expanded(child: _wideColumns(context, views))
            else ...<Widget>[
              _segmented(context, views),
              const SizedBox(height: AppSpacing.sm),
              Expanded(child: _viewList(context, views, _view)),
            ],
          ],
        );
      },
    );
  }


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


/// 卡模板六字段区 (docs/card-template-spec.md, PR #517): 详情抽屉
/// 真界面展示指令/交付物/验收标准/不做/变更记录/结论绑定。
/// 旧卡明示无六字段, 残缺卡明示不完整 (fail-closed 口径),
/// 转述指令明示来源不冒充主人原话。
class FleetCardTemplateSection extends StatelessWidget {
  const FleetCardTemplateSection({super.key, required this.task});

  final FleetTask task;

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    Widget head(String s) => Padding(
          padding: const EdgeInsets.only(top: AppSpacing.sm),
          child: Text(s, style: theme.textTheme.titleSmall),
        );
    String pair(Map<String, dynamic> m, String k, String howLabel) {
      final String text = m['text'] is String ? m['text'] as String : '';
      final String how = m[k] is String ? m[k] as String : '';
      final String shown = text.trim().isEmpty ? tr('缺失') : text;
      return how.trim().isEmpty ? shown : '$shown ($howLabel: $how)';
    }

    String changeLine(Map<String, dynamic> c) {
      String s(String k) => c[k] is String ? c[k] as String : '';
      final List<String> meta = <String>[
        if (s('at').isNotEmpty) s('at'),
        if (s('by').isNotEmpty) s('by'),
        if (c['instruction_version'] is num)
          'v${(c['instruction_version'] as num).toInt()}',
      ];
      final String base =
          '· ${s('change')} (${tr('影响')}: ${s('impact')})';
      return meta.isEmpty ? base : '$base · ${meta.join(' · ')}';
    }

    if (task.isLegacyCard) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[head(tr('卡模板')), Text(tr('旧卡, 无六字段'))],
      );
    }
    return Column(
      key: const Key('fleet-card-template'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        head(tr('卡模板')),
        if (task.isPartialSixField)
          Text(tr('六字段不完整, 不能验收'),
              style: theme.textTheme.bodyMedium
                  ?.copyWith(color: theme.colorScheme.error)),
        head(tr('指令')),
        Text(task.instructionText),
        Text(
          task.instructionKind == 'original' &&
                  (task.instructionSource == 'user' ||
                      task.instructionSource == 'owner')
              ? trf('主人原话 · 指令 v{0}', <Object?>[task.instructionVersion])
              : task.instructionKind == 'relay' &&
                      task.instructionSource.trim().isNotEmpty
                  ? trf('转述自 {0} · 指令 v{1}', <Object?>[
                      task.instructionSource,
                      task.instructionVersion,
                    ])
                  : trf('指令来源不明 · 指令 v{0}',
                      <Object?>[task.instructionVersion]),
          style: theme.textTheme.bodySmall,
        ),
        head(tr('交付物')),
        for (final String d in task.deliverables) Text('· $d'),
        head(tr('验收标准')),
        for (final Map<String, dynamic> c in task.acceptanceCriteria)
          Text('· ${pair(c, 'check', tr('怎么验'))}'),
        head(tr('不做')),
        for (final Map<String, dynamic> n in task.nonGoals)
          Text('· ${pair(n, 'judge', tr('怎么判'))}'),
        head(tr('变更记录')),
        if (task.changeLog.isEmpty) Text(tr('无变更')),
        for (final Map<String, dynamic> c in task.changeLog)
          Text(changeLine(c)),
        head(tr('结论绑定')),
        if (task.conclusionVerdict == null)
          Text(tr('尚无结论'))
        else
          Text(trf('{0} · {1} · {2} · 指令 v{3}{4}', <Object?>[
            task.conclusionVerdict ?? '',
            task.conclusionBy ?? '-',
            task.conclusionHead ?? '',
            task.conclusionVersion ?? '-',
            task.conclusionStale ? tr(' · 已过期') : '',
          ])),
      ],
    );
  }
}

/// 待主人决定 Q 卡: 选项按钮/推荐/不可逆/到期默认倒计时/
/// escalated/default_executed 标齐; 不可逆先二次确认 (B4)。
class FleetQuestionCard extends StatelessWidget {
  const FleetQuestionCard({
    super.key,
    required this.question,
    required this.now,
    this.resolving = false,
    this.unsupported = false,
    this.onResolve,
  });

  final FleetQuestion question;
  final DateTime now;

  /// 提交中: 全部选项禁用加进度标, 同一 Q 只发一次在途请求。
  final bool resolving;
  final bool unsupported;
  final void Function(FleetQuestion question, String option)? onResolve;

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final FleetQuestion q = question;
    final List<String> marks = <String>[
      if (!q.reversible) tr('不可逆'),
      if (q.escalated) tr('已升级'),
      if (q.defaultExecuted) tr('已按默认执行'),
    ];
    String? defaultText;
    if (q.defaultOption != null && q.defaultAt != null) {
      final String label = q.options[q.defaultOption] ?? q.defaultOption!;
      final Duration left = q.defaultAt!.toUtc().difference(now.toUtc());
      defaultText = left > Duration.zero
          ? trf('到期默认: {0} ({1} 后)', <Object?>[
              label,
              fleetWaitingText(now, q.defaultAt!).replaceFirst(tr('已等 '), ''),
            ])
          : trf('到期默认: {0} (已到期)', <Object?>[label]);
    }
    return Card(
      margin: EdgeInsets.zero,
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text(q.text, style: theme.textTheme.titleMedium),
            if (marks.isNotEmpty)
              Text(marks.join(' · '),
                  style: theme.textTheme.bodySmall
                      ?.copyWith(color: theme.colorScheme.error)),
            if (defaultText != null)
              Text(defaultText, style: theme.textTheme.bodySmall),
            if (resolving)
              Row(children: <Widget>[
                const SizedBox(
                  width: 14,
                  height: 14,
                  child: CircularProgressIndicator(strokeWidth: 2),
                ),
                const SizedBox(width: AppSpacing.sm),
                Text(tr('提交中…')),
              ]),
            const SizedBox(height: AppSpacing.sm),
            Wrap(
              spacing: AppSpacing.sm,
              runSpacing: AppSpacing.sm,
              children: <Widget>[
                for (final MapEntry<String, String> option in q.options.entries)
                  FilledButton.tonal(
                    style: AppColors.tonalButtonStyle(context),
                    onPressed: (resolving || unsupported || onResolve == null)
                        ? null
                        : () => _pick(context, option),
                    child: Text(
                      q.recommendation == option.key
                          ? trf('{0} (推荐)', <Object?>[
                              option.value.isEmpty ? option.key : option.value
                            ])
                          : (option.value.isEmpty ? option.key : option.value),
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _pick(
      BuildContext context, MapEntry<String, String> option) async {
    if (!question.reversible) {
      final bool? ok = await showDialog<bool>(
        context: context,
        builder: (BuildContext dialogContext) => AlertDialog(
          title: Text(tr('确认决定')),
          content: Text(trf('选择「{0}」。不可逆, 提交后不能改。', <Object?>[
            option.value.isEmpty ? option.key : option.value,
          ])),
          actions: <Widget>[
            TextButton(
              onPressed: () => Navigator.pop(dialogContext, false),
              child: Text(tr('取消')),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(dialogContext, true),
              child: Text(tr('确认提交')),
            ),
          ],
        ),
      );
      if (ok != true) return;
    }
    onResolve?.call(question, option.key);
  }
}

/// 未回清单抽屉 (B8): tenant 身份查全部, 只读无 ack/void 入口,
/// 403 显无权不显空清单, 渲染上限 100 条展开不丢条, 计数以
/// board.named_acks_open 为准不一致明示。
Future<void> showFleetNamedAcksSheet(
  BuildContext context, {
  required Future<List<FleetNamedAck>> Function() loader,
  required int? expectedCount,
  required DateTime now,
  Future<void> Function(FleetNamedAck ack, String reason)? onVoid,
  Future<void> Function(FleetNamedAck ack)? onUrge,
}) {
  return showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    builder: (BuildContext sheetContext) => _NamedAcksSheet(
      loader: loader,
      expectedCount: expectedCount,
      now: now,
      onVoid: onVoid,
      onUrge: onUrge,
    ),
  );
}

class _NamedAcksSheet extends StatefulWidget {
  const _NamedAcksSheet({
    required this.loader,
    required this.expectedCount,
    required this.now,
    this.onVoid,
    this.onUrge,
  });

  final Future<List<FleetNamedAck>> Function() loader;
  final int? expectedCount;
  final DateTime now;

  /// 作废 (POST /fleet/named-acks/{ref}/void, tenant/lead 可) 与
  /// 催办 (后端无催办接口, 页面注入真实发消息通道) 回调;
  /// 未注入时不显按钮, 清单保持只读 (B8), 不做假按钮。
  /// ack 只认被点名人本人, 本抽屉永不代 ack。
  final Future<void> Function(FleetNamedAck ack, String reason)? onVoid;
  final Future<void> Function(FleetNamedAck ack)? onUrge;

  @override
  State<_NamedAcksSheet> createState() => _NamedAcksSheetState();
}

class _NamedAcksSheetState extends State<_NamedAcksSheet> {
  late Future<List<FleetNamedAck>> _future;
  bool _expanded = false;

  @override
  void initState() {
    super.initState();
    _future = widget.loader();
  }

  void _reload() {
    setState(() {
      _future = widget.loader();
      _expanded = false;
    });
  }

  Future<void> _urge(BuildContext context, FleetNamedAck r) async {
    try {
      await widget.onUrge!(r);
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text(trf('已催办 {0}', <Object?>[r.namedFor]))));
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text(trf('催办失败: {0}', <Object?>[e]))));
      }
    }
  }

  Future<void> _void(BuildContext context, FleetNamedAck r) async {
    final TextEditingController ctl = TextEditingController();
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext d) => AlertDialog(
        title: Text(tr('取消此条未回')),
        content: Column(mainAxisSize: MainAxisSize.min, children: <Widget>[
          Text(trf('{0} 的未回记录将取消, 不再计数。', <Object?>[r.namedFor])),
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
              child: Text(tr('确认取消'))),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    try {
      await widget.onVoid!(r, ctl.text.trim());
      if (mounted) _reload();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text(trf('取消失败: {0}', <Object?>[e]))));
      }
    }
  }

  void _showAckDetail(BuildContext context, FleetNamedAck r) {
    showDialog<void>(
      context: context,
      builder: (BuildContext d) => AlertDialog(
        title: Text(trf('点名记录: {0}', <Object?>[r.namedFor])),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text(trf('来自: {0}', <Object?>[r.sender])),
            Text(trf('渠道: {0}', <Object?>[r.channel])),
            Text(trf('消息引用: {0}', <Object?>[r.messageRef])),
            Text(trf('状态: {0}', <Object?>[r.state])),
            Text(r.createdAt == null
                ? tr('等待时长未知')
                : fleetWaitingText(r.createdAt!, widget.now)),
            if (r.remindedAt != null) Text(tr('已提醒')),
            if (r.escalatedAt != null) Text(tr('已升级')),
            Text(tr('确认收到只认被点名人本人, 主人不能代确认。')),
          ],
        ),
        actions: <Widget>[
          if (widget.onUrge != null)
            TextButton(
              onPressed: () {
                Navigator.pop(d);
                _urge(context, r);
              },
              child: Text(tr('催办')),
            ),
          if (widget.onVoid != null)
            TextButton(
              onPressed: () {
                Navigator.pop(d);
                _void(context, r);
              },
              child: Text(tr('取消此条')),
            ),
          FilledButton(
              onPressed: () => Navigator.pop(d), child: Text(tr('关闭'))),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      child: SizedBox(
        height: MediaQuery.of(context).size.height * 0.7,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Padding(
              padding: const EdgeInsets.all(AppSpacing.md),
              child: Row(children: <Widget>[
                Expanded(
                  child: Text(tr('未回清单'),
                      style: Theme.of(context).textTheme.titleMedium),
                ),
                IconButton(
                  icon: const Icon(Icons.refresh),
                  tooltip: tr('刷新'),
                  onPressed: _reload,
                ),
                IconButton(
                  key: const Key('fleet-sheet-close-acks'),
                  icon: const Icon(Icons.close),
                  tooltip: tr('关闭'),
                  onPressed: () => Navigator.of(context).pop(),
                ),
              ]),
            ),
            Expanded(
              child: FutureBuilder<List<FleetNamedAck>>(
                future: _future,
                builder: (BuildContext context,
                    AsyncSnapshot<List<FleetNamedAck>> snapshot) {
                  if (snapshot.connectionState == ConnectionState.waiting) {
                    return const Center(child: CircularProgressIndicator());
                  }
                  if (snapshot.hasError) {
                    final Object error = snapshot.error!;
                    final bool forbidden =
                        error is ApiException && error.statusCode == 403;
                    return Center(
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: <Widget>[
                          Text(forbidden ? tr('无权查看未回清单') : tr('未回清单没拉到, 请重试')),
                          const SizedBox(height: AppSpacing.sm),
                          FilledButton(
                            onPressed: _reload,
                            child: Text(tr('重试')),
                          ),
                        ],
                      ),
                    );
                  }
                  final List<FleetNamedAck> rows =
                      snapshot.data ?? const <FleetNamedAck>[];
                  final int shown =
                      _expanded || rows.length <= 100 ? rows.length : 100;
                  return Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      if (widget.expectedCount != null &&
                          widget.expectedCount != rows.length)
                        Padding(
                          padding: const EdgeInsets.symmetric(
                              horizontal: AppSpacing.md),
                          child: Text(
                            trf('清单 {0} 条与计数 {1} 不一致, 以计数为准',
                                <Object?>[rows.length, widget.expectedCount]),
                            style: Theme.of(context).textTheme.bodySmall,
                          ),
                        ),
                      Expanded(
                        child: rows.isEmpty
                            ? Center(child: Text(tr('暂无未回')))
                            : ListView.builder(
                                itemCount: shown,
                                itemBuilder: (BuildContext context, int i) {
                                  final FleetNamedAck r = rows[i];
                                  final List<String> marks = <String>[
                                    if (r.remindedAt != null) tr('已提醒'),
                                    if (r.escalatedAt != null) tr('已升级'),
                                  ];
                                  return ListTile(
                                    key: ValueKey<String>(
                                        'fleet-ack-${r.messageRef}-${r.namedFor}'),
                                    onTap: () => _showAckDetail(context, r),
                                    trailing: (widget.onVoid == null &&
                                            widget.onUrge == null)
                                        ? const Icon(Icons.chevron_right)
                                        : Row(
                                            mainAxisSize: MainAxisSize.min,
                                            children: <Widget>[
                                              if (widget.onUrge != null)
                                                IconButton(
                                                  key: ValueKey<String>(
                                                      'fleet-ack-urge-${r.namedFor}'),
                                                  icon: const Icon(
                                                      Icons.notifications_active_outlined),
                                                  tooltip: tr('催办'),
                                                  onPressed: () =>
                                                      _urge(context, r),
                                                ),
                                              if (widget.onVoid != null)
                                                IconButton(
                                                  key: ValueKey<String>(
                                                      'fleet-ack-void-${r.namedFor}'),
                                                  icon: const Icon(
                                                      Icons.block_outlined),
                                                  tooltip: tr('取消此条'),
                                                  onPressed: () =>
                                                      _void(context, r),
                                                ),
                                            ],
                                          ),
                                    title: Text(trf('{0} 未回', <Object?>[
                                      r.namedFor.isEmpty
                                          ? tr('未知')
                                          : r.namedFor,
                                    ])),
                                    subtitle: Text(
                                      trf('来自 {0} · {1} · {2}{3}', <Object?>[
                                        r.sender.isEmpty ? tr('未知') : r.sender,
                                        r.channel.isEmpty
                                            ? tr('未知渠道')
                                            : r.channel,
                                        r.createdAt == null
                                            ? tr('等待时长未知')
                                            : fleetWaitingText(
                                                r.createdAt!, widget.now),
                                        marks.isEmpty
                                            ? ''
                                            : ' · ${marks.join(' · ')}',
                                      ]),
                                    ),
                                  );
                                },
                              ),
                      ),
                      if (!_expanded && rows.length > 100)
                        Padding(
                          padding: const EdgeInsets.all(AppSpacing.md),
                          child: FilledButton.tonal(
                            style: AppColors.tonalButtonStyle(context),
                            onPressed: () => setState(() => _expanded = true),
                            child: Text(trf('还有 {0} 条, 点开全部',
                                <Object?>[rows.length - 100])),
                          ),
                        ),
                    ],
                  );
                },
              ),
            ),
          ],
        ),
      ),
    );
  }
}
