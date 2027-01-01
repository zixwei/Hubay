import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/l10n.dart';
import 'package:octopus/core/quota_display.dart';
import 'package:octopus/core/quota_attested_tables.dart';
import 'package:octopus/core/quota_fold_tables.dart';
import 'package:octopus/widgets/quota_snapshot_row.dart';

part 'quota_display_test_core.dart';
part 'quota_display_test_matrix1.dart';
part 'quota_display_test_matrix2.dart';
part 'quota_display_test_matrix3.dart';
part 'quota_display_test_matrix1_part1.dart';
part 'quota_display_test_matrix1_part2.dart';
part 'quota_display_test_matrix1_part3.dart';
part 'quota_display_test_matrix2_part1.dart';
part 'quota_display_test_matrix2_part2.dart';
part 'quota_display_test_matrix2_part3.dart';

/// 卡4 (#m3anys 段B) 变体矩阵: fixture 按 #303 GET /dispatch/quota
/// snapshots[] 形状构造 (真账号 UNKNOWN, 不连真 Hub)。
void main() {
  final DateTime now = DateTime.utc(2026, 12, 19, 2);

  setUp(() => appLanguage.value = 'zh-CN');
  tearDown(() => appLanguage.value = 'zh-CN');

  Map<String, dynamic> snap(Map<String, dynamic> over) => <String, dynamic>{
        'agent_id': 'xuse',
        'account_ref': 'acct-a',
        'provider': 'manus',
        'source': 'official-api',
        'status': 'fresh',
        'degraded': false,
        'error': null,
        'remaining_ratio': 0.4,
        'last_remaining_ratio': 0.4,
        'remaining': 400,
        'limit': 1000,
        'unit': 'credits',
        'reset_at': '2026-12-21T02:00:00Z',
        'observed_at': '2026-12-19T01:00:00Z',
        'age_hours': 1.0,
        ...over,
      };

  QuotaSnapshotView one(Map<String, dynamic> over) =>
      parseQuotaSnapshots(<String, dynamic>{
        'snapshots': <dynamic>[snap(over)],
      }).single;

  _registerQuotaCoreGroups(now, snap, one);
  _registerQuotaMatrix1Groups(now, snap, one);
  _registerQuotaMatrix2Groups(now, snap, one);
  _registerQuotaMatrix3Groups(now, snap, one);
}
