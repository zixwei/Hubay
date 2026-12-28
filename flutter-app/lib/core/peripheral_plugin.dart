import 'dart:async';
import 'dart:io' show Platform;

import 'app_log.dart';
import 'l10n.dart';

/// 外围插件接口与门控 (卡 A, 设计稿 hubay-firebase-plugin-design-20261228
/// 第 3 节): 推送 / 崩溃统计是可选外围插件, 不进核心, 可关可拆.
///
/// 核心只依赖本文件的抽象与门控, 不 import 任何厂商 SDK.
/// 本卡只落接口 + noop 默认实现 + 三级开关门控; 厂商实现
/// (push_fcm / crash_crashlytics / crash_sentry / crash_local) 是后续卡,
/// 以独立模块接入, 从构建中移除即拆除, 核心零改动.
///
/// 平台现实: Hubay 是 Windows 桌面 Flutter, firebase_messaging /
/// firebase_crashlytics 官方插件不支持 Windows. Windows 上厂商实现
/// 恒不可用, PushPort/CrashPort 恒为 noop, 设置页明示三态,
/// 不静默假装工作. Windows 推送主路径仍是 SSE + 本地通知 + wake,
/// 本插件不替代 wake 语义.

/// 外围插件种类: 推送与崩溃统计分项同意, 互不捆绑.
enum PeripheralKind { push, crash }

/// 插件三态 (设置页明示, 同 wake email_not_configured 的诚实口径).
enum PluginState {
  /// 平台支持但任一开关未开: 未启用.
  disabled,

  /// 平台支持且三级开关全开: 已启用.
  enabled,

  /// 平台无厂商实现 (如 Windows): 不可用 (平台不支持).
  unavailable,
}

/// 三态文案 (经 tr() 翻译, 中文原文为字典键, 测试钉住).
String pluginStateLabel(PluginState state) => switch (state) {
      PluginState.disabled => tr('未启用'),
      PluginState.enabled => tr('已启用'),
      PluginState.unavailable => tr('不可用 (平台不支持)'),
    };

/// 构建开关: 发行包是否带厂商插件实现. 默认关 = 厂商 SDK 不进包.
/// 后续卡接入厂商实现时以 --dart-define=HUBAY_PERIPHERAL_PLUGINS=true
/// 打开; 本卡无厂商实现, 恒为关, 故任何平台都不会误报已启用.
const bool kPeripheralPluginsBuildEnabled =
    bool.fromEnvironment('HUBAY_PERIPHERAL_PLUGINS', defaultValue: false);

/// 用户同意偏好键 (设备级, 设置页分项开关, 默认关).
String pluginConsentPrefKey(PeripheralKind kind) => switch (kind) {
      PeripheralKind.push => 'pluginPushConsent',
      PeripheralKind.crash => 'pluginCrashConsent',
    };

/// 主人开关偏好键 (租户级, 默认关; 后续由 Hub 配置下发写入,
/// 本卡只读判定, 设置页不提供开关, 避免用户自开绕过主人门控).
String pluginOwnerPrefKey(PeripheralKind kind) => switch (kind) {
      PeripheralKind.push => 'pluginPushOwnerEnabled',
      PeripheralKind.crash => 'pluginCrashOwnerEnabled',
    };

/// 厂商实现平台能力探测: FCM / Crashlytics 官方 Flutter 插件支持
/// Android/iOS/macOS (推送另含 Web, 本桌面客户端无 Web 形态),
/// Windows/Linux 不支持. 未知平台一律不可用, 不猜.
bool vendorPluginPlatformSupported(String platform) =>
    platform == 'android' || platform == 'ios' || platform == 'macos';

/// 当前平台名 (dart:io Platform.operatingSystem 口径).
String get currentPlatformName => Platform.operatingSystem;

/// 三级开关门控: 构建 / 主人 / 用户同意, 任一关即停,
/// 且平台无厂商实现时恒不可用. 默认全关 = noop 零行为变化.
class PluginGate {
  const PluginGate({
    required this.kind,
    required this.buildEnabled,
    required this.ownerEnabled,
    required this.userConsent,
    required this.platformSupported,
    this.implementationPresent = false,
  });

  /// 从偏好读主人开关与用户同意; 构建开关与平台能力可注入便于测试.
  /// 偏好缺键 / 类型不对一律按关处理, 不抛错.
  factory PluginGate.fromPrefs(
    PeripheralKind kind,
    Map<String, dynamic> prefs, {
    bool buildEnabled = kPeripheralPluginsBuildEnabled,
    String? platform,
    bool implementationPresent = false,
    bool? platformSupportedOverride,
    bool? ownerEnabledOverride,
  }) {
    return PluginGate(
      kind: kind,
      buildEnabled: buildEnabled,
      // 主人开关来源 (wuse B-PRIVACY-C2-OWNER): 崩溃卡的主人门控
      // 由 Hub 配置 crash_plugin_enabled 下发 (GET /crash/status),
      // 装配方以 override 注入; 本地偏好里的同名键不再是真值,
      // 用户改本地偏好绕不过主人门控. 未注入时才读偏好 (推送卡
      // 尚无 Hub 下发, 沿用旧口径).
      ownerEnabled:
          ownerEnabledOverride ?? prefs[pluginOwnerPrefKey(kind)] == true,
      userConsent: prefs[pluginConsentPrefKey(kind)] == true,
      // 卡 E: Sentry 支持 Windows, 平台判定与厂商插件不同,
      // 由装配方显式覆盖; 不传时仍按厂商口径 (Windows 不可用).
      platformSupported: platformSupportedOverride ??
          vendorPluginPlatformSupported(platform ?? currentPlatformName),
      implementationPresent: implementationPresent,
    );
  }

  final PeripheralKind kind;

  /// 一级: 构建开关 (发行包带厂商实现).
  final bool buildEnabled;

  /// 二级: 主人开关 (租户级显式开启).
  final bool ownerEnabled;

  /// 三级: 用户同意 (设备级分项同意).
  final bool userConsent;

  /// 平台能力: 当前平台有厂商实现.
  final bool platformSupported;

  /// 本构建是否真装配了厂商实现. 本卡无厂商实现恒 false:
  /// enabled 不可达, 不静默假装工作 (设计稿 3.3, wuse B-ENABLED-LIE).
  /// 后续厂商卡装配真实现时才传 true.
  final bool implementationPresent;

  /// 三态判定: 平台不支持优先明示不可用, 不因开关状态掩盖;
  /// 平台支持时三级全开才已启用, 否则未启用.
  PluginState get state {
    if (!platformSupported) return PluginState.unavailable;
    if (implementationPresent &&
        buildEnabled &&
        ownerEnabled &&
        userConsent) {
      return PluginState.enabled;
    }
    return PluginState.disabled;
  }

  /// 是否激活厂商实现 (等价 state == enabled).
  bool get isActive => state == PluginState.enabled;
}

/// 推送语义事件: 只带 reason + ids + count, 无标题/正文/发送者原文
/// (同 wake 无正文原则); 客户端收到后回 Hub 拉取再本地通知.
class PushMessage {
  const PushMessage({
    required this.reason,
    this.taskId,
    this.groupId,
    this.count = 1,
  });

  final String reason;
  final String? taskId;
  final String? groupId;
  final int count;
}

/// 推送端口抽象: 核心只认语义事件, 发送/接收实现可换可拆.
/// 实现义务: 失败不阻塞调用方、不向核心路径抛错 (同 wake 失败语义);
/// 撤回同意时 unregister 清本地 token 并请求 Hub 删 token 行 (后续卡).
abstract class PushPort {
  /// 注册设备推送 (取 token 并上报 Hub). 成功返回 true;
  /// noop / 不可用返回 false, 不假装注册成功.
  Future<bool> register();

  /// 注销: 停发 + 清本地 token. 幂等, 未注册时调用无副作用.
  Future<void> unregister();

  /// 入站语义事件流.
  Stream<PushMessage> get onMessage;

  /// 当前是否已注册.
  bool get isRegistered;
}

/// 推送 noop 默认实现: Windows / 未同意 / 未配置时恒用此实现,
/// 不初始化任何厂商 SDK, 无网络外发, 行为与现状一致.
class NoopPushPort implements PushPort {
  const NoopPushPort();

  @override
  Future<bool> register() async => false;

  @override
  Future<void> unregister() async {}

  @override
  Stream<PushMessage> get onMessage => const Stream<PushMessage>.empty();

  @override
  bool get isRegistered => false;
}

/// 崩溃 context 白名单: 只许版本/平台类元数据,
/// 禁止任务标题/消息正文/密钥/用户标识进 context (设计稿第 6 节).
const Set<String> kCrashContextWhitelist = <String>{
  'appVersion',
  'platform',
  'osVersion',
  'locale',
};

/// 崩溃 context 逐键值格式 (wuse B-CONTEXT-VALUE-FORMAT):
/// 键白名单不够, 值必须是该键的形状 (版本号/平台名/系统版本/
/// 语言标签), 散文/路径/用户名/超长/非字符串一律整段丢弃,
/// 不做截断保留. 格式通过后再走脱敏管线双保险.
final Map<String, RegExp> kCrashContextValueFormats =
    <String, RegExp>{
  'appVersion': RegExp(r'^[0-9A-Za-z][0-9A-Za-z.+\-]{0,31}$'),
  'platform': RegExp(r'^(windows|macos|linux|android|ios|web)$'),
  'osVersion': RegExp(r'^[0-9A-Za-z][0-9A-Za-z.+\-_]{0,31}$'),
  'locale': RegExp(r'^[a-z]{2,3}(-[A-Za-z]{2,4})?$'),
};

/// 过滤 + 脱敏崩溃 context: 白名单外键整段丢弃, 白名单值须过
/// 逐键格式 (非字符串丢弃), 再走 app_log 脱敏管线.
Map<String, String> sanitizeCrashContext(Map<String, Object?> context) {
  final Map<String, String> out = <String, String>{};
  context.forEach((String key, Object? value) {
    final RegExp? format = kCrashContextValueFormats[key];
    if (format == null || value is! String) return;
    if (!format.hasMatch(value)) return;
    out[key] = sanitizeLogText(value);
  });
  return out;
}

/// 崩溃上报隐私文案 (设计 C2, wuse B-PRIVACY-C2-OWNER): 设置页
/// 明示字段清单/去向/保留与删除边界, 不再笼统称厂商. 保留期由
/// 自托管 Sentry 服务端配置决定, 本地开关只能停发, 已上报数据
/// 需在 Sentry 后台按项目保留策略删除, 文案如实说明不承诺本地删.
String get kCrashPrivacyNote => tr('崩溃聚合走自托管 Sentry: 仅上报异常类型、堆栈符号、应用版本、平台、系统版本与语言, 不上报异常消息、任务内容与用户标识。未配置 DSN 或主人开关未开时不上报; 关闭同意即停发, 已上报数据的保留与删除由 Sentry 后台的项目保留策略决定, 本地开关不删除已上报数据。本地诊断日志另行开关。');

/// Hub 下发的崩溃主人开关 (crash_plugin_enabled) 当前值.
/// 默认 false fail-closed: 启动时向 Hub 查询 (GET /crash/status)
/// 成功才更新, 查询失败/离线保持 false, 不缓存上次 true 跨启动.
bool crashOwnerEnabledFromHub = false;

/// 崩溃统计端口抽象: 实现可换 (Crashlytics / 自托管 Sentry / 本地日志).
/// 实现义务: 同意先于初始化; 关闭后停采; context 只收白名单
/// (实现内部仍须过 sanitizeCrashContext, 不信任调用方);
/// 失败只记本地脱敏日志, 永不上抛到核心路径.
abstract class CrashPort {
  Future<void> captureException(
    Object error,
    StackTrace? stackTrace, {
    Map<String, Object?> context = const <String, Object?>{},
  });

  Future<void> captureMessage(
    String message, {
    Map<String, Object?> context = const <String, Object?>{},
  });

  /// 设置常驻 context (单键, 白名单外忽略).
  void setContext(String key, Object? value);

  /// 撤回同意: 停采 + 清本地待报. 幂等.
  Future<void> stop();
}

/// 可恢复的崩溃实现 (卡 E Sentry): 同意关 stop 后, 同意重开且门控
/// 激活时 resume 恢复上报, 不必重启. noop 不实现本接口.
abstract class ResumableCrashPort extends CrashPort {
  void resume();
}

/// 崩溃 noop 默认实现: 默认关时恒用此实现, 全部丢弃, 不落盘不出境.
class NoopCrashPort implements CrashPort {
  const NoopCrashPort();

  @override
  Future<void> captureException(
    Object error,
    StackTrace? stackTrace, {
    Map<String, Object?> context = const <String, Object?>{},
  }) async {}

  @override
  Future<void> captureMessage(
    String message, {
    Map<String, Object?> context = const <String, Object?>{},
  }) async {}

  @override
  void setContext(String key, Object? value) {}

  @override
  Future<void> stop() async {}
}

/// 外围插件装配结果: 两端口 + 各自门控 (设置页三态与核心调用共用).
class PeripheralPlugins {
  const PeripheralPlugins({
    required this.push,
    required this.crash,
    required this.pushGate,
    required this.crashGate,
  });

  final PushPort push;
  final CrashPort crash;
  final PluginGate pushGate;
  final PluginGate crashGate;

  PluginGate gateFor(PeripheralKind kind) =>
      kind == PeripheralKind.push ? pushGate : crashGate;
}

/// 已装配的外围插件 (init 后保留, 设置页同意开关接线用).
/// 撤回同意必须真调 unregister/stop, 不能只写偏好 (wuse B-REVOKE-LIE).
PeripheralPlugins? currentPeripheralPlugins;

int _consentChangeGeneration = 0;

/// init 完成前到达的同意变更 (wuse B-STOP-INFLIGHT): 装配尚未
/// 完成时变更不能丢, 先记最新偏好, init 收尾时按最新值收敛
/// 门控与端口状态, 不被 init 的旧偏好快照覆盖.
final Map<PeripheralKind, Map<String, dynamic>> _pendingConsentPrefs =
    <PeripheralKind, Map<String, dynamic>>{};

/// 同意开关变更接线: 关 -> unregister/stop 立即停; 开 -> 按新偏好
/// 重判门控, 激活才 register (无厂商实现时门控不激活, 不假装).
/// 串行化: 代次计数丢弃过期变更, 防关->开快速切换重入.
/// 返回重判后的门控 (设置页三态真值). 失败只记脱敏日志不上抛.
Future<PluginGate> applyPeripheralConsentChange(
  PeripheralKind kind, {
  required Map<String, dynamic> prefs,
  String? platform,
  bool buildEnabled = kPeripheralPluginsBuildEnabled,
  PeripheralPlugins? plugins,
  bool? ownerEnabledOverride,
}) async {
  final int generation = ++_consentChangeGeneration;
  final PeripheralPlugins? assembled = plugins ?? currentPeripheralPlugins;
  if (assembled == null) {
    _pendingConsentPrefs[kind] = Map<String, dynamic>.of(prefs);
  }
  final bool consent = prefs[pluginConsentPrefKey(kind)] == true;
  final PluginGate gate = PluginGate.fromPrefs(
    kind,
    prefs,
    buildEnabled: buildEnabled,
    platform: platform,
    implementationPresent: assembled?.gateFor(kind).implementationPresent ??
        false,
    // 平台能力继承已装配门控 (卡 E Sentry 的 Windows 支持与厂商
    // 口径不同, 装配时已判定, 同意变更不重判平台).
    platformSupportedOverride: assembled?.gateFor(kind).platformSupported,
    ownerEnabledOverride: ownerEnabledOverride,
  );
  if (assembled == null) return gate;
  try {
    if (!consent) {
      if (kind == PeripheralKind.push) {
        await assembled.push.unregister();
      } else {
        await assembled.crash.stop();
      }
    } else if (gate.isActive && kind == PeripheralKind.push) {
      await assembled.push.register();
    } else if (gate.isActive && kind == PeripheralKind.crash) {
      final CrashPort crash = assembled.crash;
      if (crash is ResumableCrashPort) crash.resume();
    }
  } catch (e, st) {
    logSwallowed('peripheral_plugin.consentChange', e, st);
  }
  if (generation != _consentChangeGeneration) {
    // 已有更新的变更接管, 本次结果作废, 以最新偏好重判为准.
    return PluginGate.fromPrefs(kind, prefs,
        buildEnabled: buildEnabled,
        platform: platform,
        implementationPresent: gate.implementationPresent,
        platformSupportedOverride: gate.platformSupported,
        ownerEnabledOverride: ownerEnabledOverride);
  }
  return gate;
}

/// 初始化外围插件: 异步 best-effort, 带超时, try/catch 全包,
/// 核心启动不 await 本函数结果之外的任何插件动作,
/// 插件失败只记本地脱敏日志, 永不上抛到启动/登录/SSE/wake 路径.
///
/// 本卡无厂商实现, 两端口恒为 noop; 后续卡在此按 gate.isActive
/// 装配厂商实现, 门控关时仍回 noop. [pushPortOverride] /
/// [crashPortOverride] 仅供测试注入失败实现验证不阻塞语义.
Future<PeripheralPlugins> initPeripheralPlugins({
  required Map<String, dynamic> prefs,
  String? platform,
  bool buildEnabled = kPeripheralPluginsBuildEnabled,
  Duration timeout = const Duration(seconds: 3),
  PushPort? pushPortOverride,
  CrashPort? crashPortOverride,
  bool? crashPlatformSupportedOverride,
  bool? crashOwnerEnabledOverride,
}) async {
  final int generationAtStart = _consentChangeGeneration;
  // 装配本身异步: 让出事件循环, 期间到达的同意变更先记 pending,
  // 收尾时按最新偏好收敛 (B-STOP-INFLIGHT), 不被旧快照覆盖。
  await Future<void>.value();
  final PluginGate pushGate = PluginGate.fromPrefs(
    PeripheralKind.push,
    prefs,
    buildEnabled: buildEnabled,
    platform: platform,
    implementationPresent: pushPortOverride != null,
  );
  final PluginGate crashGate = PluginGate.fromPrefs(
    PeripheralKind.crash,
    prefs,
    buildEnabled: buildEnabled,
    platform: platform,
    implementationPresent: crashPortOverride != null,
    platformSupportedOverride: crashPlatformSupportedOverride,
    ownerEnabledOverride: crashOwnerEnabledOverride,
  );
  final PushPort push = pushPortOverride ?? const NoopPushPort();
  final CrashPort crash = crashPortOverride ?? const NoopCrashPort();
  // 仅门控激活时才触碰实现注册; 默认关零行为变化 (连 register 都不调).
  if (pushGate.isActive) {
    try {
      await push.register().timeout(timeout);
    } catch (e, st) {
      logSwallowed('peripheral_plugin.pushRegister', e, st);
    }
  }
  PeripheralPlugins assembled = PeripheralPlugins(
    push: push,
    crash: crash,
    pushGate: pushGate,
    crashGate: crashGate,
  );
  currentPeripheralPlugins = assembled;
  // init 期间有同意变更: 按最新偏好收敛, 旧快照不覆盖新决定
  // (wuse B-STOP-INFLIGHT). 变更在装配前到达时端口还没接线,
  // 这里补 stop/resume/unregister 并重判门控.
  if (_consentChangeGeneration != generationAtStart ||
      _pendingConsentPrefs.isNotEmpty) {
    final Map<PeripheralKind, Map<String, dynamic>> pending =
        Map<PeripheralKind, Map<String, dynamic>>.of(
            _pendingConsentPrefs);
    _pendingConsentPrefs.clear();
    for (final MapEntry<PeripheralKind, Map<String, dynamic>> entry
        in pending.entries) {
      final PluginGate gate = await applyPeripheralConsentChange(
        entry.key,
        prefs: entry.value,
        platform: platform,
        buildEnabled: buildEnabled,
        plugins: assembled,
        ownerEnabledOverride: entry.key == PeripheralKind.crash
            ? crashOwnerEnabledOverride
            : null,
      );
      assembled = PeripheralPlugins(
        push: assembled.push,
        crash: assembled.crash,
        pushGate:
            entry.key == PeripheralKind.push ? gate : assembled.pushGate,
        crashGate: entry.key == PeripheralKind.crash
            ? gate
            : assembled.crashGate,
      );
      currentPeripheralPlugins = assembled;
    }
  }
  return assembled;
}
