part of 'secrets_page.dart';

mixin _SecretsPageTempGrantsMixin on _SecretsPageStateCore {
  /// 单成员临时授权: 给某个成员限时取用, 到期自动失效; 也可把
  /// 已有授权改成临时/永久, 或单独收回某个成员。
  Future<void> _openTempGrantsDialog(SecretEntry secret) async {
    SecretEntry current = secret;
    String? selectedAgent =
        _agents.isEmpty ? null : _agents.first.agentId;
    final TextEditingController hoursController = TextEditingController();
    bool saving = false;
    String? dialogError;
    await showDialog<void>(
      context: context,
      builder: (BuildContext dialogContext) {
        return StatefulBuilder(
          builder: (BuildContext context, StateSetter setDialogState) {
            Future<void> run(Future<Map<String, dynamic>> Function() op) async {
              setDialogState(() {
                saving = true;
                dialogError = null;
              });
              try {
                final Map<String, dynamic> data = await op();
                if (!dialogContext.mounted) return;
                setDialogState(() {
                  current = SecretEntry.fromJson(data);
                  saving = false;
                });
              } catch (e) {
                if (!dialogContext.mounted) return;
                setDialogState(() {
                  saving = false;
                  dialogError =
                      e is ApiException ? e.message : tr('操作失败, 请稍后重试。');
                });
              }
            }

            return AlertDialog(
              title: Text(trf('临时授权 {0}', <Object?>[secret.name])),
              content: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(tr('临时授权到期后, 该成员自动取不到; 不填时长为永久授权。')),
                    const SizedBox(height: AppSpacing.sm),
                    if (current.grants.isEmpty)
                      Text(tr('还没授权给任何成员, 谁都取不到。'))
                    else
                      for (final SecretGrant grant in current.grants)
                        Row(
                          children: <Widget>[
                            Expanded(
                              child: Text(
                                grant.expiresAt == null
                                    ? trf('{0} · 永久', <Object?>[
                                        _agentLabel(grant.agentId)
                                      ])
                                    : grant.expired
                                        ? trf('{0} · 临时授权已到期 ({1})',
                                            <Object?>[
                                              _agentLabel(grant.agentId),
                                              formatLocalDateTime(grant.expiresAt),
                                            ])
                                        : trf('{0} · 临时至 {1}', <Object?>[
                                            _agentLabel(grant.agentId),
                                            formatLocalDateTime(grant.expiresAt),
                                          ]),
                              ),
                            ),
                            IconButton(
                              tooltip: tr('收回授权'),
                              onPressed: saving
                                  ? null
                                  : () => run(() => ref
                                      .read(apiClientProvider)
                                      .delete(
                                          '/secrets/${_enc(secret.name)}/grants/${_enc(grant.agentId)}')),
                              icon: const Icon(Icons.person_remove_outlined),
                            ),
                          ],
                        ),
                    const Divider(),
                    if (_agents.isEmpty)
                      Text(tr('还没有接入的成员, 先在 Agents 页接入, 再回来授权。'))
                    else ...<Widget>[
                      DropdownButton<String>(
                        value: selectedAgent,
                        isExpanded: true,
                        onChanged: (String? v) =>
                            setDialogState(() => selectedAgent = v),
                        items: <DropdownMenuItem<String>>[
                          for (final Agent agent in _agents)
                            DropdownMenuItem<String>(
                              value: agent.agentId,
                              child: Text(agent.displayName),
                            ),
                        ],
                      ),
                      const SizedBox(height: AppSpacing.sm),
                      TextField(
                        controller: hoursController,
                        keyboardType: TextInputType.number,
                        decoration: InputDecoration(
                          labelText: tr('授权时长 (小时, 可不填)'),
                          hintText: tr('如 24; 不填为永久授权'),
                        ),
                      ),
                    ],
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
                  child: Text(tr('关闭')),
                ),
                FilledButton(
                  onPressed: saving || selectedAgent == null
                      ? null
                      : () {
                          final String text = hoursController.text.trim();
                          final int? hours =
                              text.isEmpty ? null : int.tryParse(text);
                          if (text.isNotEmpty &&
                              (hours == null || hours < 1)) {
                            setDialogState(() => dialogError =
                                tr('授权时长填正整数小时, 或留空为永久授权。'));
                            return;
                          }
                          final String agentId = selectedAgent!;
                          run(() => ref.read(apiClientProvider).put(
                                '/secrets/${_enc(secret.name)}/grants/${_enc(agentId)}',
                                data: <String, dynamic>{
                                  'expires_at': hours == null
                                      ? null
                                      : DateTime.now()
                                          .toUtc()
                                          .add(Duration(hours: hours))
                                          .toIso8601String(),
                                },
                              ));
                        },
                  child: Text(tr('授权')),
                ),
              ],
            );
          },
        );
      },
    );
    unawaited(Future<void>.delayed(
        const Duration(milliseconds: 400), hoursController.dispose));
    await _load(silent: true);
  }
}
