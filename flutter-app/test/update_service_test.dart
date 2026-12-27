import 'dart:io';

import 'package:dio/dio.dart' show DioExceptionType;
import 'package:flutter_test/flutter_test.dart';
import 'package:crypto/crypto.dart';
import 'package:octopus/main.dart'
    show
        UpdateService,
        installerSha256Error,
        isValidSha256,
        isRetryableUpdateDownloadError,
        kUpdateAutoRetryAfter,
        kUpdateDownloadMaxAttempts,
        parseContentRange,
        parseUpdateMirrors,
        kUpdateCheckInterval,
        shouldAutoDownloadUpdate,
        takeUpdateErrorSentinel,
        updateInstallerBatch,
        updateDownloadRetryDelay,
        updateDownloadUrlForAttempt,
        updateManifestUrlAt,
        updateManifestUrlsAt;

void main() {
  group('版本比较 (数值比, 不是字符串比)', () {
    test('0.1.9 < 0.1.74, 相等与预发布', () {
      expect(UpdateService.compareVersions('0.1.9', '0.1.74'), lessThan(0));
      expect(UpdateService.compareVersions('0.1.74', '0.1.74'), 0);
      expect(UpdateService.compareVersions('0.2.0', '0.1.99'), greaterThan(0));
      expect(UpdateService.compareVersions('0.1.74-beta', '0.1.74'),
          lessThan(0));
      expect(UpdateService.compareVersions('0.1.74+74', '0.1.74'), 0);
    });
  });

  group('自动下载重试门 (#jfkinx)', () {
    final DateTime now = DateTime.utc(2026, 12, 15, 12);
    test('没拉起过/不同版本: 自动下', () {
      expect(
          shouldAutoDownloadUpdate(
              version: '0.1.75',
              launchedVersion: null,
              launchedAt: null,
              now: now),
          isTrue);
      expect(
          shouldAutoDownloadUpdate(
              version: '0.1.75',
              launchedVersion: '0.1.74',
              launchedAt: now,
              now: now),
          isTrue);
    });
    test('同版本刚拉起过: 暂不自动重下 (横条手动重试不受限)', () {
      expect(
          shouldAutoDownloadUpdate(
              version: '0.1.75',
              launchedVersion: '0.1.75',
              launchedAt: now.subtract(const Duration(hours: 1)),
              now: now),
          isFalse);
    });
    test('同版本超过重试间隔: 自动重试, 不永久卡死', () {
      expect(
          shouldAutoDownloadUpdate(
              version: '0.1.75',
              launchedVersion: '0.1.75',
              launchedAt: now.subtract(kUpdateAutoRetryAfter),
              now: now),
          isTrue);
      // 旧数据只有版本没时间: 也重试, 不永久挡。
      expect(
          shouldAutoDownloadUpdate(
              version: '0.1.75',
              launchedVersion: '0.1.75',
              launchedAt: null,
              now: now),
          isTrue);
    });
  });

  test('manifest 地址带时间戳防缓存', () {
    final String url =
        updateManifestUrlAt(DateTime.fromMillisecondsSinceEpoch(12345));
    expect(url, contains('update-manifest.json?t=12345'));
  });

  test('manifest 地址链: cache-bust raw -> plain raw -> jsDelivr 镜像', () {
    final List<String> urls =
        updateManifestUrlsAt(DateTime.fromMillisecondsSinceEpoch(12345));
    expect(urls, hasLength(3));
    expect(urls[0],
        'https://raw.githubusercontent.com/zixwei/Hubay/main/update-manifest.json?t=12345');
    expect(urls[1],
        'https://raw.githubusercontent.com/zixwei/Hubay/main/update-manifest.json');
    expect(urls[2],
        'https://cdn.jsdelivr.net/gh/zixwei/Hubay@main/update-manifest.json');
    // 备用路不带 cache-bust 参数, 三路互不重复。
    expect(urls[1], isNot(contains('?t=')));
    expect(urls[2], isNot(contains('?t=')));
    expect(urls.toSet(), hasLength(3));
  });

  test('安装器批处理: 先等退出再静默安装, 路径百分号转义', () {
    final String bat =
        updateInstallerBatch(r'C:\Users\a b\Temp\setup-0.1.75.exe');
    expect(bat, contains('ping -n 3'));
    expect(bat.indexOf('ping'), lessThan(bat.indexOf('setup-0.1.75.exe')));
    expect(bat, contains('/VERYSILENT /SUPPRESSMSGBOXES /NORESTART'));
    expect(updateInstallerBatch(r'C:\100%\setup.exe'),
        contains(r'"C:\100%%\setup.exe"'));
  });

  group('F5 安装失败哨兵', () {
    test('批处理查 errorlevel: 失败写哨兵并重开旧版, 成功跳过', () {
      final String bat = updateInstallerBatch(
        r'C:\Users\a b\Temp\setup.exe',
        appExePath: r'C:\Program Files\Octopus\octopus.exe',
        sentinelPath: r'C:\Users\a b\Temp\octopus-update-failed.txt',
      );
      final int installerAt = bat.indexOf('setup.exe');
      final int errAt = bat.indexOf('set OCTO_ERR=%ERRORLEVEL%');
      final int checkAt = bat.indexOf('if "%OCTO_ERR%"=="0" goto done');
      final int sentinelAt = bat.indexOf('octopus-update-failed.txt');
      final int relaunchAt =
          bat.indexOf(r'start "" "C:\Program Files\Octopus\octopus.exe"');
      final int doneAt = bat.indexOf(':done');
      expect(installerAt, greaterThanOrEqualTo(0));
      // errorlevel 必须紧跟安装器存下, 再分支; 哨兵与重开都在失败支。
      expect(errAt, greaterThan(installerAt));
      expect(checkAt, greaterThan(errAt));
      expect(sentinelAt, greaterThan(checkAt));
      expect(bat, contains('echo exit_code=%OCTO_ERR%'));
      expect(relaunchAt, greaterThan(sentinelAt));
      expect(doneAt, greaterThan(relaunchAt));
      expect(bat.indexOf('del "%~f0"'), greaterThan(doneAt));
    });

    test('哨兵路径百分号转义, 无 exe/哨兵时不生成对应行', () {
      final String bat = updateInstallerBatch(r'C:\100%\setup.exe',
          appExePath: r'C:\100%\octopus.exe',
          sentinelPath: r'C:\100%\failed.txt');
      expect(bat, contains(r'"C:\100%%\octopus.exe"'));
      expect(bat, contains(r'"C:\100%%\failed.txt"'));
      final String bare = updateInstallerBatch(r'C:\setup.exe');
      expect(bare, contains('set OCTO_ERR=%ERRORLEVEL%'));
      expect(bare, isNot(contains('start ""')));
      expect(bare, isNot(contains('exit_code=')));
    });

    test('takeUpdateErrorSentinel: 读出原因并清除, 无哨兵返回 null', () async {
      final Directory dir =
          await Directory.systemTemp.createTemp('octo-sentinel-test');
      try {
        final String path = '${dir.path}/failed.txt';
        expect(await takeUpdateErrorSentinel(path: path), isNull);
        await File(path).writeAsString('exit_code=5\r\n');
        final String? message = await takeUpdateErrorSentinel(path: path);
        expect(message, contains('退出码 5'));
        expect(message, contains('已保留当前版本'));
        expect(await File(path).exists(), isFalse);
        expect(await takeUpdateErrorSentinel(path: path), isNull);
        // 内容坏了也清除并给通用原因, 不每次启动重复弹。
        await File(path).writeAsString('garbage');
        expect(await takeUpdateErrorSentinel(path: path), contains('安装失败'));
        expect(await File(path).exists(), isFalse);
      } finally {
        await dir.delete(recursive: true);
      }
    });
  });

  group('manifest sha256 必填 (无大小兜底)', () {
    test('isValidSha256: 64 hex 才有效', () {
      expect(isValidSha256('a' * 64), isTrue);
      expect(isValidSha256('A' * 64), isTrue);
      expect(isValidSha256(null), isFalse);
      expect(isValidSha256(''), isFalse);
      expect(isValidSha256('a' * 63), isFalse);
      expect(isValidSha256('g' * 64), isFalse);
    });

    test('installerSha256Error: 缺失/格式错/不一致拒, 一致过', () async {
      final Directory dir =
          await Directory.systemTemp.createTemp('octo-sha-test');
      try {
        final File f = File('${dir.path}/setup.exe');
        await f.writeAsBytes(<int>[1, 2, 3, 4]);
        final String good = sha256.convert(<int>[1, 2, 3, 4]).toString();
        expect(await installerSha256Error(f, good), isNull);
        expect(await installerSha256Error(f, good.toUpperCase()), isNull);
        expect(await installerSha256Error(f, null), isNotNull);
        expect(await installerSha256Error(f, ''), isNotNull);
        expect(await installerSha256Error(f, 'xyz'), isNotNull);
        expect(await installerSha256Error(f, 'b' * 64), isNotNull);
        // pending 复验同判定: 文件被替换后旧 sha 不再通过。
        await f.writeAsBytes(<int>[9, 9, 9]);
        expect(await installerSha256Error(f, good), isNotNull);
      } finally {
        await dir.delete(recursive: true);
      }
    });
  });

  test('复查间隔有界: 长开不重启至多 30 分钟发现新版', () {
    expect(kUpdateCheckInterval, const Duration(minutes: 30));
  });

  group('安装包下载续传/重试 (2026-12-27 连接头前断开)', () {
    test('重试判定: 连接抖动/超时/429/5xx/416 重试, 证书/取消/404 不重试', () {
      expect(isRetryableUpdateDownloadError(
          DioExceptionType.connectionError, null), isTrue);
      expect(isRetryableUpdateDownloadError(
          DioExceptionType.unknown, null), isTrue);
      expect(isRetryableUpdateDownloadError(
          DioExceptionType.receiveTimeout, null), isTrue);
      expect(isRetryableUpdateDownloadError(
          DioExceptionType.badResponse, 429), isTrue);
      expect(isRetryableUpdateDownloadError(
          DioExceptionType.badResponse, 503), isTrue);
      expect(isRetryableUpdateDownloadError(
          DioExceptionType.badResponse, 416), isTrue);
      expect(isRetryableUpdateDownloadError(
          DioExceptionType.badResponse, 404), isFalse);
      expect(isRetryableUpdateDownloadError(
          DioExceptionType.badCertificate, null), isFalse);
      expect(isRetryableUpdateDownloadError(
          DioExceptionType.cancel, null), isFalse);
    });

    test('退避: 1/2/4/8 秒封顶, Retry-After 优先且封顶 30 秒', () {
      expect(updateDownloadRetryDelay(1), const Duration(seconds: 1));
      expect(updateDownloadRetryDelay(2), const Duration(seconds: 2));
      expect(updateDownloadRetryDelay(3), const Duration(seconds: 4));
      expect(updateDownloadRetryDelay(4), const Duration(seconds: 8));
      expect(updateDownloadRetryDelay(9), const Duration(seconds: 8));
      expect(updateDownloadRetryDelay(1, retryAfter: '5'),
          const Duration(seconds: 5));
      expect(updateDownloadRetryDelay(1, retryAfter: '999'),
          const Duration(seconds: 30));
      expect(updateDownloadRetryDelay(1, retryAfter: 'junk'),
          const Duration(seconds: 1));
    });

    test('地址链: 前两次主源, 之后依次镜像, 无镜像始终主源', () {
      const List<String> urls = <String>['https://a/x.exe', 'https://b/x.exe', 'https://c/x.exe'];
      expect(updateDownloadUrlForAttempt(urls, 1), 'https://a/x.exe');
      expect(updateDownloadUrlForAttempt(urls, 2), 'https://a/x.exe');
      expect(updateDownloadUrlForAttempt(urls, 3), 'https://b/x.exe');
      expect(updateDownloadUrlForAttempt(urls, 4), 'https://c/x.exe');
      expect(updateDownloadUrlForAttempt(urls, 5), 'https://c/x.exe');
      expect(updateDownloadUrlForAttempt(
          const <String>['https://a/x.exe'], 5), 'https://a/x.exe');
      expect(kUpdateDownloadMaxAttempts, 5);
    });

    test('镜像解析: 只收 https 字符串, 去重, 坏格式丢弃', () {
      expect(parseUpdateMirrors(null), isEmpty);
      expect(parseUpdateMirrors('https://a/x.exe'), isEmpty);
      expect(
          parseUpdateMirrors(<dynamic>[
            'https://a/x.exe',
            'http://insecure/x.exe',
            42,
            'https://a/x.exe',
            'https://b/x.exe',
          ]),
          <String>['https://a/x.exe', 'https://b/x.exe']);
    });

    test('Content-Range 解析: 206/416/星号总长/畸形', () {
      final r = parseContentRange('bytes 1024-2047/52502430');
      expect(r?.start, 1024);
      expect(r?.end, 2047);
      expect(r?.total, 52502430);
      final done = parseContentRange('bytes */52502430');
      expect(done?.start, isNull);
      expect(done?.total, 52502430);
      expect(parseContentRange('bytes 0-1023/*')?.total, isNull);
      expect(parseContentRange(null), isNull);
      expect(parseContentRange('bytes junk'), isNull);
      expect(parseContentRange('bytes 2048-1024/52502430'), isNull);
      expect(parseContentRange('bytes 0-52502430/52502430'), isNull);
    });
  });
}
