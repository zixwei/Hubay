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
          reviewer: 'wuse',
          conclusionHead: 'abc123def456789',
          checklistMissing: <String>[],
        ),
        const HomeTaskItem(
          taskId: 't-review-missing',
          title: '清单没齐的事',
          view: 'needs_me',
          status: 'in_review',
          reason: '等你验收',
          holder: 'xuse',
          version: 1,
          checklistMissing: <String>['IN_REVIEW_DELIVERABLE_REQUIRED'],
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
  Future<HomeTaskDetail> getHomeTaskDetail(String taskId) async =>
      HomeTaskDetail(
        item: _item(taskId, 'needs_me', 'in_review'),
        deliverables: const <String>['pr-link'],
        criteria: const <String>['按要求完成 (CI 绿)'],
        attempts: const <String>['t-review#1 · xuse · delivered'],
      );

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

class _StaleHomeApi extends ApiClient {
  _StaleHomeApi() : super(authStore: AuthStore());

  bool failTasks = false;
  bool failAgents = false;

  @override
  Future<List<HomeTaskItem>> listHomeTasks() async {
    if (failTasks) throw Exception('boom');
    return <HomeTaskItem>[
      HomeTaskItem(
        taskId: 't-stale',
        title: '旧报告的卡',
        view: 'active',
        status: 'in_progress',
        reason: 'xuse在做',
        holder: 'xuse',
        truthFreshness: 'stale',
        truthAsOf: DateTime.utc(2026, 12, 29, 18, 0),
      ),
      const HomeTaskItem(
        taskId: 't-fresh',
        title: '新报告的卡',
        view: 'active',
        status: 'in_progress',
        reason: 'xuse在做',
        holder: 'xuse',
        truthFreshness: 'reported',
      ),
    ];
  }

  @override
  Future<List<Agent>> listAgents() async {
    if (failAgents) throw Exception('boom');
    return <Agent>[
      const Agent(
        agentId: 'muse',
        name: 'muse',
        role: '总协调',
        presenceState: 'online',
      ),
    ];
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

    // 验收区: 清单没齐一键通过禁用, 缺项明说, 退回仍可用;
    // 清单齐全的卡可通过, 验收人/交付版本上卡。
    final FilledButton missingAccept = tester.widget<FilledButton>(
        find.byKey(const Key('home-accept-t-review-missing')));
    expect(missingAccept.onPressed, isNull);
    expect(find.byKey(const Key('home-checklist-missing-t-review-missing')),
        findsOneWidget);
    expect(find.textContaining('交付物证据还没交'), findsWidgets);
    final OutlinedButton missingReturn = tester.widget<OutlinedButton>(
        find.byKey(const Key('home-return-t-review-missing')));
    expect(missingReturn.onPressed, isNotNull);
    final FilledButton okAccept = tester
        .widget<FilledButton>(find.byKey(const Key('home-accept-t-review')));
    expect(okAccept.onPressed, isNotNull);
    expect(find.textContaining('验收人 wuse'), findsWidgets);
    expect(find.textContaining('abc123def456'), findsWidgets);

    // 点开看证据: 详情弹窗显交付物/标准/尝试。
    await tester.tap(find.byKey(const Key('home-detail-open-t-review')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('home-detail-t-review')), findsOneWidget);
    expect(find.textContaining('pr-link'), findsWidgets);
    expect(find.textContaining('按要求完成'), findsWidgets);
  });

  test('checklist parse: absent=unknown, bad shapes skipped', () {
    final HomeTaskItem absent = HomeTaskItem.fromJson(
        <String, dynamic>{'task_id': 'a', 'status': 'in_review'});
    expect(absent.checklistKnown, isFalse);
    expect(absent.canAccept, isFalse);
    final HomeTaskItem bad = HomeTaskItem.fromJson(<String, dynamic>{
      'task_id': 'b',
      'checklist_missing': <Object?>[' IN_REVIEW_HEAD_REQUIRED ', 3, ''],
    });
    expect(bad.checklistMissing, <String>['IN_REVIEW_HEAD_REQUIRED']);
    final HomeTaskDetail detail = HomeTaskDetail.fromJson(<String, dynamic>{
      'task_id': 'c',
      'deliverables': <Object?>['x', 1],
      'acceptance_criteria': <Object?>[
        <String, dynamic>{'text': 't', 'check': 'c'},
        'bad',
      ],
      'attempts': 'nope',
    });
    expect(detail.deliverables, <String>['x']);
    expect(detail.criteria, contains('t (c)'));
    expect(detail.attempts, isEmpty);
  });

  test('truthLabel: stale says expired, missing envelope unknown', () {
    final HomeTaskItem stale = HomeTaskItem(
      taskId: 's',
      truthFreshness: 'stale',
      truthAsOf: DateTime.utc(2026, 12, 29, 18, 0),
    );
    expect(stale.isStale, isTrue);
    expect(stale.truthLabel, contains('状态已过期'));
    expect(stale.truthLabel, contains('截至'));
    const HomeTaskItem bare = HomeTaskItem(taskId: 'b');
    expect(bare.isTruthUnknown, isTrue);
    expect(bare.truthLabel, contains('状态未知'));
    final HomeTaskItem fresh = HomeTaskItem(
      taskId: 'f',
      truthFreshness: 'reported',
      truthAsOf: DateTime.utc(2026, 12, 29, 18, 0),
    );
    expect(fresh.truthLabel, contains('截至'));
    expect(fresh.truthLabel, isNot(contains('过期')));
  });

  testWidgets(
      'stale card labelled; refresh failure keeps last-good '
      'with banner, agents failure says unknown',
      (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1600, 1000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final _StaleHomeApi api = _StaleHomeApi();
    await tester.pumpWidget(
      ProviderScope(
        overrides: <Override>[apiClientProvider.overrideWithValue(api)],
        child: const MaterialApp(home: Scaffold(body: HomeWorkbenchPage())),
      ),
    );
    await tester.pumpAndSettle();
    // stale 卡明说过期+截至, 不当现行状态。
    expect(find.textContaining('状态已过期'), findsOneWidget);
    expect(find.byKey(const Key('home-stale-banner')), findsNothing);

    // 刷新失败: 旧列保留 + stale 横幅, 不整页报错。
    api.failTasks = true;
    await tester.tap(find.byKey(const Key('home-refresh')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('home-stale-banner')), findsOneWidget);
    expect(find.textContaining('显示的是上次数据'), findsOneWidget);
    expect(find.text('旧报告的卡'), findsOneWidget);
    expect(find.text('新报告的卡'), findsOneWidget);

    // 成员拉取失败: 明说过期, 不静默清空。
    api.failTasks = false;
    api.failAgents = true;
    await tester.tap(find.byKey(const Key('home-stale-retry')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('home-stale-banner')), findsNothing);
    expect(find.byKey(const Key('home-agents-unknown')), findsOneWidget);
    expect(find.textContaining('成员状态已过期'), findsOneWidget);
  });
}
