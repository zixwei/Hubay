part of 'task_detail_page.dart';

// ignore_for_file: invalid_use_of_protected_member

extension _TaskDetailPageExt3 on _TaskDetailPageState {
  Color _categoryColor(ColorScheme scheme, String category) {
    switch (category) {
      case 'dispatch':
        return scheme.primary;
      case 'ack':
        return scheme.tertiary;
      case 'claim':
      case 'lease':
        return scheme.secondary;
      case 'heartbeat':
        return scheme.secondaryContainer;
      case 'router':
        return scheme.primaryContainer;
      case 'result':
      case 'review':
        return scheme.tertiaryContainer;
      case 'block':
        return scheme.error;
      default:
        return scheme.outline;
    }
  }

  Widget _buildMessages() {
    if (_messagesError != null && _messages.isEmpty) {
      return Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(_messagesError!),
            const SizedBox(height: AppSpacing.md),
            FilledButton(onPressed: _loadMessages, child: Text(tr('重试'))),
          ],
        ),
      );
    }
    if (_messages.isEmpty) {
      return Center(child: Text(tr('暂无消息')));
    }
    final ThemeData theme = Theme.of(context);
    // 会话渲染 (§4.4): 正文取 payload.text; 推理过程 / 结果 / 派发等其余字段
    // 按 Hub 返回原样逐项列出, 不猜键名; 步骤数 / 时长取 Hub meta, 无 meta 不显示。
    return ListView.builder(
      itemCount: _messages.length,
      itemBuilder: (context, index) {
        final message = _messages[index];
        final bool fromUser = message.senderAgentId == 'console';
        final dynamic text = message.payload['text'];
        final Map<String, dynamic> extra =
            Map<String, dynamic>.of(message.payload)
              ..remove('text')
              ..remove('steps')
              ..remove('duration_seconds');
        return Align(
          alignment: fromUser ? Alignment.centerRight : Alignment.centerLeft,
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 600),
            child: ChatBubbleRow(
              isOwn: fromUser,
              teammateVendor: message.senderAgentId,
              teammateName: message.senderAgentId,
              child: Container(
              margin: const EdgeInsets.only(bottom: AppSpacing.sm),
              padding: const EdgeInsets.all(AppSpacing.md),
              decoration: BoxDecoration(
                color: fromUser ? AppColors.accentMuted : AppColors.glassFill(context),
                borderRadius: BorderRadius.circular(AppRadius.md),
                border: Border.all(color: AppColors.glassBorder(context)),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Tooltip(
                    message: '${message.senderAgentId} → ' +
                        trf('{0}', <Object?>[message.recipientAgentId.isEmpty ? tr('全部') : message.recipientAgentId]) +
                        ' · ${message.eventLabel}' +
                        '${message.timestampLabel() == null ? '' : ' · ${message.timestampLabel()}'}',
                    child: Text(
                      <String>[
                        fromUser ? tr('我') : message.senderAgentId,
                        message.eventLabel,
                        if (message.timestampLabel() != null)
                          message.timestampLabel()!,
                      ].join(' · '),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.labelMedium,
                    ),
                  ),
                  if (text != null) SelectableText(text.toString()),
                  for (final e in extra.entries)
                    Text(
                      '${e.key}: ${e.value is String ? e.value : jsonEncode(e.value)}',
                      style: theme.textTheme.labelMedium,
                    ),
                  if (!fromUser && message.metaLine != null)
                    Text(message.metaLine!, style: theme.textTheme.labelMedium),
                ],
              ),
              ),
            ),
          ),
        );
      },
    );
  }

  Widget _buildArtifacts() {
    if (_artifactsError != null && _artifacts.isEmpty) {
      return Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(_artifactsError!),
            const SizedBox(height: AppSpacing.md),
            FilledButton(onPressed: _loadArtifacts, child: Text(tr('重试'))),
          ],
        ),
      );
    }
    if (_artifacts.isEmpty) {
      return Center(child: Text(tr('暂无产出物')));
    }
    return ListView.separated(
      itemCount: _artifacts.length,
      separatorBuilder: (_, __) => const Divider(height: 1),
      itemBuilder: (context, index) {
        final artifact = _artifacts[index];
        return ListTile(
          dense: true,
          title: Text(artifact.artifactId),
          subtitle: Text(
              '${artifact.contentType} · ${artifact.status} · ${artifact.receivedSize}/${artifact.totalSize}'),
          onTap: () => _openArtifact(artifact),
        );
      },
    );
  }
}
