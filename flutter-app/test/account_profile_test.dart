import 'dart:typed_data';
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/account_profile.dart';
import 'package:octopus/core/embedded_hub.dart';
import 'package:octopus/core/google_oauth.dart';
import 'package:octopus/core/login_controller.dart';

part 'account_profile_test_part1.dart';
part 'account_profile_test_part2.dart';

/// Windows 多账号隔离单测: 档案 ID 校验 / 目录布局 / 旧数据认领 /
/// Hub 按账号换目录 / 登录记录按账号分键。不连 Google, 不碰平台通道。

String _hash(String seed) =>
    List<String>.filled(64, seed).join(); // 64 位十六进制假 hash

AccountProfileId _profile(String seed) => AccountProfileId.fromIdentity(
      vendor: 'google',
      accountRefHash: _hash(seed),
    )!;

class _FakeFlow implements GoogleSignInFlow {
  Completer<GoogleAccount>? pending;

  @override
  Future<bool> isConfigured() async => true;

  @override
  Future<GoogleAccount> signIn() {
    pending = Completer<GoogleAccount>();
    return pending!.future;
  }

  @override
  void cancel() {}

  void succeed(String sub, {String? pictureUrl}) => pending!.complete(
      GoogleAccount(sub: sub, email: '$sub@example.com', pictureUrl: pictureUrl));
}

/// 指定键写入可被闸门挡住的存储 (R3 交错回归)。
class _GatedStorage extends MemoryLoginStorage {
  String? gatedKey;
  Completer<void>? gate;
  Completer<void>? entered;

  @override
  Future<void> write(String key, String value) async {
    if (key == gatedKey && gate != null) {
      entered?.complete();
      await gate!.future;
    }
    return super.write(key, value);
  }
}

Future<LoginController> _restored(
    _FakeFlow flow, MemoryLoginStorage storage) async {
  final LoginController c = LoginController(
    flow: flow,
    storage: storage,
    clock: () => DateTime.utc(2026, 12, 17),
    avatarFetcher: (_) async => null,
  );
  await c.restore();
  return c;
}

Future<void> _signIn(LoginController c, _FakeFlow flow, String sub) async {
  final Future<void> f = c.signInWithGoogle();
  flow.succeed(sub);
  await f;
}

/// 测试用 Hub 路径: POSIX 分隔符, 载荷假定存在 (CI 在 Linux 跑)。
class _TestPaths extends EmbeddedHubPaths {
  _TestPaths(String dir, AccountProfileId? profile)
      : super(hubDir: dir, dataDir: dir, profile: profile);

  @override
  bool get payloadPresent => true;
  @override
  String get keysFile => '$dataDir/hub-keys.env';
  @override
  String get stateFile => '$dataDir/hub.json';
  @override
  String get logDir => dataDir;
  @override
  String get logFile => '$dataDir/hub.log';
}

class _FakeProcess implements Process {
  _FakeProcess() {
    final StreamController<List<int>> input = StreamController<List<int>>();
    input.stream.listen((_) {}, onDone: () => exitWith(0));
    stdin = IOSink(input);
  }

  final Completer<int> _exit = Completer<int>();
  final StreamController<List<int>> _out = StreamController<List<int>>();
  final StreamController<List<int>> _err = StreamController<List<int>>();

  void exitWith(int code) {
    if (_exit.isCompleted) return;
    _exit.complete(code);
    unawaited(_out.close());
    unawaited(_err.close());
  }

  @override
  late final IOSink stdin;
  @override
  Future<int> get exitCode => _exit.future;
  @override
  Stream<List<int>> get stdout => _out.stream;
  @override
  Stream<List<int>> get stderr => _err.stream;
  @override
  int get pid => 4242;
  @override
  bool kill([ProcessSignal signal = ProcessSignal.sigterm]) {
    exitWith(-1);
    return true;
  }
}

void main() {
  _registerAccountProfileTestPart1();
  _registerAccountProfileTestPart2();
}
