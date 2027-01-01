part of 'secrets_page.dart';

mixin _SecretsPageDialogsMixin on _SecretsPageStateCore {
  Future<void> _openAddDialog() async {
    final TextEditingController nameController = TextEditingController();
    final TextEditingController valueController = TextEditingController();
    final TextEditingController validityController = TextEditingController();
    final Set<String> selected = <String>{};
    String? dialogError;
    bool saving = false;
    await showDialog<void>(
      context: context,
      builder: (BuildContext dialogContext) {
        return StatefulBuilder(
          builder: (BuildContext context, StateSetter setDialogState) {
            return AlertDialog(
              title: Text(tr('新增密钥')),
              content: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    TextField(
                      controller: nameController,
                      decoration: InputDecoration(
                        labelText: tr('名字'),
                        hintText: tr('如 groq-api-key'),
                      ),
                    ),
                    const SizedBox(height: AppSpacing.sm),
                    PasswordTextField(
                      controller: valueController,
                      labelText: tr('密钥内容'),
                      hintText: tr('密码字段存好后不回显, 留空保留'),
                    ),
                    const SizedBox(height: AppSpacing.sm),
                    TextField(
                      controller: validityController,
                      keyboardType: TextInputType.number,
                      decoration: InputDecoration(
                        labelText: tr('有效期 (天, 可不填)'),
                        hintText: tr('如 30; 新建不填永不过期, 同名覆盖不填保持原到期时间, 到期前 7/3/1 天各提醒一次'),
                      ),
                    ),
                    const SizedBox(height: AppSpacing.md),
                    Text(tr('授权给哪些成员取用')),
                    _agentCheckboxes(selected, setDialogState),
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
                          final String name = nameController.text.trim();
                          if (!RegExp(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')
                              .hasMatch(name)) {
                            setDialogState(() => dialogError =
                                tr('名字不合法: 用字母或数字开头, 只用字母、数字、点、下划线、连字符 (如 test-key)。'));
                            return;
                          }
                          if (valueController.text.isEmpty) {
                            setDialogState(
                                () => dialogError = tr('密钥内容不能为空。'));
                            return;
                          }
                          final int? validityDays =
                              _parseValidityDays(validityController.text);
                          if (validityDays == -1) {
                            setDialogState(() => dialogError =
                                tr('有效期填 1 到 3650 之间的天数, 或留空永不过期。'));
                            return;
                          }
                          setDialogState(() {
                            saving = true;
                            dialogError = null;
                          });
                          try {
                            await ref.read(apiClientProvider).putSecret(
                                  name: name,
                                  value: valueController.text,
                                  agentIds: selected.toList(),
                                  validityDays: validityDays,
                                  validityTouched: validityDays != null,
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
    // showDialog 的 Future 在 pop 时就完成, 但退出动画还会重建
    // 对话框里的 TextField; 立即 dispose 会报 used after disposed。
    // 等动画结束再释放 (值也随之清掉)。
    unawaited(Future<void>.delayed(const Duration(milliseconds: 400), () {
      nameController.dispose();
      valueController.dispose();
      validityController.dispose();
    }));
  }

  Future<void> _openUpdateValueDialog(SecretEntry secret) async {
    // #r9bsit: 点击已保存项先拉脱敏详情显示内容 -- 非密码字段回显,
    // 密码字段只有「已设置」标记。拉不到详情 (Hub 旧版) 也打开:
    // 留空保存不发请求保留已存值, 填新值才覆盖, 不会误覆盖。
    SecretDetail? detail;
    try {
      detail = await ref.read(apiClientProvider).getSecretDetail(secret.name);
    } catch (_swE, _swSt) { logSwallowed('secrets_page.dart', _swE, _swSt);
      detail = null;
    }
    if (!mounted) return;
    final TextEditingController valueController = TextEditingController();
    final TextEditingController validityController = TextEditingController();
    bool neverExpires = false;
    String? dialogError;
    bool saving = false;
    await showDialog<void>(
      context: context,
      builder: (BuildContext dialogContext) {
        return StatefulBuilder(
          builder: (BuildContext context, StateSetter setDialogState) {
            return AlertDialog(
              title: Text(secret.name),
              content: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    if (detail == null)
                      Text(tr('已保存内容暂时拉不到 (Hub 可能是旧版); ') +
                          tr('留空保存保留已存值, 填新值才覆盖。')),
                    if (detail != null && detail.fields.isNotEmpty) ...<Widget>[
                      Text(tr('已保存内容 (非密码字段):')),
                      const SizedBox(height: AppSpacing.xs),
                      for (final MapEntry<String, Object?> field
                          in detail.fields.entries)
                        Text('${field.key}: ${field.value}'),
                      const SizedBox(height: AppSpacing.sm),
                    ],
                    if (detail != null &&
                        detail.sensitiveFieldNames.isNotEmpty)
                      Text(tr('密码字段已设置 ') +
                          trf('({0}), 不回显。', <Object?>[detail.sensitiveFieldNames.join(', ')])),
                    if (detail != null && !detail.structured)
                      Text(tr('密钥内容已设置, 属于密码字段, 不回显。')),
                    const SizedBox(height: AppSpacing.sm),
                    Text(tr('写入新值后, 被授权的成员下次取到的就是新值; ') +
                        tr('授权名单不变。留空保存即保留已存值。')),
                    const SizedBox(height: AppSpacing.sm),
                    PasswordTextField(
                      controller: valueController,
                      labelText: tr('新密钥内容'),
                      hintText: tr('已设置, 留空不修改'),
                    ),
                    const SizedBox(height: AppSpacing.sm),
                    Text(_expiryLabel(secret),
                        style: Theme.of(context).textTheme.bodySmall),
                    const SizedBox(height: AppSpacing.xs),
                    TextField(
                      controller: validityController,
                      keyboardType: TextInputType.number,
                      enabled: !neverExpires,
                      decoration: InputDecoration(
                        labelText: tr('新有效期 (天, 可不填)'),
                        hintText: tr('填了从今天重新计时; 不填保持原到期时间'),
                      ),
                    ),
                    CheckboxListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      title: Text(tr('永不过期')),
                      value: neverExpires,
                      onChanged: (bool? checked) {
                        setDialogState(
                            () => neverExpires = checked ?? false);
                      },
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
                          final int? validityDays =
                              _parseValidityDays(validityController.text);
                          if (!neverExpires && validityDays == -1) {
                            setDialogState(() => dialogError =
                                tr('有效期填 1 到 3650 之间的天数, 或留空保持不变。'));
                            return;
                          }
                          final bool validityTouched =
                              neverExpires || validityDays != null;
                          if (valueController.text.isEmpty &&
                              !validityTouched) {
                            // 值和有效期都没改 = 保留已存, 不发请求。
                            Navigator.of(dialogContext).pop();
                            return;
                          }
                          setDialogState(() {
                            saving = true;
                            dialogError = null;
                          });
                          try {
                            final ApiClient api =
                                ref.read(apiClientProvider);
                            if (valueController.text.isEmpty) {
                              // 只改有效期, 不用重填密钥值。
                              await api.setSecretExpiry(
                                secret.name,
                                neverExpires ? null : validityDays,
                              );
                            } else {
                              await api.putSecret(
                                name: secret.name,
                                value: valueController.text,
                                validityDays:
                                    neverExpires ? null : validityDays,
                                validityTouched: validityTouched,
                              );
                            }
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
      valueController.dispose();
      validityController.dispose();
    }));
  }
}
