part of 'approvals_page.dart';

mixin _ApprovalsDecideMixin on _ApprovalsPageStateCore {
  // 一键批准唯一谓词 (B1): 只有例行 8 类动作可批量批准, 与
  // always-allow 同一集合。操作卡/预算/工作流等 R-01 项必须逐项
  // 审看, 绝不进一键批准。计数/标签/批量循环/按钮显隐全走此谓词。
  // 精确集合成员判定: 拼写变体 (MCP.SEND_TASK 等) 不进批量,
  // fail-safe; 后端对真实行做规范化, 无合法项损失。
  bool _bulkEligible(Approval a) =>
      a.status == 'pending' && _alwaysAllowOperations.contains(a.operation);

  // 一键批准的 N: 只数可批量项 (不含 R-01, 不含待接入成员)。
  int get _pendingApprovalCount => _approvals.where(_bulkEligible).length;

  // 须逐项审看的待处理项数 (R-01 等), 按钮旁提示。
  int get _individualReviewCount => _approvals
      .where((Approval a) => a.status == 'pending' && !_bulkEligible(a))
      .length;

  Future<void> _decide(Approval approval, bool approve) async {
    // 防重复点 + 一键批准进行中不允许手动插队。
    if (_decidingIds.contains(approval.approvalId) || _bulkApproving) return;
    // 批准不再弹原因框 (用户 2026-12-19 定: 审批不需要原因);
    // 拒绝保留原因框, 拒绝理由对申请人更有价值。
    String reason = '';
    if (!approve) {
      final String? input = await _promptReason(tr('拒绝审批'));
      if (input == null || !mounted) return;
      reason = input;
    }
    setState(() => _decidingIds.add(approval.approvalId));
    try {
      final client = ref.read(apiClientProvider);
      final Approval updated = approve
          ? await client.approveApproval(approval.approvalId, reason)
          : await client.denyApproval(approval.approvalId, reason);
      if (!mounted) return;
      if (approve) {
        // 先播约 650ms 成功动画 (对勾+已批准), 再把行更新为已批准,
        // 让用户确认点击生效, 免得行立刻变化把动画截断。
        setState(() =>
            _approvePhase[approval.approvalId] = _ApprovePhase.success);
        await Future<void>.delayed(const Duration(milliseconds: 650));
        if (!mounted) return;
      }
      // 成功即时更新本行+提示, 不只靠 SSE 事件 (事件漏收曾表现为
      // 点了确认无反应); 再静默全量刷新对齐徽标与待接入成员。
      setState(() {
        _approvals = _approvals
            .map((Approval a) =>
                a.approvalId == updated.approvalId ? updated : a)
            .toList();
      });
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(approve ? tr('已批准') : tr('已拒绝'))),
      );
      unawaited(_load(silent: true));
    } catch (e) {
      if (!mounted) return;
      final bool timedOut = e is ApiException && e.code == 'timeout';
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(timedOut
              ? tr('Hub 响应太慢, 结果未知。正在刷新核对, 还在待处理再点一次')
              : (e is ApiException
                  ? e.message
                  : (approve ? tr('批准失败') : tr('拒绝失败')))),
        ),
      );
      if (timedOut) {
        // 超时结果未知: 等刷新核对完才恢复按钮 (KL2), 免得重复
        // 批准已生效的; 刷新本身也慢时封顶等待, 不无限禁用。
        try {
          await _load(silent: true).timeout(const Duration(seconds: 30));
        } on TimeoutException {
          // 刷新未在封顶内回来: 恢复按钮, 陈旧标记已由 _load 处理。
        }
      } else {
        // 非超时错误也后台刷新对齐 (KL5), 如已被别处处理。
        unawaited(_load(silent: true));
      }
    } finally {
      if (mounted) {
        setState(() {
          _decidingIds.remove(approval.approvalId);
          _approvePhase.remove(approval.approvalId);
        });
      }
    }
  }


  // 一键批准例行权限: 服务端一请求批量 (B1 谓词同集合), 不弹框;
  // R-01 项不碰。老 Hub 无批量端点 (404) 回退逐条顺序批准,
  // 单项失败不中断整批, 失败项留在待处理。
  Future<void> _approveAll() async {
    if (_bulkApproving) return;
    final List<Approval> pending = _approvals.where(_bulkEligible).toList();
    if (pending.isEmpty) return;
    setState(() {
      _bulkApproving = true;
      _bulkDone = 0;
      _bulkTotal = pending.length;
    });
    final client = ref.read(apiClientProvider);
    try {
      final Map<String, dynamic> result =
          await client.approveAllRoutineApprovals();
      if (!mounted) return;
      // P2/B-P2-R2: degraded 响应 (数字缺失/非数字/非整数/超快照/
      // 负数) 按结果未知处理: 不 toInt 截断伪造数字, 不乐观标记
      // (计数相等不证集合相等, 快照外新到项会被误标), 只靠刷新
      // 对齐真实集合。
      final Object? okRaw = result['approved'];
      final Object? remainingRaw = result['remaining_pending'];
      final num? okNum = okRaw is num ? okRaw : null;
      final num? remainingNum =
          remainingRaw is num ? remainingRaw : null;
      bool isCount(num? v) =>
          v != null && v.isFinite && v == v.truncate();
      final bool degraded = !isCount(okNum) ||
          !isCount(remainingNum) ||
          okNum! < 0 ||
          remainingNum! < 0 ||
          okNum > pending.length;
      if (degraded) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
                tr('Hub 响应太慢, 结果未知。正在刷新核对, 还在待处理再点一次')),
          ),
        );
        return;
      }
      final int ok = okNum.toInt();
      final int remaining = remainingNum.toInt();
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(remaining > 0
              ? trf('已批准 {0} 项, 仍有 {1} 项等验收需逐项处理',
                  <Object?>[ok, remaining])
              : trf('已批准 {0} 项', <Object?>[ok])),
        ),
      );
    } on ApiException catch (e) {
      if (!mounted) return;
      if (e.statusCode == 404) {
        await _approveAllLegacy(pending);
      } else {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(e.code == 'timeout'
                ? tr('Hub 响应太慢, 结果未知。正在刷新核对, 还在待处理再点一次')
                : e.message),
          ),
        );
      }
    } catch (_swE, _swSt) { logSwallowed('approvals_page.dart', _swE, _swSt);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(tr('批准失败'))),
      );
    } finally {
      if (mounted) {
        setState(() => _bulkApproving = false);
        unawaited(_load(silent: true));
      }
    }
  }

  /// 老 Hub 回退: 逐条顺序批准 (原一键批准实现)。
  Future<void> _approveAllLegacy(List<Approval> pending) async {
    final client = ref.read(apiClientProvider);
    int ok = 0;
    final List<String> failed = <String>[];
    for (final Approval approval in pending) {
      if (!mounted) return;
      setState(() => _decidingIds.add(approval.approvalId));
      try {
        final Approval updated =
            await client.approveApproval(approval.approvalId, '');
        if (!mounted) return;
        setState(() {
          _approvals = _approvals
              .map((Approval a) =>
                  a.approvalId == updated.approvalId ? updated : a)
              .toList();
        });
        ok++;
      } catch (_swE, _swSt) { logSwallowed('approvals_page.dart', _swE, _swSt);
        failed.add('${approval.operation} · ${approval.requestedBy} · '
            '${approval.approvalId.length > 8 ? approval.approvalId.substring(0, 8) : approval.approvalId}');
      } finally {
        if (mounted) {
          setState(() {
            _decidingIds.remove(approval.approvalId);
            _bulkDone++;
          });
        }
      }
    }
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(failed.isNotEmpty
            ? trf('已批准 {0} 项, 失败 {1} 项: {2}',
                <Object?>[ok, failed.length, failed.join(', ')])
            : trf('已批准 {0} 项', <Object?>[ok])),
      ),
    );
  }

  // ---- 决策收件箱: 等验收的任务分组 ----
  // 与权限批准同屏但不混批: 验收绑交付证据, 只收主人本人能验收
  // 的卡 (ownerCanReview)。
  // muse 2026-12-27 定版: 不能操作的待审不进权限页, 只显示能
  // 批/拒的; QA 卡过滤隐藏不删数据。别人验收的卡与 QA 卡都不
  // 在权限页出现 (任务页仍可见), 计数/一键验收/空态同口径。
  List<FleetTask> get _inReviewTasks => _fleet.inReviewTasks;
  List<FleetTask> get _ownerReviewTasks => _inReviewTasks
      .where((FleetTask t) => t.ownerCanReview && !isQaReviewTask(t))
      .toList();

  Future<void> _reviewFleetTask(FleetTask task, bool accept) async {
    if (_reviewingTaskIds.contains(task.taskId) || _bulkReviewing) return;
    setState(() => _reviewingTaskIds.add(task.taskId));
    try {
      await ref.read(apiClientProvider).reviewFleetTask(task.taskId, accept);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(accept ? tr('验收通过') : tr('已退回'))),
      );
      unawaited(_loadFleet());
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
            content:
                Text(trf('验收操作失败: {0}', <Object?>[e]))),
      );
    } finally {
      if (mounted) {
        setState(() => _reviewingTaskIds.remove(task.taskId));
      }
    }
  }

  Future<void> _acceptAllOwnerReview() async {
    if (_bulkReviewing) return;
    // P4: 批量查在途集, 单卡验收进行中的卡不进批量 (防双入口
    // 并发重复提交; 后端 in_review 守卫是第二道)。
    final List<FleetTask> tasks = _ownerReviewTasks
        .where((FleetTask t) => !_reviewingTaskIds.contains(t.taskId))
        .toList();
    if (tasks.isEmpty) return;
    final List<String> lines = <String>[
      for (final FleetTask t in tasks.take(20))
        '· ${t.title.isEmpty ? t.taskId : t.title}',
      if (tasks.length > 20)
        trf('…另有 {0} 张', <Object?>[tasks.length - 20]),
    ];
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext dialogContext) => AlertDialog(
        title: Text(trf('一键验收 ({0})', <Object?>[tasks.length])),
        content: SingleChildScrollView(
          child: Text(
            tr('只验收下面这些由你验收、等验收的任务; 验收人是别人的和高风险动作不在内。') +
                '\n\n' +
                lines.join('\n'),
          ),
        ),
        actions: [
          TextButton(
              onPressed: () => Navigator.pop(dialogContext, false),
              child: Text(tr('取消'))),
          FilledButton(
              onPressed: () => Navigator.pop(dialogContext, true),
              child: Text(tr('全部验收通过'))),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    setState(() {
      _bulkReviewing = true;
      _reviewingTaskIds.addAll(tasks.map((FleetTask t) => t.taskId));
    });
    int done = 0;
    final List<String> failed = <String>[];
    for (final FleetTask task in tasks) {
      if (!mounted) return;
      try {
        await ref
            .read(apiClientProvider)
            .reviewFleetTask(task.taskId, true);
        done++;
      } catch (_swE, _swSt) { logSwallowed('approvals_page.dart', _swE, _swSt);
        failed.add(task.taskId);
      }
    }
    if (!mounted) return;
    setState(() {
      _bulkReviewing = false;
      _reviewingTaskIds
          .removeAll(tasks.map((FleetTask t) => t.taskId));
    });
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(failed.isNotEmpty
            ? trf('已验收 {0} 张, 失败 {1} 张: {2}',
                <Object?>[done, failed.length, failed.join(', ')])
            : trf('已验收 {0} 张', <Object?>[done])),
      ),
    );
    unawaited(_loadFleet());
  }

  Widget _buildFleetReviewCard(ThemeData theme) {
    // 只显示能验收的卡: 别人验收/QA 卡已过滤, 不进权限页。
    final List<FleetTask> tasks = _ownerReviewTasks;
    final int mine = _ownerReviewTasks
        .where((FleetTask t) => !_reviewingTaskIds.contains(t.taskId))
        .length;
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
                child: Text(trf('等验收的任务 ({0})', <Object?>[tasks.length]),
                    style: theme.textTheme.titleMedium),
              ),
              if (mine > 0)
                FilledButton.tonal(
                  style: AppColors.tonalButtonStyle(context),
                  onPressed: _bulkReviewing ? null : _acceptAllOwnerReview,
                  child: Text(_bulkReviewing
                      ? tr('验收中…')
                      : trf('一键验收 ({0})', <Object?>[mine])),
                ),
            ]),
            const SizedBox(height: AppSpacing.xs),
            Text(
              tr('验收看交付成果, 与上面的权限批准分开; 只一键验收由你验收的卡。'),
              style: theme.textTheme.bodySmall,
            ),
            for (final FleetTask t in tasks) ...<Widget>[
              const SizedBox(height: AppSpacing.sm),
              Row(children: <Widget>[
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      Text(t.title.isEmpty ? t.taskId : t.title),
                      Text(
                        trf('舰队 {0} · 派单: {1} · 验收: {2}', <Object?>[
                          t.taskId,
                          t.dispatcher ?? '-',
                          t.reviewer ?? '-',
                        ]),
                        style: theme.textTheme.bodySmall,
                      ),
                    ],
                  ),
                ),
                FilledButton(
                  onPressed: (_bulkReviewing ||
                          _reviewingTaskIds.contains(t.taskId))
                      ? null
                      : () => _reviewFleetTask(t, true),
                  child: Text(tr('验收通过')),
                ),
                const SizedBox(width: AppSpacing.sm),
                OutlinedButton(
                  onPressed: (_bulkReviewing ||
                          _reviewingTaskIds.contains(t.taskId))
                      ? null
                      : () => _reviewFleetTask(t, false),
                  child: Text(tr('退回')),
                ),
              ]),
            ],
          ],
        ),
      ),
    );
  }
}
