import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/crash_local_log.dart';

void main() {
  late Directory dir;
  late File file;

  setUp(() {
    dir = Directory.systemTemp.createTempSync('crash_local_log_test_');
    file = File('${dir.path}${Platform.pathSeparator}crash.jsonl');
  });

  tearDown(() {
    if (dir.existsSync()) dir.deleteSync(recursive: true);
  });

  CrashLocalLog makeLog({
    bool enabled = true,
    int maxEntries = 200,
    int maxBytes = 256 * 1024,
  }) {
    return CrashLocalLog(
      file: file,
      enabled: enabled,
      appVersion: '0.1.103',
      maxEntries: maxEntries,
      maxBytes: maxBytes,
      clock: () => DateTime.utc(2026, 12, 28, 3, 57),
    );
  }

  List<Map<String, dynamic>> readEntries() {
    return file
        .readAsLinesSync()
        .where((String l) => l.trim().isNotEmpty)
        .map((String l) => jsonDecode(l) as Map<String, dynamic>)
        .toList();
  }

  group('默认关零写入', () {
    test('enabled=false 不建文件不建目录内容', () {
      final CrashLocalLog log = makeLog(enabled: false);
      log.record('manual', 'test.context', StateError('boom'));
      expect(file.existsSync(), isFalse);
    });

    test('无 APPDATA 时默认路径为 null 且不写', () {
      expect(CrashLocalLog.defaultLogFile(<String, String>{}), isNull);
      final CrashLocalLog log = CrashLocalLog(
        enabled: true,
        environment: <String, String>{},
      );
      log.record('manual', 'test.context', StateError('boom'));
      expect(log.filePath, isNull);
    });

    test('默认路径在 %APPDATA%\\Octopus 下', () {
      final File? f = CrashLocalLog.defaultLogFile(<String, String>{
        'APPDATA': r'C:\Users\someone\AppData\Roaming',
      });
      expect(
        f?.path,
        r'C:\Users\someone\AppData\Roaming\Octopus\crash-local-log.jsonl',
      );
    });
  });

  group('环形缓冲轮转', () {
    test('条数上限: 只留最新 N 条', () {
      final CrashLocalLog log = makeLog(maxEntries: 5);
      for (int i = 0; i < 12; i++) {
        log.record('manual', 'ctx$i', StateError('boom $i'));
      }
      final List<Map<String, dynamic>> entries = readEntries();
      expect(entries.length, 5);
      expect(entries.first['context'], 'ctx7');
      expect(entries.last['context'], 'ctx11');
    });

    test('字节上限: 文件不超上限且留最新', () {
      final CrashLocalLog log = makeLog(maxEntries: 1000, maxBytes: 2048);
      for (int i = 0; i < 30; i++) {
        log.record(
          'manual',
          'ctx$i',
          StateError('boom $i'),
          StackTrace.current,
        );
      }
      expect(file.lengthSync(), lessThanOrEqualTo(2048));
      final List<Map<String, dynamic>> entries = readEntries();
      expect(entries.last['context'], 'ctx29');
      expect(entries.length, lessThan(30));
    });

    test('崩溃风暴去重: 同 kind/context/类型窗口内只记一条', () {
      final CrashLocalLog log = makeLog();
      for (int i = 0; i < 10; i++) {
        log.record('flutter', 'FlutterError.onError', StateError('loop'));
      }
      log.record('flutter', 'other.context', StateError('loop'));
      expect(readEntries().length, 2);
    });

    test('坏行不影响后续写入与导出', () {
      file.writeAsStringSync('not json at all\n{"broken":\n');
      final CrashLocalLog log = makeLog();
      log.record('manual', 'after.corrupt', StateError('boom'));
      final String bundle = log.exportDiagnosticBundle();
      expect(bundle, contains('after.corrupt'));
      expect(bundle, isNot(contains('not json at all')));
    });
  });

  group('脱敏钉住: 无密钥无正文', () {
    test('异常消息里的假密钥/正文不落盘不导出', () {
      final CrashLocalLog log = makeLog();
      log.record(
        'manual',
        'send.message',
        StateError(
          'hub_token=FAKESECRET123 正文秘密内容不要落盘 '
          'Authorization: Bearer FAKEBEARER456',
        ),
        StackTrace.current,
      );
      final String onDisk = file.readAsStringSync();
      final String bundle = log.exportDiagnosticBundle();
      for (final String secret in <String>[
        'FAKESECRET123',
        'FAKEBEARER456',
        '正文秘密内容不要落盘',
      ]) {
        expect(onDisk, isNot(contains(secret)), reason: secret);
        expect(bundle, isNot(contains(secret)), reason: secret);
      }
      // 只记类型。
      expect(bundle, contains('StateError'));
    });

    test('正文借上下文传入被拒, 记 unknown-context', () {
      final CrashLocalLog log = makeLog();
      log.record('manual', '这是消息正文 secret=FAKESECRET123', StateError('boom'));
      final String bundle = log.exportDiagnosticBundle();
      expect(bundle, contains('unknown-context'));
      expect(bundle, isNot(contains('FAKESECRET123')));
      expect(bundle, isNot(contains('这是消息正文')));
    });

    test('堆栈只留符号不留文件路径/用户名', () {
      final CrashLocalLog log = makeLog();
      final StackTrace fake = StackTrace.fromString(
        '#0      MyWidget.build (file:///C:/Users/zhangsan/project/lib/main.dart:42:7)\n'
        '#1      main (file:///C:/Users/zhangsan/project/lib/main.dart:10:3)',
      );
      log.record('flutter', 'FlutterError.onError', StateError('x'), fake);
      final String bundle = log.exportDiagnosticBundle();
      expect(bundle, contains('MyWidget.build'));
      expect(bundle, isNot(contains('zhangsan')));
      expect(bundle, isNot(contains('main.dart')));
    });

    test('导出白名单: 文件里被塞的未知字段/密钥带不出去', () {
      file.writeAsStringSync(
        '${jsonEncode(<String, Object?>{
          'ts': '2026-12-28T00:00:00.000Z',
          'kind': 'manual',
          'context': 'planted',
          'error_type': 'StateError',
          'stack': <String>['main'],
          'message': '正文秘密 FAKESECRET123',
          'hub_token': 'FAKESECRET123',
        })}\n',
      );
      final CrashLocalLog log = makeLog();
      final String bundle = log.exportDiagnosticBundle();
      expect(bundle, isNot(contains('FAKESECRET123')));
      expect(bundle, isNot(contains('正文秘密')));
      expect(bundle, isNot(contains('hub_token')));
      expect(bundle, contains('planted'));
    });
  });

  group('模拟崩溃写入后可导出', () {
    test('记录后导出包含版本/OS/时间/条目, 且可落文件', () {
      final CrashLocalLog log = makeLog();
      try {
        throw StateError('simulated crash');
      } catch (e, st) {
        log.record('platform', 'PlatformDispatcher.onError', e, st);
      }
      final String bundle = log.exportDiagnosticBundle();
      final Map<String, dynamic> decoded =
          jsonDecode(bundle) as Map<String, dynamic>;
      expect(decoded['app_version'], '0.1.103');
      expect(decoded['generated_at'], '2026-12-28T03:57:00.000Z');
      expect(decoded['os'], isNotEmpty);
      expect(decoded['entry_count'], 1);
      final List<dynamic> entries = decoded['entries'] as List<dynamic>;
      expect(
        (entries.single as Map<String, dynamic>)['error_type'],
        'StateError',
      );

      final File? out = log.exportDiagnosticBundleToFile(dir);
      expect(out, isNotNull);
      expect(out!.existsSync(), isTrue);
      expect(out.readAsStringSync(), contains('hubay-local-diagnostics'));
    });

    test('重启后 (新实例读同一文件) 仍可导出旧条目', () {
      makeLog().record('manual', 'before.restart', StateError('boom'));
      final CrashLocalLog reopened = makeLog(enabled: false);
      final String bundle = reopened.exportDiagnosticBundle();
      expect(bundle, contains('before.restart'));
    });

    test('clear 删除本地日志 (撤回同意)', () {
      final CrashLocalLog log = makeLog();
      log.record('manual', 'to.clear', StateError('boom'));
      expect(file.existsSync(), isTrue);
      log.clear();
      expect(file.existsSync(), isFalse);
    });
  });

  group('全局 handler 衔接', () {
    test('FlutterError 链式调用原 handler 不吞错; 关时零写入', () {
      final FlutterExceptionHandler? original = FlutterError.onError;
      int chained = 0;
      FlutterError.onError = (FlutterErrorDetails details) {
        chained++;
      };
      try {
        final CrashLocalLog log = makeLog(enabled: false);
        installCrashLocalLogHandlers(log);
        FlutterError.onError!(
          FlutterErrorDetails(
            exception: StateError('framework boom'),
            stack: StackTrace.current,
          ),
        );
        expect(chained, 1);
        expect(file.existsSync(), isFalse);

        log.enabled = true;
        FlutterError.onError!(
          FlutterErrorDetails(
            exception: StateError('framework boom 2'),
            stack: StackTrace.current,
          ),
        );
        expect(chained, 2);
        expect(file.existsSync(), isTrue);
        expect(readEntries().single['kind'], 'flutter');
      } finally {
        FlutterError.onError = original;
      }
    });
  });

  group('wuse FAIL 四条钉住', () {
    test('B-LABEL-WRITE 凭据形态/ASCII 正文 context/kind 不落盘', () {
      final CrashLocalLog log = makeLog();
      log.record('manual', 'ghp_FAKEFAKEFAKE123456', StateError('x'));
      log.record('manual', 'hello secret body phrase', StateError('x'));
      log.record('bad kind phrase', 'ok.context', StateError('x'));
      final String onDisk = file.readAsStringSync();
      expect(onDisk, isNot(contains('ghp_FAKE')));
      expect(onDisk, isNot(contains('hello secret')));
      expect(onDisk, contains('unknown-context'));
      expect(onDisk, contains('"kind":"unknown"'));
    });

    test('B-EXPORT-FORMAT 已知字段塞正文/密钥带不出去, ts 非 ISO 整条丢', () {
      file.writeAsStringSync(
        '${jsonEncode(<String, Object?>{
          'ts': 'planted body text here',
          'kind': 'manual',
          'context': 'planted',
          'error_type': 'StateError',
          'stack': <String>['main'],
        })}\n'
        '${jsonEncode(<String, Object?>{
          'ts': '2026-12-28T00:00:00.000Z',
          'kind': 'manual phrase',
          'context': 'hello secret phrase',
          'error_type': 'Error with words',
          'stack': <String>['frame with words', 'main'],
        })}\n',
      );
      final String bundle = makeLog().exportDiagnosticBundle();
      expect(bundle, isNot(contains('planted body')));
      expect(bundle, isNot(contains('hello secret')));
      expect(bundle, isNot(contains('Error with words')));
      expect(bundle, isNot(contains('frame with words')));
      expect(bundle, contains('UnknownError'));
      final Map<String, dynamic> decoded =
          jsonDecode(bundle) as Map<String, dynamic>;
      expect(decoded['entry_count'], 1);
    });

    test('B-EXPORT-FORMAT 导出上限只出最新 maxEntries', () {
      final StringBuffer buf = StringBuffer();
      for (int i = 0; i < 10; i++) {
        buf.writeln(jsonEncode(<String, Object?>{
          'ts': '2026-12-28T00:00:00.000Z',
          'kind': 'manual',
          'context': 'ctx$i',
          'error_type': 'StateError',
          'stack': <String>[],
        }));
      }
      file.writeAsStringSync(buf.toString());
      final Map<String, dynamic> decoded =
          jsonDecode(makeLog(maxEntries: 3).exportDiagnosticBundle())
              as Map<String, dynamic>;
      expect(decoded['entry_count'], 3);
      final List<dynamic> entries = decoded['entries'] as List<dynamic>;
      expect((entries.first as Map)['context'], 'ctx7');
    });

    test('B-CORRUPT-LINE 坏 UTF-8 行不拖垮导出与轮转', () {
      file.writeAsBytesSync(<int>[
        ...utf8.encode(
          '{"ts":"2026-12-28T00:00:00.000Z","kind":"manual",'
          '"context":"before.bad","error_type":"StateError","stack":[]}\n',
        ),
        0xFF, 0xFE, 0x41, 0x0A,
      ]);
      final CrashLocalLog log = makeLog(maxEntries: 2);
      log.record('manual', 'after.bad', StateError('x'));
      log.record('manual', 'third.one', StateError('x'));
      final String bundle = log.exportDiagnosticBundle();
      expect(bundle, contains('after.bad'));
      expect(bundle, contains('third.one'));
      expect(readEntries().length, lessThanOrEqualTo(2));
    });

    test('B-CORRUPT-LINE 残尾无换行不吞新条目', () {
      file.writeAsStringSync('{"ts":"2026-12-28T00:00:00.000Z","kind":"man');
      final CrashLocalLog log = makeLog();
      log.record('manual', 'new.entry', StateError('x'));
      expect(log.exportDiagnosticBundle(), contains('new.entry'));
    });

    test('B-CLEAR-TMP clear 一并删 .tmp 全文副本', () {
      final CrashLocalLog log = makeLog();
      log.record('manual', 'to.clear', StateError('x'));
      final File tmp = File('${file.path}.tmp');
      tmp.writeAsStringSync('full copy residue');
      log.clear();
      expect(file.existsSync(), isFalse);
      expect(tmp.existsSync(), isFalse);
    });
  });
}
