part of 'approvals_page.dart';

mixin _ApprovalsCardMixin on _ApprovalsPageStateCore {
  Widget _buildFilterChip(String label, _ApprovalFilter value) {
    final selected = _filter == value;
    return ChoiceChip(
      label: Text(label),
      selected: selected,
      onSelected: (_) => setState(() => _filter = value),
    );
  }

  Widget _buildBody(ThemeData theme, List<Approval> items) {
    if (_loading) {
      return const Padding(
        padding: EdgeInsets.symmetric(vertical: 48),
        child: Center(child: CircularProgressIndicator()),
      );
    }
    if (_error != null) {
      return Padding(
        padding: const EdgeInsets.symmetric(vertical: 48),
        child: Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(_error!, style: TextStyle(color: theme.colorScheme.error)),
            const SizedBox(height: AppSpacing.sm),
            FilledButton(
              onPressed: () => _load(),
              child: Text(tr('重试')),
            ),
          ],
        ),
        ),
      );
    }
    final List<Agent> members =
        _showPendingMembers ? _actionablePendingMembers : const <Agent>[];
    if (items.isEmpty && members.isEmpty && _ownerReviewTasks.isNotEmpty) {
      // 决策收件箱: 只有任务待审时上方分组已展示, 不再报暂无审批。
      return const SizedBox.shrink();
    }
    if (items.isEmpty && members.isEmpty) {
      // 筛选已批准/已拒绝时成员本就不显示, 空态与成员状态无关;
      // 全部/待处理筛选下成员未 settled 不得宣称暂无审批 (B1)。
      if (_showPendingMembers &&
          _membersState == _MembersState.loading) {
        return Padding(
        padding: const EdgeInsets.symmetric(vertical: 48),
        child: Center(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const CircularProgressIndicator(),
              const SizedBox(height: AppSpacing.sm),
              Text(tr('待接入成员加载中…')),
            ],
          ),
        ),
        );
      }
      // B-P1-R2 肢1: fleet 首拉未 settled 不得宣称暂无审批,
      // 正文显示加载中; stale 时下方空态 hint 改没拉到。
      if (_showPendingMembers && !_fleetLoadedOnce && !_fleetStale) {
        return Padding(
        padding: const EdgeInsets.symmetric(vertical: 48),
        child: Center(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const CircularProgressIndicator(),
              const SizedBox(height: AppSpacing.sm),
              Text(tr('等验收的任务加载中…')),
            ],
          ),
        ),
        );
      }
      if (_showPendingMembers && _membersState == _MembersState.failed) {
        return Padding(
        padding: const EdgeInsets.symmetric(vertical: 48),
        child: Center(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(tr('待接入成员没拉到, 可能还有待处理事项')),
              const SizedBox(height: AppSpacing.sm),
              FilledButton(
                onPressed: _retryMembers,
                child: Text(tr('重试')),
              ),
            ],
          ),
        ),
        );
      }
      return Padding(
        padding: const EdgeInsets.symmetric(vertical: 48),
        child: Center(
        child: EmptyState(
          icon: Icons.verified_outlined,
          title: tr('暂无审批'),
          hint: _fleetStale
              ? tr('等验收的任务没拉到, 可能还有待处理事项')
              : (_approvalsStale || _membersStale)
                  ? tr('列表可能不是最新, 刷新成功后自动更新')
                  : tr('需要你批准的事项会出现在这里'),
        ),
        ),
      );
    }
    // 卡片直接进整页滚动, 不再嵌套 ListView 被顶部卡挤压遮挡。
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        for (final Agent member in members) ...<Widget>[
          _buildPendingMemberCard(theme, member),
          const SizedBox(height: AppSpacing.sm),
        ],
        for (final Approval item in items) ...<Widget>[
          _buildApprovalCard(theme, item),
          const SizedBox(height: AppSpacing.sm),
        ],
      ],
    );
  }

  Widget _buildApprovalCard(ThemeData theme, Approval approval) {
    final expanded = _expandedId == approval.approvalId;
    return Card(
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadius.md),
      ),
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            InkWell(
              onTap: () {
                setState(() {
                  _expandedId = expanded ? null : approval.approvalId;
                });
                if (!expanded) unawaited(_loadDetail(approval.approvalId));
              },
              child: Row(
                children: [
                  if (approval.status == 'pending' ||
                      approval.status == 'needs_info')
                    Checkbox(
                      value: _selectedIds.contains(approval.approvalId),
                      onChanged: (bool? v) => setState(() {
                        if (v == true) {
                          _selectedIds.add(approval.approvalId);
                        } else {
                          _selectedIds.remove(approval.approvalId);
                        }
                      }),
                    ),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                            approval.operation == _actionCardOperation
                                ? trf('操作卡 · {0}', <Object?>[_kindLabel(_fleet.cardForApproval(approval.approvalId)?.kind)])
                                : approval.operation,
                            style: theme.textTheme.titleMedium),
                        const SizedBox(height: AppSpacing.xs),
                        Text(approval.target, style: theme.textTheme.bodySmall),
                      ],
                    ),
                  ),
                  Chip(label: Text(_statusLabel(approval.status))),
                ],
              ),
            ),
            const SizedBox(height: AppSpacing.xs),
            Text(
              trf('申请人: {0}  ·  {1}', <Object?>[approval.requestedBy, formatLocalDateTime(approval.createdAt, nullText: '-')]),
              style: theme.textTheme.bodySmall,
            ),
            const SizedBox(height: AppSpacing.xs),
            Text(_consequence(approval), style: theme.textTheme.bodyMedium),
            if (_remainingLine(approval).isNotEmpty) ...[
              const SizedBox(height: AppSpacing.xs),
              Text(_remainingLine(approval),
                  style: theme.textTheme.bodySmall),
            ],
            if (expanded) ...[
              const SizedBox(height: AppSpacing.sm),
              const Divider(),
              const SizedBox(height: AppSpacing.sm),
              Text(
                trf('原因: {0}', <Object?>[approval.reason.isNotEmpty ? approval.reason : tr('无')]),
              ),
              const SizedBox(height: AppSpacing.xs),
              Text(
                trf('决策人: {0}', <Object?>[approval.decidedBy.isEmpty ? '-' : approval.decidedBy]),
              ),
              const SizedBox(height: AppSpacing.xs),
              Text(trf('决策时间: {0}', <Object?>[formatLocalDateTime(approval.decidedAt, nullText: '-')])),
              const SizedBox(height: AppSpacing.xs),
              Text(trf('是否已使用: {0}', <Object?>[approval.used ? tr('是') : tr('否')])),
              _buildDetailSection(theme, approval),
            ],
            _buildExtraActions(theme, approval),
            if (approval.status == 'pending') ...[
              const SizedBox(height: AppSpacing.sm),
              Row(
                mainAxisAlignment: MainAxisAlignment.end,
                children: [
                  OutlinedButton(
                    onPressed:
                        (_decidingIds.contains(approval.approvalId) ||
                                _bulkApproving)
                            ? null
                            : () => _decide(approval, false),
                    child: Text(tr('拒绝')),
                  ),
                  // muse 2026-12-27 定版: 卡片三选项 同意(批准)/
                  // 永远同意(始终允许)/拒绝。永远同意记规则, 下次
                  // 同申请人同动作自动过 (后端 standing grant)。
                  // 高风险动作 (操作卡/花钱/删除类) 后端不收永远
                  // 同意, 按钮置灰并说明, 不给假选项。
                  const SizedBox(width: AppSpacing.sm),
                  Tooltip(
                    message: _alwaysAllowOperations
                            .contains(approval.operation)
                        ? tr('批准并记规则: 以后同申请人同动作自动通过')
                        : tr('这类高风险动作不能永远同意, 只能逐项批准'),
                    child: OutlinedButton(
                      onPressed: (_alwaysAllowOperations
                                  .contains(approval.operation) &&
                              !_decidingIds.contains(approval.approvalId) &&
                              !_bulkApproving)
                          ? () => _alwaysAllow(approval)
                          : null,
                      child: Text(tr('始终允许')),
                    ),
                  ),
                  const SizedBox(width: AppSpacing.sm),
                  // 批准按钮形变: 批准 -> 处理中…(转圈) -> 已批准(对勾),
                  // AnimatedSwitcher 过渡, 让用户确认点击生效。
                  AnimatedSwitcher(
                    duration: const Duration(milliseconds: 200),
                    child: _approvePhase[approval.approvalId] ==
                            _ApprovePhase.success
                        ? FilledButton(
                            key: const ValueKey<String>('approved'),
                            onPressed: null,
                            child: Row(
                              mainAxisSize: MainAxisSize.min,
                              children: <Widget>[
                                const Icon(Icons.check, size: 18),
                                const SizedBox(width: AppSpacing.sm),
                                Text(tr('已批准')),
                              ],
                            ),
                          )
                        : FilledButton(
                            key: const ValueKey<String>('decide'),
                            onPressed:
                                (_decidingIds.contains(approval.approvalId) ||
                                        _bulkApproving)
                                    ? null
                                    : () => _decide(approval, true),
                            child: _decidingIds.contains(approval.approvalId)
                                ? Row(
                                    mainAxisSize: MainAxisSize.min,
                                    children: <Widget>[
                                      const SizedBox(
                                        width: 16,
                                        height: 16,
                                        child: CircularProgressIndicator(
                                            strokeWidth: 2),
                                      ),
                                      const SizedBox(width: AppSpacing.sm),
                                      Text(tr('处理中…')),
                                    ],
                                  )
                                : Text(tr('批准')),
                          ),
                  ),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }
}
