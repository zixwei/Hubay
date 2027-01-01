import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:crypto/crypto.dart';
import 'package:dio/dio.dart';
import 'package:flutter/cupertino.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:screen_retriever/screen_retriever.dart';
import 'package:window_manager/window_manager.dart';

import 'core/api_client.dart';
import 'core/billing_purchase.dart';
import 'core/account_profile.dart';
import 'core/auth_store.dart';
import 'core/badge_refresh.dart';
import 'core/connect_instruction.dart';
import 'core/connectable_agents.dart';
import 'core/embedded_hub.dart';
import 'core/errors.dart';
import 'core/event_stream.dart';
import 'core/identity_binding.dart';
import 'core/login_controller.dart';
import 'core/models.dart';
import 'core/subscription_status.dart';
import 'core/vendor_logos.dart';
import 'core/thin_client.dart';
import 'core/tunnel.dart';
import 'core/window_bounds.dart';
import 'core/time_format.dart';
import 'pages/agents_page.dart';
import 'pages/home_workbench_page.dart';
import 'pages/approvals_page.dart';
import 'pages/login_page.dart';
import 'pages/search_page.dart';
import 'pages/skillpedia_page.dart';
import 'pages/workspace_hubs.dart';
import 'theme/app_theme.dart';
import 'widgets/app_top_bar.dart';
import 'widgets/lazy_keep_alive_stack.dart';
import 'widgets/nav_badge.dart';
import 'widgets/password_field.dart';
import 'widgets/window_controls.dart';
import 'core/l10n.dart';
import 'core/app_log.dart';
import 'core/peripheral_plugin.dart';
import 'core/crash_local_log.dart';
import 'core/crash_sentry.dart';

part 'main_settings_page.dart';
part 'main_shell.dart';
part 'main_update.dart';
part 'main_settings_panel.dart';
part 'main_shell_ext1.dart';
part 'main_shell_ext2.dart';
part 'main_settings_panel_ext1.dart';
part 'main_settings_panel_ext2.dart';

final GlobalKey<ScaffoldMessengerState> rootScaffoldMessengerKey =
    GlobalKey<ScaffoldMessengerState>();

/// 全局错误提示, 供任意位置调用。
void showGlobalError(String message) {
  final ScaffoldMessengerState? messenger =
      rootScaffoldMessengerKey.currentState;
  messenger?.showSnackBar(SnackBar(content: Text(message)));
}

/// 当前版本: 与 pubspec.yaml 的 version 一致 (本补丁不改版本号)。
const String kAppVersion = String.fromEnvironment(
  'APP_VERSION',
  defaultValue: '0.1.0',
);

/// 版本清单 URL (Windows 与 Chrome 共用, §4.12 / §9 第 4 条)。
/// 清单尚未建立: 留空 = "未找到版本清单"; xuse 建好后只改这一处。
const String kUpdateManifestUrl = 'https://raw.githubusercontent.com/zixwei/Hubay/main/update-manifest.json';

/// raw 域不可达/503 时的清单备用源 (jsDelivr 镜像同一文件)。
/// 只在主源失败时用; 版本比较防降级, 安装包仍由清单 sha256 校验。
const String kUpdateManifestFallbackUrl =
    'https://cdn.jsdelivr.net/gh/zixwei/Hubay@main/update-manifest.json';

/// 设置面板各组 (§4.6) 的默认值, 键名与 Chrome storage.js 的 DEFAULT_PREFS 一致。
const Map<String, dynamic> kDefaultPrefs = <String, dynamic>{
  'language': 'zh-CN',
  'timeFormat': '24h',
  'timezone': 'America/New_York',
  'theme': 'dark',
  'glass': true,
  'reduceMotion': false,
  'compactList': false,
  'permReadFiles': true,
  'permApproveCommands': true,
  'permNetwork': true,
  'permLocation': false,
  'permDiagnostics': false,
  'notifyNewApprovals': true,
  'notifyTaskCompleted': true,
  'notifyOnlyWhenIdle': false,
  'displayName': '',
  'startPage': 'agents',
  'restoreLastSession': true,
  'desktopNotifications': true,
  'sound': false,
  'autoUpdate': true,
  'remoteTunnel': false,
  // 外围插件 (推送/崩溃统计) 分项同意 + 主人开关, 默认全关零行为变化;
  // Windows 无厂商实现恒不可用, 设置页明示三态 (卡 A 门控骨架)。
  'pluginPushConsent': false,
  'pluginCrashConsent': false,
  'pluginPushOwnerEnabled': false,
  'pluginCrashOwnerEnabled': false,
  // 导航自定义: 顺序/隐藏的入口 id 逗号串 (空=默认全显)。
  'navOrder': '',
  'navHidden': '',
};

/// 类型安全读字符串偏好: 非字符串 (坏存储/旧版本写错类型) 一律
/// 回退空串, 不抛 TypeError。主壳顶栏与设置页共用。
String prefString(Map<String, dynamic> prefs, String key) {
  final dynamic v = prefs[key];
  return v is String ? v : '';
}

/// 设置真实存取 (flutter_secure_storage), 与凭据分键。
class PrefsStore {
  static const FlutterSecureStorage _storage = FlutterSecureStorage();
  static const String _key = 'app_prefs';
  static const String _keyPendingInstaller = 'pending_installer';
  static const String _keyPendingInstallerVersion = 'pending_installer_version';
  static const String _keyPendingInstallerSha256 = 'pending_installer_sha256';
  static const String _keyLastLaunchedUpdate = 'last_launched_update_version';
  static const String _keyLastLaunchedUpdateAt = 'last_launched_update_at';
  static const String _keyLastUpdateError = 'last_update_error';
  static const String _keyWindowBounds = 'window_bounds';

  static Future<Map<String, dynamic>> read() async {
    final Map<String, dynamic> out = Map<String, dynamic>.of(kDefaultPrefs);
    try {
      final String? raw = await _storage.read(key: _key);
      if (raw != null && raw.isNotEmpty) {
        final dynamic decoded = jsonDecode(raw);
        if (decoded is Map) {
          // 类型过滤: 存储被写坏 (如 displayName 存成数字/数组/对象)
          // 时只接受与默认值同类型的值, 其余保留默认。否则主壳每帧
          // build 里的 `as String?` 铸造会抛 TypeError 崩整个界面。
          decoded.forEach((dynamic k, dynamic v) {
            final String key = k.toString();
            final dynamic fallback = kDefaultPrefs[key];
            if (fallback == null || v.runtimeType == fallback.runtimeType) {
              out[key] = v;
            }
          });
        }
      }
    } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
      // 损坏按默认值处理。
    }
    return out;
  }

  static Future<void> write(Map<String, dynamic> prefs) =>
      _storage.write(key: _key, value: jsonEncode(prefs));

  static Future<String?> readPendingInstaller() async {
    try {
      return await _storage.read(key: _keyPendingInstaller);
    } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
      return null;
    }
  }

  static Future<void> writePendingInstaller(String? path,
      [String? version, String? sha256]) async {
    if (path == null) {
      await clearPendingInstaller();
      return;
    }
    await _storage.write(key: _keyPendingInstaller, value: path);
    if (version != null) {
      await _storage.write(key: _keyPendingInstallerVersion, value: version);
    }
    if (sha256 != null) {
      await _storage.write(
          key: _keyPendingInstallerSha256, value: sha256.toLowerCase());
    } else {
      await _storage.delete(key: _keyPendingInstallerSha256);
    }
  }

  static Future<void> clearPendingInstaller() async {
    await _storage.delete(key: _keyPendingInstaller);
    await _storage.delete(key: _keyPendingInstallerVersion);
    await _storage.delete(key: _keyPendingInstallerSha256);
  }

  static Future<String?> readPendingInstallerVersion() =>
      _storage.read(key: _keyPendingInstallerVersion);

  static Future<String?> readPendingInstallerSha256() async {
    try {
      return await _storage.read(key: _keyPendingInstallerSha256);
    } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
      return null;
    }
  }

  static Future<void> markUpdateLaunched(String version) async {
    await _storage.write(key: _keyLastLaunchedUpdate, value: version);
    await _storage.write(
        key: _keyLastLaunchedUpdateAt,
        value: DateTime.now().toUtc().toIso8601String());
  }

  static Future<bool> wasUpdateLaunched(String version) async =>
      await _storage.read(key: _keyLastLaunchedUpdate) == version;

  /// 上次拉起安装器的版本与时间 (#jfkinx): 安装没成时靠它决定多久后
  /// 自动重试, 不再像旧逻辑那样同版本永久不再自动下载。
  static Future<({String? version, DateTime? at})> readLastUpdateLaunch() async {
    try {
      final String? version = await _storage.read(key: _keyLastLaunchedUpdate);
      final String? at = await _storage.read(key: _keyLastLaunchedUpdateAt);
      return (version: version, at: at == null ? null : DateTime.tryParse(at));
    } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
      return (version: null, at: null);
    }
  }

  /// 启动时 pending 安装失败的原因, 主壳读到后提示一次再清掉,
  /// 不再静默吞错 (#jfkinx)。
  static Future<void> writeLastUpdateError(String message) =>
      _storage.write(key: _keyLastUpdateError, value: message);

  static Future<String?> takeLastUpdateError() async {
    try {
      final String? v = await _storage.read(key: _keyLastUpdateError);
      if (v != null) await _storage.delete(key: _keyLastUpdateError);
      return v;
    } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
      return null;
    }
  }

  static Future<WindowBounds?> readWindowBounds() async {
    try {
      return WindowBounds.decode(await _storage.read(key: _keyWindowBounds));
    } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
      return null;
    }
  }

  static Future<void> writeWindowBounds(WindowBounds bounds) =>
      _storage.write(key: _keyWindowBounds, value: bounds.encode());
}

/// 原生窗口边框跟随应用主题, 不跟 Windows 系统主题: 系统浅色 + 应用深色
/// 时旧逻辑把 8px 缩放边框涂白, 左右两条白边。通道在 runner 里实现,
/// 测试/非 Windows 环境没有实现时静默跳过。
const MethodChannel _windowFrameChannel =
    MethodChannel('octopus/window_frame');
bool? _lastFrameDark;

void syncWindowFrameTheme(bool dark) {
  if (_lastFrameDark == dark) return;
  _lastFrameDark = dark;
  () async {
    try {
      await _windowFrameChannel.invokeMethod<void>('setDark', dark);
      await windowManager.setBackgroundColor(
          dark ? AppColors.darkBackground : AppColors.lightBackground);
    } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
      // 无原生实现 (测试) 不影响界面; 清掉标记, 下次 build 再试,
      // 免得通道瞬时失败后边框颜色永远停在旧值。
      if (_lastFrameDark == dark) _lastFrameDark = null;
    }
  }();
}

/// 读上次窗口位置并按当前显示器可见区校验: 第二屏拔掉后坐标落在不存在的
/// 屏上时钳回主屏内, 不让窗口恢复到屏幕外。拿不到显示器信息时回退 null
/// (默认 16:9 居中), 同样不冒开到屏外的险。
Future<WindowBounds?> readValidatedWindowBounds() async {
  final WindowBounds? saved = await PrefsStore.readWindowBounds();
  if (saved == null) return null;
  Rect visibleAreaOf(Display display) => Rect.fromLTWH(
        display.visiblePosition?.dx ?? 0,
        display.visiblePosition?.dy ?? 0,
        display.visibleSize?.width ?? display.size.width,
        display.visibleSize?.height ?? display.size.height,
      );
  try {
    final List<Rect> areas =
        (await screenRetriever.getAllDisplays()).map(visibleAreaOf).toList();
    Rect? primaryArea;
    try {
      primaryArea = visibleAreaOf(await screenRetriever.getPrimaryDisplay());
    } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
      // 主屏拿不到就钳进第一块可见区 (clampToVisibleAreas 内回退)。
    }
    return saved.clampToVisibleAreas(areas, primaryArea: primaryArea);
  } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
    return null;
  }
}

/// 记住窗口尺寸/位置/最大化, 下次启动恢复; 最大化时保留还原尺寸。
class _RememberWindowBounds with WindowListener {
  _RememberWindowBounds(this._lastNormal);

  Rect? _lastNormal;
  Timer? _debounce;

  void _schedule() {
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 500), _save);
  }

  Future<void> _save() async {
    try {
      if (await windowManager.isMinimized() ||
          await windowManager.isFullScreen()) {
        return;
      }
      final bool maximized = await windowManager.isMaximized();
      if (!maximized) {
        _lastNormal = await windowManager.getBounds();
      }
      final Rect? rect = _lastNormal;
      if (rect == null) return;
      await PrefsStore.writeWindowBounds(
          WindowBounds(rect: rect, maximized: maximized));
    } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
      // 存不上不影响使用, 下次回退默认尺寸。
    }
  }

  @override
  void onWindowResized() => _schedule();

  @override
  void onWindowMoved() => _schedule();

  @override
  void onWindowMaximize() => _schedule();

  @override
  void onWindowUnmaximize() => _schedule();
}

final ValueNotifier<Map<String, dynamic>> appPrefs =
    ValueNotifier<Map<String, dynamic>>(Map<String, dynamic>.of(kDefaultPrefs));

/// 诊断日志同意同步 (卡 B): permDiagnostics 开才落盘;
/// 关 = 立即停写并删本地日志 (撤回同意)。
void syncCrashLocalLogConsent() {
  final bool on = appPrefs.value['permDiagnostics'] == true;
  CrashLocalLog.instance.enabled = on;
  if (!on) CrashLocalLog.instance.clear();
}

/// 先改内存再写存储; 写入失败时把该键恢复成旧值并抛出, 由调用方提示。
Future<void> updatePref(String key, dynamic value) async {
  final bool hadOld = appPrefs.value.containsKey(key);
  final dynamic old = appPrefs.value[key];
  final Map<String, dynamic> next = Map<String, dynamic>.of(appPrefs.value)
    ..[key] = value;
  appPrefs.value = next;
  if (key == 'language') appLanguage.value = value as String;
  try {
    await PrefsStore.write(next);
  } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
    final Map<String, dynamic> restored = Map<String, dynamic>.of(appPrefs.value);
    if (hadOld) {
      restored[key] = old;
    } else {
      restored.remove(key);
    }
    appPrefs.value = restored;
    if (key == 'language') {
      appLanguage.value = restored['language'] as String? ?? 'zh-CN';
    }
    rethrow;
  }
  if (key == 'permDiagnostics') syncCrashLocalLogConsent();
}

final FlutterLocalNotificationsPlugin notifications =
    FlutterLocalNotificationsPlugin();

/// 点系统通知跳批准页: 主壳监听这个通知器。
final ValueNotifier<int?> notificationNavTarget = ValueNotifier<int?>(null);

/// 首启登录 (docs/google-login.md): 全局一个, 用法同 embeddedHub。
/// Client ID / Secret 只从 assets/oauth_config.json 读, 代码里没有任何密钥。
final LoginController loginController = sharedLoginController;

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  // 本地崩溃诊断日志 (卡 B): 先装全局捕获 (链式调用原 handler,
  // 不吞错), 同意偏好读到前 enabled=false 零写入; 读到
  // permDiagnostics=true 才开启落盘, 默认关。
  CrashLocalLog.instance.appVersion = kAppVersion;
  // 卡 E 接线 (wuse B-WIRING): Sentry 端口先装配, 全局 handler
  // 同一异常异步上报; DSN 未配置 provider 返回 null 只有本地
  // 日志, 门控未激活端口内部恒零上报 (同意/主人/构建任一关)。
  final SentryCrashPort sentryCrash = SentryCrashPort.fromEnvironment();
  sentryCrash.setContext('appVersion', kAppVersion);
  sentryCrash.setContext('platform', currentPlatformName);
  installCrashLocalLogHandlers(
    CrashLocalLog.instance,
    crashPortProvider: () => sentryCrash.isConfigured ? sentryCrash : null,
  );
  await windowManager.ensureInitialized();
  // 关窗 (标题栏 ×、Alt+F4、安装器 / 系统要求关闭) 先停内置 Hub 再退出。
  await windowManager.setPreventClose(true);
  windowManager.addListener(_StopHubOnClose());
  appPrefs.value = await PrefsStore.read();
  // 同意关时顺带清掉可能残留的旧日志文件, 不留历史数据。
  syncCrashLocalLogConsent();
  appLanguage.value =
      appPrefs.value['language'] == 'en' ? 'en' : 'zh-CN';
  // 外围插件 (卡 A 门控 + 卡 E Sentry): best-effort 异步初始化,
  // 不阻塞启动。Sentry DSN 未配置 (默认) 不装配实现, 恒 noop
  // 零行为变化; 配置了也须三级门控全开才上报。
  sentryCrash.setContext(
      'locale', appLanguage.value == 'en' ? 'en' : 'zh-CN');
  // 主人门控 Hub 来源 (wuse B-PRIVACY-C2-OWNER): 启动时向 Hub
  // 查 crash_plugin_enabled, 查到前/查失败恒 false fail-closed,
  // 本地偏好同名键不是真值。查完按最新门控收敛端口状态。
  unawaited(() async {
    bool ownerEnabled = false;
    try {
      final Map<String, dynamic> status =
          await ApiClient(authStore: AuthStore(embeddedHub: embeddedHub))
              .get('/crash/status')
              .timeout(const Duration(seconds: 5));
      ownerEnabled = status['enabled'] == true;
    } catch (e, st) {
      logSwallowed('crash_owner_gate.fetch', e, st);
      ownerEnabled = false;
    }
    crashOwnerEnabledFromHub = ownerEnabled;
    final PluginGate gate = PluginGate.fromPrefs(
      PeripheralKind.crash,
      appPrefs.value,
      implementationPresent: sentryCrash.isConfigured,
      platformSupportedOverride:
          sentryPlatformSupported(currentPlatformName),
      ownerEnabledOverride: ownerEnabled,
    );
    if (gate.isActive) {
      sentryCrash.resume();
    } else {
      await sentryCrash.stop();
    }
    await initPeripheralPlugins(
      prefs: appPrefs.value,
      crashPortOverride: sentryCrash.isConfigured ? sentryCrash : null,
      crashPlatformSupportedOverride:
          sentryPlatformSupported(currentPlatformName),
      crashOwnerEnabledOverride: ownerEnabled,
    );
  }());
  // F5: 上次程序内升级安装失败的哨兵转存 last_update_error,
  // 主壳读到后显示一次再清 (takeLastUpdateError); 哨兵本身读完即删。
  final String? sentinelError = await takeUpdateErrorSentinel();
  if (sentinelError != null) {
    await PrefsStore.writeLastUpdateError(sentinelError);
  }
  // 自动更新: 上次已下载好的安装包, 本次启动时安装 (§4.12 "重启时安装")。
  final String? pending = await PrefsStore.readPendingInstaller();
  final String? pendingVersion =
      await PrefsStore.readPendingInstallerVersion();
  final String? pendingSha256 =
      await PrefsStore.readPendingInstallerSha256();
  if (pending != null && pending.isNotEmpty) {
    final bool newer = pendingVersion == null || pendingVersion.isEmpty
        ? true
        : UpdateService.compareVersions(pendingVersion, kAppVersion) > 0;
    if (!newer) {
      await PrefsStore.clearPendingInstaller();
    } else if (!File(pending).existsSync()) {
      await PrefsStore.clearPendingInstaller();
      await PrefsStore.writeLastUpdateError(
          tr('已下载的更新包不见了 (可能被清理软件删掉), 请在设置里重新检查更新'));
    } else if (await installerSha256Error(File(pending), pendingSha256) !=
        null) {
      // 下载后到重启前文件可能被替换: 启动复验哈希, 不一致/
      // 缺失/格式错一律删文件清 pending, 不 launch (fail-closed)。
      try {
        await File(pending).delete();
      } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);}
      await PrefsStore.clearPendingInstaller();
      await PrefsStore.writeLastUpdateError(
          tr('已下载的更新包哈希校验失败, 已删除, 请在设置里重新检查更新'));
    } else {
      try {
        if (pendingVersion != null && pendingVersion.isNotEmpty) {
          await PrefsStore.markUpdateLaunched(pendingVersion);
        }
        // 等本进程退出、AppMutex 释放后再起安装器 (#jfkinx 根因):
        // 旧逻辑先起安装器再 exit, 安装器查到互斥体还在就静默退出。
        await launchInstallerAfterExit(pending);
        await PrefsStore.clearPendingInstaller();
        exit(0);
      } catch (e) {
        // 不清 pending: 下次启动重试; 原因记下来由主壳提示, 不静默。
        await PrefsStore.writeLastUpdateError(trf('启动更新安装包失败: {0}, 下次启动会重试', <Object?>[e]));
      }
    }
  }
  try {
    await notifications.initialize(
      settings: const InitializationSettings(
        // 暂定: appUserModelId / guid 需与 MSIX/安装器身份一致, 待 xuse 核定。
        windows: WindowsInitializationSettings(
          appName: 'Hubay',
          appUserModelId: 'AgentFleet.Desktop',
          guid: '6f1c2a8e-3b4d-4e5f-9a7b-1c2d3e4f5a6b',
        ),
      ),
      onDidReceiveNotificationResponse: (NotificationResponse r) async {
        if (r.payload == 'approvals') notificationNavTarget.value = 2;
        await windowManager.show();
        await windowManager.focus();
      },
    );
  } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
    // 通知通道不可用不影响主流程。
  }
  // 默认 16:9 (1280x720); 有上次尺寸/位置就恢复, 最大化状态一并恢复。
  final WindowBounds? savedBounds = await readValidatedWindowBounds();
  windowManager.addListener(_RememberWindowBounds(savedBounds?.rect));
  final WindowOptions windowOptions = WindowOptions(
    // 窗口底色与深色界面底色一致, 消除边缘白线 (含 DPI 缩放 1px 缝)。
    backgroundColor: AppColors.darkBackground,
    size: savedBounds?.rect.size ?? kDefaultWindowSize,
    minimumSize: kMinimumWindowSize,
    title: 'Hubay',
    center: savedBounds == null,
    // 不用 TitleBarStyle.hidden: window_manager 插件在 hidden 模式下
    // 故意保留左右下各 8px 非客户区边框 (给缩放用), DWM 按 Windows
    // 系统主题涂色, 系统浅色时就是左右两条白边, 且插件的窗口过程
    // delegate 先于 runner 处理 WM_NCCALCSIZE, 原生侧改客户区根本
    // 轮不到执行 (前两轮修复无效的根因)。改走 setAsFrameless:
    // 插件让客户区等于整窗, 缩放靠 runner 的 WM_NCHITTEST 手动边缘,
    // 拖动靠顶栏 DragToMoveArea, 自绘标题栏 (§4.1 / §4.9) 不变。
  );
  await windowManager.waitUntilReadyToShow(windowOptions, () async {
    await windowManager.setAsFrameless();
    if (savedBounds != null) {
      await windowManager.setPosition(savedBounds.rect.topLeft);
      if (savedBounds.maximized) {
        await windowManager.maximize();
      }
    }
    await windowManager.show();
    await windowManager.focus();
  });
  // 读本地登录记录 (只读安全存储, 不连 Google): 已登录 / 已选本地使用则不弹登录页。
  await loginController.restore();
  runApp(const ProviderScope(child: AgentFleetApp()));
}

/// 窗口关闭时停掉内置 Hub 子进程, 再销毁窗口 (main.cpp: 关窗即退出)。
class _StopHubOnClose with WindowListener {
  bool _closing = false;

  @override
  void onWindowClose() async {
    if (_closing) return;
    _closing = true;
    try {
      await tunnel.stop();
      await embeddedHub.stop();
    } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
      // 停不掉也要退出: Hub 会因 stdin EOF / 父进程退出自行停止。
    }
    await windowManager.destroy();
  }
}

class AgentFleetApp extends StatelessWidget {
  const AgentFleetApp({super.key});

  @override
  Widget build(BuildContext context) {
    return ValueListenableBuilder<Map<String, dynamic>>(
      valueListenable: appPrefs,
      builder: (BuildContext context, Map<String, dynamic> prefs, _) {
        final String theme = prefs['theme'] as String? ?? 'dark';
        return MaterialApp(
          title: 'Hubay',
          debugShowCheckedModeBanner: false,
          // 仅适配简体中文与英文: 显式传 zh-Hans-CN 给 Skia/DirectWrite 排版器,
          // 防止 Windows 非中文区域下共享汉字落到日文或繁体字形。
          locale: prefs['language'] == 'en'
              ? const Locale('en', 'US')
              : const Locale.fromSubtags(
                  languageCode: 'zh',
                  scriptCode: 'Hans',
                  countryCode: 'CN',
                ),
          supportedLocales: const <Locale>[
            Locale.fromSubtags(
              languageCode: 'zh',
              scriptCode: 'Hans',
              countryCode: 'CN',
            ),
            Locale('en', 'US'),
          ],
          localizationsDelegates: const <LocalizationsDelegate<dynamic>>[
            _ZhHansMaterialLocalizationsDelegate(),
            _ZhHansCupertinoLocalizationsDelegate(),
            _ZhHansWidgetsLocalizationsDelegate(),
          ],
          scaffoldMessengerKey: rootScaffoldMessengerKey,
          theme: AppTheme.light,
          darkTheme: AppTheme.dark,
          themeMode: theme == 'system'
              ? ThemeMode.system
              : theme == 'light'
                  ? ThemeMode.light
                  : ThemeMode.dark,
          builder: (BuildContext context, Widget? child) {
            // 边框跟应用主题走: 深色界面配深色边框, 不管系统是浅是深。
            // 必须在 MaterialApp.builder 里同步: 这里的 context 已在
            // MediaQuery/Theme 之下, Theme.brightness 已按
            // light/dark/system 解析完 (含系统亮度实时翻转)。在
            // MaterialApp 之上取 MediaQuery.of 必抛 FlutterError,
            // theme=system 时首帧即崩且持久化后无法自救 (wuse 复核 B1)。
            syncWindowFrameTheme(
                Theme.of(context).brightness == Brightness.dark);
            return GlassScope(
              glass: prefs['glass'] != false,
              reduceMotion: prefs['reduceMotion'] == true,
              compact: prefs['compactList'] == true,
              // 无边框窗口: 最小化/最大化/关闭以覆盖层固定右上角,
              // 登录、启动、报错等无标题栏页面也有关窗按钮。
              // WindowControls 的 Tooltip 需要 Overlay 祖先; builder 层
              // 在 Navigator 之外, 须自带一个 Overlay, 否则首帧断言抛错。
              child: Stack(
                children: <Widget>[
                  // 统一背景只画这一处: 全窗底色渐变 + 光晕, 顶栏/
                  // 侧栏/内容区都透明叠在上面, 不再深浅两截硬切。
                  const Positioned.fill(child: _AuroraBackground()),
                  child ?? const SizedBox.shrink(),
                  Positioned(
                    top: 0,
                    right: 0,
                    width: WindowControls.totalWidth,
                    height: WindowControls.height,
                    child: Overlay(
                      initialEntries: <OverlayEntry>[
                        OverlayEntry(
                          builder: (BuildContext context) =>
                              const WindowControls(),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            );
          },
          home: const RootGate(),
        );
      },
    );
  }
}

/// 启动门: 默认 (内嵌) 先拉起本机内置 Hub, 就绪后直接进主壳, 用户不填任何
/// 连接信息; 远程模式 (高级设置) 沿用原来的"有凭据进主壳, 否则进连接表单"。
class RootGate extends ConsumerStatefulWidget {
  const RootGate({super.key});

  @override
  ConsumerState<RootGate> createState() => _RootGateState();
}

class _RootGateState extends ConsumerState<RootGate> {
  bool _loading = true;
  bool _hasCredentials = false;
  HubMode _mode = HubMode.embedded;

  /// Remote config lost/unreadable after update: show recovery,
  /// never silently start the empty embedded Hub.
  HubModeResolution? _configLost;

  /// 本次运行已同步过绑定的身份 (account_ref_hash), 避免每次重建都请求 Hub。
  String? _identitySyncedFor;

  /// 上次见到的活跃档案; 档案一变就重置绑定同步标记 (F1),
  /// 新账号必须在自己的 Hub 上重新绑定, 不能被旧标记抑制。
  AccountProfileId? _lastSeenProfile;

  /// 旧数据认领被推迟 (搬移失败/链接/标记损坏): Hub 保持
  /// 停机, 界面给重试入口, 不在旧目录以新身份重启 (F1)。
  bool _hubProfileDeferred = false;

  @override
  void initState() {
    super.initState();
    embeddedHub.addListener(_onEmbeddedHubChanged);
    loginController.addListener(_onLoginChanged);
    loginController.onIdentityReady = _bindIdentity;
    _bootstrap();
  }

  @override
  void dispose() {
    embeddedHub.removeListener(_onEmbeddedHubChanged);
    loginController.removeListener(_onLoginChanged);
    loginController.onIdentityReady = null;
    super.dispose();
  }

  void _onEmbeddedHubChanged() {
    // 远程连接开关开着时, Hub 一就绪 (含自动重启后) 就对账拉起隧道。
    // 旧逻辑只在启动 then 里拉一次, Hub 当时没就绪/后来重启就再没人拉,
    // 开关开着状态却"已关闭" (真机 0.1.15)。
    // F1: 档案不一致/切换中不拉隧道, 隧道不能指向旧账号 Hub。
    if (embeddedHub.isUsableFor(loginController.activeProfile) &&
        appPrefs.value['remoteTunnel'] == true &&
        (tunnel.phase == TunnelPhase.off ||
            tunnel.phase == TunnelPhase.failed)) {
      unawaited(tunnel.ensureStarted());
    }
    if (mounted) setState(() {});
  }

  void _onLoginChanged() {
    final AccountProfileId active = loginController.activeProfile;
    if (_lastSeenProfile != active) {
      _lastSeenProfile = active;
      _identitySyncedFor = null; // 档案变了: 必须在新 Hub 重绑。
    }
    if (!loginController.isSignedIn) _identitySyncedFor = null;
    // F1: 先同步期望档案, 旧 Hub 凭据立即失效, 并发触发的
    // syncIdentity / API / SSE 流量落不到上一个账号的 Hub。
    embeddedHub.expectProfile(active);
    // 多账号隔离: 登录 / 退出 / 切账号后, 内嵌 Hub 换到该账号
    // 自己的数据目录, 上一个账号的单聊与数据不串台。
    unawaited(_applyAccountProfile());
    if (mounted) setState(() {});
  }

  bool _applyingProfile = false;
  bool _profileApplyPending = false;

  /// 把内嵌 Hub 切到当前活跃账号档案的数据目录。切换前停 Hub
  /// 并认领旧版单账号数据 (首次启用时整目录搬进属主账号目录,
  /// 归属首次记录后不可重归属)。认领被推迟 (搬移失败 / 路径
  /// 含链接 / 归属标记损坏) 时 Hub 保持停机并给重试入口,
  /// 绝不在旧目录以新账号身份重启写数据 (F1); 旧数据属于
  /// 别的账号时原样保留, 本账号在自己目录启动。
  Future<void> _applyAccountProfile() async {
    if (_applyingProfile) {
      _profileApplyPending = true;
      return;
    }
    _applyingProfile = true;
    try {
      do {
        _profileApplyPending = false;
        final AccountProfileId target = loginController.activeProfile;
        embeddedHub.expectProfile(target);
        if (target == embeddedHub.profile && !_hubProfileDeferred) {
          if (_profileApplyPending) continue;
          break;
        }
        // failed 也要在新账号目录重试启动 (minor), 不能切完
        // 账号停在无限启动页。
        final bool wasRunning =
            embeddedHub.phase == EmbeddedHubPhase.ready ||
                embeddedHub.phase == EmbeddedHubPhase.starting ||
                embeddedHub.phase == EmbeddedHubPhase.restarting ||
                embeddedHub.phase == EmbeddedHubPhase.failed;
        final bool shouldStart = embeddedHub.mode == HubMode.embedded &&
            (wasRunning || _hubProfileDeferred);
        await embeddedHub.stop();
        final String? appData = Platform.environment['APPDATA']?.trim();
        // APPDATA 未设置时 Hub 路径解析本身会失败拒启, 没有
        // 数据会写错地方; 按 ready 走到启动失败提示即可。
        LegacyAdoption adoption = LegacyAdoption.ready;
        if (appData != null && appData.isNotEmpty) {
          adoption = await adoptLegacyHubDataDir(
            appDataDir: appData,
            profile: target,
            legacyOwner: loginController.legacyHubOwner,
            legacyOwnerUnknown: loginController.legacyHubOwner == null,
          );
          if (adoption == LegacyAdoption.ready) {
            try {
              // 建齐该账号目录 (含 webview2/session/cache/logs,
              // M2); 含链接时抛错, 按推迟处理拒启 (F2)。
              await AccountDataLayout(appDataDir: appData, profile: target)
                  .ensureDirectories();
            } catch (e) {
              debugPrint('account directories refused for $target: $e');
              adoption = LegacyAdoption.deferred;
            }
          }
        }
        if (adoption == LegacyAdoption.deferred) {
          debugPrint('account profile switch deferred for $target: '
              'hub stays stopped');
          _hubProfileDeferred = true;
          if (mounted) setState(() {});
          if (_profileApplyPending) continue;
          break;
        }
        _hubProfileDeferred = false;
        await embeddedHub.switchProfile(target);
        if (shouldStart) {
          unawaited(embeddedHub.start());
        }
      } while (_profileApplyPending);
    } finally {
      _applyingProfile = false;
    }
  }

  bool get _hubUsable {
    if (_mode == HubMode.remote) return _hasCredentials;
    // F1: 档案匹配 + 不在切换 + 就绪, 缺一不可用。
    return embeddedHub.isUsableFor(loginController.activeProfile);
  }

  /// 登录身份 -> 成员订阅绑定 (尽力而为)。Hub 还没就绪时什么也不做,
  /// 等主壳出现时 build 里再触发一次。
  Future<void> _bindIdentity(LoginIdentity identity) async {
    // F1: 只绑当前活跃档案自己的身份, 且 Hub 档案必须匹配;
    // 切换期间并发触发的绑定直接跳过, 等新 Hub 就绪再绑。
    if (LoginController.profileOf(identity) !=
        loginController.activeProfile) {
      return;
    }
    if (!_hubUsable || _identitySyncedFor == identity.accountRefHash) return;
    _identitySyncedFor = identity.accountRefHash;
    final ApiClient api = ref.read(apiClientProvider);
    final IdentityBindingReport report = await bindIdentityToMembers(
      identity,
      listAgents: api.listAgents,
      bind: api.bindAgentIdentity,
      stillCurrent: () =>
          LoginController.profileOf(identity) ==
              loginController.activeProfile &&
          _hubUsable,
    );
    if (report.listFailed ||
        report.aborted ||
        LoginController.profileOf(identity) !=
            loginController.activeProfile ||
        !_hubUsable) {
      // 绑定途中切了账号: 清标记, 在正确的 Hub 上重新绑定。
      _identitySyncedFor = null;
      return;
    }
    if (report.conflicts > 0) {
      showGlobalError(trf('有 {0} 个成员的订阅已绑定到其他 Google 账号, 未作改动', <Object?>[report.conflicts]));
    }
  }

  void _maybeSyncIdentity() {
    final LoginIdentity? identity = loginController.identity;
    if (!loginController.isSignedIn ||
        identity == null ||
        _identitySyncedFor == identity.accountRefHash) {
      return;
    }
    WidgetsBinding.instance.addPostFrameCallback((_) {
      unawaited(loginController.syncIdentity());
    });
  }

  Future<void> _bootstrap() async {
    final AuthStore authStore = ref.read(authStoreProvider);
    // 默认云端: 解析前不预设内嵌, 失败也停恢复页不降本地。
    HubMode mode = HubMode.remote;
    _configLost = null;
    try {
      final HubModeResolution resolution = await authStore.resolveHubMode();
      mode = resolution.mode;
      embeddedHub.mode = mode;
      if (resolution.configLost) {
        // 配置丢失/读不到: 停在恢复页, 不启动本地空 Hub,
        // 也不把猜测的模式持久化覆盖掉远程证据。
        if (mounted) {
          setState(() {
            _mode = mode;
            _configLost = resolution;
            _hasCredentials = false;
            _loading = false;
          });
        }
        return;
      }
      if (resolution.confident) {
        // 持久化首次判定 + 快照镜像, 更新后仍可证明远程。
        await authStore.setHubMode(mode);
      }
    } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
      // 安全存储不可用且无镜像证据: 恢复页重试/明确选本地,
      // 绝不静默回落本地空 Hub。
      if (mounted) {
        setState(() {
          _mode = HubMode.remote;
          _configLost = const HubModeResolution(
              mode: HubMode.remote, configLost: true,
              confident: false, storageError: true);
          _hasCredentials = false;
          _loading = false;
        });
      }
      return;
    }
    bool hasCredentials = false;
    embeddedHub.expectProfile(loginController.activeProfile);
    _lastSeenProfile = loginController.activeProfile;
    if (mode == HubMode.remote) {
      hasCredentials = await authStore.hasCredentials();
    }
    // thin-client destination 门: 只有 local 才启内置 Hub;
    // cloud/unset/configLost 一律 stop, 云端失败不自动降本地。
    // 启动时尚未 probe 云端, 用 success 只作本地门判定输入,
    // 远程分支本身不依赖它决定去向。
    final HubDestination destination = decideHubDestination(
      hubModeStateForResolution(
        isEmbedded: mode == HubMode.embedded,
        configLost: false,
        hasCredentials: hasCredentials,
      ),
      ProbeResult.success,
    );
    if (!shouldStartEmbeddedHub(destination)) {
      unawaited(embeddedHub.stop());
      // 远程首启也先记录旧数据归属 (不搬移), 免得之后第一个
      // 登录的账号把旧数据认领走 (F1 remote 首 apply)。
      final String? appData = Platform.environment['APPDATA']?.trim();
      if (appData != null && appData.isNotEmpty) {
        await recordLegacyHubOwner(
          appDataDir: appData,
          owner: loginController.legacyHubOwner,
        );
      }
    } else {
      // 先按活跃账号档案定数据目录再拉 Hub, 免得先在旧目录
      // 启动又切换。loginController.restore() 已在 main() 完成。
      await _applyAccountProfile();
      if (_hubProfileDeferred) {
        // 认领推迟: Hub 保持停机, 界面给重试, 不在旧目录启动。
        if (mounted) {
          setState(() {
            _mode = mode;
            _hasCredentials = hasCredentials;
            _loading = false;
          });
        }
        return;
      }
      unawaited(embeddedHub.start().then((_) {
        if (appPrefs.value['remoteTunnel'] == true &&
            embeddedHub.phase == EmbeddedHubPhase.ready) {
          unawaited(tunnel.ensureStarted());
        }
      }));
    }
    if (!mounted) {
      return;
    }
    setState(() {
      _mode = mode;
      _hasCredentials = hasCredentials;
      _loading = false;
    });
  }

  void _onCredentialsChanged() {
    setState(() {
      _loading = true;
    });
    _bootstrap();
  }

  Future<void> _useEmbedded() async {
    // 公开版无此入口; 本地自托管切内嵌须二次确认。
    if (kEmbeddedHubDisabled) return;
    if (!await confirmUseEmbeddedHub(context)) return;
    await ref.read(authStoreProvider).setHubMode(HubMode.embedded);
    _onCredentialsChanged();
  }

  Future<void> _openRemoteForm() async {
    await Navigator.of(context).push(MaterialPageRoute<void>(
      builder: (BuildContext ctx) => SettingsPage(
        onCredentialsSaved: () {
          Navigator.of(ctx).pop();
          _onCredentialsChanged();
        },
      ),
    ));
  }

  @override
  Widget build(BuildContext context) {
    if (_loading || loginController.phase == LoginPhase.restoring) {
      return const Scaffold(
        body: Center(child: CircularProgressIndicator()),
      );
    }
    // 首启 / 退出登录后: 先选登录方式。内置 Hub 已在后台启动, 选完通常已就绪。
    if (loginController.showsLoginPage) {
      return LoginPage(controller: loginController);
    }
    if (_configLost != null) {
      return _HubConfigRecoveryPage(
        snapshot: _configLost!.snapshot,
        onRestore: () async {
          final bool restored =
              await ref.read(authStoreProvider).restoreFromSnapshot();
          if (restored) {
            _onCredentialsChanged();
          } else {
            await _openRemoteForm();
          }
        },
        onRetry: _onCredentialsChanged,
        onUseEmbedded: _useEmbedded,
      );
    }
    if (_mode == HubMode.remote) {
      if (!_hasCredentials) {
        return SettingsPage(
          onCredentialsSaved: _onCredentialsChanged,
          onUseEmbedded: _useEmbedded,
        );
      }
      _maybeSyncIdentity();
      return MainShell(onCredentialsCleared: _onCredentialsChanged);
    }
    final EmbeddedHubPhase phase = embeddedHub.phase;
    if (_hubProfileDeferred) {
      return _EmbeddedHubErrorPage(
        message: tr('旧版数据认领未完成或账号目录包含链接, 本机服务已保持停止, '
            '避免数据串到其他账号。请关闭占用旧目录的程序或移除链接后重试。'),
        onRetry: () => unawaited(_applyAccountProfile()),
        onUseRemote: _openRemoteForm,
      );
    }
    if (phase == EmbeddedHubPhase.failed) {
      return _EmbeddedHubErrorPage(
        message: embeddedHub.error ?? tr('本机服务启动失败'),
        onRetry: () => unawaited(embeddedHub.restart()),
        onUseRemote: _openRemoteForm,
      );
    }
    // 崩溃后自动重启期间 (restarting) 保留主壳, 只在标题栏显示重连。
    // F1: 档案不一致或切换中不进主壳, 流量不能落到旧账号 Hub。
    final bool usable = embeddedHub.credentials != null &&
        embeddedHub.profile == loginController.activeProfile &&
        !embeddedHub.isSwitchingProfile &&
        (phase == EmbeddedHubPhase.ready || phase == EmbeddedHubPhase.restarting);
    if (usable) {
      _maybeSyncIdentity();
      return MainShell(onCredentialsCleared: _onCredentialsChanged);
    }
    return const _EmbeddedHubStartingPage();
  }
}

class _EmbeddedHubStartingPage extends StatelessWidget {
  const _EmbeddedHubStartingPage();

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Column(
        children: <Widget>[
          AppTopBar(pageTitle: tr('启动')),
          Expanded(
            child: Center(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: <Widget>[
                  ClipRRect(
                    borderRadius: BorderRadius.circular(24),
                    child: Image.asset(AppColors.logoAsset(context),
                        width: 96, height: 96),
                  ),
                  const SizedBox(height: 20),
                  const CircularProgressIndicator(),
                  const SizedBox(height: 16),
                  Text(tr('正在启动 Hubay…'), style: Theme.of(context).textTheme.titleMedium),
                  const SizedBox(height: 4),
                  Text(tr('首次启动需要多等几秒')),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _EmbeddedHubErrorPage extends StatelessWidget {
  const _EmbeddedHubErrorPage({
    required this.message,
    required this.onRetry,
    required this.onUseRemote,
  });

  final String message;
  final VoidCallback onRetry;
  final VoidCallback onUseRemote;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Column(
        children: <Widget>[
          AppTopBar(pageTitle: tr('本机服务')),
          Expanded(
            child: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 480),
                child: Padding(
                  padding: const EdgeInsets.all(24),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: <Widget>[
                      Text(tr('本机服务未能启动'), style: Theme.of(context).textTheme.titleLarge),
                      const SizedBox(height: 12),
                      SelectableText(message),
                      const SizedBox(height: 20),
                      FilledButton(onPressed: onRetry, child: Text(tr('重试'))),
                      const SizedBox(height: 8),
                      TextButton(
                        onPressed: onUseRemote,
                        child: Text(tr('改为连接远程服务器 (高级)')),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/// 切到本地内置 Hub 的二次确认 (高级自托管): 本地数据与云端
/// 不互通, 确认后才切换。公开版入口隐藏, 不会走到这里。
Future<bool> confirmUseEmbeddedHub(BuildContext context) async {
  final bool? ok = await showDialog<bool>(
    context: context,
    builder: (BuildContext ctx) => AlertDialog(
      title: Text(tr('改用本机服务?')),
      content: Text(tr(
          '本地 Hub 是高级自托管方式: 数据只存在这台电脑上, 与云端不互通, 云上的成员和任务不会出现在这里。确定要切换吗?')),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(ctx).pop(false),
          child: Text(tr('取消')),
        ),
        FilledButton(
          onPressed: () => Navigator.of(ctx).pop(true),
          child: Text(tr('确定改用本机服务')),
        ),
      ],
    ),
  );
  return ok ?? false;
}
