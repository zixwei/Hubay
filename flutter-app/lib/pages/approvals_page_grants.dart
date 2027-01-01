part of 'approvals_page.dart';

mixin _ApprovalsGrantsMixin on _ApprovalsPageStateCore {
  // always-allow 授权列表: 拉取失败不打断主流程, 但标陈旧 (M6),
  // 页面提示列表可能不是最新, 不静默装空误导撤销判断。
  Future<void> _loadGrants() async {
    try {
      final client = ref.read(apiClientProvider);
      final List<ApprovalGrant> grants = await client.listApprovalGrants();
      if (!mounted) return;
      // 先落授权列表可撤销, raw 元数据 (暂停/范围/上限) 后补,
      // 不让 raw 拉取的重试拖住撤销入口。
      setState(() {
        _grants = grants;
        _grantsStale = false;
      });
      try {
        final Map<String, dynamic> data = await client.get('/approval-grants');
        if (!mounted) return;
        setState(() {
          _grantsRaw =
              (data['grants'] is List ? data['grants'] as List<dynamic> : <dynamic>[])
                  .whereType<Map<String, dynamic>>()
                  .toList();
        });
      } catch (_swE, _swSt) { logSwallowed('approvals_page.dart', _swE, _swSt); }
    } catch (_swE, _swSt) { logSwallowed('approvals_page.dart', _swE, _swSt);
      if (!mounted) return;
      setState(() => _grantsStale = true);
    }
  }

  // 始终允许: 批准这一项, 并给同一申请人+同一动作类型设持久授权,
  // 以后同类申请自动放行; 权限页授权列表里可撤销。
  Future<void> _alwaysAllow(Approval approval) async {
    if (_decidingIds.contains(approval.approvalId) || _bulkApproving) return;
    setState(() => _decidingIds.add(approval.approvalId));
    try {
      final Approval updated = await ref
          .read(apiClientProvider)
          .alwaysAllowApproval(approval.approvalId);
      if (!mounted) return;
      setState(() =>
          _approvePhase[approval.approvalId] = _ApprovePhase.success);
      await Future<void>.delayed(const Duration(milliseconds: 650));
      if (!mounted) return;
      setState(() {
        _approvals = _approvals
            .map((Approval a) =>
                a.approvalId == updated.approvalId ? updated : a)
            .toList();
      });
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(trf('已设为始终允许: {0} 的 {1}',
              <Object?>[approval.requestedBy, approval.operation])),
        ),
      );
      unawaited(_loadGrants());
      unawaited(_load(silent: true));
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
              e is ApiException ? e.message : tr('设置始终允许失败')),
        ),
      );
    } finally {
      if (mounted) {
        setState(() {
          _decidingIds.remove(approval.approvalId);
          _approvePhase.remove(approval.approvalId);
        });
      }
    }
  }

  Future<void> _revokeGrant(ApprovalGrant grant) async {
    if (_revokingGrantIds.contains(grant.grantId)) return;
    setState(() => _revokingGrantIds.add(grant.grantId));
    try {
      await ref.read(apiClientProvider).revokeApprovalGrant(grant.grantId);
      if (!mounted) return;
      setState(() =>
          _grants = _grants.where((g) => g.grantId != grant.grantId).toList());
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(trf('已撤销始终允许: {0} 的 {1}',
              <Object?>[grant.requestedBy, grant.operation])),
        ),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(e is ApiException ? e.message : tr('撤销失败')),
        ),
      );
    } finally {
      if (mounted) {
        setState(() => _revokingGrantIds.remove(grant.grantId));
      }
    }
  }
  Widget _buildGrantsCard(ThemeData theme) {
    return Card(
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadius.md),
      ),
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Row(children: <Widget>[
              Expanded(
                child: Text(tr('始终允许授权'), style: theme.textTheme.titleMedium),
              ),
              TextButton(
                onPressed: _createGrantDialog,
                child: Text(tr('新建常允')),
              ),
            ]),
            const SizedBox(height: AppSpacing.xs),
            Text(
              tr('以下申请人+动作以后自动放行, 不限目标与内容, 不再逐项批准。撤销后恢复审批。'),
              style: theme.textTheme.bodySmall,
            ),
            if (_grants.isEmpty)
              Padding(
                padding: const EdgeInsets.only(top: AppSpacing.sm),
                child: Text(tr('暂无始终允许授权。新建后同类申请自动放行, 可随时暂停或撤销。'),
                    style: theme.textTheme.bodySmall),
              ),
            for (final ApprovalGrant grant in _grants) ...<Widget>[
              Row(
                children: <Widget>[
                  Expanded(
                    child: Text(
                        trf('{0} · {1}',
                            <Object?>[grant.requestedBy, grant.operation]),
                        style: theme.textTheme.bodyMedium),
                  ),
                  TextButton(
                    onPressed: () => _toggleGrantPaused(grant),
                    child: Text(_grantRaw(grant.grantId)?['paused'] == 1
                        ? tr('恢复')
                        : tr('暂停')),
                  ),
                  TextButton(
                    onPressed: () => _editGrantDialog(grant),
                    child: Text(tr('编辑')),
                  ),
                  TextButton(
                    onPressed: _revokingGrantIds.contains(grant.grantId)
                        ? null
                        : () => _revokeGrant(grant),
                    child: _revokingGrantIds.contains(grant.grantId)
                        ? const SizedBox(
                            width: 14,
                            height: 14,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : Text(tr('撤销')),
                  ),
                ],
              ),
              if (_grantMetaLine(grant).isNotEmpty)
                Text(_grantMetaLine(grant), style: theme.textTheme.bodySmall),
            ],
          ],
        ),
      ),
    );
  }

  Map<String, dynamic>? _grantRaw(String grantId) {
    for (final Map<String, dynamic> g in _grantsRaw) {
      if (g['grant_id'] == grantId) return g;
    }
    return null;
  }

  String _grantMetaLine(ApprovalGrant grant) {
    final Map<String, dynamic>? raw = _grantRaw(grant.grantId);
    if (raw == null) return '';
    final List<String> parts = <String>[];
    if (raw['paused'] == 1) parts.add(tr('已暂停'));
    final Object? scope = raw['target_scope'];
    if (scope is String && scope.isNotEmpty) {
      parts.add(trf('范围: {0}', <Object?>[scope]));
    }
    if (raw['max_uses'] != null) {
      parts.add(trf('已用 {0}/{1} 次',
          <Object?>[raw['used_count'] ?? 0, raw['max_uses']]));
    }
    if (raw['expires_at'] != null) {
      parts.add(trf('到期: {0}', <Object?>[raw['expires_at']]));
    }
    return parts.join(' · ');
  }

  Future<String?> _promptReason(String title) async {
    final controller = TextEditingController();
    return showDialog<String>(
      context: context,
      builder: (dialogContext) {
        return AlertDialog(
          title: Text(title),
          content: TextField(
            controller: controller,
            decoration: InputDecoration(labelText: tr('原因 (可留空)')),
            maxLines: 3,
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.of(dialogContext).pop(),
              child: Text(tr('取消')),
            ),
            FilledButton(
              onPressed: () => Navigator.of(dialogContext).pop(controller.text),
              child: Text(tr('确认')),
            ),
          ],
        );
      },
    );
  }
}
