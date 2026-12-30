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

export '../core/agent_state.dart';
export '../core/seed_agents.dart';

part 'agents_page_conversation.dart';
part 'agents_page_dialogs.dart';

/// 状态灯 (主人 2026-12-21 定): 空闲绿, 运行中黄, 离线红;
/// 等批准保持橙, 与运行中黄区分。
Color agentStateColor(AgentState s) {
  switch (s) {
    case AgentState.running:
      return AppColors.statusYellow;
    case AgentState.idle:
      return AppColors.statusGreen;
    case AgentState.waiting:
      return AppColors.statusAmber;
    case AgentState.offline:
      return AppColors.statusRed;
    case AgentState.unknown:
      return AppColors.statusAmber;
  }
}

/// 负载上限 (§4.3: 进行中任务数 / 上限 5)。
const int kAgentLoadLimit = 5;

/// 连接弹窗整条操作 (读安全存储 + 请求 Hub + 写本机记录) 的总超时。
/// Dio 的连接/接收超时只管网络一段: 安全存储读/写挂住时请求根本没
/// 发出, 按钮会一直灰着像卡死 (2026-12-15 Gemini 真机)。整条链
/// 套总超时, 到点给人话错误并复位按钮, 用户可再点一次。
const Duration kConnectDialogTimeout = Duration(seconds: 45);

/// 已存在/超时都算档案已建好, 直接进生成连接码一步 (幂等重试)。
bool connectRegisterCountsAsDone(ApiException e) =>
    e.message.contains('already registered') || e.code == 'timeout';

/// 连接等候态自动确认: 生成连接码后轮询成员列表, 该成员 Active 且
/// last_seen 晚于生成码时刻, 才算它真 redeem 并 heartbeat 过了
/// (redeem 后脚本自动 heartbeat 自检)。档案预建、旧连接的
/// last_seen 早于本次生成码不算, 不拿状态显示冒充连上。边界:
/// 给已在线成员重连时, 它旧连接的 heartbeat 也会刷新 last_seen,
/// 可能提前确认; 那种情况以它在 Hubay 里回话为准。
bool connectWaitConfirmed(Agent? agent, DateTime codeGeneratedAt) {
  if (agent == null) return false;
  if (agent.status.toLowerCase() != 'active') return false;
  final DateTime? seen = agent.lastSeenAt;
  if (seen == null) return false;
  return !seen.isBefore(codeGeneratedAt);
}

/// 1:1 对话只认双方: 参与者集恰为 {console, 对方} 的任务才是单聊。
/// 服务端下发 participant_agent_ids; 旧 Hub 无此字段时退 creator 代理
/// (发送前复核 fail-closed, 见 _deliver)。console 是用户本人身份。
bool isDirectConversationTask(TaskItem t, String agentId) {
  if (agentId.isEmpty || t.agentId != agentId) return false;
  final List<String>? parts = t.participantAgentIds;
  if (parts != null) {
    return parts.isNotEmpty &&
        parts.contains(agentId) &&
        parts.every((String id) => id == 'console' || id == agentId);
  }
  final String? creator = t.createdByAgentId;
  return creator == null || creator == 'console' || creator == agentId;
}

/// 消息对对判定: console->agent / agent->console / agent->agent 旧自收件。
/// 第三方收发、系统信封 console->console、recipient='' 降级族剔除。
bool isDirectMessage(TaskMessage m, String agentId) {
  if (agentId.isEmpty) return false;
  final String from = m.senderAgentId;
  final String to = m.recipientAgentId;
  return (from == 'console' && to == agentId) ||
      (from == agentId && to == 'console') ||
      (from == agentId && to == agentId) ||
      (from == 'console' && to == 'console' && m.eventType == 'task.body');
}

List<TaskMessage> directConversationMessages(
    List<TaskMessage> msgs, String agentId) {
  return msgs.where((TaskMessage m) => isDirectMessage(m, agentId)).toList();
}

/// 发送前复核原始消息集: 任一第三方收发即共享任务, 不得往里发。
bool hasThirdPartyMessage(List<TaskMessage> msgs, String agentId) {
  return msgs.any((TaskMessage m) =>
      (m.senderAgentId.isNotEmpty &&
          m.senderAgentId != 'console' &&
          m.senderAgentId != agentId) ||
      (m.recipientAgentId.isNotEmpty &&
          m.recipientAgentId != 'console' &&
          m.recipientAgentId != agentId));
}

/// 拖动落位 (#yta086): ReorderableListView 的 newIndex 是移除前坐标,
/// 向下拖时要减一。越界/原地不动都原样返回。
List<String> reorderVisibleIds(
    List<String> visibleIds, int oldIndex, int newIndex) {
  final List<String> out = List<String>.of(visibleIds);
  if (oldIndex < 0 || oldIndex >= out.length) return out;
  int target = newIndex;
  if (target > oldIndex) target -= 1;
  target = target.clamp(0, out.length - 1);
  if (target == oldIndex) return out;
  out.insert(target, out.removeAt(oldIndex));
  return out;
}

/// 把可见段的新顺序并回完整成员顺序: 不可见的成员 (主聊槽位) 位置
/// 不动, 可见成员按新顺序填回它们原来占的槽位。存 Hub 的是完整顺序,
/// 多端与重启一致。
List<String> mergeReorderedIds(
    List<String> fullIds, List<String> visibleIds, List<String> newVisibleIds) {
  final Set<String> visible = visibleIds.toSet();
  int next = 0;
  return <String>[
    for (final String id in fullIds)
      if (visible.contains(id)) newVisibleIds[next++] else id,
  ];
}

/// 成员排序切换 (手动|状态|连接时间): 手动才可拖, 其余两模式
/// 禁拖 (canReorderAgents 单一判定)。选择本地持久化, 见
/// VendorStore.readAgentSortMode/writeAgentSortMode。
/// muse 2026-12-26: 三段式收成计数行右侧小下拉 (图标+当前模式+
/// 箭头), 不再独占一行; 当前标签限宽省略, 窄栏不溢出。
class AgentSortSelector extends StatelessWidget {
  const AgentSortSelector({
    super.key,
    required this.mode,
    required this.onChanged,
  });

  final AgentSortMode mode;
  final ValueChanged<AgentSortMode> onChanged;

  static String labelOf(AgentSortMode mode) {
    switch (mode) {
      case AgentSortMode.manual:
        return tr('手动');
      case AgentSortMode.status:
        return tr('状态');
      case AgentSortMode.connected:
        return tr('连接时间');
    }
  }

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    return PopupMenuButton<AgentSortMode>(
      key: const Key('agent-sort-dropdown'),
      tooltip: tr('排序方式'),
      padding: EdgeInsets.zero,
      initialValue: mode,
      onSelected: onChanged,
      itemBuilder: (_) => <PopupMenuEntry<AgentSortMode>>[
        for (final AgentSortMode m in AgentSortMode.values)
          CheckedPopupMenuItem<AgentSortMode>(
            value: m,
            checked: m == mode,
            child: Text(labelOf(m), key: Key('agent-sort-${m.name}')),
          ),
      ],
      child: Padding(
        padding:
            const EdgeInsets.symmetric(horizontal: AppSpacing.xs, vertical: 2),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            Icon(Icons.sort,
                size: 16, color: theme.textTheme.labelMedium?.color),
            const SizedBox(width: 2),
            ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 56),
              child: Text(
                labelOf(mode),
                key: const Key('agent-sort-current'),
                maxLines: 1,
                softWrap: false,
                overflow: TextOverflow.ellipsis,
                style: theme.textTheme.labelMedium,
              ),
            ),
            Icon(Icons.arrow_drop_down,
                size: 16, color: theme.textTheme.labelMedium?.color),
          ],
        ),
      ),
    );
  }
}

/// 是否可取消连接 (#j7xnag): 只限连接中/待批准的 Pending 卡。
/// Active 已连接成员不显示取消入口 (断开/删除不在本卡范围,
/// 右键菜单既有断开保留); Unconnected 已是取消后的未连接态,
/// 只留「去连接」重连; Suspended 同样不显示。
bool canCancelAgentConnection(Agent agent) =>
    agent.status.toLowerCase() == 'pending';

/// 是否可重发连接码: 只有 Active (轮换 key) / Unconnected
/// (取消连接后重连) 生成的码兑换得通。Pending/Suspended 生成
/// 端回 409 agent_not_approved, 菜单隐藏、批量跳过, 不先吊旧
/// key/码再失败。
bool canResendConnectCode(Agent agent) {
  final String status = agent.status.toLowerCase();
  return status == 'active' || status == 'unconnected';
}

/// 连接码到期提示: 按 Hub 回的 expires_at 显示本地到期时刻;
/// 解析不了回退 60 分钟口径。
String connectCodeExpiryHint(Map<String, dynamic> res) {
  final DateTime? expires =
      DateTime.tryParse((res['expires_at'] ?? '').toString())?.toLocal();
  if (expires == null) {
    return tr('60 分钟内有效, 只能用一次');
  }
  return trf('60 分钟内有效 (到 {0}:{1}), 只能用一次',
      <Object?>[twoDigit(expires.hour), twoDigit(expires.minute)]);
}

/// agent 卡右侧「取消连接」入口 (#j7xnag: 删六个点拖动手柄,
/// 整卡仍可拖排序)。只给 Pending 卡; 点击走
/// _cancelConnectionMember 二次确认, 后端作废旧码/待批准记录。
class MemberCancelConnectionButton extends StatelessWidget {
  const MemberCancelConnectionButton({
    super.key,
    required this.agentId,
    required this.onPressed,
  });

  final String agentId;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    return IconButton(
      key: Key('member-cancel-connect-$agentId'),
      tooltip: tr('取消连接'),
      icon: const Icon(Icons.link_off, size: 15),
      visualDensity: VisualDensity.compact,
      padding: EdgeInsets.zero,
      constraints: const BoxConstraints(minWidth: 24, minHeight: 24),
      onPressed: onPressed,
    );
  }
}

/// 整卡 hover 抓取光标 (#j7xnag B-GRAB-CURSOR): 六个点手柄删除后
/// grab 光标移到整张可拖卡; 非可拖/批量模式不显示 grab。
class MemberDragCursor extends StatelessWidget {
  const MemberDragCursor({
    super.key,
    required this.draggable,
    required this.child,
  });

  final bool draggable;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    return MouseRegion(
      key: const Key('member-drag-cursor'),
      cursor: draggable ? SystemMouseCursors.grab : MouseCursor.defer,
      child: child,
    );
  }
}

/// 拖动中的卡片反馈: 抬起阴影 + 微缩放 (reduceMotion 时只留阴影)。
Widget memberReorderProxyDecorator(
  Widget child,
  int index,
  Animation<double> animation, {
  bool reduceMotion = false,
}) {
  return AnimatedBuilder(
    animation: animation,
    builder: (BuildContext context, Widget? inner) {
      final double t = Curves.easeInOut.transform(animation.value);
      return Transform.scale(
        scale: reduceMotion ? 1.0 : 1.0 + 0.02 * t,
        child: Material(
          elevation: 8 * t,
          shadowColor: Colors.black.withValues(alpha: 0.35),
          borderRadius: BorderRadius.circular(AppRadius.md),
          color: Colors.transparent,
          child: inner,
        ),
      );
    },
    child: child,
  );
}

/// 三栏拖动调宽的边界: 左右栏各自最小/最大, 中间主聊保底宽度。
const double kPaneMinWidth = 220;
const double kContactsMaxWidth = 480;
const double kBoardMaxWidth = 520;
const double kCenterMinWidth = 360;

/// 左右栏缝隙 (主人 2026-12-27 截图: 缝隙太宽浪费工作台):
/// 收窄到正常分隔 8px, 拖动调宽热区仍是整条缝隙。
const double kPaneGap = AppSpacing.sm;

/// 把期望宽度夹进 [min, max], 且不挤占中间主聊的保底宽度。
/// totalWidth 为三栏区总宽, otherWidth 为另一侧栏宽, gaps 为间隙总宽。
double clampPaneWidth({
  required double desired,
  required double maxWidth,
  required double totalWidth,
  required double otherWidth,
  required double gaps,
}) {
  final double room = totalWidth - otherWidth - gaps - kCenterMinWidth;
  final double hi = maxWidth < room ? maxWidth : room;
  if (hi <= kPaneMinWidth) return kPaneMinWidth;
  if (!desired.isFinite) return kPaneMinWidth;
  return desired.clamp(kPaneMinWidth, hi).toDouble();
}

/// 存储/外部传入的栏宽先消毒: 非有限回退默认, 其余夹进 [最小, 各自最大]。
/// boardWidth 计算 otherWidth 时必须用消毒后的 contacts, 不能用原始存储值,
/// 否则损坏的 contacts=100 会放大 board 的 room, 把中栏压到保底以下 (F1)。
double sanitizePaneWidth(double? value, double fallback, double maxWidth) {
  final double v = (value == null || !value.isFinite) ? fallback : value;
  return v.clamp(kPaneMinWidth, maxWidth).toDouble();
}

/// 三栏宽度组合定版: 先消毒两侧, board 对消毒后的 contacts 钳制,
/// contacts 再对定版 board 钳制。总宽够时中栏 >= kCenterMinWidth。
({double contacts, double board}) resolvePaneWidths({
  required double totalWidth,
  required double gaps,
  required bool boardOpen,
  required double? contactsOverride,
  required double? boardOverride,
  required double defaultContacts,
  required double defaultBoard,
}) {
  final double contactsSeed =
      sanitizePaneWidth(contactsOverride, defaultContacts, kContactsMaxWidth);
  final double board = boardOpen
      ? clampPaneWidth(
          desired:
              sanitizePaneWidth(boardOverride, defaultBoard, kBoardMaxWidth),
          maxWidth: kBoardMaxWidth,
          totalWidth: totalWidth,
          otherWidth: contactsSeed,
          gaps: gaps,
        )
      : defaultBoard;
  final double contacts = clampPaneWidth(
    desired: contactsSeed,
    maxWidth: kContactsMaxWidth,
    totalWidth: totalWidth,
    otherWidth: boardOpen ? board : 0,
    gaps: gaps,
  );
  return (contacts: contacts, board: board);
}

/// 三栏默认栏宽随总宽缩放 (主人 2026-12-27 截图 1918x1018:
/// 旧默认 1160 以上写死 316/304, 中栏 Expanded 吃全部增量到
/// 约 1174 占 65% 大片空, 左右各约 17% 被挤)。
/// >=1160 左右按比例放大封顶 (1810 时 380/416, 中栏约 55%);
/// 980-1160 保持旧值不回归; <980 看板默认折叠, 左栏随窄收缩。
/// 只定默认值, 用户拖动 override 与中栏保底钳制不变。
({double contacts, double board}) defaultPaneWidths({
  required double totalWidth,
  required bool boardOpen,
}) {
  if (!totalWidth.isFinite || totalWidth <= 0) {
    return (contacts: 316, board: 304);
  }
  if (totalWidth >= 1160) {
    return (
      contacts: (totalWidth * 0.21).clamp(316, 400).toDouble(),
      board: (totalWidth * 0.23).clamp(304, 440).toDouble(),
    );
  }
  if (totalWidth >= 980) {
    return (contacts: 292, board: 284);
  }
  return (
    contacts: boardOpen
        ? 292
        : (totalWidth * 0.38).clamp(240, 324).toDouble(),
    board: 284,
  );
}

String taskStatusLabel(String status) {
  switch (status) {
    case 'submitted':
      return tr('已派发 · 等 agent 接');
    case 'working':
      return tr('进行中');
    case 'completed':
      return tr('已完成');
    case 'failed':
      return tr('失败');
    case 'cancelled':
      return tr('已取消');
    default:
      return status.isEmpty ? tr('未知') : status;
  }
}

/// #k0v13z 派发键 (uuid v4), 与 tasks_page 的 _newDispatchKey 同算法。
String newDispatchKey() {
  final Random rnd = Random.secure();
  final List<int> b = List<int>.generate(16, (_) => rnd.nextInt(256));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  String h(int i) => b[i].toRadixString(16).padLeft(2, '0');
  final String s = List<String>.generate(16, h).join();
  return '${s.substring(0, 8)}-${s.substring(8, 12)}-${s.substring(12, 16)}-'
      '${s.substring(16, 20)}-${s.substring(20)}';
}

/// 本地乐观发送状态 (#udc1vb): 点击立即上屏, Hub 确认转已发送,
/// 失败标失败可重试。localId 同时是幂等键, 重试不产生第二条。
enum LocalSendState { sending, sent, failed }

class LocalSend {
  LocalSend({
    required this.localId,
    required this.text,
    required this.dispatchNewTask,
    this.taskId,
  });

  final String localId;
  final String text;

  /// 首发时无当前任务 = 走派发新任务; 重试必须走同一条路 (同派发键
  /// 返回原任务), 不能改发消息, 否则超时已建的任务会多一条正文。
  bool dispatchNewTask;
  String? taskId;
  LocalSendState state = LocalSendState.sending;
  String? serverMessageId;
  String? error;

  /// 两段延迟实测毫秒: 点击->本地显示 / 点击->Hub 确认。
  int? localRenderMs;
  int? hubConfirmMs;
  final Stopwatch clock = Stopwatch()..start();
}

/// 服务端回声对账: 回声的 client_key 等于 localId (发消息) 或
/// dispatch:<localId>:body (派发新任务的正文), 或 message_id 等于
/// 已确认的 serverMessageId 时, 本地气泡撤下, 只留服务端那条。
/// 失败但其实已落 Hub 的 (超时) 也在这里被回声收走, 不双显。
///
/// Hub 存的 idempotency_key 是复合键
/// tenant:sender:task:event:client_key, 各段 percent-encode 后拼接
/// (fleet-kit messaging.idempotency_key), list_messages 原样返回:
/// 派发回声末段是 dispatch%3A<localId>%3Abody, 精确比裸键永不命中。
/// 故拆 ':' 取末段 unquote 后再比; 裸键 (旧格式/直传) 原样也算命中,
/// 裸 dispatch:<localId>:body 的末段只是 body, 靠原样匹配兼容。
List<LocalSend> reconcileLocalSends(
    List<LocalSend> locals, List<TaskMessage> server) {
  final Set<String> echoKeys = <String>{};
  for (final TaskMessage m in server) {
    final String? key = m.idempotencyKey;
    if (key == null) continue;
    echoKeys.add(key);
    final String last = key.split(':').last;
    try {
      echoKeys.add(Uri.decodeComponent(last));
    } on ArgumentError {
      echoKeys.add(last);
    }
  }
  final Set<String> echoIds = <String>{
    for (final TaskMessage m in server) m.messageId,
  };
  return locals.where((LocalSend l) {
    if (echoKeys.contains(l.localId)) return false;
    if (echoKeys.contains('dispatch:${l.localId}:body')) return false;
    if (l.serverMessageId != null && echoIds.contains(l.serverMessageId)) {
      return false;
    }
    return true;
  }).toList();
}

class AgentsPage extends ConsumerStatefulWidget {
  const AgentsPage({super.key, this.topBanner, this.eventStream});

  /// 更新横条 (§4.12), 由主壳传入, 有新版时出现在本页顶部。
  final Widget? topBanner;

  /// 测试可注入假 SSE 流; 为空时默认按 AuthStore 新建真实 EventStream。
  final EventStream? eventStream;

  @override
  ConsumerState<AgentsPage> createState() => _AgentsPageState();
}

class _AgentsPageState extends ConsumerState<AgentsPage> {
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
  static const FlutterSecureStorage _localStorage = FlutterSecureStorage();
  static const String _localStateKey = 'agents_local_state_v1';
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

  Future<void> _loadLocal() async {
    final VendorStore store = ref.read(vendorStoreProvider);
    final Map<String, String> vendors = await store.readVendorMap();
    final Map<String, String> roles = await store.readRoleMap();
    final String slot = await store.readMainSlot();
    final Map<String, double> paneWidths = await store.readPaneWidths();
    final AgentSortMode sortMode = await store.readAgentSortMode();
    await _loadLocalMemberSets();
    if (!mounted) return;
    setState(() {
      _vendorMap = vendors;
      _roleMap = roles;
      _mainSlotId = slot;
      _contactsWidthOverride = paneWidths['contacts'];
      _boardWidthOverride = paneWidths['board'];
      _sortMode = sortMode;
    });
  }

  Future<void> _loadLocalMemberSets() async {
    try {
      final String? raw = await _localStorage.read(key: _localStateKey);
      if (raw == null || raw.isEmpty) return;
      final dynamic decoded = jsonDecode(raw);
      if (decoded is! Map) return;
      Set<String> ids(String key) => decoded[key] is List
          ? (decoded[key] as List).map((dynamic e) => e.toString()).toSet()
          : <String>{};
      _pinnedIds = ids('pinned');
      _archivedIds = ids('archived');
      _deletedIds = ids('deleted');
    } catch (_) {
      // 本地集损坏按空处理, 不挡成员列表。
    }
  }

  Future<void> _persistLocalMemberSets() async {
    try {
      await _localStorage.write(
        key: _localStateKey,
        value: jsonEncode(<String, List<String>>{
          'pinned': _pinnedIds.toList(),
          'archived': _archivedIds.toList(),
          'deleted': _deletedIds.toList(),
        }),
      );
    } catch (_) {
      // 存不上只影响重启恢复, 本次会话内状态照常生效。
    }
  }

  void _startEventStream() {
    final EventStream stream = widget.eventStream ??
        EventStream(
          authStore: ref.read(authStoreProvider),
        );
    _eventStream = stream;
    _eventSubscription = stream.events.listen((HubEvent event) {
      // 与侧栏角标共用同一触发集 (badgeRefreshOnEvent), 防漂移。
      if (badgeRefreshOnEvent(event.type)) {
        _scheduleRefresh();
      }
    });
    _statusSubscription = stream.status.listen((EventStreamStatus status) {
      if (!mounted) return;
      _fallback.onStatus(status);
    });
    stream.connect();
  }

  void _scheduleRefresh() {
    // SSE event = server state changed; cached GETs are stale.
    ref.read(apiClientProvider).invalidateGetCache();
    _refreshDebounce?.cancel();
    _refreshDebounce = Timer(const Duration(milliseconds: 300), () {
      if (!mounted) return;
      _refresh();
    });
  }

  Future<void> _refresh({bool showSpinner = false}) async {
    if (showSpinner) {
      setState(() {
        _loading = true;
        _error = null;
      });
    }
    try {
      final ApiClient api = ref.read(apiClientProvider);
      // B4-R3: bootstrap 单次短超时探针与 listApprovals 并发
      // (同一 Future.wait), 分区为 null 逐区回退单端点;
      // Hub 不可达时批准列表与回退不被探针重试链拖住。
      final AgentsHomeData home = await api.loadAgentsHome();
      if (!mounted) return;
      setState(() {
        _agents = home.agents;
        _tasks = home.tasks;
        _approvals = home.approvals;
        _loading = false;
        _error = null;
        _refreshTick++;
        final String? autoOpened = _ensureDefaultSelection();
        if (autoOpened != null && _unreadOf(autoOpened) > 0) {
          _pendingAutoMarkReadAgentId = null;
          _markReadIfUnread(autoOpened);
        }
      });
      unawaited(_fillSubscriptionVendors());
      unawaited(_refreshGroupChats());
    unawaited(_refreshProjects());
      unawaited(_refreshDispatchQuota());
      unawaited(_refreshUnread());
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _error = e is ApiException ? e.message : tr('加载成员列表失败, 请重试');
      });
    }
  }

  /// 卡4 官方额度单独拉: #303 未合入的 Hub 无 /dispatch/quota,
  /// 失败保持空表不挡成员列表, 也不显假未知行。
  Future<void> _refreshDispatchQuota() async {
    try {
      final Map<String, dynamic> data =
          await ref.read(apiClientProvider).getDispatchQuota();
      final Map<String, List<QuotaSnapshotView>> out =
          quotaByAgent(parseQuotaSnapshots(data));
      if (mounted) setState(() => _dispatchQuota = out);
    } catch (_) {
      // 旧 Hub 无此接口时保持无官方额度显示。
    }
  }

  Future<void> _refreshUnread() async {
    try {
      final Map<String, dynamic> data =
          await ref.read(apiClientProvider).getUnread();
      final Map<String, Map<String, dynamic>> out =
          <String, Map<String, dynamic>>{};
      for (final dynamic a
          in (data['agents'] as List<dynamic>? ?? <dynamic>[])) {
        if (a is Map && a['agent_id'] != null) {
          out[a['agent_id'].toString()] = Map<String, dynamic>.from(a);
        }
      }
      if (mounted) {
        String? autoMarkId;
        setState(() {
          _unread = out;
          _unreadTotal = (data['total'] as num?)?.toInt() ?? 0;
          if (_pendingAutoMarkReadAgentId != null &&
              _openChatId == null &&
              _openAgentId == _pendingAutoMarkReadAgentId) {
            autoMarkId = _pendingAutoMarkReadAgentId;
            _pendingAutoMarkReadAgentId = null;
          }
        });
        final String? toMark = autoMarkId;
        if (toMark != null) {
          _markReadIfUnread(toMark);
        }
      }
    } catch (_) {
      // 旧 Hub 无收件箱接口时保持无角标。
    }
  }

  int _unreadOf(String agentId) =>
      (_unread[agentId]?['unread'] as num?)?.toInt() ?? 0;

  int _highPriorityOf(String agentId) =>
      (_unread[agentId]?['high_priority'] as num?)?.toInt() ?? 0;

  String _quotaLine(Agent agent) {
    final List<String> parts = <String>[
      trf('响应: {0}', <Object?>[agent.responseTierLabel]),
    ];
    if (agent.capabilities.isNotEmpty) {
      parts.add(trf('能力: {0}', <Object?>[agent.capabilities.join('/')]));
    }
    return parts.join(' · ');
  }

  /// 群聊列表单独拉: 失败只保留旧列表, 不挡成员列表 (Hub 未升级时也不报错)。
  Future<void> _refreshGroupChats() async {
    try {
      final List<GroupChat> chats =
          await ref.read(apiClientProvider).listGroupChats();
      if (!mounted) return;
      String? autoOpened;
      setState(() {
        _groupChats = chats;
        if (_openChatId != null &&
            !chats.any((GroupChat c) => c.chatId == _openChatId)) {
          _openChatId = null; // 别的端删了这个群
        }
        final String? picked = _ensureDefaultSelection();
        autoOpened = picked;
        if (picked != null && _unreadOf(picked) > 0) {
          _pendingAutoMarkReadAgentId = null;
        }
      });
      final String? toMark = autoOpened;
      if (toMark != null) {
        _markReadIfUnread(toMark);
      }
    } catch (_) {
      // 保持现有列表。
    }
  }

  /// 真实成员 (排除 Hub 预置种子): 列表、计数、槽位、群聊选人都用它。
  List<Agent> get _members => _agents
      .where(isDisplayMember)
      .where((Agent a) => !_deletedIds.contains(a.agentId))
      .where((Agent a) => _showArchived || !_archivedIds.contains(a.agentId))
      .toList();

  /// 含归档的真实成员 (归档区计数/恢复用), 已删永不回列表。
  List<Agent> get _allMembers => _agents
      .where(isDisplayMember)
      .where((Agent a) => !_deletedIds.contains(a.agentId))
      .toList();

  /// 已连接成员: 项目筛选与收起不得误藏 (主人 2026-12-23 05:55 ET)。
  bool _isConnected(Agent a) =>
      a.status.toLowerCase() == 'active' &&
      !a.isNativePending &&
      !a.isDisconnected;

  /// 本租户群聊映射的任务 (单聊面板要排除, §5 单聊面板修正)。
  Set<String> get _groupTaskIds => <String>{
        for (final GroupChat c in _groupChats) ...c.taskIds,
      };

  GroupChat? get _openChat {
    for (final GroupChat c in _groupChats) {
      if (c.chatId == _openChatId) return c;
    }
    return null;
  }

  ProjectItem? get _selectedProject {
    final String? pid = _selectedProjectId;
    if (pid == null) return null;
    for (final ProjectItem p in _projects) {
      if (p.projectId == pid) return p;
    }
    return null;
  }

  Future<void> _refreshProjects() async {
    try {
      final List<ProjectItem> items =
          await ref.read(apiClientProvider).listProjects();
      if (!mounted) return;
      setState(() {
        _projects = items;
        if (_selectedProjectId != null &&
            !items.any((ProjectItem p) => p.projectId == _selectedProjectId)) {
          _selectedProjectId = null;
        }
      });
    } catch (_) {
      // 旧版 Hub 不支持 /projects 时静默降级为全部项目视图。
    }
  }

  /// 项目标签拖动落位: 先本地乐观换位, 再把顺序存 Hub; 存失败
  /// 回滚到拖前顺序并显式报错, 不静默假装已保存。
  Future<void> _onReorderProjects(int oldIndex, int newIndex) async {
    final List<String> ids =
        _projects.map((ProjectItem p) => p.projectId).toList();
    final List<String> next = reorderVisibleIds(ids, oldIndex, newIndex);
    if (next.join('^@') == ids.join('^@')) return;
    final List<ProjectItem> previous = _projects;
    final Map<String, ProjectItem> byId = <String, ProjectItem>{
      for (final ProjectItem p in _projects) p.projectId: p,
    };
    setState(() {
      _projects = <ProjectItem>[
        for (final String id in next)
          if (byId[id] != null) byId[id]!,
      ];
    });
    try {
      await ref.read(apiClientProvider).reorderProjects(next);
    } catch (e) {
      if (!mounted) return;
      setState(() => _projects = previous);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(e is ApiException
              ? trf('项目排序保存失败: {0}', <Object?>[e.message])
              : tr('项目排序保存失败, 已恢复原顺序, 请重试')),
        ),
      );
    }
  }

  Future<void> _openProjectEditor({ProjectItem? existing}) async {
    final ProjectFormResult? res = await showProjectEditorDialog(
      context,
      existing: existing,
      allAgents: _members,
    );
    if (res == null || !mounted) return;
    final ApiClient api = ref.read(apiClientProvider);
    try {
      if (res.deleteRequested && existing != null) {
        await api.deleteProject(existing.projectId);
        if (!mounted) return;
        setState(() {
          if (_selectedProjectId == existing.projectId) {
            _selectedProjectId = null;
          }
        });
        await _refreshProjects();
        return;
      }
      if (existing == null) {
        final ProjectItem created = await api.createProject(
          name: res.name,
          description: res.description,
          agentIds: res.agentIds,
        );
        await _refreshProjects();
        if (!mounted) return;
        setState(() => _selectedProjectId = created.projectId);
      } else {
        await api.updateProject(
          existing.projectId,
          name: res.name,
          description: res.description,
          agentIds: res.agentIds,
        );
        await _refreshProjects();
      }
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(trf('项目操作失败: {0}', <Object?>[e.message]))),
      );
    }
  }

  /// 仅按当前项目范围过滤的群聊列表（忽略搜索词 _query），用于校验已打开群聊有效性。
  List<GroupChat> get _scopedGroupChats {
    final ProjectItem? proj = _selectedProject;
    final Set<String>? allowed = proj?.memberAgentIds.toSet();
    if (allowed == null) return _groupChats;
    return _groupChats
        .where((GroupChat c) =>
            c.members.any((GroupChatMember m) => allowed.contains(m.agentId)))
        .toList();
  }

  /// 仅按当前项目范围过滤的成员列表（忽略搜索词 _query 与 _onlyUnread）。
  List<Agent> get _scopedMembers {
    final ProjectItem? proj = _selectedProject;
    final Set<String>? allowed = proj?.memberAgentIds.toSet();
    return _members
        .where((Agent a) => a.agentId != _mainSlotId)
        .where((Agent a) =>
            allowed == null || allowed.contains(a.agentId) || _isConnected(a))
        .toList();
  }

  /// 项目条删除: 二次确认后 DELETE /projects/{id} (成员本身不删)。
  Future<void> _deleteProject(ProjectItem project) async {
    if (!await _confirm(
      trf('删除项目 {0}?', <Object?>[project.name]),
      tr('只删项目分组, 成员和任务都保留。'),
      tr('删除项目'),
    )) {
      return;
    }
    try {
      await ref.read(apiClientProvider).deleteProject(project.projectId);
      if (!mounted) return;
      setState(() {
        if (_selectedProjectId == project.projectId) {
          _selectedProjectId = null;
        }
      });
      _snack(trf('已删除项目 {0}', <Object?>[project.name]));
      await _refreshProjects();
    } on ApiException catch (e) {
      _snack(trf('删除项目失败: {0}', <Object?>[e.message]));
    }
  }

  Future<void> _showProjectMenu(ProjectItem project, Offset position) async {
    final RenderBox overlay =
        Overlay.of(context).context.findRenderObject()! as RenderBox;
    final String? choice = await showMenu<String>(
      context: context,
      position: RelativeRect.fromRect(
        position & const Size(1, 1),
        Offset.zero & overlay.size,
      ),
      items: <PopupMenuEntry<String>>[
        PopupMenuItem<String>(value: 'rename', child: Text(tr('更名'))),
        PopupMenuItem<String>(value: 'members', child: Text(tr('管理成员'))),
        PopupMenuItem<String>(value: 'delete', child: Text(tr('删除项目'))),
      ],
    );
    if (!mounted || choice == null) return;
    if (choice == 'rename') await _renameProject(project);
    if (choice == 'members') await _openProjectEditor(existing: project);
    if (choice == 'delete') await _deleteProject(project);
  }

  /// 已建项目更名：专用弹窗 + PATCH /projects/{id} 只改 name。
  Future<void> _renameProject(ProjectItem project) async {
    final String? name =
        await showProjectRenameDialog(context, project: project);
    if (name == null || !mounted) return;
    try {
      await ref
          .read(apiClientProvider)
          .updateProject(project.projectId, name: name);
      await _refreshProjects();
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(trf('项目已更名为「{0}」', <Object?>[name]))),
      );
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(trf('项目更名失败: {0}', <Object?>[e.message]))),
      );
    }
  }

  List<GroupChat> get _listGroupChats {
    final String q = _query.trim().toLowerCase();
    return _scopedGroupChats.where((GroupChat c) {
      if (q.isEmpty) return true;
      if (c.name.toLowerCase().contains(q)) return true;
      if (c.preview.toLowerCase().contains(q)) return true;
      return c.members.any((GroupChatMember m) =>
          m.displayName.toLowerCase().contains(q) ||
          m.agentId.toLowerCase().contains(q));
    }).toList();
  }

  void _markReadIfUnread(String agentId) {
    if (_unreadOf(agentId) > 0) {
      unawaited(ref
          .read(apiClientProvider)
          .markRead(agentId)
          .then((_) => _refreshUnread())
          .catchError((_) => null));
    }
  }

  void _openAgent(String agentId) {
    setState(() {
      _openAgentId = agentId;
      _openChatId = null;
      _pendingAutoMarkReadAgentId = null;
    });
    _markReadIfUnread(agentId);
  }

  void _openGroup(String chatId) => setState(() {
        _openChatId = chatId;
        _openAgentId = null;
        _pendingAutoMarkReadAgentId = null;
      });

  /// 工作台首屏/切项目时自动打开一个有效会话，避免中间最大版面长期空置：
  /// 有效性校验与默认兜底均基于当前项目范围内未受 _query / _onlyUnread 过滤的列表，
  /// 避免在左侧搜索框打字时刷新把当前正在阅读的群聊或单聊踢掉。
  /// 返回本次新自动打开的 agentId（若有），供调用方同步清未读。
  String? _ensureDefaultSelection() {
    final ProjectItem? proj = _selectedProject;
    final Set<String>? allowed = proj?.memberAgentIds.toSet();
    final List<GroupChat> chats = _scopedGroupChats;
    final List<Agent> members = _scopedMembers;

    if (_openChatId != null &&
        !chats.any((GroupChat c) => c.chatId == _openChatId)) {
      _openChatId = null;
    }
    if (_openAgentId != null) {
      final Agent? current = _agentById(_openAgentId);
      final bool inProject = allowed == null ||
          allowed.contains(_openAgentId) ||
          (current != null && _isConnected(current));
      if (current == null || !inProject) {
        _openAgentId = null;
      }
    }
    if (_openChatId != null || _openAgentId != null) return null;

    final Agent? slot = _agentById(_mainSlotId);
    if (slot != null && (allowed == null || allowed.contains(slot.agentId))) {
      _openAgentId = slot.agentId;
      _pendingAutoMarkReadAgentId = slot.agentId;
      return slot.agentId;
    }
    if (chats.isNotEmpty) {
      _openChatId = chats.first.chatId;
      _pendingAutoMarkReadAgentId = null;
      return null;
    }
    if (members.isNotEmpty) {
      _openAgentId = members.first.agentId;
      _pendingAutoMarkReadAgentId = members.first.agentId;
      return members.first.agentId;
    }
    return null;
  }

  /// "+" 菜单 (§5): 两项并排 "添加成员" (连接流程, 行为不变) / "创建群聊"。
  /// 不新增 "创建 Agent" 文案 (原则 8: Hubay 不造 agent)。
  Future<void> _onAddMenu(String choice) async {
    if (choice == 'member') {
      await _openRegister();
    } else if (choice == 'group') {
      await _openCreateGroup();
    }
  }

  Future<void> _openCreateGroup() async {
    final GroupChat? chat = await showDialog<GroupChat>(
      context: context,
      builder: (_) => CreateGroupChatDialog(agents: _members),
    );
    if (chat == null || !mounted) return;
    await _refreshGroupChats();
    if (!mounted) return;
    _openGroup(chat.chatId);
  }

  /// 右键 (触屏长按同效) 群聊: 改名 / Pin 或 Unpin / 删除群聊。
  Future<void> _showGroupMenu(GroupChat chat, Offset position) async {
    final RenderBox overlay =
        Overlay.of(context).context.findRenderObject()! as RenderBox;
    final String? choice = await showMenu<String>(
      context: context,
      position: RelativeRect.fromRect(
        position & const Size(1, 1),
        Offset.zero & overlay.size,
      ),
      items: <PopupMenuEntry<String>>[
        PopupMenuItem<String>(value: 'rename', child: Text(tr('改名'))),
        PopupMenuItem<String>(
            value: 'pin', child: Text(chat.isPinned ? 'Unpin' : 'Pin')),
        PopupMenuItem<String>(value: 'delete', child: Text(tr('删除群聊'))),
      ],
    );
    if (choice == null || !mounted) return;
    bool changed = false;
    if (choice == 'rename') {
      changed = await renameGroupChatFlow(context, ref, chat) != null;
    } else if (choice == 'pin') {
      changed = await togglePinGroupChatFlow(context, ref, chat);
    } else if (choice == 'delete') {
      changed = await deleteGroupChatFlow(context, ref, chat);
      if (changed && mounted && _openChatId == chat.chatId) {
        setState(() => _openChatId = null);
      }
    }
    if (changed) await _refreshGroupChats();
  }

  /// 本地映射里没有的成员, 用订阅记录的 vendor 补位 (无记录 = 200 + null)。
  Future<void> _fillSubscriptionVendors() async {
    final ApiClient api = ref.read(apiClientProvider);
    for (final Agent agent in _members) {
      final String id = agent.agentId;
      if (_vendorMap.containsKey(id) || _subscriptionLookedUp.contains(id)) {
        continue;
      }
      _subscriptionLookedUp.add(id);
      try {
        final Map<String, dynamic> data = await api.getAgentSubscription(id);
        final dynamic sub = data['subscription'];
        if (sub is Map) {
          final dynamic vendor = sub['vendor'];
          if (vendor is String && vendor.isNotEmpty && mounted) {
            setState(() => _subscriptionVendor[id] = vendor);
          }
        }
      } catch (_) {
        // 取不到订阅就保持字母圆, 不报错。
      }
    }
  }

  String? _vendorFor(String id) {
    final String? mapped = _vendorMap[id] ?? _subscriptionVendor[id];
    if (mapped != null && mapped.isNotEmpty) return mapped;
    for (final Agent a in _members) {
      if (a.agentId == id && a.product.isNotEmpty) return a.product;
    }
    return mapped;
  }

  /// 存储的职责原值 (Hub 为准, 本地旧映射兜底); 没存过返回 null。
  /// 判空/预填只用这个, 不许拿显示文案 (译文) 当哨兵比较:
  /// 英文模式显示 Unknown role, 比较中文哨兵恒假会把译文存成职责。
  String? _rawRoleFor(Agent agent) {
    if (agent.role.isNotEmpty) return agent.role;
    final String? role = _roleMap[agent.agentId];
    if (role != null && role.isNotEmpty) return role;
    return null;
  }

  String _roleFor(Agent agent) {
    final String? raw = _rawRoleFor(agent);
    if (raw != null) return raw;
    if (agent.agentId == VendorStore.defaultMainSlot) {
      return VendorStore.defaultMainSlotRole;
    }
    return tr('角色未知');
  }

  AgentState _stateOf(Agent agent) =>
      deriveAgentState(agent, _tasks, _approvals);

  int _loadOf(Agent agent) => _tasks
      .where(
          (TaskItem t) => t.agentId == agent.agentId && t.status == 'working')
      .length;

  String _statusLine(Agent agent) {
    final SubscriptionReminder reminder = subscriptionReminder(
        agent.subscriptionStatus, agent.subscriptionExpiresAt);
    final String suffix =
        (reminder.level == SubscriptionReminderLevel.expiringSoon ||
            reminder.level == SubscriptionReminderLevel.expired)
        ? ' · ${reminder.text}'
        : '';
    final String quota = _quotaLine(agent);
    return '${_baseStatusLine(agent)}$suffix${quota.isEmpty ? '' : ' · $quota'}';
  }

  String _baseStatusLine(Agent agent) {
    // Realtime step 1: 在线/离线/租约到期以 Hub presence_state 为准。
    if (agent.presenceState == 'lease_expired') {
      return trf('租约已到期: {0} 待退回', <Object?>[agent.leaseAttemptId]);
    }
    // 本体成员无握手证据 = 待握手, 不算已连接, 也不能派活冒充执行;
    // 已握手但会话不在 = 本体已绑定, 只是当前未在线。
    if (agent.isNativePending) {
      return agent.nativeHubCanWake
          ? tr('待本体握手: 未验 OAuth/runner, 还不能派活')
          : tr('待本体握手: 未验 OAuth, Hub 不能主动唤醒它');
    }
    final AgentState state = _stateOf(agent);
    switch (state) {
      case AgentState.running:
        // 运行中必带当前任务 + 最后心跳 (主人 2026-12-27)。
        final String hbLabel = lastHeartbeatLabel(agent);
        final String hbSuffix = hbLabel.isEmpty ? '' : ' · $hbLabel';
        final Iterable<TaskItem> doing = _tasks.where(
          (TaskItem t) => t.agentId == agent.agentId && t.status == 'working',
        );
        if (doing.isNotEmpty) {
          final TaskItem task = doing.first;
          return trf('正在做: {0}',
                  <Object?>[task.title.isEmpty ? task.taskId : task.title]) +
              hbSuffix;
        }
        final String current = currentTaskLabel(agent);
        if (agent.heartbeatStatus.toLowerCase() == 'blocked' &&
            hasFreshHeartbeat(agent)) {
          return (current.isEmpty
                  ? tr('工作中 · 卡住待解')
                  : trf('卡住待解: {0}', <Object?>[current])) +
              hbSuffix;
        }
        if (current.isNotEmpty) {
          return trf('正在做: {0}', <Object?>[current]) + hbSuffix;
        }
        return tr('工作中') + hbSuffix;
      case AgentState.waiting:
        final Iterable<Approval> pending = _approvals.where(
          (Approval a) => a.status == 'pending' && a.target == agent.agentId,
        );
        final String hbLabel = lastHeartbeatLabel(agent);
        final String hbSuffix = hbLabel.isEmpty ? '' : ' · $hbLabel';
        return (pending.isEmpty
                ? tr('还没连上: 发连接码给它')
                : trf('等批准: {0}', <Object?>[pending.first.operation])) +
            hbSuffix;
      case AgentState.offline:
        final String hbLabel = lastHeartbeatLabel(agent);
        final String hbSuffix = hbLabel.isEmpty ? '' : ' · $hbLabel';
        if (agent.status.toLowerCase() == 'unconnected') {
          return tr('未连接');
        }
        if (agent.isDisconnected) return tr('已断开') + hbSuffix;
        if (agent.status.toLowerCase() == 'suspended') {
          return tr('已暂停') + hbSuffix;
        }
        return (agent.isNativeVerified ? tr('本体已握手 · 会话未在线') : tr('离线')) +
            hbSuffix;
      case AgentState.unknown:
        // 状态真实性: 无报告显未知, 过期显截至时间, 不显空闲。
        final DateTime? asOf =
            agent.truthAsOf ?? agent.heartbeatAt ?? agent.lastSeenAt;
        if (agent.presenceState == 'stale' ||
            agent.truthFreshness == 'stale') {
          final String hbLabel = lastHeartbeatLabel(agent);
          return tr('状态已过期') + (hbLabel.isEmpty ? '' : ' · $hbLabel');
        }
        return asOf == null ? tr('状态未知, 等最新报告') : tr('状态未知');
      case AgentState.idle:
        // 旧 working 任务 + 新鲜 idle 释放降空闲时明说, 带最后心跳。
        final bool staleWorking = _tasks.any((TaskItem t) =>
                t.agentId == agent.agentId && t.status == 'working') ||
            ((agent.heartbeatStatus.toLowerCase() == 'working' ||
                    agent.heartbeatStatus.toLowerCase() == 'blocked') &&
                !hasFreshHeartbeat(agent));
        if (staleWorking) {
          final String hbLabel = lastHeartbeatLabel(agent);
          return tr('空闲 · 旧运行状态已过期') + (hbLabel.isEmpty ? '' : ' · $hbLabel');
        }
        final String hbLabel = lastHeartbeatLabel(agent);
        final String hbSuffix = hbLabel.isEmpty ? '' : ' · $hbLabel';
        if (hasActiveLease(agent) && agent.leaseAttemptId.isNotEmpty) {
          return trf('在线 · 持有租约 {0}', <Object?>[agent.leaseAttemptId]) +
              hbSuffix;
        }
        return (agent.presenceState == 'online' ? tr('在线 · 空闲') : tr('空闲')) +
            hbSuffix;
    }
  }

  Agent? _agentById(String? id) {
    if (id == null) return null;
    // 只认真实成员: 主聊槽位或旧会话指向种子时按未连接处理。
    for (final Agent a in _members) {
      if (a.agentId == id) return a;
    }
    return null;
  }

  /// 手动模式列表顺序 = Hub 顺序 (#yta086 拖动排序存 Hub
  /// sort_order, 未排过的按创建时间在后), 不再本地重排, 否则拖完
  /// 落位会被本地规则盖回去。状态/连接时间模式在过滤后本地排
  /// (sortAgentsForMode, 同组保 Hub 手动序) 且禁拖。只看未读在
  /// 手动模式保持未读时间序; 非手动模式以模式序为准, 不叠两套。
  List<Agent> get _listAgents {
    final String q = _query.trim().toLowerCase();
    final ProjectItem? proj = _selectedProject;
    final Set<String>? allowed = proj?.memberAgentIds.toSet();
    final List<Agent> list = _members
        .where((Agent a) => a.agentId != _mainSlotId)
        .where((Agent a) =>
            allowed == null || allowed.contains(a.agentId) || _isConnected(a))
        .where((Agent a) => !_onlyUnread || _unreadOf(a.agentId) > 0)
        .where(
            (Agent a) => _statusFilter == null || _stateOf(a) == _statusFilter)
        .where((Agent a) =>
            q.isEmpty ||
            a.name.toLowerCase().contains(q) ||
            a.agentId.toLowerCase().contains(q) ||
            _roleFor(a).toLowerCase().contains(q))
        .toList();
    final List<Agent> sorted;
    if (_onlyUnread && _sortMode == AgentSortMode.manual) {
      list.sort((Agent a, Agent b) {
        final String la = _unread[a.agentId]?['latest_at']?.toString() ?? '';
        final String lb = _unread[b.agentId]?['latest_at']?.toString() ?? '';
        return lb.compareTo(la);
      });
      sorted = list;
    } else {
      sorted = sortAgentsForMode(list, _sortMode, _stateOf);
    }
    // 成员置顶: 置顶段在前, 段内保原排序 (稳定分区)。
    return <Agent>[
      ...sorted.where((Agent a) => _pinnedIds.contains(a.agentId)),
      ...sorted.where((Agent a) => !_pinnedIds.contains(a.agentId)),
    ];
  }

  /// 拖动手柄落位: 先本地乐观换位, 再把完整成员顺序存 Hub; 存失败
  /// 回滚到拖前顺序并显式报错, 不静默假装已保存。
  Future<void> _onReorderMembers(
      List<Agent> visible, int oldIndex, int newIndex) async {
    // 非手动模式禁拖: UI 不给手柄, 回调再挡一层防误写 Hub。
    if (_sortMode != AgentSortMode.manual) return;
    final List<String> visibleIds =
        visible.map((Agent a) => a.agentId).toList();
    final List<String> newVisible =
        reorderVisibleIds(visibleIds, oldIndex, newIndex);
    if (newVisible.join('^@') == visibleIds.join('^@')) return;
    final List<String> full = mergeReorderedIds(
      _members.map((Agent a) => a.agentId).toList(),
      visibleIds,
      newVisible,
    );
    final List<Agent> previous = _agents;
    final Map<String, Agent> byId = <String, Agent>{
      for (final Agent a in _agents) a.agentId: a,
    };
    setState(() {
      _agents = <Agent>[
        for (final Agent a in previous)
          if (!full.contains(a.agentId)) a,
        for (final String id in full)
          if (byId[id] != null) byId[id]!,
      ];
    });
    try {
      await ref.read(apiClientProvider).reorderAgents(full);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _agents = previous;
        _error = e is ApiException
            ? trf('排序保存失败: {0}', <Object?>[e.message])
            : tr('排序保存失败, 已恢复原顺序, 请重试');
      });
    }
  }

  String get _summaryText {
    final Map<AgentState, int> counts = <AgentState, int>{
      for (final AgentState s in AgentState.values) s: 0,
    };
    for (final Agent a in _members) {
      counts[_stateOf(a)] = counts[_stateOf(a)]! + 1;
    }
    return trf('{0} 运行中 · {1} 空闲 · ',
            <Object?>[counts[AgentState.running], counts[AgentState.idle]]) +
        trf('{0} 等批准 · {1} 离线',
            <Object?>[counts[AgentState.waiting], counts[AgentState.offline]]) +
        trf(' · {0} 未知', <Object?>[counts[AgentState.unknown]]) +
        (_unreadTotal > 0 ? trf(' · {0} 未读', <Object?>[_unreadTotal]) : '');
  }

  Future<void> _setMainSlot(String agentId) async {
    await ref.read(vendorStoreProvider).setMainSlot(agentId);
    if (!mounted) return;
    setState(() => _mainSlotId = agentId);
  }

  /// 切换排序模式: 先内存生效, 再串行写本地持久化 (不写 Hub,
  /// 手动序 sort_order 不受模式切换影响)。
  void _setSortMode(AgentSortMode mode) {
    if (mode == _sortMode) return;
    setState(() => _sortMode = mode);
    final VendorStore store = ref.read(vendorStoreProvider);
    _sortModeWrite = _sortModeWrite.then((_) => store.writeAgentSortMode(mode));
    unawaited(_sortModeWrite);
  }

  void _snack(String text) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
  }

  Future<bool> _confirm(String title, String body, String okLabel) async {
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(title),
        content: Text(body),
        actions: <Widget>[
          TextButton(
              onPressed: () => Navigator.of(ctx).pop(false),
              child: Text(tr('取消'))),
          FilledButton(
              onPressed: () => Navigator.of(ctx).pop(true),
              child: Text(okLabel)),
        ],
      ),
    );
    return ok == true && mounted;
  }

  /// 未连接/非 active 成员去连接: 打开连接弹窗并预置已有档案,
  /// 直接生成连接码 (不重建档案)。本体未支持成员走普通成员路。
  Future<void> _reconnectMember(Agent agent) async {
    final String? done = await showDialog<String>(
      context: context,
      builder: (_) => _RegisterAgentDialog(
        initialName: agent.displayName,
        existingAgentId: agent.agentId,
        vendor: _vendorFor(agent.agentId),
        productPrefill: agent.product.isEmpty ? null : agent.product,
        allowGenericConnectCode: true,
      ),
    );
    if (done == null || !mounted) return;
    await _refresh();
  }

  /// 重发连接码: 先吊旧 key/码再生成新码并复制完整指令包。
  Future<void> _resendConnectCode(Agent agent) async {
    if (!canResendConnectCode(agent)) {
      _snack(trf('{0} 当前状态 {1}, 先批准/重新连接后再重发连接码',
          <Object?>[agent.displayName, agent.status]));
      return;
    }
    try {
      final ApiClient api = ref.read(apiClientProvider);
      try {
        await api.revokeConnectKeys(agent.agentId);
      } on ApiException catch (e) {
        if (e.statusCode != 404) rethrow;
      }
      final Map<String, dynamic> res = await api.createConnectCode(
        agentId: agent.agentId,
        name: agent.displayName,
        vendor: agent.product,
        recoverPending: false,
      );
      final String code = (res['code'] ?? '').toString();
      if (code.isEmpty) throw StateError('empty code');
      final String? hubUrl =
          await ref.read(authStoreProvider).connectHubUrl(tunnel.url);
      final String pack = hubUrl == null
          ? code
          : buildConnectInstructionPack(
              connectString: buildConnectString(hubUrl, code),
              name: agent.displayName,
              agentId: agent.agentId,
              product: agent.product.isEmpty ? null : agent.product,
            );
      await Clipboard.setData(ClipboardData(text: pack));
      // 只弹 toast 主人看不到码 (2026-12-29 真机反馈): 弹窗明文
      // 显示指令包 + 到期提示, 可再复制; 已自动复制一份。
      if (mounted) {
        await showDialog<void>(
          context: context,
          builder: (BuildContext ctx) => AlertDialog(
            title: Text(trf('把这段指令发给 {0}', <Object?>[agent.displayName])),
            content: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Text(trf('新连接码已生成并复制 (旧码已失效; {0})',
                      <Object?>[connectCodeExpiryHint(res)])),
                  const SizedBox(height: AppSpacing.sm),
                  SelectableText(pack),
                ],
              ),
            ),
            actions: <Widget>[
              TextButton(
                onPressed: () async {
                  await Clipboard.setData(ClipboardData(text: pack));
                  if (ctx.mounted) Navigator.of(ctx).pop();
                },
                child: Text(tr('复制指令包')),
              ),
              FilledButton(
                onPressed: () => Navigator.of(ctx).pop(),
                child: Text(tr('知道了')),
              ),
            ],
          ),
        );
      }
      await _refresh();
    } catch (e) {
      _snack(e is ApiException
          ? trf('重发连接码失败: {0}', <Object?>[e.message])
          : tr('重发连接码失败, 请重试'));
    }
  }

  /// 非 active 重连: 先试 approve, 被拦改走连接码弹窗。
  Future<void> _reconnectNonActive(Agent agent) async {
    // #j7xnag: Unconnected 是取消连接后保留的档案, 不走 approve,
    // 直接生成新连接码重连 (旧码已在取消时作废)。
    if (agent.status.toLowerCase() == 'pending') {
      try {
        await ref.read(apiClientProvider).reconnectAgent(agent.agentId);
        _snack(trf('{0} 已批准接入', <Object?>[agent.displayName]));
        await _refresh();
        return;
      } on ApiException {
        // 准入被订阅/确认拦: 落到连接码正路, 不报死路。
      }
    }
    await _reconnectMember(agent);
  }

  Future<void> _togglePinMember(Agent agent) async {
    setState(() {
      if (!_pinnedIds.remove(agent.agentId)) _pinnedIds.add(agent.agentId);
    });
    await _persistLocalMemberSets();
  }

  Future<void> _archiveMember(Agent agent, {bool archive = true}) async {
    if (archive) {
      if (!await _confirm(
        trf('归档 {0}?', <Object?>[agent.displayName]),
        tr('归档后它会被暂停、不能接活, 并从成员列表隐藏; '
            '可在筛选里打开「显示归档」恢复可见。'),
        tr('归档'),
      )) {
        return;
      }
      try {
        await ref.read(apiClientProvider).archiveAgentMember(agent.agentId);
      } on ApiException catch (e) {
        _snack(trf('归档失败: {0}', <Object?>[e.message]));
        return;
      }
    }
    setState(() {
      if (archive) {
        _archivedIds.add(agent.agentId);
        if (_openAgentId == agent.agentId) _openAgentId = null;
      } else {
        _archivedIds.remove(agent.agentId);
      }
    });
    await _persistLocalMemberSets();
    _snack(archive
        ? trf('已归档 {0}', <Object?>[agent.displayName])
        : trf('已取消归档 {0} (状态以 Hub 为准, 可能仍暂停)', <Object?>[agent.displayName]));
    await _refresh();
  }

  /// 删除成员: Hub 无真删除端点时回退断开+本地隐藏 (见
  /// api_client.deleteAgentMember), 文案如实说明, 不冒充真删。
  Future<void> _deleteMember(Agent agent) async {
    if (!await _confirm(
      trf('删除成员 {0}?', <Object?>[agent.displayName]),
      tr('删除后它会立即离线、连接密钥失效, 并从成员列表移除。'
          'Hub 没有真删除接口时, 档案会以断开状态留在 Hub, '
          '之后发新连接码还能连回。'),
      tr('删除成员'),
    )) {
      return;
    }
    try {
      final bool hard =
          await ref.read(apiClientProvider).deleteAgentMember(agent.agentId);
      setState(() {
        _deletedIds.add(agent.agentId);
        _pinnedIds.remove(agent.agentId);
        _archivedIds.remove(agent.agentId);
        _batchSelected.remove(agent.agentId);
        if (_openAgentId == agent.agentId) _openAgentId = null;
      });
      await _persistLocalMemberSets();
      _snack(hard
          ? trf('已删除 {0}', <Object?>[agent.displayName])
          : trf('已删除 {0} (Hub 无真删除接口, 已断开并移除)', <Object?>[agent.displayName]));
      await _refresh();
    } on ApiException catch (e) {
      _snack(trf('删除失败: {0}', <Object?>[e.message]));
    }
  }


  Future<void> _nudgeMember(Agent agent, {FleetHeartbeat? heartbeat}) async {
    final String detail = heartbeat == null
        ? ''
        : ' (${fleetHeartbeatLabel(heartbeat.status)}'
            '${heartbeat.attemptId == null ? '' : ' · ${heartbeat.attemptId}'})';
    final String text = trf('催办: 请回报当前进度与卡点{0}', <Object?>[detail]);
    if (!await _confirm(
      trf('催办 {0}?', <Object?>[agent.displayName]),
      trf('将给它派一条催办任务: {0}', <Object?>[text]),
      tr('催办'),
    )) {
      return;
    }
    try {
      await ref.read(apiClientProvider).nudgeAgent(
            agent.agentId,
            text: text,
            idempotencyKey: 'nudge-${newDispatchKey()}',
          );
      _snack(trf('已催办 {0}', <Object?>[agent.displayName]));
      await _refresh();
    } on ApiException catch (e) {
      _snack(trf('催办失败: {0}', <Object?>[e.message]));
    }
  }

  /// 批量操作: 对勾选成员逐个执行, 失败计数如实报, 不整批假成功。
  Future<void> _batchAction(String action) async {
    final List<Agent> targets = _allMembers
        .where((Agent a) => _batchSelected.contains(a.agentId))
        .toList();
    if (targets.isEmpty) {
      _snack(tr('先勾选成员'));
      return;
    }
    if (action == 'archive' || action == 'delete') {
      final bool ok = await _confirm(
        action == 'archive'
            ? trf('批量归档 {0} 名成员?', <Object?>[targets.length])
            : trf('批量删除 {0} 名成员?', <Object?>[targets.length]),
        action == 'archive'
            ? tr('归档后它们会被暂停并从列表隐藏, 可恢复可见。')
            : tr('删除后它们会离线、密钥失效并从列表移除。'),
        action == 'archive' ? tr('归档') : tr('删除成员'),
      );
      if (!ok) return;
    }
    int done = 0;
    int failed = 0;
    final List<String> codePacks = <String>[];
    for (final Agent a in targets) {
      try {
        final ApiClient api = ref.read(apiClientProvider);
        switch (action) {
          case 'archive':
            await api.archiveAgentMember(a.agentId);
            _archivedIds.add(a.agentId);
          case 'delete':
            await api.deleteAgentMember(a.agentId);
            _deletedIds.add(a.agentId);
            _pinnedIds.remove(a.agentId);
            _archivedIds.remove(a.agentId);
          case 'read':
            await api.markRead(a.agentId);
          case 'pin':
            _pinnedIds.add(a.agentId);
          case 'nudge':
            await api.nudgeAgent(a.agentId,
                text: tr('催办: 请回报当前进度与卡点'),
                idempotencyKey: 'nudge-${newDispatchKey()}');
          case 'code':
            // Pending/Suspended 的码兑换必死: 跳过计失败, 不生成
            // 死码也不吊旧码 (单成员菜单同样隐藏重发)。
            if (!canResendConnectCode(a)) {
              throw StateError('agent_not_approved: ${a.status}');
            }
            final Map<String, dynamic> res = await api.createConnectCode(
                agentId: a.agentId,
                name: a.displayName,
                vendor: a.product,
                recoverPending: false);
            codePacks.add(
                '${a.displayName}: ${res['code']} (${connectCodeExpiryHint(res)})');
        }
        done++;
      } catch (_) {
        failed++;
      }
    }
    if (codePacks.isNotEmpty) {
      await Clipboard.setData(ClipboardData(text: codePacks.join('\n')));
    }
    setState(() {
      _batchSelected.clear();
      if (_openAgentId != null && _deletedIds.contains(_openAgentId)) {
        _openAgentId = null;
      }
    });
    await _persistLocalMemberSets();
    _snack(failed == 0
        ? trf('批量完成 {0} 名成员{1}',
            <Object?>[done, codePacks.isEmpty ? '' : tr(', 连接码已复制')])
        : trf('批量完成 {0} 名, 失败 {1} 名', <Object?>[done, failed]));
    await _refresh();
    await _refreshUnread();
  }

  Future<void> _showMemberMenu(Agent agent, Offset position) async {
    final RenderBox overlay =
        Overlay.of(context).context.findRenderObject()! as RenderBox;
    final String? choice = await showMenu<String>(
      context: context,
      position: RelativeRect.fromRect(
        position & const Size(1, 1),
        Offset.zero & overlay.size,
      ),
      items: <PopupMenuEntry<String>>[
        PopupMenuItem<String>(value: 'status', child: Text(tr('队员状态'))),
        PopupMenuItem<String>(value: 'edit', child: Text(tr('编辑成员'))),
        PopupMenuItem<String>(value: 'main', child: Text(tr('设为主聊'))),
        PopupMenuItem<String>(value: 'wake', child: Text(tr('唤醒方式'))),
        PopupMenuItem<String>(
            value: 'pin',
            child: Text(
                _pinnedIds.contains(agent.agentId) ? tr('取消置顶') : tr('置顶成员'))),
        if (!_isConnected(agent))
          PopupMenuItem<String>(
              value: 'reconnect', child: Text(tr('去连接 / 重连'))),
        if (canResendConnectCode(agent))
          PopupMenuItem<String>(value: 'code', child: Text(tr('重发连接码'))),
        PopupMenuItem<String>(value: 'nudge', child: Text(tr('催办'))),
        // #j7xnag: 连接中/待批准可取消连接 (后端作废旧码/待批准)。
        if (canCancelAgentConnection(agent))
          PopupMenuItem<String>(
              value: 'cancel-connect', child: Text(tr('取消连接'))),
        // #jwwcpv: 已连接成员可断开 (二次确认在 _disconnectMember)。
        if (agent.status.toLowerCase() == 'active')
          PopupMenuItem<String>(value: 'disconnect', child: Text(tr('断开连接'))),
        PopupMenuItem<String>(value: 'unread', child: Text(tr('标为未读'))),
        PopupMenuItem<String>(value: 'batch', child: Text(tr('批量选择'))),
        PopupMenuItem<String>(
            value: 'archive',
            child: Text(_archivedIds.contains(agent.agentId)
                ? tr('取消归档')
                : tr('归档成员'))),
        PopupMenuItem<String>(value: 'delete', child: Text(tr('删除成员'))),
      ],
    );
    if (choice == 'cancel-connect' && mounted) {
      await _cancelConnectionMember(agent);
    }
    if (choice == 'disconnect' && mounted) await _disconnectMember(agent);
    if (choice == 'pin' && mounted) await _togglePinMember(agent);
    if (choice == 'reconnect' && mounted) {
      await _reconnectNonActive(agent);
    }
    if (choice == 'code' && mounted) await _resendConnectCode(agent);
    if (choice == 'nudge' && mounted) await _nudgeMember(agent);
    if (choice == 'archive' && mounted) {
      await _archiveMember(agent,
          archive: !_archivedIds.contains(agent.agentId));
    }
    if (choice == 'delete' && mounted) await _deleteMember(agent);
    if (choice == 'batch' && mounted) {
      setState(() {
        _batchMode = true;
        _batchSelected.add(agent.agentId);
      });
    }
    if (choice == 'main') await _setMainSlot(agent.agentId);
    if (choice == 'wake' && mounted) await _openWakeChannel(agent);
    if (choice == 'status' && mounted) _showMemberStatus(agent);
    if (choice == 'edit' && mounted) await _openEditMember(agent);
    if (choice == 'unread' && mounted) {
      await ref.read(apiClientProvider).markUnread(agent.agentId);
      await _refreshUnread();
    }
  }

  /// 队员状态卡 (合并版): 名单管理并入工作台后, 点队员右键看
  /// 状态。运行位置与本体模型由队员心跳自报, 未报显示未上报,
  /// Hubay 不猜也不推理。
  void _showMemberStatus(Agent agent) {
    final Iterable<TaskItem> doing = _tasks.where(
      (TaskItem t) => t.agentId == agent.agentId && t.status == 'working',
    );
    final String currentTask = doing.isEmpty
        ? tr('无')
        : (doing.first.title.isEmpty ? doing.first.taskId : doing.first.title);
    final DateTime? heartbeat = latestHeartbeatAt(agent);
    Widget row(String label, String value) => Padding(
          padding: const EdgeInsets.symmetric(vertical: 3),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              SizedBox(width: 110, child: Text(label)),
              Expanded(child: Text(value)),
            ],
          ),
        );
    showDialog<void>(
      context: context,
      builder: (BuildContext dialogContext) => AlertDialog(
        title: Text(agent.displayName),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            row(tr('状态'), _statusLine(agent)),
            row(tr('运行位置'), agent.runtimeLabel),
            row(tr('本体模型'), agent.modelLabel),
            row(tr('当前任务'), currentTask),
            row(tr('最近心跳'), heartbeat?.toLocal().toString() ?? tr('未上报')),
            row(tr('可派活给其他成员'), agent.canDispatch ? tr('是') : tr('否')),
            if ((_dispatchQuota[agent.agentId] ?? const <QuotaSnapshotView>[])
                .isNotEmpty) ...<Widget>[
              const SizedBox(height: 8),
              QuotaSnapshotList(views: _dispatchQuota[agent.agentId]!),
            ],
          ],
        ),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(),
            child: Text(tr('关闭')),
          ),
        ],
      ),
    );
  }

  /// 成员右键菜单「唤醒方式」: 看/改该成员登记的唤醒邮箱与 webhook。
  Future<void> _openWakeChannel(Agent agent) async {
    final ApiClient api = ref.read(apiClientProvider);
    await showDialog<void>(
      context: context,
      builder: (_) => WakeChannelDialog(
        agentName: agent.displayName,
        load: () => api.getAgentWake(agent.agentId),
        save: (String? email, String? webhookUrl, String? secret) =>
            api.updateAgentWake(agent.agentId,
                email: email, webhookUrl: webhookUrl, webhookSecret: secret),
      ),
    );
  }

  /// #j7xnag: 取消连接中/待批准成员。二次确认防误点; Hub 作废
  /// 旧连接码与待批准记录, 档案回未连接, 之后可重新去连接。
  Future<void> _cancelConnectionMember(Agent agent) async {
    if (!await _confirm(
      trf('取消连接 {0}?', <Object?>[agent.displayName]),
      tr('取消后, 已发出的连接码和待批准记录都会失效, '
          '这张卡回到未连接; 之后点「去连接」可重新连接。'),
      tr('取消连接'),
    )) {
      return;
    }
    try {
      await ref.read(apiClientProvider).cancelAgentConnection(agent.agentId);
      if (!mounted) return;
      _snack(trf('已取消连接 {0}', <Object?>[agent.displayName]));
      await _refresh();
    } on ApiException catch (e) {
      if (!mounted) return;
      _snack(trf('取消连接失败: {0}', <Object?>[e.message]));
    }
  }

  /// #jwwcpv: 断开已连接成员。二次确认防误点; 断开后立即离线且
  /// agent_key 失效, 之后重新发连接码可连回同一成员。
  Future<void> _disconnectMember(Agent agent) async {
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext dialogContext) => AlertDialog(
        title: Text(trf('断开 {0}?', <Object?>[agent.displayName])),
        content: Text(tr('断开后它会立即离线, 现在的连接密钥失效, 不能再接活或回报。') +
            tr('之后重新发一个连接码, 还能连回这个成员。')),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(false),
            child: Text(tr('取消')),
          ),
          FilledButton(
            onPressed: () => Navigator.of(dialogContext).pop(true),
            child: Text(tr('断开连接')),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    try {
      await ref.read(apiClientProvider).disconnectAgent(agent.agentId);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(trf('已断开 {0}', <Object?>[agent.displayName]))),
      );
      await _refresh();
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(trf('断开失败: {0}', <Object?>[e.message]))),
      );
    }
  }

  /// 编辑成员: 改显示名/职责存 Hub, agent_id 不变连接不断;
  /// 保存后刷新列表, 主槽/群聊/任务指派都读同一份成员数据。
  Future<void> _openEditMember(Agent agent) async {
    final bool? saved = await showDialog<bool>(
      context: context,
      builder: (_) => _EditMemberDialog(
        agent: agent,
        initialRole: _rawRoleFor(agent) ?? '',
      ),
    );
    if (saved == true && mounted) {
      await _loadLocal();
      await _refresh();
    }
  }

  /// 可连接的 agent 收起入口加展开列表 (主人 2026-12-22)。
  /// 心跳悬浮数值条 (muse FAIL 整改 + AMD DeepSeek 建议):
  /// 状态灯圆点 + 心跳数/超时数一行收起, 点击弹性展开心跳行
  /// (催办保留); 折进计数行下方, 不再左栏底部单独一块。
  List<Widget> _connectableSection(bool compact) {
    final String q = _query.trim().toLowerCase();
    final List<ConnectableAgentDef> matches = connectableAgentCatalog
        .where((ConnectableAgentDef d) =>
            q.isEmpty ||
            d.name.toLowerCase().contains(q) ||
            d.vendorLabel.toLowerCase().contains(q) ||
            d.form.toLowerCase().contains(q))
        .toList();
    final bool expanded = _connectableExpanded || q.isNotEmpty;
    return <Widget>[
      InkWell(
        key: const ValueKey<String>('connectable-agents-entry'),
        onTap: () =>
            setState(() => _connectableExpanded = !_connectableExpanded),
        child: Padding(
          padding: const EdgeInsets.fromLTRB(
              AppSpacing.sm, AppSpacing.sm, AppSpacing.sm, AppSpacing.xs),
          child: Row(
            children: <Widget>[
              Expanded(
                child: Text(
                  trf('可连接的 agent ({0})', <Object?>[matches.length]),
                  style: Theme.of(context).textTheme.labelMedium,
                ),
              ),
              Icon(expanded ? Icons.expand_less : Icons.expand_more, size: 18),
            ],
          ),
        ),
      ),
      if (expanded)
        for (final ConnectableAgentDef def in matches)
          _ConnectableAgentRow(
            def: def,
            compact: compact,
            onTap: () => _openConnectableGuide(def),
          ),
    ];
  }

  /// 「可连接的 agent」入口: 点开看该家接入指引, 指引里可直接添加成员。
  Future<void> _openConnectableGuide(ConnectableAgentDef def) async {
    final String? add = await showDialog<String>(
      context: context,
      builder: (_) => _ConnectableAgentGuideDialog(def: def),
    );
    if (!mounted || add == null) return;
    if (add == 'add' && def.canGenerateConnectCode) {
      await _openRegister(entry: def);
    } else if (add == 'generic') {
      // 本体未支持: 仍可发连接码添加为普通成员 (不预填产品、
      // 不冒充本体, 界面明示非本体)。
      await _openRegister(entry: def, genericMember: true);
    }
  }

  Future<void> _openRegister(
      {ConnectableAgentDef? entry,
      bool genericMember = false,
      String initialName = ''}) async {
    if (entry != null && !entry.canGenerateConnectCode && !genericMember) {
      return;
    }
    final String? newId = await showDialog<String>(
      context: context,
      builder: (_) => _RegisterAgentDialog(
        initialName: entry?.name ?? initialName,
        vendor: genericMember ? null : entry?.id,
        allowGenericConnectCode: genericMember,
        nativeProduct: (!genericMember && entry != null && entry.nativeOnly)
            ? entry.name
            : null,
        // 目录入口把产品名预填进连接码 vendor: redeem 落库 product
        // 以主人预填为准, agent 自报写错也不丢 logo/产品。本体
        // 未支持的入口不预填 (那类入口不该生成连接码冒充本体)。
        productPrefill: (!genericMember &&
                entry != null &&
                entry.bodyStatus != 'unsupported')
            ? entry.name
            : null,
      ),
    );
    if (newId == null || !mounted) return;
    await _loadLocal();
    if (!mounted) return;
    await _refresh();
  }

  void _persistPaneWidths() {
    unawaited(ref.read(vendorStoreProvider).writePaneWidths(<String, double>{
      if (_contactsWidthOverride != null) 'contacts': _contactsWidthOverride!,
      if (_boardWidthOverride != null) 'board': _boardWidthOverride!,
    }));
  }

  @override
  Widget build(BuildContext context) {
    final Agent? slot = _agentById(_mainSlotId);
    final Agent? open = _agentById(_openAgentId);
    final GroupChat? openChat = _openChat;
    return Padding(
      // 顶部收紧 (主人 2026-12-27: 顶部太高大片空): 纵向 md -> sm。
      padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.sm, vertical: AppSpacing.sm),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          if (widget.topBanner != null) ...<Widget>[
            widget.topBanner!,
            const SizedBox(height: AppSpacing.md),
          ],
          _buildProjectBar(context),
          const SizedBox(height: AppSpacing.sm),
          Expanded(
            child: LayoutBuilder(
              builder: (BuildContext context, BoxConstraints constraints) {
                final bool wide = constraints.maxWidth >= 980;
                final bool boardOpen = _boardVisibleOverride ?? wide;
                final double gap = kPaneGap;
                final double gaps = boardOpen ? gap * 2 : gap;
                final ({double contacts, double board}) defaults =
                    defaultPaneWidths(
                  totalWidth: constraints.maxWidth,
                  boardOpen: boardOpen,
                );
                final double defaultBoard = defaults.board;
                final double defaultContacts = defaults.contacts;
                final ({double contacts, double board}) paneWidths =
                    resolvePaneWidths(
                  totalWidth: constraints.maxWidth,
                  gaps: gaps,
                  boardOpen: boardOpen,
                  contactsOverride: _contactsWidthOverride,
                  boardOverride: _boardWidthOverride,
                  defaultContacts: defaultContacts,
                  defaultBoard: defaultBoard,
                );
                final double boardWidth = paneWidths.board;
                final double contactsWidth = paneWidths.contacts;
                return Row(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: <Widget>[
                    SizedBox(
                      width: contactsWidth,
                      child: GlassPanel(
                        solid: true,
                        padding: EdgeInsets.zero,
                        child: _buildContacts(
                          context,
                          slot,
                          boardOpen: boardOpen,
                          onToggleBoard: () => setState(
                              () => _boardVisibleOverride = !boardOpen),
                        ),
                      ),
                    ),
                    _PaneDivider(
                      width: gap,
                      onDrag: (double dx) => setState(() {
                        _contactsWidthOverride = clampPaneWidth(
                          desired: contactsWidth + dx,
                          maxWidth: kContactsMaxWidth,
                          totalWidth: constraints.maxWidth,
                          otherWidth: boardOpen ? boardWidth : 0,
                          gaps: gaps,
                        );
                      }),
                      onDragEnd: _persistPaneWidths,
                      onReset: () => setState(() {
                        _contactsWidthOverride = null;
                        _persistPaneWidths();
                      }),
                    ),
                    Expanded(
                      child: GlassPanel(
                        solid: true,
                        padding: EdgeInsets.zero,
                        child: openChat != null
                            ? GroupChatPane(
                                key: ValueKey<String>(openChat.chatId),
                                chat: openChat,
                                agents: _members,
                                vendorFor: _vendorFor,
                                refreshTick: _refreshTick,
                                fallbackPolling: _fallbackPolling,
                                onChanged: () =>
                                    unawaited(_refreshGroupChats()),
                                onDeleted: () {
                                  setState(() => _openChatId = null);
                                  unawaited(_refreshGroupChats());
                                },
                              )
                            : open == null
                            ? Center(
                                child: Text(
                                  tr('点左侧成员打开会话'),
                                      style: Theme.of(context)
                                          .textTheme
                                          .labelMedium,
                                ),
                              )
                            : _ConversationPane(
                                key: ValueKey<String>(open.agentId),
                                agent: open,
                                state: _stateOf(open),
                                role: _roleFor(open),
                                vendor: _vendorFor(open.agentId),
                                tasks: _tasks,
                                excludedTaskIds: _groupTaskIds,
                                refreshTick: _refreshTick,
                              ),
                      ),
                    ),
                    if (boardOpen) ...<Widget>[
                      _PaneDivider(
                        width: gap,
                        onDrag: (double dx) => setState(() {
                          _boardWidthOverride = clampPaneWidth(
                            desired: boardWidth - dx,
                            maxWidth: kBoardMaxWidth,
                            totalWidth: constraints.maxWidth,
                            otherWidth: contactsWidth,
                            gaps: gaps,
                          );
                        }),
                        onDragEnd: _persistPaneWidths,
                        onReset: () => setState(() {
                          _boardWidthOverride = null;
                          _persistPaneWidths();
                        }),
                      ),
                      SizedBox(
                        width: boardWidth,
                        child: GlassPanel(
                          solid: true,
                          padding: EdgeInsets.zero,
                          child: GlobalBoardPane(
                            tasks: _tasks,
                            refreshTick: _refreshTick,
                            project: _selectedProject,
                            projectAgents: _selectedProject == null
                                ? _members
                                : _members
                                    .where((Agent a) => _selectedProject!
                                        .memberAgentIds
                                        .contains(a.agentId))
                                    .toList(),
                            onTaskCreated: () => unawaited(_refresh()),
                            onRenameProject: _selectedProject == null
                                ? null
                                : () => _renameProject(_selectedProject!),
                            vendorFor: _vendorFor,
                            approvals: _approvals,
                            onOpenAgentChat: (Agent a) =>
                                _openAgent(a.agentId),
                            onClose: () =>
                                setState(() => _boardVisibleOverride = false),
                          ),
                        ),
                      ),
                    ],
                  ],
                );
              },
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildProjectBar(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final ProjectItem? active = _selectedProject;
    // 群聊/项目共用左侧搜索词: 项目条按名字过滤 (选中项不藏)。
    final String pq = _query.trim().toLowerCase();
    final List<ProjectItem> visibleProjects = pq.isEmpty
        ? _projects
        : _projects
            .where((ProjectItem p) =>
                p.name.toLowerCase().contains(pq) ||
                p.projectId == _selectedProjectId)
            .toList();
    return SizedBox(
      // 项目筛选与成员搜索合一行 (#l700gm): 高度容纳搜索框。
      height: 38,
      child: Row(
        children: <Widget>[
          _ProjectPill(
            key: const Key('project-pill-all'),
            index: 0,
            label: tr('全部项目'),
            selected: active == null,
            onTap: () {
              String? autoOpened;
              setState(() {
                _selectedProjectId = null;
                final String? picked = _ensureDefaultSelection();
                autoOpened = picked;
                if (picked != null && _unreadOf(picked) > 0) {
                  _pendingAutoMarkReadAgentId = null;
                }
              });
              final String? toMark = autoOpened;
              if (toMark != null) _markReadIfUnread(toMark);
            },
          ),
          const SizedBox(width: AppSpacing.xs),
          Expanded(
            child: ReorderableListView.builder(
              scrollDirection: Axis.horizontal,
              buildDefaultDragHandles: false,
              itemCount: visibleProjects.length,
              onReorder: (int oldIndex, int newIndex) {
                if (pq.isNotEmpty) return; // 搜索子集不拖排
                unawaited(_onReorderProjects(oldIndex, newIndex));
              },
              itemBuilder: (BuildContext context, int index) {
                final ProjectItem p = visibleProjects[index];
                return Padding(
                  key: Key('project-pill-${p.projectId}'),
                  padding: const EdgeInsets.only(right: AppSpacing.xs),
                  child: ReorderableDragStartListener(
                    index: index,
                    child: Tooltip(
                      message: tr('拖动排序'),
                      child: _ProjectPill(
                        index: index + 1,
                        label: '${p.name} · ${p.memberAgentIds.length}',
                        selected: active?.projectId == p.projectId,
                        onSecondaryTapDown: (TapDownDetails d) =>
                            _showProjectMenu(p, d.globalPosition),
                        onLongPress: () => _showProjectMenu(
                            p, MediaQuery.of(context).size.center(Offset.zero)),
                        onTap: () {
                          String? autoOpened;
                          setState(() {
                            _selectedProjectId = p.projectId;
                            final String? picked = _ensureDefaultSelection();
                            autoOpened = picked;
                            if (picked != null && _unreadOf(picked) > 0) {
                              _pendingAutoMarkReadAgentId = null;
                            }
                          });
                          final String? toMark = autoOpened;
                          if (toMark != null) _markReadIfUnread(toMark);
                        },
                      ),
                    ),
                  ),
                );
              },
            ),
          ),
          const SizedBox(width: AppSpacing.sm),
          PopupMenuButton<String>(
            tooltip: tr('添加成员 / 创建群聊'),
            onSelected: _onAddMenu,
            itemBuilder: (_) => <PopupMenuEntry<String>>[
              PopupMenuItem<String>(
                  value: 'member', child: Text(tr('添加成员'))),
              PopupMenuItem<String>(
                  value: 'group', child: Text(tr('创建群聊'))),
            ],
            child: Container(
              width: 38,
              height: 38,
              decoration: BoxDecoration(
                color: AppColors.accent,
                borderRadius: BorderRadius.circular(AppRadius.small),
              ),
              child: const Icon(Icons.add, color: Colors.white, size: 20),
            ),
          ),
          if (active != null) ...<Widget>[
            const SizedBox(width: AppSpacing.xs),
            OutlinedButton.icon(
              key: const Key('project-rename-bar-button'),
              onPressed: () => _renameProject(active),
              style: OutlinedButton.styleFrom(
                visualDensity: VisualDensity.compact,
                padding: const EdgeInsets.symmetric(horizontal: 10),
              ),
              icon: const Icon(Icons.edit_outlined, size: 15),
              label: Text(tr('更名'), style: theme.textTheme.labelSmall),
            ),
            const SizedBox(width: AppSpacing.xs),
            OutlinedButton.icon(
              key: const Key('project-manage-members-button'),
              onPressed: () => _openProjectEditor(existing: active),
              style: OutlinedButton.styleFrom(
                visualDensity: VisualDensity.compact,
                padding: const EdgeInsets.symmetric(horizontal: 10),
              ),
              icon: const Icon(Icons.group_outlined, size: 15),
              label: Text(tr('管理成员'), style: theme.textTheme.labelSmall),
            ),
            const SizedBox(width: AppSpacing.xs),
            OutlinedButton.icon(
              key: const Key('project-delete-bar-button'),
              onPressed: () => _deleteProject(active),
              style: OutlinedButton.styleFrom(
                visualDensity: VisualDensity.compact,
                padding: const EdgeInsets.symmetric(horizontal: 10),
              ),
              icon: const Icon(Icons.delete_outline, size: 15),
              label: Text(tr('删除'), style: theme.textTheme.labelSmall),
            ),
          ],
          const SizedBox(width: AppSpacing.xs),
          Magnet(
            child: InkWell(
              key: const Key('project-create-button'),
              borderRadius: BorderRadius.circular(AppRadius.small),
              onTap: () => _openProjectEditor(),
              child: LiquidMetalSurface(
                borderRadius: AppRadius.small,
                child: Padding(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: <Widget>[
                      const Icon(Icons.add, size: 15, color: Colors.white),
                      const SizedBox(width: 4),
                      ShinyText(tr('新建项目'),
                          style: theme.textTheme.labelSmall?.copyWith(
                              color: Colors.white,
                              fontWeight: FontWeight.w600)),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  // 搜索框定版 (主人 2026-12-29): 项目行下面、主 agent 上面, 左栏内。
  Widget _buildSearchRow(BuildContext context) {
    return Row(
      children: <Widget>[
        Expanded(
          child: BorderBeam(
            child: TextField(
              key: const Key('agent-search-field'),
              controller: _searchController,
              decoration: InputDecoration(
                isDense: true,
                hintText: tr('搜索成员 / 群聊 / 项目'),
                prefixIcon: const Icon(Icons.search, size: 18),
                suffixIcon: _query.isEmpty
                    ? null
                    : IconButton(
                        key: const Key('agent-search-clear'),
                        tooltip: tr('清除搜索'),
                        iconSize: 16,
                        padding: EdgeInsets.zero,
                        constraints: const BoxConstraints(
                            minWidth: 28, minHeight: 28),
                        onPressed: () => setState(() {
                          _query = '';
                          _searchController.clear();
                        }),
                        icon: const Icon(Icons.clear),
                      ),
              ),
              onChanged: (String v) => setState(() => _query = v),
            ),
          ),
        ),
        const SizedBox(width: AppSpacing.sm),
        ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 108),
          child: FilterChip(
            key: const Key('only-unread-chip'),
            visualDensity: VisualDensity.compact,
            materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
            labelPadding: const EdgeInsets.symmetric(horizontal: 2),
            label: Text(
              _unreadTotal > 0
                  ? trf('只看未读 {0}', <Object?>[_unreadTotal])
                  : tr('只看未读'),
              maxLines: 1,
              softWrap: false,
              overflow: TextOverflow.ellipsis,
            ),
            selected: _onlyUnread,
            onSelected: (bool v) => setState(() => _onlyUnread = v),
          ),
        ),
      ],
    );
  }

  Widget _buildContacts(
    BuildContext context,
    Agent? slot, {
    required bool boardOpen,
    required VoidCallback onToggleBoard,
  }) {
    final ThemeData theme = Theme.of(context);
    final bool compact = GlassScope.of(context).compact;
    final List<Agent> list = _listAgents;
    final List<GroupChat> chats = _listGroupChats;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        Padding(
          padding: const EdgeInsets.fromLTRB(
              AppSpacing.md, AppSpacing.md, AppSpacing.md, AppSpacing.xs),
          child: _buildSearchRow(context),
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(
              AppSpacing.md, AppSpacing.xs, AppSpacing.md, AppSpacing.xs),
          child: _MainSlot(
            agent: slot,
            hasMembers: _members.isNotEmpty,
            slotId: _mainSlotId,
            vendor: slot == null ? null : _vendorFor(slot.agentId),
            role: slot == null ? '' : _roleFor(slot),
            state: slot == null ? null : _stateOf(slot),
            selected: slot != null &&
                _openChatId == null &&
                _openAgentId == slot.agentId,
            onTap: slot == null
                ? () => _openRegister(initialName: _mainSlotId)
                : () => _openAgent(slot.agentId),
            onEdit: slot == null ? null : () => _openEditMember(slot),
            onCancelConnection:
                slot != null && canCancelAgentConnection(slot)
                    ? () => _cancelConnectionMember(slot)
                    : null,
            // #bs6lfl: 主聊卡片右键与下方 agent 卡片一致, 同走成员菜单。
            onSecondaryTapDown: slot == null
                ? null
                : (TapDownDetails d) => _showMemberMenu(slot, d.globalPosition),
          ),
        ),
        // 计数行合并 (muse 2026-12-26): 计数 + 排序小下拉 +
        // 看板开关同一行, 排序不再独占一行。
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md),
          child: Row(
            children: <Widget>[
              Expanded(
                child: Tooltip(
                  message: _summaryText,
                  child: Text(
                    _summaryText,
                    key: const Key('agent-count-summary'),
                    maxLines: 1,
                    softWrap: false,
                    overflow: TextOverflow.ellipsis,
                    style: theme.textTheme.labelMedium,
                  ),
                ),
              ),
              IconButton(
                key: const Key('agents-manual-refresh'),
                tooltip: tr('手动刷新'),
                iconSize: 18,
                visualDensity: VisualDensity.compact,
                padding: EdgeInsets.zero,
                constraints: const BoxConstraints(minWidth: 28, minHeight: 28),
                onPressed: () async {
                  ref.read(apiClientProvider).invalidateGetCache();
                  await _refresh();
                  _snack(tr('已刷新'));
                },
                icon: const Icon(Icons.refresh),
              ),
              PopupMenuButton<String>(
                key: const Key('agents-status-filter'),
                tooltip: tr('状态筛选'),
                padding: EdgeInsets.zero,
                icon: Icon(
                  _statusFilter == null
                      ? Icons.filter_list
                      : Icons.filter_list_alt,
                  size: 18,
                  color: _statusFilter == null ? null : AppColors.accent,
                ),
                onSelected: (String v) {
                  setState(() {
                    if (v == 'all') {
                      _statusFilter = null;
                    } else if (v == 'archived') {
                      _showArchived = !_showArchived;
                    } else if (v == 'clear') {
                      _statusFilter = null;
                      _onlyUnread = false;
                      _query = '';
                      _searchController.clear();
                    } else {
                      _statusFilter = AgentState.values
                          .firstWhere((AgentState s) => s.name == v);
                    }
                  });
                },
                itemBuilder: (_) => <PopupMenuEntry<String>>[
                  CheckedPopupMenuItem<String>(
                      value: 'all',
                      checked: _statusFilter == null,
                      child: Text(tr('全部状态'))),
                  for (final AgentState s in AgentState.values)
                    CheckedPopupMenuItem<String>(
                        value: s.name,
                        checked: _statusFilter == s,
                        child: Text(agentStateLabel(s))),
                  const PopupMenuDivider(),
                  CheckedPopupMenuItem<String>(
                      value: 'archived',
                      checked: _showArchived,
                      child: Text(
                          trf('显示归档 ({0})', <Object?>[_archivedIds.length]))),
                  PopupMenuItem<String>(
                      value: 'clear', child: Text(tr('清除筛选'))),
                ],
              ),
              IconButton(
                key: const Key('agents-batch-toggle'),
                tooltip: _batchMode ? tr('退出批量选择') : tr('批量选择'),
                iconSize: 18,
                visualDensity: VisualDensity.compact,
                padding: EdgeInsets.zero,
                constraints: const BoxConstraints(minWidth: 28, minHeight: 28),
                color: _batchMode ? AppColors.accent : null,
                onPressed: () => setState(() {
                  _batchMode = !_batchMode;
                  if (!_batchMode) _batchSelected.clear();
                }),
                icon: const Icon(Icons.checklist),
              ),
              AgentSortSelector(
                mode: _sortMode,
                onChanged: _setSortMode,
              ),
              IconButton(
                key: const Key('toggle-global-board-button'),
                tooltip: boardOpen ? tr('收起全局看板') : tr('展开全局看板'),
                iconSize: 18,
                visualDensity: VisualDensity.compact,
                padding: EdgeInsets.zero,
                constraints: const BoxConstraints(minWidth: 28, minHeight: 28),
                color: boardOpen ? AppColors.accent : null,
                onPressed: onToggleBoard,
                icon: Icon(
                    boardOpen ? Icons.dashboard : Icons.dashboard_outlined),
              ),
            ],
          ),
        ),
        // 主人 2026-12-29: 心跳表与成员状态栏重复, 合并删除;
        // 状态灯 + 成员行心跳时间即全部信息, 数据保留给状态判定。
        if (_fallbackPolling)
          Padding(
            padding: const EdgeInsets.fromLTRB(
                AppSpacing.md, AppSpacing.xs, AppSpacing.md, 0),
            child: Text(tr('离线-轮询中'), style: theme.textTheme.labelMedium),
          ),
        if (_error != null)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md),
            child: Row(
              children: <Widget>[
                Expanded(
                  child: Tooltip(
                    message: _error!,
                    child: Text(
                      _error!,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.labelMedium
                          ?.copyWith(color: theme.colorScheme.error),
                    ),
                  ),
                ),
                Magnet(
                  child: InkWell(
                    borderRadius: BorderRadius.circular(AppRadius.small),
                    onTap: () => _refresh(showSpinner: true),
                    child: LiquidMetalSurface(
                      borderRadius: AppRadius.small,
                      child: Padding(
                        padding: const EdgeInsets.symmetric(
                            horizontal: 14, vertical: 6),
                        child: ShinyText(tr('重试'),
                            style: theme.textTheme.labelMedium?.copyWith(
                                color: Colors.white,
                                fontWeight: FontWeight.w600)),
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
        if (_batchMode)
          Padding(
            padding: const EdgeInsets.fromLTRB(
                AppSpacing.md, 0, AppSpacing.md, AppSpacing.xs),
            child: Wrap(
              spacing: AppSpacing.xs,
              runSpacing: AppSpacing.xs,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: <Widget>[
                Text(trf('已选 {0}', <Object?>[_batchSelected.length]),
                    style: theme.textTheme.labelMedium),
                TextButton(
                  onPressed: () => setState(() =>
                      _batchSelected.addAll(list.map((Agent a) => a.agentId))),
                  child: Text(tr('全选当前')),
                ),
                TextButton(
                  onPressed: () => setState(() => _batchSelected.clear()),
                  child: Text(tr('清空')),
                ),
                for (final (String, String) act in <(String, String)>[
                  ('read', tr('标已读')),
                  ('pin', tr('置顶')),
                  ('nudge', tr('催办')),
                  ('code', tr('重发连接码')),
                  ('archive', tr('归档')),
                  ('delete', tr('删除')),
                ])
                  OutlinedButton(
                    key: Key('agents-batch-${act.$1}'),
                    onPressed: _batchSelected.isEmpty
                        ? null
                        : () => _batchAction(act.$1),
                    style: OutlinedButton.styleFrom(
                        visualDensity: VisualDensity.compact),
                    child: Text(act.$2),
                  ),
              ],
            ),
          ),
        Expanded(
          child: _loading && _agents.isEmpty
              ? const Center(child: CircularProgressIndicator())
              : ListView(
                  padding:
                      const EdgeInsets.symmetric(horizontal: AppSpacing.sm),
                  children: <Widget>[
                    // 群聊分区在"成员"上方 (§5), 置顶在前 (Hub 已排序)。
                    if (chats.isNotEmpty) ...<Widget>[
                      _SectionLabel(tr('群聊')),
                      for (final GroupChat g in chats)
                        GroupChatRow(
                          chat: g,
                          selected: g.chatId == _openChatId,
                          compact: compact,
                          onTap: () => _openGroup(g.chatId),
                          onMenu: (Offset p) => _showGroupMenu(g, p),
                        ),
                      _SectionLabel(tr('成员')),
                    ],
                    if (_members.isEmpty && chats.isEmpty && _query.isEmpty)
                      // 空状态: 一个真实 agent 都没连接时说清楚, 不拿
                      // Hub 预置种子冒充成员。
                      Padding(
                        padding: const EdgeInsets.all(AppSpacing.lg),
                        child: Column(
                          children: <Widget>[
                            Text(
                              tr('还没有连接 agent'),
                              textAlign: TextAlign.center,
                              style: theme.textTheme.titleMedium,
                            ),
                            const SizedBox(height: AppSpacing.sm),
                            Text(
                              tr('连接你的第一个 agent 后, 它会出现在这里, ') +
                              tr('你就可以给它派任务了。'),
                              textAlign: TextAlign.center,
                              style: theme.textTheme.labelMedium,
                            ),
                            const SizedBox(height: AppSpacing.md),
                            FilledButton.icon(
                              onPressed: _openRegister,
                              icon: const Icon(Icons.add, size: 18),
                              label: Text(tr('添加成员')),
                            ),
                          ],
                        ),
                      )
                    else if (list.isEmpty)
                      Padding(
                        padding: const EdgeInsets.all(AppSpacing.lg),
                        child: Column(
                          children: <Widget>[
                            Text(
                              _query.isEmpty && _statusFilter == null
                                  ? tr('暂无其他成员')
                                  : tr('没有匹配的成员'),
                          textAlign: TextAlign.center,
                          style: theme.textTheme.labelMedium,
                        ),
                            if (_query.isNotEmpty ||
                                _statusFilter != null ||
                                _onlyUnread)
                              TextButton(
                                key: const Key('agents-clear-filters'),
                                onPressed: () => setState(() {
                                  _query = '';
                                  _searchController.clear();
                                  _statusFilter = null;
                                  _onlyUnread = false;
                                }),
                                child: Text(tr('清除筛选')),
                              ),
                          ],
                        ),
                      ),
                    // 拖动排序 (#yta086): 只有手动模式可拖; 搜索过滤
                    // 时是子集不给拖 (落位语义不清), 状态/连接时间
                    // 模式禁拖; 整卡拖, 无六个点手柄 (#j7xnag)。
                    if (!_batchMode &&
                        _pinnedIds.isEmpty &&
                        _statusFilter == null &&
                        canReorderAgents(
                        mode: _sortMode,
                        query: _query,
                        onlyUnread: _onlyUnread,
                        count: list.length))
                      ReorderableListView.builder(
                        shrinkWrap: true,
                        physics: const NeverScrollableScrollPhysics(),
                        buildDefaultDragHandles: false,
                        proxyDecorator: (Widget child, int index,
                                Animation<double> animation) =>
                            memberReorderProxyDecorator(
                          child,
                          index,
                          animation,
                          reduceMotion: GlassScope.of(context).reduceMotion,
                        ),
                        itemCount: list.length,
                        onReorder: (int oldIndex, int newIndex) => unawaited(
                                _onReorderMembers(list, oldIndex, newIndex)),
                        itemBuilder: (BuildContext context, int index) {
                          final Agent a = list[index];
                          return StaggerIn(
                            key: ValueKey<String>('stagger-${a.agentId}'),
                            index: index,
                            // 整卡即拖 (主人 2026-12-27: 不只手柄/
                            // 长按); 普通点击仍走 _MemberRow 的
                            // onTap 选中, 拖动跟随+落位动画由
                            // ReorderableListView + proxyDecorator
                            // 给, 顺序存 Hub 持久化。非手动模式
                            // 不进此分支, 不触发排序。
                            child: ReorderableDragStartListener(
                              index: index,
                              child: _MemberRow(
                            key: ValueKey<String>(a.agentId),
                            agent: a,
                            vendor: _vendorFor(a.agentId),
                            role: _roleFor(a),
                            state: _stateOf(a),
                            statusLine: _statusLine(a),
                            load: _loadOf(a),
                            unread: _unreadOf(a.agentId),
                            highPriority: _highPriorityOf(a.agentId),
                            selected: a.agentId == _openAgentId,
                            compact: compact,
                            onTap: () => _openAgent(a.agentId),
                            onEdit: () => _openEditMember(a),
                            onCancelConnection: canCancelAgentConnection(a)
                                ? () => _cancelConnectionMember(a)
                                : null,
                            draggable: true,
                                pinned: _pinnedIds.contains(a.agentId),
                                archived: _archivedIds.contains(a.agentId),
                                batchMode: _batchMode,
                                batchChecked:
                                    _batchSelected.contains(a.agentId),
                                onBatchToggle: () => setState(() {
                                  if (!_batchSelected.remove(a.agentId)) {
                                    _batchSelected.add(a.agentId);
                                  }
                                }),
                                onConnect: _isConnected(a)
                                    ? null
                                    : () => _reconnectNonActive(a),
                            onSecondaryTapDown: (TapDownDetails d) =>
                                _showMemberMenu(a, d.globalPosition),
                              ),
                            ),
                          );
                        },
                      )
                    else
                      for (final Agent a in list)
                        _MemberRow(
                          agent: a,
                          vendor: _vendorFor(a.agentId),
                          role: _roleFor(a),
                          state: _stateOf(a),
                          statusLine: _statusLine(a),
                          load: _loadOf(a),
                          unread: _unreadOf(a.agentId),
                          highPriority: _highPriorityOf(a.agentId),
                          selected: a.agentId == _openAgentId,
                          compact: compact,
                          onTap: () => _openAgent(a.agentId),
                          onEdit: () => _openEditMember(a),
                          onCancelConnection: canCancelAgentConnection(a)
                              ? () => _cancelConnectionMember(a)
                              : null,
                          pinned: _pinnedIds.contains(a.agentId),
                          archived: _archivedIds.contains(a.agentId),
                          batchMode: _batchMode,
                          batchChecked: _batchSelected.contains(a.agentId),
                          onBatchToggle: () => setState(() {
                            if (!_batchSelected.remove(a.agentId)) {
                              _batchSelected.add(a.agentId);
                            }
                          }),
                          onConnect: _isConnected(a)
                              ? null
                              : () => _reconnectNonActive(a),
                          onSecondaryTapDown: (TapDownDetails d) =>
                              _showMemberMenu(a, d.globalPosition),
                        ),
                    // 可连接的 agent 入口 (主人 2026-12-22): 默认
                    // 收起只留一个入口, 点开才按厂商列出, 点行走
                    // 各自接入指引; 已连接的照常是上面的成员行。
                    // 搜索有命中时自动展开, 不藏搜索结果。
                    ..._connectableSection(compact),
                    // 空状态里已有添加成员按钮, 底部入口只在有成员时显示。
                    if (_members.isNotEmpty || chats.isNotEmpty)
                      PressScale(
                        onTap: _openRegister,
                        child: Padding(
                          padding: EdgeInsets.all(AppSpacing.md),
                          child: Row(
                            children: <Widget>[
                              Icon(Icons.add,
                                  size: 18, color: AppColors.accent),
                              SizedBox(width: AppSpacing.sm),
                              Text(tr('添加成员'),
                                  style: TextStyle(color: AppColors.accent)),
                            ],
                          ),
                        ),
                      ),
                  ],
                ),
        ),
      ],
    );
  }
}

class _SectionLabel extends StatelessWidget {
  const _SectionLabel(this.text);

  final String text;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(
          AppSpacing.groupInner, AppSpacing.sm, AppSpacing.groupInner, AppSpacing.xs),
      child: Text(text, style: Theme.of(context).textTheme.labelMedium),
    );
  }
}

class _StateBadge extends StatelessWidget {
  const _StateBadge({required this.state});

  final AgentState state;

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        BreathingDot(color: agentStateColor(state)),
        const SizedBox(width: AppSpacing.xs),
        Text(agentStateLabel(state),
            style: Theme.of(context).textTheme.labelMedium),
      ],
    );
  }
}

/// 主聊槽位 (§4.2, 2026-12-13 紧凑化): 列表顶部一行, 小圆头像 + 名字/角色/状态,
/// 不再占大圆面积, 左侧主要高度留给成员列表 (参考 OpenBot 左侧紧凑列表)。
/// muse 2026-12-26: 压到与成员行同高紧凑 (头像 48->40, 标题降
/// bodyMedium), 保留置顶标记 + 状态徽标 (空闲等)。
class _MainSlot extends StatelessWidget {
  const _MainSlot({
    required this.agent,
    required this.hasMembers,
    required this.slotId,
    required this.vendor,
    required this.role,
    required this.state,
    this.selected = false,
    required this.onTap,
    this.onEdit,
    this.onCancelConnection,
    this.onSecondaryTapDown,
  });

  final Agent? agent;
  final VoidCallback? onEdit;

  /// 连接中/待批准 (Pending) 时主聊卡的取消连接入口 (#j7xnag);
  /// Active 不显示, 已连接断开不在本卡范围。
  final VoidCallback? onCancelConnection;
  final GestureTapDownCallback? onSecondaryTapDown;

  /// 是否已有真实成员: 没有时只说"未连接", 不突出假槽位名字。
  final bool hasMembers;
  final String slotId;
  final String? vendor;
  final String role;
  final AgentState? state;
  final bool selected;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final String name = agent == null
        ? (hasMembers ? slotId : tr('未连接'))
        : (agent!.name.isEmpty ? agent!.agentId : agent!.name);
    final String sub = agent == null
        ? (hasMembers ? tr('主聊成员未连接') : tr('还没有连接 agent'))
        : <String>[
            if (agent!.productLabel.isNotEmpty) agent!.productLabel,
            if (role.isNotEmpty) role,
          ].join(' · ');
    return Tooltip(
      message: agent == null
          ? (hasMembers
              ? trf('主聊成员 {0} 还没有连接, 右键成员可换主聊', <Object?>[slotId])
              : tr('还没有连接 agent, 点下方添加成员连接第一个'))
          : trf('打开与 {0} 的会话', <Object?>[name]),
      child: PressScale(
        onTap: onTap,
        onSecondaryTapDown: onSecondaryTapDown,
        // 扁平去嵌套 (muse FAIL 整改 + AMD DeepSeek 建议):
        // 取消内层卡 (MovingBorder/紫底/描边), 与左栏同一平面,
        // 选中只留一层淡色调, 不再卡套卡。
        child: Container(
          key: const Key('main-slot-card'),
          padding: const EdgeInsets.symmetric(
              horizontal: AppSpacing.sm, vertical: AppSpacing.xs),
          decoration: BoxDecoration(
            color: Colors.transparent,
            border: Border(
              left: BorderSide(
                color: selected ? AppColors.accent : Colors.transparent,
                width: 3,
              ),
            ),
          ),
          child: Row(
            children: <Widget>[
              VendorAvatar(vendor: vendor, name: name, size: 38),
              const SizedBox(width: AppSpacing.sm),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Row(
                      children: <Widget>[
                        Expanded(
                          child: TextEffect(name,
                                style: theme.textTheme.bodyMedium
                                    ?.copyWith(fontWeight: FontWeight.w700)),
                        ),
                        Tooltip(
                          message: tr('主聊置顶'),
                          child: const Icon(Icons.push_pin,
                              key: Key('main-slot-pin'),
                              size: 14,
                              color: AppColors.accent),
                        ),
                        const SizedBox(width: AppSpacing.xs),
                        if (state != null) _StateBadge(state: state!),
                        if (onEdit != null)
                          IconButton(
                            tooltip: tr('编辑成员'),
                            icon: const Icon(Icons.edit_outlined, size: 16),
                            visualDensity: VisualDensity.compact,
                            padding: EdgeInsets.zero,
                            constraints: const BoxConstraints(
                                minWidth: 24, minHeight: 24),
                            onPressed: onEdit,
                          ),
                        if (onCancelConnection != null && agent != null)
                          MemberCancelConnectionButton(
                            agentId: agent!.agentId,
                            onPressed: onCancelConnection!,
                          ),
                      ],
                    ),
                    if (sub.isNotEmpty)
                      Text(sub,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: theme.textTheme.labelMedium),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _MemberRow extends StatelessWidget {
  const _MemberRow({
    super.key,
    required this.agent,
    required this.vendor,
    required this.role,
    required this.state,
    required this.statusLine,
    required this.load,
    this.unread = 0,
    this.highPriority = 0,
    required this.selected,
    required this.compact,
    required this.onTap,
    required this.onSecondaryTapDown,
    this.onEdit,
    this.onCancelConnection,
    this.draggable = false,
    this.pinned = false,
    this.archived = false,
    this.batchMode = false,
    this.batchChecked = false,
    this.onBatchToggle,
    this.onConnect,
  });

  final Agent agent;
  final VoidCallback? onEdit;

  /// 连接中/待批准 (Pending) 时行尾显示取消连接入口 (#j7xnag);
  /// Active/Unconnected/Suspended 为 null 不显示。整卡仍可拖排序。
  final VoidCallback? onCancelConnection;

  /// 整卡可拖排序时 hover 显示 grab 光标; 批量/非手动模式为
  /// false, 不显示 grab (B-GRAB-CURSOR)。
  final bool draggable;
  final String? vendor;
  final String role;
  final AgentState state;
  final String statusLine;
  final int load;
  final int unread;
  final int highPriority;
  final bool selected;
  final bool compact;
  final VoidCallback onTap;
  final GestureTapDownCallback onSecondaryTapDown;
  final bool pinned;
  final bool archived;
  final bool batchMode;
  final bool batchChecked;
  final VoidCallback? onBatchToggle;

  /// 未连接/非 active 时行内「去连接」入口。
  final VoidCallback? onConnect;

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final String name = agent.name.isEmpty ? agent.agentId : agent.name;
    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.xs),
      child: MemberDragCursor(
        draggable: draggable && !batchMode,
        child: PressScale(
        onTap: batchMode ? onBatchToggle : onTap,
        onSecondaryTapDown: onSecondaryTapDown,
        child: Container(
          padding: EdgeInsets.symmetric(
              horizontal: AppSpacing.md,
              vertical: compact ? AppSpacing.xs : AppSpacing.sm),
          decoration: BoxDecoration(
            color: selected
                ? AppColors.accent.withValues(alpha: 0.10)
                : unread > 0
                    ? AppColors.accentMuted.withValues(alpha: 0.16)
                    : Colors.transparent,
            // 扁平去嵌套: 选中只留淡色调, 不描边成卡。
            borderRadius: BorderRadius.circular(AppRadius.md),
          ),
          child: Row(
            children: <Widget>[
              if (batchMode)
                Checkbox(
                  key: Key('member-batch-check-${agent.agentId}'),
                  value: batchChecked,
                  visualDensity: VisualDensity.compact,
                  onChanged: (_) => onBatchToggle?.call(),
                ),
              VendorAvatar(vendor: vendor, name: name, size: compact ? 30 : 34),
              const SizedBox(width: AppSpacing.sm),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Row(
                      children: <Widget>[
                        Expanded(
                          child: Tooltip(
                            message: name,
                            child: Text(
                              name,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: theme.textTheme.bodyMedium?.copyWith(
                                  fontWeight: unread > 0 || selected
                                      ? FontWeight.w700
                                      : FontWeight.w600),
                            ),
                          ),
                        ),
                        if (pinned)
                          const Tooltip(
                            message: 'pinned',
                            child: Icon(Icons.push_pin,
                                size: 13, color: AppColors.accent),
                          ),
                        if (archived)
                          Text(tr('已归档'), style: theme.textTheme.labelSmall),
                        if (onConnect != null)
                          TextButton(
                            key: Key('member-connect-${agent.agentId}'),
                            onPressed: onConnect,
                            style: TextButton.styleFrom(
                              visualDensity: VisualDensity.compact,
                              padding:
                                  const EdgeInsets.symmetric(horizontal: 6),
                              minimumSize: const Size(0, 24),
                            ),
                            child: Text(tr('去连接')),
                          ),
                        if (unread > 0) ...<Widget>[
                          const SizedBox(width: AppSpacing.xs),
                          Tooltip(
                            message: highPriority > 0
                                ? trf('{0} 条未读, 其中 {1} 条待确认',
                                    <Object?>[unread, highPriority])
                                : trf('{0} 条未读', <Object?>[unread]),
                            child: Container(
                              padding: const EdgeInsets.symmetric(
                                  horizontal: 6, vertical: 1),
                              decoration: BoxDecoration(
                                color: highPriority > 0
                                    ? AppColors.statusRed
                                    : AppColors.accent,
                                borderRadius: BorderRadius.circular(999),
                              ),
                              child: Text(
                                highPriority > 0 ? '!$unread' : '$unread',
                                style: const TextStyle(
                                    color: Colors.white,
                                    fontSize: 11,
                                    fontWeight: FontWeight.w700),
                              ),
                            ),
                          ),
                        ],
                        const SizedBox(width: AppSpacing.xs),
                        _StateBadge(state: state),
                        if (onEdit != null)
                          IconButton(
                            tooltip: tr('编辑成员'),
                            icon: const Icon(Icons.edit_outlined, size: 14),
                            visualDensity: VisualDensity.compact,
                            padding: EdgeInsets.zero,
                            constraints: const BoxConstraints(
                                minWidth: 24, minHeight: 24),
                            onPressed: onEdit,
                          ),
                        if (onCancelConnection != null && !batchMode)
                          MemberCancelConnectionButton(
                            agentId: agent.agentId,
                            onPressed: onCancelConnection!,
                          ),
                      ],
                    ),
                    Tooltip(
                      message: <String>[
                        if (agent.productLabel.isNotEmpty) agent.productLabel,
                        if (role.isNotEmpty) role,
                        if (statusLine.isNotEmpty) statusLine,
                      ].join(' · '),
                      child: Text(
                          <String>[
                            if (agent.productLabel.isNotEmpty)
                              agent.productLabel,
                            if (role.isNotEmpty) role,
                            if (statusLine.isNotEmpty) statusLine,
                          ].join(' · '),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: theme.textTheme.labelMedium),
                    ),
                    const SizedBox(height: AppSpacing.xs),
                    Tooltip(
                      message: trf(
                          '当前负载 {0} / {1}', <Object?>[load, kAgentLoadLimit]),
                      child: ClipRRect(
                        borderRadius: BorderRadius.circular(2),
                        child: LinearProgressIndicator(
                          value: (load / kAgentLoadLimit).clamp(0.0, 1.0),
                          minHeight: 3,
                          backgroundColor: AppColors.glassFill(context),
                          color: AppColors.accent,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
        ),
      ),
    );
  }
}

/// 会话 (§4.4): 会话 = 该 agent 最新一条 working/submitted 任务 + 其消息。
