part of 'quota_display_test.dart';

// move-only 拆分: B9-B12 矩阵 (原文件 2351-3591 行逐字搬移)。
void _registerQuotaMatrix2Groups(
  DateTime now,
  Map<String, dynamic> Function(Map<String, dynamic>) snap,
  QuotaSnapshotView Function(Map<String, dynamic>) one,
) {
  _registerQuotaDisplayTestMatrix2Part1(now, snap, one);
  _registerQuotaDisplayTestMatrix2Part2(now, snap, one);
  _registerQuotaDisplayTestMatrix2Part3(now, snap, one);
}
