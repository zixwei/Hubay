import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/api_client.dart';
import 'package:octopus/core/auth_store.dart';
import 'package:octopus/core/badge_refresh.dart';
import 'package:octopus/core/models.dart';
import 'package:octopus/widgets/nav_badge.dart';

// main.dart 已拆 part 文件: 源码形状断言读主文件 + 各 part 拼接
// (原序), 断言口径与拆分前一致。
String _mainSource() => <String>[
      'lib/main.dart',
      'lib/main_settings_page.dart',
      'lib/main_shell.dart',
      'lib/main_update.dart',
      'lib/main_settings_panel.dart',
      'lib/main_shell_ext1.dart',
      'lib/main_shell_ext2.dart',
      'lib/main_settings_panel_ext1.dart',
      'lib/main_settings_panel_ext2.dart',
    ].map((String p) => File(p).readAsStringSync()).join('\n');

// agents_page.dart 已拆 part 文件: 同上读主文件 + 各 part 拼接。
String _agentsSource() => <String>[
      'lib/pages/agents_page.dart',
      'lib/pages/agents_page_helpers.dart',
      'lib/pages/agents_page_state_data.dart',
      'lib/pages/agents_page_state_scope.dart',
      'lib/pages/agents_page_state_status.dart',
      'lib/pages/agents_page_state_ops.dart',
      'lib/pages/agents_page_state_menu.dart',
      'lib/pages/agents_page_state_build.dart',
      'lib/pages/agents_page_state_bars.dart',
      'lib/pages/agents_page_state_contacts.dart',
      'lib/pages/agents_page_dialogs.dart',
      'lib/pages/agents_page_dialogs_ext1.dart',
      'lib/pages/agents_page_conversation.dart',
      'lib/pages/agents_page_conversation_ext1.dart',
      'lib/pages/agents_page_conversation_ext2.dart',
    ].map((String p) => File(p).readAsStringSync()).join('\n');

void main() {
  group('navBadgeLabel', () {
    test('returns null for zero and negative counts', () {
      expect(navBadgeLabel(0), isNull);
      expect(navBadgeLabel(-1), isNull);
    });

    test('returns the number for small counts', () {
      expect(navBadgeLabel(1), '1');
      expect(navBadgeLabel(99), '99');
    });

    test('caps at 99+', () {
      expect(navBadgeLabel(100), '99+');
    });
  });

  group('activeTaskCount', () {
    TaskItem t(String id, String status, {DateTime? archivedAt}) => TaskItem(
          taskId: id,
          status: status,
          archivedAt: archivedAt,
        );

    test('counts submitted and working non-archived tasks', () {
      final tasks = [
        t('1', 'submitted'),
        t('2', 'working'),
        t('3', 'done'),
        t('4', 'submitted'),
      ];
      expect(activeTaskCount(tasks), 3);
    });

    test('ignores archived tasks', () {
      final tasks = [
        t('1', 'submitted', archivedAt: DateTime(2026)),
        t('2', 'working'),
      ];
      expect(activeTaskCount(tasks), 1);
    });

    test('returns zero for empty input', () {
      expect(activeTaskCount(const <TaskItem>[]), 0);
    });
  });

  group('unreadTotalCount', () {
    test('reads total from map', () {
      expect(unreadTotalCount({'total': 12}), 12);
    });

    test('returns 0 when total missing', () {
      expect(unreadTotalCount(<String, dynamic>{}), 0);
    });

    test('clamps negative totals to 0', () {
      expect(unreadTotalCount({'total': -5}), 0);
    });
  });

  group('badgeRefreshOnEvent (B1 trigger coverage)', () {
    test('covers agents-page unread source set incl approval/fleet', () {
      for (final String type in <String>[
        'agent.status.changed',
        'task.created',
        'task.status.changed',
        'approval.requested',
        'approval.decided',
        'group.message',
        'blackboard.posted',
        'fleet.decision_needed',
        'resync',
      ]) {
        expect(badgeRefreshOnEvent(type), isTrue, reason: type);
      }
    });

    test('rejects unrelated and near-miss types', () {
      for (final String type in <String>[
        '',
        'connector.connected',
        'budget.updated',
        'approval', // no dot: not a prefixed event
        'fleetx.decision_needed',
        'resync.done',
        'TASK.created',
      ]) {
        expect(badgeRefreshOnEvent(type), isFalse, reason: type);
      }
    });

    test('prefix list is the single source both shells consume', () {
      final String main = _mainSource();
      final String agents = _agentsSource();
      expect(main, contains('badgeRefreshOnEvent(event.type)'));
      expect(agents, contains('badgeRefreshOnEvent(event.type)'));
      // No hand-copied prefix list left in either shell to drift.
      expect(agents, isNot(contains("startsWith('fleet.')")));
      expect(main, isNot(contains("startsWith('blackboard.')")));
    });

    test('nav switch refreshes badges (local markRead/archive/delete)',
        () {
      final String main = _mainSource();
      // 自定义导航自绘入口: 点击走 _selectNav(pageIndex)。
      expect(main, contains('_selectNav(entry.pageIndex)'));
      final int start = main.indexOf('void _selectNav');
      expect(start, greaterThanOrEqualTo(0));
      final String body = main.substring(start, start + 900);
      expect(body, contains('_refreshBadges()'));
      expect(body, contains('_refreshApprovals()'));
    });
  });

  group('BadgeRefreshGate', () {
    test('only latest generation accepted (slow old response dropped)', () {
      final BadgeRefreshGate gate = BadgeRefreshGate();
      final int first = gate.begin();
      final int second = gate.begin();
      expect(gate.accept(first), isFalse);
      expect(gate.accept(second), isTrue);
      final int third = gate.begin();
      expect(gate.accept(second), isFalse);
      expect(gate.accept(third), isTrue);
    });
  });

  group('NavCountBadge', () {
    Future<void> pumpBadge(
      WidgetTester tester, {
      required int count,
      Brightness brightness = Brightness.light,
    }) async {
      await tester.pumpWidget(
        MaterialApp(
          theme: ThemeData(brightness: brightness),
          home: Scaffold(
            body: Center(
              child: NavCountBadge(
                count: count,
                child: const Icon(Icons.home),
              ),
            ),
          ),
        ),
      );
    }

    testWidgets('hides badge when count is 0', (tester) async {
      await pumpBadge(tester, count: 0);
      expect(find.text('0'), findsNothing);
      expect(find.byType(Badge), findsNothing);
    });

    testWidgets('shows count when positive', (tester) async {
      await pumpBadge(tester, count: 5);
      expect(find.text('5'), findsOneWidget);
    });

    testWidgets('caps display at 99+', (tester) async {
      await pumpBadge(tester, count: 150);
      expect(find.text('99+'), findsOneWidget);
    });

    testWidgets('uses red background in light mode', (tester) async {
      await pumpBadge(tester, count: 3, brightness: Brightness.light);
      final badge = tester.widget<Badge>(find.byType(Badge));
      expect(badge.backgroundColor, const Color(0xFFE5484D));
    });

    testWidgets('uses grey background in dark mode', (tester) async {
      await pumpBadge(tester, count: 3, brightness: Brightness.dark);
      final badge = tester.widget<Badge>(find.byType(Badge));
      expect(badge.backgroundColor, const Color(0xFF6B7280));
    });
  });

  group('B1-R2 same-page local actions refresh shell badges', () {
    test('signal notifies listeners, removal stops, thrower isolated', () {
      final BadgeRefreshSignal signal = BadgeRefreshSignal();
      int a = 0;
      int b = 0;
      void la() => a++;
      void lb() => b++;
      signal.addListener(la);
      signal.addListener(() => throw StateError('boom'));
      signal.addListener(lb);
      signal.request();
      expect(a, 1);
      expect(b, 1);
      expect(signal.requests, 1);
      signal.removeListener(la);
      signal.request();
      expect(a, 1);
      expect(b, 2);
    });

    test('shell listens to the shared signal and refreshes both counts',
        () {
      final String main = _mainSource();
      expect(
          main, contains('badgeRefreshSignal.addListener('
              '_onBadgeRefreshRequested)'));
      expect(
          main, contains('badgeRefreshSignal.removeListener('
              '_onBadgeRefreshRequested)'));
      final int start = main.indexOf('void _onBadgeRefreshRequested');
      expect(start, greaterThanOrEqualTo(0));
      final String body = main.substring(start, start + 400);
      expect(body, contains('_refreshBadges()'));
      expect(body, contains('_refreshApprovals()'));
    });

    // Variant matrix: every count-affecting local mutation, on
    // success, requests a shell badge refresh from the shared
    // ApiClient layer (same page, no nav switch, no SSE needed).
    test('each local mutation success requests badge refresh', () async {
      final ApiClient client = _badgeClient(fail: false);
      final Map<String, Future<void> Function()> actions =
          <String, Future<void> Function()>{
        'markRead': () => client.markRead('muse'),
        'markUnread': () => client.markUnread('muse'),
        'archive': () => client.archiveTask('t1'),
        'unarchive': () => client.archiveTask('t1', archived: false),
        'delete': () => client.deleteTask('t1'),
        'batchArchive': () => client.batchArchiveTasks(<String>['t1']),
        'batchUnarchive': () =>
            client.batchArchiveTasks(<String>['t1'], archived: false),
        'batchDelete': () => client.batchDeleteTasks(<String>['t1']),
        'createTask': () => client.createTask(<String, dynamic>{}),
        'setTaskStatus': () =>
            client.setTaskStatus('t1', <String, dynamic>{'status': 'done'}),
        'relayTask': () => client.relayTask('t1', <String, dynamic>{}),
        'createApproval': () => client.createApproval(<String, dynamic>{}),
        'approve': () => client.approveApproval('a1', ''),
        'deny': () => client.denyApproval('a1', ''),
      };
      for (final MapEntry<String, Future<void> Function()> e
          in actions.entries) {
        final int before = badgeRefreshSignal.requests;
        await e.value();
        expect(badgeRefreshSignal.requests, before + 1, reason: e.key);
      }
    });

    test('failed local mutation does not request badge refresh', () async {
      final ApiClient client = _badgeClient(fail: true);
      for (final Future<void> Function() action
          in <Future<void> Function()>[
        () => client.markRead('muse'),
        () => client.archiveTask('t1'),
        () => client.deleteTask('t1'),
        () => client.approveApproval('a1', ''),
      ]) {
        final int before = badgeRefreshSignal.requests;
        await expectLater(action(), throwsA(anything));
        expect(badgeRefreshSignal.requests, before);
      }
    });
  });
}

class _BadgeAdapter implements HttpClientAdapter {
  _BadgeAdapter({required this.fail});

  final bool fail;

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    if (fail) {
      throw DioException(
          requestOptions: options, type: DioExceptionType.connectionError);
    }
    return ResponseBody.fromString(
      jsonEncode(<String, dynamic>{'ok': true}),
      200,
      headers: <String, List<String>>{
        Headers.contentTypeHeader: <String>[Headers.jsonContentType],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}

class _BadgeAuthStore extends AuthStore {
  @override
  Future<String> readHubUrl() async => 'https://hub.example';

  @override
  Future<String?> readTenantKey() async => 'test-key';
}

ApiClient _badgeClient({required bool fail}) {
  final Dio dio = Dio()..httpClientAdapter = _BadgeAdapter(fail: fail);
  return ApiClient(
    authStore: _BadgeAuthStore(),
    dio: dio,
    retryDelays: const <Duration>[Duration.zero, Duration.zero],
  );
}
