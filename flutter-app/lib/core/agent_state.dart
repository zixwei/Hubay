import 'models.dart';
import 'l10n.dart';

/// 两端统一的四种 agent 状态 (§4.3), 全 app 单一规则 (#hm5vqj):
/// 成员行文字/状态点/计数/项目看板 chip 都从这里派生, 不许各写一份。
enum AgentState { running, idle, waiting, offline, unknown }

String agentStateLabel(AgentState s) {
  switch (s) {
    case AgentState.running:
      return tr('运行中');
    case AgentState.idle:
      return tr('空闲');
    case AgentState.waiting:
      return tr('等批准');
    case AgentState.offline:
      return tr('离线');
    case AgentState.unknown:
      return tr('未知');
  }
}

/// fleet 心跳是否新鲜: 状态 working/blocked 且时间在
/// [-5min, 35min] 内 (容忍小幅时钟偏差)。时间缺失/解析失败
/// (models 层转 null)/未来过头一律不新鲜, 不许 fail-open 判忙。
/// 派生与状态行标签共用本谓词, 不许各写一份 (wuse #321 B1/B2)。
bool hasFreshHeartbeat(Agent agent, {DateTime? now}) {
  final String hb = agent.heartbeatStatus.toLowerCase();
  if (hb != 'working' && hb != 'blocked') return false;
  return hasFreshHeartbeatAt(agent, now: now);
}

/// 心跳时间本身是否新鲜 (不看状态): idle/done 新鲜心跳说明成员
/// 刚报过空闲, 旧 working 任务状态已过期, 不许假运行。
bool hasFreshHeartbeatAt(Agent agent, {DateTime? now}) {
  final DateTime? at = agent.heartbeatAt;
  if (at == null) return false;
  final Duration age = (now ?? DateTime.now()).toUtc().difference(at.toUtc());
  return age >= const Duration(minutes: -5) &&
      age <= const Duration(minutes: 35);
}

/// 当前任务标签: 心跳 progress 优先 (主聊忙碌为通用「处理主人任务」),
/// 其次心跳 attempt / 租约 attempt。空 = 没带当前任务。
String currentTaskLabel(Agent agent) {
  if (agent.heartbeatProgress.trim().isNotEmpty) {
    return agent.heartbeatProgress.trim();
  }
  if (agent.heartbeatAttemptId.isNotEmpty) return agent.heartbeatAttemptId;
  return agent.leaseAttemptId;
}

/// 最后心跳相对时间文案: 取 fleet 心跳 (heartbeatAt, G-35 自报) 与
/// keepalive (lastSeenAt, /agents/{id}/heartbeat) 两者较新者。只认
/// heartbeatAt 会把天天 keepalive 的成员报成心跳十几天前 (2026-12-28
/// 主人截图 xuse 离线心跳12天前, 实 last_seen 刚刚)。都没有返回空串。
/// 最近一次心跳时刻: fleet 心跳 (heartbeatAt) 与 keepalive
/// (lastSeenAt) 两者较新者, 都没有返回 null。心跳文案与队员
/// 状态卡最近心跳行共用本函数, 不许各写一份 (wuse #480
/// B-SIBLING-STATUS-CARD: 状态卡曾只认 heartbeatAt 优先, 陈旧
/// fleet 值盖住新鲜 keepalive 报12天前)。
DateTime? latestHeartbeatAt(Agent agent) {
  final DateTime? hb = agent.heartbeatAt;
  final DateTime? seen = agent.lastSeenAt;
  if (hb == null) return seen;
  if (seen == null) return hb;
  return hb.isAfter(seen) ? hb : seen;
}

String lastHeartbeatLabel(Agent agent, {DateTime? now}) {
  final DateTime? at = latestHeartbeatAt(agent);
  if (at == null) return '';
  final Duration age = (now ?? DateTime.now()).toUtc().difference(at.toUtc());
  if (age < const Duration(minutes: 1)) return tr('心跳刚刚');
  if (age < const Duration(hours: 1)) {
    return trf('心跳 {0} 分钟前', <Object?>[age.inMinutes]);
  }
  if (age < const Duration(days: 1)) {
    return trf('心跳 {0} 小时前', <Object?>[age.inHours]);
  }
  return trf('心跳 {0} 天前', <Object?>[age.inDays]);
}

/// 是否持有未到期租约: 须有任务且到期时间存在且未到期。
/// 到期时间缺失/解析失败不算持有, 不许 fail-open 判忙。
bool hasActiveLease(Agent agent, {DateTime? now}) {
  final DateTime? expiry = agent.leaseExpiresAt;
  return agent.leaseTaskId.isNotEmpty &&
      expiry != null &&
      expiry.isAfter(now ?? DateTime.now());
}

/// 只用 GET /agents、/tasks、/approvals 派生 (§4.3)。
AgentState deriveAgentState(
  Agent agent,
  List<TaskItem> tasks,
  List<Approval> approvals, {
  DateTime? now,
}) {
  final String status = agent.status.toLowerCase();
  // #j7xnag: owner cancelled a Pending connection; profile retained as
  // Unconnected (go-connect can reconnect), never waiting/online.
  if (status == 'suspended' || status == 'unconnected') {
    return AgentState.offline;
  }
  final bool hasPendingApproval = approvals.any(
    (Approval a) => a.status == 'pending' && a.target == agent.agentId,
  );
  if (status == 'pending' || hasPendingApproval) return AgentState.waiting;
  if (status != 'active') return AgentState.offline;
  // Hub presence decides online/offline everywhere. An Active agent whose
  // presence is offline/lease_expired is offline, never counted idle while
  // its row says 离线. Old Hub (no presence_state) falls back to the legacy
  // presence field, then to task-derived state.
  if (agent.presenceState == 'offline' ||
      agent.presenceState == 'lease_expired' ||
      (agent.presenceState.isEmpty && agent.presence == 'offline')) {
    return AgentState.offline;
  }
  // 状态真实性契约: stale/unknown 证据不判空闲。stale 是
  // last-good 带 as_of, unknown 是无报告; 两者都显未知, 除非
  // 下面有新鲜心跳/租约/在线任务作证 (那些路径先于默认返回)。
  final bool truthUnknown = agent.presenceState == 'stale' ||
      agent.presenceState == 'unknown' ||
      agent.truthFreshness == 'unknown' ||
      agent.truthFreshness == 'stale';
  final bool working = tasks.any(
    (TaskItem t) => t.agentId == agent.agentId && t.status == 'working',
  );
  // 在线真实性 (主人 2026-12-27): 运行中必须带当前任务 + 最后心跳,
  // 超时自动降未知/离线, 不许假运行。自报 working 心跳已过期
  // (>35min), 或刚报 idle/done, 都说明旧 working 任务状态过期,
  // 即使 keepalive 让 presence 还在线也不判运行。
  final String hb = agent.heartbeatStatus.toLowerCase();
  final bool hbStaleWorking = (hb == 'working' || hb == 'blocked') &&
      !hasFreshHeartbeatAt(agent, now: now);
  final bool hbFreshIdle =
      (hb == 'idle' || hb == 'done') && hasFreshHeartbeatAt(agent, now: now);
  // B1 (wuse #574): consume the server work-session lease. Lease
  // expiry (beat+15m) is unknown even while the heartbeat is still
  // inside the 35m freshness window -- session unknown / lease
  // expiry outranks hbFresh running. Only a fresh idle/done or a
  // live card lease exempts.
  final DateTime? sessionLeaseExpiry = agent.workSessionLeaseExpiresAt;
  final bool sessionUnknown = (hb == 'working' || hb == 'blocked') &&
      (agent.workSessionState.toLowerCase() == 'unknown' ||
          (sessionLeaseExpiry != null &&
              !sessionLeaseExpiry.isAfter(now ?? DateTime.now())));
  if (sessionUnknown &&
      !hbFreshIdle &&
      !hasActiveLease(agent, now: now)) {
    return AgentState.unknown;
  }
  if (working && !hbStaleWorking && !hbFreshIdle) {
    // Hub working 任务 = 当前任务; presence online 本身以
    // last_seen 新鲜为据。旧 Hub 无 presence 时要新鲜心跳/租约作证。
    if (agent.presenceState == 'online' ||
        hasFreshHeartbeat(agent, now: now) ||
        hasActiveLease(agent, now: now)) {
      return AgentState.running;
    }
    return truthUnknown ? AgentState.unknown : AgentState.idle;
  }
  // 无 Hub working 任务时靠 fleet 心跳: 必须新鲜且带当前任务
  // (progress/attempt), 光自报 working 不带任务不判运行。
  // 主聊派任务同步忙碌走 progress=「处理主人任务」通用标签,
  // 不露内容, 结束报 idle 自动空闲。
  if (hasFreshHeartbeat(agent, now: now) &&
      currentTaskLabel(agent).isNotEmpty) {
    return AgentState.running;
  }
  if (hasActiveLease(agent, now: now) && !hbFreshIdle) {
    return AgentState.running;
  }
  // Work-session lease expired/stale (2026-12-30): unknown, never
  // idle. A fresh keepalive (presence online) only proves the
  // watcher lives; it must not flip an expired busy report to
  // idle. Only an explicit fresh idle/done releases to idle.
  if (hbStaleWorking && !hbFreshIdle) {
    return AgentState.unknown;
  }
  final DateTime? leaseExpiry = agent.leaseExpiresAt;
  if (agent.leaseTaskId.isNotEmpty &&
      leaseExpiry != null &&
      !leaseExpiry.isAfter(now ?? DateTime.now()) &&
      !hbFreshIdle) {
    return AgentState.unknown;
  }
  // 空闲必须有证据: 在线 (last_seen 新鲜) 或新鲜 idle/done
  // 心跳。无证据/旧 Hub 缺字段一律未知, 不默认空闲。
  if (hbFreshIdle || agent.presenceState == 'online') {
    return AgentState.idle;
  }
  if (truthUnknown ||
      (agent.presenceState.isEmpty && agent.presence.isEmpty)) {
    return AgentState.unknown;
  }
  return AgentState.idle;
}
