part of 'group_chat_pane.dart';

/// 群聊本地乐观气泡 (#pbluyv): 与服务端 message 气泡同形, 多一行状态;
/// 回声对账后撤下, 失败留气泡点重试 (同 client key)。
class _GroupLocalSendBubble extends StatelessWidget {
  const _GroupLocalSendBubble({
    super.key,
    required this.local,
    required this.nameOf,
    required this.onRetry,
  });

  final GroupLocalSend local;
  final String Function(String agentId) nameOf;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final bool failed = local.state == LocalSendState.failed;
    final String status = switch (local.state) {
      LocalSendState.sending => tr('发送中…'),
      LocalSendState.sent => tr('已发送'),
      LocalSendState.failed =>
        trf('发送失败: {0}', <Object?>[local.error ?? tr('请重试')]),
    };
    return Align(
      alignment: Alignment.centerRight,
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: AppLayout.bubbleMaxWidth),
        child: ChatBubbleRow(
          isOwn: true,
          child: Container(
            margin: const EdgeInsets.only(bottom: AppSpacing.sm),
            padding: const EdgeInsets.all(AppSpacing.md),
            decoration: BoxDecoration(
              color: AppColors.accentMuted,
              borderRadius: BorderRadius.circular(AppRadius.md),
              border: Border.all(
                color: failed
                    ? theme.colorScheme.error
                    : AppColors.glassBorder(context),
              ),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(
                  local.mentions.isEmpty
                      ? tr('我 · 全员')
                      : trf('我 · @{0}',
                          <Object?>[local.mentions.map(nameOf).join(' @')]),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.labelMedium,
                ),
                if (parseGroupFileRef(local.text) != null)
                  _GroupFileCard(file: parseGroupFileRef(local.text)!)
                else
                  SelectableText(local.text),
                Row(
                  mainAxisSize: MainAxisSize.min,
                  children: <Widget>[
                    if (local.state == LocalSendState.sending) ...<Widget>[
                      const SizedBox(
                        width: 12,
                        height: 12,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      ),
                      const SizedBox(width: AppSpacing.xs),
                    ],
                    Flexible(
                      child: Text(
                        status,
                        style: theme.textTheme.labelMedium?.copyWith(
                          color: failed ? theme.colorScheme.error : null,
                        ),
                      ),
                    ),
                    if (failed)
                      TextButton(
                        onPressed: onRetry,
                        child: Text(tr('重试')),
                      ),
                  ],
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// 自动 ack 状态行: 一行居中小字, 无气泡无头像。连续 ack 折叠成一行
/// "muse、guse 已接 · 时间"; 转发 ack 无发送者名时只显示"已接 · 时间",
/// 谁已接看原消息页脚的已接名单。
class _GroupAckStatusLine extends StatelessWidget {
  const _GroupAckStatusLine({required this.run, required this.nameOf});

  final List<GroupTimelineEntry> run;
  final String Function(String agentId) nameOf;

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final List<String> names = <String>[];
    for (final GroupTimelineEntry e in run) {
      String name = e.ackDisplayName;
      if (name.isEmpty && e.agentId.isNotEmpty) name = nameOf(e.agentId);
      if (name.isEmpty && e.senderAgentId.isNotEmpty) {
        name = nameOf(e.senderAgentId);
      }
      if (name.isNotEmpty && !names.contains(name)) names.add(name);
    }
    final String time = formatLocalMonthDayTime(run.last.createdAt);
    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.sm),
      child: Center(
        child: Text(
          names.isEmpty
              ? trf('已接 · {0}', <Object?>[time])
              : trf('{0} 已接 · {1}', <Object?>[names.join(listSeparator), time]),
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: theme.textTheme.labelMedium
              ?.copyWith(color: theme.colorScheme.onSurfaceVariant),
        ),
      ),
    );
  }
}

/// 气泡内文件卡: 点开预览 (共享文件库原件)。
class _GroupFileCard extends StatelessWidget {
  const _GroupFileCard({required this.file, this.onTap});

  final GroupFileRef file;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    return InkWell(
      key: Key('group-file-card-${file.fileId}'),
      onTap: onTap,
      borderRadius: BorderRadius.circular(AppRadius.small),
      child: Container(
        padding: const EdgeInsets.all(AppSpacing.sm),
        decoration: BoxDecoration(
          border: Border.all(color: AppColors.glassBorder(context)),
          borderRadius: BorderRadius.circular(AppRadius.small),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            const Icon(Icons.insert_drive_file_outlined, size: 28),
            const SizedBox(width: AppSpacing.sm),
            Flexible(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Text(file.name, maxLines: 1, overflow: TextOverflow.ellipsis),
                  Text(
                      file.sizeLabel.isEmpty
                          ? tr('点开预览')
                          : '${file.sizeLabel} · ${tr('点开预览')}',
                      style: theme.textTheme.labelMedium),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _GroupEntryView extends StatelessWidget {
  const _GroupEntryView({
    required this.entry,
    required this.nameOf,
    required this.vendorFor,
    required this.onAction,
    required this.onFileTap,
    this.isEdited = false,
    this.isPinned = false,
    this.deletedMode,
  });

  final GroupTimelineEntry entry;
  final String Function(String agentId) nameOf;
  final String? Function(String agentId) vendorFor;

  /// copy / quote / edit / recall / delete / pin / handoff。
  final ValueChanged<String> onAction;
  final ValueChanged<GroupFileRef> onFileTap;
  final bool isEdited;
  final bool isPinned;

  /// recall = 墓碑; delete = 已在面板层隐藏, 这里兜底不渲染。
  final String? deletedMode;

  List<PopupMenuEntry<String>> _menuItems(
      {required bool own, bool reply = false}) {
    final bool canHandoff = entry.taskStatus == 'completed';
    return <PopupMenuEntry<String>>[
      PopupMenuItem<String>(value: 'copy', child: Text(tr('复制'))),
      PopupMenuItem<String>(value: 'quote', child: Text(tr('引用'))),
      PopupMenuItem<String>(
          value: 'pin', child: Text(isPinned ? tr('取消 Pin') : tr('Pin 到群内'))),
      if (own) ...<PopupMenuEntry<String>>[
        PopupMenuItem<String>(value: 'edit', child: Text(tr('编辑'))),
        PopupMenuItem<String>(value: 'recall', child: Text(tr('撤回'))),
        PopupMenuItem<String>(value: 'delete', child: Text(tr('删除'))),
      ],
      if (reply)
        PopupMenuItem<String>(
          value: 'handoff',
          enabled: canHandoff,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              Text(tr('转交给…')),
              if (!canHandoff)
                Text(handoffDisabledReason(entry.taskStatus),
                    style: const TextStyle(fontSize: 12)),
            ],
          ),
        ),
    ];
  }

  Widget _body(BuildContext context) {
    final GroupFileRef? file = parseGroupFileRef(entry.text);
    if (file == null) return SelectableText(entry.text);
    final String caption = groupFileCaption(entry.text);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        _GroupFileCard(file: file, onTap: () => onFileTap(file)),
        if (caption.isNotEmpty) SelectableText(caption),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    if (deletedMode == 'delete') return const SizedBox.shrink();
    if (deletedMode == 'recall') {
      return Padding(
        padding: const EdgeInsets.only(bottom: AppSpacing.sm),
        child: Center(
          child: Text(
              trf('已撤回一条消息 · {0}', <Object?>[formatLocalMonthDayTime(entry.createdAt)]),
              style: theme.textTheme.labelMedium
                  ?.copyWith(fontStyle: FontStyle.italic)),
        ),
      );
    }
    if (entry.isSystem) {
      final String what = entry.status == 'failed' ? tr('任务失败') : tr('任务已取消');
      final String reason =
          (entry.failureReason ?? '').isEmpty ? '' : ': ${entry.failureReason}';
      return Padding(
        padding: const EdgeInsets.only(bottom: AppSpacing.sm),
        child: Center(
          child: Text(
              trf('{0} 的{1}{2} · {3}', <Object?>[
                entry.displayName,
                what,
                reason,
                formatLocalMonthDayTime(entry.createdAt)
              ]),
              style: theme.textTheme.labelMedium
                  ?.copyWith(color: AppColors.statusRed)),
        ),
      );
    }
    if (entry.isMessage) {
      final List<GroupDelivery> skipped =
          entry.deliveries.where((GroupDelivery d) => d.skipped).toList();
      final bool own = entry.isOwnMessage;
      final String sender = own
          ? ''
          : (entry.senderDisplayName.isEmpty
              ? nameOf(entry.senderAgentId)
              : entry.senderDisplayName);
      final String header = entry.mentions.isEmpty
          ? (own
              ? trf('我 · 全员 · {0}', <Object?>[formatLocalMonthDayTime(entry.createdAt)])
              : trf('{0} · 全员 · {1}',
                  <Object?>[sender, formatLocalMonthDayTime(entry.createdAt)]))
          : (own
              ? trf('我 · @{0} · ',
                      <Object?>[entry.mentions.map(nameOf).join(' @')]) +
                  '${formatLocalMonthDayTime(entry.createdAt)}'
              : trf('{0} · @{1} · {2}', <Object?>[
                  sender,
                  entry.mentions.map(nameOf).join(' @'),
                  formatLocalMonthDayTime(entry.createdAt),
                ]));
      return Align(
        alignment: own ? Alignment.centerRight : Alignment.centerLeft,
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: AppLayout.bubbleMaxWidth),
          child: ChatBubbleRow(
            isOwn: own,
            teammateVendor: own ? null : vendorFor(entry.senderAgentId),
            teammateName: own ? '' : sender,
            child: Container(
              margin: const EdgeInsets.only(bottom: AppSpacing.sm),
              padding: const EdgeInsets.all(AppSpacing.md),
              decoration: BoxDecoration(
                color:
                    own ? AppColors.accentMuted : AppColors.glassFill(context),
                borderRadius: BorderRadius.circular(AppRadius.md),
                border: Border.all(color: AppColors.glassBorder(context)),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Row(
                    children: <Widget>[
                      Flexible(
                        child: Text(
                          header,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: theme.textTheme.labelMedium,
                        ),
                      ),
                      if (isPinned)
                        const Icon(Icons.push_pin,
                            size: 14, color: AppColors.accent),
                      PopupMenuButton<String>(
                        tooltip: tr('消息菜单'),
                        padding: EdgeInsets.zero,
                        icon: const Icon(Icons.more_vert, size: 16),
                        onSelected: onAction,
                        itemBuilder: (_) => _menuItems(own: own),
                      ),
                    ],
                  ),
                  _body(context),
                  if (isEdited)
                    Text(tr('已编辑'), style: theme.textTheme.labelMedium),
                  if (entry.ackedAgentIds.isNotEmpty)
                    Text(
                      trf('已接: {0}', <Object?>[
                        entry.ackedAgentIds.map(nameOf).join(listSeparator)
                      ]),
                      style: theme.textTheme.labelMedium,
                    ),
                  if (entry.awaitingReplyAgentIds.isNotEmpty)
                    Text(
                      trf('已投递未回复: {0}', <Object?>[
                        entry.awaitingReplyAgentIds
                            .map(nameOf)
                            .join(listSeparator)
                      ]),
                      style: theme.textTheme.labelMedium,
                    ),
                  for (final GroupDelivery d in skipped)
                    Text(
                        trf('未投递 {0}: {1}', <Object?>[
                          nameOf(d.agentId),
                          d.reason ?? tr('不可投')
                        ]),
                        style: theme.textTheme.labelMedium
                            ?.copyWith(color: AppColors.statusAmber)),
                ],
              ),
            ),
          ),
        ),
      );
    }
    final String header = <String>[
      entry.memberRemoved
          ? trf('{0} (已移出)', <Object?>[entry.displayName])
          : entry.displayName,
      if (entry.taskKind == 'handoff') tr('转交任务'),
      taskStatusLabel(entry.taskStatus),
      formatLocalMonthDayTime(entry.createdAt),
    ].join(' · ');
    return Align(
      alignment: Alignment.centerLeft,
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: AppLayout.bubbleMaxWidth),
        child: Padding(
          padding: const EdgeInsets.only(bottom: AppSpacing.sm),
          child: ChatBubbleRow(
            isOwn: false,
            teammateVendor: vendorFor(entry.agentId),
            teammateName: entry.displayName,
            child: Container(
              padding: const EdgeInsets.all(AppSpacing.md),
              decoration: BoxDecoration(
                color: AppColors.glassFill(context),
                borderRadius: BorderRadius.circular(AppRadius.md),
                border: Border.all(color: AppColors.glassBorder(context)),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Row(
                    children: <Widget>[
                      Flexible(
                        child: Text(header,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: theme.textTheme.labelMedium),
                      ),
                      if (isPinned)
                        const Icon(Icons.push_pin,
                            size: 14, color: AppColors.accent),
                      PopupMenuButton<String>(
                        tooltip: tr('回复菜单'),
                        padding: EdgeInsets.zero,
                        icon: const Icon(Icons.more_vert, size: 16),
                        onSelected: onAction,
                        itemBuilder: (_) => _menuItems(own: false, reply: true),
                      ),
                    ],
                  ),
                  _body(context),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
