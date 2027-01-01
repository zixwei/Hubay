part of 'approvals_page_stuck_test.dart';

// move-only 拆分: 一键验收/fleet 板 degraded/乱序/任务页 (含 main 内局部 helper) (原文件 1026-1658 行逐字搬移)。
void _registerApprovalsFleetTests() {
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
