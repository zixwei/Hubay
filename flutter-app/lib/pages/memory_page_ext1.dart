part of 'memory_page.dart';

// ignore_for_file: invalid_use_of_protected_member

extension _MemoryPageExt1 on _MemoryPageState {
  List<MemoryEntry> get _visibleEntries {
    List<MemoryEntry> out = _entries.where((MemoryEntry e) {
      if (_statusFilter.isNotEmpty && e.status != _statusFilter) return false;
      if (_categoryFilter.isNotEmpty && e.category != _categoryFilter) {
        return false;
      }
      if (_authorFilter.isNotEmpty && e.authorLabel != _authorFilter) {
        return false;
      }
      return true;
    }).toList();
    switch (_sortMode) {
      case 'title':
        out.sort((a, b) => a.title.compareTo(b.title));
      case 'important':
        out.sort((a, b) => (b.important ? 1 : 0).compareTo(a.important ? 1 : 0));
      default:
        out.sort((a, b) => (b.updatedAt ?? DateTime(0))
            .compareTo(a.updatedAt ?? DateTime(0)));
    }
    return out;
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
      final List<MemoryEntry> entries = await ref
          .read(apiClientProvider)
          .listMemories(layer: _layerFilter, query: _queryController.text.trim(), includeArchived: true);
      if (!mounted || seq != _loadSeq) return;
      setState(() {
        _entries = entries;
        _loading = false;
        _error = null;
        _hasLoaded = true;
      });
    } on ApiException catch (e) {
      if (!mounted || seq != _loadSeq) return;
      setState(() {
        _loading = false;
        // 静默重拉失败保留旧条目 (含空列表成功态), 不进错误屏。
        if (!silent || !_hasLoaded) {
          _error = e.statusCode == 404
              ? tr('当前 Hub 还没有共享记忆库, 升级 Hub 后再试')
              : e.message;
        }
      });
    } catch (_) {
      if (!mounted || seq != _loadSeq) return;
      setState(() {
        _loading = false;
        if (!silent || !_hasLoaded) _error = tr('加载记忆失败, 请重试');
      });
    }
  }

  void _snack(String text) {
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
  }

  Future<void> _edit({MemoryEntry? entry}) async {
    final Map<String, dynamic>? body = await showDialog<Map<String, dynamic>>(
      context: context,
      builder: (BuildContext ctx) => _MemoryEditDialog(entry: entry),
    );
    if (body == null || !mounted) return;
    try {
      if (entry == null) {
        await ref.read(apiClientProvider).createMemory(body);
        _snack(tr('已记下'));
      } else {
        await ref.read(apiClientProvider).updateMemory(entry.memoryId, body);
        _snack(tr('已保存, 旧版留了历史可回滚'));
      }
      await _load();
    } on ApiException catch (e) {
      if (mounted) _snack(trf('保存失败: {0}', <Object?>[e.message]));
    } catch (_) {
      if (mounted) _snack(tr('保存失败, 请重试'));
    }
  }

  Future<void> _import() async {
    final Map<String, dynamic>? body =
        await showDialog<Map<String, dynamic>>(
      context: context,
      builder: (BuildContext ctx) => const _MemoryImportDialog(),
    );
    if (body == null || !mounted) return;
    try {
      final Map<String, dynamic> result =
          await ref.read(apiClientProvider).importMemories(body);
      final int errors = (result['errors'] as List<dynamic>? ?? const [])
          .length;
      _snack(trf('导入完成: 新增 {0}, 更新 {1}, ', <Object?>[result['created'], result['updated']]) +
          trf('跳过 {0}{1}', <Object?>[result['skipped'], errors > 0 ? trf(', 失败 {0}', <Object?>[errors]) : '']));
      await _load();
    } on ApiException catch (e) {
      if (mounted) _snack(trf('导入失败: {0}', <Object?>[e.message]));
    } catch (_) {
      if (mounted) _snack(tr('导入失败, 请重试'));
    }
  }

  Future<void> _export() async {
    try {
      final Map<String, dynamic> result = await ref
          .read(apiClientProvider)
          .exportMemories(layer: _layerFilter);
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        builder: (BuildContext ctx) => AlertDialog(
          title: Text(trf('导出记忆 ({0} 条)', <Object?>[result['total']])),
          content: SizedBox(
            width: 560,
            child: SingleChildScrollView(
              child: SelectableText(
                (result['markdown'] as String? ?? '').isEmpty
                    ? tr('还没有可导出的记忆')
                    : result['markdown'] as String,
              ),
            ),
          ),
          actions: <Widget>[
            TextButton(
              onPressed: () async {
                await Clipboard.setData(
                    ClipboardData(text: result['markdown'] as String? ?? ''));
                if (ctx.mounted) Navigator.of(ctx).pop();
                _snack(tr('已复制导出内容'));
              },
              child: Text(tr('复制')),
            ),
            TextButton(
              onPressed: () => Navigator.of(ctx).pop(),
              child: Text(tr('关闭')),
            ),
          ],
        ),
      );
    } on ApiException catch (e) {
      if (mounted) _snack(trf('导出失败: {0}', <Object?>[e.message]));
    } catch (_) {
      if (mounted) _snack(tr('导出失败, 请重试'));
    }
  }

  Future<void> _confirm(MemoryEntry entry) async {
    if (_busyIds.contains(entry.memoryId)) return;
    setState(() => _busyIds.add(entry.memoryId));
    try {
      await ref.read(apiClientProvider).confirmMemory(entry.memoryId);
      if (!mounted) return;
      _snack(tr('已确认, 全队都能看到了'));
      await _load();
    } on ApiException catch (e) {
      if (mounted) _snack(trf('确认失败: {0}', <Object?>[e.message]));
    } catch (_) {
      if (mounted) _snack(tr('确认失败, 请重试'));
    } finally {
      if (mounted) setState(() => _busyIds.remove(entry.memoryId));
    }
  }

  Future<void> _reject(MemoryEntry entry) async {
    if (_busyIds.contains(entry.memoryId)) return;
    setState(() => _busyIds.add(entry.memoryId));
    try {
      await ref.read(apiClientProvider).rejectMemory(entry.memoryId);
      if (!mounted) return;
      _snack(tr('已拒绝, 这条写入不会生效'));
      await _load();
    } on ApiException catch (e) {
      if (mounted) _snack(trf('拒绝失败: {0}', <Object?>[e.message]));
    } catch (_) {
      if (mounted) _snack(tr('拒绝失败, 请重试'));
    } finally {
      if (mounted) setState(() => _busyIds.remove(entry.memoryId));
    }
  }

  Future<void> _undo(MemoryEntry entry) async {
    if (_busyIds.contains(entry.memoryId)) return;
    setState(() => _busyIds.add(entry.memoryId));
    try {
      await ref.read(apiClientProvider).undoMemory(entry.memoryId);
      if (!mounted) return;
      _snack(tr('已撤销最近一次写入'));
      await _load();
    } on ApiException catch (e) {
      if (mounted) _snack(trf('撤销失败: {0}', <Object?>[e.message]));
    } catch (_) {
      if (mounted) _snack(tr('撤销失败, 请重试'));
    } finally {
      if (mounted) setState(() => _busyIds.remove(entry.memoryId));
    }
  }

  Future<void> _delete(MemoryEntry entry) async {
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(tr('删除记忆')),
        content: Text(trf('确定删除「{0}」吗? 历史版本也会一起删掉。', <Object?>[entry.title])),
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
    try {
      await ref.read(apiClientProvider).deleteMemory(entry.memoryId);
      if (!mounted) return;
      _snack(tr('已删除'));
      await _load();
    } on ApiException catch (e) {
      if (mounted) _snack(trf('删除失败: {0}', <Object?>[e.message]));
    } catch (_) {
      if (mounted) _snack(tr('删除失败, 请重试'));
    }
  }

  Future<void> _archive(MemoryEntry entry) async {
    try {
      await ref.read(apiClientProvider).archiveMemory(entry.memoryId);
      _snack(tr('已归档'));
      await _load();
    } on ApiException catch (e) {
      if (mounted) _snack(trf('归档失败: {0}', <Object?>[e.message]));
    } catch (_) {
      if (mounted) _snack(tr('归档失败, 请重试'));
    }
  }

  Future<void> _showHistory(MemoryEntry entry) async {
    try {
      final List<Map<String, dynamic>> revs =
          await ref.read(apiClientProvider).memoryRevisions(entry.memoryId);
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        builder: (BuildContext ctx) => AlertDialog(
          title: Text(trf('历史版本: {0}', <Object?>[entry.title])),
          content: SizedBox(
            width: 560,
            child: revs.isEmpty
                ? Text(tr('还没有历史版本'))
                : SingleChildScrollView(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: <Widget>[
                        for (final Map<String, dynamic> r in revs)
                          ListTile(
                            title: Text('v${r['version']} ${r['title'] ?? ''}'),
                            subtitle: Text(
                                '${r['created_at'] ?? ''}\n${r['content'] ?? ''}',
                                maxLines: 3,
                                overflow: TextOverflow.ellipsis),
                            trailing: TextButton(
                              onPressed: () async {
                                Navigator.of(ctx).pop();
                                try {
                                  await ref
                                      .read(apiClientProvider)
                                      .rollbackMemory(entry.memoryId,
                                          (r['version'] as num).toInt());
                                  _snack(tr('已回滚到该版本'));
                                  await _load();
                                } on ApiException catch (e) {
                                  if (mounted) {
                                    _snack(trf('回滚失败: {0}',
                                        <Object?>[e.message]));
                                  }
                                }
                              },
                              child: Text(tr('回滚到此版')),
                            ),
                          ),
                      ],
                    ),
                  ),
          ),
          actions: <Widget>[
            TextButton(
                onPressed: () => Navigator.of(ctx).pop(),
                child: Text(tr('关闭'))),
          ],
        ),
      );
    } on ApiException catch (e) {
      if (mounted) _snack(trf('加载历史失败: {0}', <Object?>[e.message]));
    } catch (_) {
      if (mounted) _snack(tr('加载历史失败, 请重试'));
    }
  }

  void _showDetail(MemoryEntry entry) {
    showDialog<void>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(entry.title),
        content: SizedBox(
          width: 560,
          child: SingleChildScrollView(child: SelectableText(entry.content)),
        ),
        actions: <Widget>[
          TextButton(
            onPressed: () async {
              await Clipboard.setData(ClipboardData(text: entry.content));
              if (ctx.mounted) Navigator.of(ctx).pop();
              _snack(tr('已复制'));
            },
            child: Text(tr('复制')),
          ),
          TextButton(
              onPressed: () => Navigator.of(ctx).pop(),
              child: Text(tr('关闭'))),
        ],
      ),
    );
  }

  Future<void> _deleteSelected() async {
    if (_selectedIds.isEmpty) return;
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(tr('删除记忆')),
        content: Text(trf('确定批量删除选中的 {0} 条记忆吗? 删除后无法恢复。',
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
        await ref.read(apiClientProvider).deleteMemory(id);
        ok++;
      } catch (_swE, _swSt) {
        logSwallowed('memory_page.dart', _swE, _swSt);
        failed.add(id);
      }
    }
    _selectedIds
      ..clear()
      ..addAll(failed);
    _snack(failed.isEmpty
        ? trf('已批量删除 {0} 条', <Object?>[ok])
        : trf('已批量删除 {0} 条, {1} 条失败', <Object?>[ok, failed.length]));
    await _load();
  }

}
