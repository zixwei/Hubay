part of 'account_profile_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerAccountProfileTestPart2() {
  group('wuse FAIL regressions F1-F4', () {
    Future<bool> tryLink(String linkPath, String target) async {
      try {
        await Link(linkPath).create(target);
        return true;
      } on FileSystemException {
        // Windows 无开发者模式时建符号链接可能被拒; 真机
        // junction 行为记 UNKNOWN, 此处跳过不假报通过。
        markTestSkipped('cannot create link on this platform');
        return false;
      }
    }

    Future<Directory> legacyWithData(Directory tmp) async {
      final Directory legacy = Directory('${tmp.path}/Octopus/hub');
      await legacy.create(recursive: true);
      await File('${legacy.path}/fleet.db').writeAsString('legacy-data');
      return legacy;
    }

    test('R3: avatar persist interleaved with switch cannot undo it',
        () async {
      final _FakeFlow flow = _FakeFlow();
      final _GatedStorage storage = _GatedStorage();
      int fetches = 0;
      final LoginController c = LoginController(
        flow: flow,
        storage: storage,
        clock: () => DateTime.utc(2026, 12, 17),
        avatarFetcher: (_) async =>
            ++fetches == 1 ? null : Uint8List.fromList(<int>[137, 80, 78, 71]),
      );
      await c.restore();
      final Future<void> signIn = c.signInWithGoogle();
      flow.succeed('111',
          pictureUrl: 'https://lh3.googleusercontent.com/a/photo=s96-c');
      await signIn;
      // 注入第二个账号的已登录记录。
      final MemoryLoginStorage seedStorage = MemoryLoginStorage();
      final LoginController seed = await _restored(flow, seedStorage);
      await _signIn(seed, flow, '222');
      final AccountProfileId second = seed.activeProfile;
      storage.values[LoginController.identityKeyFor(second)] =
          seedStorage.values[LoginController.identityKeyFor(second)]!;
      // 头像落盘挡在已知清单写入处, 同时切到第二个账号。
      storage.gatedKey = LoginController.keyKnownProfiles;
      storage.gate = Completer<void>();
      storage.entered = Completer<void>();
      final Future<void> retry = c.retryAvatarBackfill();
      await storage.entered!.future;
      final Future<bool> switched = c.switchAccount(second);
      storage.gate!.complete();
      storage.gate = null;
      await retry;
      expect(await switched, isTrue);
      expect(c.activeProfile, second);
      expect(c.identity!.maskedEmail, '2***@example.com');
      expect(storage.values[LoginController.keyActiveProfile], second.value);
      expect(
        LoginIdentity.tryParse(storage.values[LoginController.keyIdentity])!
            .maskedEmail,
        '2***@example.com',
      );
      final LoginController restarted = await _restored(flow, storage);
      expect(restarted.phase, LoginPhase.signedIn);
      expect(restarted.activeProfile, second);
    });

    test('F2: ancestor, accounts and legacy links are refused', () async {
      // Octopus 本身是链接 (祖先组件)。
      final Directory tmp1 =
          await Directory.systemTemp.createTemp('octopus-link-anc-');
      addTearDown(() => tmp1.delete(recursive: true));
      final Directory outside = Directory('${tmp1.path}/outside');
      await Directory('${outside.path}/hub').create(recursive: true);
      await File('${outside.path}/hub/fleet.db').writeAsString('outside');
      if (!await tryLink('${tmp1.path}/Octopus', outside.path)) return;
      expect(
        await adoptLegacyHubDataDir(
            appDataDir: tmp1.path, profile: _profile('a'), separator: '/'),
        LegacyAdoption.deferred,
      );
      expect(
          await File('${outside.path}/hub/fleet.db').readAsString(), 'outside');

      // accounts/ 是链接。
      final Directory tmp2 =
          await Directory.systemTemp.createTemp('octopus-link-accts-');
      addTearDown(() => tmp2.delete(recursive: true));
      await legacyWithData(tmp2);
      final Directory outside2 = Directory('${tmp2.path}/outside2');
      await outside2.create(recursive: true);
      if (!await tryLink('${tmp2.path}/Octopus/accounts', outside2.path)) {
        return;
      }
      expect(
        await adoptLegacyHubDataDir(
            appDataDir: tmp2.path, profile: _profile('a'), separator: '/'),
        LegacyAdoption.deferred,
      );
      expect(await outside2.list().isEmpty, isTrue);

      // legacy hub 本身是链接。
      final Directory tmp3 =
          await Directory.systemTemp.createTemp('octopus-link-legacy-');
      addTearDown(() => tmp3.delete(recursive: true));
      final Directory aHub =
          Directory('${tmp3.path}/Octopus/accounts/${_profile('a').value}/hub');
      await aHub.create(recursive: true);
      await File('${aHub.path}/fleet.db').writeAsString('a-data');
      if (!await tryLink('${tmp3.path}/Octopus/hub', aHub.path)) return;
      expect(
        await adoptLegacyHubDataDir(
            appDataDir: tmp3.path, profile: _profile('b'), separator: '/'),
        LegacyAdoption.deferred,
      );
      expect(await File('${aHub.path}/fleet.db').readAsString(), 'a-data');
    });

    test('F2: hub-internal file link is refused', () async {
      final Directory tmp =
          await Directory.systemTemp.createTemp('octopus-link-inner-');
      addTearDown(() => tmp.delete(recursive: true));
      final Directory legacy = await legacyWithData(tmp);
      final Directory aHub =
          Directory('${tmp.path}/Octopus/accounts/${_profile('a').value}/hub');
      await aHub.create(recursive: true);
      await File('${aHub.path}/hub-keys.env').writeAsString('a-keys');
      if (!await tryLink(
          '${legacy.path}/hub-keys.env', '${aHub.path}/hub-keys.env')) {
        return;
      }
      expect(await hasLinkInHubInternalFiles(legacy.path), isTrue);
      expect(await hasLinkInHubInternalFiles(aHub.path), isFalse);
      // 属主认领不搬带内链接的旧目录, 原样保留。
      expect(
        await adoptLegacyHubDataDir(
          appDataDir: tmp.path,
          profile: _profile('a'),
          legacyOwner: _profile('a'),
          separator: '/',
        ),
        LegacyAdoption.deferred,
      );
      expect(
          await File('${legacy.path}/fleet.db').readAsString(), 'legacy-data');
      expect(await File('${aHub.path}/hub-keys.env').readAsString(), 'a-keys');
    });

    test('F4a: switchAccount partial failure keeps memory and disk aligned',
        () async {
      final _FakeFlow flow = _FakeFlow();
      final MemoryLoginStorage storage = MemoryLoginStorage();
      final LoginController c = await _restored(flow, storage);
      await _signIn(c, flow, '111');
      final AccountProfileId first = c.activeProfile;
      final String legacyRaw = storage.values[LoginController.keyIdentity]!;
      // 注入第二个账号的已登录记录。
      final MemoryLoginStorage seedStorage = MemoryLoginStorage();
      final LoginController seed = await _restored(flow, seedStorage);
      await _signIn(seed, flow, '222');
      final AccountProfileId second = seed.activeProfile;
      storage.values[LoginController.identityKeyFor(second)] =
          seedStorage.values[LoginController.identityKeyFor(second)]!;
      storage.values[LoginController.keyKnownProfiles] =
          '["${first.value}","${second.value}"]';
      final LoginController c2 = await _restored(flow, storage);
      expect(c2.activeProfile, first);

      // 指针写失败: 切换报失败, 内存/磁盘/旧单键都还是 first。
      storage.failWriteKeys.add(LoginController.keyActiveProfile);
      expect(await c2.switchAccount(second), isFalse);
      expect(c2.activeProfile, first);
      expect(c2.identity!.maskedEmail, '1***@example.com');
      expect(storage.values[LoginController.keyActiveProfile], first.value);
      expect(storage.values[LoginController.keyIdentity], legacyRaw);
      storage.failWriteKeys.clear();
      final LoginController restarted = await _restored(flow, storage);
      expect(restarted.activeProfile, first);

      // skipped 删除失败 (补充评论变体): 指针已提交, 切换成功,
      // 重启以指针为准进 second, 不分歧。
      storage.values[LoginController.keySkipped] = '1';
      storage.failDeleteKeys.add(LoginController.keySkipped);
      expect(await c2.switchAccount(second), isTrue);
      expect(c2.activeProfile, second);
      storage.failDeleteKeys.clear();
      final LoginController restarted2 = await _restored(flow, storage);
      expect(restarted2.phase, LoginPhase.signedIn);
      expect(restarted2.activeProfile, second);
    });

    test('F4a: known-list write failure rolls back the new record', () async {
      final _FakeFlow flow = _FakeFlow();
      final MemoryLoginStorage storage = MemoryLoginStorage();
      final LoginController c = await _restored(flow, storage);
      await _signIn(c, flow, '111');
      final AccountProfileId first = c.activeProfile;
      final String legacyRaw = storage.values[LoginController.keyIdentity]!;
      storage.failWriteKeys.add(LoginController.keyKnownProfiles);
      await _signIn(c, flow, '222');
      expect(c.activeProfile, first);
      expect(storage.values[LoginController.keyIdentity], legacyRaw);
      expect(storage.values[LoginController.keyActiveProfile], first.value);
      // 新账号条目已回滚删除, 不留孤儿记录。
      final MemoryLoginStorage seedStorage = MemoryLoginStorage();
      final LoginController seed = await _restored(flow, seedStorage);
      await _signIn(seed, flow, '222');
      expect(
        storage.values
            .containsKey(LoginController.identityKeyFor(seed.activeProfile)),
        isFalse,
      );
    });

    test('M-nested: nested hub-internal link is refused', () async {
      final Directory tmp =
          await Directory.systemTemp.createTemp('octopus-nested-link-');
      addTearDown(() => tmp.delete(recursive: true));
      final Directory legacy = await legacyWithData(tmp);
      final Directory nested = Directory('${legacy.path}/sub/dir');
      await nested.create(recursive: true);
      final File outside = File('${tmp.path}/outside.txt');
      await outside.writeAsString('outside');
      if (!await tryLink('${nested.path}/evil', outside.path)) return;
      expect(await hasLinkInHubInternalFiles(legacy.path), isTrue);
      expect(
        await adoptLegacyHubDataDir(
          appDataDir: tmp.path,
          profile: _profile('a'),
          legacyOwner: _profile('a'),
          separator: '/',
        ),
        LegacyAdoption.deferred,
      );
      expect(
        await File('${legacy.path}/fleet.db').readAsString(),
        'legacy-data',
      );
    });

    test('F4a: legacy dual-write failure does not undo the commit', () async {
      final _FakeFlow flow = _FakeFlow();
      final MemoryLoginStorage storage = MemoryLoginStorage()
        ..failWriteKeys.add(LoginController.keyIdentity);
      final LoginController c = await _restored(flow, storage);
      await _signIn(c, flow, '111');
      expect(c.phase, LoginPhase.signedIn);
      expect(storage.values[LoginController.keyActiveProfile],
          c.activeProfile.value);
      expect(storage.values.containsKey(LoginController.keyIdentity), isFalse);
      storage.failWriteKeys.clear();
      final LoginController restarted = await _restored(flow, storage);
      expect(restarted.phase, LoginPhase.signedIn);
      expect(restarted.activeProfile, c.activeProfile);
    });
  });
}
