part of 'memory_page.dart';

// ignore_for_file: invalid_use_of_protected_member

extension _MemoryPageExt2 on _MemoryPageState {
  Widget _buildBody(ThemeData theme) {
    if (_loading && _entries.isEmpty) {
      return const Center(child: CircularProgressIndicator());
    }
    if (_error != null && _entries.isEmpty) {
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
    if (_visibleEntries.isEmpty) {
      return EmptyState(
        icon: Icons.menu_book_outlined,
        title: tr('还没有记忆'),
        hint: tr('点右上角记一条, 或让 agent 把定过的事写进来'),
      );
    }
    return ListView.separated(
      itemCount: _visibleEntries.length,
      separatorBuilder: (_, __) => const SizedBox(height: AppSpacing.sm),
      itemBuilder: (BuildContext context, int index) =>
          _buildRow(theme, _visibleEntries[index]),
    );
  }

  Widget _buildRow(ThemeData theme, MemoryEntry entry) {
    final bool busy = _busyIds.contains(entry.memoryId);
    final List<String> meta = <String>[
      entry.layerLabel,
      if (entry.category.isNotEmpty) entry.category,
      trf('{0} 写的', <Object?>[entry.authorLabel]),
      if (entry.source.isNotEmpty) trf('来源: {0}', <Object?>[entry.source]),
      if (entry.verifiedAt != null) trf('核实 {0}', <Object?>[formatLocalDate(entry.verifiedAt)]),
      if (entry.validUntil != null)
        trf('有效期至 {0}', <Object?>[formatLocalDate(entry.validUntil)]),
      if (entry.expired) tr('已过期'),
      if (entry.status == 'pending') tr('待确认'),
      if (entry.status == 'rejected') tr('已拒绝'),
      if (entry.status == 'archived') tr('已归档'),
      if (entry.important) tr('重要'),
    ];
    return GlassPanel(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.md,
        vertical: AppSpacing.sm,
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Checkbox(
            value: _selectedIds.contains(entry.memoryId),
            onChanged: (bool? v) => setState(() {
              if (v == true) {
                _selectedIds.add(entry.memoryId);
              } else {
                _selectedIds.remove(entry.memoryId);
              }
            }),
          ),
          Icon(
            entry.layer == 'shared'
                ? Icons.groups_outlined
                : entry.layer == 'ephemeral'
                    ? Icons.timer_outlined
                    : Icons.lock_outline,
            color: entry.expired
                ? theme.colorScheme.error
                : AppColors.brandPurple,
          ),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                InkWell(
                  onTap: () => _showDetail(entry),
                  child: Text(
                  entry.title,
                  style: theme.textTheme.titleSmall,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  entry.content,
                  style: theme.textTheme.bodyMedium,
                  maxLines: 3,
                  overflow: TextOverflow.ellipsis,
                ),
                const SizedBox(height: 2),
                Text(
                  meta.join(' · '),
                  style: theme.textTheme.labelMedium,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ],
            ),
          ),
          if (entry.status == 'pending') ...<Widget>[
            FilledButton(
              onPressed: busy ? null : () => _confirm(entry),
              child: Text(tr('确认')),
            ),
            TextButton(
              onPressed: busy ? null : () => _reject(entry),
              child: Text(tr('拒绝')),
            ),
          ],
          if (entry.status == 'active')
            IconButton(
              tooltip: tr('撤销最近写入'),
              onPressed: busy ? null : () => _undo(entry),
              icon: const Icon(Icons.undo_outlined),
            ),
          IconButton(
            tooltip: tr('编辑'),
            onPressed: () => _edit(entry: entry),
            icon: const Icon(Icons.edit_outlined),
          ),
          IconButton(
            tooltip: tr('历史版本'),
            onPressed: () => _showHistory(entry),
            icon: const Icon(Icons.history_outlined),
          ),
          if (entry.layer == 'ephemeral' && entry.status != 'archived')
            IconButton(
              tooltip: tr('归档'),
              onPressed: () => _archive(entry),
              icon: const Icon(Icons.archive_outlined),
            ),
          IconButton(
            tooltip: tr('删除'),
            onPressed: () => _delete(entry),
            icon: const Icon(Icons.delete_outline),
          ),
        ],
      ),
    );
  }

}
