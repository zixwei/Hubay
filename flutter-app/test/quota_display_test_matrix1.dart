part of 'quota_display_test.dart';

// move-only 拆分: B5-B8 矩阵 (原文件 937-2350 行逐字搬移)。
void _registerQuotaMatrix1Groups(
  DateTime now,
  Map<String, dynamic> Function(Map<String, dynamic>) snap,
  QuotaSnapshotView Function(Map<String, dynamic>) one,
) {
  _registerQuotaDisplayTestMatrix1Part1(now, snap, one);
  _registerQuotaDisplayTestMatrix1Part2(now, snap, one);
  _registerQuotaDisplayTestMatrix1Part3(now, snap, one);
}
