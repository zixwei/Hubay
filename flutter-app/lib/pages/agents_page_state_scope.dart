part of 'agents_page.dart';

mixin _AgentsScopeMixin on _AgentsPageStateCore {
  /// 真实成员 (排除 Hub 预置种子): 列表、计数、槽位、群聊选人都用它。
  List<Agent> get _members => _agents
      .where(isDisplayMember)
      .where((Agent a) => !_deletedIds.contains(a.agentId))
      .where((Agent a) => _showArchived || !_archivedIds.contains(a.agentId))
      .toList();

  /// 含归档的真实成员 (归档区计数/恢复用), 已删永不回列表。
  List<Agent> get _allMembers => _agents
      .where(isDisplayMember)
      .where((Agent a) => !_deletedIds.contains(a.agentId))
      .toList();

  /// 已连接成员: 项目筛选与收起不得误藏 (主人 2026-12-23 05:55 ET)。
  bool _isConnected(Agent a) =>
      a.status.toLowerCase() == 'active' &&
      !a.isNativePending &&
      !a.isDisconnected;

  /// 本租户群聊映射的任务 (单聊面板要排除, §5 单聊面板修正)。
  Set<String> get _groupTaskIds => <String>{
        for (final GroupChat c in _groupChats) ...c.taskIds,
      };

  GroupChat? get _openChat {
    for (final GroupChat c in _groupChats) {
      if (c.chatId == _openChatId) return c;
    }
    return null;
  }

  ProjectItem? get _selectedProject {
    final String? pid = _selectedProjectId;
    if (pid == null) return null;
    for (final ProjectItem p in _projects) {
      if (p.projectId == pid) return p;
    }
    return null;
  }

  Future<void> _refreshProjects() async {
    try {
      final List<ProjectItem> items =
          await ref.read(apiClientProvider).listProjects();
      if (!mounted) return;
      setState(() {
        _projects = items;
        if (_selectedProjectId != null &&
            !items.any((ProjectItem p) => p.projectId == _selectedProjectId)) {
          _selectedProjectId = null;
        }
      });
    } catch (_) {
      // 旧版 Hub 不支持 /projects 时静默降级为全部项目视图。
    }
  }

  /// 项目标签拖动落位: 先本地乐观换位, 再把顺序存 Hub; 存失败
  /// 回滚到拖前顺序并显式报错, 不静默假装已保存。
  Future<void> _onReorderProjects(int oldIndex, int newIndex) async {
    final List<String> ids =
        _projects.map((ProjectItem p) => p.projectId).toList();
    final List<String> next = reorderVisibleIds(ids, oldIndex, newIndex);
    if (next.join('^@') == ids.join('^@')) return;
    final List<ProjectItem> previous = _projects;
    final Map<String, ProjectItem> byId = <String, ProjectItem>{
      for (final ProjectItem p in _projects) p.projectId: p,
    };
    setState(() {
      _projects = <ProjectItem>[
        for (final String id in next)
          if (byId[id] != null) byId[id]!,
      ];
    });
    try {
      await ref.read(apiClientProvider).reorderProjects(next);
    } catch (e) {
      if (!mounted) return;
      setState(() => _projects = previous);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(e is ApiException
              ? trf('项目排序保存失败: {0}', <Object?>[e.message])
              : tr('项目排序保存失败, 已恢复原顺序, 请重试')),
        ),
      );
    }
  }

  Future<void> _openProjectEditor({ProjectItem? existing}) async {
    final ProjectFormResult? res = await showProjectEditorDialog(
      context,
      existing: existing,
      allAgents: _members,
    );
    if (res == null || !mounted) return;
    final ApiClient api = ref.read(apiClientProvider);
    try {
      if (res.deleteRequested && existing != null) {
        await api.deleteProject(existing.projectId);
        if (!mounted) return;
        setState(() {
          if (_selectedProjectId == existing.projectId) {
            _selectedProjectId = null;
          }
        });
        await _refreshProjects();
        return;
      }
      if (existing == null) {
        final ProjectItem created = await api.createProject(
          name: res.name,
          description: res.description,
          agentIds: res.agentIds,
        );
        await _refreshProjects();
        if (!mounted) return;
        setState(() => _selectedProjectId = created.projectId);
      } else {
        await api.updateProject(
          existing.projectId,
          name: res.name,
          description: res.description,
          agentIds: res.agentIds,
        );
        await _refreshProjects();
      }
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(trf('项目操作失败: {0}', <Object?>[e.message]))),
      );
    }
  }

  /// 仅按当前项目范围过滤的群聊列表（忽略搜索词 _query），用于校验已打开群聊有效性。
  List<GroupChat> get _scopedGroupChats {
    final ProjectItem? proj = _selectedProject;
    final Set<String>? allowed = proj?.memberAgentIds.toSet();
    if (allowed == null) return _groupChats;
    return _groupChats
        .where((GroupChat c) =>
            c.members.any((GroupChatMember m) => allowed.contains(m.agentId)))
        .toList();
  }

  /// 仅按当前项目范围过滤的成员列表（忽略搜索词 _query 与 _onlyUnread）。
  List<Agent> get _scopedMembers {
    final ProjectItem? proj = _selectedProject;
    final Set<String>? allowed = proj?.memberAgentIds.toSet();
    return _members
        .where((Agent a) => a.agentId != _mainSlotId)
        .where((Agent a) =>
            allowed == null || allowed.contains(a.agentId) || _isConnected(a))
        .toList();
  }

  /// 项目条删除: 二次确认后 DELETE /projects/{id} (成员本身不删)。
  Future<void> _deleteProject(ProjectItem project) async {
    if (!await _confirm(
      trf('删除项目 {0}?', <Object?>[project.name]),
      tr('只删项目分组, 成员和任务都保留。'),
      tr('删除项目'),
    )) {
      return;
    }
    try {
      await ref.read(apiClientProvider).deleteProject(project.projectId);
      if (!mounted) return;
      setState(() {
        if (_selectedProjectId == project.projectId) {
          _selectedProjectId = null;
        }
      });
      _snack(trf('已删除项目 {0}', <Object?>[project.name]));
      await _refreshProjects();
    } on ApiException catch (e) {
      _snack(trf('删除项目失败: {0}', <Object?>[e.message]));
    }
  }

  Future<void> _showProjectMenu(ProjectItem project, Offset position) async {
    final RenderBox overlay =
        Overlay.of(context).context.findRenderObject()! as RenderBox;
    final String? choice = await showMenu<String>(
      context: context,
      position: RelativeRect.fromRect(
        position & const Size(1, 1),
        Offset.zero & overlay.size,
      ),
      items: <PopupMenuEntry<String>>[
        PopupMenuItem<String>(value: 'rename', child: Text(tr('更名'))),
        PopupMenuItem<String>(value: 'members', child: Text(tr('管理成员'))),
        PopupMenuItem<String>(value: 'delete', child: Text(tr('删除项目'))),
      ],
    );
    if (!mounted || choice == null) return;
    if (choice == 'rename') await _renameProject(project);
    if (choice == 'members') await _openProjectEditor(existing: project);
    if (choice == 'delete') await _deleteProject(project);
  }

  /// 已建项目更名：专用弹窗 + PATCH /projects/{id} 只改 name。
  Future<void> _renameProject(ProjectItem project) async {
    final String? name =
        await showProjectRenameDialog(context, project: project);
    if (name == null || !mounted) return;
    try {
      await ref
          .read(apiClientProvider)
          .updateProject(project.projectId, name: name);
      await _refreshProjects();
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(trf('项目已更名为「{0}」', <Object?>[name]))),
      );
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(trf('项目更名失败: {0}', <Object?>[e.message]))),
      );
    }
  }

  List<GroupChat> get _listGroupChats {
    final String q = _query.trim().toLowerCase();
    return _scopedGroupChats.where((GroupChat c) {
      if (q.isEmpty) return true;
      if (c.name.toLowerCase().contains(q)) return true;
      if (c.preview.toLowerCase().contains(q)) return true;
      return c.members.any((GroupChatMember m) =>
          m.displayName.toLowerCase().contains(q) ||
          m.agentId.toLowerCase().contains(q));
    }).toList();
  }

  void _markReadIfUnread(String agentId) {
    if (_unreadOf(agentId) > 0) {
      unawaited(ref
          .read(apiClientProvider)
          .markRead(agentId)
          .then((_) => _refreshUnread())
          .catchError((_) => null));
    }
  }

  void _openAgent(String agentId) {
    setState(() {
      _openAgentId = agentId;
      _openChatId = null;
      _pendingAutoMarkReadAgentId = null;
    });
    _markReadIfUnread(agentId);
  }

  void _openGroup(String chatId) => setState(() {
        _openChatId = chatId;
        _openAgentId = null;
        _pendingAutoMarkReadAgentId = null;
      });

  /// 工作台首屏/切项目时自动打开一个有效会话，避免中间最大版面长期空置：
  /// 有效性校验与默认兜底均基于当前项目范围内未受 _query / _onlyUnread 过滤的列表，
  /// 避免在左侧搜索框打字时刷新把当前正在阅读的群聊或单聊踢掉。
  /// 返回本次新自动打开的 agentId（若有），供调用方同步清未读。
  String? _ensureDefaultSelection() {
    final ProjectItem? proj = _selectedProject;
    final Set<String>? allowed = proj?.memberAgentIds.toSet();
    final List<GroupChat> chats = _scopedGroupChats;
    final List<Agent> members = _scopedMembers;

    if (_openChatId != null &&
        !chats.any((GroupChat c) => c.chatId == _openChatId)) {
      _openChatId = null;
    }
    if (_openAgentId != null) {
      final Agent? current = _agentById(_openAgentId);
      final bool inProject = allowed == null ||
          allowed.contains(_openAgentId) ||
          (current != null && _isConnected(current));
      if (current == null || !inProject) {
        _openAgentId = null;
      }
    }
    if (_openChatId != null || _openAgentId != null) return null;

    final Agent? slot = _agentById(_mainSlotId);
    if (slot != null && (allowed == null || allowed.contains(slot.agentId))) {
      _openAgentId = slot.agentId;
      _pendingAutoMarkReadAgentId = slot.agentId;
      return slot.agentId;
    }
    if (chats.isNotEmpty) {
      _openChatId = chats.first.chatId;
      _pendingAutoMarkReadAgentId = null;
      return null;
    }
    if (members.isNotEmpty) {
      _openAgentId = members.first.agentId;
      _pendingAutoMarkReadAgentId = members.first.agentId;
      return members.first.agentId;
    }
    return null;
  }
}
