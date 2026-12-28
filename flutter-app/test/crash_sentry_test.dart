import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:flutter/foundation.dart';
import 'package:octopus/core/crash_local_log.dart';
import 'package:octopus/core/crash_sentry.dart';
import 'package:octopus/core/peripheral_plugin.dart';

const String kDsn = 'https://abcdef0123456789abcdef0123456789'
    '@sentry.example.com/42';

class FakeTransport {
  final List<({Uri uri, Map<String, String> headers, List<int> body})>
      calls = <({Uri uri, Map<String, String> headers, List<int> body})>[];
  int status = 200;

  Future<int> call(
      Uri uri, Map<String, String> headers, List<int> body) async {
    calls.add((uri: uri, headers: headers, body: body));
    return status;
  }

  Map<String, Object?> eventOf(int index) {
    final List<String> lines =
        utf8.decode(calls[index].body).trim().split('\n');
    expect(lines.length, 3);
    return jsonDecode(lines[2]) as Map<String, Object?>;
  }
}

SentryCrashPort makePort(FakeTransport transport,
    {bool enabled = true, String dsn = kDsn}) {
  return SentryCrashPort(
    dsn: SentryDsn.parse(dsn),
    enabled: enabled,
    transport: transport.call,
    clock: () => DateTime.utc(2026, 12, 28, 12),
    eventIdFactory: () => 'a' * 32,
  );
}

void main() {
  group('SentryDsn.parse', () {
    test('valid https DSN', () {
      final SentryDsn? dsn = SentryDsn.parse(kDsn);
      expect(dsn, isNotNull);
      expect(dsn!.projectId, '42');
      expect(dsn.envelopeUri.toString(),
          'https://sentry.example.com/api/42/envelope/');
    });

    test('missing/malformed DSN is null (fail-closed)', () {
      for (final String raw in <String>[
        '',
        '  ',
        'not-a-dsn',
        'https://sentry.example.com/42', // no public key
        'https://short@sentry.example.com/42',
        'https://abcdef0123456789abcdef0123456789@sentry.example.com/',
        'https://abcdef0123456789abcdef0123456789@sentry.example.com/abc',
        // http only for loopback self-hosted debugging
        'http://abcdef0123456789abcdef0123456789@sentry.example.com/42',
      ]) {
        expect(SentryDsn.parse(raw), isNull, reason: raw);
      }
      expect(
        SentryDsn.parse('http://abcdef0123456789abcdef0123456789'
            '@localhost:9000/1'),
        isNotNull,
      );
    });
  });

  group('fail-closed', () {
    test('no DSN: zero transport calls', () async {
      final FakeTransport transport = FakeTransport();
      final SentryCrashPort port = makePort(transport, dsn: '');
      expect(port.isConfigured, isFalse);
      await port.captureException(StateError('x'), StackTrace.current);
      await port.captureMessage('hello-label');
      expect(transport.calls, isEmpty);
    });

    test('disabled: zero transport calls until resume', () async {
      final FakeTransport transport = FakeTransport();
      final SentryCrashPort port = makePort(transport, enabled: false);
      await port.captureMessage('hello-label');
      expect(transport.calls, isEmpty);
      port.resume();
      await port.captureMessage('hello-label');
      expect(transport.calls.length, 1);
    });

    test('stop halts reporting (consent withdrawal)', () async {
      final FakeTransport transport = FakeTransport();
      final SentryCrashPort port = makePort(transport);
      await port.captureMessage('first-label');
      await port.stop();
      await port.captureMessage('second-label');
      await port.captureException(StateError('x'), null);
      expect(transport.calls.length, 1);
    });
  });

  group('PII whitelist', () {
    test('exception: type only, no message, symbol frames only',
        () async {
      final FakeTransport transport = FakeTransport();
      final SentryCrashPort port = makePort(transport);
      await port.captureException(
        StateError('task title secret-body sk-live-1234567890'),
        StackTrace.fromString(
          '#0      Foo.bar (file:///C:/Users/zixwei/app/main.dart:10:5)\n'
          '#1      Baz.qux (package:octopus/main.dart:20:3)',
        ),
        context: <String, Object?>{
          'appVersion': '0.1.103',
          'platform': 'windows',
          'taskTitle': 'secret-body',
          'userId': 'zixwei',
        },
      );
      expect(transport.calls.length, 1);
      final String body = utf8.decode(transport.calls.single.body);
      expect(body.contains('secret-body'), isFalse);
      expect(body.contains('sk-live'), isFalse);
      expect(body.contains('zixwei'), isFalse);
      expect(body.contains('Users'), isFalse);
      final Map<String, Object?> event = transport.eventOf(0);
      expect(event.containsKey('user'), isFalse);
      expect(event.containsKey('request'), isFalse);
      expect(event.containsKey('breadcrumbs'), isFalse);
      final Map<String, Object?> contexts =
          event['contexts'] as Map<String, Object?>;
      expect((contexts['app'] as Map)['app_version'], '0.1.103');
      expect((contexts['os'] as Map)['name'], 'windows');
      final Map<String, Object?> exception =
          event['exception'] as Map<String, Object?>;
      final Map<String, Object?> value =
          (exception['values'] as List).single as Map<String, Object?>;
      expect(value['type'], 'StateError');
      expect(value['value'], 'StateError');
    });

    test('captureMessage: body-shaped text redacted, label kept',
        () async {
      final FakeTransport transport = FakeTransport();
      final SentryCrashPort port = makePort(transport);
      await port.captureMessage('user said something private');
      await port.captureMessage('sync.failed');
      expect(transport.calls.length, 2);
      expect(
        (transport.eventOf(0)['message'] as Map)['formatted'],
        'redacted-message',
      );
      expect(
        (transport.eventOf(1)['message'] as Map)['formatted'],
        'sync.failed',
      );
      final String all =
          transport.calls.map((c) => utf8.decode(c.body)).join();
      expect(all.contains('private'), isFalse);
    });

    test('setContext whitelist only', () async {
      final FakeTransport transport = FakeTransport();
      final SentryCrashPort port = makePort(transport);
      port.setContext('locale', 'zh-CN');
      port.setContext('email', 'zixwei@126.com');
      await port.captureMessage('ctx-label');
      final String body = utf8.decode(transport.calls.single.body);
      expect(body.contains('zh-CN'), isTrue);
      expect(body.contains('126.com'), isFalse);
    });

    test('envelope shape + auth header, DSN not in body', () async {
      final FakeTransport transport = FakeTransport();
      final SentryCrashPort port = makePort(transport);
      await port.captureMessage('shape-label');
      final call = transport.calls.single;
      expect(call.uri.toString(),
          'https://sentry.example.com/api/42/envelope/');
      expect(call.headers['X-Sentry-Auth'],
          contains('sentry_key=abcdef0123456789abcdef0123456789'));
      expect(utf8.decode(call.body).contains('abcdef0123456789'),
          isFalse);
    });

    test('dedupe window: same type once', () async {
      final FakeTransport transport = FakeTransport();
      final SentryCrashPort port = makePort(transport);
      await port.captureException(StateError('a'), null);
      await port.captureException(StateError('b'), null);
      expect(transport.calls.length, 1);
    });

    test('transport failure never throws', () async {
      final SentryCrashPort port = SentryCrashPort(
        dsn: SentryDsn.parse(kDsn),
        enabled: true,
        transport: (uri, headers, body) async =>
            throw StateError('network down'),
      );
      await port.captureMessage('boom-label'); // must not throw
    });
  });

  group('gate integration', () {
    test('sentry platform: windows supported, unknown not', () {
      expect(sentryPlatformSupported('windows'), isTrue);
      expect(sentryPlatformSupported('linux'), isTrue);
      expect(sentryPlatformSupported('fuchsia'), isFalse);
    });

    test('crash gate on windows: DSN+three switches = enabled', () {
      final Map<String, dynamic> prefs = <String, dynamic>{
        'pluginCrashOwnerEnabled': true,
        'pluginCrashConsent': true,
      };
      final PluginGate gate = PluginGate.fromPrefs(
        PeripheralKind.crash,
        prefs,
        buildEnabled: true,
        platform: 'windows',
        implementationPresent: true,
        platformSupportedOverride: sentryPlatformSupported('windows'),
      );
      expect(gate.state, PluginState.enabled);
      // Without DSN (no implementation) enabled is unreachable.
      final PluginGate noDsn = PluginGate.fromPrefs(
        PeripheralKind.crash,
        prefs,
        buildEnabled: true,
        platform: 'windows',
        implementationPresent: false,
        platformSupportedOverride: sentryPlatformSupported('windows'),
      );
      expect(noDsn.state, PluginState.disabled);
    });

    test('consent off stops, consent on resumes sentry port', () async {
      final FakeTransport transport = FakeTransport();
      final SentryCrashPort port = makePort(transport);
      final Map<String, dynamic> prefs = <String, dynamic>{
        'pluginCrashOwnerEnabled': true,
        'pluginCrashConsent': true,
      };
      final PeripheralPlugins assembled = await initPeripheralPlugins(
        prefs: prefs,
        platform: 'windows',
        buildEnabled: true,
        crashPortOverride: port,
        crashPlatformSupportedOverride: true,
      );
      expect(assembled.crashGate.state, PluginState.enabled);
      prefs['pluginCrashConsent'] = false;
      await applyPeripheralConsentChange(
        PeripheralKind.crash,
        prefs: prefs,
        platform: 'windows',
        buildEnabled: true,
        plugins: assembled,
      );
      await port.captureMessage('after-stop');
      expect(transport.calls, isEmpty);
      prefs['pluginCrashConsent'] = true;
      final PluginGate gate = await applyPeripheralConsentChange(
        PeripheralKind.crash,
        prefs: prefs,
        platform: 'windows',
        buildEnabled: true,
        plugins: assembled,
      );
      expect(gate.state, PluginState.enabled);
      await port.captureMessage('after-resume');
      expect(transport.calls.length, 1);
    });
  });

  group('wuse six blockers', () {
    test('B-CONTEXT-VALUE-FORMAT: prose/path/oversize/non-string dropped',
        () async {
      final FakeTransport transport = FakeTransport();
      final SentryCrashPort port = makePort(transport);
      await port.captureMessage('ctx-format', context: <String, Object?>{
        'appVersion': 'my secret version prose',
        'platform': 'C:/Users/zixwei/windows',
        'osVersion': 'Windows 11 by zixwei',
        'locale': 'zh-CN; user=zixwei',
      });
      await port.captureMessage('ctx-format-2', context: <String, Object?>{
        'appVersion': '0.1.103+104',
        'platform': 'windows',
        'osVersion': '10.0.22631',
        'locale': 'zh-CN',
      });
      final String bad = utf8.decode(transport.calls[0].body);
      expect(bad.contains('zixwei'), isFalse);
      expect(bad.contains('prose'), isFalse);
      expect(bad.contains('Users'), isFalse);
      final Map<String, Object?> contexts =
          transport.eventOf(1)['contexts'] as Map<String, Object?>;
      expect((contexts['app'] as Map)['app_version'], '0.1.103+104');
      expect((contexts['os'] as Map)['version'], '10.0.22631');
      // sanitizeCrashContext siblings: oversize + non-string.
      expect(
        sanitizeCrashContext(<String, Object?>{
          'appVersion': '1' * 40,
          'platform': 42,
          'locale': true,
          'osVersion': null,
        }),
        isEmpty,
      );
    });

    test('B-STORM-CAP: alternating keys bounded by global cap', () async {
      final FakeTransport transport = FakeTransport();
      final SentryCrashPort port = makePort(transport);
      for (int i = 0; i < 30; i++) {
        await port.captureMessage('storm-$i');
      }
      expect(transport.calls.length, 10);
    });

    test('B-STOP-INFLIGHT: stop before dispatch drops, dispatched stays',
        () async {
      final FakeTransport transport = FakeTransport();
      final SentryCrashPort port = makePort(transport);
      final Future<void> pending = port.captureMessage('pre-dispatch');
      await port.stop();
      await pending;
      expect(transport.calls, isEmpty);
      // Already dispatched cannot be unsent: transport entered,
      // stop during transport does not retract that one call,
      // but nothing after it goes out.
      final Completer<int> gate = Completer<int>();
      int dispatched = 0;
      final SentryCrashPort port2 = SentryCrashPort(
        dsn: SentryDsn.parse(kDsn),
        enabled: true,
        transport: (uri, headers, body) {
          dispatched++;
          return gate.future;
        },
      );
      final Future<void> inFlight = port2.captureMessage('dispatched');
      await Future<void>.delayed(Duration.zero);
      await port2.stop();
      gate.complete(200);
      await inFlight;
      await port2.captureMessage('after-stop-2');
      expect(dispatched, 1);
    });

    test('B-STOP-INFLIGHT: consent change during init wins', () async {
      currentPeripheralPlugins = null;
      final FakeTransport transport = FakeTransport();
      final SentryCrashPort port = makePort(transport);
      final Map<String, dynamic> prefs = <String, dynamic>{
        'pluginCrashConsent': true,
      };
      final Future<PeripheralPlugins> initFuture = initPeripheralPlugins(
        prefs: prefs,
        platform: 'windows',
        buildEnabled: true,
        crashPortOverride: port,
        crashPlatformSupportedOverride: true,
        crashOwnerEnabledOverride: true,
      );
      // Consent withdrawn before init completes (assembled not yet
      // published): latest decision must win over stale snapshot.
      prefs['pluginCrashConsent'] = false;
      await applyPeripheralConsentChange(
        PeripheralKind.crash,
        prefs: prefs,
        platform: 'windows',
        buildEnabled: true,
        ownerEnabledOverride: true,
      );
      final PeripheralPlugins assembled = await initFuture;
      expect(assembled.crashGate.userConsent, isFalse);
      expect(assembled.crashGate.state, PluginState.disabled);
      await port.captureMessage('stale-init');
      expect(transport.calls, isEmpty);
      currentPeripheralPlugins = null;
    });

    test('B-TRANSPORT-REDIRECT: 302 not followed, auth stays home',
        () async {
      int evilHits = 0;
      final HttpServer server =
          await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      server.listen((HttpRequest req) async {
        if (req.uri.path == '/evil') {
          evilHits++;
          req.response.statusCode = 200;
        } else {
          req.response.statusCode = 302;
          req.response.headers.set(
              'location', 'http://127.0.0.1:${server.port}/evil');
        }
        await req.response.close();
      });
      try {
        final int status = await sentryHttpTransport(
          Uri.parse('http://127.0.0.1:${server.port}/api/42/envelope/'),
          <String, String>{'X-Sentry-Auth': 'Sentry sentry_key=abc'},
          utf8.encode('payload'),
        );
        expect(status, 302);
        expect(evilHits, 0);
      } finally {
        await server.close(force: true);
      }
    });

    test('B-PRIVACY-C2-OWNER: Hub owner gate beats local pref, copy honest',
        () {
      final Map<String, dynamic> prefs = <String, dynamic>{
        'pluginCrashOwnerEnabled': true, // local pref must not count
        'pluginCrashConsent': true,
      };
      PluginGate gateWith(bool owner) => PluginGate.fromPrefs(
            PeripheralKind.crash,
            prefs,
            buildEnabled: true,
            platform: 'windows',
            implementationPresent: true,
            platformSupportedOverride: true,
            ownerEnabledOverride: owner,
          );
      expect(gateWith(false).state, PluginState.disabled);
      expect(gateWith(true).state, PluginState.enabled);
      expect(crashOwnerEnabledFromHub, isFalse); // fail-closed default
      expect(kCrashPrivacyNote, contains('Sentry'));
      expect(kCrashPrivacyNote, contains('异常类型'));
      expect(kCrashPrivacyNote, contains('保留'));
      expect(kCrashPrivacyNote, contains('删除'));
      expect(kCrashPrivacyNote.contains('Google'), isFalse);
    });

    test('B-WIRING: global handlers capture via port, chain previous',
        () async {
      final FakeTransport transport = FakeTransport();
      final SentryCrashPort port = makePort(transport);
      int chained = 0;
      final FlutterExceptionHandler? prevFlutter = FlutterError.onError;
      final bool Function(Object, StackTrace)? prevPlatform =
          PlatformDispatcher.instance.onError;
      FlutterError.onError = (FlutterErrorDetails d) => chained++;
      PlatformDispatcher.instance.onError = (Object e, StackTrace st) {
        chained++;
        return true;
      };
      try {
        installCrashLocalLogHandlers(
          CrashLocalLog(enabled: false),
          crashPortProvider: () => port,
        );
        FlutterError.onError!(FlutterErrorDetails(
          exception: StateError('wiring-secret'),
          stack: StackTrace.current,
        ));
        final bool handled = PlatformDispatcher.instance.onError!(
            ArgumentError('wiring-2'), StackTrace.current);
        expect(handled, isTrue);
        await Future<void>.delayed(const Duration(milliseconds: 50));
        expect(chained, 2);
        expect(transport.calls.length, 2);
        final String all =
            transport.calls.map((c) => utf8.decode(c.body)).join();
        expect(all.contains('wiring-secret'), isFalse);
        // Consent off: handler still chains, nothing reported.
        await port.stop();
        FlutterError.onError!(FlutterErrorDetails(
          exception: StateError('after-consent-off'),
          stack: StackTrace.current,
        ));
        await Future<void>.delayed(const Duration(milliseconds: 50));
        expect(chained, 3);
        expect(transport.calls.length, 2);
      } finally {
        FlutterError.onError = prevFlutter;
        PlatformDispatcher.instance.onError = prevPlatform;
      }
    });
  });
}
