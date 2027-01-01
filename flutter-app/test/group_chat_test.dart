import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:octopus/core/api_client.dart';
import 'package:octopus/core/auth_store.dart';
import 'package:octopus/core/event_stream.dart';
import 'package:octopus/core/models.dart';
import 'package:octopus/pages/agents_page.dart';
import 'package:octopus/pages/group_chat_pane.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

part 'group_chat_test_part1.dart';
part 'group_chat_test_part2.dart';
part 'group_chat_test_part3.dart';

/// 群聊 v0.1 (docs/group-chat-spec-v0.1.md §7 Flutter) 的 widget / 模型测试。
/// 真机项 (SSE 推入、两端同步、Files sha 对得上) 见 PR 验收清单, 这里覆盖:
/// "+" 菜单、创建对话框过滤与禁用、群聊分区置顶在前、右键 / 长按与 "..." 菜单、
/// 只剩 1 个成员时移出禁用、"转交给…" 只对 completed 可点、@ 选成员、
/// 单聊面板不再把群任务当当前会话、模型防御式解析。

const Agent _console =
    Agent(agentId: 'console', name: 'Console', status: 'Active');
const Agent _alice = Agent(agentId: 'alice', name: 'ALICE', status: 'Active');
const Agent _bob = Agent(agentId: 'bob', name: 'BOB', status: 'Active');
const Agent _pending = Agent(agentId: 'pend', name: 'PEND', status: 'Pending');
const Agent _suspended =
    Agent(agentId: 'sus', name: 'SUS', status: 'Suspended');
const List<Agent> _agents = <Agent>[
  _console,
  _alice,
  _bob,
  _pending,
  _suspended
];

GroupChatMember _member(String id, String name) => GroupChatMember(
      agentId: id,
      name: name,
      status: 'member',
      agentStatus: 'Active',
    );

final GroupChat _pinned = GroupChat(
  chatId: 'gc-1',
  name: '置顶群',
  status: 'active',
  pinnedAt: DateTime.utc(2026, 12, 10, 9),
  members: <GroupChatMember>[_member('alice', 'ALICE'), _member('bob', 'BOB')],
  taskIds: const <String>['gt-1', 'gt-2'],
  openTaskCount: 1,
);

final GroupChat _normal = GroupChat(
  chatId: 'gc-2',
  name: '普通群',
  status: 'active',
  members: <GroupChatMember>[_member('alice', 'ALICE'), _member('bob', 'BOB')],
);

class _GroupFakeApiClient extends ApiClient {
  @override
  Future<BootstrapSnapshot> fetchBootstrap() async => const BootstrapSnapshot();

  @override
  Future<List<ProjectItem>> listProjects(
          {bool includeArchived = false}) async =>
      const <ProjectItem>[];

  int agentCalls = 0;

  @override
  Future<BlackboardData> listBlackboard({
    int limit = 30,
    bool pinnedOnly = false,
    String? projectId,
  }) async {
    return const BlackboardData(
      posts: <BlackboardPost>[],
      consensusProgress: <BlackboardPost>[],
      taskNotices: <BlackboardPost>[],
      count: 0,
    );
  }

  _GroupFakeApiClient({this.unreadByAgent = const <String, int>{}})
      : super(authStore: AuthStore());

  final Map<String, int> unreadByAgent;
  final List<String> markedReadIds = <String>[];
  List<String>? lastMentions;
  String? lastText;
  String? lastKey;

  @override
  Future<Map<String, dynamic>> getUnread() async {
    int total = 0;
    final List<Map<String, dynamic>> agents = <Map<String, dynamic>>[];
    unreadByAgent.forEach((String id, int count) {
      total += count;
      agents.add(<String, dynamic>{
        'agent_id': id,
        'unread': count,
        'high_priority': 0,
      });
    });
    return <String, dynamic>{'total': total, 'agents': agents};
  }

  @override
  Future<Map<String, dynamic>> markRead(String agentId) async {
    markedReadIds.add(agentId);
    return <String, dynamic>{'ok': true};
  }

  @override
  Future<List<Agent>> listAgents() async {
    agentCalls++;
    return _agents;
  }

  @override
  Future<List<TaskItem>> listTasks({String? groupId, String? query}) async => <TaskItem>[
        // alice 只有一个群任务: 单聊面板不能把它当当前会话。
        TaskItem(
          taskId: 'gt-1',
          agentId: 'alice',
          title: '置顶群 · 大家好',
          status: 'submitted',
          groupId: 'gc-1',
          createdAt: DateTime.utc(2026, 12, 10, 9, 5),
        ),
        // bob: 一个已删群留下的群任务 (列表里没有映射, 靠 gc- 前缀兜底) +
        // 一个普通单聊任务。
        TaskItem(
          taskId: 'gt-old',
          agentId: 'bob',
          title: '旧群任务',
          status: 'working',
          groupId: 'gc-deleted',
          createdAt: DateTime.utc(2026, 12, 10, 9, 9),
        ),
        TaskItem(
          taskId: 'task-b',
          agentId: 'bob',
          title: '普通任务',
          status: 'submitted',
          createdAt: DateTime.utc(2026, 12, 10, 9, 1),
        ),
      ];

  @override
  Future<List<Approval>> listApprovals(
          {String? status, int limit = 200, int offset = 0}) async =>
      <Approval>[];

  @override
  Future<Map<String, dynamic>> getAgentSubscription(String agentId) async =>
      <String, dynamic>{'subscription': null};

  @override
  Future<List<TaskMessage>> listTaskMessages(String taskId) async =>
      <TaskMessage>[];

  @override
  Future<List<GroupChat>> listGroupChats() async =>
      <GroupChat>[_pinned, _normal];

  @override
  Future<GroupChat> getGroupChat(String chatId) async =>
      chatId == _pinned.chatId ? _pinned : _normal;

  @override
  Future<List<GroupFile>> listGroupFiles(String chatId) async => <GroupFile>[];

  @override
  Future<GroupMessageStates> getGroupMessageStates(String chatId) async =>
      const GroupMessageStates();

  final List<(String, String)> renameCalls = <(String, String)>[];

  @override
  Future<GroupChat> renameGroupChat(String chatId, String name) async {
    renameCalls.add((chatId, name));
    final GroupChat base = chatId == _pinned.chatId ? _pinned : _normal;
    // 空名 = 后端恢复默认名 (成员名拼接), fake 同规则。
    final String effective = name.isEmpty
        ? base.members.map((GroupChatMember m) => m.displayName).join(', ')
        : name;
    return GroupChat(
      chatId: base.chatId,
      name: effective,
      status: base.status,
      pinnedAt: base.pinnedAt,
      members: base.members,
      taskIds: base.taskIds,
      openTaskCount: base.openTaskCount,
    );
  }

  @override
  Future<List<GroupTimelineEntry>> getGroupTimeline(String chatId,
          {int? limit}) async =>
      <GroupTimelineEntry>[
        GroupTimelineEntry(
          kind: 'message',
          entryId: 'gm-1',
          groupMessageId: 'gm-1',
          text: '大家好, 帮我看看',
          createdAt: DateTime.utc(2026, 12, 10, 9, 5),
          awaitingReplyAgentIds: const <String>['bob'],
          deliveries: const <GroupDelivery>[
            GroupDelivery(agentId: 'alice', mode: 'dispatched', taskId: 'gt-1'),
            GroupDelivery(agentId: 'bob', mode: 'dispatched', taskId: 'gt-2'),
          ],
        ),
        GroupTimelineEntry(
          kind: 'reply',
          entryId: 'm-1',
          agentId: 'alice',
          agentName: 'ALICE',
          text: '第一部分看完了',
          taskId: 'gt-1',
          taskStatus: 'completed',
          inReplyTo: 'gm-1',
          createdAt: DateTime.utc(2026, 12, 10, 9, 6),
        ),
        GroupTimelineEntry(
          kind: 'reply',
          entryId: 'm-2',
          agentId: 'bob',
          agentName: 'BOB',
          text: '我还在看',
          taskId: 'gt-2',
          taskStatus: 'working',
          inReplyTo: 'gm-1',
          createdAt: DateTime.utc(2026, 12, 10, 9, 7),
        ),
        GroupTimelineEntry(
          kind: 'system',
          entryId: 'gt-3:failed',
          agentId: 'bob',
          agentName: 'BOB',
          status: 'failed',
          failureReason: '宿主超时',
          createdAt: DateTime.utc(2026, 12, 10, 9, 8),
        ),
      ];

  @override
  Future<GroupMessageSendResult> sendGroupMessage(
    String chatId, {
    required String text,
    List<String>? mentions,
    required String clientIdempotencyKey,
  }) async {
    lastText = text;
    lastMentions = mentions;
    lastKey = clientIdempotencyKey;
    return const GroupMessageSendResult(groupMessageId: 'gm-2');
  }
}

class _AckFakeApiClient extends _GroupFakeApiClient {
  @override
  Future<List<GroupTimelineEntry>> getGroupTimeline(String chatId,
          {int? limit}) async =>
      <GroupTimelineEntry>[
        GroupTimelineEntry(
          kind: 'message',
          entryId: 'gm-1',
          groupMessageId: 'gm-1',
          text: '大家好, 以后我们在这里一起工作好吗?',
          createdAt: DateTime.utc(2026, 12, 20, 18, 35),
          ackedAgentIds: const <String>['alice', 'bob'],
        ),
        GroupTimelineEntry(
          kind: 'reply',
          entryId: 'm-ack-1',
          agentId: 'alice',
          agentName: 'ALICE',
          text: '收到, ALICE 在线, 已接。实质处理随后跟上。— ALICE (自动ack)',
          isAck: true,
          taskId: 'gt-1',
          taskStatus: 'working',
          inReplyTo: 'gm-1',
          createdAt: DateTime.utc(2026, 12, 20, 18, 35),
        ),
        GroupTimelineEntry(
          kind: 'message',
          entryId: 'gm-ack',
          groupMessageId: 'gm-ack',
          text: '收到 2026-12-20 13:35:26 ET ack entry gm-1',
          isAck: true,
          createdAt: DateTime.utc(2026, 12, 20, 18, 35),
        ),
        GroupTimelineEntry(
          kind: 'message',
          entryId: 'gm-2',
          groupMessageId: 'gm-2',
          text: '我先说一下分工',
          senderAgentId: 'bob',
          senderName: 'BOB',
          createdAt: DateTime.utc(2026, 12, 20, 18, 36),
        ),
        GroupTimelineEntry(
          kind: 'reply',
          entryId: 'm-2',
          agentId: 'alice',
          agentName: 'ALICE',
          text: '好的, 我负责第一部分',
          taskId: 'gt-1',
          taskStatus: 'working',
          inReplyTo: 'gm-1',
          createdAt: DateTime.utc(2026, 12, 20, 18, 37),
        ),
      ];
}

Widget _wrap(Widget child, ApiClient client) {
  return ProviderScope(
    overrides: <Override>[apiClientProvider.overrideWithValue(client)],
    child: MaterialApp(home: Scaffold(body: child)),
  );
}

Future<void> _settle(WidgetTester tester) async {
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 300));
  await tester.pump(const Duration(milliseconds: 300));
}

class _FakeEventStream extends EventStream {
  _FakeEventStream() : super(authStore: AuthStore());

  final StreamController<HubEvent> _fakeEvents =
      StreamController<HubEvent>.broadcast();
  final StreamController<EventStreamStatus> _fakeStatus =
      StreamController<EventStreamStatus>.broadcast();

  @override
  Stream<HubEvent> get events => _fakeEvents.stream;

  @override
  Stream<EventStreamStatus> get status => _fakeStatus.stream;

  @override
  EventStreamStatus get currentStatus => EventStreamStatus.connected;

  @override
  void connect({List<String>? tasks, int? since}) {}

  @override
  Future<void> dispose() async {
    await _fakeEvents.close();
    await _fakeStatus.close();
  }

  void emit(HubEvent event) => _fakeEvents.add(event);
}

class _S1bFakeApiClient extends _GroupFakeApiClient {
  int timelineCalls = 0;
  String ownText = '大家好, 帮我看看';
  GroupMessageStates states = const GroupMessageStates();
  final List<String> calls = <String>[];
  String? lastReplyTo;
  String? deletedSharedId;

  @override
  Future<List<GroupTimelineEntry>> getGroupTimeline(String chatId,
      {int? limit}) async {
    timelineCalls++;
    return <GroupTimelineEntry>[
      GroupTimelineEntry(
        kind: 'message',
        entryId: 'gm-1',
        groupMessageId: 'gm-1',
        text: ownText,
        createdAt: DateTime.utc(2026, 12, 10, 9, 5),
      ),
      GroupTimelineEntry(
        kind: 'message',
        entryId: 'gm-file',
        groupMessageId: 'gm-file',
        text: buildGroupFileMessage(
            name: '报告.txt', size: 12, fileId: 'file-1', caption: '看这个'),
        createdAt: DateTime.utc(2026, 12, 10, 9, 6),
      ),
      GroupTimelineEntry(
        kind: 'reply',
        entryId: 'm-2',
        agentId: 'bob',
        agentName: 'BOB',
        text: '我还在看',
        taskId: 'gt-2',
        taskStatus: 'working',
        createdAt: DateTime.utc(2026, 12, 10, 9, 7),
      ),
    ];
  }

  @override
  Future<GroupMessageStates> getGroupMessageStates(String chatId) async =>
      states;

  @override
  Future<Map<String, dynamic>> editGroupMessage(
      String chatId, String messageId, String text) async {
    calls.add('edit:$messageId:$text');
    ownText = text;
    states = GroupMessageStates(
        edited: <String, String>{messageId: '2026-12-27T00:00:00Z'},
        deleted: states.deleted,
        pinned: states.pinned);
    return <String, dynamic>{'ok': true};
  }

  @override
  Future<Map<String, dynamic>> deleteGroupMessage(
      String chatId, String messageId,
      {String mode = 'recall'}) async {
    calls.add('delete:$messageId:$mode');
    states = GroupMessageStates(
        edited: states.edited,
        deleted: <String, String>{...states.deleted, messageId: mode},
        pinned: states.pinned);
    return <String, dynamic>{'ok': true};
  }

  @override
  Future<Map<String, dynamic>> pinGroupMessage(
      String chatId, String messageId) async {
    calls.add('pin:$messageId');
    states = GroupMessageStates(
        edited: states.edited,
        deleted: states.deleted,
        pinned: <String>[...states.pinned, messageId]);
    return <String, dynamic>{'ok': true};
  }

  @override
  Future<Map<String, dynamic>> unpinGroupMessage(
      String chatId, String messageId) async {
    calls.add('unpin:$messageId');
    states = GroupMessageStates(
        edited: states.edited,
        deleted: states.deleted,
        pinned: states.pinned.where((String id) => id != messageId).toList());
    return <String, dynamic>{'ok': true};
  }

  @override
  Future<GroupMessageSendResult> sendGroupMessageWithReply(
    String chatId, {
    required String text,
    List<String>? mentions,
    required String clientIdempotencyKey,
    required String replyTo,
  }) async {
    lastText = text;
    lastReplyTo = replyTo;
    return const GroupMessageSendResult(groupMessageId: 'gm-9');
  }

  @override
  Future<List<GroupFile>> listGroupFiles(String chatId) async => <GroupFile>[
        const GroupFile(
          artifactId: 'alice-report.md',
          taskId: 'gt-1',
          agentId: 'alice',
          agentName: 'ALICE',
          contentType: 'text/markdown',
          totalSize: 5,
          status: 'COMPLETED',
        ),
      ];

  @override
  Future<Map<String, dynamic>> readTaskArtifact(
      String taskId, String artifactId) async {
    final List<int> bytes = utf8.encode('产物正文');
    return <String, dynamic>{
      'data': base64Encode(bytes),
    };
  }

  @override
  Future<Uint8List> downloadSharedFile(String fileId) async =>
      Uint8List.fromList(utf8.encode('共享文件正文'));

  @override
  Future<void> deleteSharedFile(String fileId) async {
    deletedSharedId = fileId;
  }
}

Widget _s1bPane(ApiClient api) => _wrap(
      GroupChatPane(
        chat: _normal,
        agents: _agents,
        vendorFor: (String id) => null,
        refreshTick: 0,
        fallbackPolling: false,
        onChanged: () {},
        onDeleted: () {},
      ),
      api,
    );

void main() {
  _registerGroupChatTestPart1();
  _registerGroupChatTestPart2();
  _registerGroupChatTestPart3();
}
