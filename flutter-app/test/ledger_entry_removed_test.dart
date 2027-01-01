import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

// 账本可见入口删除矩阵: 左侧导航 / 保活槽 / 启动页深链 / 设置选项
// 全部不可达; 后端账本表/API/页代码一并删除 (主人确认删表)。
// main.dart 已拆 part 文件: 源码形状断言读主文件 + 各 part 拼接
// (原序), 断言口径与拆分前一致。
String _mainSource() => <String>[
      'lib/main.dart',
      'lib/main_settings_page.dart',
      'lib/main_shell.dart',
      'lib/main_update.dart',
      'lib/main_settings_panel.dart',
    ].map((String p) => File(p).readAsStringSync()).join('\n');

void main() {
  final String main = _mainSource();

  test('left nav has no ledger entry and no ledger page builder', () {
    expect(main, isNot(contains("tr('账本')")));
    expect(main, isNot(contains('LedgerPage(')));
    expect(main, isNot(contains('ledger_page.dart')));
    expect(main, isNot(contains('receipt_long_outlined')));
    // 6 个一级入口: 原 5 个顺序不变 + 首页工作台追加 (#518)。
    for (final String label in <String>['工作台', '任务', '权限', '存储', '连接器', '首页']) {
      expect(main, contains("tr('$label')"), reason: label);
    }
    expect(main, contains('List<int>.filled(6, 0)'));
  });

  test('old startPage ledger values fall back to workspace', () {
    for (final String v in <String>[
      'ledger',
      'budget',
      'budgets',
      'audit',
      'push-health',
    ]) {
      expect(main, contains("case '$v':"), reason: v);
    }
    expect(main, contains('旧启动页偏好落回工作台'));
    // 设置里不再提供账本启动页选项。
    expect(main, isNot(contains("MapEntry<String, String>('ledger'")));
  });

  test('shifted indices: storage 3, connectors 4, home 5', () {
    expect(main, contains('_selectNav(3);'));
    expect(main, contains('visitGeneration: _visitGenerations[4]'));
    // 首页追加 pageIndex 5, 既有索引不动。
    expect(main, contains('visitGeneration: _visitGenerations[5]'));
    expect(main, contains('pageIndex: 5'));
  });

  test('backend ledger pages and API paths are removed', () {
    expect(File('lib/pages/ledger_page.dart').existsSync(), isFalse);
    expect(File('lib/pages/budget_page.dart').existsSync(), isFalse);
    // api_client 已拆 part 文件: 源码形状断言读主文件 + 各 part 拼接。
    final String api = <String>[
          'lib/core/api_client.dart',
          'lib/core/api_client_models.dart',
          'lib/core/api_client_core.dart',
          'lib/core/api_client_agents.dart',
          'lib/core/api_client_account.dart',
          'lib/core/api_client_tasks.dart',
          'lib/core/api_client_memories.dart',
          'lib/core/api_client_fleet.dart',
          'lib/core/api_client_groups.dart',
          'lib/core/api_client_skills.dart',
          'lib/core/api_client_helpers.dart',
        ].map((String p) => File(p).readAsStringSync()).join('\n');
    expect(api, isNot(contains('/costs')));
    expect(api, isNot(contains('/budgets')));
    expect(api, isNot(contains("get('/quota')")));
  });
}
