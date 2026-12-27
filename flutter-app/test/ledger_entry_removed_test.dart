import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

// 账本可见入口删除矩阵: 左侧导航 / 保活槽 / 启动页深链 / 设置选项
// 全部不可达; 后端账本表/API/页代码一并删除 (主人确认删表)。
void main() {
  final String main = File('lib/main.dart').readAsStringSync();

  test('left nav has no ledger entry and no ledger page builder', () {
    expect(main, isNot(contains("tr('账本')")));
    expect(main, isNot(contains('LedgerPage(')));
    expect(main, isNot(contains('ledger_page.dart')));
    expect(main, isNot(contains('receipt_long_outlined')));
    // 剩 5 个一级入口, 顺序不变 (账本位移除后存储/连接器前移)。
    for (final String label in <String>['工作台', '任务', '权限', '存储', '连接器']) {
      expect(main, contains("tr('$label')"), reason: label);
    }
    expect(main, contains('List<int>.filled(5, 0)'));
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

  test('shifted indices: storage 3, connectors 4, memory top bar 3', () {
    expect(main, contains('_selectNav(3);'));
    expect(main, isNot(contains('_selectNav(4);')));
    expect(main, isNot(contains('_visitGenerations[5]')));
    expect(main, contains('visitGeneration: _visitGenerations[4]'));
  });

  test('backend ledger pages and API paths are removed', () {
    expect(File('lib/pages/ledger_page.dart').existsSync(), isFalse);
    expect(File('lib/pages/budget_page.dart').existsSync(), isFalse);
    final String api = File('lib/core/api_client.dart').readAsStringSync();
    expect(api, isNot(contains('/costs')));
    expect(api, isNot(contains('/budgets')));
    expect(api, isNot(contains("get('/quota')")));
  });
}
