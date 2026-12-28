import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/peripheral_plugin.dart';

/// 注册即抛错的假实现: 验证初始化 best-effort 不上抛.
class _ThrowingPushPort implements PushPort {
  bool registerCalled = false;

  @override
  Future<bool> register() async {
    registerCalled = true;
    throw StateError('vendor init failed');
  }

  @override
  Future<void> unregister() async {}

  @override
  Stream<PushMessage> get onMessage => const Stream<PushMessage>.empty();

  @override
  bool get isRegistered => false;
}

class _RecordingPushPort implements PushPort {
  int registerCalls = 0;
  int unregisterCalls = 0;
  @override
  Future<bool> register() async { registerCalls++; return true; }
  @override
  Future<void> unregister() async { unregisterCalls++; }
  @override
  Stream<PushMessage> get onMessage => const Stream<PushMessage>.empty();
  @override
  bool get isRegistered => registerCalls > unregisterCalls;
}

class _RecordingCrashPort implements CrashPort {
  int stopCalls = 0;
  @override
  Future<void> captureException(Object e, StackTrace? st,
      {Map<String, Object?> context = const <String, Object?>{}}) async {}
  @override
  Future<void> captureMessage(String m,
      {Map<String, Object?> context = const <String, Object?>{}}) async {}
  @override
  void setContext(String key, Object? value) {}
  @override
  Future<void> stop() async { stopCalls++; }
}

Map<String, dynamic> _prefs({
  bool pushConsent = false,
  bool crashConsent = false,
  bool pushOwner = false,
  bool crashOwner = false,
}) =>
    <String, dynamic>{
      'pluginPushConsent': pushConsent,
      'pluginCrashConsent': crashConsent,
      'pluginPushOwnerEnabled': pushOwner,
      'pluginCrashOwnerEnabled': crashOwner,
    };

void main() {
  group('PluginGate 三级开关门控', () {
    test('默认全关: 支持平台未启用, Windows 不可用', () {
      final PluginGate android = PluginGate.fromPrefs(
          PeripheralKind.push, _prefs(),
          platform: 'android');
      expect(android.state, PluginState.disabled);
      expect(android.isActive, isFalse);
      final PluginGate windows = PluginGate.fromPrefs(
          PeripheralKind.push, _prefs(),
          platform: 'windows');
      expect(windows.state, PluginState.unavailable);
      expect(windows.isActive, isFalse);
    });

    test('空偏好 / 坏类型按关处理不抛错', () {
      final PluginGate g = PluginGate.fromPrefs(
          PeripheralKind.crash, <String, dynamic>{'pluginCrashConsent': 'yes'},
          buildEnabled: true, platform: 'android');
      expect(g.userConsent, isFalse);
      expect(g.state, PluginState.disabled);
    });

    test('三级全开 + 平台支持 = 已启用', () {
      final PluginGate g = PluginGate.fromPrefs(
        PeripheralKind.push,
        _prefs(pushConsent: true, pushOwner: true),
        buildEnabled: true,
        platform: 'android',
        implementationPresent: true,
      );
      expect(g.state, PluginState.enabled);
      expect(g.isActive, isTrue);
    });

    test('任一级关即未启用 (构建/主人/同意逐一)', () {
      for (final PluginGate g in <PluginGate>[
        // 构建关
        PluginGate.fromPrefs(PeripheralKind.push,
            _prefs(pushConsent: true, pushOwner: true),
            buildEnabled: false, platform: 'ios'),
        // 主人关
        PluginGate.fromPrefs(
            PeripheralKind.push, _prefs(pushConsent: true),
            buildEnabled: true, platform: 'ios'),
        // 同意关
        PluginGate.fromPrefs(PeripheralKind.push, _prefs(pushOwner: true),
            buildEnabled: true, platform: 'ios'),
      ]) {
        expect(g.state, PluginState.disabled);
        expect(g.isActive, isFalse);
      }
    });

    test('Windows 三级全开仍不可用 (平台不支持不掩盖)', () {
      for (final PeripheralKind kind in PeripheralKind.values) {
        final PluginGate g = PluginGate.fromPrefs(
          kind,
          _prefs(
              pushConsent: true,
              crashConsent: true,
              pushOwner: true,
              crashOwner: true),
          buildEnabled: true,
          platform: 'windows',
        );
        expect(g.state, PluginState.unavailable, reason: '$kind');
        expect(g.isActive, isFalse, reason: '$kind');
      }
    });

    test('平台能力: android/ios/macos 支持, windows/linux/未知不支持', () {
      for (final String p in <String>['android', 'ios', 'macos']) {
        expect(vendorPluginPlatformSupported(p), isTrue, reason: p);
      }
      for (final String p in <String>['windows', 'linux', 'fuchsia', '']) {
        expect(vendorPluginPlatformSupported(p), isFalse, reason: p);
      }
    });

    test('推送/崩溃分项同意互不捆绑', () {
      final Map<String, dynamic> prefs =
          _prefs(pushConsent: true, pushOwner: true, crashOwner: true);
      expect(
          PluginGate.fromPrefs(PeripheralKind.push, prefs,
                  buildEnabled: true,
                  platform: 'android',
                  implementationPresent: true)
              .state,
          PluginState.enabled);
      expect(
          PluginGate.fromPrefs(PeripheralKind.crash, prefs,
                  buildEnabled: true, platform: 'android')
              .state,
          PluginState.disabled);
    });

    test('同意开关切换: 偏好翻转即时改变门控判定', () {
      final Map<String, dynamic> prefs = _prefs(pushOwner: true);
      PluginState state() => PluginGate.fromPrefs(PeripheralKind.push, prefs,
              buildEnabled: true,
              platform: 'android',
              implementationPresent: true)
          .state;
      expect(state(), PluginState.disabled);
      prefs[pluginConsentPrefKey(PeripheralKind.push)] = true;
      expect(state(), PluginState.enabled);
      prefs[pluginConsentPrefKey(PeripheralKind.push)] = false;
      expect(state(), PluginState.disabled);
    });
  });

    test('B-ENABLED-LIE: 无厂商实现时三级全开也不能已启用', () {
      for (final String platform in <String>['android', 'ios', 'macos']) {
        final PluginGate g = PluginGate.fromPrefs(
          PeripheralKind.push,
          _prefs(pushConsent: true, pushOwner: true),
          buildEnabled: true,
          platform: platform,
        );
        expect(g.state, PluginState.disabled, reason: platform);
        expect(g.isActive, isFalse, reason: platform);
      }
    });
  });

  group('同意开关接线 B-REVOKE-LIE', () {
    test('关同意真调 unregister/stop, 开同意无实现不假装注册', () async {
      final _RecordingPushPort push = _RecordingPushPort();
      final _RecordingCrashPort crash = _RecordingCrashPort();
      final PeripheralPlugins plugins = await initPeripheralPlugins(
        prefs: _prefs(pushConsent: true, crashConsent: true,
            pushOwner: true, crashOwner: true),
        platform: 'android',
        buildEnabled: true,
        pushPortOverride: push,
        crashPortOverride: crash,
      );
      expect(currentPeripheralPlugins, same(plugins));
      final PluginGate off = await applyPeripheralConsentChange(
        PeripheralKind.push,
        prefs: _prefs(pushOwner: true),
        platform: 'android',
        buildEnabled: true,
        plugins: plugins,
      );
      expect(push.unregisterCalls, 1);
      expect(off.state, PluginState.disabled);
      await applyPeripheralConsentChange(
        PeripheralKind.crash,
        prefs: _prefs(crashOwner: true),
        platform: 'android',
        buildEnabled: true,
        plugins: plugins,
      );
      expect(crash.stopCalls, 1);
      // 无厂商实现的装配: 开同意不调 register, 状态不已启用
      final _RecordingPushPort noopPush = _RecordingPushPort();
      final PeripheralPlugins noopPlugins = PeripheralPlugins(
        push: noopPush,
        crash: const NoopCrashPort(),
        pushGate: PluginGate.fromPrefs(PeripheralKind.push, _prefs(),
            buildEnabled: true, platform: 'android'),
        crashGate: PluginGate.fromPrefs(PeripheralKind.crash, _prefs(),
            buildEnabled: true, platform: 'android'),
      );
      final PluginGate on = await applyPeripheralConsentChange(
        PeripheralKind.push,
        prefs: _prefs(pushConsent: true, pushOwner: true),
        platform: 'android',
        buildEnabled: true,
        plugins: noopPlugins,
      );
      expect(noopPush.registerCalls, 0);
      expect(on.state, PluginState.disabled);
    });
  });

  group('三态文案', () {
    test('未启用/已启用/不可用原文钉住', () {
      expect(pluginStateLabel(PluginState.disabled), '未启用');
      expect(pluginStateLabel(PluginState.enabled), '已启用');
      expect(pluginStateLabel(PluginState.unavailable), '不可用 (平台不支持)');
    });
  });

  group('noop 默认实现', () {
    test('NoopPushPort: register 假装不成功, 无事件, 注销幂等', () async {
      const NoopPushPort push = NoopPushPort();
      expect(await push.register(), isFalse);
      expect(push.isRegistered, isFalse);
      expect(await push.onMessage.isEmpty, isTrue);
      await push.unregister();
      await push.unregister();
    });

    test('NoopCrashPort: 全部丢弃不抛错', () async {
      const NoopCrashPort crash = NoopCrashPort();
      await crash.captureException(StateError('x'), StackTrace.current,
          context: <String, Object?>{'appVersion': '0.1.102'});
      await crash.captureMessage('hello');
      crash.setContext('appVersion', '0.1.102');
      crash.setContext('taskTitle', '不应被收');
    });
  });

  group('崩溃 context 白名单 + 脱敏', () {
    test('白名单外键整段丢弃 (正文/标题/密钥不进)', () {
      final Map<String, String> out = sanitizeCrashContext(<String, Object?>{
        'appVersion': '0.1.102',
        'platform': 'windows',
        'taskTitle': '秘密任务标题',
        'messageBody': '秘密正文',
        'token': 'abc123secret',
      });
      expect(out.keys, containsAll(<String>['appVersion', 'platform']));
      expect(out.containsKey('taskTitle'), isFalse);
      expect(out.containsKey('messageBody'), isFalse);
      expect(out.containsKey('token'), isFalse);
      expect(out.values.join(), isNot(contains('秘密')));
    });

    test('白名单值再过脱敏管线', () {
      final Map<String, String> out = sanitizeCrashContext(<String, Object?>{
        'osVersion': 'token=abc123secret',
        'locale': null,
      });
      expect(out['osVersion'], isNot(contains('abc123secret')));
      expect(out.containsKey('locale'), isFalse);
    });
  });

  group('initPeripheralPlugins best-effort', () {
    test('默认关: noop 端口, 不触碰注册, 门控未激活', () async {
      final _ThrowingPushPort fake = _ThrowingPushPort();
      final PeripheralPlugins plugins = await initPeripheralPlugins(
        prefs: _prefs(),
        platform: 'windows',
        pushPortOverride: fake,
      );
      expect(fake.registerCalled, isFalse);
      expect(plugins.pushGate.state, PluginState.unavailable);
      expect(plugins.crashGate.state, PluginState.unavailable);
      expect(plugins.crash, isA<NoopCrashPort>());
    });

    test('门控激活但实现抛错: 不上抛, 照常返回', () async {
      final _ThrowingPushPort fake = _ThrowingPushPort();
      final PeripheralPlugins plugins = await initPeripheralPlugins(
        prefs: _prefs(pushConsent: true, pushOwner: true),
        platform: 'android',
        buildEnabled: true,
        pushPortOverride: fake,
      );
      expect(fake.registerCalled, isTrue);
      expect(plugins.pushGate.state, PluginState.enabled);
    });

    test('无注入时两端口恒 noop (本卡无厂商实现)', () async {
      final PeripheralPlugins plugins = await initPeripheralPlugins(
        prefs: _prefs(
            pushConsent: true,
            crashConsent: true,
            pushOwner: true,
            crashOwner: true),
        platform: 'android',
        buildEnabled: true,
      );
      expect(plugins.push, isA<NoopPushPort>());
      expect(plugins.crash, isA<NoopCrashPort>());
      expect(await plugins.push.register(), isFalse);
      expect(plugins.pushGate.state, PluginState.disabled);
      expect(plugins.crashGate.state, PluginState.disabled);
    });
  });
}
