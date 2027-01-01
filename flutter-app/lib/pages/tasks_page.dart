import 'dart:async';
import 'dart:math';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/api_client.dart';
import '../core/auth_store.dart';
import '../core/errors.dart';
import '../core/event_stream.dart';
import '../core/event_stream_fallback.dart';
import '../core/fleet_board_views.dart';
import '../core/models.dart';
import '../core/subscription_status.dart';
import '../core/vendor_logos.dart';
import '../theme/app_theme.dart';
import '../widgets/app_top_bar.dart';
import '../widgets/fleet_board_pane.dart';
import '../widgets/motion.dart';
import '../core/seed_agents.dart' show kSeedAgentIds;
import 'task_detail_page.dart';
import '../core/l10n.dart';
import '../core/app_log.dart';

part 'tasks_page_load.dart';
part 'tasks_page_questions.dart';
part 'tasks_page_create.dart';
part 'tasks_page_fleet.dart';
part 'tasks_page_fleet_nav.dart';
part 'tasks_page_actions.dart';
part 'tasks_page_toolbar.dart';
part 'tasks_page_sections.dart';
part 'tasks_page_item.dart';
part 'tasks_page_dialog.dart';

class TasksPage extends ConsumerStatefulWidget {
  const TasksPage({super.key, this.initialView});

  /// 深链视图 (taskflow 第 3 步 B3); 为空时读 Uri ?view= 参数,
  /// 再为空走首次默认落点。
  final FleetBoardView? initialView;

  @override
  ConsumerState<TasksPage> createState() => _TasksPageState();
}


/// tasks_page 拆分 (2026-12-31): 状态字段与生命周期/build 留门面类,
/// 方法按域逐字搬进 part mixin; core 抽象声明字段与跨域方法,
/// 公开 API 与行为不变。
abstract class _TasksPageStateCore extends ConsumerState<TasksPage> {
  List<TaskItem> get _tasks; // ignore: unused_element
  set _tasks(List<TaskItem> value); // ignore: unused_element
  _TaskFilter get _filter; // ignore: unused_element
  set _filter(_TaskFilter value); // ignore: unused_element
  String get _sort; // ignore: unused_element
  set _sort(String value); // ignore: unused_element
  String? get _agentFilter; // ignore: unused_element
  set _agentFilter(String? value); // ignore: unused_element
  bool get _selecting; // ignore: unused_element
  set _selecting(bool value); // ignore: unused_element
  Set<String> get _selected; // ignore: unused_element
  FleetBoard get _fleet; // ignore: unused_element
  set _fleet(FleetBoard value); // ignore: unused_element
  int get _fleetGeneration; // ignore: unused_element
  set _fleetGeneration(int value); // ignore: unused_element
  bool get _fleetStale; // ignore: unused_element
  set _fleetStale(bool value); // ignore: unused_element
  bool get _fleetLoaded; // ignore: unused_element
  set _fleetLoaded(bool value); // ignore: unused_element
  Set<String> get _fleetStaleFields; // ignore: unused_element
  set _fleetStaleFields(Set<String> value); // ignore: unused_element
  Set<String> get _fleetRetainedFields; // ignore: unused_element
  set _fleetRetainedFields(Set<String> value); // ignore: unused_element
  FleetServerClock get _clock; // ignore: unused_element
  Timer? get _clockTimer; // ignore: unused_element
  set _clockTimer(Timer? value); // ignore: unused_element
  Set<String> get _resolvingQuestionIds; // ignore: unused_element
  bool get _resolveUnsupported; // ignore: unused_element
  set _resolveUnsupported(bool value); // ignore: unused_element
  bool get _fleetRefreshing; // ignore: unused_element
  set _fleetRefreshing(bool value); // ignore: unused_element
  bool get _bulkReviewing; // ignore: unused_element
  set _bulkReviewing(bool value); // ignore: unused_element
  Set<String> get _reviewingTaskIds; // ignore: unused_element
  bool get _loading; // ignore: unused_element
  set _loading(bool value); // ignore: unused_element
  bool get _boardExpanded; // ignore: unused_element
  set _boardExpanded(bool value); // ignore: unused_element
  String? get _expandedTaskId; // ignore: unused_element
  set _expandedTaskId(String? value); // ignore: unused_element
  String? get _errorMessage; // ignore: unused_element
  set _errorMessage(String? value); // ignore: unused_element
  String get _query; // ignore: unused_element
  set _query(String value); // ignore: unused_element
  Timer? get _searchDebounce; // ignore: unused_element
  set _searchDebounce(Timer? value); // ignore: unused_element
  EventStream? get _eventStream; // ignore: unused_element
  set _eventStream(EventStream? value); // ignore: unused_element
  StreamSubscription<HubEvent>? get _eventSubscription; // ignore: unused_element
  set _eventSubscription(StreamSubscription<HubEvent>? value); // ignore: unused_element
  StreamSubscription<EventStreamStatus>? get _statusSubscription; // ignore: unused_element
  set _statusSubscription(StreamSubscription<EventStreamStatus>? value); // ignore: unused_element
  Timer? get _refreshDebounce; // ignore: unused_element
  set _refreshDebounce(Timer? value); // ignore: unused_element
  bool get _streamLive; // ignore: unused_element
  set _streamLive(bool value); // ignore: unused_element
  bool get _fallbackPolling; // ignore: unused_element
  set _fallbackPolling(bool value); // ignore: unused_element
  EventStreamFallback get _fallback; // ignore: unused_element
  bool get _suppressFleetRefresh; // ignore: unused_element
  set _suppressFleetRefresh(bool value); // ignore: unused_element
  void _startEventStream(); // ignore: unused_element
  void _scheduleRefresh(); // ignore: unused_element
  Future<void> _loadTasks({required bool showSpinner}); // ignore: unused_element
  Future<bool> _loadFleet(); // ignore: unused_element
  Future<void> _retryRefresh(); // ignore: unused_element
  String? _questionBlockReason(FleetQuestion q); // ignore: unused_element
  Future<void> _pickQuestionOption(FleetQuestion q, MapEntry<String, String> option); // ignore: unused_element
  Widget _buildOwnerQuestions(); // ignore: unused_element
  Future<List<Map<String, dynamic>>> _loadAgents(); // ignore: unused_element
  Future<void> _openNewTaskDialog(); // ignore: unused_element
  Future<void> _submitNewTask(_NewTaskFormResult form); // ignore: unused_element
  Future<void> _reviewFleetTask(FleetTask task, bool accept); // ignore: unused_element
  Future<void> _acceptAllOwnerReview(); // ignore: unused_element
  Future<void> _resolveQuestion(FleetQuestion question, String option); // ignore: unused_element
  void _openNamedAcks(); // ignore: unused_element
  Future<void> _refreshFleetAfterAction(); // ignore: unused_element
  Future<String?> _resolveAgentId(String member); // ignore: unused_element
  Future<void> _urgeMember(String member, String text); // ignore: unused_element
  Future<void> _runFleetTaskAction(FleetTaskActionRequest req); // ignore: unused_element
  Future<void> _runBulkFleetTaskAction(FleetTaskAction action, List<FleetTask> tasks, {String? targetMember, String? reason}); // ignore: unused_element, unused_element_parameter
  List<TaskItem> get _visibleTasks; // ignore: unused_element
  Future<void> _runFleetTaskActionNoRefresh(FleetTaskActionRequest req); // ignore: unused_element
  Future<void> _createFleetCard(FleetTaskDraft draft); // ignore: unused_element
  Future<void> _voidNamedAck(FleetNamedAck ack, String reason); // ignore: unused_element
  Future<void> _urgeNamedAck(FleetNamedAck ack); // ignore: unused_element
  void _openFleetMember(FleetPresenceEntry entry); // ignore: unused_element
  Future<void> _openHubTask(String hubTaskId); // ignore: unused_element
  Future<void> _openNewFleetCardDialog(); // ignore: unused_element
  int _countFor(_TaskFilter f); // ignore: unused_element
  bool _matches(TaskItem t, _TaskFilter f); // ignore: unused_element
  Future<bool> _confirm(String title, String body); // ignore: unused_element
  Future<void> _archiveOne(TaskItem task, bool archived); // ignore: unused_element
  Future<void> _deleteOne(TaskItem task); // ignore: unused_element
  Future<void> _taskAction(TaskItem task, String action); // ignore: unused_element
  Future<void> _batch(bool delete); // ignore: unused_element
  Widget _buildToolbar(); // ignore: unused_element
  bool _personMatch(String? agentId); // ignore: unused_element
  Widget _buildThreeCells(); // ignore: unused_element
  Widget _buildHubSection(); // ignore: unused_element
  /// #k0v13z: 每次表单提交一个派发键 (uuid v4), 重试复用同一个,
  /// Hub 以 (租户, 键) 去重, 超时重试不会建出第二个任务。
  static String _newDispatchKey() {
    final Random rnd = Random.secure();
    final List<int> b = List<int>.generate(16, (_) => rnd.nextInt(256));
    b[6] = (b[6] & 0x0f) | 0x40;
    b[8] = (b[8] & 0x3f) | 0x80;
    String h(int i) => b[i].toRadixString(16).padLeft(2, '0');
    final String s = List<String>.generate(16, h).join();
    return '${s.substring(0, 8)}-${s.substring(8, 12)}-${s.substring(12, 16)}-'
        '${s.substring(16, 20)}-${s.substring(20)}';
  }

}

class _TasksPageState extends _TasksPageStateCore
    with _TasksPageLoadMixin, _TasksPageQuestionsMixin, _TasksPageCreateMixin, _TasksPageFleetMixin, _TasksPageFleetNavMixin, _TasksPageActionsMixin, _TasksPageToolbarMixin, _TasksPageSectionsMixin {
  List<TaskItem> _tasks = [];
  // #wff3cu: 分类筛选 (默认未完成) + 排序 + Agent 筛选 + 批量选择。
  _TaskFilter _filter = _TaskFilter.open;
  String _sort = 'newest';
  String? _agentFilter;
  bool _selecting = false;
  final Set<String> _selected = <String>{};
  // P0 舰队: 心跳表 / 租约 / 待审 (GET /fleet/board); 拉取失败不挡任务列表。
  FleetBoard _fleet = FleetBoard.empty;
  // B-P1-R2 肢3: 与 approvals 页同形代次守卫 + stale 标记, 慢旧
  // GET 后到不得覆盖新板复活已验收卡。
  int _fleetGeneration = 0;
  bool _fleetStale = false;
  bool _fleetLoaded = false;
  Set<String> _fleetStaleFields = const <String>{};
  Set<String> _fleetRetainedFields = const <String>{};
  // B6 校准时钟: board 响应 server_time/Date 头锚 + 单调流逝,
  // 30 秒粒度重算倒计时。
  final FleetServerClock _clock = FleetServerClock();
  Timer? _clockTimer;
  final Set<String> _resolvingQuestionIds = <String>{};
  bool _resolveUnsupported = false;
  bool _fleetRefreshing = false;
  bool _bulkReviewing = false;
  // P4: 单卡验收 in-flight 集, 与批量互斥查在途, 防双入口并发。
  final Set<String> _reviewingTaskIds = <String>{};
  bool _loading = true;
  bool _boardExpanded = false; // agent 五视图默认折叠
  String? _expandedTaskId; // 三格一行摘要展开 (同时一条)
  String? _errorMessage;
  String _query = '';
  Timer? _searchDebounce;

  // 实时推送: 收到任务相关事件即刷新列表; 30s 轮询只在 SSE 断开超过
  // AppConfig.eventStreamFallbackAfter 未恢复时才启用 (回退)。
  EventStream? _eventStream;
  StreamSubscription<HubEvent>? _eventSubscription;
  StreamSubscription<EventStreamStatus>? _statusSubscription;
  Timer? _refreshDebounce;
  bool _streamLive = false;
  bool _fallbackPolling = false;
  late final EventStreamFallback _fallback = EventStreamFallback(
    onPoll: () => _loadTasks(showSpinner: false),
    onPollingChanged: (bool polling) {
      if (mounted) setState(() => _fallbackPolling = polling);
    },
  );

  @override
  void initState() {
    super.initState();
    _loadTasks(showSpinner: true);
    _startEventStream();
    _clockTimer = Timer.periodic(const Duration(seconds: 30), (_) {
      if (mounted) setState(() {});
    });
  }

  @override
  void dispose() {
    _refreshDebounce?.cancel();
    _searchDebounce?.cancel();
    _clockTimer?.cancel();
    _fallback.dispose();
    unawaited(_eventSubscription?.cancel());
    unawaited(_statusSubscription?.cancel());
    unawaited(_eventStream?.dispose());
    super.dispose();
  }
  bool _suppressFleetRefresh = false;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Padding(
        padding: PageHeader.pagePadding,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            PageHeader(
              title: tr('任务'),
              // 连接模式指示: 实时 = 事件驱动; 离线-轮询中 = SSE 断开超 30s 的回退。
              titleTrailing: Text(
                _streamLive
                    ? tr('实时')
                    : (_fallbackPolling ? tr('离线-轮询中') : tr('重连中')),
                style: Theme.of(context).textTheme.bodySmall,
              ),
              actions: <Widget>[
                OutlinedButton.icon(
                  onPressed: _openNewFleetCardDialog,
                  icon: const Icon(Icons.assignment_add),
                  label: Text(tr('新建任务卡')),
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.md),
            if (_fleetStale ||
                _fleetStaleFields.isNotEmpty ||
                _fleetRetainedFields.isNotEmpty)
              Padding(
                key: const Key('fleet-stale-banner'),
                padding: const EdgeInsets.only(bottom: AppSpacing.sm),
                child: Row(children: <Widget>[
                  Expanded(
                    child: Text(
                      _fleetStale
                          ? tr('任务板刷新失败, 显示的是上次数据, 决议与验收请先刷新')
                          : tr('任务板部分数据未更新, 显示的是上次数据'),
                      style: Theme.of(context)
                          .textTheme
                          .bodySmall
                          ?.copyWith(color: AppColors.statusAmber),
                    ),
                  ),
                  OutlinedButton.icon(
                    key: const Key('fleet-stale-retry'),
                    onPressed: _fleetRefreshing ? null : _retryRefresh,
                    icon: const Icon(Icons.refresh, size: 16),
                    label: Text(_fleetRefreshing ? tr('刷新中…') : tr('重试刷新')),
                  ),
                ]),
              ),
            ConstrainedBox(
              constraints: const BoxConstraints(maxHeight: 260),
              child: SingleChildScrollView(child: _buildOwnerQuestions()),
            ),
            const SizedBox(height: AppSpacing.sm),
            // 人看三格置顶 (2026-12-22 主人定)。
            // 不设高度帽: 220 内滚会把点开的详情遮在折线下只露边。
            // 三格每格最多 5 行, 自然高有限, 展开直接撑开。
            _buildThreeCells(),
            const SizedBox(height: AppSpacing.sm),
            // agent 五视图默认折叠成入口行, 点开展开。
            InkWell(
              onTap: () => setState(() => _boardExpanded = !_boardExpanded),
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: AppSpacing.sm),
                child: Row(children: <Widget>[
                  Icon(_boardExpanded ? Icons.expand_less : Icons.expand_more),
                  const SizedBox(width: AppSpacing.sm),
                  Expanded(child: Text(trf('任务板 (agent 视图) 等验收 {0} · 待接手 {1} · 租约中 {2}',
                      <Object?>[_fleet.inReviewTasks.length, _fleet.pendingHandoffTasks.length, _fleet.leasedTasks.length]))),
                  if (_fleetStale) Text(tr('等验收的任务没拉到, 可能还有待处理事项')),
                ]),
              ),
            ),
            if (_boardExpanded)
              Expanded(
                child: FleetBoardPane(
                board: _fleet,
                loaded: _fleetLoaded,
                now: _clock.now(),
                stale: _fleetStale,
                staleFields: _fleetStaleFields,
                retainedFields: _fleetRetainedFields,
                clockCalibrated: _clock.calibrated,
                initialView: _deepLinkView,
                reviewingIds: _reviewingTaskIds,
                bulkReviewing: _bulkReviewing,
                onReview: _reviewFleetTask,
                onBulkReview: _acceptAllOwnerReview,
                resolvingIds: _resolvingQuestionIds,
                resolveUnsupported: _resolveUnsupported,
                onResolve: _resolveQuestion,
                onOpenNamedAcks: _openNamedAcks,
                  onOpenHubTask: _openHubTask,
                  onTaskAction: _runFleetTaskAction,
                  onBulkTaskAction: _runBulkFleetTaskAction,
                  onCreateTask: _createFleetCard,
                  onRefresh: _retryRefresh,
                  onOpenMember: _openFleetMember,
                  namedAcksLoader: () =>
                      ref.read(apiClientProvider).listNamedAcks(),
                  onVoidNamedAck: _voidNamedAck,
                  onUrgeNamedAck: _urgeNamedAck,
                ),
              ),
            const Divider(),
            Expanded(child: _buildHubSection()),
          ],
        ),
      ),
    );
  }
}
