part of 'approvals_page.dart';

mixin _ApprovalsPermsMixin on _ApprovalsPageStateCore {
  // ---- Audit S3 perms methods ----
  Future<void> _loadPermsExtras() async {
    final client = ref.read(apiClientProvider);
    try {
      final Map<String, dynamic> policy = await client.get('/mcp-policy');
      if (!mounted) return;
      setState(() {
        _mcpPolicy = policy;
      });
    } catch (_swE, _swSt) { logSwallowed('approvals_page.dart', _swE, _swSt); }
  }

  void _snack(String msg) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(msg)));
  }

  Future<void> _permPost(String path, Map<String, dynamic> body,
      String okMsg) async {
    try {
      await ref.read(apiClientProvider).post(path, data: body);
      _snack(okMsg);
      unawaited(_load(silent: true));
      unawaited(_loadPermsExtras());
    } catch (e) {
      _snack(e is ApiException ? e.message : tr('操作失败'));
    }
  }

  Future<void> _runSearch() async {
    try {
      final Map<String, dynamic> data = await ref
          .read(apiClientProvider)
          .get('/approval-search?q=${Uri.encodeQueryComponent(_searchQuery)}&limit=200');
      final List<dynamic> rows =
          data['approvals'] is List ? data['approvals'] as List<dynamic> : <dynamic>[];
      if (!mounted) return;
      setState(() {
        _approvals = rows
            .whereType<Map<String, dynamic>>()
            .map(Approval.fromJson)
            .toList();
        _filter = _ApprovalFilter.all;
      });
    } catch (e) {
      _snack(e is ApiException ? e.message : tr('检索失败'));
    }
  }

  Future<void> _exportApprovals() async {
    try {
      final Map<String, dynamic> data =
          await ref.read(apiClientProvider).get('/approval-export?format=json');
      await Clipboard.setData(ClipboardData(text: data.toString()));
      _snack(trf('已导出 {0} 项审批并复制到剪贴板',
          <Object?>[data['count'] ?? 0]));
    } catch (e) {
      _snack(e is ApiException ? e.message : tr('导出失败'));
    }
  }

  Future<void> _batchDecide(bool granted) async {
    final List<String> ids = _selectedIds.toList();
    try {
      final Map<String, dynamic> data = await ref
          .read(apiClientProvider)
          .post('/approvals/batch-decide', data: <String, dynamic>{
        'approval_ids': ids,
        'granted': granted,
      });
      setState(_selectedIds.clear);
      _snack(trf('批量处理完成: 成功 {0}, 失败 {1}',
          <Object?>[data['decided'] ?? 0, data['failed'] ?? 0]));
      unawaited(_load(silent: true));
    } catch (e) {
      _snack(e is ApiException ? e.message : tr('批量处理失败'));
    }
  }

  String _remainingLine(Approval a) {
    final Map<String, dynamic>? detail = _detailCache[a.approvalId];
    final Object? secs =
        (detail?['approval'] as Map<String, dynamic>?)?['remaining_seconds'];
    int? remaining = secs is num ? secs.toInt() : null;
    if (remaining == null && a.status == 'granted' && !a.used && a.decidedAt != null) {
      remaining = a.decidedAt!
          .add(const Duration(minutes: 30))
          .difference(DateTime.now())
          .inSeconds;
    }
    if (remaining == null) return '';
    if (remaining <= 0) return tr('已过期');
    if (remaining < 3600) {
      return trf('剩余有效期 {0} 分钟', <Object?>[(remaining / 60).ceil()]);
    }
    return trf('剩余有效期 {0} 小时', <Object?>[(remaining / 3600).ceil()]);
  }

  Future<void> _loadDetail(String approvalId) async {
    try {
      final Map<String, dynamic> data = await ref
          .read(apiClientProvider)
          .get('/approvals/${Uri.encodeComponent(approvalId)}/detail');
      if (!mounted) return;
      setState(() => _detailCache[approvalId] = data);
    } catch (_swE, _swSt) { logSwallowed('approvals_page.dart', _swE, _swSt); }
  }

  Widget _buildDetailSection(ThemeData theme, Approval approval) {
    final Map<String, dynamic>? detail = _detailCache[approval.approvalId];
    if (detail == null) {
      return Padding(
        padding: const EdgeInsets.only(top: AppSpacing.sm),
        child: Text(tr('详情加载中…'), style: theme.textTheme.bodySmall),
      );
    }
    final Map<String, dynamic> row =
        detail['approval'] as Map<String, dynamic>? ?? <String, dynamic>{};
    final Map<String, dynamic> target =
        detail['target'] as Map<String, dynamic>? ?? <String, dynamic>{};
    final List<dynamic> timeline =
        detail['timeline'] is List ? detail['timeline'] as List<dynamic> : <dynamic>[];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        const SizedBox(height: AppSpacing.sm),
        Text(trf('申请理由: {0}', <Object?>[row['request_reason'] ?? approval.reason])),
        Text(trf('决策理由: {0}',
            <Object?>[(row['decision_reason'] as String?)?.isNotEmpty == true ? row['decision_reason'] : tr('无')])),
        if (row['assigned_to'] != null && '${row['assigned_to']}'.isNotEmpty)
          Text(trf('已改派给: {0}', <Object?>[row['assigned_to']])),
        Row(children: <Widget>[
          Expanded(
            child: Text(trf('目标: {0} ({1})',
                <Object?>[target['target'] ?? approval.target, target['kind'] ?? '-'])),
          ),
          TextButton(
            onPressed: () async {
              await Clipboard.setData(
                  ClipboardData(text: '${target['copy_text'] ?? approval.target}'));
              _snack(tr('目标已复制'));
            },
            child: Text(tr('复制目标')),
          ),
          if (target['jump'] != null)
            TextButton(
              onPressed: () async {
                await Clipboard.setData(
                    ClipboardData(text: '${target['jump']}'));
                _snack(trf('跳转路径已复制: {0}', <Object?>[target['jump']]));
              },
              child: Text(tr('跳转')),
            ),
        ]),
        const SizedBox(height: AppSpacing.xs),
        Text(tr('时间线'), style: theme.textTheme.titleSmall),
        for (final dynamic e in timeline)
          if (e is Map<String, dynamic>)
            Text(
              trf('{0} · {1} · {2} {3}', <Object?>[
                e['at'] ?? '-',
                e['kind'] ?? '',
                e['actor'] ?? '',
                e['body'] ?? '',
              ]),
              style: theme.textTheme.bodySmall,
            ),
      ],
    );
  }

  Widget _buildExtraActions(ThemeData theme, Approval a) {
    final List<Widget> buttons = <Widget>[];
    void add(String label, VoidCallback fn) {
      buttons.add(TextButton(onPressed: fn, child: Text(label)));
    }

    if (a.status == 'granted' && !a.used) {
      add(tr('撤销批准'), () async {
        final String? reason = await _promptReason(tr('撤销批准'));
        if (reason == null) return;
        await _permPost('/approvals/${a.approvalId}/revoke',
            <String, dynamic>{'reason': reason}, tr('已撤销批准'));
      });
    }
    if (a.status == 'pending' || a.status == 'needs_info') {
      add(tr('撤回'), () => _permPost('/approvals/${a.approvalId}/withdraw',
          <String, dynamic>{}, tr('已撤回')));
      add(tr('改派'), () async {
        final String? who = await _promptReason(tr('改派给 (成员 id)'));
        if (who == null || who.trim().isEmpty) return;
        await _permPost('/approvals/${a.approvalId}/reassign',
            <String, dynamic>{'assigned_to': who.trim()}, tr('已改派'));
      });
      add(tr('催办'), () => _permPost('/approvals/${a.approvalId}/remind',
          <String, dynamic>{}, tr('已催办')));
      add(tr('需补充'), () async {
        final String? body = await _promptReason(tr('需要补充什么?'));
        if (body == null || body.trim().isEmpty) return;
        await _permPost('/approvals/${a.approvalId}/needs-info',
            <String, dynamic>{'body': body}, tr('已标记待补充'));
      });
    }
    add(tr('评论'), () async {
      final String? body = await _promptReason(tr('评论'));
      if (body == null || body.trim().isEmpty) return;
      await _permPost('/approvals/${a.approvalId}/comments',
          <String, dynamic>{'body': body}, tr('评论已发送'));
      unawaited(_loadDetail(a.approvalId));
    });
    if (buttons.isEmpty) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(top: AppSpacing.xs),
      child: Wrap(spacing: AppSpacing.xs, children: buttons),
    );
  }
}
