import 'dart:async';
import 'dart:io';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/api_client.dart';
import '../core/errors.dart';
import '../core/models.dart';
import '../theme/app_theme.dart';
import '../widgets/app_top_bar.dart';
import '../widgets/content_column.dart';
import 'agents_page.dart' show uploadMimeFor;
import '../core/l10n.dart';
import '../core/app_log.dart';

/// 共享文件库页: 本租户的文件列表 / 上传 / 下载 / 删除。
/// 程序端用租户 key, agent 用 agent key, 同一个库; 上限以 Hub
/// GET /files 返回为准 (单文件 25 MiB / 租户 500 MiB / 1000 个 /
/// 类型白名单), 超限时 Hub 返回中文原因, 这里原样提示。
class FilesPage extends ConsumerStatefulWidget {
  const FilesPage({super.key, this.visitGeneration = 0, this.highlightFileId});

  /// 从搜索结果进来时定位高亮的文件 id (A3)。
  final String? highlightFileId;

  /// 顶层导航 visit 代际 (壳层切回本页时 +1): 保活后切回靠
  /// didUpdateWidget 察觉代际变化静默重拉, 不转圈不丢 State。
  final int visitGeneration;

  @override
  ConsumerState<FilesPage> createState() => _FilesPageState();
}

class _FilesPageState extends ConsumerState<FilesPage> {
  SharedFilesSnapshot? _snapshot;
  bool _loading = true;
  String? _error;
  bool _uploading = false;
  int _loadSeq = 0;
  bool _hasLoaded = false;
  final Set<String> _busyIds = <String>{};
  final TextEditingController _queryController = TextEditingController();
  String _sortMode = 'newest';
  String _projectFilter = '';
  final Set<String> _selectedIds = <String>{};

  @override
  void dispose() {
    _queryController.dispose();
    super.dispose();
  }

  List<SharedFile> get _visibleFiles {
    final String q = _queryController.text.trim().toLowerCase();
    List<SharedFile> out = (_snapshot?.files ?? const <SharedFile>[])
        .where((SharedFile f) =>
            q.isEmpty || f.name.toLowerCase().contains(q))
        .toList();
    switch (_sortMode) {
      case 'name':
        out.sort((a, b) => a.name.compareTo(b.name));
      case 'size':
        out.sort((a, b) => b.size.compareTo(a.size));
      case 'oldest':
        out.sort((a, b) =>
            (a.createdAt ?? DateTime(0)).compareTo(b.createdAt ?? DateTime(0)));
      default:
        out.sort((a, b) =>
            (b.createdAt ?? DateTime(0)).compareTo(a.createdAt ?? DateTime(0)));
    }
    // 高亮文件排最前定位。
    final String? hl = widget.highlightFileId;
    if (hl != null && hl.isNotEmpty) {
      out.sort((a, b) =>
          (b.fileId == hl ? 1 : 0).compareTo(a.fileId == hl ? 1 : 0));
    }
    return out;
  }

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(FilesPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.visitGeneration != widget.visitGeneration) {
      unawaited(_load(silent: true));
    }
  }

  Future<void> _load({bool silent = false}) async {
    final int seq = ++_loadSeq;
    if (!silent) {
      setState(() {
        _loading = true;
        _error = null;
      });
    }
    try {
      final SharedFilesSnapshot snapshot =
          await ref.read(apiClientProvider).listSharedFiles(projectId: _projectFilter.isEmpty ? null : _projectFilter);
      if (!mounted || seq != _loadSeq) return;
      setState(() {
        _snapshot = snapshot;
        _loading = false;
        _error = null;
        _hasLoaded = true;
      });
    } on ApiException catch (e) {
      if (!mounted || seq != _loadSeq) return;
      setState(() {
        _loading = false;
        // 静默重拉失败保留旧列表, 不进错误屏。
        if (!silent || !_hasLoaded) {
          _error = e.statusCode == 404
              ? tr('当前 Hub 还没有共享文件库, 升级 Hub 后再试')
              : e.message;
        }
      });
    } catch (_swE, _swSt) { logSwallowed('files_page.dart', _swE, _swSt);
      if (!mounted || seq != _loadSeq) return;
      setState(() {
        _loading = false;
        if (!silent || !_hasLoaded) _error = tr('加载文件列表失败, 请重试');
      });
    }
  }

  void _snack(String text) {
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
  }

  Future<void> _upload() async {
    if (_uploading) return;
    final FilePickerResult? picked;
    try {
      picked = await FilePicker.platform
          .pickFiles(allowMultiple: true, withData: true);
    } catch (_swE, _swSt) { logSwallowed('files_page.dart', _swE, _swSt);
      if (mounted) _snack(tr('上传失败: 无法打开文件选择'));
      return;
    }
    if (picked == null || picked.files.isEmpty || !mounted) return;
    setState(() => _uploading = true);
    int ok = 0;
    String? lastError;
    for (final PlatformFile file in picked.files) {
      final SharedFilesSnapshot? snapshot = _snapshot;
      if (snapshot != null && file.size > snapshot.maxFileBytes) {
        lastError = trf('文件太大: {0}', <Object?>[file.name]);
        continue;
      }
      final Uint8List? bytes = file.bytes;
      if (bytes == null) {
        lastError = trf('无法读取 {0}', <Object?>[file.name]);
        continue;
      }
      try {
        await ref.read(apiClientProvider).uploadSharedFile(
              name: file.name,
              bytes: bytes,
              contentType: uploadMimeFor(file.name),
              projectId: _projectFilter.isEmpty ? null : _projectFilter,
            );
        ok++;
      } on ApiException catch (e) {
        lastError = e.message;
      } catch (_swE, _swSt) {
        logSwallowed('files_page.dart', _swE, _swSt);
        lastError = tr('上传失败, 请重试');
      }
    }
    if (mounted) {
      setState(() => _uploading = false);
      _snack(lastError == null
          ? trf('已上传 {0} 个文件', <Object?>[ok])
          : trf('已上传 {0} 个, 失败: {1}', <Object?>[ok, lastError]));
      await _load();
    }
  }

  Future<void> _download(SharedFile file) async {
    if (_busyIds.contains(file.fileId)) return;
    setState(() => _busyIds.add(file.fileId));
    try {
      final Uint8List bytes =
          await ref.read(apiClientProvider).downloadSharedFile(file.fileId);
      if (file.sha256.isNotEmpty &&
          sha256.convert(bytes).toString() != file.sha256) {
        if (mounted) _snack(tr('下载失败: 文件校验不通过, 请重试'));
        return;
      }
      final String? path = await FilePicker.platform.saveFile(
        dialogTitle: tr('保存文件'),
        fileName: file.name,
      );
      if (path == null || !mounted) return;
      await File(path).writeAsBytes(bytes, flush: true);
      if (mounted) _snack(trf('已保存到 {0}', <Object?>[path]));
    } on ApiException catch (e) {
      if (mounted) _snack(trf('下载失败: {0}', <Object?>[e.message]));
    } catch (_swE, _swSt) { logSwallowed('files_page.dart', _swE, _swSt);
      if (mounted) _snack(tr('下载失败, 请重试'));
    } finally {
      if (mounted) setState(() => _busyIds.remove(file.fileId));
    }
  }

  Future<void> _delete(SharedFile file) async {
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(tr('删除文件')),
        content: Text(trf('确定删除「{0}」吗? 删掉后 agent 也下载不到了。', <Object?>[file.name])),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: Text(tr('取消')),
          ),
          FilledButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            child: Text(tr('删除')),
          ),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    setState(() => _busyIds.add(file.fileId));
    try {
      await ref.read(apiClientProvider).deleteSharedFile(file.fileId);
      if (!mounted) return;
      _snack(trf('已删除 {0}', <Object?>[file.name]));
      await _load();
    } on ApiException catch (e) {
      if (mounted) _snack(trf('删除失败: {0}', <Object?>[e.message]));
    } catch (_swE, _swSt) { logSwallowed('files_page.dart', _swE, _swSt);
      if (mounted) _snack(tr('删除失败, 请重试'));
    } finally {
      if (mounted) setState(() => _busyIds.remove(file.fileId));
    }
  }

  Future<void> _rename(SharedFile file) async {
    final TextEditingController ctl = TextEditingController(text: file.name);
    final String? name = await showDialog<String>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(tr('改名')),
        content: TextField(controller: ctl, autofocus: true),
        actions: <Widget>[
          TextButton(
              onPressed: () => Navigator.of(ctx).pop(),
              child: Text(tr('取消'))),
          FilledButton(
              onPressed: () => Navigator.of(ctx).pop(ctl.text.trim()),
              child: Text(tr('保存'))),
        ],
      ),
    );
    if (name == null || name.isEmpty || name == file.name || !mounted) return;
    try {
      await ref.read(apiClientProvider).renameSharedFile(file.fileId, name);
      _snack(tr('已改名'));
      await _load();
    } on ApiException catch (e) {
      if (mounted) _snack(trf('改名失败: {0}', <Object?>[e.message]));
    } catch (_) {
      if (mounted) _snack(tr('改名失败, 请重试'));
    }
  }

  void _preview(SharedFile file) {
    showDialog<void>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(file.name),
        content: SelectableText(<String>[
          trf('大小: {0}', <Object?>[formatFileSize(file.size)]),
          trf('类型: {0}', <Object?>[file.contentType]),
          trf('上传者: {0}', <Object?>[file.uploaderLabel]),
          if (file.projectId != null && file.projectId!.isNotEmpty)
            trf('项目: {0}', <Object?>[file.projectId]),
          if (file.sourceUrl.isNotEmpty) file.sourceUrl,
          if (file.sha256.isNotEmpty) 'sha256: ${file.sha256}',
        ].join('\n')),
        actions: <Widget>[
          TextButton(
            onPressed: () async {
              await Clipboard.setData(ClipboardData(
                  text: file.sourceUrl.isNotEmpty
                      ? file.sourceUrl
                      : file.fileId));
              if (ctx.mounted) Navigator.of(ctx).pop();
              _snack(tr('已复制链接/编号'));
            },
            child: Text(tr('复制链接')),
          ),
          TextButton(
              onPressed: () => Navigator.of(ctx).pop(),
              child: Text(tr('关闭'))),
        ],
      ),
    );
  }

  Future<void> _batchDelete() async {
    if (_selectedIds.isEmpty) return;
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(tr('删除文件')),
        content: Text(trf('确定批量删除选中的 {0} 个文件吗? 删除后无法恢复, agent 也下载不到了。',
            <Object?>[_selectedIds.length])),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: Text(tr('取消')),
          ),
          FilledButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            child: Text(tr('删除')),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    int ok = 0;
    final List<String> failed = <String>[];
    for (final String id in _selectedIds.toList()) {
      try {
        await ref.read(apiClientProvider).deleteSharedFile(id);
        ok++;
      } catch (_swE, _swSt) {
        logSwallowed('files_page.dart', _swE, _swSt);
        failed.add(id);
      }
    }
    _selectedIds
      ..clear()
      ..addAll(failed);
    _snack(failed.isEmpty
        ? trf('已批量删除 {0} 个文件', <Object?>[ok])
        : trf('已批量删除 {0} 个文件, {1} 个失败', <Object?>[ok, failed.length]));
    await _load();
  }

  Future<void> _batchDownload() async {
    final List<SharedFile> files = _visibleFiles
        .where((SharedFile f) => _selectedIds.contains(f.fileId))
        .toList();
    for (final SharedFile f in files) {
      await _download(f);
    }
  }

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    return Scaffold(
      body: ContentColumn(
        padding: PageHeader.pagePadding,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            PageHeader(
              title: tr('文件'),
              subtitle: tr('共享文件库: 你和所有 agent 共用, 上传后 agent 能直接下载。'),
              actions: <Widget>[
                IconButton(
                  tooltip: tr('刷新'),
                  onPressed: _loading ? null : () => _load(),
                  icon: const Icon(Icons.refresh),
                ),
                FilledButton.icon(
                  onPressed: _uploading ? null : _upload,
                  icon: _uploading
                      ? const SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.upload_file_outlined),
                  label: Text(_uploading ? tr('上传中') : tr('上传文件')),
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.sm),
            Row(children: <Widget>[
              Expanded(
                child: TextField(
                  key: const Key('files-search-input'),
                  controller: _queryController,
                  decoration: InputDecoration(
                    labelText: tr('搜索文件名'),
                    prefixIcon: const Icon(Icons.search),
                  ),
                  onChanged: (_) => setState(() {}),
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              DropdownButton<String>(
                value: _sortMode,
                items: <DropdownMenuItem<String>>[
                  DropdownMenuItem(value: 'newest', child: Text(tr('最新'))),
                  DropdownMenuItem(value: 'oldest', child: Text(tr('最早'))),
                  DropdownMenuItem(value: 'name', child: Text(tr('名称'))),
                  DropdownMenuItem(value: 'size', child: Text(tr('大小'))),
                ],
                onChanged: (String? v) =>
                    setState(() => _sortMode = v ?? 'newest'),
              ),
              DropdownButton<String>(
                value: _projectFilter,
                items: <DropdownMenuItem<String>>[
                  DropdownMenuItem(value: '', child: Text(tr('全部项目'))),
                  for (final String pid in (_snapshot?.files ??
                          const <SharedFile>[])
                      .map((SharedFile f) => f.projectId ?? '')
                      .where((String p) => p.isNotEmpty)
                      .toSet())
                    DropdownMenuItem(value: pid, child: Text(pid)),
                ],
                onChanged: (String? v) {
                  setState(() => _projectFilter = v ?? '');
                  _load();
                },
              ),
              if (_selectedIds.isNotEmpty) ...<Widget>[
                OutlinedButton(
                    onPressed: _batchDownload,
                    child: Text(trf('批量下载 ({0})',
                        <Object?>[_selectedIds.length]))),
                FilledButton(
                    onPressed: _batchDelete,
                    child: Text(trf('批量删除 ({0})',
                        <Object?>[_selectedIds.length]))),
              ],
            ]),
            const SizedBox(height: AppSpacing.md),
            Expanded(child: _buildBody(theme)),
          ],
        ),
      ),
    );
  }

  Widget _buildBody(ThemeData theme) {
    if (_loading && _snapshot == null) {
      return const Center(child: CircularProgressIndicator());
    }
    if (_error != null && _snapshot == null) {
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
    final SharedFilesSnapshot snapshot = _snapshot ?? const SharedFilesSnapshot();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        _buildLimitsPanel(theme, snapshot),
        const SizedBox(height: AppSpacing.md),
        Expanded(
          child: _visibleFiles.isEmpty
              ? EmptyState(
                  icon: Icons.folder_outlined,
                  title: tr('还没有文件'),
                  hint: tr('点右上角上传文件, agent 也能往这里放文件'),
                )
              : ListView.separated(
                  itemCount: _visibleFiles.length,
                  separatorBuilder: (_, __) =>
                      const SizedBox(height: AppSpacing.sm),
                  itemBuilder: (BuildContext context, int index) =>
                      _buildFileRow(theme, _visibleFiles[index]),
                ),
        ),
      ],
    );
  }

  Widget _buildLimitsPanel(ThemeData theme, SharedFilesSnapshot snapshot) {
    final double ratio = snapshot.maxTenantBytes <= 0
        ? 0
        : (snapshot.totalBytes / snapshot.maxTenantBytes).clamp(0.0, 1.0);
    return GlassPanel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Row(
            children: <Widget>[
              const Icon(Icons.folder_shared_outlined,
                  color: AppColors.accentCyan),
              const SizedBox(width: AppSpacing.sm),
              Expanded(
                child: Text(
                  trf('已用 {0} / ', <Object?>[formatFileSize(snapshot.totalBytes)]) +
                  '${formatFileSize(snapshot.maxTenantBytes)} · ' +
                  trf('{0} / {1} 个文件', <Object?>[snapshot.fileCount, snapshot.maxTenantFiles]),
                  style: theme.textTheme.titleSmall,
                ),
              ),
            ],
          ),
          const SizedBox(height: AppSpacing.sm),
          ClipRRect(
            borderRadius: BorderRadius.circular(4),
            child: LinearProgressIndicator(
              value: ratio,
              minHeight: 6,
              backgroundColor: AppColors.accent.withValues(alpha: 0.16),
              valueColor:
                  const AlwaysStoppedAnimation<Color>(AppColors.accent),
            ),
          ),
          const SizedBox(height: AppSpacing.sm),
          Text(
            trf('单个文件最多 {0}; ', <Object?>[formatFileSize(snapshot.maxFileBytes)]) +
            tr('只允许文档、图片、文本、代码、压缩包、音频和视频, ') +
            tr('可执行文件和安装包不能上传。'),
            style: theme.textTheme.labelMedium,
          ),
        ],
      ),
    );
  }

  Widget _buildFileRow(ThemeData theme, SharedFile file) {
    final bool busy = _busyIds.contains(file.fileId);
    final bool highlighted = widget.highlightFileId == file.fileId;
    return GlassPanel(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.md,
        vertical: AppSpacing.sm,
      ),
      child: Row(
        children: <Widget>[
          Checkbox(
            value: _selectedIds.contains(file.fileId),
            onChanged: (bool? v) => setState(() {
              if (v == true) {
                _selectedIds.add(file.fileId);
              } else {
                _selectedIds.remove(file.fileId);
              }
            }),
          ),
          Icon(_iconFor(file.name),
              color: highlighted ? AppColors.accent : AppColors.brandPurple),
          if (highlighted)
            Chip(label: Text(tr('搜索命中')), visualDensity: VisualDensity.compact),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                InkWell(
                  onTap: () => _preview(file),
                  child: Text(
                  file.name,
                  style: theme.textTheme.titleSmall,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  ),
                ),
                const SizedBox(height: 2),
                Text(
                  trf('{0} · {1} 上传', <Object?>[formatFileSize(file.size), file.uploaderLabel]) +
                  '${file.createdAt == null ? '' : ' · ${_formatTime(file.createdAt!)}'}',
                  style: theme.textTheme.labelMedium,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ],
            ),
          ),
          IconButton(
            tooltip: tr('下载'),
            onPressed: busy ? null : () => _download(file),
            icon: busy
                ? const SizedBox(
                    width: 18,
                    height: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.download_outlined),
          ),
          IconButton(
            tooltip: tr('改名'),
            onPressed: busy ? null : () => _rename(file),
            icon: const Icon(Icons.drive_file_rename_outline),
          ),
          IconButton(
            tooltip: tr('复制链接'),
            onPressed: () async {
              await Clipboard.setData(ClipboardData(
                  text: file.sourceUrl.isNotEmpty
                      ? file.sourceUrl
                      : file.fileId));
              _snack(tr('已复制链接/编号'));
            },
            icon: const Icon(Icons.link_outlined),
          ),
          IconButton(
            tooltip: tr('删除'),
            onPressed: busy ? null : () => _delete(file),
            icon: const Icon(Icons.delete_outline),
          ),
        ],
      ),
    );
  }

  static IconData _iconFor(String name) {
    final int dot = name.lastIndexOf('.');
    final String ext =
        dot < 0 ? '' : name.substring(dot + 1).toLowerCase();
    return switch (ext) {
      'png' || 'jpg' || 'jpeg' || 'gif' || 'webp' || 'svg' || 'bmp' =>
        Icons.image_outlined,
      'mp3' || 'wav' || 'ogg' || 'm4a' || 'flac' => Icons.audio_file_outlined,
      'mp4' || 'mov' || 'webm' || 'mkv' => Icons.video_file_outlined,
      'zip' || 'tar' || 'gz' || 'tgz' || 'bz2' || 'xz' || '7z' || 'rar' =>
        Icons.folder_zip_outlined,
      'pdf' => Icons.picture_as_pdf_outlined,
      'csv' || 'xls' || 'xlsx' => Icons.table_chart_outlined,
      'py' || 'js' || 'ts' || 'dart' || 'html' || 'css' || 'sh' || 'json' =>
        Icons.code_outlined,
      _ => Icons.description_outlined,
    };
  }

  static String _formatTime(DateTime time) {
    final DateTime local = time.toLocal();
    String two(int value) => value.toString().padLeft(2, '0');
    return '${local.year}-${two(local.month)}-${two(local.day)} '
        '${two(local.hour)}:${two(local.minute)}';
  }
}
