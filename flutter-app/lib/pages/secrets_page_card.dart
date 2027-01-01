part of 'secrets_page.dart';

mixin _SecretsPageCardMixin on _SecretsPageStateCore {
  Widget _buildSecretCard(ThemeData theme, SecretEntry secret) {
    return Card(
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadius.md),
      ),
      child: InkWell(
        borderRadius: BorderRadius.circular(AppRadius.md),
        // 已保存项再次点击显示内容 (#r9bsit): 非密码字段回显,
        // 密码字段不回显。
        onTap: () => _openUpdateValueDialog(secret),
        child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Row(
              children: <Widget>[
                const Icon(Icons.key_outlined, size: 20),
                const SizedBox(width: AppSpacing.sm),
                Expanded(
                  child: Text(secret.name,
                      style: theme.textTheme.titleMedium,
                      overflow: TextOverflow.ellipsis),
                ),
                if (secret.updatedAt != null)
                  Text(trf('更新于 {0}', <Object?>[formatLocalDateTime(secret.updatedAt)]),
                      style: theme.textTheme.bodySmall),
              ],
            ),
            const SizedBox(height: AppSpacing.sm),
            if (secret.agentIds.isEmpty)
              Text(tr('还没授权给任何成员, 谁都取不到。'),
                  style: theme.textTheme.bodySmall)
            else
              Wrap(
                spacing: AppSpacing.sm,
                runSpacing: AppSpacing.xs,
                children: <Widget>[
                  for (final String agentId in secret.agentIds)
                    Chip(
                      label: AgentIdentityRow(
                        name: _grantChipLabel(secret, agentId),
                        product: _agentProduct(agentId),
                        logoSize: 18,
                      ),
                    ),
                ],
              ),
            if (secret.note.isNotEmpty || secret.tags.isNotEmpty) ...<Widget>[
              const SizedBox(height: AppSpacing.sm),
              if (secret.note.isNotEmpty)
                Text(secret.note, style: theme.textTheme.bodySmall),
              if (secret.tags.isNotEmpty)
                Wrap(
                  spacing: AppSpacing.xs,
                  runSpacing: AppSpacing.xs,
                  children: <Widget>[
                    for (final String tag in secret.tags)
                      Chip(
                        label: Text(tag),
                        visualDensity: VisualDensity.compact,
                      ),
                  ],
                ),
            ],
            const SizedBox(height: AppSpacing.sm),
            Row(
              children: <Widget>[
                Icon(
                  secret.expired
                      ? Icons.error_outline
                      : Icons.schedule_outlined,
                  size: 16,
                  color: secret.expired ? theme.colorScheme.error : null,
                ),
                const SizedBox(width: AppSpacing.xs),
                Expanded(
                  child: Text(
                    _expiryLabel(secret),
                    style: theme.textTheme.bodySmall?.copyWith(
                      color:
                          secret.expired ? theme.colorScheme.error : null,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.xs),
            Text(
              <String>[
                if (!secret.enabled) tr('已停用, 成员取不到'),
                if (secret.lastAccessedAt != null)
                  trf('最近取用 {0} ({1})', <Object?>[
                    formatLocalDateTime(secret.lastAccessedAt),
                    _agentLabel(secret.lastAccessedBy ?? ''),
                  ])
                else
                  tr('还没被取用过'),
              ].join(' · '),
              style: theme.textTheme.bodySmall?.copyWith(
                color: secret.enabled ? null : theme.colorScheme.error,
              ),
            ),
            const SizedBox(height: AppSpacing.sm),
            Wrap(
              alignment: WrapAlignment.end,
              children: <Widget>[
                TextButton(
                  onPressed: () => _openRenameDialog(secret),
                  child: Text(tr('改名')),
                ),
                TextButton(
                  onPressed: () => _openGrantsDialog(secret),
                  child: Text(tr('授权')),
                ),
                TextButton(
                  onPressed: () => _openTempGrantsDialog(secret),
                  child: Text(tr('临时授权')),
                ),
                TextButton(
                  onPressed: () => _openMetadataDialog(secret),
                  child: Text(tr('备注标签')),
                ),
                TextButton(
                  onPressed: () => _toggleEnabled(secret),
                  child: Text(secret.enabled ? tr('停用') : tr('启用')),
                ),
                TextButton(
                  onPressed: () => _openAuditDialog(secret),
                  child: Text(tr('审计')),
                ),
                TextButton(
                  onPressed: () => _openUpdateValueDialog(secret),
                  child: Text(tr('更新值')),
                ),
                TextButton(
                  onPressed: () => _confirmDelete(secret),
                  child: Text(tr('删除'),
                      style: TextStyle(color: theme.colorScheme.error)),
                ),
              ],
            ),
          ],
        ),
        ),
      ),
    );
  }

  /// 成员勾选列表, 新增与授权两个对话框共用。
  Widget _agentCheckboxes(Set<String> selected, StateSetter setDialogState) {
    if (_agents.isEmpty) {
      return Text(tr('还没有接入的成员, 先在 Agents 页接入, 再回来授权。'));
    }
    final bool allSelected =
        _agents.every((Agent a) => selected.contains(a.agentId));
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        CheckboxListTile(
          dense: true,
          contentPadding: EdgeInsets.zero,
          title: Text(allSelected ? tr('全不选') : tr('全选')),
          value: allSelected,
          onChanged: (bool? checked) {
            setDialogState(() {
              if (checked ?? false) {
                selected.addAll(_agents.map((Agent a) => a.agentId));
              } else {
                selected.clear();
              }
            });
          },
        ),
        const Divider(height: 1),
        for (final Agent agent in _agents)
          CheckboxListTile(
            dense: true,
            contentPadding: EdgeInsets.zero,
            title: AgentIdentityRow(name: agent.displayName, product: agent.product),
            subtitle: agent.status == 'Active'
                ? null
                : Text(trf('状态: {0}', <Object?>[agent.status])),
            value: selected.contains(agent.agentId),
            onChanged: (bool? checked) {
              setDialogState(() {
                if (checked ?? false) {
                  selected.add(agent.agentId);
                } else {
                  selected.remove(agent.agentId);
                }
              });
            },
          ),
      ],
    );
  }
}
