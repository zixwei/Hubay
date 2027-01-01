part of 'tasks_page.dart';

mixin _TasksPageQuestionsMixin on _TasksPageStateCore {
  /// 待主人决定选项的禁用原因 (null=可操作): 条件逐项明示,
  /// 不只灰掉按钮。stale 时先刷新再决议, 防按旧板答已变的问题。
  String? _questionBlockReason(FleetQuestion q) {
    if (_resolvingQuestionIds.contains(q.questionId)) {
      return tr('提交中, 请稍候');
    }
    if (_resolveUnsupported) {
      return tr('当前 Hub 不支持决议接口, 请升级 Hub 后再决定');
    }
    if (q.defaultExecuted) return tr('已按默认执行, 不能再改');
    if (q.expiresAt != null && q.expiresAt!.isBefore(_clock.now())) {
      return tr('决议已过期, 请刷新确认最新状态');
    }
    if (_fleetStale || _fleetRetainedFields.contains('questions')) {
      return tr('数据可能已过期, 请先重试刷新再决定');
    }
    if (q.options.isEmpty) return tr('该决议没有可选项, 请联系提出者补齐');
    return null;
  }

  Future<void> _pickQuestionOption(
      FleetQuestion q, MapEntry<String, String> option) async {
    if (!q.reversible) {
      final bool? ok = await showDialog<bool>(
        context: context,
        builder: (BuildContext ctx) => AlertDialog(
          title: Text(tr('确认决定')),
          content: Text(trf('选择「{0}」。不可逆, 提交后不能改。',
              <Object?>[option.value.isEmpty ? option.key : option.value])),
          actions: <Widget>[
            TextButton(
                onPressed: () => Navigator.pop(ctx, false),
                child: Text(tr('取消'))),
            FilledButton(
                onPressed: () => Navigator.pop(ctx, true),
                child: Text(tr('确认提交'))),
          ],
        ),
      );
      if (ok != true || !mounted) return;
    }
    await _resolveQuestion(q, option.key);
  }

  /// 待主人决定 (人看区置顶): 选项可直接操作; 被条件禁用时
  /// 同行给原因 + 可执行的下一步 (刷新/升级提示)。
  Widget _buildOwnerQuestions() {
    final List<FleetQuestion> questions =
        _fleet.questions.where(isOwnerQuestion).toList();
    if (questions.isEmpty && !_resolveUnsupported) {
      return const SizedBox.shrink();
    }
    final ThemeData theme = Theme.of(context);
    return Card(
      key: const Key('owner-questions'),
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.sm),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Row(children: <Widget>[
              Expanded(
                child: Text(trf('待主人决定 ({0})', <Object?>[questions.length]),
                    style: theme.textTheme.titleSmall),
              ),
              TextButton.icon(
                key: const Key('owner-questions-refresh'),
                onPressed: _fleetRefreshing ? null : _retryRefresh,
                icon: const Icon(Icons.refresh, size: 16),
                label: Text(_fleetRefreshing ? tr('刷新中…') : tr('刷新')),
              ),
            ]),
            if (_resolveUnsupported && questions.isEmpty)
              Text(tr('当前 Hub 不支持决议接口, 请升级 Hub 后再决定'),
                  style: theme.textTheme.bodySmall),
            for (final FleetQuestion q in questions) ...<Widget>[
              // 扁平 (#1/#2): 去分割线, 靠组间间距分组。
              const SizedBox(height: AppSpacing.groupGap),
              Text(q.text, style: theme.textTheme.bodyMedium),
              if (!q.reversible || q.escalated)
                Text(
                  <String>[
                    if (!q.reversible) tr('不可逆'),
                    if (q.escalated) tr('已升级'),
                  ].join(' · '),
                  style: theme.textTheme.bodySmall
                      ?.copyWith(color: theme.colorScheme.error),
                ),
              const SizedBox(height: AppSpacing.xs),
              Builder(builder: (BuildContext ctx) {
                final String? block = _questionBlockReason(q);
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Wrap(
                      spacing: AppSpacing.sm,
                      runSpacing: AppSpacing.sm,
                      children: <Widget>[
                        for (final MapEntry<String, String> option
                            in q.options.entries)
                          FilledButton.tonal(
                            key: Key(
                                'owner-question-${q.questionId}-${option.key}'),
                            onPressed: block != null
                                ? null
                                : () => _pickQuestionOption(q, option),
                            child: Text(q.recommendation == option.key
                                ? trf('{0} (推荐)', <Object?>[
                                    option.value.isEmpty
                                        ? option.key
                                        : option.value
                                  ])
                                : (option.value.isEmpty
                                    ? option.key
                                    : option.value)),
                          ),
                      ],
                    ),
                    if (block != null)
                      Padding(
                        padding: const EdgeInsets.only(top: AppSpacing.xs),
                        child: Row(children: <Widget>[
                          Expanded(
                            child: Text(block,
                                key: Key(
                                    'owner-question-block-${q.questionId}'),
                                style: theme.textTheme.bodySmall?.copyWith(
                                    color: AppColors.statusAmber)),
                          ),
                          if (_fleetStale ||
                              _fleetRetainedFields.contains('questions'))
                            TextButton(
                              key: Key(
                                  'owner-question-retry-${q.questionId}'),
                              onPressed:
                                  _fleetRefreshing ? null : _retryRefresh,
                              child: Text(tr('重试刷新')),
                            ),
                        ]),
                      ),
                  ],
                );
              }),
            ],
          ],
        ),
      ),
    );
  }
}
