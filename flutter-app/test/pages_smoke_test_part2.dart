part of 'pages_smoke_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerPagesSmokeTestPart2() {
  testWidgets('ConnectorsPage renders the connector list',
      (WidgetTester tester) async {
    await tester.pumpWidget(_wrap(const ConnectorsPage(), _FakeApiClient()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.text('test-vendor'), findsOneWidget);
    expect(find.text('conn-1'), findsOneWidget);
    expect(find.text('REST'), findsOneWidget);
    expect(find.text('新建连接器'), findsNothing);
    // 展开详情行: protocol 与 endpoint。
    await tester.tap(find.text('test-vendor'));
    await tester.pump();
    expect(find.text('https://example.invalid/v1'), findsOneWidget);
  });

  testWidgets('TasksPage renders the task list and opens the detail',
      (WidgetTester tester) async {
    await tester.pumpWidget(_wrap(const TasksPage(), _FakeApiClient()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.text('测试任务'), findsOneWidget);
    expect(find.text('新建任务卡'), findsOneWidget);
    expect(find.text('+ 新建任务'), findsNothing);
    await tester.tap(find.text('测试任务'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('art-1'), findsOneWidget);
    expect(find.textContaining('做这件事'), findsOneWidget);
    expect(find.text('产出物'), findsOneWidget);
  });

  testWidgets('New task dialog shows suspended agent with block reason',
      (WidgetTester tester) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: <Override>[
          apiClientProvider.overrideWithValue(_SuspendedFakeApiClient()),
          vendorStoreProvider.overrideWithValue(_FakeVendorStore()),
        ],
        child: const MaterialApp(home: Scaffold(body: TasksPage())),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    await tester.tap(find.text('新建任务卡'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('验收标准 (可空)'), findsOneWidget);
    expect(find.text('建卡'), findsOneWidget);
  });

  testWidgets('New task dialog seed-only prompts to connect an agent',
      (WidgetTester tester) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: <Override>[
          apiClientProvider.overrideWithValue(_SeedOnlyFakeApiClient()),
          vendorStoreProvider.overrideWithValue(_FakeVendorStore()),
        ],
        child: const MaterialApp(home: Scaffold(body: TasksPage())),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    await tester.tap(find.text('新建任务卡'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('验收标准 (可空)'), findsOneWidget);
    final FilledButton create =
        tester.widget(find.widgetWithText(FilledButton, '建卡'));
    expect(create.onPressed, isNotNull);
  });

  testWidgets('ApprovalsPage renders pending approvals and filters',
      (WidgetTester tester) async {
    await tester.pumpWidget(_wrap(const ApprovalsPage(), _FakeApiClient()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.text('demo.operation'), findsOneWidget);
    expect(find.text('待处理'), findsWidgets);
    expect(find.text('批准'), findsOneWidget);
    expect(find.text('拒绝'), findsOneWidget);
    await tester.tap(find.text('已批准'));
    await tester.pump();
    expect(find.text('暂无审批'), findsOneWidget);
  });

  testWidgets('ApprovalsPage defaults to pending tab on entry',
      (WidgetTester tester) async {
    await tester.pumpWidget(
        _wrap(const ApprovalsPage(), _MixedApprovalsFakeApiClient()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    // 默认待处理: 只见 pending 项, 已批准项不在列表里。
    expect(find.text('demo.operation'), findsOneWidget);
    expect(find.text('already.granted.op'), findsNothing);
    // 切到全部后两项都在, tab 切换仍可用。
    await tester.tap(find.text('全部'));
    await tester.pump();
    expect(find.text('already.granted.op'), findsOneWidget);
  });

  testWidgets('WorkflowsPage shows runs, the stuck step and step details',
      (WidgetTester tester) async {
    await tester.pumpWidget(_wrap(const WorkflowsPage(), _FakeApiClient()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.text('4 步漫剧'), findsOneWidget);
    expect(find.text('已停止(失败)'), findsOneWidget);
    expect(find.text('当前步: 第 2/2 步「分镜」 · 失败'), findsOneWidget);
    expect(find.text('卡点: 第 2 步「分镜」失败（已试 2 次）：验收未通过'), findsOneWidget);
    expect(find.textContaining('预算剩余'), findsNothing);
    expect(find.text('+ 新建运行'), findsOneWidget);
    await tester.tap(find.text('4 步漫剧'));
    await tester.pump();
    expect(find.text('2. 分镜 · 失败 · console · 第 2/2 次'), findsOneWidget);
    expect(find.text('原因: 验收未通过'), findsOneWidget);
    expect(find.text('产物 /tasks/task-1/artifacts/art-1 · sha256 0123456789ab…'),
        findsOneWidget);
  });

  testWidgets('WorkflowsPage template card one-click preselects template',
      (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1400, 3000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(_wrap(const WorkflowsPage(), _FakeApiClient()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.text('模板（一键添加）'), findsOneWidget);
    expect(find.text('用这个模板'), findsOneWidget);
    await tester.tap(find.text('用这个模板'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    // 对话框预选该模板, 目标可改, 角色按模板出现。
    expect(find.text('新建工作流运行'), findsOneWidget);
    expect(find.text('一句话目标'), findsOneWidget);
    expect(find.text('剧本 由谁执行'), findsOneWidget);
  });

  testWidgets('WorkflowsPage marks paid steps on card and start dialog',
      (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1400, 3000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(_wrap(const WorkflowsPage(), _FakeApiClient()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    // 模板卡片: 付费步带标记, 并提示执行前需批准 (#lc3st2)。
    expect(find.text('剧本 -> 分镜 -> 视频（付费） -> 配音（付费）'),
        findsOneWidget);
    expect(find.text('含付费步骤: 视频、配音 · 执行前需批准'), findsOneWidget);
    await tester.tap(find.text('用这个模板'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    // 新建运行弹窗: 明细到第几步, 并提示未批准不会执行。
    expect(find.text('新建工作流运行'), findsOneWidget);
    expect(
        find.text('付费步骤: 第 3 步「视频」、第 4 步「配音」 · 执行前需批准, 未批准不会执行。'),
        findsOneWidget);
  });

  testWidgets('WorkflowsPage shows no paid notice without paid steps',
      (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1400, 3000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester
        .pumpWidget(_wrap(const WorkflowsPage(), _UnpaidFakeApiClient()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.text('研究 -> 产出'), findsOneWidget);
    expect(find.textContaining('付费'), findsNothing);
    await tester.tap(find.text('用这个模板'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.text('新建工作流运行'), findsOneWidget);
    expect(find.textContaining('付费'), findsNothing);
  });

  testWidgets('WorkflowsPage shows a step waiting for review',
      (WidgetTester tester) async {
    await tester
        .pumpWidget(_wrap(const WorkflowsPage(), _ReviewFakeApiClient()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.text('等待复核'), findsOneWidget); // run 状态徽章
    expect(find.text('当前步: 第 1/2 步「研究」 · 等待复核'), findsOneWidget);
    expect(find.text('卡点: 第 1 步「研究」机械验收通过，等待复核（复核 Agent rev）'), findsOneWidget);
    await tester.tap(find.text('2 步试点'));
    await tester.pump();
    expect(find.text('1. 研究 · 等待复核 · console · 第 1/2 次'), findsOneWidget);
    expect(find.text('复核: rev'), findsNWidgets(2));
    expect(find.text('验收: 机械验收通过, 等待复核'), findsOneWidget);
  });

  testWidgets('TasksPage shows P0 in-review and leased fleet tasks',
      (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1400, 3000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(_wrap(const TasksPage(), _FleetFakeApiClient()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    // 五视图默认折叠 (2026-12-22): 点入口展开。
    await tester.tap(find.textContaining('任务板 (agent 视图)'));
    await tester.pump(const Duration(milliseconds: 200));
    // taskflow 第 3 步五视图 (宽屏五列): 旧四分区口径作废。
    expect(find.text('等验收 1'), findsOneWidget);
    expect(find.text('七工具报告'), findsOneWidget);
    expect(find.text('进行中 1'), findsOneWidget);
    expect(find.text('迁移表'), findsOneWidget);
    expect(find.textContaining('尝试: T-043#1'), findsOneWidget);
    expect(find.textContaining('租约剩'), findsOneWidget);
    // fake board 无 pending_handoff 字段: 派生兜底加 stale 点 (B-2)。
    expect(find.text('待接手 1•'), findsOneWidget);
    expect(find.text('交接卡'), findsOneWidget);
    expect(find.textContaining('-> wuse'), findsOneWidget);
    // fake board 无 claimable 字段: 待领徽标显 ? 不显 0 (B7)。
    expect(find.text('等人接 ?'), findsOneWidget);
    expect(find.text('待领卡'), findsOneWidget);
    expect(find.text('卡点: Q-007'), findsOneWidget);
    // Hub 任务列表照常显示。
    expect(find.text('测试任务'), findsOneWidget);
    expect(find.text('验收通过'), findsOneWidget);
    expect(find.text('新建任务卡'), findsOneWidget);
  });

  testWidgets('fleet card dialog defaults reviewer to user and creates',
      (WidgetTester tester) async {
    final _FleetFakeApiClient api = _FleetFakeApiClient();
    await tester.pumpWidget(_wrap(const TasksPage(), api));
    await tester.pumpAndSettle();
    await tester.tap(find.text('新建任务卡'));
    await tester.pumpAndSettle();
    expect(find.text('验收标准 (可空)'), findsOneWidget);
    await tester.enterText(
        find
            .descendant(
                of: find.byType(AlertDialog), matching: find.byType(TextField))
            .first,
        '新卡标题');
    await tester.tap(find.text('建卡'));
    await tester.pumpAndSettle();
    expect(api.createdFleet?['title'], '新卡标题');
    expect(api.createdFleet?['reviewer'], 'user');
  });

  testWidgets('AgentsPage heartbeat table merged into member status',
      (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1400, 2600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(_wrap(const AgentsPage(), _FleetFakeApiClient()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    // 主人 2026-12-29: 心跳表与成员状态栏重复, 整段删除,
    // 状态灯 + 成员行心跳时间即全部信息。
    expect(find.byKey(const Key('heartbeat-status-bar')), findsNothing);
    expect(find.textContaining('心跳表'), findsNothing);
  });

  testWidgets('ApprovalsPage shows a P0 action card as a normal approval',
      (WidgetTester tester) async {
    await tester
        .pumpWidget(_wrap(const ApprovalsPage(), _FleetFakeApiClient()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.text('操作卡 · 不可逆'), findsOneWidget);
    expect(find.textContaining('coder 可以执行一次「merge feat/x into main」'),
        findsOneWidget);
    // 同一个批准/拒绝按钮, 不是另一套审批。
    expect(find.text('批准'), findsOneWidget);
    expect(find.text('拒绝'), findsOneWidget);
  });

  test('FleetBoard parses leases, labels and an old Hub without the route', () {
    // B-P1-R2: degraded 板 ({}) 抛 bad_format 走 stale, 不冒充空板;
    // 老 Hub 404 归空板在 getFleetBoard, 不经 fromJson。
    expect(() => FleetBoard.fromJson(<String, dynamic>{}),
        throwsA(isA<ApiException>()));
    final FleetBoard empty = FleetBoard.fromJson(
        <String, dynamic>{'tasks': <dynamic>[]});
    expect(empty.tasks, isEmpty);
    expect(fleetHeartbeatLabel('lost'), '失联');
    expect(fleetTaskStatusLabel('in_review'), '等验收');
    expect(fleetTaskStatusLabel('pending_handoff'), '待接手');
    expect(fleetTaskStatusLabel('open'), '等人接');
    expect(fleetTaskStatusLabel('claimed'), '已有人接');
    expect(fleetTaskStatusLabel('in_progress'), '进行中');
    expect(fleetTaskStatusLabel('blocked'), '卡住');
    expect(fleetTaskStatusLabel('done'), '完成');
    expect(fleetTaskStatusLabel('suspended'), '先放一放');
    expect(fleetTaskStatusLabel('void'), '已取消');
    final DateTime now = DateTime.utc(2026, 12, 11, 8, 0);
    expect(fleetLeaseText(null, now: now), '无租约');
    expect(fleetLeaseText(now.subtract(const Duration(minutes: 1)), now: now),
        '租约已过期');
    expect(
        fleetLeaseText(now.add(const Duration(minutes: 59, seconds: 30)),
            now: now),
        '租约剩 59 分钟');
    expect(fleetLeaseText(now.add(const Duration(hours: 4)), now: now),
        '租约剩 4 小时 0 分');
  });

  test('WorkflowTemplate roles include the reviewer role', () {
    final WorkflowTemplate template =
        WorkflowTemplate.fromJson(<String, dynamic>{
      'id': 'pilot-research-produce',
      'name': '2 步试点',
      'version': 1,
      'steps': <dynamic>[
        <String, dynamic>{
          'order': 1,
          'name': '研究',
          'role': 'researcher',
          'acceptance': <String, dynamic>{'reviewer': 'reviewer'},
        },
        <String, dynamic>{
          'order': 2,
          'name': '产出',
          'role': 'producer',
          'acceptance': <String, dynamic>{'reviewer': 'reviewer'},
        },
      ],
    });
    expect(template.roles, <String>['researcher', 'producer', 'reviewer']);
    expect(template.hasPaidSteps, isFalse);
    expect(template.paidSteps, isEmpty);
    expect(template.rolesReviewedBy('reviewer'),
        <String>['researcher', 'producer']);
    final WorkflowStepRun step = WorkflowStepRun.fromJson(<String, dynamic>{
      'order': 1,
      'status': 'awaiting_review',
      'reviewer_role': 'reviewer',
      'reviewer_agent_id': 'rev',
      'acceptance': <String, dynamic>{
        'passed': null,
        'mechanical_passed': true,
        'review': <String, dynamic>{'status': 'pending'},
      },
    });
    expect(step.reviewerAgentId, 'rev');
    expect(step.reviewStatus, 'pending');
    expect(step.acceptancePassed, isNull);
    expect(stepStatusLabel('awaiting_review'), '等待复核');
    expect(runStatusLabel('needs_approval'), '等待审批');
    expect(
        runStatusLabel('needs_approval', currentStepStatus: 'awaiting_review'),
        '等待复核');
    expect(runStatusLabel('paused', statusReason: '已暂停'), '已暂停');
    expect(
        runStatusLabel('paused',
            statusReason: '第 1 步「做」已转人工处理'),
        '已转人工');
  });

}
