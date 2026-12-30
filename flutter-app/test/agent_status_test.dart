import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/models.dart';
import 'package:octopus/pages/agents_page.dart';
import 'package:octopus/theme/app_theme.dart';

Agent agent(String presence) => Agent(
      agentId: 'wuse',
      name: 'wuse',
      status: 'Active',
      presenceState: presence,
    );

void main() {
  test('presence offline is offline everywhere, not idle', () {
    expect(deriveAgentState(agent('offline'), const [], const []),
        AgentState.offline);
    expect(deriveAgentState(agent('lease_expired'), const [], const []),
        AgentState.offline);
  });
  test('presence online idle, working running', () {
    expect(
        deriveAgentState(agent('online'), const [], const []), AgentState.idle);
    final task =
        TaskItem(taskId: 't1', agentId: 'wuse', title: 'x', status: 'working');
    expect(deriveAgentState(agent('online'), [task], const []),
        AgentState.running);
    // Stale working task cannot resurrect an offline agent.
    expect(deriveAgentState(agent('offline'), [task], const []),
        AgentState.offline);
  });
  test('empty presence is unknown, never idle (status-truth)', () {
    expect(
        deriveAgentState(agent(''), const [], const []), AgentState.unknown);
    expect(deriveAgentState(agent('stale'), const [], const []),
        AgentState.unknown);
    expect(deriveAgentState(agent('unknown'), const [], const []),
        AgentState.unknown);
    const legacyOff = Agent(
        agentId: 'wuse', name: 'wuse', status: 'Active', presence: 'offline');
    expect(deriveAgentState(legacyOff, const [], const []), AgentState.offline);
  });
  test('fleet heartbeat working/blocked is running without Hub task', () {
    final now = DateTime.now().toUtc();
    for (final hb in ['working', 'blocked']) {
      final a = Agent(
          agentId: 'xuse',
          name: 'xuse',
          status: 'Active',
          presenceState: 'online',
          heartbeatStatus: hb,
          heartbeatAt: now,
          heartbeatProgress: '处理主人任务');
      expect(deriveAgentState(a, const [], const []), AgentState.running);
    }
    // Stale heartbeat must not fake busy, and expiry is unknown,
    // never idle (work-session lease, 2026-12-30).
    final stale = Agent(
        agentId: 'xuse',
        name: 'xuse',
        status: 'Active',
        presenceState: 'online',
        heartbeatStatus: 'working',
        heartbeatAt: now.subtract(const Duration(hours: 2)));
    expect(deriveAgentState(stale, const [], const []), AgentState.unknown);
    // Offline still wins over heartbeat.
    final off = Agent(
        agentId: 'xuse',
        name: 'xuse',
        status: 'Active',
        presenceState: 'offline',
        heartbeatStatus: 'working',
        heartbeatAt: now);
    expect(deriveAgentState(off, const [], const []), AgentState.offline);
  });
  test('held unexpired lease is running, expired is not', () {
    final held = Agent(
        agentId: 'guse',
        name: 'guse',
        status: 'Active',
        presenceState: 'online',
        leaseTaskId: 'T-1',
        leaseAttemptId: 'T-1#1',
        leaseExpiresAt: DateTime.now().add(const Duration(minutes: 30)));
    expect(deriveAgentState(held, const [], const []), AgentState.running);
    final expired = Agent(
        agentId: 'guse',
        name: 'guse',
        status: 'Active',
        presenceState: 'online',
        leaseTaskId: 'T-1',
        leaseAttemptId: 'T-1#1',
        leaseExpiresAt: DateTime.now().subtract(const Duration(minutes: 1)));
    expect(deriveAgentState(expired, const [], const []), AgentState.unknown);
    expect(hasActiveLease(expired), isFalse);
  });
  test('work-session lease expiry 16-35m is unknown, not running (B1)',
      () {
    final now = DateTime.utc(2026, 12, 30, 12);
    for (final ageMin in [16, 20, 29, 31, 35]) {
      final a = Agent(
          agentId: 'zuse',
          name: 'zuse',
          status: 'Active',
          presenceState: 'online',
          heartbeatStatus: 'working',
          heartbeatAt: now.subtract(Duration(minutes: ageMin)),
          heartbeatProgress: '处理主人任务',
          workSessionState: 'unknown',
          workSessionLeaseExpiresAt:
              now.subtract(Duration(minutes: ageMin - 15)));
      expect(deriveAgentState(a, const [], const [], now: now),
          AgentState.unknown,
          reason: 'age $ageMin');
    }
    // Lease expiry alone (state not yet refreshed) also degrades.
    final expOnly = Agent(
        agentId: 'zuse',
        name: 'zuse',
        status: 'Active',
        presenceState: 'online',
        heartbeatStatus: 'working',
        heartbeatAt: now.subtract(const Duration(minutes: 16)),
        heartbeatProgress: '处理主人任务',
        workSessionState: 'working',
        workSessionLeaseExpiresAt:
            now.subtract(const Duration(minutes: 1)));
    expect(deriveAgentState(expOnly, const [], const [], now: now),
        AgentState.unknown);
    // Live card lease exempts; fresh idle exempts.
    final cardLease = Agent(
        agentId: 'zuse',
        name: 'zuse',
        status: 'Active',
        presenceState: 'online',
        heartbeatStatus: 'working',
        heartbeatAt: now.subtract(const Duration(minutes: 20)),
        heartbeatProgress: '处理主人任务',
        workSessionState: 'unknown',
        leaseTaskId: 'T-1',
        leaseExpiresAt: now.add(const Duration(minutes: 10)));
    expect(deriveAgentState(cardLease, const [], const [], now: now),
        AgentState.running);
    final freshIdle = Agent(
        agentId: 'zuse',
        name: 'zuse',
        status: 'Active',
        presenceState: 'online',
        heartbeatStatus: 'idle',
        heartbeatAt: now,
        workSessionState: 'unknown');
    expect(deriveAgentState(freshIdle, const [], const [], now: now),
        AgentState.idle);
    // fromJson parses the session fields.
    final parsed = Agent.fromJson(<String, dynamic>{
      'agent_id': 'zuse',
      'status': 'Active',
      'work_session_state': 'unknown',
      'work_session_lease_expires_at': '2026-12-30T11:45:00Z',
    });
    expect(parsed.workSessionState, 'unknown');
    expect(parsed.workSessionLeaseExpiresAt, isNotNull);
  });
  test('heartbeat fields parse from Hub json', () {
    final a = Agent.fromJson(<String, dynamic>{
      'agent_id': 'muse',
      'status': 'Active',
      'presence_state': 'online',
      'heartbeat_status': 'working',
      'heartbeat_at': '2026-12-17T15:25:00Z',
    });
    expect(a.heartbeatStatus, 'working');
    expect(a.heartbeatAt, isNotNull);
  });
  test('suspended/pending never online despite heartbeat', () {
    final susp = Agent(
        agentId: 'wuse',
        name: 'wuse',
        status: 'Suspended',
        presenceState: 'online',
        heartbeatStatus: 'working',
        heartbeatAt: DateTime.now().toUtc());
    expect(deriveAgentState(susp, const [], const []), AgentState.offline);
    const pend = Agent(
        agentId: 'wuse',
        name: 'wuse',
        status: 'Pending',
        presenceState: 'online');
    expect(deriveAgentState(pend, const [], const []), AgentState.waiting);
    // #j7xnag: cancelled Pending profile is Unconnected -> offline,
    // never waiting even if an unrelated approval still pends.
    const unconnected = Agent(
        agentId: 'wuse',
        name: 'wuse',
        status: 'Unconnected',
        presenceState: 'online');
    const approval = Approval(
        approvalId: 'ap1',
        operation: 'agent.admit',
        target: 'wuse',
        status: 'pending');
    expect(deriveAgentState(unconnected, const [], const [approval]),
        AgentState.offline);
  });

  test('heartbeat fail-closed: null/future/unparseable never running (B1)', () {
    final now = DateTime.utc(2026, 12, 17, 12);
    Agent hbAgent(DateTime? at, {String hb = 'working'}) => Agent(
        agentId: 'xuse',
        name: 'xuse',
        status: 'Active',
        presenceState: 'online',
        heartbeatStatus: hb,
        heartbeatAt: at,
        heartbeatProgress: '处理主人任务');
    // at=null (含 Hub 空值/解析失败转 null) 不判忙, 判未知不判空闲。
    expect(deriveAgentState(hbAgent(null), const [], const [], now: now),
        AgentState.unknown);
    expect(hasFreshHeartbeat(hbAgent(null), now: now), isFalse);
    // 未来过头不判忙; 5 分钟内时钟偏差容忍; 边界含 -5/35 分钟。
    expect(
        deriveAgentState(
            hbAgent(now.add(const Duration(days: 365))), const [], const [],
            now: now),
        AgentState.unknown);
    expect(
        deriveAgentState(
            hbAgent(now.add(const Duration(minutes: 6))), const [], const [],
            now: now),
        AgentState.unknown);
    expect(
        deriveAgentState(
            hbAgent(now.add(const Duration(minutes: 5))), const [], const [],
            now: now),
        AgentState.running);
    expect(
        deriveAgentState(hbAgent(now.subtract(const Duration(minutes: 35))),
            const [], const [],
            now: now),
        AgentState.running);
    expect(
        deriveAgentState(hbAgent(now.subtract(const Duration(minutes: 36))),
            const [], const [],
            now: now),
        AgentState.unknown);
    // 非 String / 非法 / 超大 heartbeat_at 解析转 null: working 证据坏了判未知, 不判忙也不判空闲。
    for (final Object bad in <Object>[
      1766000000,
      <String, Object>{'at': '2026-12-17T12:00:00Z'},
      <String>['2026-12-17T12:00:00Z'],
      true,
      'not-a-date',
      '999999999999999999999999999999999999999999999999999999',
    ]) {
      final a = Agent.fromJson(<String, dynamic>{
        'agent_id': 'xuse',
        'status': 'Active',
        'presence_state': 'online',
        'heartbeat_status': 'working',
        'heartbeat_at': bad,
      });
      expect(a.heartbeatAt, isNull, reason: '$bad');
      expect(deriveAgentState(a, const [], const [], now: now),
          AgentState.unknown,
          reason: '$bad');
    }
    // heartbeat_status 非 String 转空串, 不判忙。
    for (final Object bad in <Object>[
      1,
      true,
      <String>['working']
    ]) {
      final a = Agent.fromJson(<String, dynamic>{
        'agent_id': 'xuse',
        'status': 'Active',
        'presence_state': 'online',
        'heartbeat_status': bad,
        'heartbeat_at': '2026-12-17T12:00:00Z',
      });
      expect(deriveAgentState(a, const [], const [], now: now), AgentState.idle,
          reason: '$bad');
    }
  });
  test('lease fail-closed: null/unparseable expiry never running (B1)', () {
    final now = DateTime.utc(2026, 12, 17, 12);
    const noExpiry = Agent(
        agentId: 'guse',
        name: 'guse',
        status: 'Active',
        presenceState: 'online',
        leaseTaskId: 'T-1',
        leaseAttemptId: 'T-1#1');
    expect(deriveAgentState(noExpiry, const [], const [], now: now),
        AgentState.idle);
    expect(hasActiveLease(noExpiry, now: now), isFalse);
    for (final Object bad in <Object>[1766000000, 'junk', true]) {
      final a = Agent.fromJson(<String, dynamic>{
        'agent_id': 'guse',
        'status': 'Active',
        'presence_state': 'online',
        'lease_task_id': 'T-1',
        'lease_attempt_id': 'T-1#1',
        'lease_expires_at': bad,
      });
      expect(a.leaseExpiresAt, isNull, reason: '$bad');
      expect(deriveAgentState(a, const [], const [], now: now), AgentState.idle,
          reason: '$bad');
    }
    // 到期时刻本身不算持有 (isAfter 严格)。
    final atExpiry = Agent(
        agentId: 'guse',
        name: 'guse',
        status: 'Active',
        presenceState: 'online',
        leaseTaskId: 'T-1',
        leaseAttemptId: 'T-1#1',
        leaseExpiresAt: now);
    expect(hasActiveLease(atExpiry, now: now), isFalse);
  });
  test('stale blocked + valid lease: running by lease, label predicate (B2)',
      () {
    final now = DateTime.utc(2026, 12, 17, 12);
    final a = Agent(
        agentId: 'xuse',
        name: 'xuse',
        status: 'Active',
        presenceState: 'online',
        heartbeatStatus: 'blocked',
        heartbeatAt: now.subtract(const Duration(hours: 2)),
        leaseTaskId: 'T-9',
        leaseAttemptId: 'T-9#1',
        leaseExpiresAt: now.add(const Duration(minutes: 30)));
    expect(
        deriveAgentState(a, const [], const [], now: now), AgentState.running);
    // 标签分支靠这两个谓词: 新鲜 blocked 为假 -> 不标卡住待解,
    // 有效租约真 -> 标持有租约。
    expect(hasFreshHeartbeat(a, now: now), isFalse);
    expect(hasActiveLease(a, now: now), isTrue);
    // 新鲜 blocked 才标卡住待解。
    final freshBlocked = Agent(
        agentId: 'xuse',
        name: 'xuse',
        status: 'Active',
        presenceState: 'online',
        heartbeatStatus: 'blocked',
        heartbeatAt: now,
        heartbeatAttemptId: 'T-9#1');
    expect(hasFreshHeartbeat(freshBlocked, now: now), isTrue);
    // 心跳不新鲜且无租约 -> unknown, 不冒充忙也不冒充空闲。
    final staleOnly = Agent(
        agentId: 'xuse',
        name: 'xuse',
        status: 'Active',
        presenceState: 'online',
        heartbeatStatus: 'blocked',
        heartbeatAt: now.subtract(const Duration(hours: 2)));
    expect(deriveAgentState(staleOnly, const [], const [], now: now),
        AgentState.unknown);
  });

  test('member self-report labels: runtime and model, unreported honest', () {
    const cloud = Agent(
      agentId: 'guse',
      runtimeLocation: 'cloud',
      modelName: 'Muse Spark',
      modelProvider: 'Meta',
    );
    expect(cloud.runtimeLabel, '云端常驻');
    expect(cloud.modelLabel, 'Muse Spark · Meta');
    const local = Agent(agentId: 'cursor', runtimeLocation: 'local');
    expect(local.runtimeLabel, '本地');
    expect(local.modelLabel, '未上报');
    const silent = Agent(agentId: 'old');
    expect(silent.runtimeLabel, '未上报');
    expect(silent.modelLabel, '未上报');
    final parsed = Agent.fromJson(<String, dynamic>{
      'agent_id': 'guse',
      'runtime_location': 'cloud',
      'model_name': 'Muse Spark',
      'model_provider': 'Meta',
    });
    expect(parsed.runtimeLocation, 'cloud');
    expect(parsed.modelName, 'Muse Spark');
  });

  group('在线真实性 (主人 2026-12-27): 运行中带任务+心跳, 超时降级', () {
    final now = DateTime.utc(2026, 12, 27, 12);
    Agent mk({
      String hb = '',
      DateTime? at,
      String progress = '',
      String presence = 'online',
      DateTime? seen,
    }) =>
        Agent(
          agentId: 'muse',
          name: 'muse',
          status: 'Active',
          presenceState: presence,
          heartbeatStatus: hb,
          heartbeatAt: at,
          heartbeatProgress: progress,
          lastSeenAt: seen,
        );
    final task =
        TaskItem(taskId: 't1', agentId: 'muse', title: 'x', status: 'working');

    test('自报 working 不带当前任务不判运行', () {
      expect(
          deriveAgentState(mk(hb: 'working', at: now), const [], const [],
              now: now),
          AgentState.idle);
    });
    test('主聊忙碌通用标签判运行, 结束 idle 自动空闲', () {
      expect(
          deriveAgentState(mk(hb: 'working', at: now, progress: '处理主人任务'),
              const [], const [],
              now: now),
          AgentState.running);
      expect(
          deriveAgentState(mk(hb: 'idle', at: now), const [], const [],
              now: now),
          AgentState.idle);
      // 忙碌心跳超时降未知, 不假运行也不假空闲。
      expect(
          deriveAgentState(
              mk(
                  hb: 'working',
                  at: now.subtract(const Duration(minutes: 36)),
                  progress: '处理主人任务'),
              const [],
              const [],
              now: now),
          AgentState.unknown);
    });
    test('旧 working 任务 + 过期 working 心跳降未知 (presence 在线也不假运行/假空闲)', () {
      final a = mk(
          hb: 'working',
          at: now.subtract(const Duration(hours: 3)),
          progress: '旧任务');
      expect(deriveAgentState(a, [task], const [], now: now), AgentState.unknown);
    });
    test('旧 working 任务 + 新鲜 idle 心跳降空闲', () {
      expect(
          deriveAgentState(mk(hb: 'idle', at: now), [task], const [], now: now),
          AgentState.idle);
    });
    test('working 任务 + 新鲜心跳判运行; 离线胜过一切', () {
      expect(
          deriveAgentState(
              mk(hb: 'working', at: now, progress: 'x'), [task], const [],
              now: now),
          AgentState.running);
      expect(
          deriveAgentState(
              mk(hb: 'working', at: now, progress: 'x', presence: 'offline'),
              [task],
              const [],
              now: now),
          AgentState.offline);
    });
    test('最后心跳文案与当前任务标签', () {
      final a = mk(
          hb: 'working',
          at: now.subtract(const Duration(minutes: 5)),
          progress: '处理主人任务');
      expect(currentTaskLabel(a), '处理主人任务');
      expect(lastHeartbeatLabel(a, now: now), '心跳 5 分钟前');
      expect(lastHeartbeatLabel(mk(), now: now), '');
      // keepalive 新鲜但 fleet 心跳陈旧: 文案取较新者, 不报十几天前。
      final staleFleet = mk(
          hb: 'done',
          at: now.subtract(const Duration(days: 12)),
          seen: now.subtract(const Duration(seconds: 30)));
      expect(lastHeartbeatLabel(staleFleet, now: now), '心跳刚刚');
      // fleet 心跳较新时仍取 fleet 心跳。
      final freshFleet = mk(
          hb: 'working',
          at: now.subtract(const Duration(minutes: 2)),
          seen: now.subtract(const Duration(days: 1)));
      expect(lastHeartbeatLabel(freshFleet, now: now), '心跳 2 分钟前');
    });
    test('latestHeartbeatAt 全矩阵 (状态卡与文案共用, #480 sibling)', () {
      final DateTime fresh = now.subtract(const Duration(seconds: 30));
      final DateTime stale = now.subtract(const Duration(days: 12));
      // null/null
      expect(latestHeartbeatAt(mk()), isNull);
      // 仅 fleet / 仅 keepalive
      expect(latestHeartbeatAt(mk(at: stale)), stale);
      expect(latestHeartbeatAt(mk(seen: fresh)), fresh);
      // fleet 陈旧 + keepalive 新鲜 -> keepalive (状态卡不再报12天前)
      expect(latestHeartbeatAt(mk(at: stale, seen: fresh)), fresh);
      // fleet 新鲜 + keepalive 陈旧 -> fleet
      final DateTime fleetFresh = now.subtract(const Duration(minutes: 2));
      final DateTime seenStale = now.subtract(const Duration(days: 1));
      expect(latestHeartbeatAt(mk(at: fleetFresh, seen: seenStale)),
          fleetFresh);
      // equal / 同时刻不同时区表示 -> 同一时刻
      expect(latestHeartbeatAt(mk(at: fresh, seen: fresh)), fresh);
      final DateTime sameMomentLocal = fresh.toLocal();
      expect(
          latestHeartbeatAt(mk(at: fresh, seen: sameMomentLocal))!
              .isAtSameMomentAs(fresh),
          isTrue);
      // 文案与 latestHeartbeatAt 同源: 陈旧 fleet 不盖新鲜 keepalive
      expect(
          lastHeartbeatLabel(mk(at: stale, seen: fresh), now: now), '心跳刚刚');
    });
    test('heartbeat progress/attempt 解析', () {
      final a = Agent.fromJson(<String, dynamic>{
        'agent_id': 'muse',
        'status': 'Active',
        'heartbeat_progress': '处理主人任务',
        'heartbeat_attempt_id': 'T-1#2',
      });
      expect(a.heartbeatProgress, '处理主人任务');
      expect(a.heartbeatAttemptId, 'T-1#2');
    });
  });

  test('status light colors: idle green, running yellow, offline red', () {
    expect(agentStateColor(AgentState.idle), AppColors.statusGreen);
    expect(agentStateColor(AgentState.running), AppColors.statusYellow);
    expect(agentStateColor(AgentState.offline), AppColors.statusRed);
    expect(agentStateColor(AgentState.waiting), AppColors.statusAmber);
    expect(AppColors.statusYellow, isNot(AppColors.statusAmber));
  });
}
