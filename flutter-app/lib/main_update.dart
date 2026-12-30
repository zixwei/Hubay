part of 'main.dart';

/// 版本清单 (§4.12)。清单格式由 xuse 建立; 本端只读这几个键,
/// 键名为暂定, 须与实际清单对齐: version / notes / windows_url / windows_size_mb。
class UpdateInfo {
  const UpdateInfo({required this.version, required this.notes, required this.url, this.sizeMb, this.sha256, this.mirrors = const <String>[]});

  final String version;
  final String notes;
  final String url;
  final String? sizeMb;
  final String? sha256;

  /// 清单可选的安装包镜像地址 (windows_mirrors): 主源连续失败后
  /// 依次试; 无论哪路下的包都必须过同一 sha256 校验才安装。
  final List<String> mirrors;
}

enum UpdateState { idle, checking, upToDate, available, notFound, downloading, ready, failed }

/// 长开不重启时的复查间隔 (#jfkinx): manifest 发布后至多一个间隔
/// 内自动发现; 自动下载/横条随之触发。
const Duration kUpdateCheckInterval = Duration(minutes: 30);

/// 同版本安装器拉起后多久内不自动重下 (防安装失败时每次启动循环
/// 下载); 横条与手动"立即更新"不受此限, 过了这个时间自动重试。
const Duration kUpdateAutoRetryAfter = Duration(hours: 24);

/// manifest 地址带时间戳防 CDN/代理缓存旧清单 (#jfkinx)。
String updateManifestUrlAt(DateTime now) {
  final String sep = kUpdateManifestUrl.contains('?') ? '&' : '?';
  return '$kUpdateManifestUrl${sep}t=${now.millisecondsSinceEpoch}';
}

/// 检查更新的清单地址链: 带 cache-bust 的 raw -> 不带参数的 raw
/// (cache-bust 被代理拒/503 时走 CDN 缓存) -> jsDelivr 镜像。
/// 任一路拿到可解析且字段齐的清单即停; 全失败才报最后一路的错。
List<String> updateManifestUrlsAt(DateTime now) => <String>[
      updateManifestUrlAt(now),
      kUpdateManifestUrl,
      kUpdateManifestFallbackUrl,
    ];

/// 安装包下载最多自动尝试几次 (含断点续传与镜像切换)。
/// 根因 (2026-12-27 用户截图): GitHub Release 重定向到
/// release-assets 后连接在响应头前被关 (Connection closed before
/// full header), 旧逻辑单次下载、失败删文件, 一次抖动整包重来。
const int kUpdateDownloadMaxAttempts = 5;

/// 第 attempt 次 (1 起) 下载用哪个地址: 前两次主源, 之后依次
/// 试镜像, 镜像用完停在最后一个; 无镜像始终主源。
String updateDownloadUrlForAttempt(List<String> urls, int attempt) {
  if (urls.length <= 1 || attempt <= 2) return urls.first;
  final int idx = attempt - 2;
  return urls[idx < urls.length ? idx : urls.length - 1];
}

/// 清单 windows_mirrors 解析: 只收 https 字符串, 去重保序;
/// 格式不对的条目丢弃, 不让坏清单挡住主源下载。
List<String> parseUpdateMirrors(dynamic raw) {
  if (raw is! List) return const <String>[];
  final List<String> out = <String>[];
  for (final dynamic item in raw) {
    if (item is String &&
        item.startsWith('https://') &&
        !out.contains(item)) {
      out.add(item);
    }
  }
  return out;
}

/// 下载失败后等多久再试: 服务器给了 Retry-After (秒) 就按它
/// (封顶 30 秒), 否则 1/2/4/8 秒指数退避。
Duration updateDownloadRetryDelay(int failedAttempt, {String? retryAfter}) {
  final int? ra = int.tryParse((retryAfter ?? '').trim());
  if (ra != null && ra > 0) {
    return Duration(seconds: ra > 30 ? 30 : ra);
  }
  final int shift = failedAttempt - 1;
  return Duration(seconds: shift >= 3 ? 8 : 1 << shift);
}

/// 哪些下载错误值得自动重试: 连接层抖动 (含响应头前断开)、
/// 超时、限流与服务器 5xx、416 (本地 .part 与服务器总长对不上,
/// 删掉重下); 证书错、取消、其他 4xx 不重试。
bool isRetryableUpdateDownloadError(DioExceptionType type, int? statusCode) {
  switch (type) {
    case DioExceptionType.connectionTimeout:
    case DioExceptionType.sendTimeout:
    case DioExceptionType.receiveTimeout:
    case DioExceptionType.transformTimeout:
    case DioExceptionType.connectionError:
    case DioExceptionType.unknown:
      return true;
    case DioExceptionType.badResponse:
      return statusCode == 408 ||
          statusCode == 416 ||
          statusCode == 425 ||
          statusCode == 429 ||
          (statusCode != null && statusCode >= 500);
    case DioExceptionType.badCertificate:
    case DioExceptionType.cancel:
      return false;
  }
}

/// 解析 Content-Range: `bytes start-end/total` 或 416 的
/// `bytes */total`; total 为 * 时为 null; 格式不对返回 null。
({int? start, int? end, int? total})? parseContentRange(String? value) {
  if (value == null) return null;
  // 206 是 bytes start-end/total, 416 是 bytes */total (无横杠)。
  final RegExpMatch? m =
      RegExp(r'^bytes (?:(\d+)-(\d+)|\*)/(\d+|\*)$')
          .firstMatch(value.trim());
  if (m == null) return null;
  int? num(String? v) => v == null || v == '*' ? null : int.tryParse(v);
  final int? start = num(m.group(1));
  final int? end = num(m.group(2));
  final int? total = num(m.group(3));
  if (start != null && end != null && end < start) return null;
  if (total != null && end != null && end >= total) return null;
  return (start: start, end: end, total: total);
}

bool shouldAutoDownloadUpdate({
  required String version,
  required String? launchedVersion,
  required DateTime? launchedAt,
  required DateTime now,
}) {
  if (launchedVersion != version) return true;
  if (launchedAt == null) return true;
  return now.difference(launchedAt) >= kUpdateAutoRetryAfter;
}

/// 安装失败哨兵文件 (F5): 批处理查到安装器非零退出时写它,
/// 下次启动读到就转存 last_update_error 显示给用户再清除。
/// 放系统临时目录 (与安装器/bat 同处, 必可写; 安装目录可能在
/// Program Files 不可写)。固定文件名, 启动侧才找得到。
String updateErrorSentinelPath() =>
    '${Directory.systemTemp.path}${Platform.pathSeparator}'
    'octopus-update-failed.txt';

/// 读并清除安装失败哨兵, 返回给用户看的原因; 没有哨兵返回 null。
/// 哨兵内容是批处理写的 `exit_code=<n>` 一行; 内容坏了也清除并
/// 给通用原因, 不让坏哨兵每次启动重复弹。
Future<String?> takeUpdateErrorSentinel({String? path}) async {
  final File file = File(path ?? updateErrorSentinelPath());
  try {
    if (!await file.exists()) return null;
    final String raw = await file.readAsString();
    await file.delete();
    final RegExpMatch? match =
        RegExp(r'exit_code=(-?\d+)').firstMatch(raw);
    final String code = match?.group(1) ?? tr('未知');
    return trf('上次自动安装失败 (安装器退出码 {0}), 已保留当前版本, 请在设置里重新检查更新',
        <Object?>[code]);
  } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
    try {
      await file.delete();
    } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);}
    return tr('上次自动安装失败, 已保留当前版本, 请在设置里重新检查更新');
  }
}

/// 等应用退出后再跑安装器的批处理 (#jfkinx 根因): 安装器带
/// AppMutex 检查, 应用还活着时它查到互斥体就静默退出, 旧逻辑
/// "先起安装器再 exit(0)" 是竞态且经常输。延时 2 秒让进程与
/// 内置 Hub 子进程都退干净、文件锁释放, 再静默安装。
///
/// F5: 安装器跑完立即查 errorlevel。旧逻辑不查, 安装失败时应用
/// 已退出、没人重开、也没人告诉用户, 看起来像应用凭空消失。
/// 现在失败就写哨兵文件并重开旧版 exe; 重开的旧版启动时读哨兵
/// 转存 last_update_error 显示原因。成功路径不变 (安装器自带
/// 拉起新版)。路径一律带引号 (空格/& 安全) 且 % 转义为 %%。
String updateInstallerBatch(
  String installerPath, {
  String? appExePath,
  String? sentinelPath,
}) {
  String esc(String p) => p.replaceAll('%', '%%');
  final StringBuffer bat = StringBuffer()
    ..write('@echo off\r\n')
    ..write('ping -n 3 127.0.0.1 >nul\r\n')
    ..write('"${esc(installerPath)}" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART\r\n')
    // 立即存 errorlevel: 后面任何命令都会改写它; 用 goto 分支避开
    // 括号块内 %VAR% 解析时机问题。
    ..write('set OCTO_ERR=%ERRORLEVEL%\r\n')
    ..write('if "%OCTO_ERR%"=="0" goto done\r\n');
  if (sentinelPath != null && sentinelPath.isNotEmpty) {
    bat.write('> "${esc(sentinelPath)}" echo exit_code=%OCTO_ERR%\r\n');
  }
  if (appExePath != null && appExePath.isNotEmpty) {
    // start 第一对引号是窗口标题占位, 不写会被当成标题吞掉 exe 路径。
    bat.write('start "" "${esc(appExePath)}"\r\n');
  }
  bat
    ..write(':done\r\n')
    ..write('del "%~f0"\r\n');
  return bat.toString();
}

Future<void> launchInstallerAfterExit(String installerPath) async {
  if (!Platform.isWindows) {
    await Process.start(installerPath, <String>['/VERYSILENT'],
        mode: ProcessStartMode.detached);
    return;
  }
  // 先清旧哨兵: 本次安装的结果只由本次批处理写, 不拿上次的
  // 失败冒充这次的 (启动侧本应已消费, 这里再兜一层)。
  try {
    final File stale = File(updateErrorSentinelPath());
    if (await stale.exists()) await stale.delete();
  } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);}
  final String bat =
      '${Directory.systemTemp.path}${Platform.pathSeparator}' +
      'octopus-update-${DateTime.now().millisecondsSinceEpoch}.bat';
  await File(bat).writeAsString(updateInstallerBatch(
    installerPath,
    appExePath: Platform.resolvedExecutable,
    sentinelPath: updateErrorSentinelPath(),
  ));
  await Process.start('cmd.exe', <String>['/c', bat],
      mode: ProcessStartMode.detached);
}

/// manifest sha256 必须是 64 位 hex; 缺失/格式错一律拒绝安装,
/// 不再用大小兜底放行。
bool isValidSha256(String? value) =>
    value != null &&
    RegExp(r'^[0-9a-fA-F]{64}$').hasMatch(value.trim());

/// 校验安装器文件与期望 sha256: 通过返回 null, 否则返回原因。
/// 下载后与 pending 启动复验共用同一判定。
Future<String?> installerSha256Error(File file, String? expected) async {
  if (!isValidSha256(expected)) {
    return tr('更新清单缺少有效的 sha256 校验信息, 拒绝安装');
  }
  if (!await file.exists()) return tr('下载的文件不存在');
  final String actual = sha256.convert(await file.readAsBytes()).toString();
  if (actual.toLowerCase() != expected!.trim().toLowerCase()) {
    return tr('安装器哈希校验失败, 文件可能被篡改或下载不完整');
  }
  return null;
}

class UpdateService extends ChangeNotifier {
  UpdateState state = UpdateState.idle;
  UpdateInfo? available;
  String? error;
  double? progress;

  static int _cmp(String a, String b) {
    final List<String> sa = a.trim().split('+').first.split('-');
    final List<String> sb = b.trim().split('+').first.split('-');
    final List<int> pa = sa.first.split('.').map((String s) => int.tryParse(s) ?? 0).toList();
    final List<int> pb = sb.first.split('.').map((String s) => int.tryParse(s) ?? 0).toList();
    for (int i = 0; i < max(pa.length, pb.length); i++) {
      final int x = i < pa.length ? pa[i] : 0;
      final int y = i < pb.length ? pb[i] : 0;
      if (x != y) return x.compareTo(y);
    }
    final bool preA = sa.length > 1;
    final bool preB = sb.length > 1;
    if (preA == preB) return 0;
    return preA ? -1 : 1;
  }

  static int compareVersions(String a, String b) => _cmp(a, b);

  final Dio _dio = Dio(
    BaseOptions(
      connectTimeout: const Duration(seconds: 15),
      sendTimeout: const Duration(seconds: 15),
      receiveTimeout: const Duration(seconds: 120),
    ),
  );

  void _set(UpdateState s) {
    state = s;
    notifyListeners();
  }

  Future<void> check({bool autoDownload = false}) async {
    // 定时复查与手动检查撞上时不并发跑两遍, 也不打断下载中。
    if (state == UpdateState.checking || state == UpdateState.downloading) {
      return;
    }
    error = null;
    if (kUpdateManifestUrl.isEmpty) {
      available = null;
      _set(UpdateState.notFound);
      return;
    }
    _set(UpdateState.checking);
    try {
      // 逐路试清单地址: 网络错 (含 503) 与 200 但内容不可解析/
      // 字段缺失都走下一路, 不让单点失败卡死更新。
      Map<String, dynamic>? manifest;
      Object? lastError;
      for (final String manifestUrl in updateManifestUrlsAt(DateTime.now())) {
        try {
          final Response<dynamic> res = await _dio.get<dynamic>(
            manifestUrl,
            options: Options(
              connectTimeout: const Duration(seconds: 10),
              receiveTimeout: const Duration(seconds: 15),
              headers: <String, String>{
                'Cache-Control': 'no-cache',
                'Pragma': 'no-cache',
              },
            ),
          );
          final Map<String, dynamic> parsed = asJsonMap(
              res.data is String ? jsonDecode(res.data as String) : res.data);
          final String? v = readString(parsed, 'version');
          final String? u = readString(parsed, 'windows_url');
          if (v == null || v.isEmpty || u == null || u.isEmpty) {
            throw const FormatException('manifest missing version/windows_url');
          }
          manifest = parsed;
          break;
        } on DioException catch (e) {
          lastError = e;
        } on FormatException catch (e) {
          lastError = e;
        }
      }
      if (manifest == null) {
        throw lastError ?? const FormatException('manifest unavailable');
      }
      final Map<String, dynamic> m = manifest;
      final String version = readString(m, 'version')!;
      final String url = readString(m, 'windows_url')!;
      if (_cmp(version, kAppVersion) <= 0) {
        available = null;
        _set(UpdateState.upToDate);
        return;
      }
      final dynamic size = m['windows_size_mb'];
      available = UpdateInfo(
        version: version,
        notes: readString(m, 'notes') ?? '',
        url: url,
        sizeMb: size?.toString(),
        sha256: readString(m, 'windows_sha256'),
        mirrors: parseUpdateMirrors(m['windows_mirrors'])
            .where((String u) => u != url)
            .toList(),
      );
      _set(UpdateState.available);
      if (autoDownload) {
        final ({String? version, DateTime? at}) launched =
            await PrefsStore.readLastUpdateLaunch();
        if (!shouldAutoDownloadUpdate(
          version: version,
          launchedVersion: launched.version,
          launchedAt: launched.at,
          now: DateTime.now().toUtc(),
        )) {
          // 上次拉起过安装器但还停在旧版 = 安装没成。旧逻辑在这里
          // 静默 return 且同版本永久不再自动下; 现在横条明说并给
          // 一键重试, 24 小时后自动重试。
          error = tr('上次自动安装未完成, 点"立即更新"重试');
          notifyListeners();
          return;
        }
        await download(installNow: false);
      }
    } on DioException catch (e) {
      // 检查失败保留已知的 available, 横条/手动重试不被一次网络
      // 抖动抹掉 (#jfkinx 失败可见可重试)。
      error = e.type == DioExceptionType.connectionTimeout ||
              e.type == DioExceptionType.receiveTimeout ||
              e.type == DioExceptionType.sendTimeout
          ? tr('检查更新超时, 请检查网络后重试')
          : trf('网络错误: {0}', <Object?>[e.message ?? e.type.name]);
      _set(UpdateState.failed);
    } on FormatException catch (e) {
      error = trf('更新清单格式错误: {0}', <Object?>[e.message]);
      _set(UpdateState.failed);
    } catch (e) {
      error = e.toString();
      _set(UpdateState.failed);
    }
  }

  /// 下载安装包; installNow = 下载完立即运行安装器并退出 (重启生效),
  /// 否则记下路径, 下次启动时安装。
  ///
  /// 断点续传 + 自动重试 (2026-12-27 用户截图根因): 下载写
  /// `<name>.part`, 连接在响应头前被关/中途断开时保留已下部分,
  /// 退避后带 Range 续传 (服务器回 200 不认 Range 就截断重下,
  /// 206 起点对不上删 .part 重下, 416 且总长相等视为已下完);
  /// 主源连续失败后试清单镜像。全部尝试失败也保留 .part, 用户
  /// 点"立即更新"从断点继续, 不整包重来。sha256 校验不过删
  /// .part; 若这次是续传拼的包, 再整包重下一次防拼错。
  Future<void> download({required bool installNow, VoidCallback? beforeInstall}) async {
    final UpdateInfo? info = available;
    if (info == null) return;
    error = null;
    _set(UpdateState.downloading);
    progress = null;
    String? path;
    String? partPath;
    try {
      final String name = Uri.parse(info.url).pathSegments.isEmpty
          ? 'agent_fleet_setup.exe'
          : Uri.parse(info.url).pathSegments.last;
      path = '${Directory.systemTemp.path}${Platform.pathSeparator}$name';
      partPath = '$path.part';
      final List<String> urls = <String>[info.url, ...info.mirrors];
      bool resumed = false;
      bool restartedAfterSha = false;
      bool complete = false;
      for (int attempt = 1;
          attempt <= kUpdateDownloadMaxAttempts && !complete;
          attempt++) {
        final String url = updateDownloadUrlForAttempt(urls, attempt);
        try {
          final ({String? contentType, bool resumed}) got =
              await _downloadOnce(url, partPath);
          resumed = resumed || got.resumed;
          final String? bad =
              await _verifyInstaller(File(partPath), info, got.contentType);
          if (bad != null) {
            await _deleteQuietly(partPath);
            if (resumed && !restartedAfterSha &&
                attempt < kUpdateDownloadMaxAttempts) {
              // 续传拼出的包校验不过: 可能是断点处拼错, 整包重下一次。
              restartedAfterSha = true;
              resumed = false;
              continue;
            }
            error = bad;
            _set(UpdateState.failed);
            return;
          }
          complete = true;
        } on DioException catch (e) {
          if (!isRetryableUpdateDownloadError(e.type, e.response?.statusCode) ||
              attempt >= kUpdateDownloadMaxAttempts) {
            rethrow;
          }
          await Future<void>.delayed(updateDownloadRetryDelay(
            attempt,
            retryAfter: e.response?.headers.value('retry-after'),
          ));
        }
      }
      // 校验通过才把 .part 转正; 转正前旧安装包不算数。
      await _deleteQuietly(path);
      await File(partPath).rename(path);
      if (installNow) {
        await PrefsStore.markUpdateLaunched(info.version);
        beforeInstall?.call();
        // 让安装提示先画出一帧, 再起安装器退出; 否则提示根本来不及显示。
        await Future<void>.delayed(const Duration(milliseconds: 1200));
        // 内置 Hub 的文件在安装目录里: 先停掉它, 安装器才能覆盖, 不靠
        // Restart Manager 去关一个没有窗口的进程。
        await tunnel.stop();
        await embeddedHub.stop();
        try {
          // 等本进程退出、AppMutex 释放后再起安装器 (#jfkinx)。
          await launchInstallerAfterExit(path);
        } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
          if (embeddedHub.mode == HubMode.embedded) {
            unawaited(embeddedHub.start());
          }
          rethrow;
        }
        exit(0);
      }
      await PrefsStore.writePendingInstaller(path, info.version, info.sha256);
      _set(UpdateState.ready);
    } on DioException catch (_) {
      // 保留 .part: 下次点"立即更新"带 Range 从断点继续。
      final bool hasPart = partPath != null &&
          await File(partPath).exists() &&
          await File(partPath).length() > 0;
      error = hasPart
          ? tr('下载中断, 已保留已下载部分, 点"立即更新"继续下载')
          : trf('下载失败 (已自动重试 {0} 次), 请检查网络后点"立即更新"重试',
              <Object?>[kUpdateDownloadMaxAttempts]);
      _set(UpdateState.failed);
    } on FileSystemException catch (_swE, _swSt) {
      logSwallowed('main.dart', _swE, _swSt);
      // 磁盘写失败重试没用; .part 保留, 腾出空间后可续传。
      error = tr('下载失败: 无法写入临时文件, 请检查磁盘空间后重试');
      _set(UpdateState.failed);
    } catch (e) {
      error = e.toString();
      _set(UpdateState.failed);
    }
  }

  /// 单次下载尝试: 有 .part 就带 Range 续传。返回内容类型与
  /// 本次是否续传。流中途断开抛 DioException (可重试), 已写
  /// 字节留在 .part 里, 下次以文件实际长度为续传起点。
  Future<({String? contentType, bool resumed})> _downloadOnce(
      String url, String partPath) async {
    final File part = File(partPath);
    final int offset = await part.exists() ? await part.length() : 0;
    final Response<ResponseBody> res = await _dio.get<ResponseBody>(
      url,
      options: Options(
        responseType: ResponseType.stream,
        headers: offset > 0
            ? <String, String>{'Range': 'bytes=$offset-'}
            : null,
        // 416 自己处理 (已下完/总长对不上), 其余非 2xx 照常抛。
        validateStatus: (int? s) =>
            s != null && ((s >= 200 && s < 300) || s == 416),
      ),
    );
    final String? contentType = res.headers.value(Headers.contentTypeHeader);
    if (res.statusCode == 416) {
      final ({int? start, int? end, int? total})? range =
          parseContentRange(res.headers.value('content-range'));
      if (offset > 0 && range?.total == offset) {
        return (contentType: contentType, resumed: true);
      }
      await _deleteQuietly(partPath);
      throw DioException(
        requestOptions: res.requestOptions,
        response: res,
        type: DioExceptionType.badResponse,
        message: 'range not satisfiable',
      );
    }
    final bool append = res.statusCode == 206 && offset > 0;
    int? total;
    if (append) {
      final ({int? start, int? end, int? total})? range =
          parseContentRange(res.headers.value('content-range'));
      if (range == null || range.start != offset) {
        // 续传起点对不上: 拼下去必坏, 删 .part 让下次整包重下。
        await _deleteQuietly(partPath);
        throw DioException(
          requestOptions: res.requestOptions,
          response: res,
          type: DioExceptionType.connectionError,
          message: 'content-range start mismatch',
        );
      }
      total = range.total;
    } else {
      // 200 = 服务器不认 Range (或首次下载): 截断从头写。
      total = int.tryParse(
          res.headers.value(Headers.contentLengthHeader) ?? '');
    }
    int received = append ? offset : 0;
    double lastNotified = -1;
    final IOSink sink =
        part.openWrite(mode: append ? FileMode.append : FileMode.write);
    try {
      await for (final List<int> chunk in res.data!.stream) {
        sink.add(chunk);
        received += chunk.length;
        progress = total != null && total > 0 ? received / total : null;
        // 进度通知节流: 每涨 1% 才刷 UI, 不让小分片刷爆重建。
        if (progress == null || (progress! - lastNotified).abs() >= 0.01) {
          lastNotified = progress ?? -1;
          notifyListeners();
        }
      }
      await sink.flush();
    } on FileSystemException {
      rethrow;
    } on DioException {
      rethrow;
    } catch (e) {
      // 流层断开 (含响应头后连接被关) 统一成可重试的连接错误。
      throw DioException(
        requestOptions: res.requestOptions,
        type: DioExceptionType.connectionError,
        error: e,
        message: e.toString(),
      );
    } finally {
      await sink.close();
    }
    if (total != null && received < total) {
      throw DioException(
        requestOptions: res.requestOptions,
        type: DioExceptionType.connectionError,
        message: 'incomplete download: $received/$total',
      );
    }
    if (total != null && received > total) {
      await _deleteQuietly(partPath);
      throw DioException(
        requestOptions: res.requestOptions,
        type: DioExceptionType.connectionError,
        message: 'download larger than content-length',
      );
    }
    return (contentType: contentType, resumed: append);
  }

  Future<void> _deleteQuietly(String? path) async {
    if (path == null || path.isEmpty) return;
    try {
      final File f = File(path);
      if (await f.exists()) await f.delete();
    } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);}
  }

  /// 校验下载的安装器: 内容类型不得是 text/html; sha256 必填
  /// 且须 64 位 hex 并与文件一致, 缺失/格式错/不一致一律拒绝,
  /// 不再用大小兜底。返回 null 表示通过, 否则返回失败原因。
  Future<String?> _verifyInstaller(
      File file, UpdateInfo info, String? contentType) async {
    if (contentType != null &&
        contentType.toLowerCase().contains('text/html')) {
      return tr('下载的文件是网页不是安装器, 请检查更新地址');
    }
    return installerSha256Error(file, info.sha256);
  }
}

/// 安装前提示: 正在安装更新, 应用将退出, 安装完成后自动重新打开。
void _noticeInstalling() {
  rootScaffoldMessengerKey.currentState?.showSnackBar(
    SnackBar(
      content: Text(tr('正在安装更新, 应用将退出, 安装完成后自动重新打开')),
      duration: Duration(seconds: 3),
    ),
  );
}

Future<void> showUpdateDialog(BuildContext context, UpdateService updates) {
  return showDialog<void>(
    context: context,
    builder: (BuildContext ctx) => ListenableBuilder(
      listenable: updates,
      builder: (BuildContext ctx, _) {
        final UpdateInfo? info = updates.available;
        return AlertDialog(
          title: Text(info == null ? tr('软件更新') : trf('更新到 v{0}', <Object?>[info.version])),
          content: SizedBox(
            width: 420,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(info == null || info.notes.isEmpty ? tr('更新内容: 未知') : info.notes),
                if (updates.state == UpdateState.downloading) ...<Widget>[
                  const SizedBox(height: AppSpacing.md),
                  LinearProgressIndicator(value: updates.progress),
                ],
                if (updates.state == UpdateState.failed) ...<Widget>[
                  const SizedBox(height: AppSpacing.md),
                  Text(trf('更新失败, 已保留当前版本: {0}', <Object?>[updates.error ?? tr('未知原因')]),
                      style: TextStyle(color: Theme.of(ctx).colorScheme.error)),
                ],
              ],
            ),
          ),
          actions: <Widget>[
            TextButton(onPressed: () => Navigator.of(ctx).pop(), child: Text(tr('关闭'))),
            FilledButton(
              onPressed: info == null || updates.state == UpdateState.downloading
                  ? null
                  : () => updates.download(
                        installNow: true,
                        beforeInstall: _noticeInstalling,
                      ),
              child: Text(tr('立即更新')),
            ),
          ],
        );
      },
    ),
  );
}

/// 美东时间显示 (无时区库: 按美国 DST 规则, 3 月第二个周日 ~ 11 月第一个周日)。
String formatEt(DateTime? utc) {
  if (utc == null) return tr('未知');
  final DateTime u = utc.toUtc();
  DateTime nthSunday(int year, int month, int n) {
    DateTime d = DateTime.utc(year, month, 1);
    while (d.weekday != DateTime.sunday) {
      d = d.add(const Duration(days: 1));
    }
    return d.add(Duration(days: 7 * (n - 1)));
  }

  final DateTime dstStart = nthSunday(u.year, 3, 2).add(const Duration(hours: 7));
  final DateTime dstEnd = nthSunday(u.year, 11, 1).add(const Duration(hours: 6));
  final bool dst = !u.isBefore(dstStart) && u.isBefore(dstEnd);
  final DateTime et = u.subtract(Duration(hours: dst ? 4 : 5));
  return '${et.year}-${twoDigit(et.month)}-${twoDigit(et.day)} ${formatHourMinute(et)} ET';
}
