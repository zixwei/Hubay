part of 'main.dart';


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

