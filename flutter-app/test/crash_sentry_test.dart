import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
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
}
