part of 'third_party_connectors_section.dart';

/// 已连接账号一行: 中性占位图标 + 账号名 + 独立断开。
class _AccountRow extends StatelessWidget {
  const _AccountRow({
    required this.account,
    required this.busy,
    required this.onDisconnect,
    this.def,
  });

  final ThirdPartyAccount account;

  /// 自定义连接器无目录定义, 健康/过期行只对目录连接器显示。
  final ThirdPartyConnectorDef? def;
  final bool busy;
  final VoidCallback onDisconnect;

  /// 健康副行: 连接时间 + 过期提醒。无数据不编。
  String? get _healthLine {
    final ThirdPartyConnectorDef? d = def;
    if (d == null) return null;
    final List<String> parts = <String>[];
    final DateTime? at = account.connectedAt;
    if (at != null) {
      parts.add(trf('连接于 {0}', <Object?>[
        '${twoDigit(at.month)}-${twoDigit(at.day)} ${formatHourMinute(at)}'
      ]));
    }
    switch (connectorAccountHealth(d, account, now: DateTime.now())) {
      case ConnectorAccountHealth.likelyExpired:
        parts.add(tr('令牌可能已过期, 重新粘贴恢复'));
      case ConnectorAccountHealth.expiringSoon:
        parts.add(tr('令牌即将过期'));
      case ConnectorAccountHealth.degraded:
        parts.add(tr('云端降级'));
      case ConnectorAccountHealth.pendingSync:
        parts.add(tr('待同步'));
      case ConnectorAccountHealth.ok:
        if (d.tokenTtl != null && at != null) {
          parts.add(trf('令牌约 {0} 小时有效',
              <Object?>[d.tokenTtl!.inHours]));
        }
    }
    return parts.isEmpty ? null : parts.join(' · ');
  }

  @override
  Widget build(BuildContext context) {
    final ColorScheme colorScheme = Theme.of(context).colorScheme;
    final String label = account.displayLabel;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      decoration: BoxDecoration(
        color: colorScheme.surfaceContainerHighest.withValues(alpha: 0.5),
        borderRadius: BorderRadius.circular(AppRadius.small),
      ),
      child: Row(
        children: <Widget>[
          CircleAvatar(
            radius: 14,
            backgroundColor: colorScheme.primaryContainer,
            // A5: 无 logo 不拿账号首字母冒充头像, 中性占位图标。
            child: Icon(
              Icons.person_outline,
              size: 16,
              color: colorScheme.onPrimaryContainer,
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(
                  account.cloudPendingSync
                      ? '$label · ${tr('待同步')}'
                      : account.cloudDegraded
                          ? '$label · ${tr('云端降级')}'
                          : label,
                  style: Theme.of(context).textTheme.bodyMedium,
                  overflow: TextOverflow.ellipsis,
                ),
                if (_healthLine != null)
                  Text(
                    _healthLine!,
                    style: Theme.of(context).textTheme.bodySmall?.copyWith(
                          color: colorScheme.onSurfaceVariant,
                        ),
                    overflow: TextOverflow.ellipsis,
                  ),
              ],
            ),
          ),
          // 状态只在卡片头显示, 账号行不重复"已连接" (主人 2026-12-13)。
          OutlinedButton(
            onPressed: busy ? null : onDisconnect,
            child: Text(tr('断开')),
          ),
        ],
      ),
    );
  }
}
