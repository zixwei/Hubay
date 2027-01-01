part of 'tasks_page.dart';

mixin _TasksPageToolbarMixin on _TasksPageStateCore {
  Widget _buildToolbar() {
    final List<String> agents =
        _tasks.map((TaskItem t) => t.agentId).toSet().toList()..sort();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        TextField(
          decoration: InputDecoration(
            hintText: tr('搜索任务标题'),
            prefixIcon: const Icon(Icons.search),
            isDense: true,
          ),
          onChanged: (String v) {
            _searchDebounce?.cancel();
            _searchDebounce = Timer(const Duration(milliseconds: 300), () {
              _query = v.trim();
              _loadTasks(showSpinner: false);
            });
          },
          onSubmitted: (String v) {
            _searchDebounce?.cancel();
            _query = v.trim();
            _loadTasks(showSpinner: false);
          },
        ),
        const SizedBox(height: AppSpacing.sm),
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: Row(children: [
            for (final _TaskFilter f in _TaskFilter.values)
              Padding(
                padding: const EdgeInsets.only(right: AppSpacing.sm),
                child: ChoiceChip(
                  label: Text('${f.label} (${_countFor(f)})'),
                  selected: _filter == f,
                  onSelected: (_) => setState(() { _filter = f; _selected.clear(); }),
                ),
              ),
          ]),
        ),
        const SizedBox(height: AppSpacing.sm),
        // 点人筛选: 头像横排 (全部 + 队员), 与三格联动计数。
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: Row(children: [
            Padding(
              padding: const EdgeInsets.only(right: AppSpacing.sm),
              child: ChoiceChip(
                label: Text(tr('全部')),
                selected: _agentFilter == null,
                onSelected: (_) => setState(() => _agentFilter = null),
              ),
            ),
            for (final String a in agents)
              Padding(
                padding: const EdgeInsets.only(right: AppSpacing.sm),
                child: ChoiceChip(
                  avatar: VendorAvatar(vendor: a, name: a, size: 20, neutralPlaceholder: true),
                  label: Text(a),
                  selected: _agentFilter == a,
                  onSelected: (bool sel) =>
                      setState(() => _agentFilter = sel ? a : null),
                ),
              ),
          ]),
        ),
        const SizedBox(height: AppSpacing.sm),
        Row(children: [
          DropdownButton<String>(
            value: _sort,
            items: [
              DropdownMenuItem(value: 'newest', child: Text(tr('最新优先'))),
              DropdownMenuItem(value: 'oldest', child: Text(tr('最旧优先'))),
              DropdownMenuItem(value: 'updated', child: Text(tr('最近更新'))),
            ],
            onChanged: (v) => setState(() => _sort = v ?? 'newest'),
          ),
          const SizedBox(width: AppSpacing.md),
          DropdownButton<String?>(
            value: _agentFilter,
            hint: Text(tr('全部 Agent')),
            items: [
              DropdownMenuItem<String?>(
                  value: null, child: Text(tr('全部 Agent'))),
              for (final String a in agents)
                DropdownMenuItem<String?>(value: a, child: Text(a)),
            ],
            onChanged: (v) => setState(() => _agentFilter = v),
          ),
          const Spacer(),
          if (!_selecting)
            OutlinedButton(
              onPressed: () => setState(() => _selecting = true),
              child: Text(tr('批量操作')),
            ),
        ]),
        if (_selecting)
          Row(children: [
            Text(trf('已选 {0} 个', <Object?>[_selected.length])),
            const SizedBox(width: AppSpacing.sm),
            FilledButton(
              onPressed: _selected.isEmpty ? null : () => _batch(false),
              child: Text(_filter == _TaskFilter.archived ? tr('取消归档') : tr('归档')),
            ),
            const SizedBox(width: AppSpacing.sm),
            OutlinedButton(
              onPressed: _selected.isEmpty ? null : () => _batch(true),
              child: Text(tr('删除')),
            ),
            const SizedBox(width: AppSpacing.sm),
            TextButton(
              onPressed: () => setState(() {
                _selecting = false;
                _selected.clear();
              }),
              child: Text(tr('取消')),
            ),
          ]),
      ],
    );
  }
}
