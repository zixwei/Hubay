part of 'api_client.dart';

class BootstrapSnapshot {
  const BootstrapSnapshot(
      {this.agents, this.tasks, this.groupChats, this.needsYou});
  final List<Agent>? agents;
  final List<TaskItem>? tasks;
  final List<GroupChat>? groupChats;
  final Map<String, dynamic>? needsYou;
}

/// 群消息标记 (GET /group-chats/{id}/messages/states): 编辑时间、
/// 撤回/删除模式、Pin 列表, 按条目 id 索引。模型放这里是因为
/// models.dart 不在本切片可改范围。
class GroupMessageStates {
  const GroupMessageStates({
    this.edited = const <String, String>{},
    this.deleted = const <String, String>{},
    this.pinned = const <String>[],
  });

  final Map<String, String> edited;

  /// message_id -> recall | delete。
  final Map<String, String> deleted;
  final List<String> pinned;

  factory GroupMessageStates.fromJson(Map<String, dynamic> json) {
    Map<String, String> strMap(Object? v) => v is Map
        ? <String, String>{
            for (final MapEntry<dynamic, dynamic> e in v.entries)
              e.key.toString(): e.value.toString(),
          }
        : <String, String>{};
    final Object? pinnedRaw = json['pinned'];
    return GroupMessageStates(
      edited: strMap(json['edited']),
      deleted: strMap(json['deleted']),
      pinned: pinnedRaw is List
          ? pinnedRaw.map((Object? e) => e.toString()).toList()
          : const <String>[],
    );
  }
}

/// Agents 首屏三区结果 (bootstrap 探针 + approvals 并发, 分区回退后)。
class AgentsHomeData {
  const AgentsHomeData({
    required this.agents,
    required this.tasks,
    required this.approvals,
  });
  final List<Agent> agents;
  final List<TaskItem> tasks;
  final List<Approval> approvals;
}

/// 对 Dio 的统一封装: 自动附加租户密钥、超时控制、错误映射。
class HomeTaskItem {
  const HomeTaskItem({
    required this.taskId,
    this.title = '',
    this.view = 'unknown',
    this.viewLabel = '',
    this.reason = '',
    this.status = '',
    this.holder,
    this.assignee,
    this.reviewer,
    this.dispatcher,
    this.progress = '',
    this.conclusionVerdict = '',
    this.conclusionHead = '',
    this.version,
    this.hiddenByDefault = false,
    this.truthFreshness = '',
    this.truthAsOf,
    this.truthGeneration,
    this.updatedAt,
    this.checklistMissing,
  });

  final String taskId;
  final String title;

  /// needs_me / active / done (服务端派生, 客户端不可写)。
  final String view;
  final String viewLabel;
  final String reason;

  /// 九态原文: open/pending_handoff/claimed/in_progress/
  /// blocked/in_review/done/suspended/void。
  final String status;
  final String? holder;
  final String? assignee;
  final String? reviewer;
  final String? dispatcher;
  final String progress;
  final String conclusionVerdict;
  final String conclusionHead;
  final int? version;
  final bool hiddenByDefault;

  /// 状态真实性信封 (Hub truth): freshness reported/stale/
  /// unknown + as_of + 服务端 generation (=task.version)。
  /// 缺失按未知处理, 不默认进行中。
  final String truthFreshness;
  final DateTime? truthAsOf;
  final int? truthGeneration;
  final DateTime? updatedAt;

  /// 验收前置清单缺项码 (#516 s3)。null = 服务端没给 (旧 Hub),
  /// 按未知处理: 一键通过先禁用, 点开详情核过再说, 不默认齐全。
  final List<String>? checklistMissing;

  bool get checklistKnown => checklistMissing != null;
  bool get canAccept =>
      checklistMissing != null && checklistMissing!.isEmpty;

  factory HomeTaskItem.fromJson(Map<String, dynamic> json) {
    final Map<String, dynamic> conclusion =
        asJsonMap(json['conclusion']);
    String? str(String k) {
      final String? v = readString(json, k);
      return v == null || v.trim().isEmpty ? null : v.trim();
    }

    return HomeTaskItem(
      taskId: readString(json, 'task_id') ?? '',
      title: readString(json, 'title') ?? '',
      view: readString(json, 'view') ?? 'unknown',
      viewLabel: readString(json, 'view_label') ?? '',
      reason: readString(json, 'reason') ?? '',
      status: readString(json, 'status') ?? '',
      holder: str('holder'),
      assignee: str('assignee'),
      reviewer: str('reviewer'),
      dispatcher: str('dispatcher'),
      progress: readString(json, 'progress') ?? '',
      conclusionVerdict: readString(conclusion, 'verdict') ?? '',
      conclusionHead: readString(conclusion, 'head') ?? '',
      version: readInt(json, 'version'),
      hiddenByDefault: readBool(json, 'hidden_by_default') ?? false,
      truthFreshness: json['truth'] is Map
          ? (json['truth']['freshness']?.toString() ?? '')
          : '',
      truthAsOf: json['truth'] is Map
          ? DateTime.tryParse(json['truth']['as_of']?.toString() ?? '')
          : null,
      truthGeneration: json['truth'] is Map &&
              json['truth']['generation'] is num
          ? (json['truth']['generation'] as num).toInt()
          : null,
      updatedAt: DateTime.tryParse(readString(json, 'updated_at') ?? ''),
      checklistMissing: json['checklist_missing'] is List
          ? (json['checklist_missing'] as List)
              .whereType<String>()
              .map((String e) => e.trim())
              .where((String e) => e.isNotEmpty)
              .toList()
          : null,
    );
  }

  /// 卡上唯一持有人: holder > assignee > 待认领, 不空白。
  String get holderLabel => holder ?? assignee ?? tr('待认领');

  /// 卡上唯一证据: 最新进展 > 结论 head > 占位, 不空白。
  String get evidenceLabel {
    if (progress.trim().isNotEmpty) return progress.trim();
    if (conclusionHead.trim().isNotEmpty) {
      return trf('交付 {0}', <Object?>[conclusionHead.trim()]);
    }
    return tr('暂无证据, 等交付');
  }

  /// 卡上唯一状态人话: reason 优先, 缺失按 view 兜底,
  /// 九态黑话/英文不直出。
  String get statusLabel {
    if (view == 'unknown' || status.trim().isEmpty) {
      return tr('状态未知, 等最新报告');
    }
    if (reason.trim().isNotEmpty) return reason.trim();
    return switch (view) {
      'needs_me' => tr('等你处理'),
      'done' => tr('已完成'),
      'active' => tr('进行中'),
      _ => tr('状态未知, 等最新报告'),
    };
  }

  bool get isStale => truthFreshness == 'stale';

  /// 新鲜度不明 (unknown 或信封缺失) 一律未知, 不默认新鲜。
  bool get isTruthUnknown =>
      truthFreshness != 'reported' && truthFreshness != 'stale';

  /// 卡面新鲜度文案 (#523 契约): stale 显报告值+过期+截至
  /// 时间, 不当现行状态; unknown 明说未知; reported 只显
  /// 截至时间。
  String get truthLabel {
    if (isStale) return '${tr('状态已过期')} · $truthTimeLabel';
    if (isTruthUnknown) return '${tr('状态未知')} · $truthTimeLabel';
    return truthTimeLabel;
  }

  /// 状态时间文案: 有 as_of 显截至时间, 没有明说时间未知,
  /// 不拿当前时间冒充报告时间。
  String get truthTimeLabel {
    final DateTime? at = truthAsOf ?? updatedAt;
    if (at == null) return tr('状态时间未知');
    final DateTime local = at.toLocal();
    final String hh = twoDigit(local.hour);
    final String mm = twoDigit(local.minute);
    return trf('截至 {0}-{1} {2}:{3}', <Object?>[
      local.month,
      local.day,
      hh,
      mm,
    ]);
  }
}

/// 验收详情 (#516 s4 GET /home/tasks/{id}): 卡 + 证据/标准/
/// 未决/attempt。字段防御解析: 非 list/非 string 跳过不崩,
/// 缺失显空清单由 UI 明说, 不编造证据。
class HomeTaskDetail {
  const HomeTaskDetail({
    required this.item,
    this.deliverables = const <String>[],
    this.criteria = const <String>[],
    this.unresolved = const <String>[],
    this.attempts = const <String>[],
  });

  final HomeTaskItem item;
  final List<String> deliverables;
  final List<String> criteria;
  final List<String> unresolved;
  final List<String> attempts;

  factory HomeTaskDetail.fromJson(Map<String, dynamic> json) {
    List<String> strs(String key) => json[key] is List
        ? (json[key] as List)
            .whereType<String>()
            .map((String e) => e.trim())
            .where((String e) => e.isNotEmpty)
            .toList()
        : <String>[];
    final List<String> criteria = <String>[];
    if (json['acceptance_criteria'] is List) {
      for (final dynamic e in json['acceptance_criteria'] as List) {
        if (e is Map) {
          final String text = e['text']?.toString().trim() ?? '';
          final String check = e['check']?.toString().trim() ?? '';
          if (text.isNotEmpty) {
            criteria.add(check.isEmpty ? text : '$text ($check)');
          }
        } else if (e is String && e.trim().isNotEmpty) {
          criteria.add(e.trim());
        }
      }
    }
    final List<String> attempts = <String>[];
    if (json['attempts'] is List) {
      for (final dynamic e in json['attempts'] as List) {
        if (e is Map) {
          final String id = e['attempt_id']?.toString().trim() ?? '';
          final String role = e['role']?.toString().trim() ?? '';
          final String status = e['status']?.toString().trim() ?? '';
          final String line = <String>[id, role, status]
              .where((String x) => x.isNotEmpty)
              .join(' · ');
          if (line.isNotEmpty) attempts.add(line);
        }
      }
    }
    return HomeTaskDetail(
      item: HomeTaskItem.fromJson(json),
      deliverables: strs('deliverables'),
      criteria: criteria,
      unresolved: strs('unresolved'),
      attempts: attempts,
    );
  }
}

/// #516 验收清单错误码 -> 人话 (422 missing[] 逐项展示)。
String homeChecklistLabel(String code) => switch (code.trim()) {
      'IN_REVIEW_STATE_FORBIDDEN' => tr('这张卡现在不能验收 (状态不对)'),
      'IN_REVIEW_STALE_ATTEMPT' => tr('交付不是当前尝试, 等最新交付'),
      'IN_REVIEW_REVIEWER_REQUIRED' => tr('还没定验收人'),
      'SELF_ACCEPT_FORBIDDEN' => tr('执行者不能验收自己的卡'),
      'IN_REVIEW_ACCEPTANCE_REQUIRED' => tr('验收标准还没写清'),
      'IN_REVIEW_DELIVERABLE_REQUIRED' => tr('交付物证据还没交'),
      'IN_REVIEW_HEAD_REQUIRED' => tr('交付版本 (head) 还没绑定'),
      'IN_REVIEW_UNRESOLVED_EXISTS' => tr('还有未决项没裁决'),
      'IN_REVIEW_TEST_EVIDENCE_REQUIRED' => tr('测试证据还没交'),
      'RETURN_REASON_REQUIRED' || 'reason' => tr('退回必须写清原因'),
      'Idempotency-Key' => tr('请求缺幂等键, 请重试'),
      _ => code.trim(),
    };
