import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';

import 'app_log.dart';
import 'peripheral_plugin.dart';

/// 本地崩溃诊断日志 (卡 B, 设计稿第 3/6 节): Windows 不做
/// Crashlytics, 本地环形缓冲 JSONL 先行。
///
/// 口径:
/// - 默认关 / 同意先行: [enabled] 为 false 时零写入, 不建目录不建文件。
///   同意开关复用现有偏好 permDiagnostics (默认 false), 由 main 注入。
/// - 不出境: 只落本机文件, 导出诊断包也只是生成本地文件/字符串,
///   用户主动发送才离开本机; 本模块没有任何网络代码。
/// - 无密钥无正文 (结构性保证, 不是靠事后过滤):
///   只存时间/来源/上下文标签/异常类型/堆栈符号, **不存异常消息**
///   (消息可能内嵌任务标题/消息正文/密钥), 上下文只接受代码标签
///   字符集, 堆栈只留符号名不留文件路径 (路径含用户名)。
///   写入前再过 app_log 的 [sanitizeLogText] 脱敏管线兜底,
///   导出时白名单重建字段并再次脱敏 (防旧文件/被篡改文件带出脏数据)。
/// - 环形缓冲: 条数与文件字节双上限, 超限丢最旧。
/// - 永不抛错: 落盘失败只记 app_log 内存日志, 不影响崩溃处理本身,
///   不吞原异常 (全局 handler 链式调用原 handler, 见
///   [installCrashLocalLogHandlers])。
class CrashLocalLog {
  CrashLocalLog({
    File? file,
    this.enabled = false,
    this.appVersion = '',
    this.maxEntries = 200,
    this.maxBytes = 256 * 1024,
    DateTime Function()? clock,
    Map<String, String>? environment,
  }) : _file = file ?? defaultLogFile(environment),
       _clock = clock ?? DateTime.now;

  /// 全局单例: main 启动时装 handler 并按同意偏好置 [enabled]。
  static final CrashLocalLog instance = CrashLocalLog();

  /// 同意开关。false = 零写入 (默认)。
  bool enabled;

  /// 导出诊断包时标注的 app 版本 (main 注入 kAppVersion)。
  String appVersion;

  /// 环形缓冲条数上限。
  final int maxEntries;

  /// 环形缓冲文件字节上限。
  final int maxBytes;

  final File? _file;
  final DateTime Function() _clock;

  /// 崩溃风暴去重: 同 kind+context+error_type 在窗口内只记一条,
  /// 防 build 错误循环把同步落盘打成卡顿/轮转 churn (AMD 评审)。
  String? _lastKey;
  DateTime? _lastAt;
  static const Duration _dedupeWindow = Duration(seconds: 5);

  /// 日志文件路径 (无可用数据目录时为 null, 此时恒不写)。
  String? get filePath => _file?.path;

  /// 默认落盘位置: %APPDATA%\Octopus\crash-local-log.jsonl,
  /// 与 auth_store 的 hub-connection.json 同目录机制。
  /// APPDATA 未设置 (非 Windows/异常环境) 返回 null, 不猜路径不写。
  static File? defaultLogFile([Map<String, String>? environment]) {
    final String? appData = (environment ?? Platform.environment)['APPDATA']
        ?.trim();
    if (appData == null || appData.isEmpty) return null;
    return File('$appData\\Octopus\\crash-local-log.jsonl');
  }

  /// 记录一条未处理异常。关闭/无路径时零写入; 任何内部失败都不抛。
  ///
  /// [kind] 来源标签: flutter / platform / manual。
  /// [context] 代码上下文标签 (只接受 [A-Za-z0-9_.\-/ ] 且 <=64 字符,
  /// 否则记 unknown-context, 防正文借上下文落盘)。
  void record(String kind, String context, Object error, [StackTrace? stack]) {
    if (!enabled) return;
    final File? file = _file;
    if (file == null) return;
    try {
      final String safeKind = _safeLabel(kind, 'unknown');
      final String safeContext = _safeLabel(context, 'unknown-context');
      // 只记类型不记消息: 消息可能内嵌正文/密钥, 结构性排除。
      final String errorType = _safeTypeName(error.runtimeType.toString());
      final DateTime now = _clock();
      final String key = '$safeKind|$safeContext|$errorType';
      final DateTime? lastAt = _lastAt;
      if (key == _lastKey &&
          lastAt != null &&
          now.difference(lastAt) < _dedupeWindow) {
        return;
      }
      final Map<String, Object?> entry = <String, Object?>{
        'ts': now.toUtc().toIso8601String(),
        'kind': safeKind,
        'context': safeContext,
        'error_type': errorType,
        'stack': _stackSymbols(stack),
      };
      final String line = jsonEncode(entry);
      file.parent.createSync(recursive: true);
      // 崩溃写一半的残尾无换行: 先补换行隔离残行, 新条目独立成行
      // 不被残尾吞掉 (B-CORRUPT-LINE)。
      if (file.existsSync() && file.lengthSync() > 0) {
        final RandomAccessFile raf = file.openSync();
        try {
          raf.setPositionSync(file.lengthSync() - 1);
          if (raf.readByteSync() != 0x0A) {
            file.writeAsStringSync('\n', mode: FileMode.append, flush: true);
          }
        } finally {
          raf.closeSync();
        }
      }
      file.writeAsStringSync('$line\n', mode: FileMode.append, flush: true);
      _lastKey = key;
      _lastAt = now;
      _trim(file);
    } catch (e, st) {
      // 诊断日志自身失败绝不影响主流程/崩溃处理。
      logSwallowed('crash_local_log.record', e, st);
    }
  }

  /// 导出诊断包字符串 (JSON): 生成时间/app 版本/OS/条目。
  /// 条目白名单重建 + 再次脱敏, 文件里的未知字段/脏数据带不出去。
  /// 关闭状态也可导出 (用户主动动作; 无文件时条目为空)。
  String exportDiagnosticBundle() {
    List<Map<String, Object?>> entries = _readEntries()
        .map(_whitelistEntry)
        .whereType<Map<String, Object?>>()
        .toList(growable: false);
    // 导出上限 (B-EXPORT-FORMAT): 被塞超大文件也只出最新 maxEntries 条。
    if (entries.length > maxEntries) {
      entries = entries.sublist(entries.length - maxEntries);
    }
    final Map<String, Object?> bundle = <String, Object?>{
      'bundle': 'hubay-local-diagnostics',
      'generated_at': _clock().toUtc().toIso8601String(),
      'app_version': sanitizeLogText(appVersion),
      'os': sanitizeLogText(
        '${Platform.operatingSystem} ${Platform.operatingSystemVersion}',
      ),
      'entry_count': entries.length,
      'entries': entries,
    };
    return const JsonEncoder.withIndent('  ').convert(bundle);
  }

  /// 导出诊断包到本地文件并返回文件; 失败返回 null 不抛。
  /// 默认目录与日志同目录 (%APPDATA%\Octopus), 无数据目录时
  /// 落系统临时目录, 保证用户点导出总有文件可拿。
  File? exportDiagnosticBundleToFile([Directory? directory]) {
    try {
      final Directory dir = directory ?? _file?.parent ?? Directory.systemTemp;
      dir.createSync(recursive: true);
      final String stamp = _clock()
          .toUtc()
          .toIso8601String()
          .replaceAll(RegExp(r'[^0-9]'), '')
          .substring(0, 14);
      final File out = File(
        '${dir.path}${Platform.pathSeparator}hubay-diagnostics-$stamp.json',
      );
      out.writeAsStringSync(exportDiagnosticBundle(), flush: true);
      return out;
    } catch (e, st) {
      logSwallowed('crash_local_log.export', e, st);
      return null;
    }
  }

  /// 清除本地日志 (撤回同意时调用)。失败不抛。
  void clear() {
    try {
      final File? file = _file;
      if (file != null && file.existsSync()) file.deleteSync();
      // 轮转临时文件是全文副本, 撤回同意一并删 (B-CLEAR-TMP)。
      if (file != null) {
        final File tmp = File('${file.path}.tmp');
        if (tmp.existsSync()) tmp.deleteSync();
      }
    } catch (e, st) {
      logSwallowed('crash_local_log.clear', e, st);
    }
  }

  /// 超限轮转: 条数或字节超上限时重写文件, 只留最新且装得下的条目。
  void _trim(File file) {
    final int length = file.lengthSync();
    if (length <= maxBytes) {
      // 字节未超限时仍可能条数超限 (小条目), 数一遍行数。
      final List<String> lines = _readLines(file);
      if (lines.length <= maxEntries) return;
      _rewrite(file, lines);
      return;
    }
    _rewrite(file, _readLines(file));
  }

  void _rewrite(File file, List<String> lines) {
    List<String> kept = lines;
    if (kept.length > maxEntries) {
      kept = kept.sublist(kept.length - maxEntries);
    }
    // 从最旧开始丢, 直到字节装得下 (至少留最新一条)。
    int bytes = kept.fold<int>(
      0,
      (int a, String l) => a + utf8.encode(l).length + 1,
    );
    int drop = 0;
    while (bytes > maxBytes && drop < kept.length - 1) {
      bytes -= utf8.encode(kept[drop]).length + 1;
      drop++;
    }
    if (drop > 0) kept = kept.sublist(drop);
    // 原子重写: 写同目录临时文件再 rename 覆盖, 崩溃/断电不留半截
    // 主文件 (AMD 评审); rename 失败降级直写, 不丢最新条目。
    final String content = kept.isEmpty ? '' : '${kept.join('\n')}\n';
    final File tmp = File('${file.path}.tmp');
    try {
      tmp.writeAsStringSync(content, flush: true);
      tmp.renameSync(file.path);
    } catch (_) {
      try {
        if (tmp.existsSync()) tmp.deleteSync();
      } catch (_) {
        // 临时文件残留无害, 下次轮转覆盖。
      }
      file.writeAsStringSync(content, flush: true);
    }
  }

  List<String> _readLines(File file) {
    if (!file.existsSync()) return <String>[];
    // 按字节切行逐行严格 UTF-8 解码 (B-CORRUPT-LINE): 一行坏字节
    // (崩溃撕裂多字节/被塞二进制) 只跳该行, 不拖垮全部导出与轮转。
    final List<int> bytes = file.readAsBytesSync();
    final List<String> out = <String>[];
    int start = 0;
    for (int i = 0; i <= bytes.length; i++) {
      if (i == bytes.length || bytes[i] == 0x0A) {
        if (i > start) {
          try {
            final String line = utf8.decode(bytes.sublist(start, i)).trim();
            if (line.isNotEmpty) out.add(line);
          } catch (_) {
            // 不可解码行跳过。
          }
        }
        start = i + 1;
      }
    }
    return out;
  }

  List<Map<String, Object?>> _readEntries() {
    final File? file = _file;
    if (file == null) return <Map<String, Object?>>[];
    try {
      final List<Map<String, Object?>> out = <Map<String, Object?>>[];
      for (final String line in _readLines(file)) {
        try {
          final Object? decoded = jsonDecode(line);
          if (decoded is Map) {
            out.add(
              decoded.map(
                (Object? k, Object? v) =>
                    MapEntry<String, Object?>(k.toString(), v),
              ),
            );
          }
        } catch (_) {
          // 坏行 (崩溃写一半) 跳过, 其余条目照常导出。
        }
      }
      return out;
    } catch (e, st) {
      logSwallowed('crash_local_log.read', e, st);
      return <Map<String, Object?>>[];
    }
  }

  /// 导出白名单 + 逐字段格式校验 (B-EXPORT-FORMAT): 已知字段被塞
  /// 正文/密钥也带不出去。ts 非严格 ISO-8601 UTC 整条丢弃;
  /// kind/context 代码标签; error_type 类型名字符集无空格;
  /// 堆栈帧符号字符集无空格限长, 不合格帧丢弃。
  Map<String, Object?>? _whitelistEntry(Map<String, Object?> raw) {
    String str(String key) {
      final Object? v = raw[key];
      return v is String ? v : '';
    }

    final String ts = str('ts');
    if (!RegExp(
          r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$',
        ).hasMatch(ts) ||
        DateTime.tryParse(ts) == null) {
      return null;
    }
    final Object? rawStack = raw['stack'];
    final List<String> stack = <String>[
      if (rawStack is List)
        for (final Object? frame in rawStack.take(20))
          if (frame is String && _isStackSymbol(frame)) frame,
    ];
    return <String, Object?>{
      'ts': ts,
      'kind': _safeLabel(str('kind'), 'unknown'),
      'context': _safeLabel(str('context'), 'unknown-context'),
      'error_type': _safeTypeName(str('error_type')),
      'stack': stack,
    };
  }

  /// 堆栈符号帧: 无空格符号字符集, 限长, 且脱敏无变化。
  static bool _isStackSymbol(String frame) {
    if (frame.isEmpty || frame.length > 200) return false;
    if (!RegExp(r'^[A-Za-z0-9_.$<>\[\]()]+$').hasMatch(frame)) return false;
    return sanitizeLogText(frame) == frame;
  }

  /// 路径二次 scrub (AMD 评审): 无括号帧也可能带 file:// URI /
  /// Windows 盘符路径 / home 路径, 整段去掉防用户名落盘。
  static String _scrubPaths(String value) {
    return value
        .replaceAll(RegExp(r'file://\S+'), '<path>')
        .replaceAll(RegExp(r'[A-Za-z]:\\[^\s:]+'), '<path>')
        .replaceAll(RegExp(r'/(?:Users|home)/[^\s:]+'), '<path>');
  }

  /// 异常类型名净化: 只留类型名字符集, 其余替换。
  static String _safeTypeName(String value) {
    final String v = value.trim();
    if (v.isEmpty || v.length > 128) return 'UnknownError';
    if (!RegExp(r'^[A-Za-z_][A-Za-z0-9_<>,.]*$').hasMatch(v)) {
      return 'UnknownError';
    }
    return sanitizeLogText(v) == v ? v : 'UnknownError';
  }

  /// 代码标签校验 (B-LABEL-WRITE): 无空格代码标签字符集 +
  /// 写入时脱敏一致性, 凭据形态/ASCII 正文短语一律替换, 不落盘。
  static String _safeLabel(String value, String fallback) {
    final String v = value.trim();
    if (v.isEmpty || v.length > 64) return fallback;
    if (!RegExp(r'^[A-Za-z][A-Za-z0-9_.\-/]*$').hasMatch(v)) return fallback;
    return sanitizeLogText(v) == v ? v : fallback;
  }

  /// 堆栈只留符号名: 去掉 "(file:///...:行:列)" 位置段
  /// (路径含用户名), 最多 20 帧, 每帧过脱敏管线。
  static List<String> _stackSymbols(StackTrace? stack) {
    if (stack == null) return <String>[];
    final List<String> out = <String>[];
    for (final String rawLine in stack.toString().split('\n')) {
      if (out.length >= 20) break;
      String line = rawLine.trim();
      if (line.isEmpty) continue;
      final int paren = line.indexOf(' (');
      if (paren > 0) line = line.substring(0, paren);
      // 去掉帧号前缀 "#12 "。
      line = line.replaceFirst(RegExp(r'^#\d+\s+'), '');
      if (line.isEmpty) continue;
      final String symbol = sanitizeLogText(_scrubPaths(line));
      if (_isStackSymbol(symbol)) out.add(symbol);
    }
    return out;
  }
}

/// 卡 E Sentry 适配共用同一套净化口径 (不另写一份, 防漂移):
/// 堆栈只留符号 / 异常只留类型名 / 代码标签校验。
List<String> crashStackSymbols(StackTrace? stack) =>
    CrashLocalLog._stackSymbols(stack);

String crashSafeTypeName(String value) =>
    CrashLocalLog._safeTypeName(value);

String crashSafeLabel(String value, String fallback) =>
    CrashLocalLog._safeLabel(value, fallback);

/// 安装全局未处理异常捕获, 与现有错误处理衔接:
/// - FlutterError.onError: 先记本地日志, 再链式调用原 handler
///   (无原 handler 时走默认 presentError), 不吞错不改变呈现行为。
/// - PlatformDispatcher.onError: 先记本地日志, 再链式调用原 handler;
///   无原 handler 时返回 false 表示未处理, 保持默认行为 (不吞错)。
/// - 卡 E 接线 (wuse B-WIRING): [crashPortProvider] 给出已装配的
///   崩溃上报端口时, 同一异常异步 captureException; 端口内部
///   门控 (DSN/主人/同意) 关时恒零上报, handler 不另判。provider
///   为 null 或返回 null (未配置) 时只有本地日志, 行为不变。
/// 同意关闭时 [CrashLocalLog.record] 零写入, handler 本身无副作用。
bool _handlersInstalled = false;
bool _capturing = false;

void _captureToPort(
  CrashPort? Function()? crashPortProvider,
  Object error,
  StackTrace? stack,
) {
  if (crashPortProvider == null || _capturing) return;
  _capturing = true;
  try {
    final CrashPort? port = crashPortProvider();
    if (port != null) {
      // best-effort 不阻塞崩溃处理; 端口失败只记脱敏日志不上抛。
      port.captureException(error, stack).catchError((Object e,
          StackTrace st) {
        logSwallowed('crash_handler.capture', e, st);
      });
    }
  } catch (e, st) {
    logSwallowed('crash_handler.capture', e, st);
  } finally {
    _capturing = false;
  }
}

void installCrashLocalLogHandlers(
  CrashLocalLog log, {
  CrashPort? Function()? crashPortProvider,
}) {
  // 幂等: 重复安装不叠层, 防一条崩溃记多遍 (AMD 评审)。
  if (_handlersInstalled) return;
  _handlersInstalled = true;
  final FlutterExceptionHandler? previousFlutter = FlutterError.onError;
  FlutterError.onError = (FlutterErrorDetails details) {
    log.record(
      'flutter',
      'FlutterError.onError',
      details.exception,
      details.stack,
    );
    _captureToPort(crashPortProvider, details.exception, details.stack);
    if (previousFlutter != null) {
      previousFlutter(details);
    } else {
      FlutterError.presentError(details);
    }
  };
  final bool Function(Object, StackTrace)? previousPlatform =
      PlatformDispatcher.instance.onError;
  PlatformDispatcher.instance.onError = (Object error, StackTrace stack) {
    log.record('platform', 'PlatformDispatcher.onError', error, stack);
    _captureToPort(crashPortProvider, error, stack);
    if (previousPlatform != null) return previousPlatform(error, stack);
    return false;
  };
}
