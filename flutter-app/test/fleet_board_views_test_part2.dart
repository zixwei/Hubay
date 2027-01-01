part of 'fleet_board_views_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerFleetBoardViewsTestPart2() {
  group('B7 老 Hub 降级与坏形状', () {
    testWidgets('缺字段徽标 ? 显未知不显 0, 五段都在', (tester) async {
      final FleetBoard board = FleetBoard.fromJson(<String, dynamic>{
        'tasks': <dynamic>[taskJson('T-1', 'open')],
        'in_review': <String>[],
        'pending_handoff': <String>[],
      });
      expect(board.fieldState('claimable'), FleetFieldState.missing);
      await tester
          .pumpWidget(wrapPane(board, initialView: FleetBoardView.claimable));
      expect(find.textContaining('等人接 ?'), findsOneWidget);
      expect(find.textContaining('待主人决定 ?'), findsWidgets);
      expect(find.textContaining('能不能接还不知道 (Hub 版本过旧)'), findsOneWidget);
      expect(find.text('卡 T-1'), findsOneWidget);
      expect(find.textContaining('未回 未知'), findsOneWidget);
    });

    test('单字段坏形状只标该字段, 合并保留上次好数据, 恢复清 stale', () {
      final FleetBoard good = FleetBoard.fromJson(boardJson(
        questions: <Map<String, dynamic>>[questionJson()],
        namedOpen: 2,
      ));
      final Map<String, dynamic> badJson = boardJson(namedOpen: 2);
      badJson['questions'] = 'nope';
      badJson['presence'] = <String, dynamic>{'core': 'nope'};
      badJson['named_acks_open'] = 'two';
      badJson['claimable'] = <dynamic>[42];
      final FleetBoard bad = FleetBoard.fromJson(badJson);
      expect(bad.fieldState('questions'), FleetFieldState.bad);
      expect(bad.fieldState('presence'), FleetFieldState.bad);
      expect(bad.fieldState('named_acks'), FleetFieldState.bad);
      expect(bad.fieldState('claimable'), FleetFieldState.bad);
      final merged = mergeFleetBoard(good, bad);
      expect(merged.board.questions.length, 1);
      expect(merged.board.namedAcksOpen, 2);
      expect(merged.retainedFields,
          containsAll(<String>['questions', 'named_acks']));
      final recovered = mergeFleetBoard(merged.board, good);
      expect(recovered.staleFields, isEmpty);
    });

    test('B-1 claimable 重复 id 去重保首见序, 守恒不破', () {
      final FleetBoard board = FleetBoard.fromJson(boardJson(
        tasks: <Map<String, dynamic>>[
          taskJson('T-1', 'open'),
          taskJson('T-2', 'open'),
        ],
        claimable: <String>['T-2', 'T-1', 'T-2', 'T-1', 'T-2'],
      ));
      expect(board.claimable, <String>['T-2', 'T-1']);
      final FleetBoardViews v = FleetBoardViews.of(board);
      expect(v.claimableTasks.length, 2);
      expect(v.claimableBadge, 2);
      expect(v.accountedCards, 2);
      // 直构绕过解析层同样只出一张卡。
      final FleetBoard direct = FleetBoard(
        tasks: board.tasks,
        claimable: const <String>['T-1', 'T-1'],
      );
      final FleetBoardViews dv = FleetBoardViews.of(direct);
      expect(dv.claimableTasks.length, 1);
      expect(dv.accountedCards, 2);
    });

    test('B-2 named_acks 数值范围变体矩阵', () {
      FleetBoard parse(Object? open, Object? oldest) {
        final Map<String, dynamic> json = boardJson();
        json['named_acks_open'] = open;
        json['named_acks_oldest_open_seconds'] = oldest;
        return FleetBoard.fromJson(json);
      }

      // 合法: 0/null, 正整数, 整数值 double, 上界 2^53-1。
      expect(parse(0, null).fieldState('named_acks'), FleetFieldState.ok);
      expect(parse(3, 90).namedAcksOpen, 3);
      expect(parse(3, 90).namedAcksOldestSeconds, 90);
      expect(parse(2.0, 5.0).namedAcksOpen, 2);
      expect(parse(9007199254740991, 0).fieldState('named_acks'),
          FleetFieldState.ok);
      // 坏: 负数, 小数, 超大, NaN, Infinity, oldest 负/小数/超大。
      for (final (Object?, Object?) c in <(Object?, Object?)>[
        (-5, null),
        (1.9, null),
        (1e30, null),
        (double.nan, null),
        (double.infinity, null),
        ('2', null),
        (true, null),
        (2, -1),
        (2, 0.5),
        (2, 1e30),
        (2, double.nan),
      ]) {
        final FleetBoard b = parse(c.$1, c.$2);
        expect(b.fieldState('named_acks'), FleetFieldState.bad,
            reason: 'open=${c.$1} oldest=${c.$2}');
        expect(b.namedAcksOpen, isNull);
        expect(b.namedAcksOldestSeconds, isNull);
      }
    });

    testWidgets('坏形状无上次好数据显数据异常不显 0', (tester) async {
      final Map<String, dynamic> json = boardJson();
      json['questions'] = 42;
      final FleetBoard board = FleetBoard.fromJson(json);
      final merged = mergeFleetBoard(null, board);
      await tester.pumpWidget(wrapPane(
        merged.board,
        initialView: FleetBoardView.owner,
        staleFields: merged.staleFields,
        retainedFields: merged.retainedFields,
      ));
      expect(find.text('待主人决定数据异常'), findsOneWidget);
      expect(find.textContaining('待主人决定 !'), findsWidgets);
    });
  });

  group('B8 未回抽屉', () {
    testWidgets('状态条计数最老时长, 抽屉清单只读无 ack 入口', (tester) async {
      final FleetBoard board =
          FleetBoard.fromJson(boardJson(namedOpen: 2, namedOldest: 3600));
      await tester.pumpWidget(wrapPane(board, onOpenNamedAcks: () {}));
      expect(find.textContaining('未回 2'), findsOneWidget);
      expect(find.textContaining('最老'), findsOneWidget);

      await tester.pumpWidget(MaterialApp(
        home: Scaffold(
          body: Builder(
            builder: (BuildContext context) => FilledButton(
              onPressed: () => showFleetNamedAcksSheet(
                context,
                loader: () async => <FleetNamedAck>[
                  FleetNamedAck(
                    namedFor: 'wuse',
                    sender: 'muse',
                    channel: 'hub',
                    createdAt: kNow.subtract(const Duration(minutes: 40)),
                    remindedAt: kNow,
                  ),
                ],
                expectedCount: 2,
                now: kNow,
              ),
              child: const Text('open'),
            ),
          ),
        ),
      ));
      await tester.tap(find.text('open'));
      await tester.pumpAndSettle();
      expect(find.text('wuse 未回'), findsOneWidget);
      expect(find.textContaining('已等 40 分钟'), findsOneWidget);
      expect(find.textContaining('已提醒'), findsOneWidget);
      expect(find.textContaining('不一致, 以计数为准'), findsOneWidget);
      // 只读: 无 ack/void 按钮文案。
      expect(find.textContaining('确认收到'), findsNothing);
      expect(find.textContaining('作废此条'), findsNothing);
    });

    testWidgets('403 显无权不显空清单; 超 100 条上限展开不丢条', (tester) async {
      Future<void> openSheet(WidgetTester tester,
          Future<List<FleetNamedAck>> Function() loader) async {
        await tester.pumpWidget(MaterialApp(
          home: Scaffold(
            body: Builder(
              builder: (BuildContext context) => FilledButton(
                onPressed: () => showFleetNamedAcksSheet(context,
                    loader: loader, expectedCount: null, now: kNow),
                child: const Text('open'),
              ),
            ),
          ),
        ));
        await tester.tap(find.text('open'));
        await tester.pumpAndSettle();
      }

      await openSheet(
          tester,
          () async =>
              throw ApiException(statusCode: 403, message: 'forbidden'));
      expect(find.text('无权查看未回清单'), findsOneWidget);
      expect(find.text('暂无未回'), findsNothing);
      await tester.tapAt(const Offset(10, 10));
      await tester.pumpAndSettle();

      await openSheet(
          tester,
          () async => <FleetNamedAck>[
                for (int i = 0; i < 105; i++)
                  FleetNamedAck(namedFor: 'agent$i', createdAt: kNow),
              ]);
      expect(find.text('还有 5 条, 点开全部'), findsOneWidget);
      await tester.tap(find.text('还有 5 条, 点开全部'));
      await tester.pumpAndSettle();
      expect(find.text('还有 5 条, 点开全部'), findsNothing);
    });

    test('api_client ack/void 方法在 (S1b), 主人界面不代 ack', () {
      // api_client 已拆 part 文件: 源码形状断言读主文件 + 各 part 拼接。
      final String src = <String>[
            'lib/core/api_client.dart',
            'lib/core/api_client_models.dart',
            'lib/core/api_client_core.dart',
            'lib/core/api_client_agents.dart',
            'lib/core/api_client_account.dart',
            'lib/core/api_client_tasks.dart',
            'lib/core/api_client_memories.dart',
            'lib/core/api_client_fleet.dart',
            'lib/core/api_client_groups.dart',
            'lib/core/api_client_skills.dart',
            'lib/core/api_client_helpers.dart',
          ].map((String p) => File(p).readAsStringSync()).join('\n');
      // S1b 接后端已有 ack/void: void 主人可, ack 只认 agent 本人,
      // 方法注释明示前端不代 ack; 抽屉无回调时仍只读 (上条用例)。
      expect(src.contains('voidNamedAck'), isTrue);
      expect(src.contains('ackNamedAck'), isTrue);
      expect(src.contains('listNamedAcks'), isTrue);
      expect(src.contains('resolveFleetQuestion'), isTrue);
    });
  });

  group('验收 8 手机首屏与桌面五列', () {
    testWidgets('390x844 状态条加分段加首卡首屏内无溢出', (tester) async {
      tester.view.physicalSize = const Size(390, 844);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);
      final FleetBoard board = FleetBoard.fromJson(boardJson(
        tasks: <Map<String, dynamic>>[
          taskJson('T-1', 'in_progress', extra: <String, dynamic>{
            'title': '一个很长很长的任务标题用来测截断不溢出' * 3,
            'holder': 'wuse',
          }),
        ],
        namedOpen: 1,
        namedOldest: 600,
        core: <Map<String, dynamic>>[
          <String, dynamic>{
            'agent_id': 'guse',
            'name': 'guse',
            'state': 'working',
            'at': kNow.toIso8601String(),
          },
        ],
      ));
      await tester.pumpWidget(wrapPane(board));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      expect(find.byKey(const ValueKey<String>('fleet-named-acks-chip')),
          findsOneWidget);
      expect(find.byType(SegmentedButton<FleetBoardView>), findsOneWidget);
      final Finder card = find.byType(FleetTaskCard).first;
      expect(card, findsOneWidget);
      expect(tester.getTopLeft(card).dy, lessThan(844));
    });

    testWidgets('1440 宽五列并排', (tester) async {
      tester.view.physicalSize = const Size(1440, 900);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);
      final FleetBoard board = FleetBoard.fromJson(boardJson(
        tasks: <Map<String, dynamic>>[
          taskJson('T-o', 'open'),
          taskJson('T-p', 'in_progress'),
          taskJson('T-h', 'pending_handoff'),
          taskJson('T-r', 'in_review'),
        ],
        claimable: <String>['T-o'],
        questions: <Map<String, dynamic>>[questionJson()],
      ));
      await tester.pumpWidget(wrapPane(board));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      for (final String label in <String>[
        '等人接 1',
        '进行中 1',
        '待接手 1',
        '等验收 1',
        '待主人决定 1',
      ]) {
        expect(find.text(label), findsWidgets, reason: label);
      }
      expect(find.text('卡 T-o'), findsOneWidget);
      expect(find.text('选哪个方案?'), findsOneWidget);
    });

    testWidgets('单视图 200 卡懒加载不全建', (tester) async {
      final FleetBoard board = FleetBoard.fromJson(boardJson(
        tasks: <Map<String, dynamic>>[
          for (int i = 0; i < 200; i++) taskJson('T-$i', 'in_progress'),
        ],
      ));
      await tester
          .pumpWidget(wrapPane(board, initialView: FleetBoardView.inProgress));
      await tester.pumpAndSettle();
      expect(find.byType(FleetTaskCard).evaluate().length, lessThan(50));
    });
  });

  group('v3 B2/B4/B6/B7', () {
    test('B2 frozen in claimable downshifts, order and badge conserved', () {
      final FleetBoard board = FleetBoard.fromJson(boardJson(
        tasks: <Map<String, dynamic>>[
          taskJson('T-a', 'open'),
          taskJson('T-f', 'open',
              extra: <String, dynamic>{'claim_frozen': true}),
          taskJson('T-b', 'open'),
        ],
        claimable: <String>['T-a', 'T-f', 'T-b'],
      ));
      final FleetBoardViews v = FleetBoardViews.of(board);
      expect(v.claimableTasks.map((FleetTask t) => t.taskId),
          <String>['T-a', 'T-b']);
      expect(v.unclaimable.single.reason, UnclaimableReason.frozen);
      expect(v.claimableBadge, 3);
      expect(v.accountedCards, 3);
    });

    test('B2 blocking release downshifts, done blocker restores', () {
      Map<String, dynamic> mk(String blockerStatus) => boardJson(
            tasks: <Map<String, dynamic>>[
              taskJson('T-lo', 'open',
                  extra: <String, dynamic>{'priority': 1}),
              taskJson('T-hi', blockerStatus, extra: <String, dynamic>{
                'priority': 5,
                'blocking_release': true,
              }),
            ],
            claimable: <String>['T-lo'],
          );
      FleetBoardViews v =
          FleetBoardViews.of(FleetBoard.fromJson(mk('in_progress')));
      expect(v.claimableTasks, isEmpty);
      expect(v.unclaimable.single.reason,
          UnclaimableReason.blockingRelease);
      expect(v.unclaimable.single.blockingId, 'T-hi');
      v = FleetBoardViews.of(FleetBoard.fromJson(mk('done')));
      expect(v.claimableTasks.single.taskId, 'T-lo');
    });

    test('B4 reversible non-strict-true fail-closed', () {
      for (final Object? raw in <Object?>[null, 'true', 1, false]) {
        final Map<String, dynamic> q = questionJson();
        if (raw == null) {
          q.remove('reversible');
        } else {
          q['reversible'] = raw;
        }
        expect(FleetQuestion.fromJson(q).reversible, isFalse,
            reason: '$raw');
      }
      expect(FleetQuestion.fromJson(questionJson()).reversible, isTrue);
    });

    test('B4 verdict 409/404 refresh discrimination', () {
      FleetBoard withQ(Object? resolution) =>
          FleetBoard.fromJson(boardJson(questions: <Map<String, dynamic>>[
            questionJson(resolution: resolution),
          ]));
      expect(
          fleetResolveVerdict(
              statusCode: 409, refreshed: withQ('a'), questionId: 'Q1', refreshFresh: true),
          FleetResolveVerdict.resolvedShown);
      expect(
          fleetResolveVerdict(
              statusCode: 409, refreshed: withQ(null), questionId: 'Q1', refreshFresh: true),
          FleetResolveVerdict.rejectedRetry);
      expect(
          fleetResolveVerdict(
              statusCode: 404, refreshed: withQ(null), questionId: 'Q1', refreshFresh: true),
          FleetResolveVerdict.unsupported);
      expect(
          fleetResolveVerdict(
              statusCode: 404,
              refreshed: FleetBoard.fromJson(boardJson()),
              questionId: 'Q1',
              refreshFresh: true),
          FleetResolveVerdict.gone);
      expect(
          fleetResolveVerdict(
              statusCode: 403, refreshed: withQ(null), questionId: 'Q1', refreshFresh: true),
          FleetResolveVerdict.identityError);
    });

    test('B6 heartbeat double-key match, attempt mismatch no match', () {
      final FleetBoard board = FleetBoard.fromJson(boardJson(
        tasks: <Map<String, dynamic>>[
          taskJson('T-1', 'in_progress', extra: <String, dynamic>{
            'holder': 'wuse',
            'current_attempt': 'T-1#2',
            'lease_expires': '2026-12-22T11:00:00Z',
          }),
        ],
        heartbeats: <Map<String, dynamic>>[
          <String, dynamic>{
            'role': 'wuse',
            'attempt_id': 'T-1#1',
            'at': '2026-12-22T11:59:00Z',
            'lease_expired': true,
            'line': 'old',
          },
        ],
      ));
      final FleetTask task = board.tasks.single;
      expect(fleetHeartbeatFor(board, task), isNull);
      final FleetLeaseView lease = fleetLeaseView(task,
          now: kNow, backendLeaseExpired: false, hasHeartbeat: false);
      expect(lease.state, FleetLeaseState.dueNoHeartbeat);
    });

    test('B7 in_review missing derived, questions bad element dropped',
        () {
      final Map<String, dynamic> json = boardJson(
        tasks: <Map<String, dynamic>>[taskJson('T-r', 'in_review')],
      );
      json.remove('in_review');
      json['questions'] = <dynamic>[questionJson(), 'junk'];
      json['claimable'] = <dynamic>['T-r', 42, 'T-ghost'];
      final FleetBoard board = FleetBoard.fromJson(json);
      expect(board.inReview, <String>['T-r']);
      expect(board.fieldState('in_review'), FleetFieldState.bad);
      expect(board.questions.length, 1);
      expect(board.fieldState('questions'), FleetFieldState.bad);
      expect(board.claimable, <String>['T-r']);
      expect(board.fieldState('claimable'), FleetFieldState.bad);
    });

    test('B7 status non-string lands unknown section not whole stale',
        () {
      final Map<String, dynamic> json = boardJson(
        tasks: <Map<String, dynamic>>[
          <String, dynamic>{'task_id': 'T-x', 'title': 'x', 'status': 7},
        ],
      );
      final FleetBoardViews v =
          FleetBoardViews.of(FleetBoard.fromJson(json));
      expect(v.unknownStatus.single.taskId, 'T-x');
      expect(v.accountedCards, 1);
    });

    test('B-1 refresh failure verdict fail-closed, never unsupported/gone',
        () {
      final FleetBoard staleUnresolved = FleetBoard.fromJson(
          boardJson(questions: <Map<String, dynamic>>[questionJson()]));
      // 刷新失败 + 旧板未决 Q: 404 不得误判 unsupported。
      expect(
          fleetResolveVerdict(
              statusCode: 404,
              refreshed: staleUnresolved,
              questionId: 'Q1',
              refreshFresh: false),
          FleetResolveVerdict.failedRetry);
      // 刷新失败 + 旧板无 Q: 409/404 不得误判 gone。
      final FleetBoard staleNoQ = FleetBoard.fromJson(boardJson());
      for (final int code in <int>[409, 404]) {
        expect(
            fleetResolveVerdict(
                statusCode: code,
                refreshed: staleNoQ,
                questionId: 'Q1',
                refreshFresh: false),
            FleetResolveVerdict.failedRetry);
      }
    });

    test('B-1 retained questions verdict fail-closed, not resolved/gone',
        () {
      final FleetBoard good = FleetBoard.fromJson(boardJson(
          questions: <Map<String, dynamic>>[
            questionJson(resolution: 'a'),
          ]));
      final Map<String, dynamic> badJson = boardJson();
      badJson['questions'] = 'nope';
      final merged = mergeFleetBoard(good, FleetBoard.fromJson(badJson));
      expect(merged.retainedFields, contains('questions'));
      expect(merged.board.questions.single.resolutionRaw, 'a');
      // 保留的旧 questions 即使刷新成功也不得判 resolved。
      expect(
          fleetResolveVerdict(
              statusCode: 409,
              refreshed: merged.board,
              questionId: 'Q1',
              refreshFresh: true,
              questionsRetained: true),
          FleetResolveVerdict.failedRetry);
      // questions 字段 bad 本身同样 fail-closed (无 retained 标记)。
      expect(
          fleetResolveVerdict(
              statusCode: 404,
              refreshed: merged.board,
              questionId: 'Q1',
              refreshFresh: true),
          FleetResolveVerdict.failedRetry);
      // questions 缺失 (missing) 不得误判 gone。
      final FleetBoard missingQ = FleetBoard.fromJson(
          <String, dynamic>{'tasks': <dynamic>[]});
      expect(
          fleetResolveVerdict(
              statusCode: 404,
              refreshed: missingQ,
              questionId: 'Q1',
              refreshFresh: true),
          FleetResolveVerdict.failedRetry);
    });

    testWidgets('B-2 four-field stale dot rendered, staleFields complete',
        (tester) async {
      final FleetBoard good = FleetBoard.fromJson(boardJson(
        tasks: <Map<String, dynamic>>[
          taskJson('T-r', 'in_review'),
          taskJson('T-h', 'pending_handoff'),
        ],
      ));
      final Map<String, dynamic> json = boardJson(
        tasks: <Map<String, dynamic>>[
          taskJson('T-r', 'in_review'),
          taskJson('T-h', 'pending_handoff'),
        ],
      );
      json.remove('in_review');
      json.remove('pending_handoff');
      json['heartbeats'] = 'nope';
      json['action_cards'] = 42;
      final merged = mergeFleetBoard(good, FleetBoard.fromJson(json));
      expect(
          merged.staleFields,
          containsAll(<String>[
            'in_review',
            'pending_handoff',
            'heartbeats',
            'action_cards',
          ]));
      await tester.pumpWidget(wrapPane(
        merged.board,
        initialView: FleetBoardView.inProgress,
        staleFields: merged.staleFields,
        retainedFields: merged.retainedFields,
      ));
      // 待接手/待审徽标数字加 stale 点 (派生兜底)。
      expect(find.textContaining('待接手 1•'), findsOneWidget);
      expect(find.textContaining('等验收 1•'), findsOneWidget);
      // heartbeats 区与 action_cards 区 stale 点真渲染。
      expect(find.byKey(const ValueKey<String>('fleet-stale-heartbeats')),
          findsOneWidget);
      expect(find.textContaining('心跳数据没拉到最新•'), findsOneWidget);
      expect(find.byKey(const ValueKey<String>('fleet-stale-action-cards')),
          findsOneWidget);
      expect(find.textContaining('动作卡数据没拉到最新•'), findsOneWidget);
    });
  });
}
