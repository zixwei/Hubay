part of 'agents_page.dart';

mixin _AgentsBarsMixin on _AgentsPageStateCore {
  Widget _buildProjectBar(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final ProjectItem? active = _selectedProject;
    // 群聊/项目共用左侧搜索词: 项目条按名字过滤 (选中项不藏)。
    final String pq = _query.trim().toLowerCase();
    final List<ProjectItem> visibleProjects = pq.isEmpty
        ? _projects
        : _projects
            .where((ProjectItem p) =>
                p.name.toLowerCase().contains(pq) ||
                p.projectId == _selectedProjectId)
            .toList();
    return SizedBox(
      // 项目筛选与成员搜索合一行 (#l700gm): 高度容纳搜索框。
      height: 38,
      child: Row(
        children: <Widget>[
          _ProjectPill(
            key: const Key('project-pill-all'),
            index: 0,
            label: tr('全部项目'),
            selected: active == null,
            onTap: () {
              String? autoOpened;
              setState(() {
                _selectedProjectId = null;
                final String? picked = _ensureDefaultSelection();
                autoOpened = picked;
                if (picked != null && _unreadOf(picked) > 0) {
                  _pendingAutoMarkReadAgentId = null;
                }
              });
              final String? toMark = autoOpened;
              if (toMark != null) _markReadIfUnread(toMark);
            },
          ),
          const SizedBox(width: AppSpacing.xs),
          Expanded(
            child: ReorderableListView.builder(
              scrollDirection: Axis.horizontal,
              buildDefaultDragHandles: false,
              itemCount: visibleProjects.length,
              onReorder: (int oldIndex, int newIndex) {
                if (pq.isNotEmpty) return; // 搜索子集不拖排
                unawaited(_onReorderProjects(oldIndex, newIndex));
              },
              itemBuilder: (BuildContext context, int index) {
                final ProjectItem p = visibleProjects[index];
                return Padding(
                  key: Key('project-pill-${p.projectId}'),
                  padding: const EdgeInsets.only(right: AppSpacing.xs),
                  child: ReorderableDragStartListener(
                    index: index,
                    child: Tooltip(
                      message: tr('拖动排序'),
                      child: _ProjectPill(
                        index: index + 1,
                        label: '${p.name} · ${p.memberAgentIds.length}',
                        selected: active?.projectId == p.projectId,
                        onSecondaryTapDown: (TapDownDetails d) =>
                            _showProjectMenu(p, d.globalPosition),
                        onLongPress: () => _showProjectMenu(
                            p, MediaQuery.of(context).size.center(Offset.zero)),
                        onTap: () {
                          String? autoOpened;
                          setState(() {
                            _selectedProjectId = p.projectId;
                            final String? picked = _ensureDefaultSelection();
                            autoOpened = picked;
                            if (picked != null && _unreadOf(picked) > 0) {
                              _pendingAutoMarkReadAgentId = null;
                            }
                          });
                          final String? toMark = autoOpened;
                          if (toMark != null) _markReadIfUnread(toMark);
                        },
                      ),
                    ),
                  ),
                );
              },
            ),
          ),
          const SizedBox(width: AppSpacing.sm),
          PopupMenuButton<String>(
            tooltip: tr('添加成员 / 创建群聊'),
            onSelected: _onAddMenu,
            itemBuilder: (_) => <PopupMenuEntry<String>>[
              PopupMenuItem<String>(
                  value: 'member', child: Text(tr('添加成员'))),
              PopupMenuItem<String>(
                  value: 'group', child: Text(tr('创建群聊'))),
            ],
            child: Container(
              width: 38,
              height: 38,
              decoration: BoxDecoration(
                color: AppColors.accent,
                borderRadius: BorderRadius.circular(AppRadius.small),
              ),
              child: const Icon(Icons.add, color: Colors.white, size: 20),
            ),
          ),
          if (active != null) ...<Widget>[
            const SizedBox(width: AppSpacing.xs),
            OutlinedButton.icon(
              key: const Key('project-rename-bar-button'),
              onPressed: () => _renameProject(active),
              style: OutlinedButton.styleFrom(
                visualDensity: VisualDensity.compact,
                padding: const EdgeInsets.symmetric(horizontal: 10),
              ),
              icon: const Icon(Icons.edit_outlined, size: 15),
              label: Text(tr('更名'), style: theme.textTheme.labelSmall),
            ),
            const SizedBox(width: AppSpacing.xs),
            OutlinedButton.icon(
              key: const Key('project-manage-members-button'),
              onPressed: () => _openProjectEditor(existing: active),
              style: OutlinedButton.styleFrom(
                visualDensity: VisualDensity.compact,
                padding: const EdgeInsets.symmetric(horizontal: 10),
              ),
              icon: const Icon(Icons.group_outlined, size: 15),
              label: Text(tr('管理成员'), style: theme.textTheme.labelSmall),
            ),
            const SizedBox(width: AppSpacing.xs),
            OutlinedButton.icon(
              key: const Key('project-delete-bar-button'),
              onPressed: () => _deleteProject(active),
              style: OutlinedButton.styleFrom(
                visualDensity: VisualDensity.compact,
                padding: const EdgeInsets.symmetric(horizontal: 10),
              ),
              icon: const Icon(Icons.delete_outline, size: 15),
              label: Text(tr('删除'), style: theme.textTheme.labelSmall),
            ),
          ],
          const SizedBox(width: AppSpacing.xs),
          Magnet(
            child: InkWell(
              key: const Key('project-create-button'),
              borderRadius: BorderRadius.circular(AppRadius.small),
              onTap: () => _openProjectEditor(),
              child: LiquidMetalSurface(
                borderRadius: AppRadius.small,
                child: Padding(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: <Widget>[
                      const Icon(Icons.add, size: 15, color: Colors.white),
                      const SizedBox(width: 4),
                      ShinyText(tr('新建项目'),
                          style: theme.textTheme.labelSmall?.copyWith(
                              color: Colors.white,
                              fontWeight: FontWeight.w600)),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  // 搜索框定版 (主人 2026-12-29): 项目行下面、主 agent 上面, 左栏内。
  Widget _buildSearchRow(BuildContext context) {
    return Row(
      children: <Widget>[
        Expanded(
          child: BorderBeam(
            child: TextField(
              key: const Key('agent-search-field'),
              controller: _searchController,
              decoration: InputDecoration(
                isDense: true,
                hintText: tr('搜索成员 / 群聊 / 项目'),
                prefixIcon: const Icon(Icons.search, size: 18),
                suffixIcon: _query.isEmpty
                    ? null
                    : IconButton(
                        key: const Key('agent-search-clear'),
                        tooltip: tr('清除搜索'),
                        iconSize: 16,
                        padding: EdgeInsets.zero,
                        constraints: const BoxConstraints(
                            minWidth: 28, minHeight: 28),
                        onPressed: () => setState(() {
                          _query = '';
                          _searchController.clear();
                        }),
                        icon: const Icon(Icons.clear),
                      ),
              ),
              onChanged: (String v) => setState(() => _query = v),
            ),
          ),
        ),
        const SizedBox(width: AppSpacing.sm),
        ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 108),
          child: FilterChip(
            key: const Key('only-unread-chip'),
            visualDensity: VisualDensity.compact,
            materialTapTargetSize: MaterialTapTargetSize.shrinkWrap,
            labelPadding: const EdgeInsets.symmetric(horizontal: 2),
            label: Text(
              _unreadTotal > 0
                  ? trf('只看未读 {0}', <Object?>[_unreadTotal])
                  : tr('只看未读'),
              maxLines: 1,
              softWrap: false,
              overflow: TextOverflow.ellipsis,
            ),
            selected: _onlyUnread,
            onSelected: (bool v) => setState(() => _onlyUnread = v),
          ),
        ),
      ],
    );
  }
}
