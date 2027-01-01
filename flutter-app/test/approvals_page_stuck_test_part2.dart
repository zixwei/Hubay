part of 'approvals_page_stuck_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerApprovalsPageStuckTestPart2(dynamic _expandBoard, dynamic pumpInbox, dynamic mine, dynamic pumpDegradedBoard, dynamic wrapTasks, dynamic pumpBulkDegraded) {
  testWidgets('一键批准: 老Hub404回退逐条, 部分失败保留卡片并如实报',
      (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.bulkError =
        const ApiException(statusCode: 404, message: 'not found');
    client.onApprove = (String id) async {
      if (id == 'ap-2') throw ApiException.network();
      return _ap(id, 'granted');
    };
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single
        .complete(<Approval>[_ap('ap-1', 'pending'), _ap('ap-2', 'pending')]);
    await tester.pump();
    client.agentCalls.single.complete(<Agent>[]);
    await tester.pump();

    await tester.tap(find.text('一键批准 (2)'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.textContaining('失败 1 项'), findsOneWidget);
    // 失败项仍待处理可再点, 成功项已批准。
    expect(find.text('批准'), findsOneWidget);
    expect(find.text('一键批准 (1)'), findsOneWidget);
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

  testWidgets('始终允许: 设置后授权列表可见可撤销', (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.onAlwaysAllow = (String id) async {
      client.grants = <ApprovalGrant>[
        const ApprovalGrant(
          grantId: 'g-1',
          requestedBy: 'muse',
          operation: 'rest.send_task',
        ),
      ];
      return _ap(id, 'granted');
    };
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single.complete(<Approval>[_ap('ap-1', 'pending')]);
    await tester.pump();
    client.agentCalls.single.complete(<Agent>[]);
    await tester.pump();
    expect(find.text('始终允许'), findsOneWidget);

    await tester.tap(find.text('始终允许'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 700));
    expect(client.alwaysAllowCalls, 1);
    expect(find.textContaining('已设为始终允许'), findsOneWidget);
    expect(find.text('撤销'), findsOneWidget);

    // 授权卡在审批列表下方, 滚入后再点撤销。
    await tester.ensureVisible(find.text('撤销'));
    await tester.pump();
    await tester.tap(find.text('撤销'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(client.revokeCalls, 1);
    expect(find.text('撤销'), findsNothing);
    if (client.approvalCalls.length > 1 &&
        !client.approvalCalls[1].isCompleted) {
      client.approvalCalls[1].complete(<Approval>[_ap('ap-1', 'granted')]);
    }
    for (final Completer<List<Agent>> c in client.agentCalls) {
      if (!c.isCompleted) c.complete(<Agent>[]);
    }
    await tester.pump();
  });

  // muse 2026-12-27 定版: 卡片三选项; 高风险始终允许置灰。
  testWidgets('三选项: 高风险卡始终允许置灰, 同意拒绝可用',
      (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single.complete(<Approval>[
      _apOp('ap-1', 'pending', 'fleet.action_card'),
    ]);
    await tester.pump();
    client.agentCalls.single.complete(<Agent>[]);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('批准'), findsOneWidget);
    expect(find.text('始终允许'), findsOneWidget);
    expect(find.text('拒绝'), findsOneWidget);
    final OutlinedButton always = tester.widget(
        find.widgetWithText(OutlinedButton, '始终允许'));
    expect(always.onPressed, isNull);
    final OutlinedButton deny =
        tester.widget(find.widgetWithText(OutlinedButton, '拒绝'));
    expect(deny.onPressed, isNotNull);
  });

  testWidgets('空列表: 无一键批准按钮', (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single.complete(<Approval>[]);
    await tester.pump();
    client.agentCalls.single.complete(<Agent>[]);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.textContaining('一键批准'), findsNothing);
  });
  // B1 variant 1: routine + action card -> bulk counts 1, card untouched.
  testWidgets('一键批准 B1: 操作卡不进批量', (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.bulkApproved = 1;
    client.bulkRemaining = 1;
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single.complete(<Approval>[
      _ap('ap-1', 'pending'),
      _apOp('ap-2', 'pending', 'fleet.action_card'),
    ]);
    await tester.pump();
    client.agentCalls.single.complete(<Agent>[]);
    await tester.pump();
    expect(find.text('一键批准 (1)'), findsOneWidget);
    expect(find.textContaining('须逐项审看'), findsOneWidget);

    await tester.tap(find.text('一键批准 (1)'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(client.bulkCalls, 1);
    expect(client.approveCalls, 0);
    // B-P2-R2: 刷新前不乐观标记; 刷新对齐后只剩操作卡待逐项审。
    if (client.approvalCalls.length > 1 &&
        !client.approvalCalls[1].isCompleted) {
      client.approvalCalls[1].complete(<Approval>[
        _ap('ap-1', 'granted'),
        _apOp('ap-2', 'pending', 'fleet.action_card'),
      ]);
    }
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('批准'), findsOneWidget);
    expect(find.textContaining('一键批准 ('), findsNothing);
    for (final Completer<List<Agent>> c in client.agentCalls) {
      if (!c.isCompleted) c.complete(<Agent>[]);
    }
    await tester.pump();
  });

  // B1 variant 2: budget + workflow only -> no bulk button.
  testWidgets('一键批准 B1: 预算工作流无批量按钮', (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.onApprove = (String id) async => _ap(id, 'granted');
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single.complete(<Approval>[
      _apOp('ap-1', 'pending', 'budget.limit.set'),
      _apOp('ap-2', 'pending', 'workflow.step.review'),
    ]);
    await tester.pump();
    client.agentCalls.single.complete(<Agent>[]);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.textContaining('一键批准 ('), findsNothing);
    expect(find.text('批准'), findsNWidgets(2));
  });

  // B1 variant 3: legit baseline, 3 routine ops all bulk-approved.
  testWidgets('一键批准 B1: 三例行全批', (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.bulkApproved = 3;
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single.complete(<Approval>[
      _apOp('ap-1', 'pending', 'rest.send_task'),
      _apOp('ap-2', 'pending', 'mcp.group_send'),
      _apOp('ap-3', 'pending', 'rest.update_task_status'),
    ]);
    await tester.pump();
    client.agentCalls.single.complete(<Agent>[]);
    await tester.pump();
    expect(find.text('一键批准 (3)'), findsOneWidget);
    await tester.tap(find.text('一键批准 (3)'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(client.bulkCalls, 1);
    expect(client.approveCalls, 0);
    expect(find.textContaining('已批准 3 项'), findsOneWidget);
    if (client.approvalCalls.length > 1 &&
        !client.approvalCalls[1].isCompleted) {
      client.approvalCalls[1].complete(<Approval>[
        _ap('ap-1', 'granted'),
        _ap('ap-2', 'granted'),
        _ap('ap-3', 'granted'),
      ]);
    }
    for (final Completer<List<Agent>> c in client.agentCalls) {
      if (!c.isCompleted) c.complete(<Agent>[]);
    }
    await tester.pump();
  });

  // B1 variant 4: partial failure, R-01 untouched, M5 names requester.
  testWidgets('一键批准 B1: 部分失败不碰R-01', (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    final List<String> approved = <String>[];
    client.bulkError =
        const ApiException(statusCode: 404, message: 'not found');
    client.onApprove = (String id) async {
      approved.add(id);
      if (id == 'ap-2') throw ApiException.network();
      return _ap(id, 'granted');
    };
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single.complete(<Approval>[
      _ap('ap-1', 'pending'),
      _ap('ap-2', 'pending'),
      _apOp('ap-3', 'pending', 'fleet.action_card'),
    ]);
    await tester.pump();
    client.agentCalls.single.complete(<Agent>[]);
    await tester.pump();
    expect(find.text('一键批准 (2)'), findsOneWidget);
    await tester.tap(find.text('一键批准 (2)'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(approved, <String>['ap-1', 'ap-2']);
    expect(find.textContaining('失败 1 项'), findsOneWidget);
    expect(find.textContaining('muse · ap-2'), findsOneWidget);
    if (client.approvalCalls.length > 1 &&
        !client.approvalCalls[1].isCompleted) {
      client.approvalCalls[1].complete(<Approval>[
        _ap('ap-1', 'granted'),
        _ap('ap-2', 'pending'),
        _apOp('ap-3', 'pending', 'fleet.action_card'),
      ]);
    }
    for (final Completer<List<Agent>> c in client.agentCalls) {
      if (!c.isCompleted) c.complete(<Agent>[]);
    }
    await tester.pump();
  });

  // B1 variant 5: spelling variants stay out of bulk (exact set).
  testWidgets('一键批准 B1: 拼写变体不进批量', (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.onApprove = (String id) async => _ap(id, 'granted');
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single.complete(<Approval>[
      _apOp('ap-1', 'pending', 'MCP.SEND_TASK'),
      _apOp('ap-2', 'pending', 'mcp.send_task2'),
    ]);
    await tester.pump();
    client.agentCalls.single.complete(<Agent>[]);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.textContaining('一键批准 ('), findsNothing);
    expect(client.approveCalls, 0);
  });

  testWidgets('决策收件箱: 任务待审同屏, 一键验收只收主人卡',
      (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.fleetBoard = const FleetBoard(tasks: <FleetTask>[
      FleetTask(
        taskId: 'cw-mine',
        title: '主人验收的卡',
        status: 'in_review',
        dispatcher: 'wuse',
        reviewer: 'user',
        holder: 'xuse',
      ),
      FleetTask(
        taskId: 'cw-theirs',
        title: '别人验收的卡',
        status: 'in_review',
        dispatcher: 'wuse',
        reviewer: 'antigravity',
        holder: 'xuse',
      ),
    ]);
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single.complete(<Approval>[]);
    await tester.pump();
    client.agentCalls.single.complete(<Agent>[]);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    // muse 2026-12-27 定版: 不能操作的待审不进权限页, 别人验收
    // 的卡不显示 (任务页仍可见), 只显示能批/拒的主人卡。
    expect(find.text('等验收的任务 (1)'), findsOneWidget);
    expect(find.text('一键验收 (1)'), findsOneWidget);
    expect(find.text('等 antigravity 验收'), findsNothing);
    expect(find.text('别人验收的卡'), findsNothing);
    // 只有主人卡有验收按钮。
    expect(find.text('验收通过'), findsOneWidget);

    await tester.tap(find.text('一键验收 (1)'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('全部验收通过'), findsOneWidget);
    expect(find.textContaining('主人验收的卡'), findsWidgets);
    await tester.tap(find.text('全部验收通过'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(client.reviewedTaskIds, <String>['cw-mine']);
    expect(find.textContaining('已验收 1 张'), findsOneWidget);
  });

  // muse 2026-12-27 定版: QA 卡过滤隐藏不删数据, 真实卡照常。
  test('isQaReviewTask: QA 标记收, 真实工作卡不收', () {
    FleetTask t(String id, String title) =>
        FleetTask(taskId: id, title: title, status: 'in_review');
    expect(isQaReviewTask(t('cw-1', 'QA卡: 验收流程')), isTrue);
    expect(isQaReviewTask(t('cw-2', '[QA] smoke')), isTrue);
    expect(isQaReviewTask(t('qa-card-3', '随便')), isTrue);
    expect(isQaReviewTask(t('cw-4', '测试卡勿删')), isTrue);
    expect(isQaReviewTask(t('cw-5', '补测试覆盖率')), isFalse);
    expect(isQaReviewTask(t('cw-6', 'qatar 节点')), isFalse);
    expect(isQaReviewTask(t('cw-7', '主人验收的卡')), isFalse);
  });

  testWidgets('权限页: QA 主人卡隐藏, 真实主人卡照常验收',
      (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.fleetBoard = const FleetBoard(tasks: <FleetTask>[
      FleetTask(
        taskId: 'cw-qa',
        title: 'QA卡: 验收流程',
        status: 'in_review',
        dispatcher: 'wuse',
        reviewer: 'user',
        holder: 'xuse',
      ),
      FleetTask(
        taskId: 'cw-real',
        title: '真实主人卡',
        status: 'in_review',
        dispatcher: 'wuse',
        reviewer: 'user',
        holder: 'xuse',
      ),
    ]);
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single.complete(<Approval>[]);
    await tester.pump();
    client.agentCalls.single.complete(<Agent>[]);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('等验收的任务 (1)'), findsOneWidget);
    expect(find.text('QA卡: 验收流程'), findsNothing);
    expect(find.text('真实主人卡'), findsOneWidget);
    expect(find.text('验收通过'), findsOneWidget);
    expect(find.text('一键验收 (1)'), findsOneWidget);
  });

  // M3/M4/P3: ownerCanReview 谓词变体矩阵 (与 _can_close 同口径)。
  test('ownerCanReview 谓词矩阵: user/双空收, 其余不收', () {
    FleetTask t({String? d, String? r, String? h, String status = 'in_review'}) =>
        FleetTask(
            taskId: 'x',
            status: status,
            dispatcher: d,
            reviewer: r,
            holder: h);
    // 收: user 作派单/验收 (大小写/空白归一), 旧卡双空。
    expect(t(d: 'user', h: 'xuse').ownerCanReview, isTrue);
    expect(t(r: 'user', h: 'xuse').ownerCanReview, isTrue);
    expect(t(d: ' User ', r: 'wuse', h: 'xuse').ownerCanReview, isTrue);
    expect(t(h: 'xuse').ownerCanReview, isTrue);
    // B-P3-R2: 双空只认 raw 双空 (null/''); 空白串不算双空。
    expect(t(d: '', r: '', h: 'xuse').ownerCanReview, isTrue);
    expect(t(d: '', r: null, h: 'xuse').ownerCanReview, isTrue);
    expect(t(d: null, r: null, h: null).ownerCanReview, isTrue);
    expect(t(d: '', r: '  ', h: 'xuse').ownerCanReview, isFalse);
    expect(t(d: '  ', r: '  ', h: 'xuse').ownerCanReview, isFalse);
    expect(t(d: '\t', r: null, h: 'xuse').ownerCanReview, isFalse);
    // M3: holder 是主人三形不收 (自验), 双空也一样。
    expect(t(r: 'user', h: 'user').ownerCanReview, isFalse);
    expect(t(r: 'user', h: 'owner').ownerCanReview, isFalse);
    expect(t(h: '主人').ownerCanReview, isFalse);
    // P3: owner/主人作验收人后端 role='user' 不等, 不收。
    expect(t(r: 'owner', h: 'xuse').ownerCanReview, isFalse);
    expect(t(d: '主人', h: 'xuse').ownerCanReview, isFalse);
    // 第三方角色族: 别人验收/lead/admin/agent: 前缀都不收。
    expect(t(d: 'wuse', r: 'antigravity', h: 'xuse').ownerCanReview,
        isFalse);
    expect(t(r: 'lead', h: 'xuse').ownerCanReview, isFalse);
    expect(t(r: 'admin', h: 'xuse').ownerCanReview, isFalse);
    expect(t(r: 'agent:user', h: 'xuse').ownerCanReview, isFalse);
    expect(t(r: 'sweeper', h: 'xuse').ownerCanReview, isFalse);
    // 非待审不收。
    expect(t(r: 'user', h: 'xuse', status: 'done').ownerCanReview, isFalse);
  });

}
