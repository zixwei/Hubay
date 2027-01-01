part of 'third_party_connectors_section.dart';

mixin _SectionCustomOpsMixin on _ThirdPartyConnectorsSectionStateCore {
  Future<void> _addCustom() async {
    final _CustomFormResult? result = await showDialog<_CustomFormResult>(
      context: context,
      builder: (BuildContext dialogContext) => const _CustomConnectorDialog(),
    );
    if (result == null || !mounted) return;
    try {
      await ref
          .read(customConnectorStoreProvider)
          .add(
            name: result.name,
            description: result.description,
            baseUrl: result.baseUrl,
            iconBase64: result.iconBase64,
            key: result.key,
            accountLabel: result.accountLabel,
          );
      await _load();
      if (!mounted) return;
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(trf('{0} 已添加', <Object?>[result.name]))));
    } catch (error) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            error is ThirdPartyConnectException ? error.message : tr('添加失败, 请重试'),
          ),
        ),
      );
    }
  }

  Future<void> _connectCustom(CustomConnector custom) async {
    final ConnectorConnectResult? result =
        await showDialog<ConnectorConnectResult>(
          context: context,
          builder: (BuildContext dialogContext) =>
              ConnectorConnectDialog(def: _customDef(custom), askAccountLabel: true),
        );
    if (result == null || !mounted) return;
    setState(() => _busyIds.add(custom.id));
    try {
      await ref
          .read(customConnectorStoreProvider)
          .connect(custom.id, result.key, accountLabel: result.accountLabel);
      await _load();
    } catch (error) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            error is ThirdPartyConnectException
                ? error.message
                : error is GoogleSignInException
                    ? error.message
                    : tr('连接失败, 请重试'),
          ),
        ),
      );
    } finally {
      if (mounted) setState(() => _busyIds.remove(custom.id));
    }
  }

  ThirdPartyConnectorDef _customDef(CustomConnector custom) {
    return ThirdPartyConnectorDef(
      id: custom.id,
      name: custom.name,
      description: custom.description,
      authKind: ThirdPartyAuthKind.apiKey,
      keyHint: tr('密钥 / 令牌'),
      keyHelp: trf('粘贴 {0} 的密钥。密钥加密存入云端密钥库, 本机只作缓存。', <Object?>[custom.name]),
    );
  }

  Future<void> _disconnectCustom(
    CustomConnector custom,
    ThirdPartyAccount account,
  ) async {
    setState(() => _busyIds.add(custom.id));
    try {
      await ref
          .read(customConnectorStoreProvider)
          .disconnect(custom.id, accountId: account.accountId);
      await _load();
    } finally {
      if (mounted) setState(() => _busyIds.remove(custom.id));
    }
  }

  Future<void> _deleteCustom(CustomConnector custom) async {
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext dialogContext) {
        return AlertDialog(
          title: Text(trf('删除 {0}', <Object?>[custom.name])),
          content: Text(tr('删除后这个自定义连接器和存在这台电脑上的密钥都会删掉。')),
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
    if (confirmed != true || !mounted) return;
    await ref.read(customConnectorStoreProvider).delete(custom.id);
    await _load();
  }
}
