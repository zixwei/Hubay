part of 'tasks_page.dart';

mixin _TasksPageFleetMixin on _TasksPageStateCore {
  Future<void> _reviewFleetTask(FleetTask task, bool accept) async {
    if (_bulkReviewing || _reviewingTaskIds.contains(task.taskId)) return;
    setState(() => _reviewingTaskIds.add(task.taskId));
    try {
      await ref.read(apiClientProvider).reviewFleetTask(task.taskId, accept);
      await _loadTasks(showSpinner: false);
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(trf('验收操作失败: {0}', <Object?>[e]))));
      }
    } finally {
      if (mounted) {
        setState(() => _reviewingTaskIds.remove(task.taskId));
      }
    }
  }

  /// 一键验收: 只收主人本人能验收的待审卡 (ownerCanReview),
  /// 确认清单后逐卡走原 review 端点; 他人验收的卡不碰。
  Future<void> _acceptAllOwnerReview() async {
    if (_bulkReviewing) return;
    final List<FleetTask> tasks = _fleet.inReviewTasks
        .where((FleetTask t) =>
            t.ownerCanReview && !_reviewingTaskIds.contains(t.taskId))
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
      builder: (dialogContext) => AlertDialog(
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
        await ref.read(apiClientProvider).reviewFleetTask(task.taskId, true);
        done++;
      } catch (_swE, _swSt) { logSwallowed('tasks_page.dart', _swE, _swSt);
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
    await _loadTasks(showSpinner: false);
  }

  /// 待主人决定决议 (B4): 提交中互斥只发一次; 成功立即刷新
  /// board (不等 SSE); already resolved 刷新不弹窗; 404 老 Hub
  /// 禁用选项只读; 网络失败保留未决可重试, 不本地假标已决议。
  Future<void> _resolveQuestion(FleetQuestion question, String option) async {
    if (_resolvingQuestionIds.contains(question.questionId)) return;
    setState(() => _resolvingQuestionIds.add(question.questionId));
    try {
      await ref
          .read(apiClientProvider)
          .resolveFleetQuestion(question.questionId, option);
      await _loadFleet();
    } on ApiException catch (e) {
      // B4 v3: 状态码加刷新判别, 不解析英文 detail。
      if (e.statusCode == 409 || e.statusCode == 404) {
        final bool fresh = await _loadFleet();
        if (!mounted) return;
        final FleetResolveVerdict verdict = fleetResolveVerdict(
          statusCode: e.statusCode,
          refreshed: _fleet,
          questionId: question.questionId,
          refreshFresh: fresh,
          questionsRetained: _fleetRetainedFields.contains('questions'),
        );
        switch (verdict) {
          case FleetResolveVerdict.unsupported:
            setState(() => _resolveUnsupported = true);
          case FleetResolveVerdict.rejectedRetry:
            ScaffoldMessenger.of(context).showSnackBar(
              SnackBar(content: Text(tr('提交被拒, 请刷新后重试'))),
            );
          case FleetResolveVerdict.gone:
            ScaffoldMessenger.of(context).showSnackBar(
              SnackBar(content: Text(tr('该决议已不存在'))),
            );
          case FleetResolveVerdict.failedRetry:
            // B-1: 刷新不新鲜不断言决议状态, 保留入口可重试。
            ScaffoldMessenger.of(context).showSnackBar(
              SnackBar(content: Text(tr('决议提交失败, 请刷新后重试'))),
            );
          case FleetResolveVerdict.resolvedShown:
          case FleetResolveVerdict.identityError:
            break;
        }
      } else if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(e.statusCode == 401 || e.statusCode == 403
                ? tr('决议提交失败: 身份异常')
                : trf('决议提交失败: {0}', <Object?>[e.message])),
          ),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(trf('决议提交失败: {0}', <Object?>[e]))),
        );
      }
    } finally {
      if (mounted) {
        setState(() => _resolvingQuestionIds.remove(question.questionId));
      }
    }
  }

  void _openNamedAcks() {
    showFleetNamedAcksSheet(
      context,
      loader: () => ref.read(apiClientProvider).listNamedAcks(),
      expectedCount: _fleet.namedAcksOpen,
      now: _clock.now(),
      onVoid: _voidNamedAck,
      onUrge: _urgeNamedAck,
    );
  }

  // --- 舰队板动作接线 (audit S1b 整合): FleetBoardPane 回调映射
  // api_client fleet 方法, 动作后刷新任务板 (invalidate 缓存防
  // 5 秒 GET 缓存冒充新板); 失败原样上抛, 由 pane 弹错误, 不假报。

  Future<void> _refreshFleetAfterAction() async {
    if (_suppressFleetRefresh) return;
    ref.read(apiClientProvider).invalidateGetCache();
    await _loadFleet();
  }

  /// 舰队成员名 (holder/assignee/named_for) -> Hub agent_id:
  /// 先按 agent_id 精确/忽略大小写匹配, 再按成员名匹配; 匹配不到
  /// 返回 null, 调用方明示无法催办, 不拿角色名冒充 agent_id 派单。
  Future<String?> _resolveAgentId(String member) async {
    final String want = member.trim().toLowerCase();
    if (want.isEmpty) return null;
    final List<Map<String, dynamic>> agents = await _loadAgents();
    for (final Map<String, dynamic> a in agents) {
      if (a['agent_id']?.toString().toLowerCase() == want) {
        return a['agent_id'].toString();
      }
    }
    for (final Map<String, dynamic> a in agents) {
      if (a['name']?.toString().trim().toLowerCase() == want) {
        return a['agent_id']?.toString();
      }
    }
    return null;
  }

  Future<void> _urgeMember(String member, String text) async {
    final String? agentId = await _resolveAgentId(member);
    if (agentId == null) {
      throw StateError(trf('成员 {0} 没匹配到 Hub 成员, 无法催办',
          <Object?>[member]));
    }
    await ref.read(apiClientProvider).nudgeAgent(
          agentId,
          text: text,
          idempotencyKey: 'nudge-${_TasksPageStateCore._newDispatchKey()}',
        );
  }

  Future<void> _runFleetTaskAction(FleetTaskActionRequest req) async {
    final ApiClient api = ref.read(apiClientProvider);
    final FleetTask task = req.task;
    switch (req.action) {
      case FleetTaskAction.claim:
      case FleetTaskAction.acceptHandoff:
        // 后端只认 agent 本人 key; 主人身份会被拒, 错误原样上抛。
        await api.claimFleetTask(task.taskId);
      case FleetTaskAction.rejectHandoff:
      case FleetTaskAction.restore:
        await api.transitionFleetTask(task.taskId, 'open',
            reason: req.reason);
      case FleetTaskAction.terminate:
      case FleetTaskAction.cancel:
        await api.transitionFleetTask(task.taskId, 'void',
            reason: req.reason);
      case FleetTaskAction.suspend:
        await api.transitionFleetTask(task.taskId, 'suspended',
            reason: req.reason);
      case FleetTaskAction.reassign:
        final String to = (req.targetMember ?? '').trim();
        if (to.isEmpty) {
          throw StateError(tr('改派目标不能为空'));
        }
        await api.handoffFleetTask(task.taskId, to,
            note: req.reason,
            snapshot: <String, dynamic>{
              'goal': task.goal.isEmpty ? task.title : task.goal,
              'acceptance':
                  task.snapshot['acceptance']?.toString() ?? '',
              'next_steps':
                  task.snapshot['next_steps']?.toString() ?? '',
            });
      case FleetTaskAction.complete:
        await api.completeFleetTask(task.taskId, reason: req.reason);
      case FleetTaskAction.edit:
        if (req.change.trim().isEmpty || req.impact.trim().isEmpty) {
          throw StateError(tr('编辑须填写改了什么与影响范围'));
        }
        await api.amendFleetTask(task.taskId,
            change: req.change.trim(),
            impact: req.impact.trim(),
            instructionText: req.instructionText.trim().isEmpty
                ? null
                : req.instructionText.trim());
      case FleetTaskAction.urge:
        final String member =
            task.holder ?? task.assignee ?? task.reviewer ?? '';
        if (member.isEmpty) {
          throw StateError(tr('这张卡没有持有/待接手成员, 无人可催'));
        }
        await _urgeMember(
            member,
            trf('催办: 任务卡 {0}「{1}」请回报当前进度与卡点',
                <Object?>[task.taskId, task.title]));
    }
    await _refreshFleetAfterAction();
  }

  Future<void> _runBulkFleetTaskAction(
    FleetTaskAction action,
    List<FleetTask> tasks, {
    String? targetMember,
    String? reason,
  }) async {
    final List<String> failed = <String>[];
    for (final FleetTask task in tasks) {
      try {
        // 逐张走单卡映射但不逐张刷新; 整批后统一刷新一次。
        await _runFleetTaskActionNoRefresh(FleetTaskActionRequest(
          action: action,
          task: task,
          targetMember: targetMember,
          reason: reason ?? '',
        ));
      } catch (e) {
        failed.add('${task.taskId}: $e');
      }
    }
    await _refreshFleetAfterAction();
    if (failed.isNotEmpty) {
      throw StateError(trf('成功 {0} 张, 失败: {1}', <Object?>[
        tasks.length - failed.length,
        failed.join('; '),
      ]));
    }
  }

  Future<void> _runFleetTaskActionNoRefresh(
      FleetTaskActionRequest req) async {
    // 单卡入口动作后刷新; 批量复用同一映射时用标志位抑制逐张刷新。
    _suppressFleetRefresh = true;
    try {
      await _runFleetTaskAction(req);
    } finally {
      _suppressFleetRefresh = false;
    }
  }
  Future<void> _createFleetCard(FleetTaskDraft draft) async {
    await ref.read(apiClientProvider).createFleetTask(
          taskId: draft.taskId,
          title: draft.title,
          assignee: draft.assignee,
          reviewer: draft.reviewer,
          acceptance: draft.acceptance,
        );
    await _refreshFleetAfterAction();
  }

  Future<void> _voidNamedAck(FleetNamedAck ack, String reason) async {
    await ref.read(apiClientProvider).voidNamedAck(
          ack.messageRef,
          namedFor: ack.namedFor.isEmpty ? null : ack.namedFor,
          channel: ack.channel.isEmpty ? 'hub' : ack.channel,
          reason: reason,
        );
    await _refreshFleetAfterAction();
  }

  Future<void> _urgeNamedAck(FleetNamedAck ack) async {
    await _urgeMember(
        ack.namedFor,
        trf('催办: 你有一条未回点名 ({0}), 请尽快回复确认',
            <Object?>[ack.messageRef]));
    await _refreshFleetAfterAction();
  }
}
