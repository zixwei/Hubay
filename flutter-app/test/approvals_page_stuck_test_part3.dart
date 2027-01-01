part of 'approvals_page_stuck_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerApprovalsPageStuckTestPart3(dynamic _expandBoard, dynamic pumpInbox, dynamic mine, dynamic pumpDegradedBoard, dynamic wrapTasks, dynamic pumpBulkDegraded) {
  testWidgets('degraded 板 tasks 非 list 走 stale',
      (WidgetTester tester) async {
    await pumpDegradedBoard(
        tester, <String, dynamic>{'tasks': 'nope'});
  });

  // B-P1-R2 肢2: fromJson 形状校验矩阵 (坏行/in_review 非子集)。
  test('FleetBoard.fromJson 形状校验: degraded 抛 bad_format', () {
    void bad(Map<String, dynamic> j) =>
        expect(() => FleetBoard.fromJson(j),
            throwsA(isA<ApiException>()));
    bad(<String, dynamic>{});
    bad(<String, dynamic>{'tasks': 'nope'});
    bad(<String, dynamic>{
      'tasks': <dynamic>[42]
    });
    bad(<String, dynamic>{
      'tasks': <dynamic>[
        <String, dynamic>{'status': 'in_review'}
      ]
    });
    // B7 v3: status 缺失归一未知小节, 不整板抛。
    expect(
        FleetBoard.fromJson(<String, dynamic>{
          'tasks': <dynamic>[
            <String, dynamic>{'task_id': 'a'}
          ]
        }).tasks.single.status,
        '');
    bad(<String, dynamic>{
      'tasks': <dynamic>[
        <String, dynamic>{'task_id': 1, 'status': 'in_review'}
      ]
    });
    bad(<String, dynamic>{
      'tasks': <dynamic>[
        <String, dynamic>{'task_id': '', 'status': 'in_review'}
      ]
    });
    // B7 v3: in_review 坏形状派生兜底加 stale 点, 不整板抛。
    expect(
        FleetBoard.fromJson(
                <String, dynamic>{'tasks': <dynamic>[], 'in_review': 'a'})
            .fieldState('in_review'),
        FleetFieldState.bad);
    expect(
        FleetBoard.fromJson(<String, dynamic>{
          'tasks': <dynamic>[],
          'in_review': <dynamic>[1]
        }).inReview,
        isEmpty);
    expect(
        FleetBoard.fromJson(<String, dynamic>{
          'tasks': <dynamic>[
            <String, dynamic>{'task_id': 'a', 'status': 'done'}
          ],
          'in_review': <dynamic>['b']
        }).inReview,
        isEmpty);
    final FleetBoard ok = FleetBoard.fromJson(<String, dynamic>{
      'tasks': <dynamic>[
        <String, dynamic>{'task_id': 'a', 'status': 'in_review'}
      ],
      'in_review': <dynamic>['a']
    });
    expect(ok.inReviewTasks.single.taskId, 'a');
    expect(
        FleetBoard.fromJson(<String, dynamic>{'tasks': <dynamic>[]})
            .tasks,
        isEmpty);
  });

  // B-P1-R2: approvals 页 fleet 乱序返回, 旧响应后到不覆盖新板。
  testWidgets('fleet 乱序返回: 旧响应后到不覆盖新板',
      (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.queueFleet = true;
    client.onApprove = (String id) async => _ap(id, 'granted');
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single
        .complete(<Approval>[_ap('ap-1', 'pending'), _ap('ap-2', 'pending')]);
    await tester.pump();
    client.agentCalls.single.complete(<Agent>[]);
    client.fleetCalls.single.complete(FleetBoard.empty);
    await tester.pump();

    // 批准 ap-1 -> reload -> fleetCalls[1] 挂起 (旧)。
    await tester.tap(find.text('批准').first);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 700));
    client.approvalCalls[1]
        .complete(<Approval>[_ap('ap-1', 'granted'), _ap('ap-2', 'pending')]);
    await tester.pump();
    expect(client.fleetCalls.length, 2);

    // 批准 ap-2 -> reload -> fleetCalls[2] (新) 先回空板。
    await tester.tap(find.text('批准'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 700));
    client.approvalCalls[2]
        .complete(<Approval>[_ap('ap-1', 'granted'), _ap('ap-2', 'granted')]);
    await tester.pump();
    expect(client.fleetCalls.length, 3);
    client.fleetCalls[2].complete(FleetBoard.empty);
    await tester.pump();
    // 旧响应后到带待审卡, 必须被代次守卫丢弃。
    client.fleetCalls[1].complete(FleetBoard(tasks: <FleetTask>[
      mine('cw-old', '旧板复活卡'),
    ]));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.textContaining('等验收的任务'), findsNothing);
    expect(find.text('旧板复活卡'), findsNothing);
    for (final Completer<List<Agent>> c in client.agentCalls) {
      if (!c.isCompleted) c.complete(<Agent>[]);
    }
    await tester.pump();
  });

  testWidgets('一键批准: remaining 小数 degraded 结果未知',
      (WidgetTester tester) async {
    await pumpBulkDegraded(tester, <String, dynamic>{
      'approved': 2,
      'remaining_pending': 0.5,
    });
  });

  // B-TEST-R2: degraded 负数/超快照/remaining 非 num 三形隔离。
  testWidgets('一键批准: approved 负数 degraded 结果未知',
      (WidgetTester tester) async {
    await pumpBulkDegraded(tester, <String, dynamic>{
      'approved': -1,
      'remaining_pending': 2,
    });
  });

  testWidgets('一键批准: approved 超快照 degraded 结果未知',
      (WidgetTester tester) async {
    await pumpBulkDegraded(tester, <String, dynamic>{
      'approved': 3,
      'remaining_pending': 0,
    });
  });

  testWidgets('一键批准: remaining 非 num degraded 结果未知',
      (WidgetTester tester) async {
    await pumpBulkDegraded(tester, <String, dynamic>{
      'approved': 2,
      'remaining_pending': 'x',
    });
  });

  // B-P2-R2: ok==快照数但集合交换, 不乐观误标快照行。
  testWidgets('一键批准: 集合交换 ok 等快照不误标',
      (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    // 快照 {ap-1, ap-2}; ap-1 已被别处拒、ap-3 新到, 服务端批
    // {ap-2, ap-3} 回 approved=2 == 快照数, 集合却不同。
    client.bulkResult = <String, dynamic>{
      'approved': 2,
      'remaining_pending': 1,
    };
    await pumpInbox(tester, client,
        <Approval>[_ap('ap-1', 'pending'), _ap('ap-2', 'pending')]);
    await tester.tap(find.text('一键批准 (2)'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.textContaining('已批准 2 项'), findsOneWidget);
    // 刷新前两行都不得被标 granted (仍显示批准按钮)。
    expect(find.text('批准'), findsNWidgets(2));
    client.approvalCalls[1].complete(<Approval>[
      _ap('ap-1', 'pending'),
      _ap('ap-3', 'pending'),
    ]);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('批准'), findsNWidgets(2));
    for (final Completer<List<Agent>> c in client.agentCalls) {
      if (!c.isCompleted) c.complete(<Agent>[]);
    }
    await tester.pump();
  });

  // B-P4-R2: tasks 页单卡在途时按钮计数与弹窗集一致。
  testWidgets('任务页一键验收: 单卡在途计数与弹窗集一致',
      (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1400, 3000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final _ScriptedClient client = _ScriptedClient();
    client.fleetBoard = FleetBoard(tasks: <FleetTask>[
      mine('cw-a', '甲卡'),
      mine('cw-b', '乙卡'),
    ]);
    client.reviewGate = Completer<void>();
    await tester.pumpWidget(wrapTasks(client));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    await _expandBoard(tester);
    expect(find.text('一键验收 (2)'), findsOneWidget);
    await tester.tap(find.text('验收通过').first);
    await tester.pump();
    expect(client.reviewedTaskIds, <String>['cw-a']);
    // 在途甲排除: 按钮只剩乙。
    expect(find.text('一键验收 (1)'), findsOneWidget);
    await tester.tap(find.text('一键验收 (1)'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    final Finder dialog = find.byType(AlertDialog);
    expect(
        find.descendant(
            of: dialog, matching: find.text('一键验收 (1)')),
        findsOneWidget);
    expect(
        find.descendant(of: dialog, matching: find.textContaining('乙卡')),
        findsOneWidget);
    expect(
        find.descendant(of: dialog, matching: find.textContaining('甲卡')),
        findsNothing);
    await tester.tap(find.text('取消'));
    await tester.pump();
    client.reviewGate!.complete();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
  });

  // B-P4-R2: tasks 页全在途无一键验收按钮。
  testWidgets('任务页一键验收: 全在途无按钮',
      (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1400, 3000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final _ScriptedClient client = _ScriptedClient();
    client.fleetBoard = FleetBoard(tasks: <FleetTask>[
      mine('cw-a', '甲卡'),
    ]);
    client.reviewGate = Completer<void>();
    await tester.pumpWidget(wrapTasks(client));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    await _expandBoard(tester);
    expect(find.text('一键验收 (1)'), findsOneWidget);
    await tester.tap(find.text('验收通过'));
    await tester.pump();
    expect(client.reviewedTaskIds, <String>['cw-a']);
    expect(find.textContaining('一键验收 ('), findsNothing);
    client.reviewGate!.complete();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
  });

  // 卡片遮挡回归: 始终允许卡条数多时, 下方审批卡不能被挤到
  // 只露边/溢出; 整页单滚动, 滚下去审批卡完整可见可点。
  testWidgets('多授权卡不遮挡审批卡: 整页滚动可达', (WidgetTester tester) async {
    tester.view.physicalSize = const Size(900, 600);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final _ScriptedClient client = _ScriptedClient();
    client.grants = List<ApprovalGrant>.generate(
      30,
      (int i) => ApprovalGrant(
        grantId: 'g-$i',
        requestedBy: 'muse$i',
        operation: 'rest.send_task',
      ),
    );
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single.complete(<Approval>[_ap('ap-1', 'pending')]);
    await tester.pump();
    client.agentCalls.single.complete(<Agent>[]);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(tester.takeException(), isNull);
    expect(find.byKey(const Key('approvals-scroll')), findsOneWidget);
    await tester.scrollUntilVisible(find.text('批准'), 300,
        scrollable: find.byType(Scrollable).first);
    await tester.pump();
    expect(find.text('批准'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

}
