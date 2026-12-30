import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/models.dart';
import 'package:octopus/core/seed_agents.dart';

void main() {
  test('kSeedAgentIds 原三种子', () {
    expect(kSeedAgentIds, <String>{'console', 'orchestrator', 'worker'});
  });

  test('isDisplayMember 种子隐藏, 真实成员展示', () {
    expect(isDisplayMember(const Agent(agentId: 'console')), isFalse);
    expect(isDisplayMember(const Agent(agentId: 'orchestrator')), isFalse);
    expect(isDisplayMember(const Agent(agentId: 'worker')), isFalse);
    expect(isDisplayMember(const Agent(agentId: 'zuse')), isTrue);
    expect(isDisplayMember(const Agent(agentId: '')), isTrue);
  });
}
