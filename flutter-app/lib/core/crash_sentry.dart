import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'app_log.dart';
import 'crash_local_log.dart';
import 'peripheral_plugin.dart';

/// 自托管 Sentry 崩溃聚合适配 (卡 E, 设计稿第 11 节二选一选 Sentry:
/// Windows 可用; Crashlytics 仅移动端接口预留, 不加 Windows 依赖).
///
/// 取舍: 不加 sentry_flutter SDK 依赖, 手写 HTTP envelope 上报.
/// 理由: 本卡只需 captureException/captureMessage 两条路径, SDK 会
/// 带入原生 crashpad/符号上传等整套构建面, 与默认关零行为变化、
/// 可拆口径冲突; envelope 是 Sentry 公开稳定协议, 手写面可测.
/// 代价: 无原生崩溃 (segfault) 捕获、无面包屑/性能, 协议漂移靠
/// 测试钉住字段; 真需要原生崩溃时再换 SDK 实现同一 CrashPort.
///
/// 口径:
/// - 默认关 / fail-closed: DSN 缺失或畸形 = 未配置, 恒不上报;
///   三级门控 (构建/主人/同意) 任一关不上报 (main 装配判定).
/// - DSN 只从构建配置读 (--dart-define=HUBAY_SENTRY_DSN=...),
///   不硬编码真实 DSN. DSN 含 public key (仅上报权限, 非 secret),
///   仍不进日志.
/// - PII 白名单: context 只收 appVersion/platform/osVersion/locale
///   (sanitizeCrashContext + 脱敏); 异常只报类型不报消息; 堆栈只留
///   符号帧 (与卡 B 同一净化); captureMessage 只许代码标签字符集,
///   否则记 redacted-message; 无 user/request/breadcrumbs 字段.
/// - 关开关 stop() 立即停报并丢弃待报; resume() 恢复 (同意重开).
/// - 失败只记脱敏日志, 永不上抛; 上报异步 best-effort 带超时.
const String kSentryDsnDefine =
    String.fromEnvironment('HUBAY_SENTRY_DSN', defaultValue: '');

/// Sentry 平台支持: 桌面/移动均可 (与厂商插件不同, Windows 可用).
bool sentryPlatformSupported(String platform) =>
    platform == 'windows' ||
    platform == 'macos' ||
    platform == 'linux' ||
    platform == 'android' ||
    platform == 'ios';

/// 解析后的 DSN: envelope 端点 + public key. 畸形一律 null.
class SentryDsn {
  const SentryDsn({
    required this.envelopeUri,
    required this.publicKey,
    required this.projectId,
  });

  final Uri envelopeUri;
  final String publicKey;
  final String projectId;

  /// DSN 形如 https://<publicKey>@<host>[:port]/<projectId>.
  /// 只许 https (自托管本机调试许 http loopback); public key 与
  /// project id 字符集钉住, 路径只许 /<digits>.
  static SentryDsn? parse(String raw) {
    final String value = raw.trim();
    if (value.isEmpty) return null;
    final Uri? uri = Uri.tryParse(value);
    if (uri == null || uri.host.isEmpty) return null;
    final bool loopback = uri.host == 'localhost' ||
        uri.host == '127.0.0.1' ||
        uri.host == '::1';
    if (uri.scheme != 'https' && !(uri.scheme == 'http' && loopback)) {
      return null;
    }
    final String publicKey = uri.userInfo;
    if (!RegExp(r'^[A-Za-z0-9]{16,64}$').hasMatch(publicKey)) {
      return null;
    }
    final RegExpMatch? match =
        RegExp(r'^/(\d{1,20})$').firstMatch(uri.path);
    if (match == null) return null;
    final String projectId = match.group(1)!;
    final Uri envelope = Uri(
      scheme: uri.scheme,
      host: uri.host,
      port: uri.hasPort ? uri.port : null,
      path: '/api/$projectId/envelope/',
    );
    return SentryDsn(
      envelopeUri: envelope,
      publicKey: publicKey,
      projectId: projectId,
    );
  }
}

/// 上报传输缝: 返回 HTTP 状态码. 测试注入假传输, 生产走 HttpClient.
typedef SentryTransport = Future<int> Function(
  Uri uri,
  Map<String, String> headers,
  List<int> body,
);

Future<int> _httpTransport(
  Uri uri,
  Map<String, String> headers,
  List<int> body,
) async {
  final HttpClient client = HttpClient()
    ..connectionTimeout = const Duration(seconds: 5);
  try {
    final HttpClientRequest request = await client.postUrl(uri);
    headers.forEach(request.headers.set);
    request.add(body);
    final HttpClientResponse response =
        await request.close().timeout(const Duration(seconds: 5));
    await response.drain<void>();
    return response.statusCode;
  } finally {
    client.close(force: true);
  }
}

/// Sentry CrashPort 实现. [enabled] 由装配门控决定初值;
/// stop/resume 对应同意关/开. DSN 未配置时恒不上报 (fail-closed).
class SentryCrashPort extends ResumableCrashPort {
  SentryCrashPort({
    required SentryDsn? dsn,
    bool enabled = false,
    SentryTransport? transport,
    DateTime Function()? clock,
    String Function()? eventIdFactory,
  })  : _dsn = dsn,
        _enabled = enabled,
        _transport = transport ?? _httpTransport,
        _clock = clock ?? DateTime.now,
        _eventIdFactory = eventIdFactory ?? _randomEventId;

  /// 从构建配置装配: DSN 缺失/畸形返回未配置实例 (不上报).
  factory SentryCrashPort.fromEnvironment({
    bool enabled = false,
    String dsn = kSentryDsnDefine,
  }) {
    return SentryCrashPort(dsn: SentryDsn.parse(dsn), enabled: enabled);
  }

  final SentryDsn? _dsn;
  final SentryTransport _transport;
  final DateTime Function() _clock;
  final String Function() _eventIdFactory;
  bool _enabled;
  final Map<String, Object?> _context = <String, Object?>{};

  /// 崩溃风暴去重: 同类型+标签 5s 内只报一条 (同卡 B 口径).
  String? _lastKey;
  DateTime? _lastAt;
  static const Duration _dedupeWindow = Duration(seconds: 5);

  /// DSN 是否已配置 (设置页/装配判定用, 不回显 DSN).
  bool get isConfigured => _dsn != null;

  bool get isEnabled => _enabled && _dsn != null;

  static String _randomEventId() {
    final Random rng = Random.secure();
    return List<int>.generate(16, (_) => rng.nextInt(256))
        .map((int b) => b.toRadixString(16).padLeft(2, '0'))
        .join();
  }

  @override
  void setContext(String key, Object? value) {
    if (!kCrashContextWhitelist.contains(key)) return;
    if (value == null) {
      _context.remove(key);
    } else {
      _context[key] = value;
    }
  }

  @override
  Future<void> stop() async {
    _enabled = false;
    _lastKey = null;
    _lastAt = null;
  }

  @override
  void resume() {
    _enabled = true;
  }

  @override
  Future<void> captureException(
    Object error,
    StackTrace? stackTrace, {
    Map<String, Object?> context = const <String, Object?>{},
  }) async {
    // 只报类型不报消息 (消息可能内嵌正文/密钥, 结构性排除).
    final String type = crashSafeTypeName(error.runtimeType.toString());
    final List<String> frames = crashStackSymbols(stackTrace);
    await _send(
      dedupeKey: 'exception|$type',
      event: <String, Object?>{
        'level': 'error',
        'exception': <String, Object?>{
          'values': <Map<String, Object?>>[
            <String, Object?>{
              'type': type,
              'value': type,
              if (frames.isNotEmpty)
                'stacktrace': <String, Object?>{
                  'frames': <Map<String, Object?>>[
                    for (final String frame in frames.reversed)
                      <String, Object?>{'function': frame},
                  ],
                },
            },
          ],
        },
      },
      context: context,
    );
  }

  @override
  Future<void> captureMessage(
    String message, {
    Map<String, Object?> context = const <String, Object?>{},
  }) async {
    // 只许代码标签 (无空格字符集 + 脱敏一致), 正文形态一律 redacted.
    final String label = crashSafeLabel(message, 'redacted-message');
    await _send(
      dedupeKey: 'message|$label',
      event: <String, Object?>{
        'level': 'info',
        'message': <String, Object?>{'formatted': label},
      },
      context: context,
    );
  }

  Future<void> _send({
    required String dedupeKey,
    required Map<String, Object?> event,
    required Map<String, Object?> context,
  }) async {
    final SentryDsn? dsn = _dsn;
    if (!_enabled || dsn == null) return; // fail-closed 零上报
    final DateTime now = _clock();
    final DateTime? lastAt = _lastAt;
    if (dedupeKey == _lastKey &&
        lastAt != null &&
        now.difference(lastAt) < _dedupeWindow) {
      return;
    }
    _lastKey = dedupeKey;
    _lastAt = now;
    try {
      final Map<String, String> merged = sanitizeCrashContext(
        <String, Object?>{..._context, ...context},
      );
      final String eventId = _eventIdFactory();
      final Map<String, Object?> payload = <String, Object?>{
        'event_id': eventId,
        'timestamp': now.toUtc().toIso8601String(),
        'platform': 'dart',
        'sdk': <String, Object?>{
          'name': 'hubay.sentry-envelope',
          'version': '1',
        },
        if (merged['appVersion'] != null)
          'release': merged['appVersion'],
        'contexts': <String, Object?>{
          'app': <String, Object?>{
            if (merged['appVersion'] != null)
              'app_version': merged['appVersion'],
          },
          'os': <String, Object?>{
            if (merged['platform'] != null) 'name': merged['platform'],
            if (merged['osVersion'] != null)
              'version': merged['osVersion'],
          },
          if (merged['locale'] != null)
            'culture': <String, Object?>{'locale': merged['locale']},
        },
        ...event,
      };
      final List<int> item = utf8.encode(jsonEncode(payload));
      final String envelopeHeader = jsonEncode(<String, Object?>{
        'event_id': eventId,
        'sent_at': now.toUtc().toIso8601String(),
      });
      final String itemHeader = jsonEncode(<String, Object?>{
        'type': 'event',
        'length': item.length,
      });
      final List<int> body = <int>[
        ...utf8.encode('$envelopeHeader\n$itemHeader\n'),
        ...item,
        0x0A,
      ];
      final int status = await _transport(
        dsn.envelopeUri,
        <String, String>{
          'Content-Type': 'application/x-sentry-envelope',
          'X-Sentry-Auth': 'Sentry sentry_version=7, '
              'sentry_client=hubay.sentry-envelope/1, '
              'sentry_key=${dsn.publicKey}',
        },
        body,
      ).timeout(const Duration(seconds: 5));
      if (status < 200 || status >= 300) {
        // 只记状态码, 不记 DSN/响应体.
        logSwallowed('crash_sentry.http_$status', StateError('sentry'));
      }
    } catch (e, st) {
      logSwallowed('crash_sentry.send', e, st);
    }
  }
}
