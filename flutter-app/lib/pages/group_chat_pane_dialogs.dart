part of 'group_chat_pane.dart';

/// 创建群聊对话框 (§5): 群名可空 + 勾选本租户 Active 成员 (不列 console /
/// Pending / Suspended); 0 个勾选时"创建"禁用; 每次打开生成一个派发键,
/// 超时重试复用。成功返回新群, 取消返回 null。
class CreateGroupChatDialog extends ConsumerStatefulWidget {
  const CreateGroupChatDialog({super.key, required this.agents});

  final List<Agent> agents;

  @override
  ConsumerState<CreateGroupChatDialog> createState() =>
      _CreateGroupChatDialogState();
}

class _CreateGroupChatDialogState extends ConsumerState<CreateGroupChatDialog> {
  final TextEditingController _name = TextEditingController();
  final TextEditingController _memberSearch = TextEditingController();
  String _memberQuery = '';
  final List<String> _picked = <String>[];
  late final String _key = newDispatchKey();
  bool _busy = false;
  String? _error;

  List<Agent> get _eligible => widget.agents.where(isGroupEligible).toList();

  @override
  void dispose() {
    _name.dispose();
    _memberSearch.dispose();
    super.dispose();
  }

  Future<void> _create() async {
    if (_picked.isEmpty || _busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final GroupChat chat = await _withRetry<GroupChat>(
        () => ref.read(apiClientProvider).createGroupChat(
              name: _name.text,
              agentIds: List<String>.of(_picked),
              clientIdempotencyKey: _key,
            ),
      );
      if (!mounted) return;
      Navigator.of(context).pop(chat);
    } catch (e) {
      if (mounted) setState(() => _error = _errorText(e, tr('创建群聊失败, 请重试')));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final List<Agent> eligible = filterGroupCandidates(_eligible, _memberQuery);
    return AlertDialog(
      title: Text(tr('创建群聊')),
      content: SizedBox(
        width: 420,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            TextField(
              controller: _name,
              maxLength: kGroupNameMaxLength,
              decoration: InputDecoration(
                labelText: tr('群名 (可空)'),
                hintText: tr('留空则用成员名拼接'),
              ),
            ),
            const SizedBox(height: AppSpacing.sm),
            Text(
                trf('选择成员 (最多 {0} 个, 已选 {1})',
                    <Object?>[kGroupMembersMax, _picked.length]),
                style: theme.textTheme.labelMedium),
            TextField(
              key: const Key('group-create-member-search'),
              controller: _memberSearch,
              decoration: InputDecoration(
                isDense: true,
                prefixIcon: const Icon(Icons.search, size: 18),
                hintText: tr('搜索成员 (名字 / ID / 产品 / 角色)'),
                suffixIcon: _memberQuery.isEmpty
                    ? null
                    : IconButton(
                        tooltip: tr('清除搜索'),
                        icon: const Icon(Icons.clear, size: 18),
                        onPressed: () => setState(() {
                          _memberSearch.clear();
                          _memberQuery = '';
                        }),
                      ),
              ),
              onChanged: (String v) => setState(() => _memberQuery = v),
            ),
            if (eligible.isEmpty)
              Padding(
                padding: const EdgeInsets.all(AppSpacing.md),
                child: Text(
                    _memberQuery.trim().isEmpty
                        ? tr('暂无可拉进群的 Active 成员')
                        : tr('没有匹配的成员'),
                    style: theme.textTheme.labelMedium),
              ),
            ConstrainedBox(
              constraints: const BoxConstraints(maxHeight: 320),
              child: ListView(
                shrinkWrap: true,
                children: <Widget>[
                  for (final Agent a in eligible)
                    CheckboxListTile(
                      dense: true,
                      value: _picked.contains(a.agentId),
                      title: AgentIdentityRow(
                        name: a.displayName,
                        product: a.product,
                        vendor: a.product,
                      ),
                      subtitle: a.role.isNotEmpty ? Text(a.role) : null,
                      onChanged: _busy ||
                              (!_picked.contains(a.agentId) &&
                                  _picked.length >= kGroupMembersMax)
                          ? null
                          : (bool? v) => setState(() {
                                if (v == true) {
                                  _picked.add(a.agentId);
                                } else {
                                  _picked.remove(a.agentId);
                                }
                              }),
                    ),
                ],
              ),
            ),
            if (_error != null)
              Padding(
                padding: const EdgeInsets.only(top: AppSpacing.sm),
                child: Text(_error!,
                    style: TextStyle(color: theme.colorScheme.error)),
              ),
          ],
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: _busy ? null : () => Navigator.of(context).pop(),
          child: Text(tr('取消')),
        ),
        FilledButton(
          onPressed: (_picked.isEmpty || _busy) ? null : _create,
          child: Text(tr('创建')),
        ),
      ],
    );
  }
}

/// 改名对话框, 返回新名字 (取消为 null; 空串 = 恢复默认名)。
Future<String?> showRenameGroupChatDialog(
    BuildContext context, GroupChat chat) {
  return showDialog<String>(
    context: context,
    builder: (_) => _RenameGroupChatDialog(initial: chat.name),
  );
}

class _RenameGroupChatDialog extends StatefulWidget {
  const _RenameGroupChatDialog({required this.initial});

  final String initial;

  @override
  State<_RenameGroupChatDialog> createState() => _RenameGroupChatDialogState();
}

class _RenameGroupChatDialogState extends State<_RenameGroupChatDialog> {
  late final TextEditingController _name =
      TextEditingController(text: widget.initial);

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text(tr('改名')),
      content: TextField(
        controller: _name,
        autofocus: true,
        maxLength: kGroupNameMaxLength,
        decoration: InputDecoration(
          labelText: tr('群名'),
          hintText: tr('留空则用成员名拼接'),
        ),
        onSubmitted: (String v) => Navigator.of(context).pop(v.trim()),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: Text(tr('取消')),
        ),
        FilledButton(
          onPressed: () => Navigator.of(context).pop(_name.text.trim()),
          child: Text(tr('保存')),
        ),
      ],
    );
  }
}

/// 改名流程 (左侧右键、群面板页头与群信息共用)。成功返回改名后的群
/// (调用方本地立即更新标题, 不等 SSE / 列表刷新); 取消或失败返回 null。
/// 空名 = 恢复默认名 (成员名拼接), 与建群同规则, 不在前端挡。
Future<GroupChat?> renameGroupChatFlow(
    BuildContext context, WidgetRef ref, GroupChat chat) async {
  final String? name = await showRenameGroupChatDialog(context, chat);
  if (name == null || !context.mounted) return null;
  try {
    return await ref.read(apiClientProvider).renameGroupChat(chat.chatId, name);
  } catch (e) {
    if (context.mounted) _snack(context, _errorText(e, tr('改名失败, 请重试')));
    return null;
  }
}

/// Pin / Unpin 流程。
Future<bool> togglePinGroupChatFlow(
    BuildContext context, WidgetRef ref, GroupChat chat) async {
  final ApiClient api = ref.read(apiClientProvider);
  try {
    if (chat.isPinned) {
      await api.unpinGroupChat(chat.chatId);
    } else {
      await api.pinGroupChat(chat.chatId);
    }
    return true;
  } catch (e) {
    if (context.mounted) _snack(context, _errorText(e, tr('操作失败, 请重试')));
    return false;
  }
}

/// 删除群聊流程 (§4): 确认框显示未完成数并给"同时取消"勾选 (默认不勾,
/// 未完成的群任务继续跑, 仍可在"任务"页看到)。删除成功返回 true。
Future<bool> deleteGroupChatFlow(
    BuildContext context, WidgetRef ref, GroupChat chat) async {
  GroupChat fresh = chat;
  try {
    fresh = await ref.read(apiClientProvider).getGroupChat(chat.chatId);
  } catch (_) {
    // 取不到最新未完成数就用列表里的值, 不挡删除。
  }
  if (!context.mounted) return false;
  final bool? cancelOpen = await showDialog<bool>(
    context: context,
    builder: (_) => DeleteGroupChatDialog(chat: fresh),
  );
  if (cancelOpen == null || !context.mounted) return false;
  try {
    await ref
        .read(apiClientProvider)
        .deleteGroupChat(chat.chatId, cancelOpenTasks: cancelOpen);
    return true;
  } catch (e) {
    if (context.mounted) _snack(context, _errorText(e, tr('删除群聊失败, 请重试')));
    return false;
  }
}

/// 删群确认框: pop(false) = 删除但不取消任务, pop(true) = 删除并取消未完成
/// 的群任务, pop(null) = 不删。
class DeleteGroupChatDialog extends StatefulWidget {
  const DeleteGroupChatDialog({super.key, required this.chat});

  final GroupChat chat;

  @override
  State<DeleteGroupChatDialog> createState() => _DeleteGroupChatDialogState();
}

class _DeleteGroupChatDialogState extends State<DeleteGroupChatDialog> {
  bool _cancelOpen = false;

  @override
  Widget build(BuildContext context) {
    final int open = widget.chat.openTaskCount;
    return AlertDialog(
      title: Text(tr('删除群聊')),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Text(trf(
              '删除「{0}」? 群从列表消失; 任务、消息、产物与审计都保留。', <Object?>[widget.chat.name])),
          const SizedBox(height: AppSpacing.sm),
          Text(trf('未完成的群任务: {0} 个', <Object?>[open])),
          CheckboxListTile(
            contentPadding: EdgeInsets.zero,
            value: _cancelOpen,
            onChanged: open == 0
                ? null
                : (bool? v) => setState(() => _cancelOpen = v ?? false),
            title: Text(tr('同时取消未完成的群任务')),
          ),
        ],
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: Text(tr('不删除')),
        ),
        FilledButton(
          onPressed: () => Navigator.of(context).pop(_cancelOpen),
          child: Text(tr('删除')),
        ),
      ],
    );
  }
}

/// 群聊信息 (§5): 成员列表 (加成员、移出; 只剩 1 个时移出按钮禁用) 与 Files
/// (调 /group-chats/{id}/files, 下载复用读产物接口并核对 sha256)。
class GroupChatInfoDialog extends ConsumerStatefulWidget {
  const GroupChatInfoDialog({
    super.key,
    required this.chat,
    required this.agents,
    required this.vendorFor,
  });

  final GroupChat chat;
  final List<Agent> agents;
  final String? Function(String agentId) vendorFor;

  @override
  ConsumerState<GroupChatInfoDialog> createState() =>
      _GroupChatInfoDialogState();
}

class _GroupChatInfoDialogState extends ConsumerState<GroupChatInfoDialog> {
  late GroupChat _chat = widget.chat;
  List<GroupFile> _files = <GroupFile>[];

  /// 群里发出的共享文件 (时间线文件标记解析, 来源与产物文件分开标,
  /// 删除只对共享文件真删; 产物无删除路由, 灰显原因)。
  List<GroupFileRef> _sharedFiles = <GroupFileRef>[];
  final TextEditingController _fileSearch = TextEditingController();
  String _fileQuery = '';
  bool _loadingFiles = true;
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _fileSearch.dispose();
    super.dispose();
  }

  @override
  void initState() {
    super.initState();
    _loadFiles();
  }

  Future<void> _loadFiles() async {
    if (mounted) setState(() => _loadingFiles = true);
    try {
      final ApiClient api = ref.read(apiClientProvider);
      final List<GroupFile> files = await api.listGroupFiles(_chat.chatId);
      // 群里发的文件在共享文件库, 靠时间线标记归到本群; 拉不到不挡产物列表。
      List<GroupFileRef> shared = <GroupFileRef>[];
      try {
        final List<GroupTimelineEntry> entries =
            await api.getGroupTimeline(_chat.chatId, limit: 500);
        final Map<String, GroupFileRef> byId = <String, GroupFileRef>{};
        for (final GroupTimelineEntry e in entries) {
          final GroupFileRef? ref0 = parseGroupFileRef(e.text);
          if (ref0 != null) byId[ref0.fileId] = ref0;
        }
        shared = byId.values.toList();
      } catch (_) {
        shared = <GroupFileRef>[];
      }
      if (!mounted) return;
      setState(() {
        _files = files;
        _sharedFiles = shared;
        _loadingFiles = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _loadingFiles = false;
        _error = _errorText(e, tr('加载 Files 失败'));
      });
    }
  }

  bool _fileMatches(String name, String extra) {
    final String q = _fileQuery.trim().toLowerCase();
    return q.isEmpty ||
        name.toLowerCase().contains(q) ||
        extra.toLowerCase().contains(q);
  }

  Future<Uint8List?> _artifactBytes(GroupFile file) async {
    final Map<String, dynamic> raw = await ref
        .read(apiClientProvider)
        .readTaskArtifact(file.taskId, file.artifactId);
    final String? data = readString(raw, 'data');
    if (data == null) return null;
    final Uint8List bytes = base64Decode(data);
    final String? remote = readString(raw, 'sha256');
    if (remote != null && remote != sha256.convert(bytes).toString()) {
      throw StateError('sha256 mismatch');
    }
    return bytes;
  }

  Future<void> _previewArtifact(GroupFile file) async {
    try {
      final Uint8List? bytes = await _artifactBytes(file);
      if (!mounted) return;
      if (bytes == null) {
        _snack(context, tr('预览失败: Hub 未返回内容'));
        return;
      }
      await showGroupFilePreview(context,
          name: file.artifactId, bytes: bytes, contentType: file.contentType);
    } catch (e) {
      if (mounted) _snack(context, _errorText(e, tr('预览失败, 请重试')));
    }
  }

  Future<void> _previewShared(GroupFileRef file) async {
    try {
      final Uint8List bytes =
          await ref.read(apiClientProvider).downloadSharedFile(file.fileId);
      if (!mounted) return;
      await showGroupFilePreview(context,
          name: file.name, bytes: bytes, contentType: uploadMimeFor(file.name));
    } catch (e) {
      if (mounted) {
        _snack(context, _errorText(e, tr('预览失败: 文件已删除或不存在')));
      }
    }
  }

  Future<void> _deleteShared(GroupFileRef file) async {
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(tr('删除群文件')),
        content: Text(
            trf('删除「{0}」? 共享文件库里的原件一并删除, 群消息里的文件卡将打不开。', <Object?>[file.name])),
        actions: <Widget>[
          TextButton(
              onPressed: () => Navigator.of(ctx).pop(false),
              child: Text(tr('取消'))),
          FilledButton(
              onPressed: () => Navigator.of(ctx).pop(true),
              child: Text(tr('删除'))),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    try {
      await ref.read(apiClientProvider).deleteSharedFile(file.fileId);
      if (!mounted) return;
      setState(() => _sharedFiles
          .removeWhere((GroupFileRef f) => f.fileId == file.fileId));
      _snack(context, trf('已删除 {0}', <Object?>[file.name]));
    } catch (e) {
      if (mounted) _snack(context, _errorText(e, tr('删除失败, 请重试')));
    }
  }

  Future<void> _run(Future<GroupChat> Function(ApiClient api) action) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final GroupChat updated = await action(ref.read(apiClientProvider));
      if (mounted) setState(() => _chat = updated);
    } catch (e) {
      if (mounted) setState(() => _error = _errorText(e, tr('操作失败, 请重试')));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _rename() async {
    final String? name = await showRenameGroupChatDialog(context, _chat);
    if (name == null || !mounted) return;
    await _run((ApiClient api) => api.renameGroupChat(_chat.chatId, name));
  }

  Future<void> _download(GroupFile file) async {
    try {
      final Map<String, dynamic> raw = await ref
          .read(apiClientProvider)
          .readTaskArtifact(file.taskId, file.artifactId);
      final String? data = readString(raw, 'data');
      if (data == null) {
        if (mounted) _snack(context, tr('下载失败: Hub 未返回内容'));
        return;
      }
      final Uint8List bytes = base64Decode(data);
      final String local = sha256.convert(bytes).toString();
      final String? remote = readString(raw, 'sha256');
      if (remote != null && remote != local) {
        if (mounted) _snack(context, tr('下载失败: sha256 不一致'));
        return;
      }
      final String? path = await FilePicker.platform.saveFile(
        dialogTitle: tr('保存群文件'),
        fileName: file.artifactId,
        bytes: bytes,
      );
      if (!mounted) return;
      if (path != null && path.isNotEmpty) {
        _snack(
            context,
            trf('已保存到 {0} · sha256 {1}… 已核对',
                <Object?>[path, local.substring(0, 12)]));
      }
    } catch (e) {
      if (mounted) _snack(context, _errorText(e, tr('下载失败, 请重试')));
    }
  }

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final Set<String> memberIds =
        _chat.members.map((GroupChatMember m) => m.agentId).toSet();
    final List<Agent> addable = widget.agents
        .where(
            (Agent a) => isGroupEligible(a) && !memberIds.contains(a.agentId))
        .toList();
    final bool canRemove = _chat.members.length > 1 && !_busy;
    final bool canAdd =
        !_busy && addable.isNotEmpty && _chat.members.length < kGroupMembersMax;
    return AlertDialog(
      title: Text(trf('群聊信息 · {0}', <Object?>[_chat.name])),
      content: SizedBox(
        width: 480,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Row(
                children: <Widget>[
                  Expanded(
                    child: Text(_chat.name,
                        key: const Key('group-info-name'),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: theme.textTheme.titleSmall),
                  ),
                  TextButton.icon(
                    key: const Key('group-info-rename-button'),
                    onPressed: _busy ? null : _rename,
                    icon: const Icon(Icons.edit_outlined, size: 16),
                    label: Text(tr('改名')),
                  ),
                ],
              ),
              const Divider(),
              Row(
                children: <Widget>[
                  Expanded(
                    child: Text(
                        trf('成员 ({0}/{1})',
                            <Object?>[_chat.members.length, kGroupMembersMax]),
                        style: theme.textTheme.titleSmall),
                  ),
                  PopupMenuButton<String>(
                    tooltip: tr('加成员'),
                    enabled: canAdd,
                    onSelected: (String id) => _run((ApiClient api) =>
                        api.addGroupChatMember(_chat.chatId, id)),
                    itemBuilder: (_) => <PopupMenuEntry<String>>[
                      for (final Agent a in addable)
                        PopupMenuItem<String>(
                            value: a.agentId,
                            child: AgentIdentityRow(
                              name: a.displayName,
                              product: a.product,
                              vendor: a.product,
                            )),
                    ],
                    child: Padding(
                      padding: EdgeInsets.all(AppSpacing.sm),
                      child: Text(tr('+ 加成员'),
                          style: TextStyle(color: AppColors.accent)),
                    ),
                  ),
                ],
              ),
              for (final GroupChatMember m in _chat.members)
                ListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  leading: VendorAvatar(
                      vendor: widget.vendorFor(m.agentId),
                      name: m.displayName,
                      size: 32),
                  title: Text(m.productLabel.isEmpty
                      ? m.displayName
                      : '${m.displayName} · ${m.productLabel}'),
                  subtitle: Text(m.isActiveAgent
                      ? m.agentId
                      : '${m.agentId} · ${m.agentStatus}'),
                  trailing: TextButton(
                    onPressed: canRemove
                        ? () => _run((ApiClient api) =>
                            api.removeGroupChatMember(_chat.chatId, m.agentId))
                        : null,
                    child: Text(tr('移出')),
                  ),
                ),
              const Divider(),
              Row(
                children: <Widget>[
                  Expanded(
                      child:
                          Text(tr('群文件'), style: theme.textTheme.titleSmall)),
                  IconButton(
                    key: const Key('group-files-refresh'),
                    tooltip: tr('刷新文件列表'),
                    visualDensity: VisualDensity.compact,
                    icon: const Icon(Icons.refresh, size: 18),
                    onPressed: _loadingFiles ? null : _loadFiles,
                  ),
                ],
              ),
              TextField(
                key: const Key('group-files-search'),
                controller: _fileSearch,
                decoration: InputDecoration(
                  isDense: true,
                  prefixIcon: const Icon(Icons.search, size: 18),
                  hintText: tr('搜索群文件'),
                  suffixIcon: _fileQuery.isEmpty
                      ? null
                      : IconButton(
                          tooltip: tr('清除搜索'),
                          icon: const Icon(Icons.clear, size: 18),
                          onPressed: () => setState(() {
                            _fileSearch.clear();
                            _fileQuery = '';
                          }),
                        ),
                ),
                onChanged: (String v) => setState(() => _fileQuery = v),
              ),
              if (_loadingFiles)
                const Padding(
                  padding: EdgeInsets.all(AppSpacing.md),
                  child: Center(child: CircularProgressIndicator()),
                )
              else if (_files.isEmpty && _sharedFiles.isEmpty)
                Padding(
                  padding: const EdgeInsets.all(AppSpacing.sm),
                  child: Text(tr('暂无群文件'), style: theme.textTheme.labelMedium),
                )
              else if (!_sharedFiles.any(
                      (GroupFileRef f) => _fileMatches(f.name, f.fileId)) &&
                  !_files.any(
                      (GroupFile f) => _fileMatches(f.artifactId, f.agentName)))
                Padding(
                  padding: const EdgeInsets.all(AppSpacing.sm),
                  child:
                      Text(tr('没有匹配的群文件'), style: theme.textTheme.labelMedium),
                ),
              for (final GroupFileRef f in _sharedFiles)
                if (_fileMatches(f.name, f.fileId))
                  ListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    leading: const Icon(Icons.attach_file),
                    title: Text(f.name,
                        maxLines: 1, overflow: TextOverflow.ellipsis),
                    subtitle: Text(trf('群里发送 · {0}', <Object?>[f.sizeLabel])),
                    onTap: () => _previewShared(f),
                    trailing: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: <Widget>[
                        IconButton(
                          tooltip: tr('预览'),
                          icon: const Icon(Icons.visibility_outlined),
                          onPressed: () => _previewShared(f),
                        ),
                        IconButton(
                          tooltip: tr('删除群文件'),
                          icon: const Icon(Icons.delete_outline),
                          onPressed: () => _deleteShared(f),
                        ),
                      ],
                    ),
                  ),
              for (final GroupFile f in _files)
                if (_fileMatches(f.artifactId, f.agentName))
                  ListTile(
                    dense: true,
                    contentPadding: EdgeInsets.zero,
                    leading: const Icon(Icons.insert_drive_file_outlined),
                    title: Text(f.artifactId,
                        maxLines: 1, overflow: TextOverflow.ellipsis),
                    subtitle: Text(
                        '${f.agentName.isEmpty ? f.agentId : f.agentName} · ' +
                            '${f.contentType} · ${f.totalSize} B · ' +
                            tr('成员产物, 无删除接口')),
                    onTap: () => _previewArtifact(f),
                    trailing: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: <Widget>[
                        IconButton(
                          tooltip: tr('下载'),
                          icon: const Icon(Icons.download),
                          onPressed: () => _download(f),
                        ),
                        IconButton(
                          tooltip: tr('成员产物无删除接口, 不能删除'),
                          icon: const Icon(Icons.delete_outline),
                          onPressed: null,
                        ),
                      ],
                    ),
                  ),
              if (_error != null)
                Padding(
                  padding: const EdgeInsets.only(top: AppSpacing.sm),
                  child: Text(_error!,
                      style: TextStyle(color: theme.colorScheme.error)),
                ),
            ],
          ),
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: Text(tr('关闭')),
        ),
      ],
    );
  }
}

/// 群文件预览: 图片直接看, 文本解码看 (截断标注), 其他只给元信息。
/// 文件行点开与气泡文件卡共用。
Future<void> showGroupFilePreview(
  BuildContext context, {
  required String name,
  required Uint8List bytes,
  required String contentType,
}) {
  final String kind = groupFilePreviewKind(name, contentType);
  return showDialog<void>(
    context: context,
    builder: (BuildContext ctx) {
      final ThemeData theme = Theme.of(ctx);
      Widget body;
      if (kind == 'image') {
        body = Image.memory(
          bytes,
          fit: BoxFit.contain,
          errorBuilder: (_, __, ___) =>
              Text(tr('图片解码失败, 请下载查看'), style: theme.textTheme.labelMedium),
        );
      } else if (kind == 'text') {
        String text = utf8.decode(bytes, allowMalformed: true);
        final bool truncated = text.length > 20000;
        if (truncated) text = text.substring(0, 20000);
        body = SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              SelectableText(text),
              if (truncated)
                Text(tr('…预览截断, 全文请下载'), style: theme.textTheme.labelMedium),
            ],
          ),
        );
      } else {
        body = Text(
            trf('此类型不支持预览 ({0}, {1}), 请下载查看',
                <Object?>[contentType, formatFileSize(bytes.length)]),
            style: theme.textTheme.labelMedium);
      }
      return AlertDialog(
        title: Text(name, maxLines: 1, overflow: TextOverflow.ellipsis),
        content: SizedBox(
          width: 560,
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxHeight: 480),
            child: body,
          ),
        ),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: Text(tr('关闭')),
          ),
        ],
      );
    },
  );
}
