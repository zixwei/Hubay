part of 'pages_smoke_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerPagesSmokeTestPart3() {
  test('WorkflowStepDef parses budget_guard.paid (#lc3st2)', () {
    final WorkflowTemplate comic =
        WorkflowTemplate.fromJson(<String, dynamic>{
      'id': 'comic-4step',
      'name': '4 步漫剧：剧本 -> 分镜 -> 视频 -> 配音',
      'version': 1,
      'steps': <dynamic>[
        <String, dynamic>{
          'order': 1,
          'name': '剧本',
          'role': 'writer',
          'budget_guard': <String, dynamic>{'paid': false},
        },
        <String, dynamic>{
          'order': 3,
          'name': '视频',
          'role': 'video',
          'budget_guard': <String, dynamic>{'paid': true},
        },
        <String, dynamic>{
          'order': 4,
          'name': '配音',
          'role': 'voice',
          'budget_guard': <String, dynamic>{'paid': true},
        },
        // budget_guard 缺失按未付费, 不崩。
        <String, dynamic>{'order': 5, 'name': '收尾', 'role': 'producer'},
      ],
    });
    expect(comic.steps.map((WorkflowStepDef s) => s.paid).toList(),
        <bool>[false, true, true, false]);
    expect(comic.hasPaidSteps, isTrue);
    expect(comic.paidSteps.map((WorkflowStepDef s) => s.name).toList(),
        <String>['视频', '配音']);
  });

  testWidgets('WorkflowsPage start-run seed-only cannot bind seeds',
      (WidgetTester tester) async {
    await tester
        .pumpWidget(_wrap(const WorkflowsPage(), _SeedOnlyFakeApiClient()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    await tester.tap(find.text('+ 新建运行'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('没有 Active 的 Agent, 无法绑定角色。'), findsOneWidget);
    expect(find.text('console'), findsNothing);
    expect(find.text('orchestrator'), findsNothing);
    expect(find.text('worker'), findsNothing);
    final FilledButton start =
        tester.widget(find.widgetWithText(FilledButton, '开始'));
    expect(start.onPressed, isNull);
  });

  testWidgets('TaskDetail relay seed-only has no target agent',
      (WidgetTester tester) async {
    await tester.pumpWidget(_wrap(
        const TaskDetailPage(taskId: 'task-1'),
        _SeedOnlyCompletedFakeApiClient()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.text('转交'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('暂无可用 Agent, 无法转交'), findsOneWidget);
    expect(find.text('转交任务'), findsNothing);
    expect(find.text('console'), findsNothing);
    expect(find.text('orchestrator'), findsNothing);
    expect(find.text('worker'), findsNothing);
  });

  testWidgets('SSE 接线 agents: 事件先失效缓存再刷新重拉 (B-TEST-R4)',
      (WidgetTester tester) async {
    _tallView(tester);
    final _SseCountingApiClient client = _SseCountingApiClient();
    final _FakeEventStream stream = _FakeEventStream();
    addTearDown(stream.dispose);
    await tester.pumpWidget(
        _wrap(AgentsPage(eventStream: stream), client));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    final int agentsBefore = client.listAgentsCount;
    expect(agentsBefore, greaterThanOrEqualTo(1));
    expect(client.invalidateCount, 0);
    stream.controller
        .add(const HubEvent(type: 'agent.updated', data: <String, dynamic>{}));
    await tester.pump();
    // Invalidation happens on the event, before the debounce fires.
    expect(client.invalidateCount, greaterThanOrEqualTo(1));
    await tester.pump(const Duration(milliseconds: 350));
    await tester.pump(const Duration(milliseconds: 200));
    expect(client.listAgentsCount, greaterThan(agentsBefore));
  });

  testWidgets('SSE 接线 approvals: 事件先失效缓存再刷新重拉 (B-TEST-R4)',
      (WidgetTester tester) async {
    final _SseCountingApiClient client = _SseCountingApiClient();
    final _FakeEventStream stream = _FakeEventStream();
    addTearDown(stream.dispose);
    await tester.pumpWidget(
        _wrap(ApprovalsPage(eventStream: stream), client));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    final int approvalsBefore = client.listApprovalsCount;
    expect(approvalsBefore, greaterThanOrEqualTo(1));
    expect(client.invalidateCount, 0);
    stream.controller.add(const HubEvent(
        type: 'approval.requested', data: <String, dynamic>{}));
    await tester.pump();
    expect(client.invalidateCount, greaterThanOrEqualTo(1));
    await tester.pump(const Duration(milliseconds: 350));
    await tester.pump(const Duration(milliseconds: 200));
    expect(client.listApprovalsCount, greaterThan(approvalsBefore));
  });
}
