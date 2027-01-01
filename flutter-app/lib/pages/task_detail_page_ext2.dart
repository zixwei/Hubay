part of 'task_detail_page.dart';

// ignore_for_file: invalid_use_of_protected_member

extension _TaskDetailPageExt2 on _TaskDetailPageState {
  Future<List<Map<String, dynamic>>> _loadAgents() async {
    final apiClient = ref.read(apiClientProvider);
    final rawList = await apiClient.getList('/agents');
    return rawList
        .map((e) => Map<String, dynamic>.from(e as Map))
        .where((m) =>
            (m['status'] as String?)?.toLowerCase() == 'active' &&
            !kSeedAgentIds.contains(m['agent_id']?.toString()))
        .toList();
  }

  Future<void> _openRelayDialog() async {
    List<Map<String, dynamic>> agents;
    showDialog<void>(
      context: context,
      barrierDismissible: false,
      builder: (_) => const Center(child: CircularProgressIndicator()),
    );
    try {
      agents = await _loadAgents();
    } catch (e) {
      if (!mounted) return;
      Navigator.of(context, rootNavigator: true).pop();
      final message = e is ApiException ? e.message : tr('加载 Agent 列表失败, 请重试');
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));
      return;
    }
    if (!mounted) return;
    Navigator.of(context, rootNavigator: true).pop();
    if (agents.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(tr('暂无可用 Agent, 无法转交'))),
      );
      return;
    }
    final result = await showDialog<_RelayFormResult>(
      context: context,
      builder: (_) => _RelayDialog(agents: agents),
    );
    if (result == null) return;
    if (!mounted) return;
    showDialog<void>(
      context: context,
      barrierDismissible: false,
      builder: (_) => const Center(child: CircularProgressIndicator()),
    );
    try {
      final apiClient = ref.read(apiClientProvider);
      final body = <String, dynamic>{'agent_id': result.agentId};
      if (result.title != null && result.title!.isNotEmpty) {
        body['title'] = result.title;
      }
      await apiClient.relayTask(widget.taskId, body);
      if (!mounted) return;
      Navigator.of(context, rootNavigator: true).pop();
      Navigator.of(context).pop();
    } catch (e) {
      if (!mounted) return;
      Navigator.of(context, rootNavigator: true).pop();
      final message = e is ApiException ? e.message : tr('转交任务失败, 请重试');
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));
    }
  }

  /// 终止: POST /tasks/{id}/status {status: cancelled, reason}。
  Future<void> _openCancelDialog() async {
    if (_terminateBlockReason != null) return;
    final TextEditingController reasonCtl = TextEditingController();
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(tr('终止任务')),
        content: Column(mainAxisSize: MainAxisSize.min, children: <Widget>[
          Text(tr('终止后任务变为已取消, 负责人将收到状态变更。')),
          TextField(
            key: const Key('task-terminate-reason'),
            controller: reasonCtl,
            decoration: InputDecoration(labelText: tr('终止原因 (可空)')),
          ),
        ]),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: Text(tr('不终止')),
          ),
          FilledButton(
            key: const Key('task-terminate-confirm'),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: Text(tr('确定终止')),
          ),
        ],
      ),
    );
    final String reason = reasonCtl.text.trim();
    reasonCtl.dispose();
    if (confirmed != true || !mounted) return;
    setState(() => _busyAction = true);
    try {
      await ref.read(apiClientProvider).setTaskStatus(widget.taskId, {
        'status': 'cancelled',
        'reason': reason.isEmpty ? tr('控制台终止') : reason,
      });
      _snack(tr('已终止'));
      await _loadTaskDetail(showSpinner: false);
    } catch (e) {
      if (!mounted) return;
      final message = e is ApiException ? e.message : tr('终止任务失败, 请重试');
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));
    } finally {
      if (mounted) setState(() => _busyAction = false);
    }
  }

  Widget _actionButtons() {
    final String? editBlock = _editBlockReason;
    final String? reassignBlock = _reassignBlockReason;
    final String? terminateBlock = _terminateBlockReason;
    final List<String> reasons = <String>{
      if (editBlock != null) trf('编辑: {0}', <Object?>[editBlock]),
      if (reassignBlock != null) trf('改派: {0}', <Object?>[reassignBlock]),
      if (terminateBlock != null)
        trf('终止: {0}', <Object?>[terminateBlock]),
    }.toList();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Wrap(spacing: AppSpacing.sm, runSpacing: AppSpacing.xs, children: <Widget>[
          OutlinedButton.icon(
            key: const Key('task-edit-button'),
            onPressed: editBlock == null ? _openEditDialog : null,
            icon: const Icon(Icons.edit_outlined, size: 16),
            label: Text(tr('编辑')),
          ),
          OutlinedButton.icon(
            key: const Key('task-reassign-button'),
            onPressed: reassignBlock == null ? _openReassignDialog : null,
            icon: const Icon(Icons.swap_horiz, size: 16),
            label: Text(_task?.status.toLowerCase() == 'completed'
                ? tr('转交')
                : tr('改派')),
          ),
          OutlinedButton.icon(
            key: const Key('task-terminate-button'),
            onPressed: terminateBlock == null ? _openCancelDialog : null,
            icon: const Icon(Icons.stop_circle_outlined, size: 16),
            label: Text(tr('终止')),
          ),
        ]),
        for (final String r in reasons)
          Padding(
            padding: const EdgeInsets.only(top: 2),
            child: Text(r,
                style: Theme.of(context).textTheme.labelSmall?.copyWith(
                    color: AppColors.statusAmber)),
          ),
      ],
    );
  }

  /// 任务详情抽屉: 元数据 + 编辑/改派/终止 (与卡上同入口同禁用规则)。
  Widget _buildDrawer() {
    final TaskItem? task = _task;
    return Drawer(
      key: const Key('task-detail-drawer'),
      child: SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(AppSpacing.md),
          child: task == null
              ? Text(tr('任务未加载'))
              : ListView(children: <Widget>[
                  Text(task.title,
                      style: Theme.of(context).textTheme.titleMedium),
                  const SizedBox(height: AppSpacing.sm),
                  Text(trf('状态: {0}', <Object?>[task.statusLabel])),
                  Text(trf('负责人: {0}',
                      <Object?>[task.agentId.isEmpty ? tr('未指派') : task.agentId])),
                  if (task.projectId != null && task.projectId!.isNotEmpty)
                    Text(trf('项目: {0}', <Object?>[task.projectId])),
                  if (task.createdAt != null)
                    Text(trf('创建: {0}', <Object?>[
                      task.createdAt!.toLocal().toString().substring(0, 19)
                    ])),
                  if (task.updatedAt != null)
                    Text(trf('更新: {0}', <Object?>[
                      task.updatedAt!.toLocal().toString().substring(0, 19)
                    ])),
                  Text(trf('重试次数: {0}', <Object?>[task.attemptCount])),
                  if (task.failureReason != null &&
                      task.failureReason!.isNotEmpty)
                    Text(trf('失败原因: {0}', <Object?>[task.failureReason])),
                  const Divider(height: AppSpacing.lg),
                  _actionButtons(),
                  const SizedBox(height: AppSpacing.sm),
                  OutlinedButton.icon(
                    key: const Key('task-drawer-refresh'),
                    onPressed: _retryRefresh,
                    icon: const Icon(Icons.refresh, size: 16),
                    label: Text(tr('刷新')),
                  ),
                ]),
        ),
      ),
    );
  }

  String _extensionForContentType(String contentType) {
    switch (contentType) {
      case 'text/plain':
        return '.txt';
      case 'application/json':
        return '.json';
      case 'text/markdown':
        return '.md';
      case 'text/csv':
        return '.csv';
      default:
        return '';
    }
  }

  Future<void> _saveArtifactToFile(String artifactId, String contentType, String data) async {
    try {
      final bytes = base64Decode(data);
      final fileName = '$artifactId${_extensionForContentType(contentType)}';
      final path = await FilePicker.platform.saveFile(
        dialogTitle: tr('保存产出物'),
        fileName: fileName,
        bytes: bytes,
      );
      if (!mounted) return;
      if (path != null && path.isNotEmpty) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(trf('已保存到 {0}', <Object?>[path]))),
        );
      }
    } catch (e) {
      if (!mounted) return;
      final message = e is ApiException ? e.message : tr('保存产出物失败, 请重试');
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));
    }
  }

  Future<void> _openArtifact(ArtifactMeta artifact) async {
    try {
      final apiClient = ref.read(apiClientProvider);
      final raw =
          await apiClient.readTaskArtifact(widget.taskId, artifact.artifactId);
      if (!mounted) return;
      final contentType =
          (raw['content_type'] as String?) ?? artifact.contentType;
      final status = (raw['status'] as String?) ?? artifact.status;
      final data = raw['data'] as String?;
      final sha256 = raw['sha256'] as String?;
      final canSave = status == 'COMPLETED' && data != null;
      if (status == 'COMPLETED' &&
          contentType.startsWith('text/') &&
          data != null) {
        final text = utf8.decode(base64Decode(data));
        await showDialog<void>(
          context: context,
          builder: (_) => AlertDialog(
            title: Text(trf('产出物内容: {0}', <Object?>[artifact.artifactId])),
            content: SizedBox(
              width: 480,
              child: SingleChildScrollView(child: SelectableText(text)),
            ),
            actions: [
              if (canSave)
                TextButton(
                  onPressed: () =>
                      _saveArtifactToFile(artifact.artifactId, contentType, data),
                  child: Text(tr('保存到文件')),
                ),
              TextButton(
                onPressed: () => Navigator.of(context).pop(),
                child: Text(tr('关闭')),
              ),
            ],
          ),
        );
      } else {
        await showDialog<void>(
          context: context,
          builder: (_) => AlertDialog(
            title: Text(trf('产出物信息: {0}', <Object?>[artifact.artifactId])),
            content: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(trf('内容类型: {0}', <Object?>[contentType])),
                Text(trf('大小: {0}/{1}', <Object?>[artifact.receivedSize, artifact.totalSize])),
                Text(trf('SHA256: {0}', <Object?>[sha256 ?? tr('未知')])),
              ],
            ),
            actions: [
              if (canSave)
                TextButton(
                  onPressed: () =>
                      _saveArtifactToFile(artifact.artifactId, contentType, data),
                  child: Text(tr('保存到文件')),
                ),
              TextButton(
                onPressed: () => Navigator.of(context).pop(),
                child: Text(tr('关闭')),
              ),
            ],
          ),
        );
      }
    } catch (e) {
      if (!mounted) return;
      if (e is ApiException && e.statusCode == 409) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(tr('产出物尚未完成, 暂不可读'))),
        );
        return;
      }
      final message = e is ApiException ? e.message : tr('读取产出物失败, 请重试');
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(message)));
    }
  }

  Widget _buildContent() {
    final task = _task!;
    return Padding(
      padding: const EdgeInsets.all(AppSpacing.lg),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (_taskError != null)
            Padding(
              key: const Key('task-detail-stale'),
              padding: const EdgeInsets.only(bottom: AppSpacing.sm),
              child: Row(children: <Widget>[
                Expanded(
                  child: Text(
                    trf('刷新失败, 显示的是上次数据: {0}',
                        <Object?>[_taskError]),
                    style: Theme.of(context)
                        .textTheme
                        .bodySmall
                        ?.copyWith(color: AppColors.statusAmber),
                  ),
                ),
                OutlinedButton.icon(
                  key: const Key('task-detail-stale-retry'),
                  onPressed: _retryRefresh,
                  icon: const Icon(Icons.refresh, size: 16),
                  label: Text(tr('重试刷新')),
                ),
              ]),
            ),
          Align(
            alignment: Alignment.centerRight,
            child: Builder(
              builder: (BuildContext ctx) => TextButton.icon(
                key: const Key('task-detail-drawer-open'),
                onPressed: () => Scaffold.of(ctx).openEndDrawer(),
                icon: const Icon(Icons.info_outline, size: 16),
                label: Text(tr('详情抽屉')),
              ),
            ),
          ),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(AppSpacing.md),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text(task.title,
                            style: Theme.of(context).textTheme.titleLarge),
                      ),
                      Chip(label: Text(task.statusLabel)),
                    ],
                  ),
                  const SizedBox(height: AppSpacing.xs),
                  // A2: 中文状态 + identity row; Trace/内部 ID 收起。
                  AgentIdentityRow(
                    name: task.agentId.isEmpty ? tr('未指派') : task.agentId,
                    vendor: task.agentId,
                    logoSize: 20,
                  ),
                  ExpansionTile(
                    tilePadding: EdgeInsets.zero,
                    childrenPadding: EdgeInsets.zero,
                    title: Text(tr('技术详情'),
                        style: Theme.of(context).textTheme.bodySmall),
                    children: <Widget>[
                      Align(
                        alignment: Alignment.centerLeft,
                        child: Text(
                            trf('负责人编号: {0}', <Object?>[task.agentId])),
                      ),
                      Align(
                        alignment: Alignment.centerLeft,
                        child: Text(trf('追踪编号: {0}',
                            <Object?>[task.traceId ?? '-'])),
                      ),
                    ],
                  ),
                  if (task.failureReason != null &&
                      task.failureReason!.isNotEmpty)
                    Padding(
                      padding: const EdgeInsets.only(top: AppSpacing.xs),
                      child: Text(
                        trf('失败原因: {0}', <Object?>[task.failureReason]),
                        style: TextStyle(
                            color: Theme.of(context).colorScheme.error),
                      ),
                    ),
                  const SizedBox(height: AppSpacing.sm),
                  _actionButtons(),
                ],
              ),
            ),
          ),
          const SizedBox(height: AppSpacing.md),
          Expanded(
            flex: 3,
            child: _buildMessages(),
          ),
          if (_timeline != null) ...[
            const SizedBox(height: AppSpacing.md),
            Row(
              children: [
                Expanded(
                  child: Text(tr('派单时间线'),
                      style: Theme.of(context).textTheme.titleMedium),
                ),
                TextButton.icon(
                  icon: const Icon(Icons.fact_check_outlined, size: 18),
                  label: Text(tr('结果与审计')),
                  onPressed: () {
                    Navigator.of(context).push(
                      MaterialPageRoute<void>(
                        builder: (context) => AuditPage(
                          taskId: widget.taskId,
                          taskTitle: _task?.title,
                        ),
                      ),
                    );
                  },
                ),
              ],
            ),
            if (_timeline!.entries.isNotEmpty) ...[
              const SizedBox(height: AppSpacing.sm),
              _buildTimeline(_timeline!),
            ],
          ],
          const SizedBox(height: AppSpacing.md),
          Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _messageController,
                  decoration: InputDecoration(hintText: tr('发送消息...')),
                  onSubmitted: (_) => _sending ? null : _sendMessage(),
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              FilledButton(
                onPressed: _sending ? null : _sendMessage,
                child: Text(tr('发送')),
              ),
            ],
          ),
          const SizedBox(height: AppSpacing.md),
          Text(tr('产出物'), style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: AppSpacing.sm),
          Expanded(
            flex: 2,
            child: _buildArtifacts(),
          ),
        ],
      ),
    );
  }

  // 派单时间线 (Buildathon #b9f7g0): 租约横幅 + 竖向事件流 +
  // ACK/结果/审计/成本摘要。数据缺口 (心跳无历史等) 如实标注, 不造假。
  Widget _buildTimeline(TaskTimeline tl) {
    final ThemeData theme = Theme.of(context);
    final ColorScheme scheme = theme.colorScheme;
    final TimelineLease lease = tl.lease;
    final bool leaseExpired = lease.leaseState == 'expired';
    String leaseText;
    if (lease.leaseState == 'none' || lease.holder == null) {
      leaseText = tr('暂无持有者');
    } else {
      final String attempt =
          lease.currentAttempt == null ? '' : ' · ${lease.currentAttempt}';
      final String until = lease.leaseExpires == null
          ? ''
          : trf(' · 租约至 {0}', <Object?>[formatLocalDateTimeSeconds(lease.leaseExpires)]);
      final String left = lease.secondsRemaining == null
          ? ''
          : leaseExpired
              ? tr(' · 已过期')
              : trf(' · 剩 {0} 分钟', <Object?>[(lease.secondsRemaining! / 60).ceil()]);
      leaseText = trf('持有 {0}{1}{2}{3}', <Object?>[lease.holder, attempt, until, left]);
    }
    final TimelineAckSummary ack = tl.ackSummary;
    final String latency = ack.firstAckLatencySeconds == null
        ? ''
        : trf(' · 首个 ACK {0}s', <Object?>[ack.firstAckLatencySeconds!.toStringAsFixed(0)]);
    final List<String> summary = <String>[
      trf('ACK {0}/{1} 已确认 · 待确认 {2} · 未送达 {3}{4}', <Object?>[ack.acked, ack.total, ack.pending, ack.undelivered, latency]),
      if (tl.result.label != null)
        trf('结果: {0}{1}', <Object?>[tl.result.label, tl.result.statusLabel == null ? '' : ' · ${tl.result.statusLabel}']),
      if (tl.auditSummary.count > 0)
        trf('审计 {0} 条 · 最新 seq {1}', <Object?>[tl.auditSummary.count, tl.auditSummary.latestSeq ?? '-']),
      if (tl.heartbeatCurrent != null)
        trf('心跳: {0} {1}', <Object?>[tl.heartbeatCurrent!.role, tl.heartbeatCurrent!.status]) +
            '${tl.heartbeatCurrent!.progress.isEmpty ? '' : ' · ${tl.heartbeatCurrent!.progress}'}' +
            ' · ${formatLocalDateTimeSeconds(tl.heartbeatCurrent!.at)}',
      if (tl.heartbeatHistory.isNotEmpty)
        trf('心跳历史 {0} 条 · 最新 ', <Object?>[tl.heartbeatHistory.length]) +
            '${tl.heartbeatHistory.last.summary} · ' +
            '${formatLocalDateTimeSeconds(tl.heartbeatHistory.last.at)}',
    ];
    final List<String> gapNotes = <String>[
      if (tl.gaps.contains('heartbeat_history_missing'))
        tr('心跳暂只有当前状态, 无历史序列 (历史记录上线前的任务)'),
      if (tl.gaps.contains('no_router_events')) tr('暂无路由器事件'),
    ];
    return Container(
      padding: const EdgeInsets.all(AppSpacing.sm),
      decoration: BoxDecoration(
        color: scheme.surfaceContainerHighest.withValues(alpha: 0.35),
        borderRadius: BorderRadius.circular(12),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(leaseText,
              style: theme.textTheme.labelMedium?.copyWith(
                  color: leaseExpired ? scheme.error : scheme.primary,
                  fontWeight: FontWeight.w600)),
          if (tl.attempts.isNotEmpty) ...[
            const SizedBox(height: AppSpacing.xs),
            Wrap(
              spacing: AppSpacing.xs,
              runSpacing: AppSpacing.xs,
              children: [
                for (final TimelineAttempt a in tl.attempts)
                  Chip(
                    label: Text('${a.attemptId} ${a.role} ${a.status}',
                        style: theme.textTheme.labelSmall),
                    visualDensity: VisualDensity.compact,
                  ),
              ],
            ),
          ],
          const SizedBox(height: AppSpacing.sm),
          SizedBox(
            height: 200,
            child: ListView.builder(
              itemCount: tl.entries.length,
              itemBuilder: (context, index) {
                final TimelineEntry e = tl.entries[index];
                final bool blocked = e.eventType == 'risk_blocked' ||
                    e.category == 'block';
                final String detail = e.detailSummary;
                return Padding(
                  padding: const EdgeInsets.only(bottom: AppSpacing.xs),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Padding(
                        padding: const EdgeInsets.only(top: 5),
                        child: Container(
                          width: 8,
                          height: 8,
                          decoration: BoxDecoration(
                            shape: BoxShape.circle,
                            color: _categoryColor(scheme, e.category),
                          ),
                        ),
                      ),
                      const SizedBox(width: AppSpacing.sm),
                      Expanded(
                        child: Text(
                          '${e.label}' +
                          '${e.actor.isEmpty ? '' : ' · ${e.actor}'}' +
                          '${e.recipient.isEmpty ? '' : ' → ${e.recipient}'}' +
                          ' · ${formatLocalDateTimeSeconds(e.at)}' +
                          '${detail.isEmpty ? '' : '\n$detail'}',
                          style: theme.textTheme.labelMedium?.copyWith(
                              color: blocked ? scheme.error : null),
                        ),
                      ),
                    ],
                  ),
                );
              },
            ),
          ),
          for (final String line in summary)
            Padding(
              padding: const EdgeInsets.only(top: AppSpacing.xs),
              child: Text(line, style: theme.textTheme.labelSmall),
            ),
          for (final String note in gapNotes)
            Padding(
              padding: const EdgeInsets.only(top: AppSpacing.xs),
              child: Text(note,
                  style: theme.textTheme.labelSmall
                      ?.copyWith(color: scheme.outline)),
            ),
        ],
      ),
    );
  }

}
