part of 'secrets_page.dart';

mixin _SecretsPageAuditMixin on _SecretsPageStateCore {
  String _auditActionLabel(String action) {
    return switch (action) {
      'secret.create' => tr('创建'),
      'secret.update' => tr('更新值'),
      'secret.access' => tr('成员取用'),
      'secret.detail_view' => tr('查看详情'),
      'secret.grants' => tr('授权变更'),
      'secret.expiry' => tr('有效期变更'),
      'secret.metadata' => tr('备注标签变更'),
      'secret.enabled' => tr('启用'),
      'secret.disabled' => tr('停用'),
      'secret.rollback' => tr('版本回滚'),
      'secret.delete' => tr('移入回收站'),
      'secret.restore' => tr('从回收站恢复'),
      'secret.purge' => tr('彻底删除'),
      'secret.rotate' => tr('主密钥轮换'),
      _ => action,
    };
  }

  Future<void> _openAuditDialog(SecretEntry secret) async {
    Map<String, dynamic> data;
    try {
      data = await ref
          .read(apiClientProvider)
          .get('/secrets/${_enc(secret.name)}/audit');
    } catch (e) {
      _showError(e);
      return;
    }
    if (!mounted) return;
    final Object? raw = data['entries'];
    final List<SecretAuditEntry> entries = raw is List
        ? raw
            .whereType<Map<String, dynamic>>()
            .map(SecretAuditEntry.fromJson)
            .toList()
        : const <SecretAuditEntry>[];
    final DateTime? lastAccessedAt =
        DateTime.tryParse('${data['last_accessed_at'] ?? ''}');
    final Object? lastBy = data['last_accessed_by'];
    await showDialog<void>(
      context: context,
      builder: (BuildContext dialogContext) {
        return AlertDialog(
          title: Text(trf('审计 {0}', <Object?>[secret.name])),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(lastAccessedAt == null
                    ? tr('还没被取用过')
                    : trf('最近取用 {0} ({1}), 共取用 {2} 次', <Object?>[
                        formatLocalDateTime(lastAccessedAt),
                        _agentLabel(lastBy is String ? lastBy : ''),
                        data['access_count'] ?? 0,
                      ])),
                const SizedBox(height: AppSpacing.sm),
                if (entries.isEmpty)
                  Text(tr('暂无审计记录'))
                else
                  for (final SecretAuditEntry entry in entries)
                    Text(
                      <String>[
                        formatLocalDateTime(entry.createdAt),
                        _auditActionLabel(entry.action),
                        if (entry.agentId != null)
                          _agentLabel(entry.agentId!),
                      ].join(' · '),
                    ),
              ],
            ),
          ),
          actions: <Widget>[
            TextButton(
              onPressed: () => Navigator.of(dialogContext).pop(),
              child: Text(tr('关闭')),
            ),
          ],
        );
      },
    );
  }

  /// 改名已保存密钥 (muse 2026-12-27): 值/授权/有效期保留,
  /// Hub 重加密; 新名已被占用时报错不覆盖。
  Future<void> _openRenameDialog(SecretEntry secret) async {
    final TextEditingController nameController =
        TextEditingController(text: secret.name);
    String? dialogError;
    bool saving = false;
    await showDialog<void>(
      context: context,
      builder: (BuildContext dialogContext) {
        return StatefulBuilder(
          builder: (BuildContext context, StateSetter setDialogState) {
            return AlertDialog(
              title: Text(trf('改名 {0}', <Object?>[secret.name])),
              content: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  TextField(
                    controller: nameController,
                    autofocus: true,
                    decoration: InputDecoration(
                      labelText: tr('新名字'),
                      hintText: tr('如 groq-api-key'),
                    ),
                  ),
                  const SizedBox(height: AppSpacing.sm),
                  Text(tr('只改名字, 密钥内容、授权和有效期都不变。')),
                  if (dialogError != null) ...<Widget>[
                    const SizedBox(height: AppSpacing.sm),
                    Text(dialogError!,
                        style: TextStyle(
                            color: Theme.of(context).colorScheme.error)),
                  ],
                ],
              ),
              actions: <Widget>[
                TextButton(
                  onPressed:
                      saving ? null : () => Navigator.of(dialogContext).pop(),
                  child: Text(tr('取消')),
                ),
                FilledButton(
                  onPressed: saving
                      ? null
                      : () async {
                          final String newName =
                              nameController.text.trim();
                          if (!RegExp(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')
                              .hasMatch(newName)) {
                            setDialogState(() => dialogError =
                                tr('名字不合法: 用字母或数字开头, 只用字母、数字、点、下划线、连字符 (如 test-key)。'));
                            return;
                          }
                          if (newName == secret.name) {
                            Navigator.of(dialogContext).pop();
                            return;
                          }
                          setDialogState(() {
                            saving = true;
                            dialogError = null;
                          });
                          try {
                            await ref
                                .read(apiClientProvider)
                                .renameSecret(secret.name, newName);
                            if (dialogContext.mounted) {
                              Navigator.of(dialogContext).pop();
                            }
                            await _load();
                          } catch (e) {
                            if (!dialogContext.mounted) return;
                            setDialogState(() {
                              saving = false;
                              dialogError = e is ApiException
                                  ? e.message
                                  : tr('保存失败, 请稍后重试。');
                            });
                          }
                        },
                  child: Text(tr('保存')),
                ),
              ],
            );
          },
        );
      },
    );
    unawaited(Future<void>.delayed(const Duration(milliseconds: 400), () {
      nameController.dispose();
    }));
  }

  Future<void> _confirmDelete(SecretEntry secret) async {
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext dialogContext) {
        return AlertDialog(
          title: Text(trf('删除 {0}?', <Object?>[secret.name])),
          content: Text(tr('删掉后成员取不到, 无法恢复。')),
          actions: <Widget>[
            TextButton(
              onPressed: () => Navigator.of(dialogContext).pop(false),
              child: Text(tr('取消')),
            ),
            FilledButton(
              onPressed: () => Navigator.of(dialogContext).pop(true),
              child: Text(tr('删除')),
            ),
          ],
        );
      },
    );
    if (confirmed != true) return;
    try {
      await ref.read(apiClientProvider).deleteSecret(secret.name);
      await _load();
    } catch (e) {
      _showError(e);
    }
  }
}
