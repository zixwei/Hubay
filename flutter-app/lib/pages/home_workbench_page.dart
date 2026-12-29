import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/api_client.dart';
import '../core/errors.dart';
import '../core/l10n.dart';
import '../core/models.dart';
import '../theme/app_theme.dart';

/// 首页三列 (预览 muse PASS 定版): 待我定 / 进行中 / 待验收。
/// 后端 view 是 needs_me/active/done (#516), 待验收不是 view:
/// status=in_review 的卡单独成列并从另两列剔除, 一卡只进一列;
/// done/void 不上首页 (已完成点开看证据走任务页)。
String? homeColumnOf(HomeTaskItem item) {
  if (item.hiddenByDefault || item.view == 'done') return null;
  if (item.view == 'unknown' || item.status.isEmpty) return 'unknown';
  if (item.status == 'in_review') return 'review';
  if (item.view == 'needs_me') return 'needs_me';
  if (item.view == 'active') return 'active';
  return 'unknown';
}

/// 分列 + 按 task_id 去重 (LightVela 二读: 三列各自拉取
/// 会重复, 这里一次拉全本地分列, 首现为准)。
Map<String, List<HomeTaskItem>> partitionHomeTasks(List<HomeTaskItem> items) {
  final Map<String, List<HomeTaskItem>> cols = <String, List<HomeTaskItem>>{
    'needs_me': <HomeTaskItem>[],
    'active': <HomeTaskItem>[],
    'review': <HomeTaskItem>[],
    'unknown': <HomeTaskItem>[],
  };
  final Set<String> seen = <String>{};
  for (final HomeTaskItem item in items) {
    if (item.taskId.isEmpty || !seen.add(item.taskId)) continue;
    final String? col = homeColumnOf(item);
    if (col != null) cols[col]!.add(item);
  }
  return cols;
}

/// 首页工作台真界面: 派活框置顶 (默认总协调) + 成员状态条
/// + 三列。接 #518 /home 接口, 状态只读投影不自存。
class HomeWorkbenchPage extends ConsumerStatefulWidget {
  const HomeWorkbenchPage({super.key, this.visitGeneration = 0});

  /// 顶层导航 visit 代际: 切回本页静默重拉 (B-FRESH)。
  final int visitGeneration;

  @override
  ConsumerState<HomeWorkbenchPage> createState() => _HomeWorkbenchPageState();
}

class _HomeWorkbenchPageState extends ConsumerState<HomeWorkbenchPage> {
  List<HomeTaskItem> _items = <HomeTaskItem>[];
  List<Agent> _agents = <Agent>[];
  bool _loading = true;
  String? _error;
  String _query = '';

  /// 上次成功拉取时刻 + 刷新失败标记 (#523 stale 口径):
  /// 刷新失败保留 last-good 并明说截至时间, 不整页报错
  /// 删证据, 不拿旧数据冒充最新。
  DateTime? _lastLoadedAt;
  bool _refreshFailed = false;

  /// 成员拉取失败: 保留旧成员条并明说未知/过期,
  /// 不静默清空成"没有成员"。
  bool _agentsFailed = false;

  /// 加载代际: 旧请求后到不覆盖新结果 (accept_newer
  /// 的客户端对应面)。
  int _loadSeq = 0;

  final TextEditingController _dispatchCtrl = TextEditingController();

  /// 派活对象 agentId; 空 = 总协调分派 (后端 assignee 空)。
  String _assignee = '';
  bool _dispatching = false;

  /// 派活幂等键与 payload 绑定: 同一派活重试复用同 key
  /// 不建第二张卡, 改了内容才换新 key。
  String? _dispatchKey;
  String? _dispatchSignature;

  final Set<String> _reviewing = <String>{};

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(HomeWorkbenchPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.visitGeneration != widget.visitGeneration) {
      _load(silent: true);
    }
  }

  @override
  void dispose() {
    _dispatchCtrl.dispose();
    super.dispose();
  }

  Future<void> _load({bool silent = false}) async {
    final int seq = ++_loadSeq;
    if (!silent && mounted) {
      setState(() {
        _loading = true;
        _error = null;
      });
    }
    final ApiClient api = ref.read(apiClientProvider);
    // 成员与任务分开成败: 成员失败不拖垮任务列,
    // 也不静默清空成员条。
    final Future<List<Agent>?> agentsFuture = api
        .listAgents()
        .then<List<Agent>?>((List<Agent> v) => v)
        .catchError((Object _) => null);
    try {
      final List<HomeTaskItem> items = await api.listHomeTasks();
      final List<Agent>? agents = await agentsFuture;
      if (!mounted || seq != _loadSeq) return;
      setState(() {
        _items = items;
        if (agents != null) _agents = agents;
        _agentsFailed = agents == null;
        _loading = false;
        _error = null;
        _refreshFailed = false;
        _lastLoadedAt = DateTime.now();
        // 默认总协调: _assignee 空 = muse 总协调分派
        // (后端 assignee 空口径), 下拉默认项即此。
      });
    } catch (e) {
      if (!mounted || seq != _loadSeq) return;
      setState(() {
        _loading = false;
        if (_lastLoadedAt != null || _items.isNotEmpty) {
          // 有 last-good: 保留旧列 + stale 横幅带截至
          // 时间, 不整页报错删证据 (#523 §2)。
          _refreshFailed = true;
          _error = null;
        } else {
          _error = e is ApiException ? e.message : tr('首页加载失败, 请重试');
        }
      });
    }
  }

  String get _lastLoadedLabel {
    final DateTime? at = _lastLoadedAt;
    if (at == null) return tr('状态时间未知');
    final String hh = at.hour.toString().padLeft(2, '0');
    final String mm = at.minute.toString().padLeft(2, '0');
    return trf('截至 {0}-{1} {2}:{3}', <Object?>[at.month, at.day, hh, mm]);
  }

  String _newKey(String prefix) =>
      '$prefix-${DateTime.now().microsecondsSinceEpoch}-'
      '${math.Random().nextInt(1 << 30)}';

  Future<void> _dispatch() async {
    final String text = _dispatchCtrl.text.trim();
    if (text.isEmpty || _dispatching) return;
    final String signature = '$_assignee\n$text';
    if (_dispatchSignature != signature) {
      _dispatchSignature = signature;
      _dispatchKey = _newKey('home-dispatch');
    }
    setState(() => _dispatching = true);
    try {
      final HomeTaskItem created =
          await ref.read(apiClientProvider).dispatchHomeTask(
                text: text,
                assignee: _assignee.isEmpty ? null : _assignee,
                idempotencyKey: _dispatchKey!,
              );
      if (!mounted) return;
      _dispatchCtrl.clear();
      _dispatchKey = null;
      _dispatchSignature = null;
      setState(() {
        _items = <HomeTaskItem>[
          created,
          ..._items.where((HomeTaskItem i) => i.taskId != created.taskId),
        ];
      });
      _toast(tr('已派活, 总协调会分派跟进'));
      _load(silent: true);
    } catch (e) {
      if (!mounted) return;
      // key 保留: 弱网重试同一派活不重复建卡。
      _toast(e is ApiException ? e.message : tr('派活失败, 请重试'));
    } finally {
      if (mounted) setState(() => _dispatching = false);
    }
  }

  Future<void> _review(
    HomeTaskItem item,
    bool accepted, {
    String reason = '',
  }) async {
    if (_reviewing.contains(item.taskId)) return;
    setState(() => _reviewing.add(item.taskId));
    try {
      await ref.read(apiClientProvider).reviewHomeTask(
            taskId: item.taskId,
            accepted: accepted,
            reason: reason,
            version: item.version,
            idempotencyKey: _newKey('home-review'),
          );
      if (!mounted) return;
      _toast(accepted ? tr('已通过验收') : tr('已退回, 负责人重做中'));
      await _load(silent: true);
    } catch (e) {
      if (!mounted) return;
      // 422 清单缺项已在 api 层翻逐项人话; 409 版本冲突
      // 刷新后重试, 不拿旧 version 硬覆盖。
      _toast(e is ApiException ? e.message : tr('验收失败, 请重试'));
      if (e is ApiException && e.statusCode == 409) {
        await _load(silent: true);
      }
    } finally {
      if (mounted) {
        setState(() => _reviewing.remove(item.taskId));
      }
    }
  }

  Future<void> _returnWithReason(HomeTaskItem item) async {
    final String? reason = await showDialog<String>(
      context: context,
      builder: (BuildContext ctx) => const _ReturnReasonDialog(),
    );
    if (reason == null || reason.isEmpty || !mounted) return;
    await _review(item, false, reason: reason);
  }

  /// 验收区点开即看 (#516 s4): 拉详情显证据/标准/未决/
  /// attempt/清单缺项; 拉取失败明说, 不空白不编造。
  Future<void> _openDetail(HomeTaskItem item) async {
    HomeTaskDetail? detail;
    String? failure;
    try {
      detail = await ref.read(apiClientProvider).getHomeTaskDetail(item.taskId);
    } catch (e) {
      failure = e is ApiException ? e.message : tr('详情加载失败, 请重试');
    }
    if (!mounted) return;
    await showDialog<void>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        key: Key('home-detail-${item.taskId}'),
        title: Text(item.title.isEmpty ? item.taskId : item.title),
        content: SizedBox(
          width: 520,
          child: SingleChildScrollView(
            child: detail == null
                ? Text(failure ?? tr('详情加载失败, 请重试'))
                : _detailBody(detail),
          ),
        ),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: Text(tr('关闭')),
          ),
        ],
      ),
    );
  }

  Widget _detailBody(HomeTaskDetail detail) {
    Widget section(String title, List<String> lines, String empty) {
      return Padding(
        padding: const EdgeInsets.only(bottom: AppSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text(title,
                style: const TextStyle(fontWeight: FontWeight.bold)),
            const SizedBox(height: AppSpacing.xs),
            if (lines.isEmpty)
              Text(empty)
            else
              for (final String line in lines) Text('· $line'),
          ],
        ),
      );
    }

    final List<String>? missing = detail.item.checklistMissing;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        section(
          tr('验收清单'),
          missing == null
              ? <String>[tr('清单未知, 服务端没给, 先别一键通过')]
              : missing.map(homeChecklistLabel).toList(),
          tr('清单齐全, 可以验收'),
        ),
        section(tr('交付物证据'), detail.deliverables, tr('暂无证据, 等交付')),
        section(tr('验收标准'), detail.criteria, tr('验收标准还没写清')),
        section(tr('未决项'), detail.unresolved, tr('无未决项')),
        section(tr('尝试记录'), detail.attempts, tr('暂无尝试记录')),
      ],
    );
  }

  void _toast(String message) {
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(message)));
  }

  List<HomeTaskItem> _filtered(List<HomeTaskItem> items) {
    final String q = _query.trim().toLowerCase();
    if (q.isEmpty) return items;
    return items
        .where(
          (HomeTaskItem i) =>
              i.title.toLowerCase().contains(q) ||
              i.holderLabel.toLowerCase().contains(q) ||
              i.statusLabel.toLowerCase().contains(q),
        )
        .toList();
  }

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final Map<String, List<HomeTaskItem>> cols = partitionHomeTasks(_items);
    return Padding(
      padding: const EdgeInsets.all(AppSpacing.lg),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          _dispatchBar(theme),
          const SizedBox(height: AppSpacing.md),
          _memberStrip(theme),
          const SizedBox(height: AppSpacing.md),
          if (_refreshFailed) ...<Widget>[
            Container(
              key: const Key('home-stale-banner'),
              padding: const EdgeInsets.all(AppSpacing.md),
              decoration: BoxDecoration(
                color: AppColors.statusAmber.withValues(alpha: 0.12),
                border: Border.all(color: AppColors.statusAmber),
                borderRadius: BorderRadius.circular(AppRadius.large),
              ),
              child: Row(
                children: <Widget>[
                  const Icon(Icons.schedule, size: 18),
                  const SizedBox(width: AppSpacing.sm),
                  Expanded(
                    child: Text(
                      trf('刷新失败, 显示的是上次数据: {0}', <Object?>[
                        _lastLoadedLabel,
                      ]),
                      style: theme.textTheme.bodySmall,
                    ),
                  ),
                  TextButton(
                    key: const Key('home-stale-retry'),
                    onPressed: () => _load(),
                    child: Text(tr('重试')),
                  ),
                ],
              ),
            ),
            const SizedBox(height: AppSpacing.md),
          ],
          if (cols['unknown']!.isNotEmpty) ...<Widget>[
            Container(
              key: const Key('home-unknown-strip'),
              padding: const EdgeInsets.all(AppSpacing.md),
              decoration: BoxDecoration(
                color: theme.colorScheme.surface.withValues(alpha: 0.45),
                border: Border.all(color: theme.dividerColor),
                borderRadius: BorderRadius.circular(AppRadius.large),
              ),
              child: Text(
                trf('状态未知 {0} 张, 等最新报告: {1}', <Object?>[
                  cols['unknown']!.length,
                  cols['unknown']!
                      .map((HomeTaskItem i) =>
                          i.title.isEmpty ? i.taskId : i.title)
                      .join(listSeparator),
                ]),
                style: theme.textTheme.bodySmall,
              ),
            ),
            const SizedBox(height: AppSpacing.md),
          ],
          Expanded(child: _body(theme, cols)),
        ],
      ),
    );
  }

  Widget _dispatchBar(ThemeData theme) {
    return Container(
      key: const Key('home-dispatch-bar'),
      padding: const EdgeInsets.all(AppSpacing.md),
      decoration: BoxDecoration(
        color: AppColors.glassFill(context),
        border: Border.all(color: AppColors.glassBorder(context)),
        borderRadius: BorderRadius.circular(AppRadius.large),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Image.asset(AppColors.logoAsset(context), width: 36, height: 36),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: TextField(
              key: const Key('home-dispatch-input'),
              controller: _dispatchCtrl,
              minLines: 2,
              maxLines: 4,
              decoration: InputDecoration(
                hintText: tr('说一句要做什么, 剩下的交给总协调分派、跟进、验收'),
                border: InputBorder.none,
              ),
              onSubmitted: (_) => _dispatch(),
            ),
          ),
          const SizedBox(width: AppSpacing.md),
          Column(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: <Widget>[
              DropdownButton<String>(
                key: const Key('home-dispatch-assignee'),
                value: _assignee,
                underline: const SizedBox.shrink(),
                items: <DropdownMenuItem<String>>[
                  DropdownMenuItem<String>(
                    value: '',
                    child: Text(tr('muse · 总协调 (默认)')),
                  ),
                  for (final Agent a in _agents)
                    if (a.agentId != 'muse')
                      DropdownMenuItem<String>(
                        value: a.agentId,
                        child: Text(
                          a.role.isEmpty
                              ? a.displayName
                              : '${a.displayName} · ${a.role}',
                        ),
                      ),
                ],
                onChanged: (String? v) => setState(() => _assignee = v ?? ''),
              ),
              FilledButton(
                key: const Key('home-dispatch-submit'),
                onPressed: _dispatching ? null : _dispatch,
                child: Text(_dispatching ? tr('派活中…') : tr('派活')),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _memberStrip(ThemeData theme) {
    return Row(
      children: <Widget>[
        if (_agentsFailed) ...<Widget>[
          Chip(
            key: const Key('home-agents-unknown'),
            avatar: const Icon(Icons.help_outline, size: 14),
            label: Text(
              _agents.isEmpty ? tr('成员状态未知') : tr('成员状态已过期'),
            ),
            visualDensity: VisualDensity.compact,
          ),
          const SizedBox(width: AppSpacing.sm),
        ],
        Expanded(
          child: SizedBox(
            height: 32,
            child: ListView.separated(
              scrollDirection: Axis.horizontal,
              itemCount: _agents.length,
              separatorBuilder: (_, __) => const SizedBox(width: AppSpacing.sm),
              itemBuilder: (BuildContext context, int i) {
                final Agent a = _agents[i];
                // 状态真实性: 绿点只给 reported 新鲜在线;
                // 过期/未知明说, 不拿旧 working 冒充在线。
                final bool online = a.presenceState == 'online' &&
                    a.truthFreshness != 'stale' &&
                    a.truthFreshness != 'unknown';
                final DateTime? asOf = a.truthAsOf?.toLocal();
                final String asOfSuffix = asOf == null
                    ? ''
                    : ' ${asOf.hour.toString().padLeft(2, '0')}:'
                        '${asOf.minute.toString().padLeft(2, '0')}';
                final String truthSuffix =
                    (a.presenceState == 'stale' ||
                            a.truthFreshness == 'stale')
                        ? ' · ${tr('状态已过期')}$asOfSuffix'
                        : (a.presenceState == 'unknown' ||
                                a.truthFreshness == 'unknown' ||
                                (a.presenceState.isEmpty &&
                                    a.presence.isEmpty))
                            ? ' · ${tr('状态未知')}'
                            : '';
                return Chip(
                  avatar: Icon(
                    Icons.circle,
                    size: 9,
                    color: online ? AppColors.statusGreen : theme.disabledColor,
                  ),
                  label: Text(
                    (a.role.isEmpty
                            ? a.displayName
                            : '${a.displayName} · ${a.role}') +
                        truthSuffix,
                  ),
                  visualDensity: VisualDensity.compact,
                );
              },
            ),
          ),
        ),
        const SizedBox(width: AppSpacing.md),
        SizedBox(
          width: 220,
          child: TextField(
            key: const Key('home-search-input'),
            decoration: InputDecoration(
              hintText: tr('搜索任务 / 持有人'),
              prefixIcon: const Icon(Icons.search, size: 18),
              isDense: true,
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(AppRadius.small),
              ),
            ),
            onChanged: (String v) => setState(() => _query = v),
          ),
        ),
        IconButton(
          key: const Key('home-refresh'),
          tooltip: tr('刷新'),
          onPressed: () => _load(),
          icon: const Icon(Icons.refresh),
        ),
      ],
    );
  }

  Widget _body(ThemeData theme, Map<String, List<HomeTaskItem>> cols) {
    if (_loading) {
      return const Center(child: CircularProgressIndicator());
    }
    if (_error != null) {
      return Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            Text(_error!, style: theme.textTheme.bodyLarge),
            const SizedBox(height: AppSpacing.md),
            FilledButton(onPressed: () => _load(), child: Text(tr('重试'))),
          ],
        ),
      );
    }
    return Row(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        _column(
          theme,
          'needs_me',
          tr('待我定'),
          tr('只有需要你本人拍板时才出现在这里'),
          cols['needs_me']!,
        ),
        const SizedBox(width: AppSpacing.md),
        _column(theme, 'active', tr('进行中'), tr('队员在做, 你不用盯'), cols['active']!),
        const SizedBox(width: AppSpacing.md),
        _column(
          theme,
          'review',
          tr('待验收'),
          tr('一键通过, 或退回并写清原因'),
          cols['review']!,
        ),
      ],
    );
  }

  Widget _column(
    ThemeData theme,
    String id,
    String title,
    String subtitle,
    List<HomeTaskItem> rawItems,
  ) {
    final List<HomeTaskItem> items = _filtered(rawItems);
    return Expanded(
      child: Container(
        key: Key('home-col-$id'),
        padding: const EdgeInsets.all(AppSpacing.md),
        decoration: BoxDecoration(
          color: theme.colorScheme.surface.withValues(alpha: 0.45),
          border: Border.all(color: theme.dividerColor),
          borderRadius: BorderRadius.circular(AppRadius.large),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            Row(
              children: <Widget>[
                Text(title, style: theme.textTheme.titleMedium),
                const SizedBox(width: AppSpacing.sm),
                Chip(
                  label: Text('${items.length}'),
                  visualDensity: VisualDensity.compact,
                ),
              ],
            ),
            Text(subtitle, style: theme.textTheme.bodySmall),
            const SizedBox(height: AppSpacing.md),
            Expanded(
              child: items.isEmpty
                  ? Center(
                      child: Text(tr('暂无'), style: theme.textTheme.bodySmall),
                    )
                  : ListView.separated(
                      itemCount: items.length,
                      separatorBuilder: (_, __) =>
                          const SizedBox(height: AppSpacing.sm),
                      itemBuilder: (BuildContext context, int i) =>
                          _card(theme, id, items[i]),
                    ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _card(ThemeData theme, String column, HomeTaskItem item) {
    final bool busy = _reviewing.contains(item.taskId);
    return Card(
      key: Key('home-card-${item.taskId}'),
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            Text(
              item.title.isEmpty ? item.taskId : item.title,
              style: theme.textTheme.titleSmall,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
            ),
            const SizedBox(height: AppSpacing.sm),
            // 一卡一状态一持有人一证据, 不堆字段。
            Wrap(
              spacing: AppSpacing.sm,
              runSpacing: AppSpacing.xs,
              children: <Widget>[
                Chip(
                  label: Text(item.statusLabel),
                  visualDensity: VisualDensity.compact,
                ),
                Chip(
                  avatar: const Icon(Icons.person_outline, size: 14),
                  label: Text(item.holderLabel),
                  visualDensity: VisualDensity.compact,
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.sm),
            Text(
              item.evidenceLabel,
              style: theme.textTheme.bodySmall,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
            ),
            Text(
              item.truthLabel,
              key: Key('home-card-truth-${item.taskId}'),
              style: theme.textTheme.bodySmall?.copyWith(
                color: item.isStale
                    ? AppColors.statusAmber
                    : item.isTruthUnknown
                        ? theme.disabledColor
                        : null,
              ),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
            if (column == 'review') ...<Widget>[
              const SizedBox(height: AppSpacing.sm),
              // 验收区一卡看清: 谁验收 / 交付版本 / 清单缺什么。
              // 缺项或清单未知 (旧 Hub) 时一键通过禁用 (服务端
              // 422 仍兜底), 退回永远可用: 不齐正该退回。
              Text(
                trf('验收人 {0}', <Object?>[
                  (item.reviewer == null || item.reviewer!.isEmpty)
                      ? tr('还没定验收人')
                      : item.reviewer,
                ]),
                style: theme.textTheme.bodySmall,
              ),
              if (item.conclusionHead.trim().isNotEmpty)
                Text(
                  trf('交付版本 {0}', <Object?>[
                    item.conclusionHead.trim().length > 12
                        ? item.conclusionHead.trim().substring(0, 12)
                        : item.conclusionHead.trim(),
                  ]),
                  style: theme.textTheme.bodySmall,
                ),
              if (!item.checklistKnown)
                Text(
                  tr('清单未知, 点看证据核过再通过'),
                  key: Key('home-checklist-unknown-${item.taskId}'),
                  style: theme.textTheme.bodySmall,
                )
              else if (item.checklistMissing!.isNotEmpty)
                Text(
                  trf('清单还缺: {0}', <Object?>[
                    item.checklistMissing!
                        .map(homeChecklistLabel)
                        .join(listSeparator),
                  ]),
                  key: Key('home-checklist-missing-${item.taskId}'),
                  style: theme.textTheme.bodySmall,
                ),
              const SizedBox(height: AppSpacing.md),
              Row(
                children: <Widget>[
                  Expanded(
                    child: FilledButton(
                      key: Key('home-accept-${item.taskId}'),
                      onPressed: (busy || !item.canAccept)
                          ? null
                          : () => _review(item, true),
                      child: Text(tr('一键通过')),
                    ),
                  ),
                  const SizedBox(width: AppSpacing.sm),
                  Expanded(
                    child: OutlinedButton(
                      key: Key('home-return-${item.taskId}'),
                      onPressed: busy ? null : () => _returnWithReason(item),
                      child: Text(tr('退回')),
                    ),
                  ),
                ],
              ),
              TextButton(
                key: Key('home-detail-open-${item.taskId}'),
                onPressed: busy ? null : () => _openDetail(item),
                child: Text(tr('看证据')),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

/// 退回原因弹窗: controller 随弹窗 State dispose,
/// 不在退出动画中提前释放。
class _ReturnReasonDialog extends StatefulWidget {
  const _ReturnReasonDialog();

  @override
  State<_ReturnReasonDialog> createState() => _ReturnReasonDialogState();
}

class _ReturnReasonDialogState extends State<_ReturnReasonDialog> {
  final TextEditingController _ctrl = TextEditingController();
  String? _fieldError;

  @override
  void dispose() {
    _ctrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text(tr('退回这张卡')),
      content: TextField(
        key: const Key('home-return-reason'),
        controller: _ctrl,
        autofocus: true,
        maxLines: 3,
        decoration: InputDecoration(
          hintText: tr('写清哪里不行, 负责人照着改'),
          errorText: _fieldError,
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: Text(tr('取消')),
        ),
        FilledButton(
          key: const Key('home-return-submit'),
          onPressed: () {
            if (_ctrl.text.trim().isEmpty) {
              setState(() => _fieldError = tr('退回必须写清原因'));
              return;
            }
            Navigator.of(context).pop(_ctrl.text.trim());
          },
          child: Text(tr('退回')),
        ),
      ],
    );
  }
}
