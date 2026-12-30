/// 前端共用时间格式单一源 (代码地图 §2: 共用核心 core/)。
///
/// 页面只引用这里, 不再各写一份 _formatTime/_fmtTime。每个函数
/// 保持抽取前各页面的原样输出 (含 null 文案与是否补零), 改格式
/// 只改这一处。无 UI、无 l10n 依赖, core/pages/widgets 都可引。

/// 两位补零: 3 -> '03', 12 -> '12'。
String twoDigit(int value) => value.toString().padLeft(2, '0');

/// 本地 'HH:mm'。不做时区转换, 调用方先 toLocal() 或传本地时间。
String formatHourMinute(DateTime value) =>
    '${twoDigit(value.hour)}:${twoDigit(value.minute)}';

/// 本地 'YYYY-MM-DD HH:mm'; null 回 [nullText] (各页原有 '-' 或 '')。
String formatLocalDateTime(DateTime? value, {String nullText = ''}) {
  if (value == null) return nullText;
  final DateTime local = value.toLocal();
  return '${local.year}-${twoDigit(local.month)}-${twoDigit(local.day)} '
      '${formatHourMinute(local)}';
}

/// 本地 'YYYY-MM-DD HH:mm:ss' (审计/任务详情原 substring 口径)。
String formatLocalDateTimeSeconds(DateTime? value, {String nullText = ''}) {
  if (value == null) return nullText;
  return value.toLocal().toString().substring(0, 19);
}

/// 本地 'YYYY-MM-DD'; null 回 [nullText]。
String formatLocalDate(DateTime? value, {String nullText = ''}) {
  if (value == null) return nullText;
  final DateTime local = value.toLocal();
  return '${local.year}-${twoDigit(local.month)}-${twoDigit(local.day)}';
}

/// 本地 'M/D HH:mm' (月日不补零, 群聊原口径); null 回 [nullText]。
String formatLocalMonthDayTime(DateTime? value, {String nullText = ''}) {
  if (value == null) return nullText;
  final DateTime local = value.toLocal();
  return '${local.month}/${local.day} ${formatHourMinute(local)}';
}
