part of 'pages_smoke_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerPagesSmokeTestPart1() {
  testWidgets('AccountAvatar falls back to letter when image fails',
      (WidgetTester tester) async {
    await tester.pumpWidget(const MaterialApp(
      home: Scaffold(
        body: AccountAvatar(
          initial: 'Z',
          imageUrl: 'https://example.invalid/avatar.png',
        ),
      ),
    ));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('Z'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('AccountAvatar shows local cached bytes without network',
      (WidgetTester tester) async {
    // 1x1 透明 PNG。
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: AccountAvatar(initial: 'Z', imageBytes: base64Decode(
            'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8Xw8AAwMCAO+ip1sAAAAASUVORK5CYII=')),
      ),
    ));
    await tester.pump();
    expect(find.byType(Image), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('AgentsPage renders the agent list', (WidgetTester tester) async {
    _tallView(tester);
    await tester.pumpWidget(_wrap(const AgentsPage(), _FakeApiClient()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    // 默认自动打开首屏会话, 避免中间主版面空置。
    expect(find.text('点左侧成员打开会话'), findsNothing);
    expect(find.textContaining('Alice Agent'), findsAtLeastNWidgets(1));
    // 重建后的成员行只显示名字、角色与四态状态, 不再显示原始 agentId / status /
    // presence / 能力数 (§4.1 四态: Active 且无进行中任务、无待批准 = 空闲)。
    expect(find.textContaining('角色未知'), findsAtLeastNWidgets(1));
    expect(find.text('空闲'), findsAtLeastNWidgets(1));
    // 点击行依然保持打开该成员的会话面板, 显示当前 submitted 任务与消息。
    await tester.tap(find.text('Alice Agent').first);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('当前任务: 测试任务 · 已派发 · 等 agent 接'), findsOneWidget);
    expect(find.textContaining('做这件事'), findsOneWidget);
  });

  testWidgets('PR #415 B1: 项目外已连接成员打开后切项目/刷新不关面板',
      (WidgetTester tester) async {
    _tallView(tester);
    await tester.pumpWidget(
        _wrap(const AgentsPage(), _ProjectOutsideConnectedFakeApiClient()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    await tester.tap(find.text('Alice Agent').first);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('当前任务: 测试任务 · 已派发 · 等 agent 接'), findsOneWidget);
    // 切到 alice 不在成员名单的项目: _ensureDefaultSelection 不得踢掉
    // 已连接成员的已打开会话 (刷新走同一函数)。
    await tester.tap(find.byKey(const Key('project-pill-p1')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('当前任务: 测试任务 · 已派发 · 等 agent 接'), findsOneWidget);
    expect(find.textContaining('Alice Agent'), findsAtLeastNWidgets(1));
  });

  testWidgets('AgentsPage 主聊卡片右键出成员菜单 (#bs6lfl)',
      (WidgetTester tester) async {
    _tallView(tester);
    await tester.pumpWidget(
      ProviderScope(
        overrides: <Override>[
          apiClientProvider.overrideWithValue(_FakeApiClient()),
          vendorStoreProvider.overrideWithValue(_MainAliceVendorStore()),
        ],
        child: const MaterialApp(home: Scaffold(body: AgentsPage())),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    // 主聊卡片在列表顶部, 第一个 Alice Agent 即主聊槽位; 右键应出与
    // 下方 agent 卡片一致的成员菜单。
    await tester.tap(find.text('Alice Agent').first,
        buttons: kSecondaryButton);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('编辑成员'), findsOneWidget);
    expect(find.text('设为主聊'), findsOneWidget);
    expect(find.text('唤醒方式'), findsOneWidget);
    expect(find.text('标为未读'), findsOneWidget);
  });

  testWidgets('AgentsPage 可连接的 agent 入口: 列出各家, 点开指引可添加成员',
      (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1280, 1000);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(_wrap(const AgentsPage(), _FakeApiClient()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    // 已连接成员照常成员行; 可连接的 agent 默认收起只留入口
    // (主人 2026-12-22), 点开才列各家, 只显示产品名不带公司名。
    expect(find.textContaining('Alice Agent'), findsAtLeastNWidgets(1));
    expect(find.textContaining('可连接的 agent ('), findsOneWidget);
    expect(find.text('Gemini'), findsNothing);
    await tester.tap(
        find.byKey(const ValueKey<String>('connectable-agents-entry')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    for (final String label in <String>[
      'Gemini',
      'Antigravity',
      'Manus',
      'Cue',
      'Grok',
      'Grok Bot',
      'Cursor',
      'Perplexity',
      'Claude',
    ]) {
      await tester.scrollUntilVisible(find.text(label), 120,
          scrollable: find.byType(Scrollable).first);
      expect(find.text(label), findsOneWidget, reason: label);
    }
    expect(find.text('Gemini · Google'), findsNothing);
    expect(find.text('Grok · xAI'), findsNothing);
    // 点开 Gemini 指引: 本体未支持如实标注, 无 API 密钥填入口。
    await tester.scrollUntilVisible(find.text('Gemini'), -120,
        scrollable: find.byType(Scrollable).first);
    await tester.tap(find.text('Gemini'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('连接 Gemini'), findsOneWidget);
    expect(find.textContaining('本体未支持'), findsWidgets);
    expect(find.text('Gemini API 密钥 (可选, 模型能力)'), findsNothing);
    expect(find.text('校验并保存密钥'), findsNothing);
    // 本体未支持: 指引里没有添加成员入口, 不生成连接码 (真机回归)。
    expect(find.widgetWithText(FilledButton, '添加成员'), findsNothing);
    expect(find.textContaining('不生成连接码'), findsWidgets);
    await tester.tap(find.widgetWithText(TextButton, '关闭'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('连接 Gemini'), findsNothing);
    // Perplexity 指引同口径: 本体未支持, 无添加成员/连接码入口。
    await tester.scrollUntilVisible(find.text('Perplexity'), 120,
        scrollable: find.byType(Scrollable).first);
    await tester.tap(find.text('Perplexity'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('连接 Perplexity'), findsOneWidget);
    expect(find.textContaining('本体未支持'), findsWidgets);
    expect(find.widgetWithText(FilledButton, '添加成员'), findsNothing);
    expect(find.textContaining('不生成连接码'), findsWidgets);
    await tester.tap(find.widgetWithText(TextButton, '关闭'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('连接 Perplexity'), findsNothing);
  });

  testWidgets('AgentsPage seed-only shows empty state, no fake members',
      (WidgetTester tester) async {
    _tallView(tester);
    final semantics = tester.ensureSemantics();
    await tester
        .pumpWidget(_wrap(const AgentsPage(), _SeedOnlyFakeApiClient()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    // 种子不冒充成员, 计数为 0, 大圆说未连接, 有添加成员入口。
    expect(find.text('console'), findsNothing);
    expect(find.text('orchestrator'), findsNothing);
    expect(find.text('worker'), findsNothing);
    expect(find.text('muse'), findsNothing);
    expect(find.text('未注册'), findsNothing);
    // 主聊名走 TextEffect 逐字渲染, 整词在 Semantics label 上。
    expect(find.bySemanticsLabel(RegExp('未连接')), findsWidgets);
    expect(find.text('还没有连接 agent'), findsNWidgets(2));
    expect(find.text('0 运行中 · 0 空闲 · 0 等批准 · 0 离线 · 0 未知'), findsOneWidget);
    expect(find.text('添加成员'), findsOneWidget);
    semantics.dispose();
  });

  testWidgets('连接 agent: 中文名自动生成 agent_id, 请求不带空 endpoint',
      (WidgetTester tester) async {
    _tallView(tester);
    final _ConnectFakeApiClient client = _ConnectFakeApiClient();
    await tester.pumpWidget(
      ProviderScope(
        overrides: <Override>[
          apiClientProvider.overrideWithValue(client),
          vendorStoreProvider.overrideWithValue(_FakeVendorStore()),
        ],
        child: const MaterialApp(home: Scaffold(body: AgentsPage())),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    await tester.tap(find.text('添加成员'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('连接 agent'), findsOneWidget);
    expect(find.text('注册成员'), findsNothing);
    // 连接表单不选角色也不选厂商: agent 连上后自报产品。
    expect(find.text('角色'), findsNothing);
    expect(find.text('厂商'), findsNothing);
    expect(find.textContaining('自报产品'), findsOneWidget);
    await tester.enterText(find.byType(TextField).last, '测试');
    await tester.pump();
    // 中文名预览自动生成 agent-<短码>, 不再提示需含字母数字。
    expect(find.textContaining('agent_id: agent-'), findsOneWidget);
    await tester.tap(find.widgetWithText(FilledButton, '创建成员并生成连接码'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(client.lastPostPath, '/agents');
    expect(client.lastPostBody!['name'], '测试');
    expect(client.lastPostBody!['agent_id'], startsWith('agent-'));
    // 回归: 此前传 endpoint: '' 被 Hub min_length=1 拦下报英文 422。
    expect(client.lastPostBody!.containsKey('endpoint'), isFalse);
    expect(find.textContaining('String should have'), findsNothing);
  });

  testWidgets('连接 agent: 种子名本地拦截, 给中文改名提示不发请求',
      (WidgetTester tester) async {
    _tallView(tester);
    final _ConnectFakeApiClient client = _ConnectFakeApiClient();
    await tester.pumpWidget(
      ProviderScope(
        overrides: <Override>[
          apiClientProvider.overrideWithValue(client),
          vendorStoreProvider.overrideWithValue(_FakeVendorStore()),
        ],
        child: const MaterialApp(home: Scaffold(body: AgentsPage())),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    await tester.tap(find.text('添加成员'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await tester.enterText(find.byType(TextField).last, 'Worker');
    await tester.pump();
    await tester.tap(find.widgetWithText(FilledButton, '创建成员并生成连接码'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('这个名字是系统预留的, 换个名字再连接'), findsOneWidget);
    expect(find.textContaining('already registered'), findsNothing);
    expect(client.lastPostPath, isNull);
  });

  testWidgets('设置页连接码弹窗: 空名与本体未支持名字都堵, 合法名字放行',
      (WidgetTester tester) async {
    String? result;
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: Builder(
          builder: (BuildContext context) => FilledButton(
            onPressed: () async {
              result = await showDialog<String>(
                context: context,
                builder: (_) => const ConnectCodeNameDialog(hint: 'hint'),
              );
            },
            child: const Text('open'),
          ),
        ),
      ),
    ));
    await tester.tap(find.text('open'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    // 空名: 必填提示, 弹窗不关 (堵空名自报)。
    await tester.tap(find.widgetWithText(FilledButton, '生成'));
    await tester.pump();
    expect(find.text('请填写成员名称'), findsOneWidget);
    expect(find.text('连接 agent'), findsOneWidget);
    expect(result, isNull);
    // Gemini / Perplexity: 不支持说明, 弹窗不关。
    for (final String blockedName in <String>['Gemini', 'Perplexity AI']) {
      await tester.enterText(find.byType(TextField), blockedName);
      await tester.pump();
      await tester.tap(find.widgetWithText(FilledButton, '生成'));
      await tester.pump();
      expect(find.text('本体未支持: 这里不建成员档案、不生成连接码'),
          findsOneWidget, reason: blockedName);
      expect(find.text('连接 agent'), findsOneWidget);
      expect(result, isNull);
    }
    // 合法名字放行并返回。
    await tester.enterText(find.byType(TextField), 'xuse');
    await tester.pump();
    await tester.tap(find.widgetWithText(FilledButton, '生成'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(result, 'xuse');
    expect(find.text('连接 agent'), findsNothing);
  });

  // muse 2026-12-27 定版: 不能操作的待审不进权限页, 本体未支持
  // 成员生成不了连接码, 整卡隐藏不计数, 更不发码。
  testWidgets('批准页待接入本体未支持成员: 隐藏不显示不发码',
      (WidgetTester tester) async {
    _tallView(tester);
    final _PendingUnsupportedFakeApiClient client =
        _PendingUnsupportedFakeApiClient();
    await tester.pumpWidget(_wrap(const ApprovalsPage(), client));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.textContaining('成员准入 · Gemini'), findsNothing);
    expect(find.textContaining('成员准入 · Perplexity'), findsNothing);
    expect(find.textContaining('本体未支持: 这里不建成员档案'),
        findsNothing);
    expect(find.widgetWithText(FilledButton, '生成连接码'), findsNothing);
    expect(client.connectCodeCalls, 0);
  });

  testWidgets('AgentsPage hides seeds when a real member exists',
      (WidgetTester tester) async {
    _tallView(tester);
    await tester
        .pumpWidget(_wrap(const AgentsPage(), _SeedPlusMemberFakeApiClient()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.textContaining('Alice Agent'), findsAtLeastNWidgets(1));
    expect(find.text('console'), findsNothing);
    expect(find.text('orchestrator'), findsNothing);
    expect(find.text('worker'), findsNothing);
    expect(find.text('0 运行中 · 0 空闲 · 0 等批准 · 0 离线 · 1 未知'), findsOneWidget);
    // 添加成员入口不丢 (底部行)。
    expect(find.text('添加成员'), findsOneWidget);
    // muse 2026-12-26 两行头: 计数+排序下拉同一行, 搜索+只看
    // 未读同一行, 无三段式; 主卡紧凑同高保留置顶标记。
    expect(find.byType(SegmentedButton<AgentSortMode>), findsNothing);
    final double countDy =
        tester.getCenter(find.byKey(const Key('agent-count-summary'))).dy;
    final double sortDy =
        tester.getCenter(find.byKey(const Key('agent-sort-dropdown'))).dy;
    expect((sortDy - countDy).abs(), lessThan(20));
    final double searchDy =
        tester.getCenter(find.byKey(const Key('agent-search-field'))).dy;
    final double chipDy =
        tester.getCenter(find.byKey(const Key('only-unread-chip'))).dy;
    expect(searchDy, lessThan(countDy)); // search pinned top above coordinator/count
    // 主人 2026-12-29 定版: 搜索框在项目行下面、主 agent 上面。
    final double projectDy =
        tester.getCenter(find.byKey(const Key('project-pill-all'))).dy;
    final double mainDy =
        tester.getCenter(find.byKey(const Key('main-slot-card'))).dy;
    expect(searchDy, greaterThan(projectDy));
    expect(searchDy, lessThan(mainDy));
    expect((chipDy - searchDy).abs(), lessThan(24));
    expect(find.byKey(const Key('main-slot-pin')), findsOneWidget);
    expect(
      tester.getSize(find.byKey(const Key('main-slot-card'))).height,
      lessThanOrEqualTo(58),
    );
  });

}
