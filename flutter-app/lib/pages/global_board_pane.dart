import 'dart:io';
import 'dart:typed_data';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/agent_state.dart';
import '../core/api_client.dart';
import '../core/errors.dart';
import '../core/models.dart';
import '../core/vendor_logos.dart' show VendorAvatar;
import '../theme/app_theme.dart';
import 'agents_page.dart' show uploadMimeFor;
import 'project_dialog.dart';
import 'task_detail_page.dart';
import '../core/l10n.dart';

/// 全局看板右侧抽屉 (双区: 共识与进度 + 任务板)。
///
/// 挂在工作台 (AgentsPage) 第三栏, 群聊与私聊时随时对照或一键复制引用;
/// 仅在宽屏桌面默认展开, 窄屏可手动展开/收起, 旧版 Hub 404 时温和降级。
class GlobalBoardPane extends ConsumerStatefulWidget {
  const GlobalBoardPane({
    super.key,
    required this.tasks,
    required this.onClose,
    this.refreshTick = 0,
    this.project,
    this.projectAgents = const <Agent>[],
    this.onTaskCreated,
    this.onRenameProject,
    this.vendorFor,
    this.approvals = const <Approval>[],
    this.onOpenAgentChat,
    this.onOpenTask,
  });

  final List<TaskItem> tasks;
  final VoidCallback onClose;
  final int refreshTick;
  final ProjectItem? project;
  final List<Agent> projectAgents;
  final VoidCallback? onTaskCreated;

  /// 已建项目更名入口（看板标题旁铅笔）；为空时不显示。
  final VoidCallback? onRenameProject;

  /// 头像 vendor 规则与成员列表同一份 (_vendorFor: 本地映射 >
  /// 订阅 vendor > product); 为空时退回 product。
  final String? Function(String agentId)? vendorFor;

  /// 参与成员状态派生用 (deriveAgentState 单一规则)。
  final List<Approval> approvals;

  /// 参与成员 chip 点开会话: 会话面在工作台 (AgentsPage) 内,
  /// 由调用方接线切到该成员私聊; 为空时 chip 点按明示未接线,
  /// 不假装已打开。
  final void Function(Agent agent)? onOpenAgentChat;

  /// 任务卡点开详情: 为空时默认 push TaskDetailPage。
  final void Function(TaskItem task)? onOpenTask;

  @override
  ConsumerState<GlobalBoardPane> createState() => _GlobalBoardPaneState();
}

class _GlobalBoardPaneState extends ConsumerState<GlobalBoardPane> {
  BlackboardData? _data;
  bool _loading = true;
  bool _unsupportedHub = false;
  String? _error;
  int _zoneIndex = 0; // 0: 共识与进度, 1: 任务板, 2: 项目材料
  List<SharedFile> _materials = const <SharedFile>[];
  bool _materialsBusy = false;
  String _selectedKind = 'fact';
  bool _posting = false;
  bool _composerOpen = false;
  // 共识加载更多: 后端 GET /blackboard 只有 limit (上限 100),
  // 无 cursor/offset, 靠放大 limit 拉更多; count>=limit 且
  // limit<100 才可能还有更多。
  int _limit = 30;
  bool _hasMore = false;
  bool _loadingMore = false;
  // stale: 已有数据时刷新失败保留旧数据 + 横幅重试, 不清屏。
  bool _stale = false;
  String? _materialsError;
  String _consensusKind = 'all'; // all/fact/rule/handoff_note/pinned
  String _consensusSort = 'newest'; // newest/oldest/pinned
  String _materialSort = 'newest'; // newest/oldest/name/size
  // 后端尚无共识编辑/删除、材料改名路由 (404/405) 后禁用入口。
  bool _consensusWriteUnsupported = false;
  bool _renameUnsupported = false;

  final TextEditingController _composer = TextEditingController();
  final TextEditingController _consensusSearch = TextEditingController();
  final TextEditingController _materialSearch = TextEditingController();

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(GlobalBoardPane oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.project?.projectId != widget.project?.projectId) {
      _load(silent: false);
    } else if (oldWidget.refreshTick != widget.refreshTick) {
      _load(silent: true);
    }
  }

  @override
  void dispose() {
    _composer.dispose();
    _consensusSearch.dispose();
    _materialSearch.dispose();
    super.dispose();
  }

  Future<void> _load({bool silent = false}) async {
    if (!silent && mounted) {
      setState(() {
        _loading = true;
        _error = null;
      });
    }
    try {
      final ApiClient api = ref.read(apiClientProvider);
      final BlackboardData data = await api.listBlackboard(
        limit: _limit,
        projectId: widget.project?.projectId,
      );
      if (!mounted) return;
      List<SharedFile> materials = _materials;
      String? materialsError;
      try {
        materials =
            (await api.listSharedFiles(projectId: widget.project?.projectId))
                .files
                .where(
                  (SharedFile f) =>
                      widget.project == null ||
                      f.projectId == widget.project!.projectId,
                )
                .toList();
      } catch (e) {
        // 材料拉取失败不挡看板, 但要明示 + 可重试, 不冒充为空。
        materialsError = e is ApiException ? e.message : tr('项目材料加载失败');
      }
      if (!mounted) return;
      setState(() {
        _data = data;
        _materials = materials;
        _materialsError = materialsError;
        _hasMore = data.count >= _limit && _limit < 100;
        _loading = false;
        _unsupportedHub = false;
        _error = null;
        _stale = false;
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      if (e.statusCode == 404 && _data == null) {
        setState(() {
          _loading = false;
          _unsupportedHub = true;
          _error = null;
        });
        return;
      }
      setState(() {
        _loading = false;
        // 已有旧数据: 标 stale 保留展示 + 横幅重试; 无数据才整屏报错。
        _stale = _data != null;
        _error = _data != null ? null : e.message;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _stale = _data != null;
        _error = _data != null ? null : e.toString();
      });
    }
  }

  Future<void> _loadMore() async {
    if (_loadingMore || !_hasMore) return;
    setState(() {
      _loadingMore = true;
      _limit = (_limit + 30).clamp(1, 100);
    });
    await _load(silent: true);
    if (mounted) setState(() => _loadingMore = false);
  }

  bool _isUnsupportedWrite(Object e) =>
      e is ApiException && (e.statusCode == 404 || e.statusCode == 405);

  Future<void> _submitPost() async {
    final String text = _composer.text.trim();
    if (text.isEmpty || _posting) return;
    setState(() => _posting = true);
    try {
      final ApiClient api = ref.read(apiClientProvider);
      final String key =
          'ui-bb-${DateTime.now().microsecondsSinceEpoch}-${text.hashCode}';
      await api.createBlackboardPost(
        content: text,
        kind: _selectedKind,
        projectId: widget.project?.projectId,
        clientIdempotencyKey: key,
      );
      if (!mounted) return;
      _composer.clear();
      _composerOpen = false;
      await _load(silent: true);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(tr('已发布到全局看板')), duration: Duration(seconds: 2)),
      );
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(trf('发布失败: {0}', <Object?>[e.message]))),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(trf('发布失败: {0}', <Object?>[e]))));
    } finally {
      if (mounted) setState(() => _posting = false);
    }
  }

  Future<void> _togglePin(BlackboardPost post) async {
    try {
      final ApiClient api = ref.read(apiClientProvider);
      await api.pinBlackboardPost(post.postId, pinned: !post.pinned);
      await _load(silent: true);
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(trf('操作失败: {0}', <Object?>[e.message]))),
      );
    }
  }

  Future<void> _copyQuote(BlackboardPost post) async {
    final String snippet = post.content.length > 120
        ? '${post.content.substring(0, 120)}...'
        : post.content;
    final String quote = trf('[看板引用 · {0}] {1}', <Object?>[
      post.kindLabel,
      snippet,
    ]);
    await Clipboard.setData(ClipboardData(text: quote));
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(tr('已复制引用内容，可直接粘贴到当前群聊或私聊')),
        duration: Duration(seconds: 2),
      ),
    );
  }

  List<TaskItem> get _activeTasks {
    const Set<String> closed = <String>{'completed', 'failed', 'cancelled'};
    final String? pid = widget.project?.projectId;
    return widget.tasks
        .where((TaskItem t) => !closed.contains(t.status.toLowerCase()))
        .where((TaskItem t) => pid == null || t.projectId == pid)
        .toList();
  }

  Future<void> _openQuickTask() async {
    final List<Agent> candidates = widget.projectAgents;
    if (candidates.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(tr('当前项目暂无成员，请先在顶部「管理成员」中添加 Agent'))),
      );
      return;
    }
    final ProjectTaskFormResult? res = await showProjectQuickTaskDialog(
      context,
      project: widget.project,
      candidateAgents: candidates,
    );
    if (res == null || !mounted) return;
    try {
      final ApiClient api = ref.read(apiClientProvider);
      await api.createTask(<String, dynamic>{
        'agent_id': res.agentId,
        'title': res.title,
        if (res.body.isNotEmpty) 'body': res.body,
        if (widget.project != null) 'project_id': widget.project!.projectId,
      });
      widget.onTaskCreated?.call();
      await _load(silent: true);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(trf('已派发任务给 @{0}', <Object?>[res.agentId]))),
      );
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(trf('派单失败: {0}', <Object?>[e.message]))),
      );
    }
  }

  void _snack(String text) {
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
  }

  /// 多文件上传: 逐个走 POST /files (后端单文件接口),
  /// 单个失败不挡其余, 结果汇总明示成功/失败数与失败名。
  Future<void> _uploadMaterial() async {
    if (_materialsBusy) return;
    final FilePickerResult? picked;
    try {
      picked = await FilePicker.platform.pickFiles(
        allowMultiple: true,
        withData: true,
      );
    } catch (_) {
      if (mounted) _snack(tr('上传失败: 无法打开文件选择'));
      return;
    }
    if (picked == null || picked.files.isEmpty || !mounted) return;
    setState(() => _materialsBusy = true);
    int ok = 0;
    final List<String> failed = <String>[];
    try {
      for (final PlatformFile file in picked.files) {
        final Uint8List? bytes = file.bytes;
        if (bytes == null) {
          failed.add(file.name);
          continue;
        }
        try {
          await ref
              .read(apiClientProvider)
              .uploadSharedFile(
                name: file.name,
                bytes: bytes,
                contentType: uploadMimeFor(file.name),
                projectId: widget.project?.projectId,
              );
          ok++;
        } catch (_) {
          failed.add(file.name);
        }
      }
      if (!mounted) return;
      _snack(
        failed.isEmpty
            ? trf('已上传 {0} 个文件', <Object?>[ok])
            : trf('已上传 {0} 个, 失败 {1} 个: {2}', <Object?>[
                ok,
                failed.length,
                failed.join(', '),
              ]),
      );
      await _load(silent: true);
    } finally {
      if (mounted) setState(() => _materialsBusy = false);
    }
  }

  Future<void> _importWebMaterial() async {
    final TextEditingController urlCtl = TextEditingController();
    final TextEditingController titleCtl = TextEditingController();
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(tr('添加网页材料')),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            TextField(
              key: const Key('material-url-input'),
              controller: urlCtl,
              decoration: InputDecoration(hintText: tr('粘贴 http 或 https 网页链接')),
            ),
            TextField(
              controller: titleCtl,
              decoration: InputDecoration(hintText: tr('标题 (可空)')),
            ),
          ],
        ),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: Text(tr('取消')),
          ),
          FilledButton(
            key: const Key('material-url-submit'),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: Text(tr('添加')),
          ),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    setState(() => _materialsBusy = true);
    try {
      await ref
          .read(apiClientProvider)
          .importWebMaterial(
            url: urlCtl.text.trim(),
            title: titleCtl.text.trim(),
            projectId: widget.project?.projectId,
          );
      if (!mounted) return;
      _snack(tr('已添加网页材料'));
      await _load(silent: true);
    } on ApiException catch (e) {
      if (mounted) _snack(trf('添加失败: {0}', <Object?>[e.message]));
    } catch (_) {
      if (mounted) _snack(tr('添加失败, 请重试'));
    } finally {
      if (mounted) setState(() => _materialsBusy = false);
    }
  }

  Future<void> _downloadMaterial(SharedFile file) async {
    try {
      final Uint8List bytes = await ref
          .read(apiClientProvider)
          .downloadSharedFile(file.fileId);
      final String? path = await FilePicker.platform.saveFile(
        dialogTitle: tr('保存文件'),
        fileName: file.name,
      );
      if (path == null || !mounted) return;
      await File(path).writeAsBytes(bytes, flush: true);
      if (mounted) _snack(trf('已保存到 {0}', <Object?>[path]));
    } on ApiException catch (e) {
      if (mounted) _snack(trf('下载失败: {0}', <Object?>[e.message]));
    } catch (_) {
      if (mounted) _snack(tr('下载失败, 请重试'));
    }
  }

  /// 网页材料打开: 只放行 http/https 且无空白/引号的 URL,
  /// 走系统默认浏览器 (无 url_launcher 依赖); 失败明示并留复制入口。
  Future<void> _openWebMaterial(SharedFile file) async {
    final Uri? uri = Uri.tryParse(file.sourceUrl.trim());
    if (uri == null ||
        (uri.scheme != 'http' && uri.scheme != 'https') ||
        uri.host.isEmpty ||
        file.sourceUrl.contains(RegExp(r'[\s"]'))) {
      _snack(tr('链接不合法, 无法打开'));
      return;
    }
    try {
      final ProcessResult r = Platform.isWindows
          ? await Process.run('rundll32', <String>[
              'url.dll,FileProtocolHandler',
              uri.toString(),
            ])
          : Platform.isMacOS
          ? await Process.run('open', <String>[uri.toString()])
          : await Process.run('xdg-open', <String>[uri.toString()]);
      if (r.exitCode != 0 && mounted) {
        _snack(tr('打开网页失败, 可复制链接手动打开'));
      }
    } catch (_) {
      if (mounted) _snack(tr('打开网页失败, 可复制链接手动打开'));
    }
  }

  Future<void> _deleteMaterial(SharedFile file) async {
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(tr('删除材料')),
        content: Text(trf('确定删除「{0}」? 删除后不能恢复。', <Object?>[file.name])),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: Text(tr('取消')),
          ),
          FilledButton(
            key: const Key('material-delete-confirm'),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: Text(tr('删除')),
          ),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    try {
      await ref.read(apiClientProvider).deleteSharedFile(file.fileId);
      if (!mounted) return;
      _snack(trf('已删除 {0}', <Object?>[file.name]));
      await _load(silent: true);
    } on ApiException catch (e) {
      if (mounted) _snack(trf('删除失败: {0}', <Object?>[e.message]));
    } catch (_) {
      if (mounted) _snack(tr('删除失败, 请重试'));
    }
  }

  Future<void> _renameMaterial(SharedFile file) async {
    if (_renameUnsupported) {
      _snack(tr('当前 Hub 暂不支持材料改名, 升级 Hub 后可用'));
      return;
    }
    final TextEditingController ctl = TextEditingController(text: file.name);
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(tr('材料改名')),
        content: TextField(
          key: const Key('material-rename-input'),
          controller: ctl,
          decoration: InputDecoration(hintText: tr('新名称')),
        ),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: Text(tr('取消')),
          ),
          FilledButton(
            key: const Key('material-rename-submit'),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: Text(tr('保存')),
          ),
        ],
      ),
    );
    final String name = ctl.text.trim();
    ctl.dispose();
    if (ok != true || name.isEmpty || name == file.name || !mounted) return;
    try {
      await ref.read(apiClientProvider).renameSharedFile(file.fileId, name);
      if (!mounted) return;
      _snack(trf('已改名为 {0}', <Object?>[name]));
      await _load(silent: true);
    } catch (e) {
      if (!mounted) return;
      if (_isUnsupportedWrite(e)) {
        setState(() => _renameUnsupported = true);
        _snack(tr('当前 Hub 暂不支持材料改名, 升级 Hub 后可用'));
      } else {
        _snack(trf('改名失败: {0}', <Object?>[e is ApiException ? e.message : e]));
      }
    }
  }

  List<Widget> _materialMetaRows(SharedFile file) {
    String row(String k, String v) => '$k: $v';
    return <Widget>[
      Text(row(tr('类型'), file.isWeb ? tr('网页链接') : file.contentType)),
      if (!file.isWeb) Text(row(tr('大小'), formatFileSize(file.size))),
      Text(row(tr('上传者'), file.uploaderLabel)),
      if (file.createdAt != null)
        Text(
          row(
            tr('上传时间'),
            file.createdAt!.toLocal().toString().substring(0, 19),
          ),
        ),
      if (file.sha256.isNotEmpty) SelectableText(row('SHA256', file.sha256)),
      if (file.projectId != null && file.projectId!.isNotEmpty)
        Text(row(tr('项目'), file.projectId!)),
    ];
  }

  /// 材料预览: 网页给 URL + 打开/复制; 图片给图 + 元数据;
  /// 其他给完整元数据 + 下载 (不假装能内嵌预览)。
  Future<void> _previewMaterial(SharedFile file) async {
    final String ext = file.name.contains('.')
        ? file.name.substring(file.name.lastIndexOf('.') + 1).toLowerCase()
        : '';
    final bool isImage =
        !file.isWeb &&
        <String>{'png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp'}.contains(ext);
    await showDialog<void>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(file.name),
        content: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 560, maxHeight: 460),
          child: SingleChildScrollView(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: <Widget>[
                if (file.isWeb) ...<Widget>[
                  SelectableText(
                    file.sourceUrl,
                    key: const Key('material-preview-url'),
                  ),
                  const SizedBox(height: AppSpacing.sm),
                ],
                if (isImage)
                  FutureBuilder<Uint8List>(
                    future: ref
                        .read(apiClientProvider)
                        .downloadSharedFile(file.fileId),
                    builder: (BuildContext c, AsyncSnapshot<Uint8List> snap) =>
                        snap.hasData
                        ? Image.memory(snap.data!)
                        : snap.hasError
                        ? Text(tr('图片加载失败, 可下载查看'))
                        : const CircularProgressIndicator(),
                  ),
                if (isImage) const SizedBox(height: AppSpacing.sm),
                ..._materialMetaRows(file),
              ],
            ),
          ),
        ),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: Text(tr('关闭')),
          ),
          if (file.isWeb) ...<Widget>[
            TextButton(
              key: const Key('material-copy-url'),
              onPressed: () async {
                await Clipboard.setData(ClipboardData(text: file.sourceUrl));
                if (mounted) _snack(tr('已复制链接'));
              },
              child: Text(tr('复制链接')),
            ),
            FilledButton(
              key: const Key('material-open-url'),
              onPressed: () {
                Navigator.of(ctx).pop();
                _openWebMaterial(file);
              },
              child: Text(tr('打开网页')),
            ),
          ] else
            FilledButton(
              key: const Key('material-preview-download'),
              onPressed: () {
                Navigator.of(ctx).pop();
                _downloadMaterial(file);
              },
              child: Text(tr('下载')),
            ),
        ],
      ),
    );
  }

  Future<void> _editConsensus(BlackboardPost post) async {
    if (_consensusWriteUnsupported) {
      _snack(tr('当前 Hub 暂不支持编辑/删除共识, 升级 Hub 后可用'));
      return;
    }
    final TextEditingController titleCtl = TextEditingController(
      text: post.title,
    );
    final TextEditingController contentCtl = TextEditingController(
      text: post.content,
    );
    String kind = post.kind;
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => StatefulBuilder(
        builder: (BuildContext c, StateSetter setLocal) => AlertDialog(
          title: Text(tr('编辑共识')),
          content: SizedBox(
            width: 480,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: <Widget>[
                TextField(
                  key: const Key('consensus-edit-title'),
                  controller: titleCtl,
                  decoration: InputDecoration(labelText: tr('标题 (可空)')),
                ),
                TextField(
                  key: const Key('consensus-edit-content'),
                  controller: contentCtl,
                  minLines: 3,
                  maxLines: 8,
                  decoration: InputDecoration(labelText: tr('内容')),
                ),
                DropdownButtonFormField<String>(
                  initialValue:
                      <String>{'fact', 'rule', 'handoff_note'}.contains(kind)
                      ? kind
                      : 'fact',
                  decoration: InputDecoration(labelText: tr('类别')),
                  items: <DropdownMenuItem<String>>[
                    DropdownMenuItem(value: 'fact', child: Text(tr('共识'))),
                    DropdownMenuItem(value: 'rule', child: Text(tr('规范'))),
                    DropdownMenuItem(
                      value: 'handoff_note',
                      child: Text(tr('交接')),
                    ),
                  ],
                  onChanged: (String? v) => setLocal(() => kind = v ?? 'fact'),
                ),
              ],
            ),
          ),
          actions: <Widget>[
            TextButton(
              onPressed: () => Navigator.of(ctx).pop(false),
              child: Text(tr('取消')),
            ),
            FilledButton(
              key: const Key('consensus-edit-submit'),
              onPressed: () => Navigator.of(ctx).pop(true),
              child: Text(tr('保存')),
            ),
          ],
        ),
      ),
    );
    final String content = contentCtl.text.trim();
    final String title = titleCtl.text.trim();
    titleCtl.dispose();
    contentCtl.dispose();
    if (ok != true || !mounted) return;
    if (content.isEmpty) {
      _snack(tr('内容不能为空'));
      return;
    }
    try {
      await ref
          .read(apiClientProvider)
          .updateBlackboardPost(
            post.postId,
            title: title,
            content: content,
            kind: kind,
          );
      if (!mounted) return;
      _snack(tr('已保存'));
      await _load(silent: true);
    } catch (e) {
      if (!mounted) return;
      if (_isUnsupportedWrite(e)) {
        setState(() => _consensusWriteUnsupported = true);
        _snack(tr('当前 Hub 暂不支持编辑/删除共识, 升级 Hub 后可用'));
      } else {
        _snack(trf('保存失败: {0}', <Object?>[e is ApiException ? e.message : e]));
      }
    }
  }

  Future<void> _deleteConsensus(BlackboardPost post) async {
    if (_consensusWriteUnsupported) {
      _snack(tr('当前 Hub 暂不支持编辑/删除共识, 升级 Hub 后可用'));
      return;
    }
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(tr('删除共识')),
        content: Text(tr('确定删除这条共识? 删除后不能恢复。')),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: Text(tr('取消')),
          ),
          FilledButton(
            key: const Key('consensus-delete-confirm'),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: Text(tr('删除')),
          ),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    try {
      await ref.read(apiClientProvider).deleteBlackboardPost(post.postId);
      if (!mounted) return;
      _snack(tr('已删除'));
      await _load(silent: true);
    } catch (e) {
      if (!mounted) return;
      if (_isUnsupportedWrite(e)) {
        setState(() => _consensusWriteUnsupported = true);
        _snack(tr('当前 Hub 暂不支持编辑/删除共识, 升级 Hub 后可用'));
      } else {
        _snack(trf('删除失败: {0}', <Object?>[e is ApiException ? e.message : e]));
      }
    }
  }

  /// 共识卡详情: 全文 + 元数据 + 置顶/复制/编辑/删除。
  /// 编辑/删除在 Hub 不支持时禁用并给原因 (不隐藏不假成功)。
  Future<void> _openConsensusDetail(BlackboardPost post) async {
    await showDialog<void>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(post.title.isEmpty ? post.kindLabel : post.title),
        content: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 560, maxHeight: 460),
          child: SingleChildScrollView(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: <Widget>[
                Text(
                  <String>[
                    post.kindLabel,
                    post.author == 'owner' ? tr('主人') : post.author,
                    if (post.pinned) tr('置顶'),
                    if (post.createdAt != null)
                      post.createdAt!.toLocal().toString().substring(0, 19),
                  ].join(' · '),
                  style: Theme.of(ctx).textTheme.labelSmall,
                ),
                const SizedBox(height: AppSpacing.sm),
                SelectableText(
                  post.content,
                  key: const Key('consensus-detail-content'),
                ),
                if (post.mentions.isNotEmpty) ...<Widget>[
                  const SizedBox(height: AppSpacing.sm),
                  Text(
                    trf('点名: {0}', <Object?>[
                      post.mentions.map((String m) => '@$m').join(' '),
                    ]),
                  ),
                ],
                if (post.taskId != null && post.taskId!.isNotEmpty)
                  Text(trf('关联任务: {0}', <Object?>[post.taskId])),
                if (_consensusWriteUnsupported) ...<Widget>[
                  const SizedBox(height: AppSpacing.sm),
                  Text(
                    tr('当前 Hub 暂不支持编辑/删除共识, 升级 Hub 后可用'),
                    key: const Key('consensus-write-unsupported'),
                    style: Theme.of(ctx).textTheme.labelSmall,
                  ),
                ],
              ],
            ),
          ),
        ),
        actions: <Widget>[
          TextButton(
            onPressed: () {
              Navigator.of(ctx).pop();
              _togglePin(post);
            },
            child: Text(post.pinned ? tr('取消置顶') : tr('置顶')),
          ),
          TextButton(
            onPressed: () => _copyQuote(post),
            child: Text(tr('复制引用')),
          ),
          TextButton(
            key: const Key('consensus-detail-delete'),
            onPressed: _consensusWriteUnsupported
                ? null
                : () {
                    Navigator.of(ctx).pop();
                    _deleteConsensus(post);
                  },
            child: Text(tr('删除')),
          ),
          FilledButton(
            key: const Key('consensus-detail-edit'),
            onPressed: _consensusWriteUnsupported
                ? null
                : () {
                    Navigator.of(ctx).pop();
                    _editConsensus(post);
                  },
            child: Text(tr('编辑')),
          ),
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: Text(tr('关闭')),
          ),
        ],
      ),
    );
  }

  List<BlackboardPost> _visibleConsensus(List<BlackboardPost> posts) {
    final String q = _consensusSearch.text.trim().toLowerCase();
    final List<BlackboardPost> list = posts.where((BlackboardPost p) {
      if (_consensusKind == 'pinned' && !p.pinned) return false;
      if (_consensusKind != 'all' &&
          _consensusKind != 'pinned' &&
          p.kind != _consensusKind) {
        return false;
      }
      if (q.isEmpty) return true;
      return p.title.toLowerCase().contains(q) ||
          p.content.toLowerCase().contains(q) ||
          p.author.toLowerCase().contains(q);
    }).toList();
    int byTime(BlackboardPost a, BlackboardPost b) =>
        (a.createdAt ?? DateTime(1970)).compareTo(
          b.createdAt ?? DateTime(1970),
        );
    switch (_consensusSort) {
      case 'oldest':
        list.sort(byTime);
      case 'pinned':
        list.sort((BlackboardPost a, BlackboardPost b) {
          if (a.pinned != b.pinned) return a.pinned ? -1 : 1;
          return byTime(b, a);
        });
      default:
        list.sort((BlackboardPost a, BlackboardPost b) => byTime(b, a));
    }
    return list;
  }

  List<SharedFile> get _visibleMaterials {
    final String q = _materialSearch.text.trim().toLowerCase();
    final List<SharedFile> list = _materials.where((SharedFile f) {
      if (q.isEmpty) return true;
      return f.name.toLowerCase().contains(q) ||
          f.sourceUrl.toLowerCase().contains(q) ||
          f.uploaderLabel.toLowerCase().contains(q);
    }).toList();
    int byTime(SharedFile a, SharedFile b) => (a.createdAt ?? DateTime(1970))
        .compareTo(b.createdAt ?? DateTime(1970));
    switch (_materialSort) {
      case 'oldest':
        list.sort(byTime);
      case 'name':
        list.sort(
          (SharedFile a, SharedFile b) =>
              a.name.toLowerCase().compareTo(b.name.toLowerCase()),
        );
      case 'size':
        list.sort((SharedFile a, SharedFile b) => b.size.compareTo(a.size));
      default:
        list.sort((SharedFile a, SharedFile b) => byTime(b, a));
    }
    return list;
  }

  Future<void> _openTask(TaskItem task) async {
    if (widget.onOpenTask != null) {
      widget.onOpenTask!(task);
      return;
    }
    await Navigator.of(context).push(
      MaterialPageRoute<void>(
        builder: (_) => TaskDetailPage(taskId: task.taskId),
      ),
    );
    if (mounted) await _load(silent: true);
  }

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final List<BlackboardPost> consensus =
        _data?.consensusProgress ?? const <BlackboardPost>[];
    final List<BlackboardPost> notices =
        _data?.taskNotices ?? const <BlackboardPost>[];
    final List<TaskItem> activeTasks = _activeTasks;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        // Header
        Padding(
          padding: const EdgeInsets.fromLTRB(
            AppSpacing.md,
            AppSpacing.sm,
            AppSpacing.xs,
            AppSpacing.sm,
          ),
          child: Row(
            children: <Widget>[
              const Icon(
                Icons.dashboard_outlined,
                size: 18,
                color: AppColors.accent,
              ),
              const SizedBox(width: AppSpacing.xs),
              Expanded(
                child: Text(
                  widget.project != null
                      ? trf('项目看板 · {0}', <Object?>[widget.project!.name])
                      : tr('全局看板'),
                  style: theme.textTheme.titleSmall,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              if (widget.project != null && widget.onRenameProject != null)
                IconButton(
                  key: const Key('project-rename-button'),
                  tooltip: tr('项目更名'),
                  iconSize: 16,
                  visualDensity: VisualDensity.compact,
                  onPressed: widget.onRenameProject,
                  icon: const Icon(Icons.edit_outlined),
                ),
              IconButton(
                key: const Key('global-board-refresh'),
                tooltip: tr('刷新全局看板'),
                iconSize: 18,
                visualDensity: VisualDensity.compact,
                onPressed: () => _load(),
                icon: const Icon(Icons.refresh),
              ),
              IconButton(
                key: const Key('global-board-close'),
                tooltip: tr('收起全局看板'),
                iconSize: 18,
                visualDensity: VisualDensity.compact,
                onPressed: widget.onClose,
                icon: const Icon(Icons.close),
              ),
            ],
          ),
        ),
        // #zni0y5: 项目看板参与成员 (头像/名字/在线状态), 数据即调用方
        // 已按 project.memberAgentIds 过滤传入的 projectAgents。
        if (widget.project != null || widget.projectAgents.isNotEmpty)
          Padding(
            key: const Key('project-board-members'),
            padding: const EdgeInsets.fromLTRB(
              AppSpacing.md,
              0,
              AppSpacing.md,
              AppSpacing.sm,
            ),
            child: widget.projectAgents.isEmpty
                ? Text(tr('暂无参与成员'), style: theme.textTheme.labelMedium)
                : Wrap(
                    spacing: AppSpacing.sm,
                    runSpacing: AppSpacing.xs,
                    children: <Widget>[
                      for (final Agent a in widget.projectAgents)
                        _ProjectMemberChip(
                          onTap: () {
                            if (widget.onOpenAgentChat != null) {
                              widget.onOpenAgentChat!(a);
                            } else {
                              _snack(tr('会话入口未接线, 请从左侧成员列表打开会话'));
                            }
                          },
                          agent: a,
                          vendor:
                              widget.vendorFor?.call(a.agentId) ??
                              (a.product.isEmpty ? null : a.product),
                          state: deriveAgentState(
                            a,
                            widget.tasks,
                            widget.approvals,
                          ),
                          hasPendingApproval: widget.approvals.any(
                            (Approval ap) =>
                                ap.status == 'pending' &&
                                ap.target == a.agentId,
                          ),
                        ),
                    ],
                  ),
          ),
        if (_stale)
          Padding(
            key: const Key('global-board-stale'),
            padding: const EdgeInsets.fromLTRB(
              AppSpacing.md,
              0,
              AppSpacing.md,
              AppSpacing.sm,
            ),
            child: Row(
              children: <Widget>[
                Expanded(
                  child: Text(
                    tr('刷新失败, 显示的是上次数据'),
                    style: theme.textTheme.labelSmall?.copyWith(
                      color: AppColors.statusAmber,
                    ),
                  ),
                ),
                TextButton(
                  key: const Key('global-board-stale-retry'),
                  onPressed: () => _load(silent: true),
                  child: Text(tr('重试刷新')),
                ),
              ],
            ),
          ),
        // Two-zone tab switcher
        Padding(
          padding: const EdgeInsets.fromLTRB(
            AppSpacing.md,
            0,
            AppSpacing.md,
            AppSpacing.sm,
          ),
          child: Row(
            children: <Widget>[
              Expanded(
                child: _ZoneTabButton(
                  key: const Key('board-zone-consensus'),
                  label: trf('共识与进度 ({0})', <Object?>[consensus.length]),
                  selected: _zoneIndex == 0,
                  onTap: () => setState(() => _zoneIndex = 0),
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              const SizedBox(width: AppSpacing.sm),
              Expanded(
                child: _ZoneTabButton(
                  key: const Key('board-zone-materials'),
                  label: trf('项目材料 ({0})', <Object?>[_materials.length]),
                  selected: _zoneIndex == 2,
                  onTap: () => setState(() => _zoneIndex = 2),
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              Expanded(
                child: _ZoneTabButton(
                  key: const Key('board-zone-tasks'),
                  label: trf('任务板 ({0})', <Object?>[activeTasks.length]),
                  selected: _zoneIndex == 1,
                  onTap: () => setState(() => _zoneIndex = 1),
                ),
              ),
            ],
          ),
        ),
        Divider(height: 1, color: theme.dividerColor),
        // Body
        Expanded(
          child: _loading
              ? const Center(child: CircularProgressIndicator(strokeWidth: 2))
              : _unsupportedHub
              ? Center(
                  child: Padding(
                    padding: const EdgeInsets.all(AppSpacing.lg),
                    child: Text(
                      tr('当前连接的 Hub 版本暂不支持全局看板接口，升级 Hub 后自动启用。'),
                      textAlign: TextAlign.center,
                      style: theme.textTheme.labelMedium,
                    ),
                  ),
                )
              : _error != null
              ? Center(
                  child: Padding(
                    padding: const EdgeInsets.all(AppSpacing.lg),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: <Widget>[
                        Text(
                          _error!,
                          textAlign: TextAlign.center,
                          style: theme.textTheme.labelMedium,
                        ),
                        const SizedBox(height: AppSpacing.sm),
                        OutlinedButton(onPressed: _load, child: Text(tr('重试'))),
                      ],
                    ),
                  ),
                )
              : _zoneIndex == 0
              ? _buildConsensusList(context, consensus)
              : _zoneIndex == 2
              ? _buildMaterialsList(context)
              : _buildTaskBoardList(context, activeTasks, notices),
        ),
        // Bottom Composer (collapsible so reading space is maximized)
        if (_zoneIndex == 0 && !_unsupportedHub) ...<Widget>[
          Divider(height: 1, color: theme.dividerColor),
          Padding(
            padding: const EdgeInsets.all(AppSpacing.sm),
            child: !_composerOpen
                ? OutlinedButton.icon(
                    key: const Key('board-composer-open'),
                    onPressed: () => setState(() => _composerOpen = true),
                    icon: const Icon(Icons.add, size: 16),
                    label: Text(tr('发布共识 / 进度')),
                  )
                : Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: <Widget>[
                      Row(
                        children: <Widget>[
                          _KindChip(
                            label: tr('共识'),
                            selected: _selectedKind == 'fact',
                            onTap: () => setState(() => _selectedKind = 'fact'),
                          ),
                          const SizedBox(width: AppSpacing.xs),
                          _KindChip(
                            label: tr('规范'),
                            selected: _selectedKind == 'rule',
                            onTap: () => setState(() => _selectedKind = 'rule'),
                          ),
                          const SizedBox(width: AppSpacing.xs),
                          _KindChip(
                            label: tr('交接'),
                            selected: _selectedKind == 'handoff_note',
                            onTap: () =>
                                setState(() => _selectedKind = 'handoff_note'),
                          ),
                          const SizedBox(width: AppSpacing.xs),
                          OutlinedButton(
                            key: const Key('board-mention-all'),
                            onPressed: () {
                              // Hub 把 @全体 展开为全体成员 (除发送者)
                              // 并 urgent 唤醒; 这里只插入 token。
                              final String cur = _composer.text;
                              if (cur.contains('@全体')) return;
                              _composer.text = cur.isEmpty
                                  ? '@全体 '
                                  : '${cur.trimRight()} @全体 ';
                              _composer.selection = TextSelection.collapsed(
                                offset: _composer.text.length,
                              );
                            },
                            child: Text(tr('@全体')),
                          ),
                          const Spacer(),
                          IconButton(
                            tooltip: tr('收起输入'),
                            iconSize: 16,
                            visualDensity: VisualDensity.compact,
                            padding: EdgeInsets.zero,
                            constraints: const BoxConstraints(
                              minWidth: 24,
                              minHeight: 24,
                            ),
                            onPressed: () =>
                                setState(() => _composerOpen = false),
                            icon: const Icon(Icons.close),
                          ),
                        ],
                      ),
                      const SizedBox(height: AppSpacing.xs),
                      Row(
                        children: <Widget>[
                          Expanded(
                            child: TextField(
                              key: const Key('board-composer-input'),
                              controller: _composer,
                              minLines: 1,
                              maxLines: 3,
                              textInputAction: TextInputAction.send,
                              onSubmitted: (_) => _submitPost(),
                              decoration: InputDecoration(
                                isDense: true,
                                hintText: tr('发布共识、项目进度或规范...'),
                                contentPadding: EdgeInsets.symmetric(
                                  horizontal: AppSpacing.sm,
                                  vertical: AppSpacing.sm,
                                ),
                              ),
                            ),
                          ),
                          const SizedBox(width: AppSpacing.xs),
                          FilledButton(
                            key: const Key('board-composer-submit'),
                            onPressed: _posting ? null : _submitPost,
                            style: FilledButton.styleFrom(
                              padding: const EdgeInsets.symmetric(
                                horizontal: AppSpacing.md,
                                vertical: AppSpacing.sm,
                              ),
                            ),
                            child: Text(_posting ? '...' : tr('发布')),
                          ),
                        ],
                      ),
                    ],
                  ),
          ),
        ],
        if (_zoneIndex == 2 && !_unsupportedHub) ...<Widget>[
          Divider(height: 1, color: theme.dividerColor),
          Padding(
            padding: const EdgeInsets.all(AppSpacing.sm),
            child: Row(
              children: <Widget>[
                Expanded(
                  child: FilledButton.icon(
                    key: const Key('board-material-upload'),
                    onPressed: _materialsBusy ? null : _uploadMaterial,
                    icon: const Icon(Icons.upload_file_outlined, size: 16),
                    label: Text(tr('上传文件')),
                  ),
                ),
                const SizedBox(width: AppSpacing.sm),
                Expanded(
                  child: OutlinedButton.icon(
                    key: const Key('board-material-url'),
                    onPressed: _materialsBusy ? null : _importWebMaterial,
                    icon: const Icon(Icons.link, size: 16),
                    label: Text(tr('添加网页')),
                  ),
                ),
              ],
            ),
          ),
        ],
        if (_zoneIndex == 1 && !_unsupportedHub) ...<Widget>[
          Divider(height: 1, color: theme.dividerColor),
          Padding(
            padding: const EdgeInsets.all(AppSpacing.sm),
            child: OutlinedButton.icon(
              key: const Key('board-quick-task-button'),
              onPressed: _openQuickTask,
              icon: const Icon(Icons.add_task, size: 16),
              label: Text(widget.project != null ? tr('发布项目任务') : tr('快速发布任务')),
            ),
          ),
        ],
      ],
    );
  }

  Widget _buildConsensusList(BuildContext context, List<BlackboardPost> posts) {
    final ThemeData theme = Theme.of(context);
    final List<BlackboardPost> visible = _visibleConsensus(posts);
    final Widget toolbar = Padding(
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.sm,
        AppSpacing.sm,
        AppSpacing.sm,
        0,
      ),
      child: Column(
        children: <Widget>[
          TextField(
            key: const Key('consensus-search'),
            controller: _consensusSearch,
            onChanged: (_) => setState(() {}),
            decoration: InputDecoration(
              isDense: true,
              hintText: tr('搜索共识 (标题/内容/作者)'),
              prefixIcon: const Icon(Icons.search, size: 16),
            ),
          ),
          Row(
            children: <Widget>[
              Expanded(
                child: SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: Row(
                    children: <Widget>[
                      for (final (String, String) f in <(String, String)>[
                        ('all', tr('全部类别')),
                        ('fact', tr('只看共识')),
                        ('rule', tr('只看规范')),
                        ('handoff_note', tr('只看交接')),
                        ('pinned', tr('只看置顶')),
                      ])
                        Padding(
                          padding: const EdgeInsets.only(right: AppSpacing.xs),
                          child: ChoiceChip(
                            key: Key('consensus-filter-${f.$1}'),
                            label: Text(f.$2),
                            selected: _consensusKind == f.$1,
                            onSelected: (_) =>
                                setState(() => _consensusKind = f.$1),
                          ),
                        ),
                    ],
                  ),
                ),
              ),
              DropdownButton<String>(
                key: const Key('consensus-sort'),
                value: _consensusSort,
                items: <DropdownMenuItem<String>>[
                  DropdownMenuItem(value: 'newest', child: Text(tr('最新优先'))),
                  DropdownMenuItem(value: 'oldest', child: Text(tr('最旧优先'))),
                  DropdownMenuItem(value: 'pinned', child: Text(tr('置顶优先'))),
                ],
                onChanged: (String? v) =>
                    setState(() => _consensusSort = v ?? 'newest'),
              ),
            ],
          ),
        ],
      ),
    );
    if (posts.isEmpty) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(AppSpacing.lg),
          child: Text(
            tr('暂无共识与进度记录。\n在下方发布后，所有成员与群聊小组均可对照查看。'),
            textAlign: TextAlign.center,
            style: theme.textTheme.labelMedium,
          ),
        ),
      );
    }
    return Column(
      children: <Widget>[
        toolbar,
        Expanded(
          child: visible.isEmpty
              ? Center(child: Text(tr('没有符合搜索/筛选的共识')))
              : ListView.separated(
                  padding: const EdgeInsets.all(AppSpacing.sm),
                  itemCount: visible.length + (_hasMore ? 1 : 0),
                  separatorBuilder: (_, __) =>
                      const SizedBox(height: AppSpacing.sm),
                  itemBuilder: (BuildContext context, int index) {
                    if (index >= visible.length) {
                      return OutlinedButton(
                        key: const Key('consensus-load-more'),
                        onPressed: _loadingMore ? null : _loadMore,
                        child: Text(_loadingMore ? tr('加载中…') : tr('加载更多')),
                      );
                    }
                    final BlackboardPost p = visible[index];
                    return InkWell(
                      key: Key('consensus-card-${p.postId}'),
                      onTap: () => _openConsensusDetail(p),
                      borderRadius: BorderRadius.circular(AppRadius.small),
                      child: Container(
                        padding: const EdgeInsets.all(AppSpacing.sm),
                        decoration: BoxDecoration(
                          borderRadius: BorderRadius.circular(AppRadius.small),
                          border: Border.all(
                            color: p.pinned
                                ? AppColors.accent.withValues(alpha: 0.45)
                                : theme.dividerColor,
                          ),
                          color: p.pinned
                              ? AppColors.accent.withValues(alpha: 0.08)
                              : theme.colorScheme.surface.withValues(
                                  alpha: 0.35,
                                ),
                        ),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: <Widget>[
                            Row(
                              children: <Widget>[
                                Container(
                                  padding: const EdgeInsets.symmetric(
                                    horizontal: 6,
                                    vertical: 2,
                                  ),
                                  decoration: BoxDecoration(
                                    borderRadius: BorderRadius.circular(6),
                                    color: AppColors.accent.withValues(
                                      alpha: 0.16,
                                    ),
                                  ),
                                  child: Text(
                                    p.pinned
                                        ? trf('置顶 · {0}', <Object?>[
                                            p.kindLabel,
                                          ])
                                        : p.kindLabel,
                                    style: theme.textTheme.labelSmall?.copyWith(
                                      color: AppColors.accent,
                                      fontWeight: FontWeight.w600,
                                    ),
                                  ),
                                ),
                                const SizedBox(width: AppSpacing.xs),
                                Expanded(
                                  child: Text(
                                    p.author == 'owner' ? tr('主人') : p.author,
                                    style: theme.textTheme.labelSmall,
                                    maxLines: 1,
                                    overflow: TextOverflow.ellipsis,
                                  ),
                                ),
                                IconButton(
                                  tooltip: p.pinned ? tr('取消置顶') : tr('置顶'),
                                  iconSize: 15,
                                  visualDensity: VisualDensity.compact,
                                  padding: EdgeInsets.zero,
                                  constraints: const BoxConstraints(
                                    minWidth: 24,
                                    minHeight: 24,
                                  ),
                                  onPressed: () => _togglePin(p),
                                  icon: Icon(
                                    p.pinned
                                        ? Icons.push_pin
                                        : Icons.push_pin_outlined,
                                    color: p.pinned ? AppColors.accent : null,
                                  ),
                                ),
                                IconButton(
                                  tooltip: tr('复制引用到当前对话'),
                                  iconSize: 15,
                                  visualDensity: VisualDensity.compact,
                                  padding: EdgeInsets.zero,
                                  constraints: const BoxConstraints(
                                    minWidth: 24,
                                    minHeight: 24,
                                  ),
                                  onPressed: () => _copyQuote(p),
                                  icon: const Icon(Icons.format_quote_outlined),
                                ),
                              ],
                            ),
                            if (p.title.isNotEmpty) ...<Widget>[
                              const SizedBox(height: AppSpacing.xs),
                              Text(
                                p.title,
                                style: theme.textTheme.bodyMedium?.copyWith(
                                  fontWeight: FontWeight.w600,
                                ),
                              ),
                            ],
                            const SizedBox(height: AppSpacing.xs),
                            SelectableText(
                              p.content,
                              style: theme.textTheme.bodySmall,
                              maxLines: 6,
                            ),
                          ],
                        ),
                      ),
                    );
                  },
                ),
        ),
      ],
    );
  }

  Widget _buildMaterialsList(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final List<SharedFile> visible = _visibleMaterials;
    return Column(
      children: <Widget>[
        Padding(
          padding: const EdgeInsets.fromLTRB(
            AppSpacing.sm,
            AppSpacing.sm,
            AppSpacing.sm,
            0,
          ),
          child: Row(
            children: <Widget>[
              Expanded(
                child: TextField(
                  key: const Key('material-search'),
                  controller: _materialSearch,
                  onChanged: (_) => setState(() {}),
                  decoration: InputDecoration(
                    isDense: true,
                    hintText: tr('搜索材料 (名称/链接/上传者)'),
                    prefixIcon: const Icon(Icons.search, size: 16),
                  ),
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              DropdownButton<String>(
                key: const Key('material-sort'),
                value: _materialSort,
                items: <DropdownMenuItem<String>>[
                  DropdownMenuItem(value: 'newest', child: Text(tr('最新优先'))),
                  DropdownMenuItem(value: 'oldest', child: Text(tr('最旧优先'))),
                  DropdownMenuItem(value: 'name', child: Text(tr('按名称'))),
                  DropdownMenuItem(value: 'size', child: Text(tr('按大小'))),
                ],
                onChanged: (String? v) =>
                    setState(() => _materialSort = v ?? 'newest'),
              ),
            ],
          ),
        ),
        if (_materialsError != null)
          Padding(
            key: const Key('materials-stale'),
            padding: const EdgeInsets.fromLTRB(
              AppSpacing.md,
              AppSpacing.xs,
              AppSpacing.md,
              0,
            ),
            child: Row(
              children: <Widget>[
                Expanded(
                  child: Text(
                    trf('材料刷新失败: {0}', <Object?>[_materialsError]),
                    style: theme.textTheme.labelSmall?.copyWith(
                      color: AppColors.statusAmber,
                    ),
                  ),
                ),
                TextButton(
                  key: const Key('materials-stale-retry'),
                  onPressed: () => _load(silent: true),
                  child: Text(tr('重试刷新')),
                ),
              ],
            ),
          ),
        Expanded(
          child: _materials.isEmpty
              ? Center(
                  child: Padding(
                    padding: const EdgeInsets.all(AppSpacing.lg),
                    child: Text(
                      tr('暂无项目材料。\n上传文档、图片、视频, 或添加网页链接, 项目成员都能查看下载。'),
                      textAlign: TextAlign.center,
                      style: theme.textTheme.labelMedium,
                    ),
                  ),
                )
              : visible.isEmpty
              ? Center(child: Text(tr('没有符合搜索的材料')))
              : ListView.separated(
                  padding: const EdgeInsets.all(AppSpacing.sm),
                  itemCount: visible.length,
                  separatorBuilder: (_, __) =>
                      const SizedBox(height: AppSpacing.sm),
                  itemBuilder: (BuildContext context, int index) {
                    final SharedFile file = visible[index];
                    return InkWell(
                      key: Key('material-card-${file.fileId}'),
                      onTap: () => _previewMaterial(file),
                      borderRadius: BorderRadius.circular(AppRadius.small),
                      child: Container(
                        padding: const EdgeInsets.all(AppSpacing.sm),
                        decoration: BoxDecoration(
                          borderRadius: BorderRadius.circular(AppRadius.small),
                          border: Border.all(color: theme.dividerColor),
                        ),
                        child: Row(
                          children: <Widget>[
                            Icon(
                              file.isWeb
                                  ? Icons.language_outlined
                                  : Icons.description_outlined,
                              color: AppColors.accent,
                            ),
                            const SizedBox(width: AppSpacing.sm),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: <Widget>[
                                  Text(
                                    file.name,
                                    maxLines: 1,
                                    overflow: TextOverflow.ellipsis,
                                    style: theme.textTheme.bodySmall?.copyWith(
                                      fontWeight: FontWeight.w600,
                                    ),
                                  ),
                                  Text(
                                    file.isWeb
                                        ? file.sourceUrl
                                        : trf('{0} · {1} 上传', <Object?>[
                                            formatFileSize(file.size),
                                            file.uploaderLabel,
                                          ]),
                                    maxLines: 1,
                                    overflow: TextOverflow.ellipsis,
                                    style: theme.textTheme.labelSmall,
                                  ),
                                ],
                              ),
                            ),
                            IconButton(
                              tooltip: tr('预览'),
                              iconSize: 16,
                              visualDensity: VisualDensity.compact,
                              onPressed: () => _previewMaterial(file),
                              icon: const Icon(Icons.visibility_outlined),
                            ),
                            if (file.isWeb)
                              IconButton(
                                key: Key('material-open-${file.fileId}'),
                                tooltip: tr('打开网页'),
                                iconSize: 16,
                                visualDensity: VisualDensity.compact,
                                onPressed: () => _openWebMaterial(file),
                                icon: const Icon(Icons.open_in_new),
                              )
                            else
                              IconButton(
                                tooltip: tr('下载'),
                                iconSize: 16,
                                visualDensity: VisualDensity.compact,
                                onPressed: () => _downloadMaterial(file),
                                icon: const Icon(Icons.download_outlined),
                              ),
                            PopupMenuButton<String>(
                              key: Key('material-menu-${file.fileId}'),
                              iconSize: 16,
                              tooltip: tr('更多操作'),
                              onSelected: (String v) {
                                if (v == 'rename') {
                                  _renameMaterial(file);
                                } else if (v == 'delete') {
                                  _deleteMaterial(file);
                                }
                              },
                              itemBuilder: (_) => <PopupMenuEntry<String>>[
                                PopupMenuItem<String>(
                                  value: 'rename',
                                  enabled: !_renameUnsupported,
                                  child: Text(
                                    _renameUnsupported
                                        ? tr('改名 (Hub 暂不支持)')
                                        : tr('改名'),
                                  ),
                                ),
                                PopupMenuItem<String>(
                                  value: 'delete',
                                  child: Text(tr('删除')),
                                ),
                              ],
                            ),
                          ],
                        ),
                      ),
                    );
                  },
                ),
        ),
      ],
    );
  }

  Widget _buildTaskBoardList(
    BuildContext context,
    List<TaskItem> activeTasks,
    List<BlackboardPost> notices,
  ) {
    final ThemeData theme = Theme.of(context);
    if (activeTasks.isEmpty && notices.isEmpty) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(AppSpacing.lg),
          child: Text(
            tr('当前没有进行中的任务。'),
            textAlign: TextAlign.center,
            style: theme.textTheme.labelMedium,
          ),
        ),
      );
    }
    return ListView(
      padding: const EdgeInsets.all(AppSpacing.sm),
      children: <Widget>[
        for (final TaskItem t in activeTasks) ...<Widget>[
          InkWell(
            key: Key('board-task-card-${t.taskId}'),
            onTap: () => _openTask(t),
            borderRadius: BorderRadius.circular(AppRadius.small),
            child: Container(
              margin: const EdgeInsets.only(bottom: AppSpacing.sm),
              padding: const EdgeInsets.all(AppSpacing.sm),
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(AppRadius.small),
                border: Border.all(
                  color: AppColors.statusAmber.withValues(alpha: 0.35),
                ),
                color: AppColors.statusAmber.withValues(alpha: 0.08),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Row(
                    children: <Widget>[
                      Text(
                        t.statusLabel,
                        style: theme.textTheme.labelSmall?.copyWith(
                          color: AppColors.statusAmber,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      const Spacer(),
                      Text('@${t.agentId}', style: theme.textTheme.labelSmall),
                    ],
                  ),
                  const SizedBox(height: AppSpacing.xs),
                  Text(
                    t.title,
                    style: theme.textTheme.bodySmall?.copyWith(
                      fontWeight: FontWeight.w600,
                    ),
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),
                ],
              ),
            ),
          ),
        ],
        if (notices.isNotEmpty) ...<Widget>[
          Padding(
            padding: const EdgeInsets.symmetric(vertical: AppSpacing.xs),
            child: Text(tr('看板点名记录'), style: theme.textTheme.labelSmall),
          ),
          for (final BlackboardPost n in notices)
            Container(
              margin: const EdgeInsets.only(bottom: AppSpacing.sm),
              padding: const EdgeInsets.all(AppSpacing.sm),
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(AppRadius.small),
                border: Border.all(color: theme.dividerColor),
              ),
              child: Text(n.content, style: theme.textTheme.bodySmall),
            ),
        ],
      ],
    );
  }
}

class _ZoneTabButton extends StatelessWidget {
  const _ZoneTabButton({
    super.key,
    required this.label,
    required this.selected,
    required this.onTap,
  });

  final String label;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    return InkWell(
      borderRadius: BorderRadius.circular(AppRadius.small),
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.sm,
          vertical: 6,
        ),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(AppRadius.small),
          color: selected
              ? AppColors.accent
              : theme.colorScheme.surface.withValues(alpha: 0.4),
          border: Border.all(
            color: selected ? AppColors.accent : theme.dividerColor,
          ),
        ),
        alignment: Alignment.center,
        child: Text(
          label,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: theme.textTheme.labelSmall?.copyWith(
            color: selected ? Colors.white : theme.textTheme.bodySmall?.color,
            fontWeight: FontWeight.w600,
          ),
        ),
      ),
    );
  }
}

class _KindChip extends StatelessWidget {
  const _KindChip({
    required this.label,
    required this.selected,
    required this.onTap,
  });

  final String label;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    return InkWell(
      borderRadius: BorderRadius.circular(8),
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(8),
          color: selected
              ? AppColors.accent.withValues(alpha: 0.20)
              : Colors.transparent,
          border: Border.all(
            color: selected ? AppColors.accent : theme.dividerColor,
          ),
        ),
        child: Text(
          label,
          style: theme.textTheme.labelSmall?.copyWith(
            color: selected ? AppColors.accent : null,
            fontWeight: selected ? FontWeight.w600 : FontWeight.normal,
          ),
        ),
      ),
    );
  }
}

/// 项目看板参与成员一枚: 头像 + 名字 + 状态 (#zni0y5)。
/// 头像走调用方 vendorFor (与成员列表同一 vendor 规则), 状态走
/// deriveAgentState 单一规则, 不按 presence 自创在线判定。
class _ProjectMemberChip extends StatelessWidget {
  const _ProjectMemberChip({
    required this.agent,
    required this.vendor,
    required this.state,
    required this.hasPendingApproval,
    this.onTap,
  });

  final Agent agent;
  final String? vendor;
  final AgentState state;
  final bool hasPendingApproval;
  final VoidCallback? onTap;

  String get _label {
    if (agent.presenceState == 'lease_expired') return tr('租约到期');
    switch (state) {
      case AgentState.running:
        return tr('运行中');
      case AgentState.idle:
        return tr('在线');
      case AgentState.waiting:
        return hasPendingApproval ? tr('等批准') : tr('还没连上');
      case AgentState.offline:
        if (agent.isDisconnected) return tr('已断开');
        return agent.status.toLowerCase() == 'suspended' ? tr('已暂停') : tr('离线');
    }
  }

  Color get _dotColor {
    switch (state) {
      case AgentState.running:
        return AppColors.statusYellow;
      case AgentState.idle:
        return AppColors.statusGreen;
      case AgentState.waiting:
        return AppColors.statusAmber;
      case AgentState.offline:
        return AppColors.statusRed;
    }
  }

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    return InkWell(
      key: Key('project-member-chip-${agent.agentId}'),
      onTap: onTap,
      borderRadius: BorderRadius.circular(999),
      child: Container(
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.sm,
          vertical: AppSpacing.xs,
        ),
        decoration: BoxDecoration(
          color: AppColors.glassFill(context),
          borderRadius: BorderRadius.circular(999),
          border: Border.all(color: AppColors.glassBorder(context)),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            VendorAvatar(vendor: vendor, name: agent.displayName, size: 20),
            const SizedBox(width: AppSpacing.xs),
            ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 120),
              child: Text(
                agent.displayName,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: theme.textTheme.labelMedium,
              ),
            ),
            const SizedBox(width: AppSpacing.xs),
            Container(
              width: 7,
              height: 7,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                color: _dotColor,
              ),
            ),
            const SizedBox(width: 4),
            Text(_label, style: theme.textTheme.labelSmall),
          ],
        ),
      ),
    );
  }
}
