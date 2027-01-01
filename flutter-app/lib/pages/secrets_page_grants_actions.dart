part of 'secrets_page.dart';

mixin _SecretsPageGrantsActionsMixin on _SecretsPageStateCore {
  Future<void> _openGrantsDialog(SecretEntry secret) async {
    final Set<String> selected = secret.agentIds.toSet();
    bool saving = false;
    await showDialog<void>(
      context: context,
      builder: (BuildContext dialogContext) {
        return StatefulBuilder(
          builder: (BuildContext context, StateSetter setDialogState) {
            return AlertDialog(
              title: Text(trf('授权 {0}', <Object?>[secret.name])),
              content: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(tr('勾选的成员能取用这条密钥; 取消勾选立即收回。')),
                    const SizedBox(height: AppSpacing.sm),
                    _agentCheckboxes(selected, setDialogState),
                  ],
                ),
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
                          setDialogState(() => saving = true);
                          try {
                            await ref
                                .read(apiClientProvider)
                                .setSecretGrants(
                                    secret.name, selected.toList());
                            if (dialogContext.mounted) {
                              Navigator.of(dialogContext).pop();
                            }
                            await _load();
                          } catch (e) {
                            setDialogState(() => saving = false);
                            _showError(e);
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
  }

  String _enc(String name) => Uri.encodeComponent(name);

  String _grantChipLabel(SecretEntry secret, String agentId) {
    for (final SecretGrant grant in secret.grants) {
      if (grant.agentId != agentId || grant.expiresAt == null) continue;
      if (grant.expired) {
        return trf('{0} (临时授权已到期)', <Object?>[_agentLabel(agentId)]);
      }
      return trf('{0} (临时至 {1})',
          <Object?>[_agentLabel(agentId), formatLocalDateTime(grant.expiresAt)]);
    }
    return _agentLabel(agentId);
  }

  void _showMessage(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(message)));
  }

  /// 轮换主密钥入口: Hub 把全部密钥用当前
  /// 主密钥重新加密。换主密钥前先在 Hub 配置新旧密钥, 再点这里。
  Future<void> _confirmRotate() async {
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext dialogContext) {
        return AlertDialog(
          title: Text(tr('轮换主密钥?')),
          content: Text(tr('Hub 会把全部密钥用当前主密钥重新加密。') +
              tr('换了主密钥时, 先确认 Hub 已配置新密钥和旧密钥, 再轮换; ') +
              tr('轮换后旧密钥即可移除。')),
          actions: <Widget>[
            TextButton(
              onPressed: () => Navigator.of(dialogContext).pop(false),
              child: Text(tr('取消')),
            ),
            FilledButton(
              onPressed: () => Navigator.of(dialogContext).pop(true),
              child: Text(tr('开始轮换')),
            ),
          ],
        );
      },
    );
    if (confirmed != true) return;
    try {
      final Map<String, dynamic> result = await ref
          .read(apiClientProvider)
          .post('/secrets/rotate', data: <String, dynamic>{});
      final Object? failed = result['failed'];
      _showMessage(trf('轮换完成: {0} 条, 失败 {1} 条。',
          <Object?>[
            result['rotated'] ?? 0,
            failed is List ? failed.length : 0,
          ]));
      await _load();
    } catch (e) {
      _showError(e);
    }
  }

  Future<void> _toggleEnabled(SecretEntry secret) async {
    try {
      await ref.read(apiClientProvider).patch(
        '/secrets/${_enc(secret.name)}/enabled',
        data: <String, dynamic>{'enabled': !secret.enabled},
      );
      _showMessage(secret.enabled
          ? trf('已停用 {0}, 成员取不到了。', <Object?>[secret.name])
          : trf('已启用 {0}。', <Object?>[secret.name]));
      await _load();
    } catch (e) {
      _showError(e);
    }
  }

  Future<void> _openMetadataDialog(SecretEntry secret) async {
    final TextEditingController noteController =
        TextEditingController(text: secret.note);
    final TextEditingController tagsController =
        TextEditingController(text: secret.tags.join(', '));
    bool saving = false;
    String? dialogError;
    await showDialog<void>(
      context: context,
      builder: (BuildContext dialogContext) {
        return StatefulBuilder(
          builder: (BuildContext context, StateSetter setDialogState) {
            return AlertDialog(
              title: Text(trf('备注标签 {0}', <Object?>[secret.name])),
              content: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    TextField(
                      controller: noteController,
                      maxLines: 3,
                      decoration: InputDecoration(labelText: tr('备注')),
                    ),
                    const SizedBox(height: AppSpacing.sm),
                    TextField(
                      controller: tagsController,
                      decoration: InputDecoration(
                        labelText: tr('标签'),
                        hintText: tr('用逗号分隔, 如 ai, prod'),
                      ),
                    ),
                    if (dialogError != null) ...<Widget>[
                      const SizedBox(height: AppSpacing.sm),
                      Text(dialogError!,
                          style: TextStyle(
                              color: Theme.of(context).colorScheme.error)),
                    ],
                  ],
                ),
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
                          final List<String> tags = tagsController.text
                              .split(RegExp(r'[,\uFF0C\u3001]'))
                              .map((String t) => t.trim())
                              .where((String t) => t.isNotEmpty)
                              .toList();
                          setDialogState(() {
                            saving = true;
                            dialogError = null;
                          });
                          try {
                            await ref.read(apiClientProvider).patch(
                              '/secrets/${_enc(secret.name)}/metadata',
                              data: <String, dynamic>{
                                'note': noteController.text,
                                'tags': tags,
                              },
                            );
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
      noteController.dispose();
      tagsController.dispose();
    }));
  }
}
