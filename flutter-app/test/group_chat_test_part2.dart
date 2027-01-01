part of 'group_chat_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerGroupChatTestPart2() {
  testWidgets('@全体 picks all: sends the all sentinel, count is expanded',
      (WidgetTester tester) async {
    final _GroupFakeApiClient api = _GroupFakeApiClient();
    await tester.pumpWidget(_wrap(const AgentsPage(), api));
    await _settle(tester);
    await tester.tap(find.text('普通群').first);
    await _settle(tester);
    await tester.tap(find.byTooltip('@ 选成员'));
    await _settle(tester);
    await tester
        .tap(find.widgetWithText(SimpleDialogOption, '@全体 (urgent 唤醒全员)'));
    await _settle(tester);
    expect(find.text('@全体'), findsOneWidget);
    expect(find.text('将投递给 2 个成员'), findsOneWidget);
    await tester.enterText(find.byType(TextField).last, '全员确认');
    await tester.tap(find.widgetWithText(FilledButton, '发送'));
    await _settle(tester);
    expect(api.lastText, '全员确认');
    expect(api.lastMentions, <String>['all']);
  });

  testWidgets('info dialog: 移出 disabled when only one member is left',
      (WidgetTester tester) async {
    final GroupChat solo = GroupChat(
      chatId: 'gc-3',
      name: '单人群',
      members: <GroupChatMember>[_member('alice', 'ALICE')],
    );
    await tester.pumpWidget(_wrap(
      GroupChatInfoDialog(
          key: const ValueKey<String>('solo'),
          chat: solo,
          agents: _agents,
          vendorFor: (_) => null),
      _GroupFakeApiClient(),
    ));
    await _settle(tester);
    expect(
        tester
            .widget<TextButton>(find.widgetWithText(TextButton, '移出'))
            .onPressed,
        isNull);
    expect(find.text('暂无群文件'), findsOneWidget);
    await tester.pumpWidget(_wrap(
      GroupChatInfoDialog(
          key: const ValueKey<String>('normal'),
          chat: _normal,
          agents: _agents,
          vendorFor: (_) => null),
      _GroupFakeApiClient(),
    ));
    await _settle(tester);
    expect(
        tester
            .widget<TextButton>(find.widgetWithText(TextButton, '移出').first)
            .onPressed,
        isNotNull);
  });

  testWidgets('single-chat pane never treats a group task as the conversation',
      (WidgetTester tester) async {
    await tester.pumpWidget(_wrap(const AgentsPage(), _GroupFakeApiClient()));
    await _settle(tester);
    // 有群聊时成员列表变长, ALICE/BOB 可能在首屏外 (ListView 懒加载):
    // 点之前先滚到可见, 否则 tap 落在窗口外打不开会话。
    await tester.ensureVisible(find.text('ALICE').first);
    await _settle(tester);
    await tester.tap(find.text('ALICE').first);
    await _settle(tester);
    expect(find.text('暂无进行中任务'), findsOneWidget);
    await tester.ensureVisible(find.text('BOB').first);
    await _settle(tester);
    await tester.tap(find.text('BOB').first);
    await _settle(tester);
    // 较新的 gt-old 是已删群留下的群任务, 也不能当当前会话。
    expect(find.text('当前任务: 普通任务 · 已派发 · 等 agent 接'), findsOneWidget);
  });

  testWidgets(
      'PR #249 F1: searching a non-matching term while in a group chat does not kick user out on refresh',
      (WidgetTester tester) async {
    final _FakeEventStream stream = _FakeEventStream();
    addTearDown(stream.dispose);
    await tester.pumpWidget(
        _wrap(AgentsPage(eventStream: stream), _GroupFakeApiClient()));
    await _settle(tester);

    // 打开普通群。
    await tester.tap(find.text('普通群').first);
    await _settle(tester);
    expect(find.byType(GroupChatPane), findsOneWidget);
    expect(find.text('大家好, 帮我看看'), findsOneWidget);

    // 在左侧搜索框输入与当前群名不匹配的关键词。
    final Finder searchBox = find.byWidgetPredicate(
      (Widget w) => w is TextField && w.decoration?.hintText == '搜索成员 / 群聊 / 项目',
    );
    expect(searchBox, findsOneWidget);
    await tester.enterText(searchBox, '绝不匹配的搜索词');
    await _settle(tester);

    // 触发 SSE 刷新并等待 300ms 防抖完成。
    stream
        .emit(const HubEvent(type: 'agent.updated', data: <String, dynamic>{}));
    await tester.pump(const Duration(milliseconds: 400));
    await _settle(tester);

    // 正在阅读的群聊仍保持打开，不能被踢回主聊槽位或别的会话。
    expect(find.byType(GroupChatPane), findsOneWidget);
    expect(find.text('大家好, 帮我看看'), findsOneWidget);
  });

  testWidgets(
      'PR #249 bonus: auto-opening an agent with unread messages triggers markRead',
      (WidgetTester tester) async {
    final _FakeEventStream stream = _FakeEventStream();
    addTearDown(stream.dispose);
    final _GroupFakeApiClient api =
        _GroupFakeApiClient(unreadByAgent: const <String, int>{'alice': 2});
    await tester.pumpWidget(_wrap(AgentsPage(eventStream: stream), api));
    await _settle(tester);

    expect(api.markedReadIds, contains('alice'));
  });

  testWidgets('blackboard.* SSE event triggers AgentsPage refresh',
      (WidgetTester tester) async {
    final _FakeEventStream stream = _FakeEventStream();
    addTearDown(stream.dispose);
    final _GroupFakeApiClient api = _GroupFakeApiClient();
    await tester.pumpWidget(_wrap(AgentsPage(eventStream: stream), api));
    await _settle(tester);
    final int baseline = api.agentCalls;
    expect(baseline, greaterThan(0));

    // Unrelated event types stay filtered out: no refresh.
    stream
        .emit(const HubEvent(type: 'unknown.thing', data: <String, dynamic>{}));
    await tester.pump(const Duration(milliseconds: 400));
    await _settle(tester);
    expect(api.agentCalls, baseline);

    // blackboard.posted/pinned/unpinned now pass the filter and the
    // debounced refresh re-reads the page data.
    stream.emit(
        const HubEvent(type: 'blackboard.posted', data: <String, dynamic>{}));
    await tester.pump(const Duration(milliseconds: 400));
    await _settle(tester);
    expect(api.agentCalls, greaterThan(baseline));
  });

  test('group models parse defensively', () {
    final GroupChat chat = GroupChat.fromJson(<String, dynamic>{
      'chat_id': 'gc-9',
      'name': 7,
      'pinned_at': 'not-a-date',
      'members': 'oops',
      'task_ids': <dynamic>['t1', 2],
      'open_task_count': '3',
      'last_message_preview': <String, dynamic>{'who': 'ALICE', 'text': 'hi'},
    });
    expect(chat.chatId, 'gc-9');
    expect(chat.name, '');
    expect(chat.isPinned, isFalse);
    expect(chat.members, isEmpty);
    expect(chat.taskIds, <String>['t1', '2']);
    expect(chat.openTaskCount, 3);
    expect(chat.preview, 'ALICE: hi');

    final GroupTimelineEntry entry =
        GroupTimelineEntry.fromJson(<String, dynamic>{
      'kind': 'message',
      'mentions': null,
      'deliveries': <dynamic>[
        <String, dynamic>{
          'agent_id': 'bob',
          'mode': 'skipped',
          'reason': 'member is Suspended'
        },
        'garbage',
      ],
      'member_removed': 1,
    });
    expect(entry.isMessage, isTrue);
    expect(entry.mentions, isEmpty);
    expect(entry.deliveries.first.skipped, isTrue);
    expect(entry.deliveries.length, 2);
    expect(entry.memberRemoved, isTrue);

    final GroupFile file = GroupFile.fromJson(<String, dynamic>{
      'artifact_id': 'a1',
      'task_id': 't1',
      'total_size': 'x',
    });
    expect(file.totalSize, 0);
    final GroupMessageSendResult sent =
        GroupMessageSendResult.fromJson(<String, dynamic>{'stored': 'no'});
    expect(sent.stored, isTrue);
    expect(isGroupEligible(_console), isFalse);
    expect(isGroupEligible(_suspended), isFalse);
    expect(isGroupEligible(_alice), isTrue);
  });

  test('ack 字段解析: is_ack / acked / sender, 旧 Hub 缺字段兜底', () {
    final GroupTimelineEntry ack =
        GroupTimelineEntry.fromJson(<String, dynamic>{
      'kind': 'reply',
      'is_ack': true,
      'agent_id': 'muse',
      'agent_name': 'muse',
      'text': '收到, muse 在线, 已接。实质处理随后跟上。— muse (自动ack)',
    });
    expect(ack.isAck, isTrue);
    expect(ack.ackDisplayName, 'muse');
    final GroupTimelineEntry msg =
        GroupTimelineEntry.fromJson(<String, dynamic>{
      'kind': 'message',
      'acked_agent_ids': <dynamic>['muse', 'guse'],
      'awaiting_reply_agent_ids': <dynamic>['xuse'],
      'sender_agent_id': 'bob',
      'sender_name': 'BOB',
    });
    expect(msg.ackedAgentIds, <String>['muse', 'guse']);
    expect(msg.isOwnMessage, isFalse);
    expect(msg.senderDisplayName, 'BOB');
    final GroupTimelineEntry legacy =
        GroupTimelineEntry.fromJson(<String, dynamic>{'kind': 'message'});
    expect(legacy.isAck, isFalse);
    expect(legacy.ackedAgentIds, isEmpty);
    expect(legacy.isOwnMessage, isTrue);
  });

  test('groupAckRuns: 连续 ack 折叠一组, 实质条目各自一组', () {
    GroupTimelineEntry e(String id, {bool ack = false}) => GroupTimelineEntry(
          kind: ack ? 'reply' : 'message',
          entryId: id,
          isAck: ack,
        );
    final List<List<GroupTimelineEntry>> runs =
        groupAckRuns(<GroupTimelineEntry>[
      e('m1'),
      e('a1', ack: true),
      e('a2', ack: true),
      e('r1'),
      e('a3', ack: true),
    ]);
    expect(
        runs.map((List<GroupTimelineEntry> r) => r.length), <int>[1, 2, 1, 1]);
    expect(groupAckRuns(const <GroupTimelineEntry>[]), isEmpty);
  });

  testWidgets('ack 不进气泡: 折叠状态行 + 已接页脚, 成员消息不显我', (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1400, 3000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(_wrap(
      GroupChatPane(
        chat: _pinned,
        agents: _agents,
        vendorFor: (String id) => null,
        refreshTick: 0,
        fallbackPolling: false,
        onChanged: () {},
        onDeleted: () {},
      ),
      _AckFakeApiClient(),
    ));
    await _settle(tester);
    // 原消息在, 页脚已接名单在。
    expect(find.text('大家好, 以后我们在这里一起工作好吗?'), findsOneWidget);
    expect(find.text('已接: ALICE、BOB'), findsOneWidget);
    // 两条 ack 折叠成一行状态标记, ack 正文不出现。
    expect(find.textContaining('ALICE 已接'), findsOneWidget);
    expect(find.textContaining('自动ack'), findsNothing);
    expect(find.textContaining('ack entry'), findsNothing);
    // 成员发的群消息带发送者名, 不显示成主人。
    expect(find.text('我先说一下分工'), findsOneWidget);
    expect(find.textContaining('BOB · 全员'), findsOneWidget);
    // 实质回复照常气泡。
    expect(find.text('好的, 我负责第一部分'), findsOneWidget);
  });
  test('S1b 纯函数: 文件标记/成员搜索/消息搜索/转交原因/预览种类', () {
    final String msg = buildGroupFileMessage(
        name: 'a b.pdf', size: 2048, fileId: 'f-1', caption: '附言');
    final GroupFileRef? ref0 = parseGroupFileRef(msg);
    expect(ref0?.fileId, 'f-1');
    expect(ref0?.name, 'a b.pdf');
    expect(ref0?.sizeLabel, '2.0 KB');
    expect(groupFileCaption(msg), '附言');
    expect(parseGroupFileRef('普通消息'), isNull);
    expect(filterGroupCandidates(_agents, 'ali').map((Agent a) => a.agentId),
        <String>['alice']);
    expect(filterGroupCandidates(_agents, '').length, _agents.length);
    const GroupTimelineEntry e = GroupTimelineEntry(
        kind: 'reply',
        entryId: 'm',
        agentId: 'bob',
        agentName: 'BOB',
        text: 'Hello World');
    expect(groupEntryMatches(e, 'hello', (String id) => id), isTrue);
    expect(groupEntryMatches(e, 'bob', (String id) => id), isTrue);
    expect(groupEntryMatches(e, 'zzz', (String id) => id), isFalse);
    expect(handoffDisabledReason('completed'), '');
    expect(handoffDisabledReason('working'), contains('任务未完成'));
    expect(groupFilePreviewKind('x.png', ''), 'image');
    expect(groupFilePreviewKind('x', 'text/plain'), 'text');
    expect(groupFilePreviewKind('x.zip', 'application/zip'), 'other');
  });

  testWidgets('S1b 建群成员搜索过滤', (WidgetTester tester) async {
    await tester.pumpWidget(_wrap(
        const CreateGroupChatDialog(agents: _agents), _GroupFakeApiClient()));
    await tester.pump();
    expect(find.text('ALICE'), findsOneWidget);
    await tester.enterText(
        find.byKey(const Key('group-create-member-search')), 'bob');
    await tester.pump();
    expect(find.text('ALICE'), findsNothing);
    expect(find.text('BOB'), findsOneWidget);
    await tester.enterText(
        find.byKey(const Key('group-create-member-search')), 'zzz');
    await tester.pump();
    expect(find.text('没有匹配的成员'), findsOneWidget);
  });

  testWidgets('S1b 面板: 搜索/手动刷新/附件钮/文件卡预览/转交灰显原因', (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1400, 3000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final _S1bFakeApiClient api = _S1bFakeApiClient();
    await tester.pumpWidget(_s1bPane(api));
    await _settle(tester);
    expect(find.byKey(const Key('group-attach-button')), findsOneWidget);
    expect(find.text('报告.txt'), findsOneWidget);
    // 文件卡点开预览。
    await tester.tap(find.byKey(const Key('group-file-card-file-1')));
    await _settle(tester);
    expect(find.text('共享文件正文'), findsOneWidget);
    await tester.tap(find.text('关闭'));
    await _settle(tester);
    // 手动刷新再拉一次时间线。
    final int before = api.timelineCalls;
    await tester.tap(find.byKey(const Key('group-refresh-button')));
    await _settle(tester);
    expect(api.timelineCalls, greaterThan(before));
    // 搜索只留命中。
    await tester.tap(find.byKey(const Key('group-search-button')));
    await _settle(tester);
    await tester.enterText(
        find.byKey(const Key('group-message-search')), '还在看');
    await tester.pump();
    expect(find.text('我还在看'), findsOneWidget);
    expect(find.text('大家好, 帮我看看'), findsNothing);
    await tester.tap(find.byTooltip('关闭搜索'));
    await _settle(tester);
    // 转交非 completed: 灰显 + 原因。
    await tester.tap(find.byTooltip('回复菜单'));
    await _settle(tester);
    expect(find.text('转交给…'), findsOneWidget);
    expect(find.textContaining('任务未完成'), findsOneWidget);
    final PopupMenuItem<String> item = tester.widget<PopupMenuItem<String>>(
        find.ancestor(
            of: find.text('转交给…'),
            matching: find.byType(PopupMenuItem<String>)));
    expect(item.enabled, isFalse);
  });

}
