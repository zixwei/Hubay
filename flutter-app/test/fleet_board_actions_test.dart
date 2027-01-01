import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/fleet_board_views.dart';
import 'package:octopus/core/models.dart';
import 'package:octopus/widgets/fleet_board_pane.dart';

final DateTime kNow = DateTime.utc(2026, 12, 27, 12);

FleetBoard boardOf(List<FleetTask> tasks,
        {List<String> claimable = const <String>[],
        List<FleetPresenceEntry> core = const <FleetPresenceEntry>[],
        int? namedOpen}) =>
    FleetBoard(
      tasks: tasks,
      claimable: claimable,
      presenceCore: core,
      namedAcksOpen: namedOpen,
    );

Widget wrap(FleetBoard board,
    {FleetBoardView? view,
    FleetTaskActionCallback? onTaskAction,
    FleetBulkTaskActionCallback? onBulk,
    Future<void> Function(FleetTaskDraft)? onCreate,
    Future<void> Function()? onRefresh,
    void Function(FleetPresenceEntry)? onOpenMember,
    Future<List<FleetNamedAck>> Function()? namedLoader,
    Future<void> Function(FleetNamedAck, String)? onVoidAck,
    Future<void> Function(FleetNamedAck)? onUrgeAck}) {
  return MaterialApp(
    home: Scaffold(
      body: FleetBoardPane(
        board: board,
        loaded: true,
        now: kNow,
        initialView: view,
        onTaskAction: onTaskAction,
        onBulkTaskAction: onBulk,
        onCreateTask: onCreate,
        onRefresh: onRefresh,
        onOpenMember: onOpenMember,
        namedAcksLoader: namedLoader,
        onVoidNamedAck: onVoidAck,
        onUrgeNamedAck: onUrgeAck,
      ),
    ),
  );
}

void main() {
  testWidgets('待领领取/待接手接受拒绝/进行中终止改派催办派发', (tester) async {
    tester.view.physicalSize = const Size(1400, 1000);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    final List<FleetTaskActionRequest> got = <FleetTaskActionRequest>[];
    final FleetBoard board = boardOf(
      <FleetTask>[
        const FleetTask(taskId: 'T-1', title: '待领卡', status: 'open'),
        const FleetTask(
            taskId: 'T-2',
            title: '接手卡',
            status: 'pending_handoff',
            assignee: 'wuse'),
        const FleetTask(
            taskId: 'T-3', title: '进行卡', status: 'in_progress', holder: 'xuse'),
      ],
      claimable: <String>['T-1'],
      core: <FleetPresenceEntry>[
        FleetPresenceEntry(agentId: 'muse', name: 'muse', state: 'idle', at: kNow),
      ],
    );
    await tester.pumpWidget(wrap(board, onTaskAction: (r) async => got.add(r)));
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const ValueKey<String>('fleet-act-claim-T-1')));
    await tester.pumpAndSettle();
    await tester
        .tap(find.byKey(const ValueKey<String>('fleet-act-acceptHandoff-T-2')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey<String>('fleet-act-urge-T-3')));
    await tester.pumpAndSettle();
    expect(got.map((r) => r.action), <FleetTaskAction>[
      FleetTaskAction.claim,
      FleetTaskAction.acceptHandoff,
      FleetTaskAction.urge,
    ]);

    // 拒绝接手走确认框。
    await tester
        .tap(find.byKey(const ValueKey<String>('fleet-act-rejectHandoff-T-2')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('确认'));
    await tester.pumpAndSettle();
    expect(got.last.action, FleetTaskAction.rejectHandoff);

    // 改派选成员。
    await tester
        .tap(find.byKey(const ValueKey<String>('fleet-act-reassign-T-3')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('muse').last);
    await tester.pumpAndSettle();
    expect(got.last.action, FleetTaskAction.reassign);
    expect(got.last.targetMember, 'muse');

    // 终止走确认框。
    await tester
        .tap(find.byKey(const ValueKey<String>('fleet-act-terminate-T-3')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('确认'));
    await tester.pumpAndSettle();
    expect(got.last.action, FleetTaskAction.terminate);
  });

  testWidgets('无通道时领取/删除禁用不假装; 搜筛排序刷新加卡片', (tester) async {
    tester.view.physicalSize = const Size(1400, 1000);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    int refreshed = 0;
    FleetTaskDraft? draft;
    final FleetBoard board = boardOf(
      <FleetTask>[
        const FleetTask(taskId: 'T-1', title: '苹果卡', status: 'open'),
        const FleetTask(taskId: 'T-2', title: '香蕉卡', status: 'open'),
      ],
      claimable: <String>['T-1', 'T-2'],
    );
    await tester.pumpWidget(wrap(board,
        view: FleetBoardView.claimable,
        onRefresh: () async => refreshed++,
        onCreate: (d) async => draft = d));
    await tester.pumpAndSettle();
    final OutlinedButton claimBtn = tester.widget(
        find.byKey(const ValueKey<String>('fleet-act-claim-T-1')));
    expect(claimBtn.onPressed, isNull);
    final OutlinedButton delBtn = tester.widget(
        find.byKey(const ValueKey<String>('fleet-act-delete-T-1')));
    expect(delBtn.onPressed, isNull);

    await tester.enterText(
        find.byKey(const ValueKey<String>('fleet-search')), '香蕉');
    await tester.pumpAndSettle();
    expect(find.text('香蕉卡'), findsOneWidget);
    expect(find.text('苹果卡'), findsNothing);
    await tester.enterText(
        find.byKey(const ValueKey<String>('fleet-search')), '');
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const ValueKey<String>('fleet-refresh')));
    await tester.pumpAndSettle();
    expect(refreshed, 1);

    await tester.tap(find.byKey(const ValueKey<String>('fleet-new-card')));
    await tester.pumpAndSettle();
    await tester.enterText(find.widgetWithText(TextField, '标题'), '新卡标题');
    await tester.tap(find.text('建卡'));
    await tester.pumpAndSettle();
    expect(draft?.title, '新卡标题');
  });

  testWidgets('批量完成/取消/改派/催办 (muse 定版)', (tester) async {
    tester.view.physicalSize = const Size(1400, 1000);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    final List<String> calls = <String>[];
    final FleetBoard board = boardOf(<FleetTask>[
      const FleetTask(taskId: 'T-1', title: '甲', status: 'in_progress'),
      const FleetTask(taskId: 'T-2', title: '乙', status: 'in_progress'),
    ]);
    await tester.pumpWidget(wrap(board,
        view: FleetBoardView.inProgress,
        onBulk: (action, tasks, {targetMember, reason}) async =>
            calls.add('${action.name}:${tasks.length}:$targetMember')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey<String>('fleet-select-toggle')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey<String>('fleet-select-T-1')));
    await tester.tap(find.byKey(const ValueKey<String>('fleet-select-T-2')));
    await tester.pumpAndSettle();
    expect(find.text('已选 2 张'), findsOneWidget);

    await tester.tap(find.byKey(const ValueKey<String>('fleet-bulk-urge')));
    await tester.pumpAndSettle();
    // 批量成功后选择清空, 重新勾选再批量完成。
    await tester.tap(find.byKey(const ValueKey<String>('fleet-select-T-1')));
    await tester.tap(find.byKey(const ValueKey<String>('fleet-select-T-2')));
    await tester.pumpAndSettle();
    await tester
        .tap(find.byKey(const ValueKey<String>('fleet-bulk-complete')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('确认'));
    await tester.pumpAndSettle();
    expect(calls, <String>['urge:2:null', 'complete:2:null']);
  });

  testWidgets('在场chip回调/已完成可点详情恢复禁用/未回chip催办作废点名详情',
      (tester) async {
    tester.view.physicalSize = const Size(1400, 1000);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    String? openedMember;
    String? voided;
    String? urged;
    final FleetBoard board = boardOf(
      <FleetTask>[
        const FleetTask(taskId: 'T-9', title: '完成卡', status: 'done'),
      ],
      core: <FleetPresenceEntry>[
        FleetPresenceEntry(agentId: 'wuse', name: 'wuse', state: 'working', at: kNow),
      ],
      namedOpen: 1,
    );
    await tester.pumpWidget(wrap(board,
        onOpenMember: (e) => openedMember = e.agentId,
        namedLoader: () async => <FleetNamedAck>[
              FleetNamedAck(
                  namedFor: 'wuse',
                  sender: 'muse',
                  channel: 'hub',
                  messageRef: 'm1',
                  state: 'open',
                  createdAt: kNow),
            ],
        onVoidAck: (ack, reason) async => voided = ack.namedFor,
        onUrgeAck: (ack) async => urged = ack.namedFor));
    await tester.pumpAndSettle();

    await tester.tap(find.byKey(const ValueKey<String>('fleet-presence-wuse')));
    await tester.pumpAndSettle();
    expect(openedMember, 'wuse');

    // 已完成 chip -> 列表 -> 点详情, 恢复禁用。
    await tester.tap(find.text('已完成 1'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey<String>('fleet-terminal-T-9')));
    await tester.pumpAndSettle();
    expect(find.textContaining('舰队 T-9'), findsWidgets);
    final OutlinedButton restoreBtn = tester
        .widget(find.byKey(const ValueKey<String>('fleet-act-restore-T-9')));
    expect(restoreBtn.onPressed, isNull);
    await tester.tapAt(const Offset(10, 10));
    await tester.pumpAndSettle();
    await tester.tapAt(const Offset(10, 10));
    await tester.pumpAndSettle();

    // 未回 chip -> 清单 -> 催办 + 点名详情 + 作废。
    await tester
        .tap(find.byKey(const ValueKey<String>('fleet-named-acks-chip')));
    await tester.pumpAndSettle();
    expect(find.text('wuse 未回'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey<String>('fleet-ack-urge-wuse')));
    await tester.pumpAndSettle();
    expect(urged, 'wuse');
    await tester.tap(find.byKey(const ValueKey<String>('fleet-ack-m1-wuse')));
    await tester.pumpAndSettle();
    expect(find.textContaining('点名记录'), findsOneWidget);
    await tester.tap(find.text('关闭'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey<String>('fleet-ack-void-wuse')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('确认取消'));
    await tester.pumpAndSettle();
    expect(voided, 'wuse');
  });

  test('api_client fleet 动作方法齐全且无编造 DELETE', () {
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
    for (final String m in <String>[
      'claimFleetTask',
      'handoffFleetTask',
      'transitionFleetTask',
      'completeFleetTask',
      'amendFleetTask',
      'voidNamedAck',
      'ackNamedAck',
    ]) {
      expect(src.contains(m), isTrue, reason: m);
    }
    expect(src.contains("delete('/fleet"), isFalse);
  });
}
