part of 'fleet_board_views_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerFleetBoardViewsTestPart1() {
  group('B1 九状态映射与守恒', () {
    test('每卡恰落一处, done/void 不进五视图, 未知落进行中小节', () {
      final FleetBoard board = FleetBoard.fromJson(boardJson(
        tasks: <Map<String, dynamic>>[
          taskJson('T-open', 'open'),
          taskJson('T-handoff', 'pending_handoff'),
          taskJson('T-claimed', 'claimed'),
          taskJson('T-prog', 'in_progress'),
          taskJson('T-blocked', 'blocked'),
          taskJson('T-review', 'in_review'),
          taskJson('T-susp', 'suspended'),
          taskJson('T-done', 'done', extra: <String, dynamic>{
            'holder': 'wuse',
          }),
          taskJson('T-void', 'void', extra: <String, dynamic>{
            'holder': 'wuse',
          }),
          taskJson('T-weird', 'frobnicate'),
        ],
        claimable: <String>['T-open'],
      ));
      final FleetBoardViews v = FleetBoardViews.of(board);
      expect(v.claimableBadge, 1);
      expect(v.inProgressBadge, 5);
      expect(v.unknownStatus.single.taskId, 'T-weird');
      expect(v.pendingHandoffBadge, 1);
      expect(v.inReviewBadge, 1);
      expect(v.done.single.taskId, 'T-done');
      expect(v.voided.single.taskId, 'T-void');
      expect(v.accountedCards, board.tasks.length);
    });

    test('B7 v3 status 缺失/非字符串归一未知小节, tasks 非数组整板抛', () {
      final FleetBoard board = FleetBoard.fromJson(<String, dynamic>{
        'tasks': <dynamic>[
          <String, dynamic>{'task_id': 'a'},
        ],
      });
      expect(FleetBoardViews.of(board).unknownStatus.single.taskId, 'a');
      expect(
        () => FleetBoard.fromJson(<String, dynamic>{'tasks': 'nope'}),
        throwsA(isA<ApiException>()),
      );
    });
  });

  group('B2 待领口径', () {
    test('可领原序不重排, 暂不可领原因三档, 徽标=open 总数', () {
      final FleetBoard board = FleetBoard.fromJson(boardJson(
        tasks: <Map<String, dynamic>>[
          taskJson('T-3', 'open'),
          taskJson('T-1', 'open'),
          taskJson('T-2', 'open'),
          taskJson('T-q', 'open', extra: <String, dynamic>{
            'unresolved': <String>['Q9'],
            'depends_on': <String>['T-dep'],
          }),
          taskJson('T-dep-wait', 'open', extra: <String, dynamic>{
            'depends_on': <String>['T-dep'],
          }),
          taskJson('T-dep', 'in_progress'),
          taskJson('T-ghost', 'open', extra: <String, dynamic>{
            'depends_on': <String>['T-missing'],
          }),
          taskJson('T-other', 'open', extra: <String, dynamic>{
            'claim_frozen': true,
          }),
        ],
        claimable: <String>['T-3', 'T-1', 'T-2'],
      ));
      final FleetBoardViews v = FleetBoardViews.of(board);
      expect(v.claimableTasks.map((FleetTask t) => t.taskId),
          <String>['T-3', 'T-1', 'T-2']);
      expect(v.claimableBadge, 7);
      final Map<String, UnclaimableCard> byId = <String, UnclaimableCard>{
        for (final UnclaimableCard c in v.unclaimable) c.task.taskId: c,
      };
      expect(byId['T-q']!.reason, UnclaimableReason.waitingQuestion);
      expect(byId['T-dep-wait']!.reason, UnclaimableReason.waitingDependency);
      expect(byId['T-dep-wait']!.dependencyKnown, isTrue);
      expect(byId['T-ghost']!.dependencyKnown, isFalse);
      expect(byId['T-other']!.reason, UnclaimableReason.frozen);
      expect(byId['T-other']!.task.claimFrozen, isTrue);
    });
  });

  group('B4 resolver 归一与决议', () {
    test('大小写/空白归一, 非字符串与已决议不进视图, 计数同源', () {
      final FleetBoard board = FleetBoard.fromJson(boardJson(
        questions: <Map<String, dynamic>>[
          questionJson(id: 'Q1', resolver: ' User '),
          questionJson(id: 'Q2', resolver: 'USER', resolution: '  '),
          questionJson(id: 'Q3', resolver: 'muse'),
          questionJson(id: 'Q4', resolver: 42),
          questionJson(id: 'Q5', resolution: 'a'),
        ],
      ));
      final FleetBoardViews v = FleetBoardViews.of(board);
      expect(v.ownerQuestions.map((FleetQuestion q) => q.questionId),
          <String>['Q1', 'Q2']);
      expect(v.ownerBadge, 2);
    });

    testWidgets('不可逆先确认框, 确认才发; 可逆直接发', (tester) async {
      final List<String> sent = <String>[];
      final FleetBoard board = FleetBoard.fromJson(boardJson(
        questions: <Map<String, dynamic>>[
          questionJson(reversible: false),
        ],
      ));
      await tester.pumpWidget(wrapPane(
        board,
        initialView: FleetBoardView.owner,
        onResolve: (FleetQuestion q, String o) => sent.add(o),
      ));
      expect(find.text('不可逆'), findsOneWidget);
      expect(find.text('方案甲 (推荐)'), findsOneWidget);
      await tester.tap(find.text('方案乙'));
      await tester.pumpAndSettle();
      expect(sent, isEmpty);
      expect(find.textContaining('不可逆, 提交后不能改'), findsOneWidget);
      await tester.tap(find.text('确认提交'));
      await tester.pumpAndSettle();
      expect(sent, <String>['b']);
    });

    testWidgets('提交中选项禁用加进度标; 老 Hub 不支持禁用只读', (tester) async {
      final FleetBoard board = FleetBoard.fromJson(boardJson(
        questions: <Map<String, dynamic>>[questionJson()],
      ));
      await tester.pumpWidget(wrapPane(
        board,
        initialView: FleetBoardView.owner,
        resolvingIds: <String>{'Q1'},
        onResolve: (_, __) {},
      ));
      expect(find.text('提交中…'), findsOneWidget);
      final FilledButton btn =
          tester.widget<FilledButton>(find.widgetWithText(FilledButton, '方案乙'));
      expect(btn.onPressed, isNull);

      await tester.pumpWidget(wrapPane(
        board,
        initialView: FleetBoardView.owner,
        resolveUnsupported: true,
        onResolve: (_, __) {},
      ));
      expect(find.text('Hub 版本不支持决议, 请升级 Hub 后再决议'), findsOneWidget);
      final FilledButton btn2 =
          tester.widget<FilledButton>(find.widgetWithText(FilledButton, '方案乙'));
      expect(btn2.onPressed, isNull);
    });

    testWidgets('五标齐: 推荐/不可逆/到期默认倒计时/escalated/default_executed',
        (tester) async {
      final FleetBoard board = FleetBoard.fromJson(boardJson(
        questions: <Map<String, dynamic>>[
          questionJson(reversible: false, extra: <String, dynamic>{
            'default_option': 'b',
            'default_at':
                kNow.add(const Duration(minutes: 30)).toIso8601String(),
            'escalated': true,
            'default_executed': true,
          }),
        ],
      ));
      await tester
          .pumpWidget(wrapPane(board, initialView: FleetBoardView.owner));
      expect(find.text('方案甲 (推荐)'), findsOneWidget);
      expect(find.textContaining('不可逆'), findsWidgets);
      expect(find.textContaining('已升级'), findsOneWidget);
      expect(find.textContaining('已按默认执行'), findsOneWidget);
      expect(find.textContaining('到期默认: 方案乙'), findsOneWidget);
    });
  });

  group('B3 默认落点/锁定/深链', () {
    testWidgets('首次落待主人决定, 手动切后新 board 不拽视图只更新徽标', (tester) async {
      FleetBoard mk(int questions) => FleetBoard.fromJson(boardJson(
            tasks: <Map<String, dynamic>>[taskJson('T-1', 'in_progress')],
            questions: <Map<String, dynamic>>[
              for (int i = 0; i < questions; i++) questionJson(id: 'Q$i'),
            ],
          ));
      await tester.pumpWidget(wrapPane(mk(1)));
      expect(find.text('选哪个方案?'), findsOneWidget);
      await tester.tap(find.textContaining('进行中'));
      await tester.pumpAndSettle();
      expect(find.text('卡 T-1'), findsOneWidget);
      // SSE 新 board: 待主人决定计数变化, 仍停进行中。
      await tester.pumpWidget(wrapPane(mk(3)));
      await tester.pumpAndSettle();
      expect(find.text('卡 T-1'), findsOneWidget);
      expect(find.textContaining('待主人决定 3'), findsWidgets);
    });

    testWidgets('深链 initialView 直达待接手', (tester) async {
      final FleetBoard board = FleetBoard.fromJson(boardJson(
        tasks: <Map<String, dynamic>>[
          taskJson('T-h', 'pending_handoff'),
          taskJson('T-p', 'in_progress'),
        ],
      ));
      await tester.pumpWidget(
          wrapPane(board, initialView: FleetBoardView.pendingHandoff));
      expect(find.text('卡 T-h'), findsOneWidget);
      expect(find.text('卡 T-p'), findsNothing);
    });
  });

  group('B5 presence 六态', () {
    testWidgets('六态文字标齐, 无 offline, 未连接从未上报, 未来标刚刚', (tester) async {
      Map<String, dynamic> entry(String id, String state, String? at) =>
          <String, dynamic>{
            'agent_id': id,
            'name': id,
            'state': state,
            'at': at,
          };
      final FleetBoard board = FleetBoard.fromJson(boardJson(
        core: <Map<String, dynamic>>[
          entry('guse', 'working', kNow.toIso8601String()),
          entry('muse', 'idle', kNow.toIso8601String()),
          entry('xuse', 'blocked', kNow.toIso8601String()),
          entry('wuse', 'done', kNow.toIso8601String()),
          entry('yuse', 'lost',
              kNow.subtract(const Duration(hours: 2)).toIso8601String()),
          entry('zuse', 'not_connected', null),
        ],
        others: <Map<String, dynamic>>[
          entry('cue', 'weird_state',
              kNow.add(const Duration(minutes: 5)).toIso8601String()),
        ],
      ));
      await tester.pumpWidget(wrapPane(board));
      for (final String label in <String>[
        '工作中',
        '空闲',
        '卡住',
        '已交付',
        '失联',
        '未连接',
        '从未上报',
        'weird_state',
        '刚刚',
      ]) {
        expect(find.textContaining(label), findsWidgets, reason: label);
      }
      expect(find.textContaining('offline'), findsNothing);
    });
  });

  group('B6 校准时钟与租约三点', () {
    test('Date 锚加单调流逝, 无锚降级设备时钟', () {
      Duration mono = Duration.zero;
      final FleetServerClock clock = FleetServerClock(
        deviceNow: () => DateTime.utc(2026, 1, 1),
        monotonic: () => mono,
      );
      expect(clock.calibrated, isFalse);
      expect(clock.now(), DateTime.utc(2026, 1, 1));
      clock.anchor(DateTime.utc(2026, 12, 22, 12));
      mono = const Duration(minutes: 7);
      expect(clock.calibrated, isTrue);
      expect(clock.now(), DateTime.utc(2026, 12, 22, 12, 7));
    });

    test('到期前剩 1 分 / 恰到期等确认 / 过期加后端标红', () {
      FleetTask t() => FleetTask(
            taskId: 'T-1',
            status: 'in_progress',
            leaseExpires: kNow.add(const Duration(minutes: 1)),
          );
      expect(fleetLeaseView(t(), now: kNow, backendLeaseExpired: false).text,
          '租约剩 1 分钟');
      final FleetLeaseView due = fleetLeaseView(t(),
          now: kNow.add(const Duration(minutes: 1)),
          backendLeaseExpired: false);
      expect(due.state, FleetLeaseState.dueAwaitingBackend);
      expect(due.text, '租约到期, 等后端确认');
      final FleetLeaseView expired = fleetLeaseView(t(),
          now: kNow.add(const Duration(minutes: 2)), backendLeaseExpired: true);
      expect(expired.state, FleetLeaseState.expired);
      expect(expired.text, '租约已过期');
      expect(
          fleetLeaseView(const FleetTask(taskId: 'x', status: 'claimed'),
                  now: kNow, backendLeaseExpired: false)
              .text,
          '无租约到期时间');
    });
  });

  group('进行中/待接手卡面', () {
    testWidgets('holder/attempt/租约/category 标齐, 未知 category 不标',
        (tester) async {
      final FleetBoard board = FleetBoard.fromJson(boardJson(
        tasks: <Map<String, dynamic>>[
          taskJson('T-pay', 'in_progress', extra: <String, dynamic>{
            'holder': 'wuse',
            'current_attempt': 'T-pay#2',
            'category': 'payment',
            'lease_expires':
                kNow.add(const Duration(minutes: 25)).toIso8601String(),
          }),
          taskJson('T-r01', 'blocked', extra: <String, dynamic>{
            'holder': 'xuse',
            'category': 'r01',
          }),
          taskJson('T-unk', 'claimed', extra: <String, dynamic>{
            'category': 'mystery',
            'lease_expires': 'not-a-date',
          }),
        ],
        heartbeats: <Map<String, dynamic>>[
          <String, dynamic>{
            'role': 'wuse',
            'attempt_id': 'T-pay#2',
            'status': 'working',
            'line': 'HB | wuse | 工作中',
            'overdue': true,
          },
        ],
      ));
      await tester
          .pumpWidget(wrapPane(board, initialView: FleetBoardView.inProgress));
      expect(find.textContaining('持有人: wuse'), findsOneWidget);
      expect(find.textContaining('尝试: T-pay#2'), findsOneWidget);
      expect(find.text('租约剩 25 分钟'), findsOneWidget);
      expect(find.text('付款类'), findsOneWidget);
      expect(find.text('R-01'), findsOneWidget);
      expect(find.textContaining('心跳: HB'), findsOneWidget);
      expect(find.textContaining('超时未报'), findsOneWidget);
      expect(find.text('mystery'), findsNothing);
      expect(find.text('无租约到期时间'), findsWidgets);
    });

    test('ack_stage 四档文案与 #368 常量对齐', () {
      expect(fleetAckStageLabel(0), contains('10 分钟'));
      expect(fleetAckStageLabel(1), contains('已提醒'));
      expect(fleetAckStageLabel(2), contains('查心跳'));
      expect(fleetAckStageLabel(3), contains('改派'));
    });

    testWidgets('待接手等待时长加阶梯标加已改派', (tester) async {
      final FleetBoard board = FleetBoard.fromJson(boardJson(
        tasks: <Map<String, dynamic>>[
          taskJson('T-h', 'pending_handoff', extra: <String, dynamic>{
            'assignee': 'yuse',
            'handoff_from': 'muse',
            'handoff_at':
                kNow.subtract(const Duration(minutes: 22)).toIso8601String(),
            'ack_stage': 2,
            'reassigned_from': <String>['xuse'],
          }),
        ],
      ));
      await tester.pumpWidget(
          wrapPane(board, initialView: FleetBoardView.pendingHandoff));
      expect(find.textContaining('已等 22 分钟'), findsOneWidget);
      expect(find.textContaining('查心跳中 (20 分钟档)'), findsOneWidget);
      expect(find.textContaining('已改派 (原 xuse)'), findsOneWidget);
    });
  });

}
