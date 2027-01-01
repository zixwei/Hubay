part of 'skillpedia_page.dart';

class _StaleBanner extends StatelessWidget {
  const _StaleBanner({required this.text});

  final String text;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(AppSpacing.sm),
      decoration: BoxDecoration(
        color: AppColors.statusAmber.withValues(alpha: 0.15),
        borderRadius: BorderRadius.circular(AppRadius.md),
        border: Border.all(color: AppColors.statusAmber),
      ),
      child: Row(
        children: <Widget>[
          const Icon(Icons.history, color: AppColors.statusAmber),
          const SizedBox(width: AppSpacing.sm),
          Expanded(child: Text(text)),
        ],
      ),
    );
  }
}

/// 技能全文页 (程序内打开, 不跳网站): GET /skills/{slug}。
/// 全文只当资料显示, 不执行其中任何内容。
class SkillDetailPage extends ConsumerStatefulWidget {
  const SkillDetailPage({super.key, required this.entry});

  final SkillEntry entry;

  @override
  ConsumerState<SkillDetailPage> createState() => _SkillDetailPageState();
}

class _SkillDetailPageState extends ConsumerState<SkillDetailPage> {
  bool _loading = true;
  String? _error;
  SkillDetail? _detail;
  bool _installing = false;
  String? _installNote;
  int? _installedAgents;

  @override
  void initState() {
    super.initState();
    unawaited(_load());
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final SkillDetail detail = await ref
          .read(apiClientProvider)
          .getSkill(widget.entry.slug);
      if (!mounted) return;
      setState(() {
        _detail = detail;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _error = skillpediaErrorText(e);
      });
    }
  }

  /// 一键装到全舰队: 先弹确认 (星标口径 + 风险分级), 危险等级
  /// 必须勾选「我看过风险」才放行, 与 Hub 的 acknowledge_risk 对应;
  /// Hub 仍会 409 拦截未确认的危险技能, 界面不绕过。
  Future<void> _installToFleet() async {
    final SkillEntry entry = _detail?.skill ?? widget.entry;
    bool ack = false;
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext context) {
        return StatefulBuilder(
          builder: (BuildContext context, StateSetter setLocal) {
            return AlertDialog(
              title: Text(trf('装到全舰队: {0}', <Object?>[entry.displayName])),
              content: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Text('${skillStarsText(entry)} · ${skillRiskText(entry)}'),
                  const SizedBox(height: AppSpacing.sm),
                  Text(skillStarsNotice),
                  const SizedBox(height: AppSpacing.sm),
                  Text(tr('装好后每个 agent 同步一次就能用 (一处配置全舰队生效)。')),
                  if (entry.dangerous) ...<Widget>[
                    const SizedBox(height: AppSpacing.sm),
                    Text(
                      tr('这是危险等级技能, 默认拦截。确认你看过全文和风险, 再勾选放行。'),
                      style: TextStyle(
                        color: Theme.of(context).colorScheme.error,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                    CheckboxListTile(
                      contentPadding: EdgeInsets.zero,
                      controlAffinity: ListTileControlAffinity.leading,
                      value: ack,
                      onChanged: (bool? v) =>
                          setLocal(() => ack = v ?? false),
                      title: Text(tr('我看过风险, 仍然安装')),
                    ),
                  ],
                ],
              ),
              actions: <Widget>[
                TextButton(
                  onPressed: () => Navigator.of(context).pop(false),
                  child: Text(tr('取消')),
                ),
                FilledButton(
                  onPressed: entry.dangerous && !ack
                      ? null
                      : () => Navigator.of(context).pop(true),
                  child: Text(tr('装到全舰队')),
                ),
              ],
            );
          },
        );
      },
    );
    if (confirmed != true || !mounted) return;
    setState(() {
      _installing = true;
      _installNote = null;
    });
    try {
      final List<SkillInstallRecord> installs = await ref
          .read(apiClientProvider)
          .installSkill(
            entry.slug,
            allAgents: true,
            acknowledgeRisk: entry.dangerous && ack,
          );
      if (!mounted) return;
      setState(() {
        _installedAgents = installs.length;
        _installNote = trf(
          '已装到 {0} 个 agent, 他们同步一次就能用。',
          <Object?>[installs.length],
        );
      });
    } catch (e) {
      if (!mounted) return;
      setState(() => _installNote = skillpediaErrorText(e));
    } finally {
      if (mounted) setState(() => _installing = false);
    }
  }

  Future<void> _uninstall() async {
    setState(() => _installing = true);
    try {
      final int removed = await ref
          .read(apiClientProvider)
          .uninstallSkill(widget.entry.slug);
      if (mounted) {
        setState(() {
          _installedAgents = null;
          _installNote =
              trf('已卸载 {0} 条安装记录。', <Object?>[removed]);
        });
      }
    } catch (e) {
      if (mounted) setState(() => _installNote = skillpediaErrorText(e));
    } finally {
      if (mounted) setState(() => _installing = false);
    }
  }

  Future<void> _installToAgent() async {
    final TextEditingController ctl = TextEditingController();
    final String? agentId = await showDialog<String>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(tr('按 agent 装')),
        content: TextField(
          controller: ctl,
          autofocus: true,
          decoration: InputDecoration(labelText: tr('agent_id')),
        ),
        actions: <Widget>[
          TextButton(
              onPressed: () => Navigator.of(ctx).pop(),
              child: Text(tr('取消'))),
          FilledButton(
              onPressed: () => Navigator.of(ctx).pop(ctl.text.trim()),
              child: Text(tr('安装'))),
        ],
      ),
    );
    if (agentId == null || agentId.isEmpty || !mounted) return;
    final SkillEntry entry = _detail?.skill ?? widget.entry;
    setState(() => _installing = true);
    try {
      final List<SkillInstallRecord> installs = await ref
          .read(apiClientProvider)
          .installSkill(entry.slug,
              agentId: agentId);
      if (mounted) {
        setState(() => _installNote =
            trf('已装到 {0} ({1} 条)。', <Object?>[agentId, installs.length]));
      }
    } catch (e) {
      if (mounted) setState(() => _installNote = skillpediaErrorText(e));
    } finally {
      if (mounted) setState(() => _installing = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final SkillDetail? detail = _detail;
    return Scaffold(
      body: Column(
        children: <Widget>[
          AppTopBar(
            pageTitle: widget.entry.displayName,
            leading: IconButton(
              tooltip: tr('返回'),
              icon: const Icon(Icons.arrow_back, size: 18),
              onPressed: () => Navigator.of(context).maybePop(),
            ),
          ),
          Expanded(
            child: _loading
                ? Center(
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: <Widget>[
                        CircularProgressIndicator(),
                        SizedBox(height: AppSpacing.md),
                        Text(tr('正在打开这个技能的全文...')),
                      ],
                    ),
                  )
                : _error != null
                ? Center(
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: <Widget>[
                        const Icon(Icons.cloud_off_outlined, size: 40),
                        const SizedBox(height: AppSpacing.md),
                        Text(_error!, textAlign: TextAlign.center),
                        const SizedBox(height: AppSpacing.md),
                        FilledButton(
                          onPressed: () => _load(),
                          child: Text(tr('重试')),
                        ),
                      ],
                    ),
                  )
                : SingleChildScrollView(
                    padding: const EdgeInsets.all(AppSpacing.md),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: <Widget>[
                        Text(
                          <String>[
                            if (widget.entry.category.isNotEmpty)
                              widget.entry.category,
                            widget.entry.slug,
                          ].join(' · '),
                          style: theme.textTheme.bodySmall,
                        ),
                        if (detail?.stale == true ||
                            detail?.index.stale == true) ...<Widget>[
                          const SizedBox(height: AppSpacing.sm),
                          _StaleBanner(
                            text:
                                tr('现在看的是上次存好的旧版本: 新的暂时拉不到, ') +
                                tr('内容可能不是最新。稍后回来再打开一次。'),
                          ),
                        ],
                        if (detail != null &&
                            detail.notice.isNotEmpty) ...<Widget>[
                          const SizedBox(height: AppSpacing.sm),
                          Text(detail.notice, style: theme.textTheme.bodySmall),
                        ],
                        const SizedBox(height: AppSpacing.sm),
                        Text(
                          '${skillStarsText(detail?.skill ?? widget.entry)} · '
                          '${skillRiskText(detail?.skill ?? widget.entry)}',
                          style: theme.textTheme.bodyMedium?.copyWith(
                            color: (detail?.skill ?? widget.entry).dangerous
                                ? theme.colorScheme.error
                                : null,
                            fontWeight:
                                (detail?.skill ?? widget.entry).dangerous
                                    ? FontWeight.w600
                                    : null,
                          ),
                        ),
                        const SizedBox(height: AppSpacing.xs),
                        Text(skillStarsNotice,
                            style: theme.textTheme.bodySmall),
                        const SizedBox(height: AppSpacing.sm),
                        Wrap(spacing: AppSpacing.sm, children: <Widget>[
                          OutlinedButton.icon(
                            onPressed: _loading ? null : _load,
                            icon: const Icon(Icons.refresh),
                            label: Text(tr('刷新详情')),
                          ),
                          OutlinedButton.icon(
                            onPressed: () async {
                              await Clipboard.setData(ClipboardData(
                                  text: widget.entry.slug));
                              if (mounted) {
                                ScaffoldMessenger.of(context).showSnackBar(
                                    SnackBar(
                                        content: Text(tr('已复制 slug'))));
                              }
                            },
                            icon: const Icon(Icons.copy_outlined),
                            label: Text(tr('复制 slug/分享')),
                          ),
                          OutlinedButton.icon(
                            onPressed: _installing ? null : _uninstall,
                            icon: const Icon(Icons.delete_outline),
                            label: Text(tr('卸载 (全舰队)')),
                          ),
                          OutlinedButton.icon(
                            onPressed:
                                _installing ? null : _installToAgent,
                            icon: const Icon(Icons.person_outline),
                            label: Text(tr('按 agent 装')),
                          ),
                        ]),
                        const SizedBox(height: AppSpacing.sm),
                        Row(
                          children: <Widget>[
                            FilledButton.icon(
                              onPressed:
                                  _installing ? null : _installToFleet,
                              icon: _installing
                                  ? const SizedBox(
                                      width: 16,
                                      height: 16,
                                      child: CircularProgressIndicator(
                                          strokeWidth: 2),
                                    )
                                  : const Icon(Icons.download_outlined),
                              label: Text(_installedAgents == null
                                  ? tr('一键装到全舰队')
                                  : tr('已装, 再装一次更新')),
                            ),
                            if (_installNote != null) ...<Widget>[
                              const SizedBox(width: AppSpacing.sm),
                              Expanded(child: Text(_installNote!)),
                            ],
                          ],
                        ),
                        const SizedBox(height: AppSpacing.md),
                        if (detail == null || detail.content.trim().isEmpty)
                          Text(tr('这个技能暂时没有全文内容, 回列表看别的技能。'))
                        else
                          MarkdownView(markdown: detail.content),
                      ],
                    ),
                  ),
          ),
        ],
      ),
    );
  }
}
