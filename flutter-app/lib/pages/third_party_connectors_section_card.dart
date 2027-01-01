part of 'third_party_connectors_section.dart';

class _ThirdPartyCard extends StatelessWidget {
  const _ThirdPartyCard({
    required this.connection,
    required this.busy,
    required this.onConnect,
    required this.onDisconnectAccount,
    this.onClearResidue,
    this.hubBindings = const <HubOAuthBinding>[],
    this.onDisconnectHub,
    this.onRefreshHub,
    this.onReauthHub,
  });

  final ThirdPartyConnection connection;
  final bool busy;
  final VoidCallback onConnect;
  final void Function(ThirdPartyAccount account) onDisconnectAccount;

  /// 本机残留 (legacy 单 key 等) 可见清理入口。
  final VoidCallback? onClearResidue;

  /// audit-s3 #1: 合并回显的 Hub 绑定 (已与本机去重)。
  final List<HubOAuthBinding> hubBindings;
  final void Function(HubOAuthBinding binding)? onDisconnectHub;
  final void Function(HubOAuthBinding binding)? onRefreshHub;
  final void Function(HubOAuthBinding binding)? onReauthHub;

  bool get _hubConnected =>
      hubBindings.any((HubOAuthBinding b) => b.countsAsConnected);
  bool get _connected => connection.connected || _hubConnected;

  String get _statusLabel {
    if (connection.comingSoon) return tr('即将支持');
    if (hubBindings.any((HubOAuthBinding b) => b.needsReauth)) {
      return tr('需要重新授权');
    }
    if (!_connected) {
      // 只有备路凭据时如实标, 不冒充已连接 (#5)。
      return hubBindings.isEmpty ? tr('未连接') : tr('仅备路凭据');
    }
    // 健康状态优先 (第 8 条): 过期提醒盖过笼统的「已连接」。
    switch (connectorHealth(connection, now: DateTime.now())) {
      case ConnectorAccountHealth.likelyExpired:
        return tr('令牌可能已过期');
      case ConnectorAccountHealth.expiringSoon:
        return tr('令牌即将过期');
      case ConnectorAccountHealth.degraded:
        return tr('云端降级');
      case ConnectorAccountHealth.pendingSync:
        // 待同步账号行已标, 卡片头仍说已连接, 不盖过连接事实。
        break;
      case ConnectorAccountHealth.ok:
      case null:
        break;
    }
    final int total = connection.accounts.length +
        hubBindings.where((HubOAuthBinding b) => b.countsAsConnected).length;
    return total > 1
        ? trf('已连接 {0} 个账号', <Object?>[total])
        : tr('已连接');
  }

  @override
  Widget build(BuildContext context) {
    final ColorScheme colorScheme = Theme.of(context).colorScheme;
    return Card(
      elevation: 0,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadius.large),
        side: BorderSide(color: colorScheme.outlineVariant),
      ),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Row(
              children: <Widget>[
                _ConnectorLogo(logoAsset: connection.def.logoAsset),
                const SizedBox(width: 14),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      Text(
                        connection.def.name,
                        style: Theme.of(context).textTheme.titleSmall,
                      ),
                      const SizedBox(height: 4),
                      Text(
                        connection.def.description,
                        style: Theme.of(context).textTheme.bodySmall
                            ?.copyWith(color: colorScheme.onSurfaceVariant),
                      ),
                    ],
                  ),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 8,
                    vertical: 4,
                  ),
                  decoration: BoxDecoration(
                    color: _connected
                        ? colorScheme.primaryContainer
                        : colorScheme.surfaceContainerHighest,
                    borderRadius: BorderRadius.circular(AppRadius.small),
                  ),
                  child: Text(
                    _statusLabel,
                    style: Theme.of(context).textTheme.labelSmall,
                  ),
                ),
                const SizedBox(width: 12),
                if (connection.comingSoon)
                  OutlinedButton(onPressed: null, child: Text(tr('即将支持')))
                else if (_connected)
                  OutlinedButton.icon(
                    onPressed: busy ? null : onConnect,
                    icon: const Icon(Icons.add, size: 18),
                    label: Text(tr('再连接一个')),
                  )
                else
                  FilledButton(
                    onPressed: busy ? null : onConnect,
                    child: busy
                        ? const SizedBox(
                            width: 16,
                            height: 16,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : Text(tr('连接')),
                  ),
              ],
            ),
            for (final ThirdPartyAccount account
                in connection.accounts) ...<Widget>[
              const SizedBox(height: 10),
              _AccountRow(
                account: account,
                def: connection.def,
                busy: busy,
                onDisconnect: () => onDisconnectAccount(account),
              ),
            ],
            if (connection.hasStoredResidue) ...<Widget>[
              const SizedBox(height: 10),
              Row(
                children: <Widget>[
                  Expanded(
                    child: Text(
                      tr('本机有旧版残留记录'),
                      style: Theme.of(context).textTheme.bodySmall
                          ?.copyWith(
                              color: colorScheme.onSurfaceVariant),
                    ),
                  ),
                  OutlinedButton(
                    onPressed: busy ? null : onClearResidue,
                    child: Text(tr('清理残留')),
                  ),
                ],
              ),
            ],
            for (final HubOAuthBinding binding in hubBindings) ...<Widget>[
              const SizedBox(height: 10),
              _HubAccountRow(
                binding: binding,
                busy: busy,
                onDisconnect: onDisconnectHub == null
                    ? null
                    : () => onDisconnectHub!(binding),
                onRefresh: onRefreshHub == null
                    ? null
                    : () => onRefreshHub!(binding),
                onReauth: onReauthHub == null
                    ? null
                    : () => onReauthHub!(binding),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
