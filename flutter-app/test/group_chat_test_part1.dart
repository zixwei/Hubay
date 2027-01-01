part of 'group_chat_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerGroupChatTestPart1() {
  testWidgets('"+" offers 添加成员 / 创建群聊, 添加成员 still opens connect dialog',
      (WidgetTester tester) async {
    // 可连接 agent 目录变高后底部行更靠下, 用高视口一屏看全。
    tester.view.physicalSize = const Size(1400, 3000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(_wrap(const AgentsPage(), _GroupFakeApiClient()));
    await _settle(tester);
    // 列表底部 "添加成员" 行是 ListView 懒加载: 有群聊时列表变长,
    // 该行在首屏外不会被构建; 先把成员列表往上拖一段让它建出来, 再开菜单断言。
    // 不用 scrollUntilVisible: 页内多个 Scrollable (搜索框里也有一个),
    // 默认取第一个会拖错地方; 直接拖成员列表本身 (探针验证过)。
    await tester.drag(find.byType(ListView).first, const Offset(0, -500));
    await _settle(tester);
    await _settle(tester);
    await tester.tap(find.byTooltip('添加成员 / 创建群聊'));
    await _settle(tester);
    expect(find.text('创建群聊'), findsOneWidget);
    // 菜单项 + 列表底部原有的 "添加成员" 行。
    expect(find.text('添加成员'), findsNWidgets(2));
    expect(find.text('创建 Agent'), findsNothing);
    await tester.tap(find.text('添加成员').last);
    await _settle(tester);
    expect(find.text('连接 agent'), findsOneWidget);
  });

  testWidgets('"+" → 创建群聊 opens the create dialog',
      (WidgetTester tester) async {
    await tester.pumpWidget(_wrap(const AgentsPage(), _GroupFakeApiClient()));
    await _settle(tester);
    await tester.tap(find.byTooltip('添加成员 / 创建群聊'));
    await _settle(tester);
    await tester.tap(find.text('创建群聊'));
    await _settle(tester);
    expect(find.text('群名 (可空)'), findsOneWidget);
  });

  testWidgets(
      'create dialog: no console / Pending / Suspended, 创建 disabled at 0',
      (WidgetTester tester) async {
    await tester.pumpWidget(_wrap(
        const CreateGroupChatDialog(agents: _agents), _GroupFakeApiClient()));
    await tester.pump();
    expect(find.text('ALICE'), findsOneWidget);
    expect(find.text('BOB'), findsOneWidget);
    expect(find.text('Console'), findsNothing);
    expect(find.text('PEND'), findsNothing);
    expect(find.text('SUS'), findsNothing);
    FilledButton button() =>
        tester.widget<FilledButton>(find.widgetWithText(FilledButton, '创建'));
    expect(button().onPressed, isNull);
    await tester.tap(find.text('ALICE').first);
    await tester.pump();
    expect(button().onPressed, isNotNull);
    await tester.tap(find.text('ALICE').first);
    await tester.pump();
    expect(button().onPressed, isNull);
  });

  testWidgets('群聊 section sits above 成员, pinned first',
      (WidgetTester tester) async {
    await tester.pumpWidget(_wrap(const AgentsPage(), _GroupFakeApiClient()));
    await _settle(tester);
    expect(find.text('群聊'), findsOneWidget);
    expect(find.text('成员'), findsOneWidget);
    double y(Finder f) => tester.getTopLeft(f).dy;
    expect(y(find.text('群聊')), lessThan(y(find.text('置顶群').first)));
    expect(y(find.text('置顶群').first), lessThan(y(find.text('普通群').first)));
    expect(y(find.text('普通群').first), lessThan(y(find.text('成员'))));
    expect(y(find.text('成员')), lessThan(y(find.text('ALICE').first)));
    expect(find.byTooltip('已置顶'), findsOneWidget);
  });

  testWidgets('right-click a group: 改名 / Unpin / 删除群聊',
      (WidgetTester tester) async {
    await tester.pumpWidget(_wrap(const AgentsPage(), _GroupFakeApiClient()));
    await _settle(tester);
    await tester.tap(find.text('置顶群').first,
        buttons: kSecondaryButton, kind: PointerDeviceKind.mouse);
    await _settle(tester);
    expect(find.text('改名'), findsOneWidget);
    expect(find.text('Unpin'), findsOneWidget);
    expect(find.text('删除群聊'), findsOneWidget);
  });

  testWidgets('long-press a group (touch) shows the same menu with Pin',
      (WidgetTester tester) async {
    await tester.pumpWidget(_wrap(const AgentsPage(), _GroupFakeApiClient()));
    await _settle(tester);
    await tester.longPress(find.text('普通群').first);
    await _settle(tester);
    expect(find.text('改名'), findsOneWidget);
    expect(find.text('Pin'), findsOneWidget);
    expect(find.text('删除群聊'), findsOneWidget);
  });

  testWidgets('group pane: timeline, "..." menu and 转交给… only for completed',
      (WidgetTester tester) async {
    await tester.pumpWidget(_wrap(const AgentsPage(), _GroupFakeApiClient()));
    await _settle(tester);
    await tester.tap(find.text('普通群').first);
    await _settle(tester);
    expect(find.text('大家好, 帮我看看'), findsOneWidget);
    expect(find.text('第一部分看完了'), findsOneWidget);
    expect(find.text('已投递未回复: BOB'), findsOneWidget);
    expect(find.textContaining('BOB 的任务失败: 宿主超时'), findsOneWidget);
    expect(find.text('将投递给 2 个成员'), findsOneWidget);

    await tester.tap(find.byTooltip('更多'));
    await _settle(tester);
    expect(find.text('群聊信息'), findsOneWidget);
    expect(find.text('删除群聊'), findsOneWidget);
    await tester.tapAt(const Offset(5, 5));
    await _settle(tester);

    PopupMenuItem<String> handoffItem() =>
        tester.widget<PopupMenuItem<String>>(find.ancestor(
            of: find.text('转交给…'),
            matching: find.byType(PopupMenuItem<String>)));
    await tester.tap(find.byTooltip('回复菜单').first); // ALICE: completed
    await _settle(tester);
    expect(handoffItem().enabled, isTrue);
    await tester.tapAt(const Offset(5, 5));
    await _settle(tester);
    await tester.tap(find.byTooltip('回复菜单').last); // BOB: working
    await _settle(tester);
    expect(handoffItem().enabled, isFalse);
  });

  testWidgets('group pane header: visible rename button renames in place',
      (WidgetTester tester) async {
    final _GroupFakeApiClient api = _GroupFakeApiClient();
    await tester.pumpWidget(_wrap(const AgentsPage(), api));
    await _settle(tester);
    await tester.tap(find.text('普通群').first);
    await _settle(tester);
    // 页头有可见改名入口, 不用右键左侧列表。
    expect(find.byKey(const Key('group-rename-button')), findsOneWidget);
    await tester.tap(find.byKey(const Key('group-rename-button')));
    await _settle(tester);
    await tester.enterText(
        find.descendant(
            of: find.byType(AlertDialog), matching: find.byType(TextField)),
        '新群名');
    await tester.tap(find.widgetWithText(FilledButton, '保存'));
    await _settle(tester);
    expect(api.renameCalls, <(String, String)>[('gc-2', '新群名')]);
    // 页头标题本地立即更新, 不等列表刷新 / SSE。
    final Text header =
        tester.widget<Text>(find.byKey(const Key('group-header-name')));
    expect(header.data, '新群名');
  });

  // B-LOCAL-STALE (修法 (a) 追平清除): 本地改名后, 外层推回同新名但成员
  // 已变的 widget.chat 时, 本地整对象遮蔽必须作废; 否则页头成员行与
  // @ 候选冻结在改名那一刻的成员面。删掉追平清除子句本例须红:
  // 页头仍是 2 个成员 ALICE、BOB, @ 候选里没有 CAROL / DAVE。
  testWidgets(
      'rename then outer pushes same new name with changed members: '
      'header row and @ candidates follow the pushed members',
      (WidgetTester tester) async {
    final _GroupFakeApiClient api = _GroupFakeApiClient();
    Widget pane(GroupChat chat) => _wrap(
          GroupChatPane(
            chat: chat,
            agents: _agents,
            vendorFor: (_) => null,
            refreshTick: 0,
            fallbackPolling: false,
            onChanged: () {},
            onDeleted: () {},
          ),
          api,
        );
    await tester.pumpWidget(pane(_normal));
    await _settle(tester);
    await tester.tap(find.byKey(const Key('group-rename-button')));
    await _settle(tester);
    await tester.enterText(
        find.descendant(
            of: find.byType(AlertDialog), matching: find.byType(TextField)),
        '新群名');
    await tester.tap(find.widgetWithText(FilledButton, '保存'));
    await _settle(tester);
    expect(api.renameCalls, <(String, String)>[('gc-2', '新群名')]);
    expect(tester.widget<Text>(find.byKey(const Key('group-header-name'))).data,
        '新群名');
    expect(find.text('2 个成员 · ALICE、BOB'), findsOneWidget);

    // 外层追平新名, 且成员已变: BOB 移出, CAROL / DAVE 加入。
    await tester.pumpWidget(pane(GroupChat(
      chatId: 'gc-2',
      name: '新群名',
      status: 'active',
      members: <GroupChatMember>[
        _member('alice', 'ALICE'),
        _member('carol', 'CAROL'),
        _member('dave', 'DAVE'),
      ],
    )));
    await _settle(tester);
    // 标题仍是新名, 页头成员行与投递人数反映推回的新成员面, 不冻结。
    expect(tester.widget<Text>(find.byKey(const Key('group-header-name'))).data,
        '新群名');
    expect(find.text('3 个成员 · ALICE、CAROL、DAVE'), findsOneWidget);
    expect(find.text('将投递给 3 个成员'), findsOneWidget);
    // @ 候选同样反映新成员面: 有 CAROL / DAVE, 没有已移出的 BOB。
    await tester.tap(find.byTooltip('@ 选成员'));
    await _settle(tester);
    expect(find.widgetWithText(SimpleDialogOption, 'CAROL'), findsOneWidget);
    expect(find.widgetWithText(SimpleDialogOption, 'DAVE'), findsOneWidget);
    expect(find.widgetWithText(SimpleDialogOption, 'BOB'), findsNothing);
  });

  // B-LOCAL-STALE 竞态例: 改名 A→B 后外层先推回改名前旧名对象,
  // 本地结果不清, 标题仍是本地新名, 不闪回旧名。
  testWidgets(
      'rename then outer first pushes pre-rename old-name chat: '
      'header keeps the local new name', (WidgetTester tester) async {
    final _GroupFakeApiClient api = _GroupFakeApiClient();
    Widget pane(GroupChat chat) => _wrap(
          GroupChatPane(
            chat: chat,
            agents: _agents,
            vendorFor: (_) => null,
            refreshTick: 0,
            fallbackPolling: false,
            onChanged: () {},
            onDeleted: () {},
          ),
          api,
        );
    await tester.pumpWidget(pane(_normal));
    await _settle(tester);
    await tester.tap(find.byKey(const Key('group-rename-button')));
    await _settle(tester);
    await tester.enterText(
        find.descendant(
            of: find.byType(AlertDialog), matching: find.byType(TextField)),
        '新群名');
    await tester.tap(find.widgetWithText(FilledButton, '保存'));
    await _settle(tester);
    expect(api.renameCalls, <(String, String)>[('gc-2', '新群名')]);

    // 外层还没追平, 先推回改名前旧名对象 (新实例, 名字仍是普通群)。
    await tester.pumpWidget(pane(GroupChat(
      chatId: 'gc-2',
      name: '普通群',
      status: 'active',
      members: <GroupChatMember>[
        _member('alice', 'ALICE'),
        _member('bob', 'BOB'),
      ],
    )));
    await _settle(tester);
    expect(tester.widget<Text>(find.byKey(const Key('group-header-name'))).data,
        '新群名');
  });

  testWidgets('group pane "..." menu offers 改名; cancel calls no API',
      (WidgetTester tester) async {
    final _GroupFakeApiClient api = _GroupFakeApiClient();
    await tester.pumpWidget(_wrap(const AgentsPage(), api));
    await _settle(tester);
    await tester.tap(find.text('普通群').first);
    await _settle(tester);
    await tester.tap(find.byTooltip('更多'));
    await _settle(tester);
    expect(find.byKey(const Key('group-menu-rename')), findsOneWidget);
    await tester.tap(find.byKey(const Key('group-menu-rename')));
    await _settle(tester);
    await tester.tap(find.widgetWithText(TextButton, '取消'));
    await _settle(tester);
    expect(api.renameCalls, isEmpty);
    final Text header =
        tester.widget<Text>(find.byKey(const Key('group-header-name')));
    expect(header.data, '普通群');
  });

  testWidgets(
      'info dialog: rename updates the dialog name; empty restores default',
      (WidgetTester tester) async {
    final _GroupFakeApiClient api = _GroupFakeApiClient();
    await tester.pumpWidget(_wrap(
      GroupChatInfoDialog(
          chat: _normal, agents: _agents, vendorFor: (_) => null),
      api,
    ));
    await _settle(tester);
    expect(find.byKey(const Key('group-info-rename-button')), findsOneWidget);
    await tester.tap(find.byKey(const Key('group-info-rename-button')));
    await _settle(tester);
    await tester.enterText(
        find.descendant(
            of: find.byType(AlertDialog).last,
            matching: find.byType(TextField)),
        '信息里改的名');
    await tester.tap(find.widgetWithText(FilledButton, '保存'));
    await _settle(tester);
    expect(api.renameCalls, <(String, String)>[('gc-2', '信息里改的名')]);
    final Text infoName =
        tester.widget<Text>(find.byKey(const Key('group-info-name')));
    expect(infoName.data, '信息里改的名');

    // 空名保存 = 恢复默认名, 照常调 API (后端同规则)。
    await tester.tap(find.byKey(const Key('group-info-rename-button')));
    await _settle(tester);
    await tester.enterText(
        find.descendant(
            of: find.byType(AlertDialog).last,
            matching: find.byType(TextField)),
        '');
    await tester.tap(find.widgetWithText(FilledButton, '保存'));
    await _settle(tester);
    expect(api.renameCalls.last, ('gc-2', ''));
    final Text restored =
        tester.widget<Text>(find.byKey(const Key('group-info-name')));
    expect(restored.data, 'ALICE, BOB');
  });

  testWidgets('@ picks a member: only the mentioned get the message',
      (WidgetTester tester) async {
    final _GroupFakeApiClient api = _GroupFakeApiClient();
    await tester.pumpWidget(_wrap(const AgentsPage(), api));
    await _settle(tester);
    await tester.tap(find.text('普通群').first);
    await _settle(tester);
    await tester.tap(find.byTooltip('@ 选成员'));
    await _settle(tester);
    await tester.tap(find.widgetWithText(SimpleDialogOption, 'ALICE'));
    await _settle(tester);
    expect(find.text('@ALICE'), findsOneWidget);
    expect(find.text('将投递给 1 个成员'), findsOneWidget);
    await tester.enterText(find.byType(TextField).last, '只问 alice');
    await tester.tap(find.widgetWithText(FilledButton, '发送'));
    await _settle(tester);
    expect(api.lastText, '只问 alice');
    expect(api.lastMentions, <String>['alice']);
    expect(api.lastKey, isNotEmpty);
    expect(find.text('@ALICE'), findsNothing);
  });

}
