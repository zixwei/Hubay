part of 'approvals_page_stuck_test.dart';

// move-only 拆分: 共享假 client / 夹具 / _expandBoard (原文件 15-245, 249-255 行逐字搬移;
// _expandBoard 由 main 内提到顶层, 函数体不变)。

Approval _pending() => Approval(
      approvalId: 'ap-1',
      operation: 'rest.send_task',
      target: 'muse',
      status: 'pending',
      requestedBy: 'muse',
      createdAt: DateTime.utc(2026, 12, 19, 12, 34),
    );

class _SlowAgentsClient extends ApiClient {
  _SlowAgentsClient() : super(authStore: AuthStore());

  final Completer<List<Agent>> agentsGate = Completer<List<Agent>>();
  final Completer<Approval> approveGate = Completer<Approval>();
  int approveCalls = 0;
  bool decided = false;

  @override
  Future<List<Approval>> listApprovals({String? status, int limit = 200, int offset = 0}) async => <Approval>[
        decided
            ? Approval(
                approvalId: 'ap-1',
                operation: 'rest.send_task',
                target: 'muse',
                status: 'granted',
                requestedBy: 'muse',
                createdAt: DateTime.utc(2026, 12, 19, 12, 34),
              )
            : _pending(),
      ];

  @override
  Future<List<Agent>> listAgents() => agentsGate.future;

  @override
  Future<Approval> approveApproval(String approvalId, String reason) {
    approveCalls++;
    return approveGate.future;
  }

  @override
  Future<List<ApprovalGrant>> listApprovalGrants() async =>
      <ApprovalGrant>[];
}

class _TimeoutClient extends ApiClient {
  @override
  Future<List<ApprovalGrant>> listApprovalGrants() async =>
      <ApprovalGrant>[];
  _TimeoutClient() : super(authStore: AuthStore());

  @override
  Future<List<Approval>> listApprovals({String? status, int limit = 200, int offset = 0}) async =>
      throw ApiException.timeout();

  @override
  Future<List<Agent>> listAgents() async => <Agent>[];
}

Approval _apOp(String id, String status, String operation) => Approval(
      approvalId: id,
      operation: operation,
      target: 'muse',
      status: status,
      requestedBy: 'muse',
      createdAt: DateTime.utc(2026, 12, 19, 12, 34),
    );

Approval _ap(String id, String status) => Approval(
      approvalId: id,
      operation: 'rest.send_task',
      target: 'muse',
      status: status,
      requestedBy: 'muse',
      createdAt: DateTime.utc(2026, 12, 19, 12, 34),
    );

/// 每次调用一个 Completer, 测试乱序完成编排竞态。
class _ScriptedClient extends ApiClient {
  _ScriptedClient() : super(authStore: AuthStore());

  final List<Completer<List<Approval>>> approvalCalls =
      <Completer<List<Approval>>>[];
  final List<Completer<List<Agent>>> agentCalls =
      <Completer<List<Agent>>>[];
  Future<Approval> Function(String id)? onApprove;
  Future<Approval> Function(String id)? onDeny;
  Future<Approval> Function(String id)? onAlwaysAllow;
  List<ApprovalGrant> grants = <ApprovalGrant>[];
  int approveCalls = 0;
  int denyCalls = 0;
  int alwaysAllowCalls = 0;
  int revokeCalls = 0;
  int bulkCalls = 0;
  int bulkApproved = 0;
  int bulkRemaining = 0;
  ApiException? bulkError;
  FleetBoard fleetBoard = FleetBoard.empty;
  final List<String> reviewedTaskIds = <String>[];
  Map<String, dynamic>? bulkResult;
  bool fleetFails = false;
  bool queueFleet = false;
  final List<Completer<FleetBoard>> fleetCalls = <Completer<FleetBoard>>[];
  Map<String, dynamic>? fleetRawJson;
  final Set<String> reviewFailIds = <String>{};
  Completer<void>? reviewGate;

  @override
  Future<List<Approval>> listApprovals({String? status, int limit = 200, int offset = 0}) {
    listApprovalsCalls++;
    if (repeatFullPage && status == 'pending') {
      return Future<List<Approval>>.value(List<Approval>.generate(
          200, (int i) => _ap('ap-$i', 'pending')));
    }
    // Page fetches pending then recent; scripted tests drive one load
    // generation, so both calls share the generation completer.
    if (offset > 0) return Future<List<Approval>>.value(<Approval>[]);
    if (status == null && approvalCalls.isNotEmpty) {
      return approvalCalls.last.future;
    }
    final Completer<List<Approval>> c = Completer<List<Approval>>();
    approvalCalls.add(c);
    return c.future;
  }

  int pendingCountValue = 0;
  Completer<int>? pendingCountGate;
  final List<Completer<int>> pendingCountGates = <Completer<int>>[];
  bool queuePendingCounts = false;
  bool repeatFullPage = false;
  int listApprovalsCalls = 0;

  @override
  Future<int> pendingApprovalCount() {
    if (queuePendingCounts) {
      final Completer<int> gate = Completer<int>();
      pendingCountGates.add(gate);
      return gate.future;
    }
    final Completer<int>? gate = pendingCountGate;
    if (gate != null) return gate.future;
    return Future<int>.value(pendingCountValue);
  }

  @override
  Future<List<Agent>> listAgents() {
    final Completer<List<Agent>> c = Completer<List<Agent>>();
    agentCalls.add(c);
    return c.future;
  }

  @override
  Future<Approval> approveApproval(String approvalId, String reason) {
    approveCalls++;
    return onApprove!(approvalId);
  }

  @override
  Future<Approval> denyApproval(String approvalId, String reason) {
    denyCalls++;
    return onDeny!(approvalId);
  }

  @override
  Future<Approval> alwaysAllowApproval(String approvalId) {
    alwaysAllowCalls++;
    return onAlwaysAllow!(approvalId);
  }

  @override
  Future<Map<String, dynamic>> approveAllRoutineApprovals() async {
    bulkCalls++;
    if (bulkError != null) throw bulkError!;
    if (bulkResult != null) return bulkResult!;
    return <String, dynamic>{
      'approved': bulkApproved,
      'remaining_pending': bulkRemaining,
    };
  }

  @override
  Future<FleetBoard> getFleetBoard() {
    if (queueFleet) {
      final Completer<FleetBoard> c = Completer<FleetBoard>();
      fleetCalls.add(c);
      return c.future;
    }
    return _fleetBoardNow();
  }

  Future<FleetBoard> _fleetBoardNow() async {
    if (fleetFails) throw ApiException.network();
    if (fleetRawJson != null) return FleetBoard.fromJson(fleetRawJson!);
    return fleetBoard;
  }

  @override
  Future<List<TaskItem>> listTasks({String? groupId, String? query}) async =>
      <TaskItem>[];

  @override
  Future<Map<String, dynamic>> reviewFleetTask(
      String taskId, bool accept) async {
    reviewedTaskIds.add(taskId);
    if (reviewGate != null) await reviewGate!.future;
    if (reviewFailIds.contains(taskId)) throw ApiException.network();
    fleetBoard = FleetBoard(
      tasks: fleetBoard.tasks
          .where((FleetTask t) => t.taskId != taskId)
          .toList(),
    );
    return <String, dynamic>{'task_id': taskId, 'status': 'done'};
  }

  @override
  Future<List<ApprovalGrant>> listApprovalGrants() async => grants;

  @override
  Future<void> revokeApprovalGrant(String grantId) async {
    revokeCalls++;
    grants = grants.where((g) => g.grantId != grantId).toList();
  }
}

Widget _wrap(ApiClient client) {
  return ProviderScope(
    overrides: <Override>[apiClientProvider.overrideWithValue(client)],
    child: const MaterialApp(home: Scaffold(body: ApprovalsPage())),
  );
}

Future<void> _expandBoard(WidgetTester tester) async {
  final Finder entry = find.textContaining('任务板 (agent 视图)');
  if (entry.evaluate().isNotEmpty) {
    await tester.tap(entry.first);
    await tester.pump(const Duration(milliseconds: 200));
  }
}
