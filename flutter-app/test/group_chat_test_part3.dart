part of 'group_chat_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerGroupChatTestPart3() {
  testWidgets('S1b 面板: 引用发送带 reply_to, Pin 条, 编辑与撤回',
      (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1400, 3000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final _S1bFakeApiClient api = _S1bFakeApiClient();
    await tester.pumpWidget(_s1bPane(api));
    await _settle(tester);
    // 引用 BOB 回复后发送。
    await tester.tap(find.byTooltip('回复菜单'));
    await _settle(tester);
    await tester.tap(find.text('引用'));
    await _settle(tester);
    expect(find.byKey(const Key('group-quote-chip')), findsOneWidget);
    await tester.enterText(
        find.widgetWithText(TextField, '发到「普通群」, 输入 @ 选成员'), '收到, 继续');
    await tester.tap(find.text('发送'));
    await _settle(tester);
    expect(api.lastReplyTo, 'm-2');
    expect(api.lastText, contains('> BOB: 我还在看'));
    // Pin 自己的消息 -> Pin 条出现。
    await tester.tap(find.byTooltip('消息菜单').first);
    await _settle(tester);
    expect(find.text('复制'), findsOneWidget);
    await tester.tap(find.text('Pin 到群内'));
    await _settle(tester);
    expect(api.calls, contains('pin:gm-1'));
    expect(find.byKey(const Key('group-pinned-bar')), findsOneWidget);
    // 编辑自己的消息。
    await tester.tap(find.byTooltip('消息菜单').first);
    await _settle(tester);
    await tester.tap(find.text('编辑'));
    await _settle(tester);
    await tester.enterText(find.byKey(const Key('group-edit-field')), '改后的消息');
    await tester.tap(find.widgetWithText(FilledButton, '保存'));
    await _settle(tester);
    expect(api.calls, contains('edit:gm-1:改后的消息'));
    expect(find.text('改后的消息'), findsWidgets);
    expect(find.text('已编辑'), findsOneWidget);
    // 撤回自己的消息 -> 墓碑。
    await tester.tap(find.byTooltip('消息菜单').first);
    await _settle(tester);
    await tester.tap(find.text('撤回'));
    await _settle(tester);
    await tester.tap(find.widgetWithText(FilledButton, '撤回'));
    await _settle(tester);
    expect(api.calls, contains('delete:gm-1:recall'));
    expect(find.textContaining('已撤回一条消息'), findsOneWidget);
  });

  testWidgets('S1b 群文件: 搜索/预览/删共享, 产物灰显删', (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1400, 3000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final _S1bFakeApiClient api = _S1bFakeApiClient();
    await tester.pumpWidget(_wrap(
      GroupChatInfoDialog(
          chat: _normal, agents: _agents, vendorFor: (String id) => null),
      api,
    ));
    await _settle(tester);
    expect(find.text('报告.txt'), findsOneWidget);
    expect(find.text('alice-report.md'), findsOneWidget);
    expect(find.textContaining('成员产物, 无删除接口'), findsOneWidget);
    // 搜索过滤。
    await tester.enterText(
        find.byKey(const Key('group-files-search')), 'alice');
    await tester.pump();
    expect(find.text('报告.txt'), findsNothing);
    expect(find.text('alice-report.md'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('group-files-search')), '');
    await tester.pump();
    // 点产物行预览。
    await tester.tap(find.text('alice-report.md'));
    await _settle(tester);
    expect(find.text('产物正文'), findsOneWidget);
    await tester.tap(find.text('关闭').last);
    await _settle(tester);
    // 删共享文件。
    await tester.tap(find.byTooltip('删除群文件'));
    await _settle(tester);
    await tester.tap(find.widgetWithText(FilledButton, '删除'));
    await _settle(tester);
    expect(api.deletedSharedId, 'file-1');
    expect(find.text('报告.txt'), findsNothing);
  });
}
