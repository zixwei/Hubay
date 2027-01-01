import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:crypto/crypto.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import '../core/agent_sort.dart';
import '../core/agent_state.dart';
import '../core/api_client.dart';
import '../core/auth_store.dart';
import '../core/connect_instruction.dart';
import '../core/connectable_agents.dart';
import '../core/errors.dart';
import '../core/event_stream.dart';
import '../core/event_stream_fallback.dart';
import '../core/load_coalescer.dart';
import '../core/models.dart';
import '../core/quota_display.dart';
import '../core/seed_agents.dart';
import '../core/subscription_status.dart';
import '../core/tunnel.dart';
import '../core/upload_helpers.dart';
import '../core/vendor_logos.dart';
import '../theme/app_theme.dart';
import '../widgets/chat_bubble_row.dart';
import '../widgets/motion.dart';
import '../widgets/nav_badge.dart';
import '../widgets/password_field.dart';
import '../widgets/quota_snapshot_row.dart';
import 'global_board_pane.dart';
import 'group_chat_pane.dart';
import 'project_dialog.dart';
import 'task_detail_page.dart';
import '../core/l10n.dart';
import '../core/time_format.dart';

import 'cloud_env_key_button.dart';

export '../core/agent_state.dart';
export '../core/seed_agents.dart';

part 'agents_page_conversation.dart';
part 'agents_page_dialogs.dart';
part 'agents_page_widgets.dart';
part 'agents_page_helpers.dart';
part 'agents_page_state_data.dart';
part 'agents_page_state_scope.dart';
part 'agents_page_state_status.dart';
part 'agents_page_state_ops.dart';
part 'agents_page_state_menu.dart';
part 'agents_page_state_build.dart';
part 'agents_page_state_bars.dart';
part 'agents_page_state_contacts.dart';
part 'agents_page_dialogs_ext1.dart';
part 'agents_page_conversation_ext1.dart';
part 'agents_page_conversation_ext2.dart';

/// 成员排序切换 (手动|状态|连接时间): 手动才可拖, 其余两模式
/// 禁拖 (canReorderAgents 单一判定)。选择本地持久化, 见
/// VendorStore.readAgentSortMode/writeAgentSortMode。
/// muse 2026-12-26: 三段式收成计数行右侧小下拉 (图标+当前模式+
/// 箭头), 不再独占一行; 当前标签限宽省略, 窄栏不溢出。
class AgentsPage extends ConsumerStatefulWidget {
  const AgentsPage({super.key, this.topBanner, this.eventStream});

  /// 更新横条 (§4.12), 由主壳传入, 有新版时出现在本页顶部。
  final Widget? topBanner;

  /// 测试可注入假 SSE 流; 为空时默认按 AuthStore 新建真实 EventStream。
  final EventStream? eventStream;

  @override
  ConsumerState<AgentsPage> createState() => _AgentsPageState();
}

/// agents_page 拆分 (2026-12-31): 状态字段与生命周期留门面类,
/// 方法按域逐字搬进 part mixin; core 抽象声明字段与跨域方法,
/// 公开 API 与行为不变。
abstract class _AgentsPageStateCore extends ConsumerState<AgentsPage> {
  static const FlutterSecureStorage _localStorage = FlutterSecureStorage();
  static const String _localStateKey = 'agents_local_state_v1';
  List<Agent> get _agents; // ignore: unused_element
  set _agents(List<Agent> value); // ignore: unused_element
  List<TaskItem> get _tasks; // ignore: unused_element
  set _tasks(List<TaskItem> value); // ignore: unused_element
  List<Approval> get _approvals; // ignore: unused_element
  set _approvals(List<Approval> value); // ignore: unused_element
  Map<String, List<QuotaSnapshotView>> get _dispatchQuota; // ignore: unused_element
  set _dispatchQuota(Map<String, List<QuotaSnapshotView>> value); // ignore: unused_element
  Map<String, String> get _vendorMap; // ignore: unused_element
  set _vendorMap(Map<String, String> value); // ignore: unused_element
  Map<String, String> get _roleMap; // ignore: unused_element
  set _roleMap(Map<String, String> value); // ignore: unused_element
  Map<String, String> get _subscriptionVendor; // ignore: unused_element
  Set<String> get _subscriptionLookedUp; // ignore: unused_element
  String get _mainSlotId; // ignore: unused_element
  set _mainSlotId(String value); // ignore: unused_element
  String? get _openAgentId; // ignore: unused_element
  set _openAgentId(String? value); // ignore: unused_element
  String? get _pendingAutoMarkReadAgentId; // ignore: unused_element
  set _pendingAutoMarkReadAgentId(String? value); // ignore: unused_element
  List<GroupChat> get _groupChats; // ignore: unused_element
  set _groupChats(List<GroupChat> value); // ignore: unused_element
  List<ProjectItem> get _projects; // ignore: unused_element
  set _projects(List<ProjectItem> value); // ignore: unused_element
  String? get _selectedProjectId; // ignore: unused_element
  set _selectedProjectId(String? value); // ignore: unused_element
  String? get _openChatId; // ignore: unused_element
  set _openChatId(String? value); // ignore: unused_element
  String get _query; // ignore: unused_element
  set _query(String value); // ignore: unused_element
  TextEditingController get _searchController; // ignore: unused_element
  AgentState? get _statusFilter; // ignore: unused_element
  set _statusFilter(AgentState? value); // ignore: unused_element
  bool get _showArchived; // ignore: unused_element
  set _showArchived(bool value); // ignore: unused_element
  bool get _batchMode; // ignore: unused_element
  set _batchMode(bool value); // ignore: unused_element
  Set<String> get _batchSelected; // ignore: unused_element
  Set<String> get _pinnedIds; // ignore: unused_element
  set _pinnedIds(Set<String> value); // ignore: unused_element
  Set<String> get _archivedIds; // ignore: unused_element
  set _archivedIds(Set<String> value); // ignore: unused_element
  Set<String> get _deletedIds; // ignore: unused_element
  set _deletedIds(Set<String> value); // ignore: unused_element
  bool get _connectableExpanded; // ignore: unused_element
  set _connectableExpanded(bool value); // ignore: unused_element
  bool? get _boardVisibleOverride; // ignore: unused_element
  set _boardVisibleOverride(bool? value); // ignore: unused_element
  double? get _contactsWidthOverride; // ignore: unused_element
  set _contactsWidthOverride(double? value); // ignore: unused_element
  double? get _boardWidthOverride; // ignore: unused_element
  set _boardWidthOverride(double? value); // ignore: unused_element
  bool get _onlyUnread; // ignore: unused_element
  set _onlyUnread(bool value); // ignore: unused_element
  AgentSortMode get _sortMode; // ignore: unused_element
  set _sortMode(AgentSortMode value); // ignore: unused_element
  Future<void> get _sortModeWrite; // ignore: unused_element
  set _sortModeWrite(Future<void> value); // ignore: unused_element
  Map<String, Map<String, dynamic>> get _unread; // ignore: unused_element
  set _unread(Map<String, Map<String, dynamic>> value); // ignore: unused_element
  int get _unreadTotal; // ignore: unused_element
  set _unreadTotal(int value); // ignore: unused_element
  bool get _loading; // ignore: unused_element
  set _loading(bool value); // ignore: unused_element
  String? get _error; // ignore: unused_element
  set _error(String? value); // ignore: unused_element
  int get _refreshTick; // ignore: unused_element
  set _refreshTick(int value); // ignore: unused_element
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
  Future<void> _loadLocal(); // ignore: unused_element, unused_element_parameter
  Future<void> _loadLocalMemberSets(); // ignore: unused_element, unused_element_parameter
  Future<void> _persistLocalMemberSets(); // ignore: unused_element, unused_element_parameter
  void _startEventStream(); // ignore: unused_element, unused_element_parameter
  void _scheduleRefresh(); // ignore: unused_element, unused_element_parameter
  Future<void> _refresh({bool showSpinner = false}); // ignore: unused_element_parameter // ignore: unused_element, unused_element_parameter
  Future<void> _refreshDispatchQuota(); // ignore: unused_element, unused_element_parameter
  Future<void> _refreshUnread(); // ignore: unused_element, unused_element_parameter
  int _unreadOf(String agentId); // ignore: unused_element, unused_element_parameter
  int _highPriorityOf(String agentId); // ignore: unused_element, unused_element_parameter
  String _quotaLine(Agent agent); // ignore: unused_element, unused_element_parameter
  Future<void> _refreshGroupChats(); // ignore: unused_element, unused_element_parameter
  List<Agent> get _members; // ignore: unused_element, unused_element_parameter
  List<Agent> get _allMembers; // ignore: unused_element, unused_element_parameter
  bool _isConnected(Agent a); // ignore: unused_element, unused_element_parameter
  Set<String> get _groupTaskIds; // ignore: unused_element, unused_element_parameter
  GroupChat? get _openChat; // ignore: unused_element, unused_element_parameter
  ProjectItem? get _selectedProject; // ignore: unused_element, unused_element_parameter
  Future<void> _refreshProjects(); // ignore: unused_element, unused_element_parameter
  Future<void> _onReorderProjects(int oldIndex, int newIndex); // ignore: unused_element, unused_element_parameter
  Future<void> _openProjectEditor({ProjectItem? existing}); // ignore: unused_element, unused_element_parameter
  List<GroupChat> get _scopedGroupChats; // ignore: unused_element, unused_element_parameter
  List<Agent> get _scopedMembers; // ignore: unused_element, unused_element_parameter
  Future<void> _deleteProject(ProjectItem project); // ignore: unused_element, unused_element_parameter
  Future<void> _showProjectMenu(ProjectItem project, Offset position); // ignore: unused_element, unused_element_parameter
  Future<void> _renameProject(ProjectItem project); // ignore: unused_element, unused_element_parameter
  List<GroupChat> get _listGroupChats; // ignore: unused_element, unused_element_parameter
  void _markReadIfUnread(String agentId); // ignore: unused_element, unused_element_parameter
  void _openAgent(String agentId); // ignore: unused_element, unused_element_parameter
  void _openGroup(String chatId); // ignore: unused_element, unused_element_parameter
  String? _ensureDefaultSelection(); // ignore: unused_element, unused_element_parameter
  Future<void> _onAddMenu(String choice); // ignore: unused_element, unused_element_parameter
  Future<void> _openCreateGroup(); // ignore: unused_element, unused_element_parameter
  Future<void> _showGroupMenu(GroupChat chat, Offset position); // ignore: unused_element, unused_element_parameter
  Future<void> _fillSubscriptionVendors(); // ignore: unused_element, unused_element_parameter
  String? _vendorFor(String id); // ignore: unused_element, unused_element_parameter
  String? _rawRoleFor(Agent agent); // ignore: unused_element, unused_element_parameter
  String _roleFor(Agent agent); // ignore: unused_element, unused_element_parameter
  AgentState _stateOf(Agent agent); // ignore: unused_element, unused_element_parameter
  int _loadOf(Agent agent); // ignore: unused_element, unused_element_parameter
  String _statusLine(Agent agent); // ignore: unused_element, unused_element_parameter
  String _baseStatusLine(Agent agent); // ignore: unused_element, unused_element_parameter
  Agent? _agentById(String? id); // ignore: unused_element, unused_element_parameter
  List<Agent> get _listAgents; // ignore: unused_element, unused_element_parameter
  Future<void> _onReorderMembers( // ignore: unused_element, unused_element_parameter
      List<Agent> visible, int oldIndex, int newIndex);
  String get _summaryText; // ignore: unused_element, unused_element_parameter
  Future<void> _setMainSlot(String agentId); // ignore: unused_element, unused_element_parameter
  void _setSortMode(AgentSortMode mode); // ignore: unused_element, unused_element_parameter
  void _snack(String text); // ignore: unused_element, unused_element_parameter
  Future<bool> _confirm(String title, String body, String okLabel); // ignore: unused_element, unused_element_parameter
  Future<void> _reconnectMember(Agent agent); // ignore: unused_element, unused_element_parameter
  Future<void> _resendConnectCode(Agent agent); // ignore: unused_element, unused_element_parameter
  Future<void> _reconnectNonActive(Agent agent); // ignore: unused_element, unused_element_parameter
  Future<void> _togglePinMember(Agent agent); // ignore: unused_element, unused_element_parameter
  Future<void> _archiveMember(Agent agent, {bool archive = true}); // ignore: unused_element_parameter // ignore: unused_element, unused_element_parameter
  Future<void> _deleteMember(Agent agent); // ignore: unused_element, unused_element_parameter
  Future<void> _nudgeMember(Agent agent, {FleetHeartbeat? heartbeat}); // ignore: unused_element, unused_element_parameter
  Future<void> _batchAction(String action); // ignore: unused_element, unused_element_parameter
  Future<void> _showMemberMenu(Agent agent, Offset position); // ignore: unused_element, unused_element_parameter
  void _showMemberStatus(Agent agent); // ignore: unused_element, unused_element_parameter
  Future<void> _openWakeChannel(Agent agent); // ignore: unused_element, unused_element_parameter
  Future<void> _cancelConnectionMember(Agent agent); // ignore: unused_element, unused_element_parameter
  Future<void> _disconnectMember(Agent agent); // ignore: unused_element, unused_element_parameter
  Future<void> _openEditMember(Agent agent); // ignore: unused_element, unused_element_parameter
  List<Widget> _connectableSection(bool compact); // ignore: unused_element, unused_element_parameter
  Future<void> _openConnectableGuide(ConnectableAgentDef def); // ignore: unused_element, unused_element_parameter
  Future<void> _openRegister( // ignore: unused_element, unused_element_parameter
      {ConnectableAgentDef? entry,
      bool genericMember = false, // ignore: unused_element_parameter
      String initialName = ''}); // ignore: unused_element_parameter
  void _persistPaneWidths(); // ignore: unused_element, unused_element_parameter
  Widget build(BuildContext context); // ignore: unused_element, unused_element_parameter
  Widget _buildProjectBar(BuildContext context); // ignore: unused_element, unused_element_parameter
  Widget _buildSearchRow(BuildContext context); // ignore: unused_element, unused_element_parameter
  Widget _buildContacts( // ignore: unused_element, unused_element_parameter
    BuildContext context,
    Agent? slot, {
    required bool boardOpen,
    required VoidCallback onToggleBoard,
  });
}

class _AgentsPageState extends _AgentsPageStateCore
    with _AgentsDataMixin,
        _AgentsScopeMixin,
        _AgentsStatusMixin,
        _AgentsOpsMixin,
        _AgentsMenuMixin,
        _AgentsBuildMixin,
        _AgentsBarsMixin,
        _AgentsContactsMixin {
  List<Agent> _agents = <Agent>[];
  List<TaskItem> _tasks = <TaskItem>[];
  List<Approval> _approvals = <Approval>[];
  // 卡4: #303 官方额度快照逐账号行 (只读展示, 失败保持空)。
  Map<String, List<QuotaSnapshotView>> _dispatchQuota =
      <String, List<QuotaSnapshotView>>{};
  Map<String, String> _vendorMap = <String, String>{};
  Map<String, String> _roleMap = <String, String>{};
  final Map<String, String> _subscriptionVendor = <String, String>{};
  final Set<String> _subscriptionLookedUp = <String>{};
  String _mainSlotId = VendorStore.defaultMainSlot;
  String? _openAgentId;
  String? _pendingAutoMarkReadAgentId;
  // 群聊 v0.1: Hub 排好序 (置顶在前); 右侧同一时间只开一个成员或一个群。
  List<GroupChat> _groupChats = <GroupChat>[];
  List<ProjectItem> _projects = <ProjectItem>[];
  String? _selectedProjectId;
  String? _openChatId;
  String _query = '';
  final TextEditingController _searchController = TextEditingController();
  // 状态筛选 (null=全部) + 成员置顶/归档/已删本地集 (Hub 无成员
  // 归档/删除端点: 归档=suspend+本地隐藏, 删除=disconnect+本地
  // 隐藏, 见 api_client.deleteAgentMember; 置顶纯本地排序)。
  AgentState? _statusFilter;
  bool _showArchived = false;
  bool _batchMode = false;
  final Set<String> _batchSelected = <String>{};
  Set<String> _pinnedIds = <String>{};
  Set<String> _archivedIds = <String>{};
  Set<String> _deletedIds = <String>{};
  // 主人 2026-12-22: 可连接的 agent 默认只留一个入口收起,
  // 点开才看列表, 不全摆开铺在成员列表里。搜索时自动展开命中。
  bool _connectableExpanded = false;
  // muse 2026-12-29 FAIL 整改: 心跳表折进状态灯悬浮数值条,
  // 默认收起只占一行, 点击展开心跳行, 不再单独一块占左栏。

  /// 全局看板抽屉展开覆盖: null 时宽屏 (>=980) 默认展开, 窄屏默认收起。
  bool? _boardVisibleOverride;
  // 三栏拖动调宽: null = 默认宽度; 拖动后存本地, 重启恢复。
  double? _contactsWidthOverride;
  double? _boardWidthOverride;
  bool _onlyUnread = false;
  // 成员排序模式: 本地持久化, 读档前默认手动 (与旧行为一致)。
  AgentSortMode _sortMode = AgentSortMode.manual;
  // 模式写入串行链: 快速连点不乱序落盘, 内存值是单一真源。
  Future<void> _sortModeWrite = Future<void>.value();
  Map<String, Map<String, dynamic>> _unread = <String, Map<String, dynamic>>{};
  int _unreadTotal = 0;
  bool _loading = true;
  String? _error;
  int _refreshTick = 0;

  EventStream? _eventStream;
  StreamSubscription<HubEvent>? _eventSubscription;
  StreamSubscription<EventStreamStatus>? _statusSubscription;
  Timer? _refreshDebounce;
  bool _fallbackPolling = false;
  late final EventStreamFallback _fallback = EventStreamFallback(
    onPoll: () => _refresh(),
    onPollingChanged: (bool polling) {
      if (mounted) setState(() => _fallbackPolling = polling);
    },
  );
  @override
  void initState() {
    super.initState();
    _loadLocal();
    _refresh(showSpinner: true);
    _startEventStream();
  }

  @override
  void dispose() {
    _searchController.dispose();
    _refreshDebounce?.cancel();
    _fallback.dispose();
    unawaited(_eventSubscription?.cancel());
    unawaited(_statusSubscription?.cancel());
    if (widget.eventStream == null) {
      unawaited(_eventStream?.dispose());
    }
    super.dispose();
  }
}
