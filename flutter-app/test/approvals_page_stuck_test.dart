// 2026-12-19 真机: 权限页整页转圈后报网络失败, 列表出来后点
// 批准确认无反应。根因: /agents 经 Funnel 22-41s, 串行阻塞已
// 到手的审批渲染; 批准无进行中状态且成功只靠 SSE 刷新。
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/api_client.dart';
import 'package:octopus/core/auth_store.dart';
import 'package:octopus/core/errors.dart';
import 'package:octopus/core/models.dart';
import 'package:octopus/pages/approvals_page.dart';
import 'package:octopus/pages/tasks_page.dart';

part 'approvals_page_stuck_test_part1.dart';
part 'approvals_page_stuck_test_part2.dart';
part 'approvals_page_stuck_test_part3.dart';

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

void main() {
Future<void> _expandBoard(WidgetTester tester) async {
  final Finder entry = find.textContaining('任务板 (agent 视图)');
  if (entry.evaluate().isNotEmpty) {
    await tester.tap(entry.first);
    await tester.pump(const Duration(milliseconds: 200));
  }
}

  Future<void> pumpInbox(WidgetTester tester, _ScriptedClient client,
      List<Approval> approvals) async {
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single.complete(approvals);
    await tester.pump();
    client.agentCalls.single.complete(<Agent>[]);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
  }

  FleetTask mine(String id, String title) => FleetTask(
      taskId: id,
      title: title,
      status: 'in_review',
      dispatcher: 'wuse',
      reviewer: 'user',
      holder: 'xuse');

  // M5: >20 折叠计数。
  testWidgets('一键验收确认框: 超20折叠', (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1400, 3000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final _ScriptedClient client = _ScriptedClient();
    client.fleetBoard = FleetBoard(tasks: <FleetTask>[
      for (int i = 0; i < 21; i++) mine('cw-$i', '卡$i'),
    ]);
    await pumpInbox(tester, client, <Approval>[]);
    await tester.tap(find.text('一键验收 (21)'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    final Finder dialog = find.byType(AlertDialog);
    expect(
        find.descendant(of: dialog, matching: find.textContaining('…另有 1 张')),
        findsOneWidget);
    expect(
        find.descendant(of: dialog, matching: find.textContaining('卡19')),
        findsOneWidget);
    expect(
        find.descendant(of: dialog, matching: find.textContaining('卡20')),
        findsNothing);
  });

  // M6: 批量验收部分失败报卡号不中断。
  testWidgets('一键验收: 部分失败报卡号, 其余照验',
      (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    // B-TEST-R2: 失败卡置首, 杀失败即 break 变异 (后卡必须照验)。
    client.fleetBoard = FleetBoard(tasks: <FleetTask>[
      mine('cw-bad', '坏的卡'),
      mine('cw-ok', '好的卡'),
    ]);
    client.reviewFailIds.add('cw-bad');
    await pumpInbox(tester, client, <Approval>[]);
    await tester.tap(find.text('一键验收 (2)'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.text('全部验收通过'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(client.reviewedTaskIds, <String>['cw-bad', 'cw-ok']);
    expect(find.textContaining('已验收 1 张, 失败 1 张: cw-bad'),
        findsOneWidget);
  });

  // M7: tasks_page 批量只收主人卡 + 他人卡按钮收窄。
  testWidgets('任务页一键验收: 只收主人卡, 他人卡无按钮',
      (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1400, 3000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final _ScriptedClient client = _ScriptedClient();
    client.fleetBoard = FleetBoard(tasks: <FleetTask>[
      mine('cw-mine', '主人验收的卡'),
      const FleetTask(
          taskId: 'cw-theirs',
          title: '别人验收的卡',
          status: 'in_review',
          dispatcher: 'wuse',
          reviewer: 'antigravity',
          holder: 'xuse'),
    ]);
    await tester.pumpWidget(ProviderScope(
      overrides: <Override>[apiClientProvider.overrideWithValue(client)],
      child: const MaterialApp(home: Scaffold(body: TasksPage())),
    ));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    await _expandBoard(tester);
    expect(find.text('一键验收 (1)'), findsOneWidget);
    expect(find.text('验收通过'), findsOneWidget);
    expect(find.text('等 antigravity 验收'), findsOneWidget);
    await tester.tap(find.text('一键验收 (1)'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.text('全部验收通过'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(client.reviewedTaskIds, <String>['cw-mine']);
  });

  // M8: 批量超时不回退逐条。
  testWidgets('一键批准: 超时不回退, 结果未知', (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.bulkError = ApiException.timeout();
    await pumpInbox(tester, client,
        <Approval>[_ap('ap-1', 'pending'), _ap('ap-2', 'pending')]);
    await tester.tap(find.text('一键批准 (2)'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(client.bulkCalls, 1);
    expect(client.approveCalls, 0);
    expect(find.textContaining('结果未知'), findsOneWidget);
    if (client.approvalCalls.length > 1 &&
        !client.approvalCalls[1].isCompleted) {
      client.approvalCalls[1]
          .complete(<Approval>[_ap('ap-1', 'pending'), _ap('ap-2', 'pending')]);
    }
    for (final Completer<List<Agent>> c in client.agentCalls) {
      if (!c.isCompleted) c.complete(<Agent>[]);
    }
    await tester.pump();
  });

  // P1: fleet 拉取失败标陈旧, 不宣称全部处理完。
  testWidgets('fleet 拉取失败: 不宣称全部处理完', (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.fleetFails = true;
    await pumpInbox(tester, client, <Approval>[]);
    expect(find.text('全部处理完了'), findsNothing);
    expect(find.textContaining('等验收的任务没拉到'), findsWidgets);
  });

  // P2: degraded 批量响应不报伪造数字不乐观标记。
  testWidgets('一键批准: degraded 响应结果未知', (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.bulkResult = <String, dynamic>{'approved': 'two'};
    await pumpInbox(tester, client,
        <Approval>[_ap('ap-1', 'pending'), _ap('ap-2', 'pending')]);
    await tester.tap(find.text('一键批准 (2)'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.textContaining('结果未知'), findsOneWidget);
    expect(find.textContaining('已批准 2'), findsNothing);
    // 未乐观标记: 两行仍待处理。
    expect(find.text('批准'), findsNWidgets(2));
    if (client.approvalCalls.length > 1 &&
        !client.approvalCalls[1].isCompleted) {
      client.approvalCalls[1]
          .complete(<Approval>[_ap('ap-1', 'pending'), _ap('ap-2', 'pending')]);
    }
    for (final Completer<List<Agent>> c in client.agentCalls) {
      if (!c.isCompleted) c.complete(<Agent>[]);
    }
    await tester.pump();
  });

  // P2: ok 小于快照数不乐观标记 (不知批了哪几行)。
  testWidgets('一键批准: ok 小于快照不乐观标记', (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.bulkApproved = 1;
    client.bulkRemaining = 1;
    await pumpInbox(tester, client,
        <Approval>[_ap('ap-1', 'pending'), _ap('ap-2', 'pending')]);
    await tester.tap(find.text('一键批准 (2)'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.textContaining('已批准 1 项'), findsOneWidget);
    expect(find.text('批准'), findsNWidgets(2));
    if (client.approvalCalls.length > 1 &&
        !client.approvalCalls[1].isCompleted) {
      client.approvalCalls[1]
          .complete(<Approval>[_ap('ap-1', 'granted'), _ap('ap-2', 'pending')]);
    }
    for (final Completer<List<Agent>> c in client.agentCalls) {
      if (!c.isCompleted) c.complete(<Agent>[]);
    }
    await tester.pump();
  });

  // P4: 单卡验收在途时批量跳过该卡, 行按钮禁用。
  testWidgets('一键验收: 在途单卡不进批量', (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.fleetBoard = FleetBoard(tasks: <FleetTask>[
      mine('cw-a', '甲卡'),
      mine('cw-b', '乙卡'),
    ]);
    client.reviewGate = Completer<void>();
    await pumpInbox(tester, client, <Approval>[]);
    // 单卡验收甲 (挂起在途)。
    await tester.tap(find.text('验收通过').first);
    await tester.pump();
    expect(client.reviewedTaskIds, <String>['cw-a']);
    // B-TEST-R2: 在途卡行按钮 disabled, 另一卡仍可点。
    final Finder rowButtons =
        find.widgetWithText(FilledButton, '验收通过');
    expect(
        tester.widget<FilledButton>(rowButtons.first).onPressed, isNull);
    expect(tester.widget<FilledButton>(rowButtons.last).onPressed,
        isNotNull);
    // 批量只剩乙。
    expect(find.text('一键验收 (1)'), findsOneWidget);
    await tester.tap(find.text('一键验收 (1)'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.text('全部验收通过'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(client.reviewedTaskIds, <String>['cw-a', 'cw-b']);
    client.reviewGate!.complete();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
  });

  // B-P1-R2 肢1: fleet 首拉 pending 时空态不宣称暂无审批。
  testWidgets('fleet 首拉 pending: 空态不宣称暂无审批, settled 后才宣称',
      (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.queueFleet = true;
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single.complete(<Approval>[]);
    await tester.pump();
    client.agentCalls.single.complete(<Agent>[]);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('暂无审批'), findsNothing);
    expect(find.text('全部处理完了'), findsNothing);
    expect(find.text('等验收的任务加载中…'), findsOneWidget);
    expect(find.textContaining('还不能确认全部处理完'), findsOneWidget);
    client.fleetCalls.single.complete(FleetBoard.empty);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('暂无审批'), findsOneWidget);
    expect(find.text('全部处理完了'), findsOneWidget);
  });

  Future<void> pumpDegradedBoard(
      WidgetTester tester, Map<String, dynamic> raw) async {
    final _ScriptedClient client = _ScriptedClient();
    client.fleetRawJson = raw;
    await pumpInbox(tester, client, <Approval>[]);
    expect(find.text('全部处理完了'), findsNothing);
    expect(find.textContaining('等验收的任务没拉到'), findsWidgets);
  }

  // B-P1-R2 肢2: degraded 板走 stale, 不宣称全部处理完。
  testWidgets('degraded 板 {} 走 stale 不宣称全部处理完',
      (WidgetTester tester) async {
    await pumpDegradedBoard(tester, <String, dynamic>{});
  });

  Widget wrapTasks(_ScriptedClient client) {
    return ProviderScope(
      overrides: <Override>[apiClientProvider.overrideWithValue(client)],
      child: const MaterialApp(home: Scaffold(body: TasksPage())),
    );
  }

  // B-P1-R2 肢3: tasks 页乱序旧板不复活已验收卡。
  testWidgets('任务页 fleet 乱序: 旧板不复活已验收卡',
      (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1400, 3000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final _ScriptedClient client = _ScriptedClient();
    client.queueFleet = true;
    await tester.pumpWidget(wrapTasks(client));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    expect(client.fleetCalls.length, 1);
    await _expandBoard(tester);
    client.fleetCalls[0].complete(FleetBoard(tasks: <FleetTask>[
      mine('cw-a', '甲卡'),
    ]));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('甲卡'), findsOneWidget);

    // 单卡验收 -> reload -> fleetCalls[1] 挂起 (旧板)。
    await tester.tap(find.text('验收通过'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    expect(client.fleetCalls.length, 2);

    // 一键验收 -> reload -> fleetCalls[2] (新) 先回空板。
    await tester.tap(find.text('一键验收 (1)'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.text('全部验收通过'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(client.fleetCalls.length, 3);
    client.fleetCalls[2].complete(FleetBoard.empty);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('甲卡'), findsNothing);
    // 旧板后到, 不得复活。
    client.fleetCalls[1].complete(FleetBoard(tasks: <FleetTask>[
      mine('cw-a', '甲卡'),
    ]));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('甲卡'), findsNothing);
    expect(find.textContaining('一键验收 ('), findsNothing);
  });

  // B-P1-R2 肢3: tasks 页 fleet 拉取失败显示 stale 提示。
  testWidgets('任务页 fleet 拉取失败: 显示没拉到提示',
      (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.fleetFails = true;
    await tester.pumpWidget(wrapTasks(client));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.textContaining('等验收的任务没拉到'), findsOneWidget);
  });

  Future<void> pumpBulkDegraded(
      WidgetTester tester, Map<String, dynamic> result) async {
    final _ScriptedClient client = _ScriptedClient();
    client.bulkResult = result;
    await pumpInbox(tester, client,
        <Approval>[_ap('ap-1', 'pending'), _ap('ap-2', 'pending')]);
    await tester.tap(find.text('一键批准 (2)'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.textContaining('结果未知'), findsOneWidget);
    expect(find.textContaining(RegExp(r'已批准 \d')), findsNothing);
    expect(find.text('批准'), findsNWidgets(2));
    if (client.approvalCalls.length > 1 &&
        !client.approvalCalls[1].isCompleted) {
      client.approvalCalls[1]
          .complete(<Approval>[_ap('ap-1', 'pending'), _ap('ap-2', 'pending')]);
    }
    for (final Completer<List<Agent>> c in client.agentCalls) {
      if (!c.isCompleted) c.complete(<Agent>[]);
    }
    await tester.pump();
  }

  // B-P2-R2: 小数计数不截断伪造, 结果未知不标记。
  testWidgets('一键批准: approved 小数 degraded 结果未知',
      (WidgetTester tester) async {
    await pumpBulkDegraded(tester, <String, dynamic>{
      'approved': 1.9,
      'remaining_pending': 0,
    });
  });

  _registerApprovalsPageStuckTestPart1(_expandBoard, pumpInbox, mine, pumpDegradedBoard, wrapTasks, pumpBulkDegraded);
  _registerApprovalsPageStuckTestPart2(_expandBoard, pumpInbox, mine, pumpDegradedBoard, wrapTasks, pumpBulkDegraded);
  _registerApprovalsPageStuckTestPart3(_expandBoard, pumpInbox, mine, pumpDegradedBoard, wrapTasks, pumpBulkDegraded);
}
