import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/time_format.dart';

void main() {
  // 用本地构造时间, toLocal() 后字段不变, 与机器时区无关。
  final DateTime t = DateTime(2026, 1, 2, 3, 4, 5);

  test('twoDigit / formatHourMinute 补零', () {
    expect(twoDigit(3), '03');
    expect(twoDigit(12), '12');
    expect(formatHourMinute(t), '03:04');
  });

  test('formatLocalDateTime 原页面口径 + null 文案', () {
    expect(formatLocalDateTime(t), '2026-01-02 03:04');
    expect(formatLocalDateTime(null), '');
    expect(formatLocalDateTime(null, nullText: '-'), '-');
  });

  test('formatLocalDateTimeSeconds 带秒', () {
    expect(formatLocalDateTimeSeconds(t), '2026-01-02 03:04:05');
    expect(formatLocalDateTimeSeconds(null), '');
  });

  test('formatLocalDate 只日期', () {
    expect(formatLocalDate(t), '2026-01-02');
    expect(formatLocalDate(null, nullText: '-'), '-');
  });

  test('formatLocalMonthDayTime 月日不补零 (群聊口径)', () {
    expect(formatLocalMonthDayTime(t), '1/2 03:04');
    expect(formatLocalMonthDayTime(DateTime(2026, 12, 30, 23, 59)),
        '12/30 23:59');
    expect(formatLocalMonthDayTime(null), '');
  });
}
