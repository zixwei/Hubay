import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/api_client.dart';
import '../core/auth_store.dart';
import '../core/connect_instruction.dart';
import '../core/connectable_agents.dart';
import '../core/errors.dart';
import '../core/event_stream.dart';
import '../core/event_stream_fallback.dart';
import '../core/models.dart';
import '../core/tunnel.dart';
import '../core/seed_agents.dart' show kSeedAgentIds;
import '../theme/app_theme.dart';
import '../widgets/app_top_bar.dart';
import '../widgets/content_column.dart';
import '../core/l10n.dart';
import '../core/app_log.dart';
import '../core/time_format.dart';

part 'approvals_page_load.dart';
part 'approvals_page_decide.dart';
part 'approvals_page_grants.dart';
part 'approvals_page_members.dart';
part 'approvals_page_perms.dart';
part 'approvals_page_dialogs.dart';
part 'approvals_page_card.dart';

enum _ApprovalFilter { all, pending, needsInfo, granted, denied, revoked, withdrawn, expired }

/// QA/测试卡判定 (muse 2026-12-27 定版): 权限页只显示主人能
/// 批/拒的待审, QA 卡过滤隐藏不删数据 (任务页仍可见)。
/// 只认明确标记: QA 作独立词元 (QA卡/[QA]/qa-card 等) 或
/// 标题含「测试卡」, 不误伤标题带「测试」二字的真实工作卡。
bool isQaReviewTask(FleetTask task) {
  final String title = task.title.trim().toLowerCase();
  final String id = task.taskId.trim().toLowerCase();
  if (title.contains('测试卡') || title.contains('qa卡')) return true;
  final RegExp qaToken = RegExp(r'(^|[^a-z])qa([^a-z]|$)');
  return qaToken.hasMatch(title) || qaToken.hasMatch(id);
}

/// 待接入成员加载状态: 只有成功加载过才算 settled。未 settled 时
/// 不得宣称「全部处理完了/暂无审批」——成员准入还未知 (B1)。
enum _MembersState { loading, loaded, failed }

// 批准成功相位: 短暂展示对勾+已批准, 供 AnimatedSwitcher 形变切换。
// 空闲/处理中由 _decidingIds 表达, 不设未用枚举值 (analyze unused_field)。
enum _ApprovePhase { success }

class ApprovalsPage extends ConsumerStatefulWidget {
  const ApprovalsPage({super.key, this.eventStream});

  /// 测试注入假 SSE 流 (与 AgentsPage 同形); 为空时自建真流。
  final EventStream? eventStream;

  @override
  ConsumerState<ApprovalsPage> createState() => _ApprovalsPageState();
}

const String _actionCardOperation = 'fleet.action_card';

// 与后端 ALWAYS_ALLOW_OPERATIONS 对齐: 只有例行消息/状态动作可
// 始终允许, 操作卡/预算/工作流/花钱删除类不出现此按钮。
const Set<String> _alwaysAllowOperations = <String>{
  'rest.send_task',
  'rest.send_message',
  'rest.group_send',
  'rest.post_blackboard',
  'rest.update_task_status',
  'mcp.send_task',
  'mcp.send_message',
  'mcp.group_send',
  'mcp.post_blackboard',
  'mcp.update_task_status',
};

/// approvals_page 拆分 (2026-12-31): 状态字段与生命周期/build 留门面类,
/// 方法按域逐字搬进 part mixin; core 抽象声明字段与跨域方法,
/// 公开 API 与行为不变。
abstract class _ApprovalsPageStateCore extends ConsumerState<ApprovalsPage> {
  List<Approval> get _approvals; // ignore: unused_element
  set _approvals(List<Approval> value); // ignore: unused_element
  List<Agent> get _pendingMembers; // ignore: unused_element
  set _pendingMembers(List<Agent> value); // ignore: unused_element
  FleetBoard get _fleet; // ignore: unused_element
  set _fleet(FleetBoard value); // ignore: unused_element
  int get _fleetGeneration; // ignore: unused_element
  set _fleetGeneration(int value); // ignore: unused_element
  bool get _fleetLoadedOnce; // ignore: unused_element
  set _fleetLoadedOnce(bool value); // ignore: unused_element
  bool get _fleetStale; // ignore: unused_element
  set _fleetStale(bool value); // ignore: unused_element
  bool get _loading; // ignore: unused_element
  set _loading(bool value); // ignore: unused_element
  String? get _error; // ignore: unused_element
  set _error(String? value); // ignore: unused_element
  _ApprovalFilter get _filter; // ignore: unused_element
  set _filter(_ApprovalFilter value); // ignore: unused_element
  String? get _expandedId; // ignore: unused_element
  set _expandedId(String? value); // ignore: unused_element
  Set<String> get _decidingIds; // ignore: unused_element
  int get _loadGeneration; // ignore: unused_element
  set _loadGeneration(int value); // ignore: unused_element
  _MembersState get _membersState; // ignore: unused_element
  set _membersState(_MembersState value); // ignore: unused_element
  int get _membersGeneration; // ignore: unused_element
  set _membersGeneration(int value); // ignore: unused_element
  bool get _approvalsLoadedOnce; // ignore: unused_element
  set _approvalsLoadedOnce(bool value); // ignore: unused_element
  bool get _approvalsStale; // ignore: unused_element
  set _approvalsStale(bool value); // ignore: unused_element
  bool get _membersStale; // ignore: unused_element
  set _membersStale(bool value); // ignore: unused_element
  bool get _bulkApproving; // ignore: unused_element
  set _bulkApproving(bool value); // ignore: unused_element
  int get _bulkDone; // ignore: unused_element
  set _bulkDone(int value); // ignore: unused_element
  int get _bulkTotal; // ignore: unused_element
  set _bulkTotal(int value); // ignore: unused_element
  bool get _bulkReviewing; // ignore: unused_element
  set _bulkReviewing(bool value); // ignore: unused_element
  Set<String> get _reviewingTaskIds; // ignore: unused_element
  Map<String, _ApprovePhase> get _approvePhase; // ignore: unused_element
  List<ApprovalGrant> get _grants; // ignore: unused_element
  set _grants(List<ApprovalGrant> value); // ignore: unused_element
  Set<String> get _revokingGrantIds; // ignore: unused_element
  bool get _grantsStale; // ignore: unused_element
  set _grantsStale(bool value); // ignore: unused_element
  Map<String, dynamic>? get _mcpPolicy; // ignore: unused_element
  set _mcpPolicy(Map<String, dynamic>? value); // ignore: unused_element
  List<Map<String, dynamic>> get _grantsRaw; // ignore: unused_element
  set _grantsRaw(List<Map<String, dynamic>> value); // ignore: unused_element
  Set<String> get _selectedIds; // ignore: unused_element
  Map<String, Map<String, dynamic>> get _detailCache; // ignore: unused_element
  String get _searchQuery; // ignore: unused_element
  set _searchQuery(String value); // ignore: unused_element
  int? get _serverPendingCount; // ignore: unused_element
  set _serverPendingCount(int? value); // ignore: unused_element
  EventStream? get _eventStream; // ignore: unused_element
  set _eventStream(EventStream? value); // ignore: unused_element
  StreamSubscription<HubEvent>? get _eventSubscription; // ignore: unused_element
  set _eventSubscription(StreamSubscription<HubEvent>? value); // ignore: unused_element
  StreamSubscription<EventStreamStatus>? get _statusSubscription; // ignore: unused_element
  set _statusSubscription(StreamSubscription<EventStreamStatus>? value); // ignore: unused_element
  Timer? get _refreshDebounce; // ignore: unused_element
  set _refreshDebounce(Timer? value); // ignore: unused_element
  bool get _fallbackPolling; // ignore: unused_element
  set _fallbackPolling(bool value); // ignore: unused_element
  EventStreamFallback get _fallback; // ignore: unused_element
  void _startEventStream(); // ignore: unused_element
  void _scheduleRefresh(); // ignore: unused_element
  Future<void> _load({bool silent}); // ignore: unused_element, unused_element_parameter
  Future<void> _loadPendingMembers(); // ignore: unused_element
  void _retryMembers(); // ignore: unused_element
  bool get _allDoneClaimable; // ignore: unused_element
  String? get _subtitle; // ignore: unused_element
  String _loadErrorMessage(Object e); // ignore: unused_element
  Future<void> _loadFleet(); // ignore: unused_element
  List<Approval> get _filtered; // ignore: unused_element
  bool _bulkEligible(Approval a); // ignore: unused_element
  int get _pendingApprovalCount; // ignore: unused_element
  int get _individualReviewCount; // ignore: unused_element
  Future<void> _decide(Approval approval, bool approve); // ignore: unused_element
  Future<void> _approveAll(); // ignore: unused_element
  Future<void> _approveAllLegacy(List<Approval> pending); // ignore: unused_element
  List<FleetTask> get _inReviewTasks; // ignore: unused_element
  List<FleetTask> get _ownerReviewTasks; // ignore: unused_element
  Future<void> _reviewFleetTask(FleetTask task, bool accept); // ignore: unused_element
  Future<void> _acceptAllOwnerReview(); // ignore: unused_element
  Widget _buildFleetReviewCard(ThemeData theme); // ignore: unused_element
  Future<void> _loadGrants(); // ignore: unused_element
  Future<void> _alwaysAllow(Approval approval); // ignore: unused_element
  Future<void> _revokeGrant(ApprovalGrant grant); // ignore: unused_element
  Widget _buildGrantsCard(ThemeData theme); // ignore: unused_element
  Map<String, dynamic>? _grantRaw(String grantId); // ignore: unused_element
  String _grantMetaLine(ApprovalGrant grant); // ignore: unused_element
  Future<String?> _promptReason(String title); // ignore: unused_element
  String _statusLabel(String status); // ignore: unused_element
  String _kindLabel(String? kind); // ignore: unused_element
  String _consequence(Approval a); // ignore: unused_element
  List<Agent> get _actionablePendingMembers; // ignore: unused_element
  int get _pendingCount; // ignore: unused_element
  bool get _showPendingMembers; // ignore: unused_element
  bool _codeBlockedFor(Agent agent); // ignore: unused_element
  Future<void> _makeCodeFor(Agent agent); // ignore: unused_element
  Widget _buildPendingMemberCard(ThemeData theme, Agent agent); // ignore: unused_element
  Future<void> _loadPermsExtras(); // ignore: unused_element
  void _snack(String msg); // ignore: unused_element
  Future<void> _permPost(String path, Map<String, dynamic> body, String okMsg); // ignore: unused_element
  Future<void> _runSearch(); // ignore: unused_element
  Future<void> _exportApprovals(); // ignore: unused_element
  Future<void> _batchDecide(bool granted); // ignore: unused_element
  String _remainingLine(Approval a); // ignore: unused_element
  Future<void> _loadDetail(String approvalId); // ignore: unused_element
  Widget _buildDetailSection(ThemeData theme, Approval approval); // ignore: unused_element
  Widget _buildExtraActions(ThemeData theme, Approval a); // ignore: unused_element
  Widget _buildPolicyCard(ThemeData theme); // ignore: unused_element
  Future<void> _createGrantDialog(); // ignore: unused_element
  Future<void> _toggleGrantPaused(ApprovalGrant grant); // ignore: unused_element
  Future<void> _editGrantDialog(ApprovalGrant grant); // ignore: unused_element
  Future<void> _rejectMember(Agent agent); // ignore: unused_element
  Future<void> _scopesDialog(); // ignore: unused_element
  Widget _buildFilterChip(String label, _ApprovalFilter value); // ignore: unused_element
  Widget _buildBody(ThemeData theme, List<Approval> items); // ignore: unused_element
  Widget _buildApprovalCard(ThemeData theme, Approval approval); // ignore: unused_element
}

class _ApprovalsPageState extends _ApprovalsPageStateCore
    with _ApprovalsLoadMixin,
        _ApprovalsDecideMixin,
        _ApprovalsGrantsMixin,
        _ApprovalsMembersMixin,
        _ApprovalsPermsMixin,
        _ApprovalsDialogsMixin,
        _ApprovalsCardMixin {
  List<Approval> _approvals = [];
  // 待接入成员 (Pending) 没有审批记录, 单独列出, 免得 Agents 页
  // 显示等批准、批准页却说全部处理完了 (真机 2026-12-12 23:44 ET)。
  List<Agent> _pendingMembers = [];
  // P0 操作卡 (fleet.action_card) 走同一个审批流; 这里只用来补卡片详情。
  FleetBoard _fleet = FleetBoard.empty;
  // P1: fleet 拉取代次 + settled/陈旧标记。拉取失败不得宣称
  // 「全部处理完了」(任务待审未知), 旧响应后到不得覆盖新结果。
  int _fleetGeneration = 0;
  bool _fleetLoadedOnce = false;
  bool _fleetStale = false;
  bool _loading = true;
  String? _error;
  // 点「权限」导航默认进待批准 (用户 2026-12-19 定); 页面每次进入
  // 重建 state, 默认 pending 即每次都落在待处理 tab。
  _ApprovalFilter _filter = _ApprovalFilter.pending;
  String? _expandedId;
  // 正在批准/拒绝的审批 id: 按钮禁用+转圈, 防重复点, 也让用户
  // 看见请求在路上 (Hub 经 Funnel 慢时确认后曾长时间无反应)。
  final Set<String> _decidingIds = <String>{};
  // 加载代次: 旧请求后到不得覆盖新结果 (SSE 刷新与手动重试竞态)。
  int _loadGeneration = 0;
  _MembersState _membersState = _MembersState.loading;
  // 成员加载独立代次: 成员重试只重成员, 不打回已渲染的审批。
  int _membersGeneration = 0;
  // 审批是否成功加载过 + 静默刷新失败后数据陈旧标记: 陈旧时
  // 不宣称「全部处理完了」, 也不整页报错盖住已渲染数据 (KL1)。
  bool _approvalsLoadedOnce = false;
  bool _approvalsStale = false;
  bool _membersStale = false;
  // 一键批准进行中: 防重入 + 禁用单个按钮, 免得批内混入手动操作。
  bool _bulkApproving = false;
  int _bulkDone = 0;
  int _bulkTotal = 0;
  // 一键验收进行中 + 正在验收的任务卡 id (决策收件箱任务分组)。
  bool _bulkReviewing = false;
  final Set<String> _reviewingTaskIds = <String>{};
  // 批准按钮动画相位: success 态短暂展示约 650ms 后清除。
  final Map<String, _ApprovePhase> _approvePhase = <String, _ApprovePhase>{};
  // 已生效的 always-allow 授权, 权限页展示并可撤销。
  List<ApprovalGrant> _grants = <ApprovalGrant>[];
  // 正在撤销的授权 id: 防重复点。
  final Set<String> _revokingGrantIds = <String>{};
  // 授权列表拉取失败标记 (M6): 显示陈旧提示, 不静默装空。
  bool _grantsStale = false;
  // Audit S3 perms extras: emergency stop, MCP policy, batch select,
  // search, per-approval detail cache.
  Map<String, dynamic>? _mcpPolicy;
  List<Map<String, dynamic>> _grantsRaw = <Map<String, dynamic>>[];
  final Set<String> _selectedIds = <String>{};
  final Map<String, Map<String, dynamic>> _detailCache =
      <String, Map<String, dynamic>>{};
  String _searchQuery = '';
  // 服务端待审总数 (counts 口径); null 时回退已载长度。
  int? _serverPendingCount;

  // SSE 驱动刷新 (#yrqyzz); 仅在 SSE 断开超过 eventStreamFallbackAfter
  // 仍未恢复时启用 30s 降级轮询, UI 标"离线-轮询中", 恢复即停。
  EventStream? _eventStream;
  StreamSubscription<HubEvent>? _eventSubscription;
  StreamSubscription<EventStreamStatus>? _statusSubscription;
  Timer? _refreshDebounce;
  bool _fallbackPolling = false;
  late final EventStreamFallback _fallback = EventStreamFallback(
    onPoll: () => _load(silent: true),
    onPollingChanged: (bool polling) {
      if (mounted) setState(() => _fallbackPolling = polling);
    },
  );

  @override
  void initState() {
    super.initState();
    _load();
    _startEventStream();
  }

  @override
  void dispose() {
    _refreshDebounce?.cancel();
    _fallback.dispose();
    unawaited(_eventSubscription?.cancel());
    unawaited(_statusSubscription?.cancel());
    if (widget.eventStream == null) {
      unawaited(_eventStream?.dispose());
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final items = _filtered;
    return Scaffold(
      // 整页单滚动: 顶部验收卡/始终允许卡条数无界, 原 Column +
      // Expanded 列表会被挤到只露一条边 (卡片展开被遮挡)。
      // 全部进同一 ListView, 卡多长都滚得到, 不互相遮挡。
      body: ContentColumn(
        padding: PageHeader.pagePadding,
        child: ListView(
          key: const Key('approvals-scroll'),
          children: [
            PageHeader(
              title: _pendingCount > 0
                  ? trf('待批准、{0} 项 · 需你处理', <Object?>[_pendingCount])
                  : tr('待批准'),
              subtitle: _subtitle,
            ),
            const SizedBox(height: AppSpacing.md),
            Row(children: <Widget>[
              Expanded(
                child: TextField(
                  decoration: InputDecoration(
                    hintText: tr('检索审批 (操作/目标/申请人/理由)'),
                    isDense: true,
                  ),
                  onChanged: (String v) => _searchQuery = v,
                  onSubmitted: (_) => _runSearch(),
                ),
              ),
              IconButton(
                icon: const Icon(Icons.search),
                tooltip: tr('检索'),
                onPressed: _runSearch,
              ),
              IconButton(
                icon: const Icon(Icons.download_outlined),
                tooltip: tr('导出审批'),
                onPressed: _exportApprovals,
              ),
              IconButton(
                icon: const Icon(Icons.tune_outlined),
                tooltip: tr('成员权限范围'),
                onPressed: _scopesDialog,
              ),
            ]),
            const SizedBox(height: AppSpacing.sm),
            Wrap(
              spacing: AppSpacing.sm,
              children: [
                _buildFilterChip(tr('全部'), _ApprovalFilter.all),
                _buildFilterChip(tr('待处理'), _ApprovalFilter.pending),
                _buildFilterChip(tr('待补充'), _ApprovalFilter.needsInfo),
                _buildFilterChip(tr('已批准'), _ApprovalFilter.granted),
                _buildFilterChip(tr('已拒绝'), _ApprovalFilter.denied),
                _buildFilterChip(tr('已撤销'), _ApprovalFilter.revoked),
                _buildFilterChip(tr('已撤回'), _ApprovalFilter.withdrawn),
                _buildFilterChip(tr('已过期'), _ApprovalFilter.expired),
                if (_fallbackPolling)
                  Text(tr('离线-轮询中'), style: theme.textTheme.labelMedium),
              ],
            ),
            if (_pendingApprovalCount > 0) ...[
              const SizedBox(height: AppSpacing.sm),
              FilledButton.tonal(
                style: AppColors.tonalButtonStyle(context),
                onPressed: _bulkApproving ? null : _approveAll,
                child: _bulkApproving
                    ? Row(
                        mainAxisSize: MainAxisSize.min,
                        children: <Widget>[
                          const SizedBox(
                            width: 16,
                            height: 16,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          ),
                          const SizedBox(width: AppSpacing.sm),
                          Text(_bulkDone == 0
                              ? tr('批准中…')
                              : trf('批准中 {0}/{1}',
                                  <Object?>[_bulkDone, _bulkTotal])),
                        ],
                      )
                    : Text(trf(
                        '一键批准 ({0})', <Object?>[_pendingApprovalCount])),
              ),
            ],
            if (_pendingApprovalCount > 0) ...[
              const SizedBox(height: AppSpacing.xs),
              Text(
                tr('一键批准全部待处理的例行权限 (含刚到的); 操作卡等高风险逐项审看。'),
                style: theme.textTheme.bodySmall,
              ),
            ],
            if (_individualReviewCount > 0) ...[
              const SizedBox(height: AppSpacing.xs),
              Text(
                trf('另有 {0} 项须逐项审看, 不在一键批准内',
                    <Object?>[_individualReviewCount]),
                style: theme.textTheme.bodySmall,
              ),
            ],
            if ((_filter == _ApprovalFilter.pending ||
                    _filter == _ApprovalFilter.all) &&
                _ownerReviewTasks.isNotEmpty) ...[
              const SizedBox(height: AppSpacing.sm),
              _buildFleetReviewCard(theme),
            ],
            if (_fleetStale) ...[
              const SizedBox(height: AppSpacing.xs),
              Text(tr('等验收的任务没拉到, 可能还有待处理事项'),
                  style: theme.textTheme.bodySmall),
            ],
            if (_grantsStale) ...[
              const SizedBox(height: AppSpacing.xs),
              Text(tr('始终允许列表没拉到, 可能不是最新'),
                  style: theme.textTheme.bodySmall),
            ],
            if (_selectedIds.isNotEmpty) ...[
              const SizedBox(height: AppSpacing.sm),
              Row(children: <Widget>[
                Text(trf('已选 {0} 项', <Object?>[_selectedIds.length])),
                const SizedBox(width: AppSpacing.sm),
                FilledButton(
                  onPressed: () => _batchDecide(true),
                  child: Text(tr('批量批准')),
                ),
                const SizedBox(width: AppSpacing.sm),
                OutlinedButton(
                  onPressed: () => _batchDecide(false),
                  child: Text(tr('批量拒绝')),
                ),
                TextButton(
                  onPressed: () => setState(_selectedIds.clear),
                  child: Text(tr('取消选择')),
                ),
              ]),
            ],
            const SizedBox(height: AppSpacing.md),
            _buildBody(theme, items),
            const SizedBox(height: AppSpacing.sm),
            _buildGrantsCard(theme),
            if (_mcpPolicy != null) ...[
              const SizedBox(height: AppSpacing.sm),
              _buildPolicyCard(theme),
            ],
          ],
        ),
      ),
    );
  }
}
