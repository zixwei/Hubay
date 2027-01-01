part of 'tasks_page.dart';

mixin _TasksPageCreateMixin on _TasksPageStateCore {
  Future<List<Map<String, dynamic>>> _loadAgents() async {
    final apiClient = ref.read(apiClientProvider);
    final rawList = await apiClient.getList('/agents');
    return rawList.map((e) {
      final Map<String, dynamic> m = Map<String, dynamic>.from(e as Map);
      return m;
    }).where((m) {
      // Hub 预置种子不是用户连接的成员, 不进指派下拉 (同 Agents 页)。
      if (kSeedAgentIds.contains(m['agent_id']?.toString())) return false;
      final String s = (m['status'] as String?)?.toLowerCase() ?? '';
      // suspended 也放行进弹窗, 显示拦截原因 (校验会拦下派发)。
      return s == 'active' || s == 'suspended';
    }).toList();
  }

  // ignore: unused_element
  Future<void> _openNewTaskDialog() async {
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
    // 指派给默认当前主聊成员 (§4.11)。
    final String mainSlot = await ref.read(vendorStoreProvider).readMainSlot();
    if (!mounted) return;
    final result = await showDialog<_NewTaskFormResult>(
      context: context,
      builder: (_) => _NewTaskDialog(agents: agents, defaultAgentId: mainSlot),
    );
    if (result == null) return;
    await _submitNewTask(result);
  }

  /// #k0v13z (白皮书 v1.1 §7.3): 一次调用异步派发。POST /tasks 带 body 与
  /// client_idempotency_key, 任务与正文在 Hub 同一事务落库; 成功即关弹窗、
  /// 打开详情页, 不等待终态、不手动刷新列表 (新行由 task.created 推来)。
  /// 超时/断网: 结果未知, 用同一个键单次重试确认 (pending-confirmation),
  /// 仍未知则提示待确认, 绝不判失败、不取消任务。
  Future<void> _submitNewTask(_NewTaskFormResult form) async {
    showDialog<void>(
      context: context,
      barrierDismissible: false,
      builder: (_) => const Center(child: CircularProgressIndicator()),
    );
    final apiClient = ref.read(apiClientProvider);
    final String dispatchKey = _TasksPageStateCore._newDispatchKey();
    final Map<String, dynamic> request = <String, dynamic>{
      'agent_id': form.agentId,
      'title': form.title,
      'task_class': form.taskClass,
      'client_idempotency_key': dispatchKey,
      if (form.body.isNotEmpty) 'body': form.body,
    };
    TaskItem? created;
    String? errorText;
    for (int attempt = 0; attempt < 2 && created == null; attempt++) {
      try {
        created = await apiClient.createTask(request);
      } on ApiException catch (e) {
        if (e.statusCode != null) {
          // Hub 明确拒绝 (403 门禁/预算、400 等): 未建任何东西, 直接报错。
          errorText = e.message;
          break;
        }
        // 超时/断网: 结果未知, 下一轮用同一键重试一次确认, 不会重复派发。
        errorText = tr('派发结果未知 (同一派发键可安全重试), 请稍后在任务列表确认');
      } catch (_swE, _swSt) { logSwallowed('tasks_page.dart', _swE, _swSt);
        errorText = tr('派发结果未知 (同一派发键可安全重试), 请稍后在任务列表确认');
      }
    }
    if (!mounted) return;
    Navigator.of(context, rootNavigator: true).pop();
    if (created == null) {
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(errorText ?? tr('派发任务失败, 请重试'))));
      return;
    }
    final String newTaskId = created.taskId;
    // 详情页订阅 tasks=<id>, 过程消息与完成/失败由推送送达。
    await Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => TaskDetailPage(taskId: newTaskId),
      ),
    );
  }
}
