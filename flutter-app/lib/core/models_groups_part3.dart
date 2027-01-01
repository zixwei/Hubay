part of 'models.dart';

class FleetPresenceEntry {
  const FleetPresenceEntry({
    required this.agentId,
    this.name = '',
    this.state = '',
    this.at,
    this.source,
  });

  final String agentId;
  final String name;
  final String state;
  final DateTime? at;
  final String? source;

  factory FleetPresenceEntry.fromJson(Map<String, dynamic> json) {
    return FleetPresenceEntry(
      agentId: readString(json, 'agent_id') ?? '',
      name: readString(json, 'name') ?? '',
      state: readString(json, 'state') ?? '',
      at: _parseDateTime(json['at']),
      source: readString(json, 'source'),
    );
  }
}

/// 未回清单一行 (GET /fleet/named-acks)。只读呈现, 前端无 ack
/// 入口 (ack 只认 agent key 本人, B8)。
class FleetNamedAck {
  const FleetNamedAck({
    this.namedFor = '',
    this.sender = '',
    this.channel = '',
    this.messageRef = '',
    this.state = '',
    this.createdAt,
    this.remindedAt,
    this.escalatedAt,
  });

  final String namedFor;
  final String sender;
  final String channel;
  final String messageRef;
  final String state;
  final DateTime? createdAt;
  final DateTime? remindedAt;
  final DateTime? escalatedAt;

  factory FleetNamedAck.fromJson(Map<String, dynamic> json) {
    return FleetNamedAck(
      namedFor: readString(json, 'named_for') ?? '',
      sender: readString(json, 'sender') ?? '',
      channel: readString(json, 'channel') ?? '',
      messageRef: readString(json, 'message_ref') ?? '',
      state: readString(json, 'state') ?? '',
      createdAt: _parseDateTime(json['created_at']),
      remindedAt: _parseDateTime(json['reminded_at']),
      escalatedAt: _parseDateTime(json['escalated_at']),
    );
  }
}

/// GET /fleet/board 的只读视图。Hub 未升级 (404) 时用
/// FleetBoard.oldHub (新字段全 missing, 显未知不显 0)。
class FleetBoard {
  const FleetBoard({
    this.tasks = const <FleetTask>[],
    this.heartbeats = const <FleetHeartbeat>[],
    this.actionCards = const <FleetActionCard>[],
    this.inReview = const <String>[],
    this.pendingHandoff = const <String>[],
    this.claimable = const <String>[],
    this.questions = const <FleetQuestion>[],
    this.namedAcksOpen,
    this.namedAcksOldestSeconds,
    this.presenceCore = const <FleetPresenceEntry>[],
    this.presenceOthers = const <FleetPresenceEntry>[],
    this.fieldStates = const <String, FleetFieldState>{},
    this.serverTime,
  });

  static const FleetBoard empty = FleetBoard();

  /// 老 Hub 无 /fleet/board 路由 (404): 五视图骨架常在, 新字段
  /// 全标 missing (B7), 不冒充空板。
  static const FleetBoard oldHub = FleetBoard(
    fieldStates: <String, FleetFieldState>{
      'claimable': FleetFieldState.missing,
      'questions': FleetFieldState.missing,
      'named_acks': FleetFieldState.missing,
      'presence': FleetFieldState.missing,
    },
  );

  final List<FleetTask> tasks;
  final List<FleetHeartbeat> heartbeats;
  final List<FleetActionCard> actionCards;
  final List<String> inReview;
  final List<String> pendingHandoff;

  /// 可领卡 id, 后端优先级序原样 (前端不重排, B2)。
  final List<String> claimable;
  final List<FleetQuestion> questions;

  /// 未回计数/最老秒数: null = 未知 (缺失或坏形状), 不显 0。
  final int? namedAcksOpen;
  final int? namedAcksOldestSeconds;
  final List<FleetPresenceEntry> presenceCore;
  final List<FleetPresenceEntry> presenceOthers;

  /// 单字段形状状态, 键: claimable/questions/named_acks/presence。
  /// 无键 = ok。
  final Map<String, FleetFieldState> fieldStates;

  /// 服务端时间锚 (响应 server_time 字段或 Date 头, B6);
  /// null = 未校准, 页面降级设备时钟并明示。
  final DateTime? serverTime;

  FleetFieldState fieldState(String key) =>
      fieldStates[key] ?? FleetFieldState.ok;

  List<FleetTask> get inReviewTasks =>
      tasks.where((FleetTask t) => t.status == 'in_review').toList();

  List<FleetTask> get pendingHandoffTasks =>
      tasks.where((FleetTask t) => t.status == 'pending_handoff').toList();

  /// 其余任务卡 (待领/挂起/完成/作废等), 任务页也要看得见状态。
  List<FleetTask> get otherTasks => tasks
      .where((FleetTask t) =>
          t.status != 'in_review' &&
          t.status != 'pending_handoff' &&
          t.leaseExpires == null)
      .toList();

  /// 持有租约的任务 (claimed / in_progress / blocked), 按到期时间排序。
  List<FleetTask> get leasedTasks {
    final List<FleetTask> out =
        tasks.where((FleetTask t) => t.leaseExpires != null).toList();
    out.sort((FleetTask a, FleetTask b) =>
        a.leaseExpires!.compareTo(b.leaseExpires!));
    return out;
  }

  FleetHeartbeat? heartbeatFor(String role) {
    final String key = role.trim().toLowerCase();
    for (final FleetHeartbeat h in heartbeats) {
      if (h.role == key) return h;
    }
    return null;
  }

  FleetActionCard? cardForApproval(String approvalId) {
    for (final FleetActionCard c in actionCards) {
      if (c.approvalId == approvalId) return c;
    }
    return null;
  }

  FleetBoard copyWith({
    List<String>? claimable,
    List<FleetQuestion>? questions,
    int? namedAcksOpen,
    int? namedAcksOldestSeconds,
    List<FleetPresenceEntry>? presenceCore,
    List<FleetPresenceEntry>? presenceOthers,
    Map<String, FleetFieldState>? fieldStates,
    DateTime? serverTime,
  }) {
    return FleetBoard(
      tasks: tasks,
      heartbeats: heartbeats,
      actionCards: actionCards,
      inReview: inReview,
      pendingHandoff: pendingHandoff,
      claimable: claimable ?? this.claimable,
      questions: questions ?? this.questions,
      namedAcksOpen: namedAcksOpen ?? this.namedAcksOpen,
      namedAcksOldestSeconds:
          namedAcksOldestSeconds ?? this.namedAcksOldestSeconds,
      presenceCore: presenceCore ?? this.presenceCore,
      presenceOthers: presenceOthers ?? this.presenceOthers,
      fieldStates: fieldStates ?? this.fieldStates,
      serverTime: serverTime ?? this.serverTime,
    );
  }

  factory FleetBoard.fromJson(Map<String, dynamic> json) {
    // B-P1-R2 肢2: degraded 200 不得冒充 settled 空板。tasks 本身
    // 坏形状抛 ApiException 走整板 stale 路 (B7), 不宣称全部处理
    // 完。老 Hub 无 fleet 路由的 404 归 oldHub 在 getFleetBoard
    // 保留, 不经此处。新字段 (claimable/questions/named_acks/
    // presence) 缺失/坏形状按 B7 单字段标 missing/bad, 不整板抛。
    ApiException badFormat() => ApiException(
          statusCode: null,
          code: 'bad_format',
          message: tr('Hub 返回的数据格式错误, 请稍后重试'),
        );
    final Object? rawTasks = json['tasks'];
    if (rawTasks is! List) throw badFormat();
    final List<FleetTask> tasks = <FleetTask>[];
    for (final Object? row in rawTasks) {
      if (row is! Map) throw badFormat();
      final Object? taskId = row['task_id'];
      final Object? status = row['status'];
      if (taskId is! String || taskId.isEmpty) throw badFormat();
      // B7 v3: 单卡 status 坏形状归一未知状态小节不整板 stale;
      // task_id 是身份字段, 坏形状仍整板 stale 不编造卡。
      final Map<String, dynamic> card = asJsonMap(row);
      if (status is! String) card['status'] = '';
      tasks.add(FleetTask.fromJson(card));
    }
    final Set<String> taskIds = tasks.map((FleetTask t) => t.taskId).toSet();
    final Map<String, FleetFieldState> states =
        <String, FleetFieldState>{};

    // B7 v3: in_review/pending_handoff 缺失或坏形状由 tasks
    // status 派生兜底加 stale 点, 不标未知不整板 stale; 字段
    // 正常以字段为准, 与派生不一致以字段为准加 stale 点。
    List<String> idList(String key, String status) {
      final List<String> derived = <String>[
        for (final FleetTask t in tasks)
          if (t.status == status) t.taskId,
      ];
      final Object? raw = json[key];
      if (raw == null) {
        states[key] = FleetFieldState.bad;
        return derived;
      }
      if (raw is! List) {
        states[key] = FleetFieldState.bad;
        return derived;
      }
      final List<String> out = <String>[];
      bool dropped = false;
      for (final Object? e in raw) {
        if (e is String && taskIds.contains(e)) {
          out.add(e);
        } else {
          dropped = true;
        }
      }
      if (dropped || out.toSet().length != derived.toSet().length ||
          !out.toSet().containsAll(derived)) {
        states[key] = FleetFieldState.bad;
      }
      return out;
    }

    // claimable: 缺失 missing / 非数组或元素非字符串 bad (单字段)。
    List<String> claimable = const <String>[];
    if (!json.containsKey('claimable')) {
      states['claimable'] = FleetFieldState.missing;
    } else if (json['claimable'] is List) {
      // B-1 去重保首见序; B7 v3 元素非字符串/id 不在 tasks 集
      // 丢弃加 stale 点, 其余照常。
      final Set<String> seen = <String>{};
      bool dropped = false;
      claimable = <String>[];
      for (final Object? e in json['claimable'] as List) {
        if (e is String && taskIds.contains(e)) {
          if (seen.add(e)) claimable.add(e);
        } else {
          dropped = true;
        }
      }
      if (dropped) states['claimable'] = FleetFieldState.bad;
    } else {
      states['claimable'] = FleetFieldState.bad;
    }

    // questions: 缺失 missing / 非数组或元素非对象 bad。
    List<FleetQuestion> questions = const <FleetQuestion>[];
    if (!json.containsKey('questions')) {
      states['questions'] = FleetFieldState.missing;
    } else if (json['questions'] is List) {
      // B7 v3 元素非对象丢一留余加 stale 点。
      bool dropped = false;
      questions = <FleetQuestion>[];
      for (final Object? e in json['questions'] as List) {
        if (e is Map) {
          questions.add(FleetQuestion.fromJson(asJsonMap(e)));
        } else {
          dropped = true;
        }
      }
      if (dropped) states['questions'] = FleetFieldState.bad;
    } else {
      states['questions'] = FleetFieldState.bad;
    }

    // named_acks_open/oldest: 两字段同组。open 缺失 missing;
    // B-2 规范化层数值范围校验: 必须是非负整数 (有限, 无小数,
    // 不超 2^53-1 精确整数界), 负数/小数/超大/NaN/Infinity
    // 一律 bad, 不截断不渲染。oldest 可为 null (无未回)。
    bool nonNegInt(Object? v) =>
        v is num &&
        v.isFinite &&
        v >= 0 &&
        v <= 9007199254740991 &&
        v == v.truncate();
    int? namedOpen;
    int? namedOldest;
    if (!json.containsKey('named_acks_open')) {
      states['named_acks'] = FleetFieldState.missing;
    } else if (nonNegInt(json['named_acks_open']) &&
        (json['named_acks_oldest_open_seconds'] == null ||
            nonNegInt(json['named_acks_oldest_open_seconds']))) {
      namedOpen = (json['named_acks_open'] as num).toInt();
      final Object? oldest = json['named_acks_oldest_open_seconds'];
      namedOldest = oldest is num ? oldest.toInt() : null;
    } else {
      states['named_acks'] = FleetFieldState.bad;
    }

    // presence: 缺失 missing / 非对象或 core/others 非数组 bad。
    List<FleetPresenceEntry> presenceCore = const <FleetPresenceEntry>[];
    List<FleetPresenceEntry> presenceOthers = const <FleetPresenceEntry>[];
    if (!json.containsKey('presence')) {
      states['presence'] = FleetFieldState.missing;
    } else {
      final Object? rawPresence = json['presence'];
      if (rawPresence is Map &&
          rawPresence['core'] is List &&
          rawPresence['others'] is List) {
        bool dropped = false;
        List<FleetPresenceEntry> entries(Object? v) {
          final List<FleetPresenceEntry> out = <FleetPresenceEntry>[];
          for (final Object? e in v as List) {
            if (e is Map) {
              out.add(FleetPresenceEntry.fromJson(asJsonMap(e)));
            } else {
              dropped = true;
            }
          }
          return out;
        }
        presenceCore = entries(rawPresence['core']);
        presenceOthers = entries(rawPresence['others']);
        if (dropped) states['presence'] = FleetFieldState.bad;
      } else {
        states['presence'] = FleetFieldState.bad;
      }
    }

    // B7 v3: heartbeats/action_cards 缺失缺省空不 stale;
    // 非数组单区 stale (bad), 元素非对象丢弃加 stale 点。
    for (final String key in <String>['heartbeats', 'action_cards']) {
      final Object? raw = json[key];
      if (raw != null &&
          (raw is! List || raw.any((Object? e) => e is! Map))) {
        states[key] = FleetFieldState.bad;
      }
    }
    List<T> list<T>(String key, T Function(Map<String, dynamic>) f) =>
        asJsonList(json[key])
            .whereType<Map>()
            .map((Map e) => f(asJsonMap(e)))
            .toList();
    return FleetBoard(
      tasks: tasks,
      heartbeats: list<FleetHeartbeat>('heartbeats', FleetHeartbeat.fromJson),
      actionCards: list<FleetActionCard>('action_cards', FleetActionCard.fromJson),
      inReview: idList('in_review', 'in_review'),
      pendingHandoff: idList('pending_handoff', 'pending_handoff'),
      claimable: claimable,
      questions: questions,
      namedAcksOpen: namedOpen,
      namedAcksOldestSeconds: namedOldest,
      presenceCore: presenceCore,
      presenceOthers: presenceOthers,
      fieldStates: states,
      serverTime: _parseDateTime(json['server_time']),
    );
  }
}

/// 中文标签: P0 心跳状态。
String fleetHeartbeatLabel(String status) {
  switch (status) {
    case 'working':
      return tr('工作中');
    case 'blocked':
      return tr('卡住');
    case 'idle':
      return tr('空闲');
    case 'done':
      return tr('完成');
    case 'lost':
      return tr('失联');
    default:
      return status;
  }
}

/// 中文标签: P0 任务状态。
String fleetTaskStatusLabel(String status) {
  switch (status) {
    case 'open':
      return tr('等人接');
    case 'pending_handoff':
      return tr('待接手');
    case 'claimed':
      return tr('已有人接');
    case 'in_progress':
      return tr('进行中');
    case 'blocked':
      return tr('卡住');
    case 'in_review':
      return tr('等验收');
    case 'done':
      return tr('完成');
    case 'suspended':
      return tr('先放一放');
    case 'void':
      return tr('已取消');
    default:
      return status;
  }
}

/// 租约剩余时间的大白话 (已过期 / 剩 N 分钟 / 剩 H 小时 M 分)。
String fleetLeaseText(DateTime? expires, {DateTime? now}) {
  if (expires == null) return tr('无租约');
  final DateTime n = (now ?? DateTime.now()).toUtc();
  final Duration left = expires.toUtc().difference(n);
  if (left.isNegative) return tr('租约已过期');
  final int minutes = left.inMinutes;
  if (minutes < 60) return trf('租约剩 {0} 分钟', <Object?>[minutes]);
  return trf('租约剩 {0} 小时 {1} 分', <Object?>[minutes ~/ 60, minutes % 60]);
}
