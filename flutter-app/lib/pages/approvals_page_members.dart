part of 'approvals_page.dart';

mixin _ApprovalsMembersMixin on _ApprovalsPageStateCore {
  String _statusLabel(String status) {
    switch (status) {
      case 'pending':
        return tr('待处理');
      case 'granted':
        return tr('已批准');
      case 'denied':
        return tr('已拒绝');
      case 'needs_info':
        return tr('待补充');
      case 'revoked':
        return tr('已撤销');
      case 'withdrawn':
        return tr('已撤回');
      case 'expired':
        return tr('已过期');
      default:
        return status;
    }
  }

  String _kindLabel(String? kind) {
    switch (kind) {
      case 'irreversible':
        return tr('不可逆');
      case 'spend':
        return tr('花钱');
      case 'overreach':
        return tr('越权');
      default:
        return tr('高风险动作');
    }
  }


  /// 大白话后果说明: 只覆盖已知操作, 其余按"操作 + 目标"如实描述, 不编后果。
  String _consequence(Approval a) {
    switch (a.operation) {
      case _actionCardOperation:
        final FleetActionCard? card = _fleet.cardForApproval(a.approvalId);
        final String what = card?.action ?? a.reason;
        return trf('操作卡 {0}: 批准后, {1} 可以执行一次「{2}」。', <Object?>[a.target, a.requestedBy, what]) +
            tr('只有你能批准; 卡片只是记录。');
      default:
        return trf('批准后, 将允许对「{0}」执行「{1}」。', <Object?>[a.target, a.operation]);
    }
  }

  // 能操作的待接入成员: 本体未支持的生成不了连接码, 属不能操作
  // 的待审, 不进权限页也不进计数 (muse 2026-12-27 定版)。
  List<Agent> get _actionablePendingMembers =>
      _pendingMembers.where((Agent a) => !_codeBlockedFor(a)).toList();

  int get _pendingCount =>
      (_serverPendingCount ??
          _approvals.where((Approval a) => a.status == 'pending').length) +
      _actionablePendingMembers.length;

  bool get _showPendingMembers =>
      _filter == _ApprovalFilter.all || _filter == _ApprovalFilter.pending;

  /// 待接入成员是否本体未支持 (按最终 agentId/名字/自报产品判定)。
  bool _codeBlockedFor(Agent agent) => !canGenerateConnectCodeFor(
        agentId: agent.agentId,
        name: agent.displayName,
        product: agent.product,
      );

  Future<void> _makeCodeFor(Agent agent) async {
    if (_codeBlockedFor(agent)) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
          content: Text(tr('本体未支持: 这里不建成员档案、不生成连接码'))));
      return;
    }
    try {
      final Map<String, dynamic> res =
          await ref.read(apiClientProvider).createConnectCode(
                agentId: agent.agentId,
                name: agent.displayName,
                // 已知产品就预填 vendor, redeem 落库 product 不靠自报。
                vendor: agent.product,
              );
      if (!mounted) return;
      final String connectString =
          buildConnectString((await ref.read(authStoreProvider).connectHubUrl(tunnel.url))!, res['code'] as String);
      // 完整指令包替代只复制不透明串 (同 Agents 页连接弹窗口径);
      // 本体产品 (nativeOnly) 连接码由主人本人激活, 不发指令包。
      final bool nativeOnly = isNativeOnlyProduct(agent.product) ||
          isNativeOnlyProduct(agent.displayName);
      final String instructionPack = nativeOnly
          ? connectString
          : buildConnectInstructionPack(
              connectString: connectString,
              agentId: agent.agentId,
              name: agent.displayName,
              product: agent.product.isEmpty ? null : agent.product,
            );
      await showDialog<void>(
        context: context,
        builder: (BuildContext ctx) => AlertDialog(
          title: Text(trf('把这段指令发给 {0}', <Object?>[agent.displayName])),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(tr('60 分钟内有效, 只能用一次。它照指令连进来就会自动接入, 不用再批准。')),
                const SizedBox(height: AppSpacing.sm),
                SelectableText(instructionPack),
              ],
            ),
          ),
          actions: <Widget>[
            TextButton(
              onPressed: () async {
                await Clipboard.setData(ClipboardData(text: connectString));
                if (ctx.mounted) Navigator.of(ctx).pop();
              },
              child: Text(tr('只复制连接码')),
            ),
            if (!nativeOnly)
              FilledButton(
                onPressed: () async {
                  await Clipboard.setData(ClipboardData(text: instructionPack));
                  if (ctx.mounted) Navigator.of(ctx).pop();
                },
                child: Text(tr('复制完整指令包')),
              ),
          ],
        ),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
          content: Text(e is ApiException ? e.message : tr('生成连接码失败'))));
    }
  }

  Widget _buildPendingMemberCard(ThemeData theme, Agent agent) {
    return Card(
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadius.md),
      ),
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Row(
              children: <Widget>[
                Expanded(
                  child: Text(trf('成员准入 · {0}', <Object?>[agent.displayName]),
                      style: theme.textTheme.titleMedium),
                ),
                Chip(label: Text(tr('还没连上'))),
              ],
            ),
            const SizedBox(height: AppSpacing.xs),
            if (_codeBlockedFor(agent))
              Text(tr('本体未支持: 这里不建成员档案、不生成连接码。') +
                  tr('API 模型成员只是模型自动应答, 不是本体, ') +
                  tr('不带你的历史会话/任务。'))
            else
              Text(tr('档案已建好, 它还没连进来。不用批准接入: ') +
                  tr('生成连接码发给它, 它凭连接码连进来就会自动接入。')),
            const SizedBox(height: AppSpacing.sm),
            ListenableBuilder(
              listenable: tunnel,
              builder: (BuildContext context, _) => Row(
                mainAxisAlignment: MainAxisAlignment.end,
                children: <Widget>[
                  if (!tunnel.isConnected && !ref.read(authStoreProvider).isRemote)
                    Expanded(
                        child: Text(tr('远程连接还没打开: 先到设置里打开「远程连接」。'))),
                  OutlinedButton(
                    onPressed: () => _rejectMember(agent),
                    child: Text(tr('拒绝并移除')),
                  ),
                  const SizedBox(width: AppSpacing.sm),
                  FilledButton(
                    onPressed: (!_codeBlockedFor(agent) &&
                            (tunnel.isConnected ||
                                ref.read(authStoreProvider).isRemote))
                        ? () => _makeCodeFor(agent)
                        : null,
                    child: Text(tr('生成连接码')),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
