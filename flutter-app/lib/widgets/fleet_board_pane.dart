import 'package:flutter/material.dart';

import '../core/errors.dart';
import '../core/fleet_board_views.dart';
import '../core/l10n.dart';
import '../core/models.dart';
import '../theme/app_theme.dart';

part 'fleet_board_pane_state_toolbar.dart';
part 'fleet_board_pane_state_actions.dart';
part 'fleet_board_pane_state_status.dart';
part 'fleet_board_pane_state_columns.dart';
part 'fleet_board_pane_card.dart';
part 'fleet_board_pane_template_question.dart';
part 'fleet_board_pane_acks.dart';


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

/// fleet_board_pane 拆分 (2026-12-31): 状态字段与生命周期留门面类,
/// 方法按域逐字搬进 part mixin; core 抽象声明字段与跨域方法,
/// 公开 API 与行为不变。
abstract class _FleetBoardPaneStateCore extends State<FleetBoardPane> {
  FleetBoardView get _view; // ignore: unused_element
  String get _query; // ignore: unused_element
  set _query(String value); // ignore: unused_element
  String? get _holderFilter; // ignore: unused_element
  set _holderFilter(String? value); // ignore: unused_element
  String get _sort; // ignore: unused_element
  set _sort(String value); // ignore: unused_element
  bool get _selecting; // ignore: unused_element
  set _selecting(bool value); // ignore: unused_element
  bool get _refreshing; // ignore: unused_element
  set _refreshing(bool value); // ignore: unused_element
  Set<String> get _selected; // ignore: unused_element
  Set<String> get _busy; // ignore: unused_element
  Map<FleetBoardView, ScrollController> get _controllers; // ignore: unused_element
  void _select(FleetBoardView view); // ignore: unused_element
  String _viewLabel(FleetBoardView view); // ignore: unused_element
  String _badgeText(FleetBoardView view, FleetBoardViews views); // ignore: unused_element
  bool _matches(FleetTask t); // ignore: unused_element
  List<FleetTask> _filtered(List<FleetTask> tasks); // ignore: unused_element
  List<String> get _members; // ignore: unused_element
  Widget _toolbar(BuildContext context); // ignore: unused_element
  Widget _bulkBar(BuildContext context); // ignore: unused_element
  Future<void> _runBulk(BuildContext context, FleetTaskAction action, List<FleetTask> chosen); // ignore: unused_element
  Future<void> _dispatch(BuildContext context, FleetTaskActionRequest req, String okText); // ignore: unused_element
  Future<String?> _confirmReason(BuildContext context, String title, String body); // ignore: unused_element
  Future<String?> _pickMember(BuildContext context); // ignore: unused_element
  Future<void> _showCreateDialog(BuildContext context, {FleetTask? copyFrom}); // ignore: unused_element, unused_element_parameter
  Future<void> _showEditDialog(BuildContext context, FleetTask task); // ignore: unused_element
  List<Widget> _cardActions(BuildContext context, FleetTask task); // ignore: unused_element
  Widget _statusBar(BuildContext context, FleetBoardViews views); // ignore: unused_element
  void _showReadOnlyList(BuildContext context, String title, List<FleetTask> tasks); // ignore: unused_element
  Widget _presenceStrip(BuildContext context); // ignore: unused_element
  void _showMemberSheet(BuildContext context, FleetPresenceEntry e); // ignore: unused_element
  Widget _segmented(BuildContext context, FleetBoardViews views); // ignore: unused_element
  Widget _wideColumns(BuildContext context, FleetBoardViews views); // ignore: unused_element
  Widget _viewList(BuildContext context, FleetBoardViews views, FleetBoardView view); // ignore: unused_element
  Widget _section(String text); // ignore: unused_element
  Widget _banner(String text); // ignore: unused_element
  Widget _empty(String text); // ignore: unused_element
  FleetTaskCard _card(BuildContext context, FleetTask task, {String? extraMark}); // ignore: unused_element, unused_element_parameter
  List<Widget Function()> _viewItems(BuildContext context, FleetBoardViews views, FleetBoardView view); // ignore: unused_element
}

class _FleetBoardPaneState extends _FleetBoardPaneStateCore
    with _FleetBoardPaneToolbarMixin,
        _FleetBoardPaneActionsMixin,
        _FleetBoardPaneStatusMixin,
        _FleetBoardPaneColumnsMixin {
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
}
