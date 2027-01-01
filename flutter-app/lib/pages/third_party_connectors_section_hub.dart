part of 'third_party_connectors_section.dart';

mixin _SectionHubMixin on _ThirdPartyConnectorsSectionStateCore {
  /// audit-s3 #2: Hub 断开走 DELETE, revoke_status 如实回显。
  Future<void> _disconnectHub(
      ThirdPartyConnection connection, HubOAuthBinding binding) async {
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext dialogContext) => AlertDialog(
        title: Text(trf('断开 {0} · {1}',
            <Object?>[connection.def.name, binding.account])),
        content: Text(tr('断开后会删掉 Hub 上这个账号的绑定, 其他账号不受影响。')),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(false),
            child: Text(tr('取消')),
          ),
          FilledButton(
            onPressed: () => Navigator.of(dialogContext).pop(true),
            child: Text(tr('断开')),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    setState(() => _busyIds.add(connection.def.id));
    try {
      final Map<String, dynamic> result =
          await _hubFlow.disconnect(binding.provider, binding.account);
      await _load();
      final String revoke = result['revoke_status'] is String
          ? result['revoke_status'] as String
          : '';
      _snack(switch (revoke) {
        'revoke_requested_unmeasured' =>
          tr('已断开, 已向服务商请求撤销 (撤销效果未测得)'),
        'not_revoked_fallback_credential' =>
          tr('已断开, 备路凭据未向服务商撤销, 请自行作废该令牌'),
        'unknown_no_revoke_endpoint' => tr('已断开 (该服务无撤销接口)'),
        _ => tr('已断开, 撤销请求未成功, 请到服务商处手动撤销'),
      });
    } catch (error) {
      _snack(_hubErrorText(error, tr('断开失败, 请重试')));
    } finally {
      if (mounted) setState(() => _busyIds.remove(connection.def.id));
    }
  }

  /// audit-s3 #3: 手动刷新; needs_reauth 时提示重授权。
  Future<void> _refreshHub(
      ThirdPartyConnection connection, HubOAuthBinding binding) async {
    setState(() => _busyIds.add(connection.def.id));
    try {
      await _hubFlow.refresh(binding.provider, binding.account);
      await _load();
      _snack(tr('已刷新'));
    } catch (error) {
      await _load();
      _snack(_hubErrorText(error, tr('刷新失败, 请重试')));
    } finally {
      if (mounted) setState(() => _busyIds.remove(connection.def.id));
    }
  }

  /// audit-s3 #3: needs_reauth 重授权入口 (同账号重绑)。
  Future<void> _reauthHub(
      ThirdPartyConnection connection, HubOAuthBinding binding) async {
    setState(() => _busyIds.add(connection.def.id));
    try {
      await _hubFlow.signIn(binding.provider);
      await _load();
      _snack(trf('{0} 已连接', <Object?>[connection.def.name]));
    } catch (error) {
      _snack(error is GoogleSignInException
          ? error.message
          : _hubErrorText(error, tr('连接失败, 请重试')));
    } finally {
      if (mounted) setState(() => _busyIds.remove(connection.def.id));
    }
  }

  /// 默认热门 5: 已连接优先, 其次预置目录序 (调用量无数据不编)。
}
