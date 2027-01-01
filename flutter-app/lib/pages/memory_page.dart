import 'dart:async';

import 'dart:convert';
import 'dart:io';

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
import '../core/l10n.dart';
import '../core/app_log.dart';
import '../core/time_format.dart';

part 'memory_page_ext1.dart';
part 'memory_page_ext2.dart';

/// 共享记忆库页 (docs/shared-memory.md): 全队一本账, 分三层。
/// 共享层所有 agent 可读; 私有层默认私有只有本人; 临时层是单任务
/// 上下文, 任务结束归档。过期条目标记「已过期」排最后; agent 写的
/// 重要决定先待确认, 在这里点确认后全队才看得到。密钥不进记忆库。
class MemoryPage extends ConsumerStatefulWidget {
  const MemoryPage({super.key, this.visitGeneration = 0});

  /// 顶层导航 visit 代际 (壳层切回本页时 +1): 保活后切回靠
  /// didUpdateWidget 察觉代际变化静默重拉, 不转圈不丢 State。
  final int visitGeneration;

  @override
  ConsumerState<MemoryPage> createState() => _MemoryPageState();
}

class _MemoryPageState extends ConsumerState<MemoryPage> {
  List<MemoryEntry> _entries = const <MemoryEntry>[];
  bool _loading = true;
  String? _error;
  String _layerFilter = '';
  final TextEditingController _queryController = TextEditingController();
  String _statusFilter = '';
  String _categoryFilter = '';
  String _authorFilter = '';
  String _sortMode = 'updated';
  final Set<String> _selectedIds = <String>{};
  Timer? _searchDebounce;
  final Set<String> _busyIds = <String>{};

  @override
  void dispose() {
    _searchDebounce?.cancel();
    _queryController.dispose();
    super.dispose();
  }

  int _loadSeq = 0;
  bool _hasLoaded = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(MemoryPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.visitGeneration != widget.visitGeneration) {
      unawaited(_load(silent: true));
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
              title: tr('记忆'),
              subtitle: tr('共享记忆库: 定过的事写一处, 所有 agent 开工先读。') +
                  tr('默认私有, 共享要显式选; 密钥不要放这里, 放密钥库。'),
              actions: <Widget>[
                IconButton(
                  tooltip: tr('刷新'),
                  onPressed: _loading ? null : () => _load(),
                  icon: const Icon(Icons.refresh),
                ),
                OutlinedButton.icon(
                  onPressed: _import,
                  icon: const Icon(Icons.upload_file_outlined),
                  label: Text(tr('批量导入')),
                ),
                OutlinedButton.icon(
                  onPressed: _export,
                  icon: const Icon(Icons.download_outlined),
                  label: Text(tr('导出')),
                ),
                FilledButton.icon(
                  onPressed: () => _edit(),
                  icon: const Icon(Icons.add),
                  label: Text(tr('记一条')),
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.md),
            Wrap(
              spacing: AppSpacing.sm,
              children: <Widget>[
                for (final (String value, String label) in <(String, String)>[
                  ('', tr('全部')),
                  ('shared', tr('共享')),
                  ('private', tr('私有')),
                  ('ephemeral', tr('临时')),
                ])
                  ChoiceChip(
                    label: Text(label),
                    selected: _layerFilter == value,
                    onSelected: (_) {
                      setState(() => _layerFilter = value);
                      _load();
                    },
                  ),
              ],
            ),
            const SizedBox(height: AppSpacing.sm),
            Row(children: <Widget>[
              Expanded(
                child: TextField(
                  key: const Key('memory-search-input'),
                  controller: _queryController,
                  decoration: InputDecoration(
                    labelText: tr('关键词搜索'),
                    prefixIcon: const Icon(Icons.search),
                  ),
                  onChanged: (_) {
                    _searchDebounce?.cancel();
                    _searchDebounce = Timer(
                        const Duration(milliseconds: 300), () => _load());
                  },
                  onSubmitted: (_) => _load(),
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              DropdownButton<String>(
                value: _sortMode,
                items: <DropdownMenuItem<String>>[
                  DropdownMenuItem(value: 'updated', child: Text(tr('最近更新'))),
                  DropdownMenuItem(value: 'title', child: Text(tr('标题'))),
                  DropdownMenuItem(value: 'important', child: Text(tr('重要优先'))),
                ],
                onChanged: (String? v) =>
                    setState(() => _sortMode = v ?? 'updated'),
              ),
              if (_selectedIds.isNotEmpty)
                FilledButton(
                  onPressed: _deleteSelected,
                  child: Text(trf('批量删除 ({0})', <Object?>[_selectedIds.length])),
                ),
            ]),
            Wrap(spacing: AppSpacing.sm, children: <Widget>[
              for (final (String value, String label) in <(String, String)>[
                ('', tr('全部状态')),
                ('active', tr('生效')),
                ('pending', tr('待确认')),
                ('archived', tr('已归档')),
                ('rejected', tr('已拒绝')),
              ])
                ChoiceChip(
                  label: Text(label),
                  selected: _statusFilter == value,
                  onSelected: (_) => setState(() => _statusFilter = value),
                ),
              for (final String c in _entries
                  .map((MemoryEntry e) => e.category)
                  .where((String c) => c.isNotEmpty)
                  .toSet())
                ChoiceChip(
                  label: Text(c),
                  selected: _categoryFilter == c,
                  onSelected: (_) => setState(
                      () => _categoryFilter = _categoryFilter == c ? '' : c),
                ),
              for (final String a in _entries
                  .map((MemoryEntry e) => e.authorLabel)
                  .toSet())
                ChoiceChip(
                  label: Text(a),
                  selected: _authorFilter == a,
                  onSelected: (_) => setState(
                      () => _authorFilter = _authorFilter == a ? '' : a),
                ),
            ]),
            const SizedBox(height: AppSpacing.md),
            Expanded(child: _buildBody(theme)),
          ],
        ),
      ),
    );
  }

}

class _MemoryEditDialog extends StatefulWidget {
  const _MemoryEditDialog({this.entry});

  final MemoryEntry? entry;

  @override
  State<_MemoryEditDialog> createState() => _MemoryEditDialogState();
}

class _MemoryEditDialogState extends State<_MemoryEditDialog> {
  late final TextEditingController _title;
  late final TextEditingController _content;
  late final TextEditingController _category;
  late final TextEditingController _source;
  late final TextEditingController _taskId;
  late final TextEditingController _validUntil;
  late String _layer;
  late bool _important;

  @override
  void initState() {
    super.initState();
    final MemoryEntry? entry = widget.entry;
    _title = TextEditingController(text: entry?.title ?? '');
    _content = TextEditingController(text: entry?.content ?? '');
    _category = TextEditingController(text: entry?.category ?? '');
    _source = TextEditingController(text: entry?.source ?? '');
    _taskId = TextEditingController(text: entry?.taskId ?? '');
    _validUntil = TextEditingController(
        text: entry?.validUntil?.toIso8601String().substring(0, 10) ?? '');
    // 新建默认私有: 共享必须显式选, 和 Hub 口径一致。
    _layer = entry?.layer ?? 'private';
    _important = entry?.important ?? false;
  }

  @override
  void dispose() {
    _title.dispose();
    _content.dispose();
    _category.dispose();
    _source.dispose();
    _taskId.dispose();
    _validUntil.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final bool isNew = widget.entry == null;
    return AlertDialog(
      title: Text(isNew ? tr('记一条') : tr('编辑记忆')),
      content: SizedBox(
        width: 460,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            TextField(
              controller: _title,
              decoration: InputDecoration(labelText: tr('标题')),
            ),
            const SizedBox(height: AppSpacing.sm),
            TextField(
              controller: _content,
              minLines: 3,
              maxLines: 6,
              decoration: InputDecoration(labelText: tr('内容')),
            ),
            const SizedBox(height: AppSpacing.sm),
            Row(
              children: <Widget>[
                Expanded(
                  child: TextField(
                    controller: _category,
                    decoration: InputDecoration(
                      labelText: tr('分类 (如 决定 / 分工 / 经验)'),
                    ),
                  ),
                ),
                const SizedBox(width: AppSpacing.sm),
                Expanded(
                  child: TextField(
                    controller: _source,
                    decoration: InputDecoration(labelText: tr('来源')),
                  ),
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.md),
            Wrap(
              spacing: AppSpacing.sm,
              children: <Widget>[
                for (final (String value, String label) in <(String, String)>[
                  ('private', tr('私有 (只有我)')),
                  ('shared', tr('共享 (全队可读)')),
                  ('ephemeral', tr('临时 (单任务)')),
                ])
                  ChoiceChip(
                    label: Text(label),
                    selected: _layer == value,
                    onSelected: (_) => setState(() => _layer = value),
                  ),
              ],
            ),
            if (_layer == 'ephemeral') ...<Widget>[
              const SizedBox(height: AppSpacing.sm),
              TextField(
                controller: _taskId,
                decoration: InputDecoration(
                  labelText: tr('任务编号 task_id (临时层必填)'),
                  hintText: tr('如 T-123, 任务结束按它归档'),
                ),
              ),
            ],
            TextField(
              controller: _validUntil,
              decoration: InputDecoration(
                labelText: tr('有效期至 (YYYY-MM-DD, 留空不限)'),
              ),
            ),
            CheckboxListTile(
              contentPadding: EdgeInsets.zero,
              title: Text(tr('重要决定')),
              subtitle: Text(tr('agent 写的共享重要条目要你确认后全队才看得到')),
              value: _important,
              onChanged: (bool? value) =>
                  setState(() => _important = value ?? false),
            ),
          ],
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: Text(tr('取消')),
        ),
        FilledButton(
          onPressed: () {
            if (_title.text.trim().isEmpty ||
                _content.text.trim().isEmpty) {
              return;
            }
            if (_layer == 'ephemeral' && _taskId.text.trim().isEmpty) {
              ScaffoldMessenger.of(context).showSnackBar(
                SnackBar(content: Text(tr('临时层要填任务编号 task_id'))),
              );
              return;
            }
            Navigator.of(context).pop(<String, dynamic>{
              'title': _title.text.trim(),
              'content': _content.text.trim(),
              'category': _category.text.trim(),
              'source': _source.text.trim(),
              'layer': _layer,
              if (_layer == 'ephemeral') 'task_id': _taskId.text.trim(),
              'important': _important,
              if (_validUntil.text.trim().isNotEmpty)
                'valid_until': _validUntil.text.trim(),
            });
          },
          child: Text(tr('保存')),
        ),
      ],
    );
  }
}

/// 批量导入: 粘贴 Markdown (按 #/## 标题拆条) 整份导入, 同层同名
/// 幂等更新不重复。GitHub 记忆文件/MEMORY.md 直接粘进来即可。
class _MemoryImportDialog extends StatefulWidget {
  const _MemoryImportDialog();

  @override
  State<_MemoryImportDialog> createState() => _MemoryImportDialogState();
}

class _MemoryImportDialogState extends State<_MemoryImportDialog> {
  final TextEditingController _title = TextEditingController(text: tr('导入记忆'));
  final TextEditingController _markdown = TextEditingController();
  final TextEditingController _source = TextEditingController();
  String _layer = 'shared';

  @override
  void dispose() {
    _title.dispose();
    _markdown.dispose();
    _source.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text(tr('批量导入记忆')),
      content: SizedBox(
        width: 560,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text(tr('粘贴 Markdown, 按 #/## 标题拆成多条; ') +
                tr('同层同名只更新不重复。密钥不要放这里。')),
            const SizedBox(height: AppSpacing.sm),
            TextField(
              controller: _title,
              decoration: InputDecoration(labelText: tr('文档标题')),
            ),
            const SizedBox(height: AppSpacing.sm),
            TextField(
              controller: _source,
              decoration: InputDecoration(
                  labelText: tr('来源 (可选, 如 GitHub AI-Fleet-memories)')),
            ),
            const SizedBox(height: AppSpacing.sm),
            Wrap(
              spacing: AppSpacing.sm,
              children: <Widget>[
                for (final (String value, String label)
                    in <(String, String)>[
                  ('shared', tr('共享')),
                  ('private', tr('私有')),
                ])
                  ChoiceChip(
                    label: Text(label),
                    selected: _layer == value,
                    onSelected: (_) => setState(() => _layer = value),
                  ),
              ],
            ),
            const SizedBox(height: AppSpacing.sm),
            OutlinedButton.icon(
              onPressed: () async {
                final FilePickerResult? picked =
                    await FilePicker.platform.pickFiles(withData: true);
                if (picked == null || picked.files.isEmpty) return;
                final PlatformFile f = picked.files.single;
                String text = '';
                if (f.bytes != null) {
                  text = utf8.decode(f.bytes!, allowMalformed: true);
                } else if (f.path != null) {
                  text = await File(f.path!).readAsString();
                }
                if (text.isNotEmpty) {
                  setState(() {
                    _markdown.text = text;
                    if (_title.text.trim().isEmpty) _title.text = f.name;
                  });
                }
              },
              icon: const Icon(Icons.folder_open_outlined),
              label: Text(tr('选文件导入')),
            ),
            const SizedBox(height: AppSpacing.sm),
            TextField(
              controller: _markdown,
              minLines: 8,
              maxLines: 14,
              decoration: InputDecoration(
                labelText: tr('Markdown 内容'),
                alignLabelWithHint: true,
              ),
            ),
          ],
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: Text(tr('取消')),
        ),
        FilledButton(
          onPressed: () {
            if (_markdown.text.trim().isEmpty) return;
            Navigator.of(context).pop(<String, dynamic>{
              'markdown': _markdown.text,
              'title': _title.text.trim(),
              'source': _source.text.trim(),
              'layer': _layer,
            });
          },
          child: Text(tr('导入')),
        ),
      ],
    );
  }
}
