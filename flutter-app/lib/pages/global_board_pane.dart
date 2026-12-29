import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/api_client.dart';
import '../core/errors.dart';
import '../core/models.dart';
import '../theme/app_theme.dart';
import '../core/l10n.dart';

/// 全局看板右侧抽屉 (只留共识与进度; 材料归左侧存储, 任务归左侧任务, 不重复入口)。
///
/// 挂在工作台 (AgentsPage) 第三栏, 群聊与私聊时随时对照或一键复制引用;
/// 仅在宽屏桌面默认展开, 窄屏可手动展开/收起, 旧版 Hub 404 时温和降级。
class GlobalBoardPane extends ConsumerStatefulWidget {
  const GlobalBoardPane({
    super.key,
    required this.tasks,
    required this.onClose,
    this.refreshTick = 0,
    this.project,
    this.projectAgents = const <Agent>[],
    this.onTaskCreated,
    this.onRenameProject,
    this.vendorFor,
    this.approvals = const <Approval>[],
    this.onOpenAgentChat,
    this.onOpenTask,
  });

  final List<TaskItem> tasks;
  final VoidCallback onClose;
  final int refreshTick;
  final ProjectItem? project;
  final List<Agent> projectAgents;
  final VoidCallback? onTaskCreated;

  /// 已建项目更名入口（看板标题旁铅笔）；为空时不显示。
  final VoidCallback? onRenameProject;

  /// 头像 vendor 规则与成员列表同一份 (_vendorFor: 本地映射 >
  /// 订阅 vendor > product); 为空时退回 product。
  final String? Function(String agentId)? vendorFor;

  /// 参与成员状态派生用 (deriveAgentState 单一规则)。
  final List<Approval> approvals;

  /// 参与成员 chip 点开会话: 会话面在工作台 (AgentsPage) 内,
  /// 由调用方接线切到该成员私聊; 为空时 chip 点按明示未接线,
  /// 不假装已打开。
  final void Function(Agent agent)? onOpenAgentChat;

  /// 任务卡点开详情: 为空时默认 push TaskDetailPage。
  final void Function(TaskItem task)? onOpenTask;

  @override
  ConsumerState<GlobalBoardPane> createState() => _GlobalBoardPaneState();
}

class _GlobalBoardPaneState extends ConsumerState<GlobalBoardPane> {
  BlackboardData? _data;
  bool _loading = true;
  bool _unsupportedHub = false;
  String? _error;
  String _selectedKind = 'fact';
  bool _posting = false;
  bool _composerOpen = false;
  // 共识加载更多: 后端 GET /blackboard 只有 limit (上限 100),
  // 无 cursor/offset, 靠放大 limit 拉更多; count>=limit 且
  // limit<100 才可能还有更多。
  int _limit = 30;
  bool _hasMore = false;
  bool _loadingMore = false;
  // stale: 已有数据时刷新失败保留旧数据 + 横幅重试, 不清屏。
  bool _stale = false;
  String _consensusKind = 'all'; // all/fact/rule/handoff_note/pinned
  // 后端尚无共识编辑/删除路由 (404/405) 后禁用入口。
  bool _consensusWriteUnsupported = false;

  final TextEditingController _composer = TextEditingController();
  final TextEditingController _consensusSearch = TextEditingController();

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(GlobalBoardPane oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.project?.projectId != widget.project?.projectId) {
      _load(silent: false);
    } else if (oldWidget.refreshTick != widget.refreshTick) {
      _load(silent: true);
    }
  }

  @override
  void dispose() {
    _composer.dispose();
    _consensusSearch.dispose();
    super.dispose();
  }

  Future<void> _load({bool silent = false}) async {
    if (!silent && mounted) {
      setState(() {
        _loading = true;
        _error = null;
      });
    }
    try {
      final ApiClient api = ref.read(apiClientProvider);
      final BlackboardData data = await api.listBlackboard(
        limit: _limit,
        projectId: widget.project?.projectId,
      );
      if (!mounted) return;
      if (!mounted) return;
      setState(() {
        _data = data;
        _hasMore = data.count >= _limit && _limit < 100;
        _loading = false;
        _unsupportedHub = false;
        _error = null;
        _stale = false;
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      if (e.statusCode == 404 && _data == null) {
        setState(() {
          _loading = false;
          _unsupportedHub = true;
          _error = null;
        });
        return;
      }
      setState(() {
        _loading = false;
        // 已有旧数据: 标 stale 保留展示 + 横幅重试; 无数据才整屏报错。
        _stale = _data != null;
        _error = _data != null ? null : e.message;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _stale = _data != null;
        _error = _data != null ? null : e.toString();
      });
    }
  }

  Future<void> _loadMore() async {
    if (_loadingMore || !_hasMore) return;
    setState(() {
      _loadingMore = true;
      _limit = (_limit + 30).clamp(1, 100);
    });
    await _load(silent: true);
    if (mounted) setState(() => _loadingMore = false);
  }

  bool _isUnsupportedWrite(Object e) =>
      e is ApiException && (e.statusCode == 404 || e.statusCode == 405);

  Future<void> _submitPost() async {
    final String text = _composer.text.trim();
    if (text.isEmpty || _posting) return;
    setState(() => _posting = true);
    try {
      final ApiClient api = ref.read(apiClientProvider);
      final String key =
          'ui-bb-${DateTime.now().microsecondsSinceEpoch}-${text.hashCode}';
      await api.createBlackboardPost(
        content: text,
        kind: _selectedKind,
        projectId: widget.project?.projectId,
        clientIdempotencyKey: key,
      );
      if (!mounted) return;
      _composer.clear();
      _composerOpen = false;
      await _load(silent: true);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(tr('已发布到全局看板')), duration: Duration(seconds: 2)),
      );
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(trf('发布失败: {0}', <Object?>[e.message]))),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(trf('发布失败: {0}', <Object?>[e]))));
    } finally {
      if (mounted) setState(() => _posting = false);
    }
  }

  Future<void> _togglePin(BlackboardPost post) async {
    try {
      final ApiClient api = ref.read(apiClientProvider);
      await api.pinBlackboardPost(post.postId, pinned: !post.pinned);
      await _load(silent: true);
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(trf('操作失败: {0}', <Object?>[e.message]))),
      );
    }
  }

  Future<void> _copyQuote(BlackboardPost post) async {
    final String snippet = post.content.length > 120
        ? '${post.content.substring(0, 120)}...'
        : post.content;
    final String quote = trf('[看板引用 · {0}] {1}', <Object?>[
      post.kindLabel,
      snippet,
    ]);
    await Clipboard.setData(ClipboardData(text: quote));
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(tr('已复制引用内容，可直接粘贴到当前群聊或私聊')),
        duration: Duration(seconds: 2),
      ),
    );
  }

  void _snack(String text) {
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
  }

  Future<void> _editConsensus(BlackboardPost post) async {
    if (_consensusWriteUnsupported) {
      _snack(tr('当前 Hub 暂不支持编辑/删除共识, 升级 Hub 后可用'));
      return;
    }
    final TextEditingController titleCtl = TextEditingController(
      text: post.title,
    );
    final TextEditingController contentCtl = TextEditingController(
      text: post.content,
    );
    String kind = post.kind;
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => StatefulBuilder(
        builder: (BuildContext c, StateSetter setLocal) => AlertDialog(
          title: Text(tr('编辑共识')),
          content: SizedBox(
            width: 480,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: <Widget>[
                TextField(
                  key: const Key('consensus-edit-title'),
                  controller: titleCtl,
                  decoration: InputDecoration(labelText: tr('标题 (可空)')),
                ),
                TextField(
                  key: const Key('consensus-edit-content'),
                  controller: contentCtl,
                  minLines: 3,
                  maxLines: 8,
                  decoration: InputDecoration(labelText: tr('内容')),
                ),
                DropdownButtonFormField<String>(
                  initialValue:
                      <String>{'fact', 'rule', 'handoff_note'}.contains(kind)
                      ? kind
                      : 'fact',
                  decoration: InputDecoration(labelText: tr('类别')),
                  items: <DropdownMenuItem<String>>[
                    DropdownMenuItem(value: 'fact', child: Text(tr('共识'))),
                    DropdownMenuItem(value: 'rule', child: Text(tr('规范'))),
                    DropdownMenuItem(
                      value: 'handoff_note',
                      child: Text(tr('交接')),
                    ),
                  ],
                  onChanged: (String? v) => setLocal(() => kind = v ?? 'fact'),
                ),
              ],
            ),
          ),
          actions: <Widget>[
            TextButton(
              onPressed: () => Navigator.of(ctx).pop(false),
              child: Text(tr('取消')),
            ),
            FilledButton(
              key: const Key('consensus-edit-submit'),
              onPressed: () => Navigator.of(ctx).pop(true),
              child: Text(tr('保存')),
            ),
          ],
        ),
      ),
    );
    final String content = contentCtl.text.trim();
    final String title = titleCtl.text.trim();
    titleCtl.dispose();
    contentCtl.dispose();
    if (ok != true || !mounted) return;
    if (content.isEmpty) {
      _snack(tr('内容不能为空'));
      return;
    }
    try {
      await ref
          .read(apiClientProvider)
          .updateBlackboardPost(
            post.postId,
            title: title,
            content: content,
            kind: kind,
          );
      if (!mounted) return;
      _snack(tr('已保存'));
      await _load(silent: true);
    } catch (e) {
      if (!mounted) return;
      if (_isUnsupportedWrite(e)) {
        setState(() => _consensusWriteUnsupported = true);
        _snack(tr('当前 Hub 暂不支持编辑/删除共识, 升级 Hub 后可用'));
      } else {
        _snack(trf('保存失败: {0}', <Object?>[e is ApiException ? e.message : e]));
      }
    }
  }

  Future<void> _deleteConsensus(BlackboardPost post) async {
    if (_consensusWriteUnsupported) {
      _snack(tr('当前 Hub 暂不支持编辑/删除共识, 升级 Hub 后可用'));
      return;
    }
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(tr('删除共识')),
        content: Text(tr('确定删除这条共识? 删除后不能恢复。')),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: Text(tr('取消')),
          ),
          FilledButton(
            key: const Key('consensus-delete-confirm'),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: Text(tr('删除')),
          ),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    try {
      await ref.read(apiClientProvider).deleteBlackboardPost(post.postId);
      if (!mounted) return;
      _snack(tr('已删除'));
      await _load(silent: true);
    } catch (e) {
      if (!mounted) return;
      if (_isUnsupportedWrite(e)) {
        setState(() => _consensusWriteUnsupported = true);
        _snack(tr('当前 Hub 暂不支持编辑/删除共识, 升级 Hub 后可用'));
      } else {
        _snack(trf('删除失败: {0}', <Object?>[e is ApiException ? e.message : e]));
      }
    }
  }

  /// 共识卡详情: 全文 + 元数据 + 置顶/复制/编辑/删除。
  /// 编辑/删除在 Hub 不支持时禁用并给原因 (不隐藏不假成功)。
  Future<void> _openConsensusDetail(BlackboardPost post) async {
    await showDialog<void>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(post.title.isEmpty ? post.kindLabel : post.title),
        content: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 560, maxHeight: 460),
          child: SingleChildScrollView(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: <Widget>[
                Text(
                  <String>[
                    post.kindLabel,
                    post.author == 'owner' ? tr('主人') : post.author,
                    if (post.pinned) tr('置顶'),
                    if (post.createdAt != null)
                      post.createdAt!.toLocal().toString().substring(0, 19),
                  ].join(' · '),
                  style: Theme.of(ctx).textTheme.labelSmall,
                ),
                const SizedBox(height: AppSpacing.sm),
                SelectableText(
                  post.content,
                  key: const Key('consensus-detail-content'),
                ),
                if (post.mentions.isNotEmpty) ...<Widget>[
                  const SizedBox(height: AppSpacing.sm),
                  Text(
                    trf('点名: {0}', <Object?>[
                      post.mentions.map((String m) => '@$m').join(' '),
                    ]),
                  ),
                ],
                if (post.taskId != null && post.taskId!.isNotEmpty)
                  Text(trf('关联任务: {0}', <Object?>[post.taskId])),
                if (_consensusWriteUnsupported) ...<Widget>[
                  const SizedBox(height: AppSpacing.sm),
                  Text(
                    tr('当前 Hub 暂不支持编辑/删除共识, 升级 Hub 后可用'),
                    key: const Key('consensus-write-unsupported'),
                    style: Theme.of(ctx).textTheme.labelSmall,
                  ),
                ],
              ],
            ),
          ),
        ),
        actions: <Widget>[
          TextButton(
            onPressed: () {
              Navigator.of(ctx).pop();
              _togglePin(post);
            },
            child: Text(post.pinned ? tr('取消置顶') : tr('置顶')),
          ),
          TextButton(
            onPressed: () => _copyQuote(post),
            child: Text(tr('复制引用')),
          ),
          TextButton(
            key: const Key('consensus-detail-delete'),
            onPressed: _consensusWriteUnsupported
                ? null
                : () {
                    Navigator.of(ctx).pop();
                    _deleteConsensus(post);
                  },
            child: Text(tr('删除')),
          ),
          FilledButton(
            key: const Key('consensus-detail-edit'),
            onPressed: _consensusWriteUnsupported
                ? null
                : () {
                    Navigator.of(ctx).pop();
                    _editConsensus(post);
                  },
            child: Text(tr('编辑')),
          ),
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: Text(tr('关闭')),
          ),
        ],
      ),
    );
  }

  List<BlackboardPost> _visibleConsensus(List<BlackboardPost> posts) {
    final String q = _consensusSearch.text.trim().toLowerCase();
    final List<BlackboardPost> list = posts.where((BlackboardPost p) {
      if (_consensusKind == 'pinned' && !p.pinned) return false;
      if (_consensusKind != 'all' &&
          _consensusKind != 'pinned' &&
          p.kind != _consensusKind) {
        return false;
      }
      if (q.isEmpty) return true;
      return p.title.toLowerCase().contains(q) ||
          p.content.toLowerCase().contains(q) ||
          p.author.toLowerCase().contains(q);
    }).toList();
    // 主人令删排序下拉 (挤压重叠), 固定最新优先.
    list.sort(
      (BlackboardPost a, BlackboardPost b) =>
          (b.createdAt ?? DateTime(1970)).compareTo(
            a.createdAt ?? DateTime(1970),
          ),
    );
    return list;
  }

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final List<BlackboardPost> consensus =
        _data?.consensusProgress ?? const <BlackboardPost>[];

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        // Header
        Padding(
          padding: const EdgeInsets.fromLTRB(
            AppSpacing.md,
            AppSpacing.sm,
            AppSpacing.xs,
            AppSpacing.sm,
          ),
          child: Row(
            children: <Widget>[
              const Icon(
                Icons.dashboard_outlined,
                size: 18,
                color: AppColors.accent,
              ),
              const SizedBox(width: AppSpacing.xs),
              Expanded(
                child: Text(
                  widget.project != null
                      ? trf('项目看板 · {0}', <Object?>[widget.project!.name])
                      : tr('全局看板'),
                  style: theme.textTheme.titleSmall,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              if (widget.project != null && widget.onRenameProject != null)
                IconButton(
                  key: const Key('project-rename-button'),
                  tooltip: tr('项目更名'),
                  iconSize: 16,
                  visualDensity: VisualDensity.compact,
                  onPressed: widget.onRenameProject,
                  icon: const Icon(Icons.edit_outlined),
                ),
              IconButton(
                key: const Key('global-board-refresh'),
                tooltip: tr('刷新全局看板'),
                iconSize: 18,
                visualDensity: VisualDensity.compact,
                onPressed: () => _load(),
                icon: const Icon(Icons.refresh),
              ),
              IconButton(
                key: const Key('global-board-close'),
                tooltip: tr('收起全局看板'),
                iconSize: 18,
                visualDensity: VisualDensity.compact,
                onPressed: widget.onClose,
                icon: const Icon(Icons.close),
              ),
            ],
          ),
        ),
        if (_stale)
          Padding(
            key: const Key('global-board-stale'),
            padding: const EdgeInsets.fromLTRB(
              AppSpacing.md,
              0,
              AppSpacing.md,
              AppSpacing.sm,
            ),
            child: Row(
              children: <Widget>[
                Expanded(
                  child: Text(
                    tr('刷新失败, 显示的是上次数据'),
                    style: theme.textTheme.labelSmall?.copyWith(
                      color: AppColors.statusAmber,
                    ),
                  ),
                ),
                TextButton(
                  key: const Key('global-board-stale-retry'),
                  onPressed: () => _load(silent: true),
                  child: Text(tr('重试刷新')),
                ),
              ],
            ),
          ),
        // 扁平 (#1/#2): 去分割线, 靠间距分组。
        const SizedBox(height: AppSpacing.groupInner),
        // Body
        Expanded(
          child: _loading
              ? const Center(child: CircularProgressIndicator(strokeWidth: 2))
              : _unsupportedHub
              ? Center(
                  child: Padding(
                    padding: const EdgeInsets.all(AppSpacing.lg),
                    child: Text(
                      tr('当前连接的 Hub 版本暂不支持全局看板接口，升级 Hub 后自动启用。'),
                      textAlign: TextAlign.center,
                      style: theme.textTheme.labelMedium,
                    ),
                  ),
                )
              : _error != null
              ? Center(
                  child: Padding(
                    padding: const EdgeInsets.all(AppSpacing.lg),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: <Widget>[
                        Text(
                          _error!,
                          textAlign: TextAlign.center,
                          style: theme.textTheme.labelMedium,
                        ),
                        const SizedBox(height: AppSpacing.sm),
                        OutlinedButton(onPressed: _load, child: Text(tr('重试'))),
                      ],
                    ),
                  ),
                )
              : _buildConsensusList(context, consensus),
        ),
        // Bottom Composer (collapsible so reading space is maximized)
        if (!_unsupportedHub) ...<Widget>[
          const SizedBox(height: AppSpacing.groupInner),
          Padding(
            padding: const EdgeInsets.all(AppSpacing.sm),
            child: !_composerOpen
                ? OutlinedButton.icon(
                    key: const Key('board-composer-open'),
                    onPressed: () => setState(() => _composerOpen = true),
                    icon: const Icon(Icons.add, size: 16),
                    label: Text(tr('发布共识 / 进度')),
                  )
                : Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: <Widget>[
                      Row(
                        children: <Widget>[
                          _KindChip(
                            label: tr('共识'),
                            selected: _selectedKind == 'fact',
                            onTap: () => setState(() => _selectedKind = 'fact'),
                          ),
                          const SizedBox(width: AppSpacing.xs),
                          _KindChip(
                            label: tr('规范'),
                            selected: _selectedKind == 'rule',
                            onTap: () => setState(() => _selectedKind = 'rule'),
                          ),
                          const SizedBox(width: AppSpacing.xs),
                          _KindChip(
                            label: tr('交接'),
                            selected: _selectedKind == 'handoff_note',
                            onTap: () =>
                                setState(() => _selectedKind = 'handoff_note'),
                          ),
                          const SizedBox(width: AppSpacing.xs),
                          OutlinedButton(
                            key: const Key('board-mention-all'),
                            onPressed: () {
                              // Hub 把 @全体 展开为全体成员 (除发送者)
                              // 并 urgent 唤醒; 这里只插入 token。
                              final String cur = _composer.text;
                              if (cur.contains('@全体')) return;
                              _composer.text = cur.isEmpty
                                  ? '@全体 '
                                  : '${cur.trimRight()} @全体 ';
                              _composer.selection = TextSelection.collapsed(
                                offset: _composer.text.length,
                              );
                            },
                            child: Text(tr('@全体')),
                          ),
                          const Spacer(),
                          IconButton(
                            tooltip: tr('收起输入'),
                            iconSize: 16,
                            visualDensity: VisualDensity.compact,
                            padding: EdgeInsets.zero,
                            constraints: const BoxConstraints(
                              minWidth: 24,
                              minHeight: 24,
                            ),
                            onPressed: () =>
                                setState(() => _composerOpen = false),
                            icon: const Icon(Icons.close),
                          ),
                        ],
                      ),
                      const SizedBox(height: AppSpacing.xs),
                      Row(
                        children: <Widget>[
                          Expanded(
                            child: TextField(
                              key: const Key('board-composer-input'),
                              controller: _composer,
                              minLines: 1,
                              maxLines: 3,
                              textInputAction: TextInputAction.send,
                              onSubmitted: (_) => _submitPost(),
                              decoration: InputDecoration(
                                isDense: true,
                                hintText: tr('发布共识、项目进度或规范...'),
                                contentPadding: EdgeInsets.symmetric(
                                  horizontal: AppSpacing.sm,
                                  vertical: AppSpacing.sm,
                                ),
                              ),
                            ),
                          ),
                          const SizedBox(width: AppSpacing.xs),
                          FilledButton(
                            key: const Key('board-composer-submit'),
                            onPressed: _posting ? null : _submitPost,
                            style: FilledButton.styleFrom(
                              padding: const EdgeInsets.symmetric(
                                horizontal: AppSpacing.md,
                                vertical: AppSpacing.sm,
                              ),
                            ),
                            child: Text(_posting ? '...' : tr('发布')),
                          ),
                        ],
                      ),
                    ],
                  ),
          ),
        ],
      ],
    );
  }

  Widget _buildConsensusList(BuildContext context, List<BlackboardPost> posts) {
    final ThemeData theme = Theme.of(context);
    final List<BlackboardPost> visible = _visibleConsensus(posts);
    final Widget toolbar = Padding(
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.sm,
        AppSpacing.sm,
        AppSpacing.sm,
        0,
      ),
      child: Column(
        children: <Widget>[
          TextField(
            key: const Key('consensus-search'),
            controller: _consensusSearch,
            onChanged: (_) => setState(() {}),
            decoration: InputDecoration(
              isDense: true,
              hintText: tr('搜索共识 (标题/内容/作者)'),
              prefixIcon: const Icon(Icons.search, size: 16),
            ),
          ),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: <Widget>[
                for (final (String, String) f in <(String, String)>[
                  ('all', tr('全部类别')),
                  ('fact', tr('只看共识')),
                  ('rule', tr('只看规范')),
                  ('handoff_note', tr('只看交接')),
                  ('pinned', tr('只看置顶')),
                ])
                  Padding(
                    padding: const EdgeInsets.only(right: AppSpacing.xs),
                    child: ChoiceChip(
                      key: Key('consensus-filter-${f.$1}'),
                      label: Text(f.$2),
                      selected: _consensusKind == f.$1,
                      onSelected: (_) =>
                          setState(() => _consensusKind = f.$1),
                    ),
                  ),
              ],
            ),
          ),
        ],
      ),
    );
    if (posts.isEmpty) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(AppSpacing.lg),
          child: Text(
            tr('暂无共识与进度记录。\n在下方发布后，所有成员与群聊小组均可对照查看。'),
            textAlign: TextAlign.center,
            style: theme.textTheme.labelMedium,
          ),
        ),
      );
    }
    return Column(
      children: <Widget>[
        toolbar,
        Expanded(
          child: visible.isEmpty
              ? Center(child: Text(tr('没有符合搜索/筛选的共识')))
              : ListView.separated(
                  padding: const EdgeInsets.all(AppSpacing.sm),
                  itemCount: visible.length + (_hasMore ? 1 : 0),
                  separatorBuilder: (_, __) =>
                      const SizedBox(height: AppSpacing.groupInner),
                  itemBuilder: (BuildContext context, int index) {
                    if (index >= visible.length) {
                      return OutlinedButton(
                        key: const Key('consensus-load-more'),
                        onPressed: _loadingMore ? null : _loadMore,
                        child: Text(_loadingMore ? tr('加载中…') : tr('加载更多')),
                      );
                    }
                    final BlackboardPost p = visible[index];
                    return InkWell(
                      key: Key('consensus-card-${p.postId}'),
                      onTap: () => _openConsensusDetail(p),
                      borderRadius: BorderRadius.circular(AppRadius.small),
                      child: Container(
                        // 置顶收高 (muse FAIL 整改 + AMD DeepSeek
                        // 建议): 置顶固定高 100, 只留置顶标/作者/
                        // 标题/一行关键内容, 不再高卡空着;
                        // 全文点开详情看。
                        height: p.pinned ? 100 : null,
                        clipBehavior:
                            p.pinned ? Clip.hardEdge : Clip.none,
                        padding: const EdgeInsets.symmetric(
                            horizontal: AppSpacing.sm, vertical: 6),
                        // 扁平 (#1): 共识行平铺实底, 去描边与半透明
                        // 卡片底; 置顶只留一层淡色调区分, 整行可点不变。
                        decoration: BoxDecoration(
                          borderRadius: BorderRadius.circular(AppRadius.small),
                          color: p.pinned
                              ? AppColors.accent.withValues(alpha: 0.08)
                              : Colors.transparent,
                        ),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          mainAxisSize: MainAxisSize.min,
                          children: <Widget>[
                            Row(
                              children: <Widget>[
                                Container(
                                  padding: const EdgeInsets.symmetric(
                                    horizontal: 6,
                                    vertical: 2,
                                  ),
                                  decoration: BoxDecoration(
                                    // 同心圆角 (#7): 内半径 = 外半径
                                    // (small) - 行内边距 (sm)。
                                    borderRadius: BorderRadius.circular(
                                        AppRadius.concentric(
                                            AppRadius.small, AppSpacing.sm)),
                                    color: AppColors.accent.withValues(
                                      alpha: 0.16,
                                    ),
                                  ),
                                  child: Text(
                                    p.pinned
                                        ? trf('置顶 · {0}', <Object?>[
                                            p.kindLabel,
                                          ])
                                        : p.kindLabel,
                                    style: theme.textTheme.labelSmall?.copyWith(
                                      color: AppColors.accent,
                                      fontWeight: FontWeight.w600,
                                    ),
                                  ),
                                ),
                                const SizedBox(width: AppSpacing.xs),
                                Expanded(
                                  child: Text(
                                    p.author == 'owner' ? tr('主人') : p.author,
                                    style: theme.textTheme.labelSmall,
                                    maxLines: 1,
                                    overflow: TextOverflow.ellipsis,
                                  ),
                                ),
                                IconButton(
                                  tooltip: p.pinned ? tr('取消置顶') : tr('置顶'),
                                  iconSize: 15,
                                  visualDensity: VisualDensity.compact,
                                  padding: EdgeInsets.zero,
                                  constraints: const BoxConstraints(
                                    minWidth: 24,
                                    minHeight: 24,
                                  ),
                                  onPressed: () => _togglePin(p),
                                  icon: Icon(
                                    p.pinned
                                        ? Icons.push_pin
                                        : Icons.push_pin_outlined,
                                    color: p.pinned ? AppColors.accent : null,
                                  ),
                                ),
                                IconButton(
                                  tooltip: tr('复制引用到当前对话'),
                                  iconSize: 15,
                                  visualDensity: VisualDensity.compact,
                                  padding: EdgeInsets.zero,
                                  constraints: const BoxConstraints(
                                    minWidth: 24,
                                    minHeight: 24,
                                  ),
                                  onPressed: () => _copyQuote(p),
                                  icon: const Icon(Icons.format_quote_outlined),
                                ),
                              ],
                            ),
                            if (p.title.isNotEmpty) ...<Widget>[
                              const SizedBox(height: AppSpacing.xs),
                              Text(
                                p.title,
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: theme.textTheme.bodyMedium?.copyWith(
                                  fontWeight: FontWeight.w600,
                                ),
                              ),
                            ],
                            const SizedBox(height: AppSpacing.xs),
                            SelectableText(
                              p.content,
                              style: theme.textTheme.bodySmall,
                              // 置顶只留一行关键指标, 非置顶上限
                              // 3 行, 行高收紧不留大片空白。
                              maxLines: p.pinned ? 1 : 3,
                            ),
                          ],
                        ),
                      ),
                    );
                  },
                ),
        ),
      ],
    );
  }

}

class _KindChip extends StatelessWidget {
  const _KindChip({
    required this.label,
    required this.selected,
    required this.onTap,
  });

  final String label;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    return InkWell(
      borderRadius: BorderRadius.circular(8),
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(8),
          color: selected
              ? AppColors.accent.withValues(alpha: 0.20)
              : Colors.transparent,
          border: Border.all(
            color: selected ? AppColors.accent : theme.dividerColor,
          ),
        ),
        child: Text(
          label,
          style: theme.textTheme.labelSmall?.copyWith(
            color: selected ? AppColors.accent : null,
            fontWeight: selected ? FontWeight.w600 : FontWeight.normal,
          ),
        ),
      ),
    );
  }
}
