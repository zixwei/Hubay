part of 'fleet_board_pane.dart';

/// 卡模板六字段区 (docs/card-template-spec.md, PR #517): 详情抽屉
/// 真界面展示指令/交付物/验收标准/不做/变更记录/结论绑定。
/// 旧卡明示无六字段, 残缺卡明示不完整 (fail-closed 口径),
/// 转述指令明示来源不冒充主人原话。
class FleetCardTemplateSection extends StatelessWidget {
  const FleetCardTemplateSection({super.key, required this.task});

  final FleetTask task;

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    Widget head(String s) => Padding(
          padding: const EdgeInsets.only(top: AppSpacing.sm),
          child: Text(s, style: theme.textTheme.titleSmall),
        );
    String pair(Map<String, dynamic> m, String k, String howLabel) {
      final String text = m['text'] is String ? m['text'] as String : '';
      final String how = m[k] is String ? m[k] as String : '';
      final String shown = text.trim().isEmpty ? tr('缺失') : text;
      return how.trim().isEmpty ? shown : '$shown ($howLabel: $how)';
    }

    String changeLine(Map<String, dynamic> c) {
      String s(String k) => c[k] is String ? c[k] as String : '';
      final List<String> meta = <String>[
        if (s('at').isNotEmpty) s('at'),
        if (s('by').isNotEmpty) s('by'),
        if (c['instruction_version'] is num)
          'v${(c['instruction_version'] as num).toInt()}',
      ];
      final String base =
          '· ${s('change')} (${tr('影响')}: ${s('impact')})';
      return meta.isEmpty ? base : '$base · ${meta.join(' · ')}';
    }

    if (task.isLegacyCard) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[head(tr('卡模板')), Text(tr('旧卡, 无六字段'))],
      );
    }
    return Column(
      key: const Key('fleet-card-template'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        head(tr('卡模板')),
        if (task.isPartialSixField)
          Text(tr('六字段不完整, 不能验收'),
              style: theme.textTheme.bodyMedium
                  ?.copyWith(color: theme.colorScheme.error)),
        head(tr('指令')),
        Text(task.instructionText),
        Text(
          task.instructionKind == 'original' &&
                  (task.instructionSource == 'user' ||
                      task.instructionSource == 'owner')
              ? trf('主人原话 · 指令 v{0}', <Object?>[task.instructionVersion])
              : task.instructionKind == 'relay' &&
                      task.instructionSource.trim().isNotEmpty
                  ? trf('转述自 {0} · 指令 v{1}', <Object?>[
                      task.instructionSource,
                      task.instructionVersion,
                    ])
                  : trf('指令来源不明 · 指令 v{0}',
                      <Object?>[task.instructionVersion]),
          style: theme.textTheme.bodySmall,
        ),
        head(tr('交付物')),
        for (final String d in task.deliverables) Text('· $d'),
        head(tr('验收标准')),
        for (final Map<String, dynamic> c in task.acceptanceCriteria)
          Text('· ${pair(c, 'check', tr('怎么验'))}'),
        head(tr('不做')),
        for (final Map<String, dynamic> n in task.nonGoals)
          Text('· ${pair(n, 'judge', tr('怎么判'))}'),
        head(tr('变更记录')),
        if (task.changeLog.isEmpty) Text(tr('无变更')),
        for (final Map<String, dynamic> c in task.changeLog)
          Text(changeLine(c)),
        head(tr('结论绑定')),
        if (task.conclusionVerdict == null)
          Text(tr('尚无结论'))
        else
          Text(trf('{0} · {1} · {2} · 指令 v{3}{4}', <Object?>[
            task.conclusionVerdict ?? '',
            task.conclusionBy ?? '-',
            task.conclusionHead ?? '',
            task.conclusionVersion ?? '-',
            task.conclusionStale ? tr(' · 已过期') : '',
          ])),
      ],
    );
  }
}

/// 待主人决定 Q 卡: 选项按钮/推荐/不可逆/到期默认倒计时/
/// escalated/default_executed 标齐; 不可逆先二次确认 (B4)。
class FleetQuestionCard extends StatelessWidget {
  const FleetQuestionCard({
    super.key,
    required this.question,
    required this.now,
    this.resolving = false,
    this.unsupported = false,
    this.onResolve,
  });

  final FleetQuestion question;
  final DateTime now;

  /// 提交中: 全部选项禁用加进度标, 同一 Q 只发一次在途请求。
  final bool resolving;
  final bool unsupported;
  final void Function(FleetQuestion question, String option)? onResolve;

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final FleetQuestion q = question;
    final List<String> marks = <String>[
      if (!q.reversible) tr('不可逆'),
      if (q.escalated) tr('已升级'),
      if (q.defaultExecuted) tr('已按默认执行'),
    ];
    String? defaultText;
    if (q.defaultOption != null && q.defaultAt != null) {
      final String label = q.options[q.defaultOption] ?? q.defaultOption!;
      final Duration left = q.defaultAt!.toUtc().difference(now.toUtc());
      defaultText = left > Duration.zero
          ? trf('到期默认: {0} ({1} 后)', <Object?>[
              label,
              fleetWaitingText(now, q.defaultAt!).replaceFirst(tr('已等 '), ''),
            ])
          : trf('到期默认: {0} (已到期)', <Object?>[label]);
    }
    return Card(
      margin: EdgeInsets.zero,
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text(q.text, style: theme.textTheme.titleMedium),
            if (marks.isNotEmpty)
              Text(marks.join(' · '),
                  style: theme.textTheme.bodySmall
                      ?.copyWith(color: theme.colorScheme.error)),
            if (defaultText != null)
              Text(defaultText, style: theme.textTheme.bodySmall),
            if (resolving)
              Row(children: <Widget>[
                const SizedBox(
                  width: 14,
                  height: 14,
                  child: CircularProgressIndicator(strokeWidth: 2),
                ),
                const SizedBox(width: AppSpacing.sm),
                Text(tr('提交中…')),
              ]),
            const SizedBox(height: AppSpacing.sm),
            Wrap(
              spacing: AppSpacing.sm,
              runSpacing: AppSpacing.sm,
              children: <Widget>[
                for (final MapEntry<String, String> option in q.options.entries)
                  FilledButton.tonal(
                    style: AppColors.tonalButtonStyle(context),
                    onPressed: (resolving || unsupported || onResolve == null)
                        ? null
                        : () => _pick(context, option),
                    child: Text(
                      q.recommendation == option.key
                          ? trf('{0} (推荐)', <Object?>[
                              option.value.isEmpty ? option.key : option.value
                            ])
                          : (option.value.isEmpty ? option.key : option.value),
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _pick(
      BuildContext context, MapEntry<String, String> option) async {
    if (!question.reversible) {
      final bool? ok = await showDialog<bool>(
        context: context,
        builder: (BuildContext dialogContext) => AlertDialog(
          title: Text(tr('确认决定')),
          content: Text(trf('选择「{0}」。不可逆, 提交后不能改。', <Object?>[
            option.value.isEmpty ? option.key : option.value,
          ])),
          actions: <Widget>[
            TextButton(
              onPressed: () => Navigator.pop(dialogContext, false),
              child: Text(tr('取消')),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(dialogContext, true),
              child: Text(tr('确认提交')),
            ),
          ],
        ),
      );
      if (ok != true) return;
    }
    onResolve?.call(question, option.key);
  }
}
