part of 'agents_page.dart';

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
