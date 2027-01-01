part of 'third_party_connectors_section.dart';

mixin _SectionUiMixin on _ThirdPartyConnectorsSectionStateCore {
  List<ThirdPartyConnection> get _visible {
    final String q = _query.trim().toLowerCase();
    if (q.isNotEmpty) {
      return _connections
          .where((ThirdPartyConnection c) =>
              c.def.name.toLowerCase().contains(q) ||
              c.def.id.toLowerCase().contains(q))
          .toList();
    }
    if (_category != null) {
      return _connections
          .where((ThirdPartyConnection c) => c.def.category == _category)
          .toList();
    }
    final List<ThirdPartyConnection> sorted =
        List<ThirdPartyConnection>.of(_connections);
    sorted.sort((ThirdPartyConnection a, ThirdPartyConnection b) {
      if (a.connected != b.connected) return a.connected ? -1 : 1;
      return _connections.indexOf(a).compareTo(_connections.indexOf(b));
    });
    return sorted.take(5).toList();
  }

  /// 过期提醒横幅 (第 8 条): 短命令牌可能过期/即将过期的账号
  /// 汇总一行, 不用逐家翻卡。只是按 TTL 的提醒, 点对应卡片
  /// 「再连接一个」重新粘贴即可。
  Widget _expiryBanner(BuildContext context) {
    final DateTime now = DateTime.now();
    int expired = 0;
    int expiring = 0;
    for (final ThirdPartyConnection c in _connections) {
      for (final ThirdPartyAccount a in c.accounts) {
        final ConnectorAccountHealth h =
            connectorAccountHealth(c.def, a, now: now);
        if (h == ConnectorAccountHealth.likelyExpired) expired++;
        if (h == ConnectorAccountHealth.expiringSoon) expiring++;
      }
    }
    if (expired == 0 && expiring == 0) return const SizedBox.shrink();
    final ColorScheme colorScheme = Theme.of(context).colorScheme;
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
        decoration: BoxDecoration(
          color: colorScheme.errorContainer,
          borderRadius: BorderRadius.circular(AppRadius.small),
        ),
        child: Row(
          children: <Widget>[
            Icon(Icons.schedule_outlined,
                size: 18, color: colorScheme.onErrorContainer),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                <String>[
                  if (expired > 0)
                    trf('有 {0} 个连接的令牌可能已过期, 重新粘贴即可恢复',
                        <Object?>[expired]),
                  if (expiring > 0)
                    trf('有 {0} 个连接的令牌即将过期, 记得重新粘贴',
                        <Object?>[expiring]),
                ].join(' '),
                style: Theme.of(context).textTheme.bodySmall?.copyWith(
                      color: colorScheme.onErrorContainer,
                    ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildCategoryBar(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: Row(
            children: <Widget>[
              Padding(
                padding: const EdgeInsets.only(right: 8),
                child: ChoiceChip(
                  label: Text('${tr('全部')} (${_connections.length})'),
                  selected: _category == null,
                  onSelected: (_) => setState(() => _category = null),
                ),
              ),
              for (final ThirdPartyCategory category
                  in ThirdPartyCategory.values)
                if (_connections.any(
                    (ThirdPartyConnection c) => c.def.category == category))
                  Padding(
                    padding: const EdgeInsets.only(right: 8),
                    child: ChoiceChip(
                      label: Text(
                          '${category.label} (${_connections.where((ThirdPartyConnection c) => c.def.category == category).length})'),
                      selected: _category == category,
                      onSelected: (_) =>
                          setState(() => _category = category),
                    ),
                  ),
            ],
          ),
        ),
        const SizedBox(height: 8),
        TextField(
          decoration: InputDecoration(
            hintText: tr('搜索连接器'),
            prefixIcon: const Icon(Icons.search, size: 18),
            isDense: true,
            border: const OutlineInputBorder(),
          ),
          onChanged: (String v) => setState(() => _query = v),
        ),
        if (_category == null && _query.trim().isEmpty)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Text(tr('热门连接器'),
                style: Theme.of(context).textTheme.titleSmall),
          ),
      ],
    );
  }
}
