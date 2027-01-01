part of 'approvals_page_stuck_test.dart';

// move-only 拆分: 批准/拒绝/counts/超时/代次/一键批准 B1 族 (原文件 257-655 行逐字搬移)。
void _registerApprovalsBasicTests() {
testWidgets('审批先渲染, 慢 /agents 不阻塞整页', (WidgetTester tester) async {
    final _SlowAgentsClient client = _SlowAgentsClient();
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    // agentsGate 永不完成, 审批仍须可见可点。
    expect(find.text('rest.send_task'), findsOneWidget);
    expect(find.text('批准'), findsOneWidget);
    client.agentsGate.complete(<Agent>[]);
    await tester.pump();
  });

  testWidgets('批准进行中禁用防重复点, 成功即时更新本行',
      (WidgetTester tester) async {
    final _SlowAgentsClient client = _SlowAgentsClient();
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    client.agentsGate.complete(<Agent>[]);
    await tester.pump();

    await tester.tap(find.text('批准'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    // 批准不弹原因框, 直接进入处理中动画。
    expect(find.text('原因 (可留空)'), findsNothing);
    expect(find.text('处理中…'), findsOneWidget);
    final FilledButton approveBtn =
        tester.widget(find.widgetWithText(FilledButton, '处理中…'));
    expect(approveBtn.onPressed, isNull);
    expect(client.approveCalls, 1);

    client.decided = true;
    client.approveGate.complete(Approval(
      approvalId: 'ap-1',
      operation: 'rest.send_task',
      target: 'muse',
      status: 'granted',
      requestedBy: 'muse',
      createdAt: DateTime.utc(2026, 12, 19, 12, 34),
    ));
    await tester.pump();
    // 成功动画约 650ms 后行才更新。
    await tester.pump(const Duration(milliseconds: 700));
    expect(find.text('处理中…'), findsNothing);
    expect(find.text('批准'), findsNothing);
  });

  testWidgets('加载超时说清 Hub 慢, 不笼统让查网络',
      (WidgetTester tester) async {
    await tester.pumpWidget(_wrap(_TimeoutClient()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.textContaining('Hub 响应太慢'), findsOneWidget);
    expect(find.text('重试'), findsOneWidget);
  });

  testWidgets('counts 挂起不挡首屏渲染', (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.pendingCountGate = Completer<int>();
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single.complete(<Approval>[_ap('ap-1', 'pending')]);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.textContaining('待批准'), findsWidgets);
    expect(find.byType(CircularProgressIndicator), findsNothing);
  });

  testWidgets('counts 挂起一键批准即时弹, gate 完成标题更新',
      (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.bulkApproved = 2;
    client.pendingCountGate = Completer<int>();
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
    expect(find.textContaining('已批准 2 项'), findsOneWidget);
    client.pendingCountGate!.complete(7);
    if (client.approvalCalls.length > 1 &&
        !client.approvalCalls[1].isCompleted) {
      client.approvalCalls[1]
          .complete(<Approval>[_ap('ap-1', 'granted'), _ap('ap-2', 'granted')]);
    }
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.textContaining('7 项'), findsWidgets);
  });

  testWidgets('旧 counts 迟到不覆盖新标题数', (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.queuePendingCounts = true;
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single.complete(<Approval>[_ap('ap-1', 'pending')]);
    await tester.pump();
    client.agentCalls.single.complete(<Agent>[]);
    await tester.pump();
    // 批准触发第二代静默 reload, 新 counts 先到, 旧 counts 迟到。
    client.onApprove = (String id) async => _ap(id, 'granted');
    await tester.tap(find.text('批准'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 700));
    client.approvalCalls[1].complete(<Approval>[_ap('ap-1', 'granted')]);
    await tester.pump();
    client.pendingCountGates[1].complete(3);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    client.pendingCountGates[0].complete(9);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.textContaining('9 项'), findsNothing);
  });

  testWidgets('分页零新 id 断环不无限翻页', (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.repeatFullPage = true;
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    expect(client.listApprovalsCalls, lessThanOrEqualTo(4));
    expect(find.textContaining('待批准'), findsWidgets);
  });

  // B1 回归: 成员未 settled 时不得宣称全部处理完/暂无审批。
  testWidgets('零审批但成员加载中: 不宣称全部处理完, settled 后才宣称',
      (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single.complete(<Approval>[]);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('全部处理完了'), findsNothing);
    expect(find.text('暂无审批'), findsNothing);
    expect(find.textContaining('还不能确认全部处理完'), findsOneWidget);
    expect(find.text('待接入成员加载中…'), findsOneWidget);

    client.agentCalls.single.complete(<Agent>[]);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('全部处理完了'), findsOneWidget);
    expect(find.text('暂无审批'), findsOneWidget);
  });

  testWidgets('成员加载失败: 不宣称全部处理完, 重试只重成员',
      (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single.complete(<Approval>[]);
    await tester.pump();
    client.agentCalls.single.completeError(ApiException.network());
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('全部处理完了'), findsNothing);
    expect(find.text('暂无审批'), findsNothing);
    expect(find.textContaining('待接入成员没拉到'), findsWidgets);

    await tester.tap(find.widgetWithText(FilledButton, '重试'));
    await tester.pump();
    // 只重成员: 审批不重拉, 已渲染数据不丢。
    expect(client.agentCalls.length, 2);
    expect(client.approvalCalls.length, 1);
    client.agentCalls[1].complete(<Agent>[]);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('全部处理完了'), findsOneWidget);
  });

  testWidgets('批准超时: 结果未知文案 + 刷新核对后才恢复按钮',
      (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.onApprove =
        (String id) async => throw ApiException.timeout();
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single.complete(<Approval>[_ap('ap-1', 'pending')]);
    await tester.pump();
    client.agentCalls.single.complete(<Agent>[]);
    await tester.pump();

    await tester.tap(find.text('批准'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.textContaining('结果未知'), findsOneWidget);
    // 刷新核对在路上: 按钮仍禁用 (KL2)。
    expect(client.approvalCalls.length, 2);
    final FilledButton btn =
        tester.widget(find.widgetWithText(FilledButton, '处理中…'));
    expect(btn.onPressed, isNull);

    // 服务端未落: 刷新后仍待处理, 文案依然成立, 按钮恢复可再点。
    client.approvalCalls[1].complete(<Approval>[_ap('ap-1', 'pending')]);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    if (client.agentCalls.length > 1 &&
        !client.agentCalls[1].isCompleted) {
      client.agentCalls[1].complete(<Agent>[]);
    }
    await tester.pump();
    final FilledButton btn2 =
        tester.widget(find.widgetWithText(FilledButton, '批准'));
    expect(btn2.onPressed, isNotNull);
    expect(find.text('处理中…'), findsNothing);
  });

  // 代次: approve 成功路径 unawaited reload, 两次 decide 的 reload
  // 并发, 旧 reload 后到不得覆盖新结果。
  testWidgets('代次守卫: 旧 reload 后到不覆盖新结果',
      (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.onApprove = (String id) async => _ap(id, 'granted');
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single
        .complete(<Approval>[_ap('ap-1', 'pending'), _ap('ap-2', 'pending')]);
    await tester.pump();
    client.agentCalls.single.complete(<Agent>[]);
    await tester.pump();

    // 批准 ap-1 -> reload B 挂起 (approvalCalls[1])。
    await tester.tap(find.text('批准').first);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 700));
    expect(client.approvalCalls.length, 2);

    // 批准 ap-2 -> reload C 先回新数据 (两条都 granted)。
    await tester.tap(find.text('批准'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 700));
    expect(client.approvalCalls.length, 3);
    client.approvalCalls[2]
        .complete(<Approval>[_ap('ap-1', 'granted'), _ap('ap-2', 'granted')]);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('批准'), findsNothing);

    // 旧 reload B 后回旧数据 (两条 pending), 必须被丢弃。
    client.approvalCalls[1]
        .complete(<Approval>[_ap('ap-1', 'pending'), _ap('ap-2', 'pending')]);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('批准'), findsNothing);
    for (final Completer<List<Agent>> c in client.agentCalls) {
      if (!c.isCompleted) c.complete(<Agent>[]);
    }
    await tester.pump();
  });

  testWidgets('拒绝进行中禁用, 成功即时更新本行',
      (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    final Completer<Approval> denyGate = Completer<Approval>();
    client.onDeny = (String id) => denyGate.future;
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single.complete(<Approval>[_ap('ap-1', 'pending')]);
    await tester.pump();
    client.agentCalls.single.complete(<Agent>[]);
    await tester.pump();

    await tester.tap(find.text('拒绝'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('确认'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('处理中…'), findsOneWidget);
    final OutlinedButton denyBtn =
        tester.widget(find.widgetWithText(OutlinedButton, '拒绝'));
    expect(denyBtn.onPressed, isNull);
    expect(client.denyCalls, 1);

    denyGate.complete(_ap('ap-1', 'denied'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('处理中…'), findsNothing);
    expect(find.text('拒绝'), findsNothing);
    expect(find.text('批准'), findsNothing);
    if (client.approvalCalls.length > 1 &&
        !client.approvalCalls[1].isCompleted) {
      client.approvalCalls[1].complete(<Approval>[_ap('ap-1', 'denied')]);
    }
    for (final Completer<List<Agent>> c in client.agentCalls) {
      if (!c.isCompleted) c.complete(<Agent>[]);
    }
    await tester.pump();
  });

  // loaded 后静默刷新成员失败: 成员卡保留, 不降级 failed 假报没拉到。
  testWidgets('成员 settled 后刷新失败: 卡保留, 只标陈旧',
      (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.onApprove = (String id) async => _ap(id, 'granted');
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single.complete(<Approval>[_ap('ap-1', 'pending')]);
    await tester.pump();
    client.agentCalls.single.complete(<Agent>[
      const Agent(agentId: 'newbie', name: 'Newbie', status: 'pending'),
    ]);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.textContaining('成员准入'), findsOneWidget);

    // 批准触发静默 reload: 审批 granted, 成员刷新失败。
    // 页头检索/筛选/一键行 + 成员卡把批准按钮推过首屏, 先滚入。
    await tester.ensureVisible(find.text('批准'));
    await tester.pump();
    await tester.tap(find.text('批准'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 700));
    client.approvalCalls[1].complete(<Approval>[_ap('ap-1', 'granted')]);
    await tester.pump();
    client.agentCalls[1].completeError(ApiException.network());
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.textContaining('成员准入'), findsOneWidget);
    expect(find.textContaining('待接入成员没拉到'), findsNothing);
    expect(find.textContaining('列表可能不是最新'), findsOneWidget);
  });

  testWidgets('一键批准: 全部成功后按钮消失', (WidgetTester tester) async {
    final _ScriptedClient client = _ScriptedClient();
    client.bulkApproved = 2;
    await tester.pumpWidget(_wrap(client));
    await tester.pump();
    client.approvalCalls.single
        .complete(<Approval>[_ap('ap-1', 'pending'), _ap('ap-2', 'pending')]);
    await tester.pump();
    client.agentCalls.single.complete(<Agent>[]);
    await tester.pump();
    expect(find.text('一键批准 (2)'), findsOneWidget);

    await tester.tap(find.text('一键批准 (2)'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    // 服务端一请求批量, 不再逐条 POST。
    expect(client.bulkCalls, 1);
    expect(client.approveCalls, 0);
    expect(find.textContaining('已批准 2 项'), findsOneWidget);
    // B-P2-R2: 不乐观标记 (计数相等不证集合相等), 刷新回来才对齐。
    expect(find.text('批准'), findsNWidgets(2));
    if (client.approvalCalls.length > 1 &&
        !client.approvalCalls[1].isCompleted) {
      client.approvalCalls[1]
          .complete(<Approval>[_ap('ap-1', 'granted'), _ap('ap-2', 'granted')]);
    }
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('批准'), findsNothing);
    expect(find.textContaining('一键批准 ('), findsNothing);
    for (final Completer<List<Agent>> c in client.agentCalls) {
      if (!c.isCompleted) c.complete(<Agent>[]);
    }
    await tester.pump();
  });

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
}
