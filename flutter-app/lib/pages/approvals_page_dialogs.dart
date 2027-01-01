part of 'approvals_page.dart';

mixin _ApprovalsDialogsMixin on _ApprovalsPageStateCore {
  Widget _buildPolicyCard(ThemeData theme) {
    final Map<String, dynamic> policy = _mcpPolicy!;
    return Card(
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadius.md),
      ),
      child: ExpansionTile(
        title: Text(tr('MCP 权限策略 (只读)')),
        children: <Widget>[
          Padding(
            padding: const EdgeInsets.all(AppSpacing.md),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(trf('层级: {0}', <Object?>[(policy['tiers'] as List<dynamic>? ?? <dynamic>[]).join(' > ')])),
                Text(trf('需批准的工具: {0}', <Object?>[(policy['confirm_tools'] as List<dynamic>? ?? <dynamic>[]).join(', ')])),
                Text(trf('批准有效期: {0} 分钟', <Object?>[policy['approval_ttl_minutes'] ?? '-'])),
                Text(tr('永远拒绝: 删账号/取消订阅/改密码/导出凭据/付款退款等')),
                Text(trf('可始终允许: {0}', <Object?>[(policy['always_allow_operations'] as List<dynamic>? ?? <dynamic>[]).join(', ')])),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Future<void> _createGrantDialog() async {
    final TextEditingController who = TextEditingController();
    String operation = _alwaysAllowOperations.first;
    final TextEditingController scope = TextEditingController();
    final TextEditingController maxUses = TextEditingController();
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => StatefulBuilder(
        builder: (BuildContext ctx, StateSetter setLocal) => AlertDialog(
          title: Text(tr('新建始终允许')),
          content: Column(mainAxisSize: MainAxisSize.min, children: <Widget>[
            TextField(
              controller: who,
              decoration: InputDecoration(labelText: tr('申请人 (成员 id)')),
            ),
            DropdownButton<String>(
              value: operation,
              isExpanded: true,
              items: _alwaysAllowOperations
                  .map((String op) =>
                      DropdownMenuItem<String>(value: op, child: Text(op)))
                  .toList(),
              onChanged: (String? v) =>
                  setLocal(() => operation = v ?? operation),
            ),
            TextField(
              controller: scope,
              decoration:
                  InputDecoration(labelText: tr('目标范围 (可空, 如 task-*)')),
            ),
            TextField(
              controller: maxUses,
              keyboardType: TextInputType.number,
              decoration: InputDecoration(labelText: tr('最多次数 (可空)')),
            ),
          ]),
          actions: [
            TextButton(
                onPressed: () => Navigator.pop(ctx, false),
                child: Text(tr('取消'))),
            FilledButton(
                onPressed: () => Navigator.pop(ctx, true),
                child: Text(tr('创建'))),
          ],
        ),
      ),
    );
    if (ok != true || who.text.trim().isEmpty) return;
    await _permPost('/approval-grants', <String, dynamic>{
      'requested_by': who.text.trim(),
      'operation': operation,
      'target_scope': scope.text.trim(),
      if (int.tryParse(maxUses.text.trim()) != null)
        'max_uses': int.parse(maxUses.text.trim()),
    }, tr('常允已创建'));
    unawaited(_loadGrants());
  }

  Future<void> _toggleGrantPaused(ApprovalGrant grant) async {
    final bool paused = _grantRaw(grant.grantId)?['paused'] == 1;
    try {
      await ref.read(apiClientProvider).patch(
          '/approval-grants/${grant.grantId}',
          data: <String, dynamic>{'paused': !paused});
      _snack(paused ? tr('常允已恢复') : tr('常允已暂停'));
      unawaited(_loadGrants());
    } catch (e) {
      _snack(e is ApiException ? e.message : tr('操作失败'));
    }
  }

  Future<void> _editGrantDialog(ApprovalGrant grant) async {
    final Map<String, dynamic>? raw = _grantRaw(grant.grantId);
    final TextEditingController scope =
        TextEditingController(text: '${raw?['target_scope'] ?? ''}');
    final TextEditingController maxUses =
        TextEditingController(text: '${raw?['max_uses'] ?? ''}');
    final TextEditingController days = TextEditingController();
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(tr('编辑始终允许')),
        content: Column(mainAxisSize: MainAxisSize.min, children: <Widget>[
          TextField(
            controller: scope,
            decoration: InputDecoration(labelText: tr('目标范围 (可空, 如 task-*)')),
          ),
          TextField(
            controller: maxUses,
            keyboardType: TextInputType.number,
            decoration: InputDecoration(labelText: tr('最多次数 (可空)')),
          ),
          TextField(
            controller: days,
            keyboardType: TextInputType.number,
            decoration: InputDecoration(labelText: tr('几天后到期 (可空)')),
          ),
        ]),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(ctx, false),
              child: Text(tr('取消'))),
          FilledButton(
              onPressed: () => Navigator.pop(ctx, true),
              child: Text(tr('保存'))),
        ],
      ),
    );
    if (ok != true) return;
    final int? d = int.tryParse(days.text.trim());
    try {
      await ref.read(apiClientProvider).patch(
          '/approval-grants/${grant.grantId}',
          data: <String, dynamic>{
            'target_scope': scope.text.trim(),
            'max_uses': int.tryParse(maxUses.text.trim()),
            if (d != null)
              'expires_at':
                  DateTime.now().add(Duration(days: d)).toUtc().toIso8601String(),
          });
      _snack(tr('常允已更新'));
      unawaited(_loadGrants());
    } catch (e) {
      _snack(e is ApiException ? e.message : tr('操作失败'));
    }
  }

  Future<void> _rejectMember(Agent agent) async {
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(trf('拒绝并移除 {0}?', <Object?>[agent.displayName])),
        content: Text(tr('移除后它不能接入, 订阅也会释放。之后可重新邀请。')),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(ctx, false),
              child: Text(tr('取消'))),
          FilledButton(
              onPressed: () => Navigator.pop(ctx, true),
              child: Text(tr('拒绝并移除'))),
        ],
      ),
    );
    if (ok != true) return;
    try {
      await ref.read(apiClientProvider).suspendAgent(agent.agentId);
      _snack(tr('成员已拒绝并移除'));
      unawaited(_load(silent: true));
    } catch (e) {
      _snack(e is ApiException ? e.message : tr('移除失败'));
    }
  }

  Future<void> _scopesDialog() async {
    final client = ref.read(apiClientProvider);
    List<Agent> agents;
    try {
      agents = await client.listAgents();
    } catch (e) {
      _snack(e is ApiException ? e.message : tr('加载成员失败'));
      return;
    }
    if (!mounted) return;
    final Agent? picked = await showDialog<Agent>(
      context: context,
      builder: (BuildContext ctx) => SimpleDialog(
        title: Text(tr('选择成员查看权限范围')),
        children: <Widget>[
          for (final Agent a in agents)
            SimpleDialogOption(
              onPressed: () => Navigator.pop(ctx, a),
              child: Text('${a.displayName} (${a.agentId})'),
            ),
        ],
      ),
    );
    if (picked == null || !mounted) return;
    Map<String, dynamic> data;
    try {
      data = await client
          .get('/agents/${Uri.encodeComponent(picked.agentId)}/scopes');
    } catch (e) {
      _snack(e is ApiException ? e.message : tr('加载权限范围失败'));
      return;
    }
    final List<String> all = (data['all_scopes'] as List<dynamic>? ?? <dynamic>[])
        .map((dynamic e) => '$e')
        .toList();
    final Set<String> current =
        (data['scopes'] as List<dynamic>? ?? <dynamic>[])
            .map((dynamic e) => '$e')
            .toSet();
    if (!mounted) return;
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => StatefulBuilder(
        builder: (BuildContext ctx, StateSetter setLocal) => AlertDialog(
          title: Text(trf('{0} 的权限范围', <Object?>[picked.displayName])),
          content: SizedBox(
            width: 360,
            child: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: <Widget>[
                  if (data['live_keys'] == 0)
                    Text(tr('该成员还没有生效的钥匙, 连上后才能改权限范围。')),
                  for (final String scope in all)
                    CheckboxListTile(
                      dense: true,
                      title: Text(scope),
                      value: current.contains(scope),
                      onChanged: data['live_keys'] == 0
                          ? null
                          : (bool? v) => setLocal(() {
                                if (v == true) {
                                  current.add(scope);
                                } else {
                                  current.remove(scope);
                                }
                              }),
                    ),
                ],
              ),
            ),
          ),
          actions: [
            TextButton(
                onPressed: () => Navigator.pop(ctx, false),
                child: Text(tr('取消'))),
            FilledButton(
                onPressed: data['live_keys'] == 0
                    ? null
                    : () => Navigator.pop(ctx, true),
                child: Text(tr('保存'))),
          ],
        ),
      ),
    );
    if (ok != true) return;
    try {
      await client.patch(
          '/agents/${Uri.encodeComponent(picked.agentId)}/scopes',
          data: <String, dynamic>{'scopes': current.toList()});
      _snack(tr('权限范围已更新, 下次请求生效'));
    } catch (e) {
      _snack(e is ApiException ? e.message : tr('保存失败'));
    }
  }
}
