import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/api_client.dart';
import 'package:octopus/core/auth_store.dart';
import 'package:octopus/core/models.dart';
import 'package:octopus/pages/home_workbench_page.dart';

typedef _Handler = Future<ResponseBody> Function(RequestOptions options);

class _Adapter implements HttpClientAdapter {
  _Adapter(this.handler);
  final _Handler handler;
  final List<RequestOptions> requests = <RequestOptions>[];

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) {
    requests.add(options);
    return handler(options);
  }

  @override
  void close({bool force = false}) {}
}

class _Store extends AuthStore {
  @override
  Future<String> readHubUrl() async => 'https://hub.example';
  @override
  Future<String?> readTenantKey() async => 'key-a';
}

ResponseBody _json(Object body, int status) {
  return ResponseBody.fromString(
    jsonEncode(body),
    status,
    headers: <String, List<String>>{
      Headers.contentTypeHeader: <String>[Headers.jsonContentType],
    },
  );
}

HomeTaskItem _item(String id, String view, String status) =>
    HomeTaskItem(taskId: id, title: id, view: view, status: status);

class _FakeHomeApi extends ApiClient {
  _FakeHomeApi() : super(authStore: AuthStore());

  final List<String> reviewed = <String>[];

  @override
  Future<List<HomeTaskItem>> listHomeTasks() async => <HomeTaskItem>[
        const HomeTaskItem(
          taskId: 't-need',
          title: '等你拍板的事',
          view: 'needs_me',
          status: 'blocked',
          reason: '卡住了, 等你处理',
          holder: 'xuse',
          progress: '证据一',
        ),
        const HomeTaskItem(
          taskId: 't-doing',
          title: '正在做的事',
          view: 'active',
          status: 'in_progress',
          reason: 'xuse在做',
          holder: 'xuse',
          progress: '进展一',
        ),
        const HomeTaskItem(
          taskId: 't-review',
          title: '等验收的事',
          view: 'needs_me',
          status: 'in_review',
          reason: '等你验收',
          holder: 'xuse',
          progress: '交付链接',
          version: 3,
        ),
        const HomeTaskItem(
          taskId: 't-done',
          title: '已完成的事',
          view: 'done',
          status: 'done',
        ),
      ];

  @override
  Future<List<Agent>> listAgents() async => <Agent>[
        const Agent(
          agentId: 'muse',
          name: 'muse',
          role: '总协调',
          presenceState: 'online',
        ),
      ];

  @override
  Future<HomeTaskItem> reviewHomeTask({
    required String taskId,
    required bool accepted,
    required String idempotencyKey,
    String reason = '',
    int? version,
  }) async {
    reviewed.add('$taskId:$accepted:$reason:$version');
    return _item(taskId, 'active', 'open');
  }
}

void main() {
  test(
      'partition: in_review only in review column, done hidden, '
      'dedupe by task id', () {
    final Map<String, List<HomeTaskItem>> cols = partitionHomeTasks(
      <HomeTaskItem>[
        _item('a', 'needs_me', 'in_review'),
        _item('a', 'active', 'in_progress'),
        _item('b', 'needs_me', 'blocked'),
        _item('c', 'active', 'in_progress'),
        _item('d', 'done', 'done'),
        _item('e', 'active', 'in_review'),
        _item('f', 'unknown', 'bogus'),
        _item('g', 'active', ''),
      ],
    );
    // 状态真实性: 未知不塞进行中, 单独分区。
    expect(cols['unknown']!.map((HomeTaskItem i) => i.taskId), <String>[
      'f',
      'g',
    ]);
    expect(cols['review']!.map((HomeTaskItem i) => i.taskId), <String>[
      'a',
      'e',
    ]);
    expect(cols['needs_me']!.map((HomeTaskItem i) => i.taskId), <String>['b']);
    expect(cols['active']!.map((HomeTaskItem i) => i.taskId), <String>['c']);
  });

  test('card labels never blank or raw status', () {
    const HomeTaskItem bare = HomeTaskItem(taskId: 'x');
    expect(bare.holderLabel, isNotEmpty);
    expect(bare.evidenceLabel, isNotEmpty);
    expect(bare.statusLabel, isNotEmpty);
    expect(bare.statusLabel, isNot(contains('in_progress')));
    // 裸卡无报告: 显未知, 不默认进行中; 时间未知明说。
    expect(bare.view, 'unknown');
    expect(bare.statusLabel, contains('未知'));
    expect(bare.truthTimeLabel, contains('未知'));
  });

  test('dispatch/review carry Idempotency-Key and If-Match', () async {
    final _Adapter adapter = _Adapter((RequestOptions o) async {
      return _json(<String, dynamic>{
        'task_id': 'home-1',
        'title': 't',
        'view': 'active',
        'status': 'open',
        'version': 1,
      }, o.path.endsWith('/review') ? 200 : 201);
    });
    final ApiClient c = ApiClient(
      authStore: _Store(),
      dio: Dio()..httpClientAdapter = adapter,
      retryDelays: const <Duration>[Duration.zero],
    );
    await c.dispatchHomeTask(text: '做事', idempotencyKey: 'k1');
    expect(adapter.requests.last.path, '/home/tasks');
    expect(adapter.requests.last.headers['Idempotency-Key'], 'k1');
    await c.reviewHomeTask(
      taskId: 'home-1',
      accepted: false,
      reason: '不行',
      version: 3,
      idempotencyKey: 'k2',
    );
    expect(adapter.requests.last.path, '/home/tasks/home-1/review');
    expect(adapter.requests.last.headers['Idempotency-Key'], 'k2');
    expect(adapter.requests.last.headers['If-Match'], '3');
  });

  test('422 missing[] checklist codes become plain labels', () async {
    final _Adapter adapter = _Adapter((RequestOptions o) async {
      return _json(<String, dynamic>{
        'detail': <String, dynamic>{
          'code': 'IN_REVIEW_DELIVERABLE_REQUIRED',
          'missing': <String>[
            'IN_REVIEW_DELIVERABLE_REQUIRED',
            'IN_REVIEW_HEAD_REQUIRED',
          ],
        },
      }, 422);
    });
    final ApiClient c = ApiClient(
      authStore: _Store(),
      dio: Dio()..httpClientAdapter = adapter,
      retryDelays: const <Duration>[Duration.zero],
    );
    try {
      await c.reviewHomeTask(
        taskId: 'home-1',
        accepted: true,
        idempotencyKey: 'k',
      );
      fail('should throw');
    } catch (e) {
      expect(e.toString(), contains('交付物证据还没交'));
      expect(e.toString(), contains('交付版本'));
    }
  });

  testWidgets(
      'home page: dispatch top, three columns, '
      'return requires reason', (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1600, 1000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final _FakeHomeApi api = _FakeHomeApi();
    await tester.pumpWidget(
      ProviderScope(
        overrides: <Override>[apiClientProvider.overrideWithValue(api)],
        child: const MaterialApp(home: Scaffold(body: HomeWorkbenchPage())),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('home-dispatch-input')), findsOneWidget);
    expect(find.byKey(const Key('home-col-needs_me')), findsOneWidget);
    expect(find.byKey(const Key('home-col-active')), findsOneWidget);
    expect(find.byKey(const Key('home-col-review')), findsOneWidget);
    expect(find.text('等你拍板的事'), findsOneWidget);
    expect(find.text('正在做的事'), findsOneWidget);
    expect(find.text('等验收的事'), findsOneWidget);
    // done 不上首页三列。
    expect(find.text('已完成的事'), findsNothing);
    // 默认总协调。
    expect(find.textContaining('总协调 (默认)'), findsWidgets);

    // 退回空原因拦截, 不调接口。
    await tester.tap(find.byKey(const Key('home-return-t-review')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('home-return-submit')));
    await tester.pumpAndSettle();
    expect(find.text('退回必须写清原因'), findsWidgets);
    expect(api.reviewed, isEmpty);

    await tester.enterText(find.byKey(const Key('home-return-reason')), '证据不对');
    await tester.tap(find.byKey(const Key('home-return-submit')));
    await tester.pumpAndSettle();
    expect(api.reviewed, <String>['t-review:false:证据不对:3']);
  });
}
