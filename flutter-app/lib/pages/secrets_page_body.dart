part of 'secrets_page.dart';

mixin _SecretsPageBodyMixin on _SecretsPageStateCore {
  Widget _buildBody(ThemeData theme) {
    if (_loading) {
      return const Center(child: CircularProgressIndicator());
    }
    if (_error != null) {
      return Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            Text(_error!, style: TextStyle(color: theme.colorScheme.error)),
            const SizedBox(height: AppSpacing.sm),
            FilledButton(onPressed: () => _load(), child: Text(tr('重试'))),
          ],
        ),
      );
    }
    final List<SecretEntry> visible = _visibleSecrets;
    return SingleChildScrollView(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
        _buildReminderBanner(theme),
        if (_reminders.isNotEmpty) const SizedBox(height: AppSpacing.md),
        _buildWakeSmtpCard(theme),
        const SizedBox(height: AppSpacing.md),
        if (_genericSecrets.isNotEmpty) ...<Widget>[
          _buildSearchBar(theme),
          const SizedBox(height: AppSpacing.md),
        ],
        if (_genericSecrets.isEmpty)
          SizedBox(
            height: 220,
            child: EmptyState(
              icon: Icons.key_outlined,
              title: tr('还没有密钥'),
              hint: tr('点右上角「新增密钥」, 存好后授权给需要用的成员。'),
            ),
          )
        else if (visible.isEmpty)
          SizedBox(
            height: 160,
            child: EmptyState(
              icon: Icons.search_off_outlined,
              title: tr('没有符合条件的密钥'),
              hint: tr('换个关键词, 或清掉筛选再看。'),
            ),
          )
        else
          for (final SecretEntry secret in visible) ...<Widget>[
            _buildSecretCard(theme, secret),
            const SizedBox(height: AppSpacing.sm),
          ],
        ],
      ),
    );
  }

  /// 前端搜索 (名字/备注/标签/成员) + 筛选 + 排序, 不发请求。
  List<SecretEntry> get _visibleSecrets {
    final String query = _query.trim().toLowerCase();
    final List<SecretEntry> list = _genericSecrets.where((SecretEntry s) {
      final bool filterOk = switch (_filter) {
        'enabled' => s.enabled,
        'disabled' => !s.enabled,
        'expired' => s.expired,
        'granted' => s.agentIds.isNotEmpty,
        'ungranted' => s.agentIds.isEmpty,
        _ => true,
      };
      if (!filterOk) return false;
      if (query.isEmpty) return true;
      final String haystack = <String>[
        s.name,
        s.note,
        ...s.tags,
        ...s.agentIds,
        for (final String id in s.agentIds) _agentLabel(id),
      ].join(' ').toLowerCase();
      return haystack.contains(query);
    }).toList();
    int byTime(DateTime? a, DateTime? b, {bool desc = false}) {
      if (a == null && b == null) return 0;
      if (a == null) return 1; // 无时间排最后
      if (b == null) return -1;
      return desc ? b.compareTo(a) : a.compareTo(b);
    }

    switch (_sort) {
      case 'updatedDesc':
        list.sort((SecretEntry a, SecretEntry b) =>
            byTime(a.updatedAt, b.updatedAt, desc: true));
      case 'updatedAsc':
        list.sort((SecretEntry a, SecretEntry b) =>
            byTime(a.updatedAt, b.updatedAt));
      case 'expiry':
        list.sort((SecretEntry a, SecretEntry b) =>
            byTime(a.expiresAt, b.expiresAt));
      default:
        list.sort((SecretEntry a, SecretEntry b) =>
            a.name.toLowerCase().compareTo(b.name.toLowerCase()));
    }
    return list;
  }

  Widget _buildSearchBar(ThemeData theme) {
    final List<(String, String)> filters = <(String, String)>[
      ('all', tr('全部')),
      ('enabled', tr('启用中')),
      ('disabled', tr('已停用')),
      ('expired', tr('已过期')),
      ('granted', tr('已授权')),
      ('ungranted', tr('未授权')),
    ];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Row(
          children: <Widget>[
            Expanded(
              child: TextField(
                controller: _searchController,
                onChanged: (String v) => setState(() => _query = v),
                decoration: InputDecoration(
                  labelText: tr('搜索密钥'),
                  hintText: tr('名字、备注、标签或成员'),
                  prefixIcon: const Icon(Icons.search),
                  suffixIcon: _query.isEmpty
                      ? null
                      : IconButton(
                          tooltip: tr('清空搜索'),
                          icon: const Icon(Icons.clear),
                          onPressed: () => setState(() {
                            _query = '';
                            _searchController.clear();
                          }),
                        ),
                ),
              ),
            ),
            const SizedBox(width: AppSpacing.sm),
            DropdownButton<String>(
              value: _sort,
              onChanged: (String? v) =>
                  setState(() => _sort = v ?? 'name'),
              items: <DropdownMenuItem<String>>[
                DropdownMenuItem<String>(
                    value: 'name', child: Text(tr('按名字'))),
                DropdownMenuItem<String>(
                    value: 'updatedDesc', child: Text(tr('最近更新'))),
                DropdownMenuItem<String>(
                    value: 'updatedAsc', child: Text(tr('最早更新'))),
                DropdownMenuItem<String>(
                    value: 'expiry', child: Text(tr('到期优先'))),
              ],
            ),
          ],
        ),
        const SizedBox(height: AppSpacing.sm),
        Wrap(
          spacing: AppSpacing.sm,
          children: <Widget>[
            for (final (String value, String label) in filters)
              ChoiceChip(
                label: Text(label),
                selected: _filter == value,
                onSelected: (_) => setState(() => _filter = value),
              ),
          ],
        ),
      ],
    );
  }

  Widget _buildReminderBanner(ThemeData theme) {
    if (_reminders.isEmpty) return const SizedBox.shrink();
    return Card(
      color: theme.colorScheme.errorContainer,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadius.md),
      ),
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Row(
              children: <Widget>[
                Icon(Icons.schedule,
                    size: 20, color: theme.colorScheme.onErrorContainer),
                const SizedBox(width: AppSpacing.sm),
                Expanded(
                  child: Text(tr('密钥到期提醒'),
                      style: theme.textTheme.titleMedium?.copyWith(
                          color: theme.colorScheme.onErrorContainer)),
                ),
                IconButton(
                  tooltip: tr('知道了'),
                  onPressed: () =>
                      setState(() => _reminders = const <SecretExpiryReminder>[]),
                  icon: const Icon(Icons.close),
                ),
              ],
            ),
            for (final SecretExpiryReminder reminder in _reminders)
              Text(
                trf('{0} 还剩 {1} 天到期 ({2}), 请及时填新有效期续期。',
                    <Object?>[
                      reminder.name,
                      reminder.daysRemaining ?? reminder.thresholdDays,
                      formatLocalDateTime(reminder.expiresAt),
                    ]),
                style: theme.textTheme.bodyMedium?.copyWith(
                    color: theme.colorScheme.onErrorContainer),
              ),
          ],
        ),
      ),
    );
  }
}
