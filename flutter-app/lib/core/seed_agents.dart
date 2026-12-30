import 'models.dart';

/// 内嵌 Hub 预置的系统/演示种子 (fleet-kit/start_hub.py DEMO_AGENTS):
/// console 是客户端的系统发送者, orchestrator/worker 是 demo 键对应的
/// 占位行。它们不是用户连接的成员, 不进成员列表、不计数、不占主聊
/// 槽位。Hub 侧预置保留 (冒烟与建任务流程依赖), 只在 UI 层隐藏;
/// 已装用户数据库里的旧种子行也一并藏掉。注意不能按 is_demo 过滤:
/// is_demo 标的是整个 demo-tenant, 用户自己添加的成员也在该租户。
const Set<String> kSeedAgentIds = <String>{
  'console',
  'orchestrator',
  'worker',
};

/// 是否作为真实成员展示。
bool isDisplayMember(Agent agent) => !kSeedAgentIds.contains(agent.agentId);
