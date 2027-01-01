part of 'skillpedia_page.dart';


/// Skillpedia 技能库, 内嵌在 Hubay 里 (主人 2026-12-12: 不是丝滑接入,
/// 是内嵌)。搜技能、看列表、点开看全文全在本页完成, 不跳网站;
/// 数据走 Hub 已有 GET /skills/status|search|{slug} (X-API-Key 自动带)。
class SkillpediaPage extends ConsumerStatefulWidget {
  const SkillpediaPage({super.key, this.visitGeneration = 0});

  /// 顶层导航 visit 代际 (壳层切回本页时 +1): 保活后切回靠
  /// didUpdateWidget 察觉代际变化静默重拉, 不转圈不丢 State。
  final int visitGeneration;

  @override
  ConsumerState<SkillpediaPage> createState() => _SkillpediaPageState();
}

class _SkillpediaPageState extends ConsumerState<SkillpediaPage> {
  final TextEditingController _queryController = TextEditingController();
  final TextEditingController _categoryController = TextEditingController();

  bool _loading = true;
  bool _searching = false;
  String? _error;
  SkillIndexStatus? _status;
  List<SkillEntry> _results = const <SkillEntry>[];
  int _total = 0;
  bool _searched = false;
  bool _refreshing = false;
  String? _refreshNote;

  /// 自动推荐勾选 (默认不勾选): 勾选后派单时平台自动搜 Skillpedia
  /// 把技能推荐给被指令的 agent, 危险技能带警告标注; 不勾选不推荐。
  int _limit = 30;
  String _sortMode = 'score';
  bool _autoRecommend = false;
  bool _autoRecommendSaving = false;

  /// 搜索竞态: 只认最后一次请求的结果, 慢的旧请求回来不覆盖新结果。
  int _requestSeq = 0;

  @override
  void initState() {
    super.initState();
    unawaited(_load());
  }

  @override
  void didUpdateWidget(SkillpediaPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.visitGeneration != widget.visitGeneration) {
      unawaited(_load(silent: true));
    }
  }

  @override
  void dispose() {
    _queryController.dispose();
    _categoryController.dispose();
    super.dispose();
  }

  /// 先拿状态 (共几个技能 / 是不是旧清单), 再搜一页默认列表。
  /// 状态拉不到不挡搜索: 搜索响应里也带 index 状态, 以它兜底。
  Future<void> _load({bool silent = false}) async {
    final int seq = ++_requestSeq;
    if (!silent) {
      setState(() {
        _loading = true;
        _error = null;
      });
    }
    SkillIndexStatus? status;
    try {
      status = await ref.read(apiClientProvider).getSkillpediaStatus();
    } catch (_) {
      status = null; // 下面搜索成功会补上状态; 都失败才报错。
    }
    if (!mounted || seq != _requestSeq) return;
    if (status != null) setState(() => _status = status);
    unawaited(_loadAutoRecommend());
    await _search(seq: seq, firstLoad: true, silent: silent);
    // 打开页面自动查新: 后台条件请求, 有新清单再悄悄刷新列表,
    // 不打断正在看的搜索结果。
    unawaited(_checkForUpdates());
  }

  Future<void> _loadAutoRecommend() async {
    try {
      final bool enabled =
          await ref.read(apiClientProvider).getAutoRecommend();
      if (mounted) setState(() => _autoRecommend = enabled);
    } catch (_) {
      // 拉不到就按默认不勾选显示, 不挡搜技能。
    }
  }

  Future<void> _setAutoRecommend(bool value) async {
    if (_autoRecommendSaving) return;
    setState(() {
      _autoRecommend = value;
      _autoRecommendSaving = true;
    });
    try {
      final bool saved =
          await ref.read(apiClientProvider).setAutoRecommend(value);
      if (mounted) setState(() => _autoRecommend = saved);
    } catch (_) {
      if (mounted) {
        setState(() => _autoRecommend = !value);
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(tr('自动推荐设置没保存上, 请重试。'))),
        );
      }
    } finally {
      if (mounted) setState(() => _autoRecommendSaving = false);
    }
  }

  Future<void> _checkForUpdates() async {
    if (_refreshing) return;
    setState(() => _refreshing = true);
    try {
      final SkillIndexStatus status = await ref
          .read(apiClientProvider)
          .getSkillpediaStatus(check: true);
      if (!mounted) return;
      setState(() {
        _status = status;
        _refreshNote = status.stale
            ? tr('查新失败, 先用旧清单, 能正常搜和看。稍后点刷新再试。')
            : null;
      });
      if (status.updated) {
        await _search();
        if (mounted) setState(() => _status = status);
      }
    } catch (_) {
      if (!mounted) return;
      setState(() => _refreshNote = tr('查新失败, 先用旧清单, 能正常搜和看。'));
    } finally {
      if (mounted) setState(() => _refreshing = false);
    }
  }

  Future<void> _manualRefresh() async {
    if (_refreshing) return;
    setState(() {
      _refreshing = true;
      _refreshNote = null;
    });
    try {
      final SkillIndexStatus status = await ref
          .read(apiClientProvider)
          .refreshSkillpedia();
      if (!mounted) return;
      setState(() {
        _status = status;
        _refreshNote = status.stale
            ? tr('刷新失败, 先用旧清单, 能正常搜和看。稍后再试。')
            : (status.updated ? tr('已更新到最新清单。') : tr('已经是最新清单。'));
      });
      await _search();
      if (mounted) setState(() => _status = status);
    } catch (_) {
      if (!mounted) return;
      setState(() => _refreshNote = tr('刷新失败, 先用旧清单, 能正常搜和看。'));
    } finally {
      if (mounted) setState(() => _refreshing = false);
    }
  }

  Future<void> _search(
      {int? seq, bool firstLoad = false, bool silent = false}) async {
    final int mySeq = seq ?? ++_requestSeq;
    if (!firstLoad) {
      setState(() {
        _searching = true;
        _error = null;
      });
    }
    try {
      final SkillSearchResult result = await ref
          .read(apiClientProvider)
          .searchSkills(
            query: _queryController.text,
            category: _categoryController.text,
            limit: _limit,
          );
      if (!mounted || mySeq != _requestSeq) return;
      setState(() {
        _results = result.results;
        _total = result.total;
        _status = result.index;
        _searched = true;
        _loading = false;
        _searching = false;
        _error = null;
      });
    } catch (e) {
      if (!mounted || mySeq != _requestSeq) return;
      setState(() {
        _loading = false;
        _searching = false;
        // 静默重拉失败保留旧结果 (含空结果成功态), 不进错误屏。
        if (!silent || !_searched) _error = skillpediaErrorText(e);
      });
    }
  }

  void _clear() {
    _queryController.clear();
    _categoryController.clear();
    unawaited(_search());
  }

  void _pickCategory(String category) {
    _categoryController.text = category;
    unawaited(_search());
  }

  void _openSkill(SkillEntry entry) {
    unawaited(
      Navigator.of(context).push(
        MaterialPageRoute<void>(
          builder: (BuildContext context) => SkillDetailPage(entry: entry),
        ),
      ),
    );
  }

  List<SkillEntry> get _sortedResults {
    final List<SkillEntry> out = List<SkillEntry>.of(_results);
    switch (_sortMode) {
      case 'stars':
        out.sort((a, b) => (b.stars ?? -1).compareTo(a.stars ?? -1));
      case 'name':
        out.sort((a, b) => a.displayName.compareTo(b.displayName));
      default:
        out.sort((a, b) => (b.score ?? 0).compareTo(a.score ?? 0));
    }
    return out;
  }

  Future<void> _showInstalled() async {
    try {
      final List<SkillInstallRecord> installs =
          await ref.read(apiClientProvider).listInstalledSkills();
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        builder: (BuildContext ctx) => AlertDialog(
          title: Text(trf('已装清单 ({0})', <Object?>[installs.length])),
          content: SizedBox(
            width: 520,
            child: installs.isEmpty
                ? Text(tr('还没有已装技能'))
                : SingleChildScrollView(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: <Widget>[
                        for (final SkillInstallRecord r in installs)
                          ListTile(
                            title: Text(r.slug),
                            subtitle: Text(r.agentId),
                            trailing: TextButton(
                              onPressed: () async {
                                Navigator.of(ctx).pop();
                                try {
                                  final int removed = await ref
                                      .read(apiClientProvider)
                                      .uninstallSkill(r.slug,
                                          agentId: r.agentId);
                                  if (mounted) {
                                    ScaffoldMessenger.of(context)
                                        .showSnackBar(SnackBar(
                                            content: Text(trf(
                                                '已卸载 {0} 条安装记录',
                                                <Object?>[removed]))));
                                  }
                                } catch (e) {
                                  if (mounted) {
                                    ScaffoldMessenger.of(context)
                                        .showSnackBar(SnackBar(
                                            content: Text(
                                                skillpediaErrorText(e))));
                                  }
                                }
                              },
                              child: Text(tr('卸载')),
                            ),
                          ),
                      ],
                    ),
                  ),
          ),
          actions: <Widget>[
            TextButton(
                onPressed: () => Navigator.of(ctx).pop(),
                child: Text(tr('关闭'))),
          ],
        ),
      );
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text(skillpediaErrorText(e))));
      }
    }
  }

  List<String> get _knownCategories {
    final Set<String> seen = <String>{};
    for (final SkillEntry e in _results) {
      if (e.category.isNotEmpty) seen.add(e.category);
    }
    return seen.toList()..sort();
  }

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    return ContentColumn(
      padding: PageHeader.pagePadding,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          PageHeader(
            title: 'Skillpedia',
            subtitle: tr('不用跳网站, 在 Hubay 里直接搜技能、看星标和风险、点开看全文、一键装到全舰队。'),
            actions: <Widget>[
              OutlinedButton.icon(
                onPressed: _showInstalled,
                icon: const Icon(Icons.inventory_2_outlined),
                label: Text(tr('已装清单')),
              ),
              IconButton(
                tooltip: tr('刷新清单'),
                onPressed: _loading || _refreshing
                    ? null
                    : () => _manualRefresh(),
                icon: _refreshing
                    ? const SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : const Icon(Icons.refresh),
              ),
            ],
          ),
          if (_status != null) ...<Widget>[
            const SizedBox(height: AppSpacing.xs),
            Text(
              skillpediaStatusText(_status!),
              style: theme.textTheme.bodySmall,
            ),
          ],
          const SizedBox(height: AppSpacing.xs),
          Text(skillStarsNotice, style: theme.textTheme.bodySmall),
          CheckboxListTile(
            contentPadding: EdgeInsets.zero,
            controlAffinity: ListTileControlAffinity.leading,
            value: _autoRecommend,
            onChanged: _autoRecommendSaving
                ? null
                : (bool? value) => _setAutoRecommend(value ?? false),
            title: Text(tr('自动推荐技能')),
            subtitle: Text(tr(
                '勾选后, 你在 Hubay 发指令时平台会自动搜索技能并推荐给被指令的 agent; 危险技能会带警告标注, 安装仍要你确认风险。不勾选则不自动推荐。')),
          ),
          if (_refreshNote != null) ...<Widget>[
            const SizedBox(height: AppSpacing.xs),
            Text(_refreshNote!, style: theme.textTheme.bodySmall),
          ],
          if (_status?.stale == true) ...<Widget>[
            const SizedBox(height: AppSpacing.sm),
            _StaleBanner(
              text:
                  tr('现在看的是旧清单: 新的暂时拉不到, 内容可能不是最新。') +
                  tr('不影响搜和看, 稍后点右上角刷新再试。'),
            ),
          ],
          const SizedBox(height: AppSpacing.md),
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Expanded(
                flex: 3,
                child: TextField(
                  controller: _queryController,
                  decoration: InputDecoration(
                    labelText: tr('关键词'),
                    hintText: tr('比如: 视频、期权、ffmpeg'),
                    prefixIcon: Icon(Icons.search),
                  ),
                  textInputAction: TextInputAction.search,
                  onSubmitted: (_) => _search(),
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              Expanded(
                flex: 2,
                child: TextField(
                  controller: _categoryController,
                  decoration: InputDecoration(
                    labelText: tr('分类 (不填 = 全部)'),
                    hintText: tr('比如: video'),
                  ),
                  textInputAction: TextInputAction.search,
                  onSubmitted: (_) => _search(),
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              FilledButton(
                onPressed: _searching ? null : () => _search(),
                child: _searching
                    ? const SizedBox(
                        width: 16,
                        height: 16,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : Text(tr('搜索')),
              ),
              const SizedBox(width: AppSpacing.sm),
              TextButton(
                onPressed: _searching ? null : _clear,
                child: Text(tr('清空')),
              ),
              DropdownButton<String>(
                value: _sortMode,
                items: <DropdownMenuItem<String>>[
                  DropdownMenuItem(value: 'score', child: Text(tr('相关度'))),
                  DropdownMenuItem(value: 'stars', child: Text(tr('星标'))),
                  DropdownMenuItem(value: 'name', child: Text(tr('名称'))),
                ],
                onChanged: (String? v) =>
                    setState(() => _sortMode = v ?? 'score'),
              ),
            ],
          ),
          if (_knownCategories.isNotEmpty) ...<Widget>[
            const SizedBox(height: AppSpacing.sm),
            Wrap(
              spacing: AppSpacing.sm,
              runSpacing: AppSpacing.xs,
              children: <Widget>[
                for (final String category in _knownCategories)
                  ActionChip(
                    label: Text(category),
                    onPressed: () => _pickCategory(category),
                  ),
              ],
            ),
          ],
          const SizedBox(height: AppSpacing.md),
          Expanded(child: _buildBody(theme)),
        ],
      ),
    );
  }

  Widget _buildBody(ThemeData theme) {
    if (_loading) {
      return Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            CircularProgressIndicator(),
            SizedBox(height: AppSpacing.md),
            Text(tr('正在打开技能库, 第一次可能要等一会儿...')),
          ],
        ),
      );
    }
    if (_error != null && _results.isEmpty) {
      return Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            const Icon(Icons.cloud_off_outlined, size: 40),
            const SizedBox(height: AppSpacing.md),
            Text(_error!, textAlign: TextAlign.center),
            const SizedBox(height: AppSpacing.md),
            FilledButton(onPressed: () => _load(), child: Text(tr('重试'))),
          ],
        ),
      );
    }
    if (_searched && _results.isEmpty) {
      return Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            Icon(Icons.search_off_outlined, size: 40),
            SizedBox(height: AppSpacing.md),
            Text(tr('没找到这样的技能。换个关键词, 或把分类清空再搜。'), textAlign: TextAlign.center),
          ],
        ),
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        if (_error != null) ...<Widget>[
          Text(_error!, style: TextStyle(color: theme.colorScheme.error)),
          Text(tr('下面显示的是上次搜到的结果。')),
          const SizedBox(height: AppSpacing.sm),
        ],
        Text(
          trf('找到 {0} 个技能, 下面显示 {1} 个, 点开看全文。', <Object?>[_total, _results.length]),
          style: theme.textTheme.bodySmall,
        ),
        const SizedBox(height: AppSpacing.sm),
        Expanded(
          child: ListView.builder(
            itemCount: _sortedResults.length + (_results.length < _total && _limit < 100 ? 1 : 0),
            itemBuilder: (BuildContext context, int i) {
              if (i >= _sortedResults.length) {
                return Center(
                  child: OutlinedButton(
                    onPressed: () {
                      setState(() => _limit = (_limit + 30).clamp(1, 100));
                      _search();
                    },
                    child: Text(tr('加载更多')),
                  ),
                );
              }
              final SkillEntry entry = _sortedResults[i];
              return Card(
                margin: const EdgeInsets.only(bottom: AppSpacing.sm),
                child: ListTile(
                  title: Text(
                    entry.displayName,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                  subtitle: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      if (entry.description.isNotEmpty)
                        Text(
                          entry.description,
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                        ),
                      const SizedBox(height: AppSpacing.xs),
                      Text(
                        <String>[
                          if (entry.category.isNotEmpty) entry.category,
                          entry.slug,
                          if (entry.tags.isNotEmpty)
                            entry.tags.take(4).join(' / '),
                        ].join(' · '),
                        style: theme.textTheme.bodySmall,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                      const SizedBox(height: AppSpacing.xs),
                      Row(
                        children: <Widget>[
                          Icon(
                            Icons.star_outline,
                            size: 14,
                            color: theme.colorScheme.onSurfaceVariant,
                          ),
                          const SizedBox(width: 2),
                          Text(
                            skillStarsText(entry),
                            style: theme.textTheme.bodySmall,
                          ),
                          const SizedBox(width: AppSpacing.sm),
                          Icon(
                            entry.dangerous
                                ? Icons.warning_amber_outlined
                                : Icons.shield_outlined,
                            size: 14,
                            color: entry.dangerous
                                ? theme.colorScheme.error
                                : theme.colorScheme.onSurfaceVariant,
                          ),
                          const SizedBox(width: 2),
                          Text(
                            skillRiskText(entry),
                            style: theme.textTheme.bodySmall?.copyWith(
                              color: entry.dangerous
                                  ? theme.colorScheme.error
                                  : null,
                              fontWeight:
                                  entry.dangerous ? FontWeight.w600 : null,
                            ),
                          ),
                        ],
                      ),
                    ],
                  ),
                  trailing: Row(mainAxisSize: MainAxisSize.min, children: <Widget>[
                    IconButton(
                      tooltip: tr('复制 slug'),
                      onPressed: () async {
                        await Clipboard.setData(
                            ClipboardData(text: entry.slug));
                        if (mounted) {
                          ScaffoldMessenger.of(context).showSnackBar(
                              SnackBar(content: Text(tr('已复制 slug'))));
                        }
                      },
                      icon: const Icon(Icons.copy_outlined, size: 18),
                    ),
                    const Icon(Icons.chevron_right),
                  ]),
                  onTap: () => _openSkill(entry),
                ),
              );
            },
          ),
        ),
      ],
    );
  }
}

/// 旧清单 / 旧全文的提醒条: 说清后果, 不说 stale 术语。
