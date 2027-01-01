import 'dart:async';
import 'dart:convert';

import 'package:octopus/core/agent_sort.dart';
import 'package:octopus/core/api_client.dart';
import 'package:octopus/core/event_stream.dart';
import 'package:octopus/theme/app_theme.dart' show GlassPanel;
import 'package:octopus/main.dart'
    show ConnectCodeNameDialog, SettingsPanel, UpdateService;
import 'package:octopus/core/auth_store.dart';
import 'package:octopus/core/errors.dart';
import 'package:octopus/core/models.dart';
import 'package:octopus/core/vendor_logos.dart';
import 'package:octopus/pages/agents_page.dart';
import 'package:octopus/pages/approvals_page.dart';
import 'package:octopus/pages/connectors_page.dart';
import 'package:octopus/pages/login_page.dart';
import 'package:octopus/pages/task_detail_page.dart';
import 'package:octopus/pages/tasks_page.dart';
import 'package:octopus/pages/workflows_page.dart';
import 'package:flutter/gestures.dart' show kSecondaryButton;
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

part 'pages_smoke_test_part1.dart';
part 'pages_smoke_test_part2.dart';
part 'pages_smoke_test_part3.dart';

class _FakeApiClient extends ApiClient {
  @override
  Future<BootstrapSnapshot> fetchBootstrap() async =>
      const BootstrapSnapshot();

  _FakeApiClient() : super(authStore: AuthStore());

  @override
  Future<List<Agent>> listAgents() async {
    return <Agent>[
      const Agent(
        agentId: 'alice',
        name: 'Alice Agent',
        endpoint: 'http://127.0.0.1:9000',
        capabilities: <String>['tasks', 'messages'],
        status: 'Active',
        presence: 'online',
      ),
    ];
  }

  // 群聊 v0.1: Agents 页会单独拉群聊列表; 这里没有群聊。
  @override
  Future<List<GroupChat>> listGroupChats() async => <GroupChat>[];

  @override
  Future<List<ProjectItem>> listProjects({bool includeArchived = false}) async => const <ProjectItem>[];

  @override
  Future<BlackboardData> listBlackboard({
    int limit = 30,
    bool pinnedOnly = false,
    String? projectId,
  }) async =>
      const BlackboardData(
        posts: <BlackboardPost>[],
        consensusProgress: <BlackboardPost>[],
        taskNotices: <BlackboardPost>[],
        count: 0,
      );


  @override
  Future<List<Connector>> listConnectors() async {
    return <Connector>[
      const Connector(
        connectorId: 'conn-1',
        vendor: 'test-vendor',
        apiType: 'REST',
        protocolVersion: '1.0',
        sdkVersion: '2.0',
        connectorVersion: '0.1.0',
        authMethod: 'api-key',
        endpoint: 'https://example.invalid/v1',
        testEvidence: 'smoke',
        knownLimits: 'none',
        status: 'Active',
      ),
    ];
  }

  @override
  Future<Map<String, dynamic>> get(String path,
      {Map<String, dynamic>? queryParameters}) async {
    if (path == '/connectors') {
      return <String, dynamic>{
        'connectors': <Map<String, dynamic>>[
          <String, dynamic>{
            'connector_id': 'conn-1',
            'vendor': 'test-vendor',
            'api_type': 'REST',
            'protocol_version': '1.0',
            'sdk_version': '2.0',
            'connector_version': '0.1.0',
            'auth_method': 'api-key',
            'endpoint': 'https://example.invalid/v1',
            'test_evidence': 'smoke',
            'known_limits': 'none',
            'status': 'Active',
          },
        ],
        'total': 1,
      };
    }
    return super.get(path, queryParameters: queryParameters);
  }

  @override
  Future<List<TaskItem>> listTasks({String? groupId, String? query}) async {
    return <TaskItem>[
      TaskItem(
        taskId: 'task-1',
        agentId: 'alice',
        title: '测试任务',
        status: 'submitted',
        taskClass: 'REQUIRED',
        createdAt: DateTime.utc(2026, 12, 7, 7, 0),
        updatedAt: DateTime.utc(2026, 12, 7, 7, 0),
      ),
    ];
  }

  @override
  Future<TaskItem> getTask(String id) async {
    return TaskItem(
      taskId: 'task-1',
      agentId: 'alice',
      title: '测试任务',
      status: 'submitted',
      taskClass: 'REQUIRED',
      traceId: 'trace-1',
      createdAt: DateTime.utc(2026, 12, 7, 7, 0),
      updatedAt: DateTime.utc(2026, 12, 7, 7, 0),
    );
  }

  @override
  Future<List<TaskMessage>> listTaskMessages(String taskId) async {
    return <TaskMessage>[
      TaskMessage(
        messageId: 'msg-1',
        taskId: 'task-1',
        senderAgentId: 'console',
        recipientAgentId: 'console',
        eventType: 'task.body',
        payload: const <String, dynamic>{'text': '做这件事'},
        createdAt: DateTime.utc(2026, 12, 7, 7, 0, 10),
      ),
    ];
  }

  @override
  Future<List<ArtifactMeta>> listTaskArtifacts(String taskId) async {
    return <ArtifactMeta>[
      const ArtifactMeta(
        artifactId: 'art-1',
        taskId: 'task-1',
        contentType: 'text/plain',
        totalSize: 12,
        receivedSize: 12,
        chunkCount: 1,
        lastChunkReceived: true,
        status: 'COMPLETED',
      ),
    ];
  }

  @override
  Future<List<Approval>> listApprovals({String? status, int limit = 200, int offset = 0}) async {
    return <Approval>[
      Approval(
        approvalId: 'ap-1',
        operation: 'demo.operation',
        target: 'tenant-1',
        status: 'pending',
        requestedBy: 'agent-a',
        createdAt: DateTime.utc(2026, 12, 7, 7, 0),
      ),
    ];
  }

  @override
  Future<List<WorkflowTemplate>> listWorkflows() async {
    return <WorkflowTemplate>[
      const WorkflowTemplate(
        workflowId: 'comic-4step',
        name: '4 步漫剧：剧本 -> 分镜 -> 视频 -> 配音',
        version: 1,
        steps: <WorkflowStepDef>[
          WorkflowStepDef(order: 1, name: '剧本', role: 'writer'),
          WorkflowStepDef(order: 2, name: '分镜', role: 'storyboard'),
          WorkflowStepDef(order: 3, name: '视频', role: 'video', paid: true),
          WorkflowStepDef(order: 4, name: '配音', role: 'voice', paid: true),
        ],
      ),
    ];
  }

  @override
  Future<List<WorkflowRun>> listWorkflowRuns() async {
    return <WorkflowRun>[
      const WorkflowRun(
        runId: 'run-1',
        workflowId: 'comic-4step',
        workflowName: '4 步漫剧',
        goal: '做一部关于猫的短片',
        status: 'failed',
        statusReason: '第 2 步「分镜」失败（已试 2 次）：验收未通过',
        currentStepIndex: 1,
        steps: <WorkflowStepRun>[
          WorkflowStepRun(
            order: 1,
            name: '剧本',
            role: 'writer',
            agentId: 'console',
            status: 'passed',
            attempt: 1,
            maxAttempts: 2,
            acceptancePassed: true,
            artifacts: <WorkflowArtifactLink>[
              WorkflowArtifactLink(
                artifactId: 'art-1',
                taskId: 'task-1',
                sha256: '0123456789abcdef0123',
                link: '/tasks/task-1/artifacts/art-1',
              ),
            ],
          ),
          WorkflowStepRun(
            order: 2,
            name: '分镜',
            role: 'storyboard',
            agentId: 'console',
            status: 'failed',
            attempt: 2,
            maxAttempts: 2,
            failureReason: '验收未通过',
            acceptancePassed: false,
          ),
        ],
      ),
    ];
  }
}

/// 第 1 步机械验收已通过、停在等待复核的 run (spec §3 reviewer)。
class _ReviewFakeApiClient extends _FakeApiClient {
  @override
  Future<List<WorkflowRun>> listWorkflowRuns() async {
    return <WorkflowRun>[
      const WorkflowRun(
        runId: 'run-2',
        workflowId: 'pilot-research-produce',
        workflowName: '2 步试点',
        goal: '研究猫',
        status: 'needs_approval',
        statusReason: '第 1 步「研究」机械验收通过，等待复核（复核 Agent rev）',
        currentStepIndex: 0,
        steps: <WorkflowStepRun>[
          WorkflowStepRun(
            order: 1,
            name: '研究',
            role: 'researcher',
            agentId: 'console',
            status: 'awaiting_review',
            attempt: 1,
            maxAttempts: 2,
            reviewerRole: 'reviewer',
            reviewerAgentId: 'rev',
            reviewStatus: 'pending',
          ),
          WorkflowStepRun(
            order: 2,
            name: '产出',
            role: 'producer',
            agentId: 'console',
            status: 'pending',
            maxAttempts: 2,
            reviewerRole: 'reviewer',
            reviewerAgentId: 'rev',
          ),
        ],
      ),
    ];
  }
}

/// 无付费步的模板 (#lc3st2 负例: 卡片与弹窗都不应出现付费提示)。
class _UnpaidFakeApiClient extends _FakeApiClient {
  @override
  Future<List<WorkflowTemplate>> listWorkflows() async {
    return <WorkflowTemplate>[
      const WorkflowTemplate(
        workflowId: 'pilot-research-produce',
        name: '2 步试点：研究 -> 产出',
        version: 1,
        steps: <WorkflowStepDef>[
          WorkflowStepDef(order: 1, name: '研究', role: 'researcher'),
          WorkflowStepDef(order: 2, name: '产出', role: 'producer'),
        ],
      ),
    ];
  }
}

/// P0 任务板: 一个待审任务、一个租约中任务、两行心跳 (一行超时)、一张操作卡。
class _MixedApprovalsFakeApiClient extends _FakeApiClient {
  @override
  Future<List<Approval>> listApprovals({String? status, int limit = 200, int offset = 0}) async {
    return <Approval>[
      Approval(
        approvalId: 'ap-pending',
        operation: 'demo.operation',
        target: 'tenant-1',
        status: 'pending',
        requestedBy: 'agent-a',
        createdAt: DateTime.utc(2026, 12, 7, 7, 0),
      ),
      Approval(
        approvalId: 'ap-granted',
        operation: 'already.granted.op',
        target: 'tenant-1',
        status: 'granted',
        requestedBy: 'agent-a',
        createdAt: DateTime.utc(2026, 12, 7, 6, 0),
      ),
    ];
  }
}

class _FleetFakeApiClient extends _FakeApiClient {
  Map<String, dynamic>? createdFleet;
  String? reviewedTask;
  bool? reviewedAccept;

  @override
  Future<Map<String, dynamic>> createFleetTask({
    required String taskId,
    required String title,
    String? hubTaskId,
    String? assignee,
    String? reviewer,
    String acceptance = '',
  }) async {
    createdFleet = <String, dynamic>{
      'task_id': taskId, 'title': title, 'hub_task_id': hubTaskId,
      'assignee': assignee, 'reviewer': reviewer, 'acceptance': acceptance,
    };
    return <String, dynamic>{'task_id': taskId};
  }

  @override
  Future<Map<String, dynamic>> reviewFleetTask(String taskId, bool accept) async {
    reviewedTask = taskId;
    reviewedAccept = accept;
    return <String, dynamic>{'task_id': taskId};
  }

  @override
  Future<FleetBoard> getFleetBoard() async {
    return FleetBoard.fromJson(<String, dynamic>{
      'tasks': <dynamic>[
        <String, dynamic>{
          'task_id': 'T-042',
          'title': '七工具报告',
          'status': 'in_review',
          'hub_status': 'working',
          'holder': 'researcher',
          'current_attempt': 'T-042#3',
          'snapshot': <String, dynamic>{'goal': 'g', 'blocker': 'none'},
        },
        <String, dynamic>{
          'task_id': 'T-043',
          'title': '迁移表',
          'status': 'in_progress',
          'hub_status': 'working',
          'holder': 'coder',
          'current_attempt': 'T-043#1',
          'lease_expires': DateTime.now()
              .toUtc()
              .add(const Duration(minutes: 45))
              .toIso8601String(),
          'lease_minutes': 60,
          'snapshot': <String, dynamic>{'goal': 'g', 'blocker': 'Q-007'},
        },
        <String, dynamic>{
          'task_id': 'T-044',
          'title': '交接卡',
          'status': 'pending_handoff',
          'status_label': '待接手',
          'assignee': 'wuse',
          'dispatcher': 'user',
          'reviewer': 'muse',
          'snapshot': <String, dynamic>{'goal': 'g', 'blocker': 'none'},
        },
        <String, dynamic>{
          'task_id': 'T-045',
          'title': '待领卡',
          'status': 'open',
          'snapshot': <String, dynamic>{'goal': 'g', 'blocker': 'none'},
        },
      ],
      'heartbeats': <dynamic>[
        <String, dynamic>{
          'role': 'coder',
          'status': 'working',
          'attempt_id': 'T-043#1',
          'overdue': true,
          'progress': '',
        },
        <String, dynamic>{
          'role': 'researcher',
          'status': 'done',
          'overdue': false
        },
      ],
      'action_cards': <dynamic>[
        <String, dynamic>{
          'card_id': 'A-001',
          'approval_id': 'ap-card',
          'kind': 'irreversible',
          'action': 'merge feat/x into main',
          'proposed_by': 'coder',
          'status': 'pending',
        },
      ],
      'in_review': <dynamic>['T-042'],
    });
  }

  @override
  Future<List<Approval>> listApprovals({String? status, int limit = 200, int offset = 0}) async {
    return <Approval>[
      Approval(
        approvalId: 'ap-card',
        operation: 'fleet.action_card',
        target: 'A-001',
        status: 'pending',
        requestedBy: 'coder',
        reason: '[irreversible] merge feat/x into main',
        createdAt: DateTime.utc(2026, 12, 11, 8, 0),
      ),
    ];
  }
}

/// 新建任务弹窗的 Agent 列表走 getList('/agents'): suspended 在前、
/// active 其次、pending 最后, 用来验放行与过滤。
class _SuspendedFakeApiClient extends _FakeApiClient {
  @override
  Future<List<dynamic>> getList(String path,
      {Map<String, dynamic>? queryParameters}) async {
    if (path != '/agents') return <dynamic>[];
    return <dynamic>[
      <String, dynamic>{
        'agent_id': 'sus',
        'name': 'Sus Agent',
        'status': 'Suspended',
      },
      <String, dynamic>{
        'agent_id': 'alice',
        'name': 'Alice Agent',
        'status': 'Active',
      },
      // 种子不进指派下拉。
      <String, dynamic>{
        'agent_id': 'console',
        'name': 'console',
        'status': 'Active',
      },
      <String, dynamic>{
        'agent_id': 'pend',
        'name': 'Pend Agent',
        'status': 'Pending',
      },
    ];
  }
}

/// 只有内嵌 Hub 预置种子 (console/orchestrator/worker), 没有真实成员。
class _SeedOnlyFakeApiClient extends _FakeApiClient {
  @override
  Future<List<Agent>> listAgents() async {
    return <Agent>[
      const Agent(agentId: 'console', name: 'console', status: 'Active'),
      const Agent(
          agentId: 'orchestrator', name: 'orchestrator', status: 'Active'),
      const Agent(agentId: 'worker', name: 'worker', status: 'Active'),
    ];
  }

  @override
  Future<List<TaskItem>> listTasks({String? groupId, String? query}) async => <TaskItem>[];

  @override
  Future<List<Approval>> listApprovals({String? status, int limit = 200, int offset = 0}) async => <Approval>[];

  @override
  Future<List<dynamic>> getList(String path,
      {Map<String, dynamic>? queryParameters}) async {
    if (path != '/agents') return <dynamic>[];
    return <dynamic>[
      <String, dynamic>{
        'agent_id': 'console',
        'name': 'console',
        'status': 'Active',
      },
      <String, dynamic>{
        'agent_id': 'orchestrator',
        'name': 'orchestrator',
        'status': 'Active',
      },
      <String, dynamic>{
        'agent_id': 'worker',
        'name': 'worker',
        'status': 'Active',
      },
    ];
  }
}

/// 种子 + 一个真实成员: 只显示真实成员, 计数只算它。
class _SeedPlusMemberFakeApiClient extends _SeedOnlyFakeApiClient {
  @override
  Future<List<Agent>> listAgents() async {
    return <Agent>[
      ...await super.listAgents(),
      const Agent(agentId: 'alice', name: 'Alice Agent', status: 'Active'),
    ];
  }
}

/// 种子-only + 已完成任务: 转交弹窗不得把种子当目标 Agent。
class _SeedOnlyCompletedFakeApiClient extends _SeedOnlyFakeApiClient {
  @override
  Future<TaskItem> getTask(String id) async {
    return TaskItem(
      taskId: 'task-1',
      agentId: 'alice',
      title: '测试任务',
      status: 'completed',
      taskClass: 'REQUIRED',
      createdAt: DateTime.utc(2026, 12, 7, 7, 0),
      updatedAt: DateTime.utc(2026, 12, 7, 7, 0),
    );
  }
}

/// PR #415 B1: 项目外已连接成员 alice, 项目内 bob。
class _ProjectOutsideConnectedFakeApiClient extends _FakeApiClient {
  @override
  Future<List<Agent>> listAgents() async {
    return <Agent>[
      const Agent(agentId: 'alice', name: 'Alice Agent', status: 'Active'),
      const Agent(agentId: 'bob', name: 'Bob Agent', status: 'Active'),
    ];
  }

  @override
  Future<List<ProjectItem>> listProjects({bool includeArchived = false}) async {
    return const <ProjectItem>[
      ProjectItem(
        projectId: 'p1',
        name: 'Proj',
        memberAgentIds: <String>['bob'],
      ),
    ];
  }
}

/// 主聊槽位指向 suspended 成员: 默认选中必须跳过被拦项。
class _FakeVendorStore extends VendorStore {
  @override
  Future<String> readMainSlot() async => 'sus';

  @override
  Future<void> setVendor(String id, String vendor) async {}

  @override
  Future<void> setRole(String id, String role) async {}
}

/// 主聊槽位指向 alice (#bs6lfl 右键菜单测试)。
class _MainAliceVendorStore extends VendorStore {
  @override
  Future<String> readMainSlot() async => 'alice';

  @override
  Future<void> setVendor(String id, String vendor) async {}

  @override
  Future<void> setRole(String id, String role) async {}
}

/// 连接 agent 表单: 捕获 POST /agents 的请求体。
class _ConnectFakeApiClient extends _SeedOnlyFakeApiClient {
  Map<String, dynamic>? lastPostBody;
  String? lastPostPath;

  @override
  Future<Map<String, dynamic>> post(String path,
      {Object? data, bool retryable = false}) async {
    lastPostPath = path;
    lastPostBody = (data as Map).cast<String, dynamic>();
    return <String, dynamic>{'agent_id': lastPostBody!['agent_id']};
  }
}

/// 批准页待接入: 本体未支持成员不得生成连接码 (计数 createConnectCode)。
class _PendingUnsupportedFakeApiClient extends _FakeApiClient {
  int connectCodeCalls = 0;

  @override
  Future<List<Agent>> listAgents() async {
    return <Agent>[
      const Agent(agentId: 'gemini', name: 'Gemini', status: 'Pending'),
      const Agent(
          agentId: 'perplexity', name: 'Perplexity', status: 'Pending'),
      const Agent(
          agentId: 'alice2',
          name: 'Alice Two',
          status: 'Pending',
          product: 'Gemini'),
    ];
  }

  @override
  Future<List<Approval>> listApprovals({String? status, int limit = 200, int offset = 0}) async => <Approval>[];

  @override
  Future<Map<String, dynamic>> createConnectCode({
    String agentId = '',
    String name = '',
    String vendor = '',
    bool recoverPending = true,
  }) async {
    connectCodeCalls++;
    return <String, dynamic>{'code': 'should-not-happen'};
  }
}

/// PR #341 B-TEST-R4: SSE 页面接线实测用的假流与计数 client。
/// 事件经页面自己的 listen -> _scheduleRefresh, 断言先失效缓存
/// 再触发刷新重拉, 不是直调 invalidateGetCache。
class _FakeEventStream extends EventStream {
  _FakeEventStream() : super(authStore: AuthStore());

  final StreamController<HubEvent> controller =
      StreamController<HubEvent>.broadcast();

  @override
  Stream<HubEvent> get events => controller.stream;

  @override
  Stream<EventStreamStatus> get status =>
      const Stream<EventStreamStatus>.empty();

  @override
  void connect({List<String>? tasks, int? since}) {}

  @override
  Future<void> dispose() async {
    await controller.close();
  }
}

class _SseCountingApiClient extends _FakeApiClient {
  int invalidateCount = 0;
  int listAgentsCount = 0;
  int listApprovalsCount = 0;

  @override
  void invalidateGetCache() {
    invalidateCount++;
    super.invalidateGetCache();
  }

  @override
  Future<List<Agent>> listAgents() {
    listAgentsCount++;
    return super.listAgents();
  }

  @override
  Future<List<Approval>> listApprovals({String? status, int limit = 200, int offset = 0}) {
    listApprovalsCount++;
    return super.listApprovals();
  }
}

// Agents 页目录变高后底部内容在默认首屏外, 相关测试用高视口一屏看全。
void _tallView(WidgetTester tester) {
  tester.view.physicalSize = const Size(1400, 3000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
}

Widget _wrap(Widget page, ApiClient client) {
  return ProviderScope(
    overrides: <Override>[
      apiClientProvider.overrideWithValue(client),
    ],
    // 重建后的页面本身不带 Scaffold, 靠主壳 (main.dart) 的 Scaffold 提供
    // Material 祖先; 测试里同样包一层 Scaffold, 否则 TextField 报
    // "No Material widget found"。
    child: MaterialApp(home: Scaffold(body: page)),
  );
}

void main() {
  for (final Size size in <Size>[const Size(1280, 720), const Size(1920, 1080)]) {
    testWidgets('SettingsPanel fits ${size.width}x${size.height} without overflow',
        (WidgetTester tester) async {
      tester.view.physicalSize = size;
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(
        ProviderScope(
          overrides: <Override>[
            apiClientProvider.overrideWithValue(_SeedOnlyFakeApiClient()),
          ],
          child: MaterialApp(
            home: Scaffold(
              body: SettingsPanel(
                streamStatus: EventStreamStatus.connected,
                streamError: null,
                updates: UpdateService(),
                onRepair: () {},
              ),
            ),
          ),
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));
      expect(tester.takeException(), isNull);
      final Size dialog = tester.getSize(find.byType(GlassPanel).first);
      expect(dialog.width, lessThanOrEqualTo(size.width * 0.9 + 1));
      expect(dialog.height, lessThanOrEqualTo(size.height * 0.9 + 1));
      // 底部按钮固定可见, 不被内容顶出屏幕。
      final Rect done = tester.getRect(find.text('完成'));
      expect(done.bottom, lessThanOrEqualTo(size.height));
      // 订阅区不列种子。
      expect(find.text('console'), findsNothing);
    });
  }

  for (final String blockedName in <String>['Gemini', 'Perplexity']) {
    testWidgets('通用注册输入 $blockedName 被堵, 不发请求不生成码',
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
      await tester.enterText(find.byType(TextField).last, blockedName);
      await tester.pump();
      // slug 命中: 显示不支持说明, 创建成员按钮消失, 无请求发出。
      expect(find.textContaining('本体未支持: 这里不建成员档案'),
          findsOneWidget);
      expect(find.widgetWithText(FilledButton, '创建成员'), findsNothing);
      expect(find.widgetWithText(FilledButton, '创建成员并生成连接码'),
          findsNothing);
      expect(find.widgetWithText(FilledButton, '生成连接码'), findsNothing);
      expect(client.lastPostPath, isNull);
    });
  }

  _registerPagesSmokeTestPart1();
  _registerPagesSmokeTestPart2();
  _registerPagesSmokeTestPart3();
}
