part of 'third_party_connectors_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerThirdPartyConnectorsTestCatalogPart2() {
  test('label 非身份多账号: 同 label 不同密钥不覆盖, 同密钥 label 变化不重复 (F1)', () async {
    final _MemorySecretStore secrets = _MemorySecretStore();
    final Map<String, String> labels = <String, String>{
      'key-a': 'Same Channel',
      'key-b': 'Same Channel',
    };
    final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
      secrets: secrets,
      verifier: (ThirdPartyConnectorDef def, String key) async =>
          _v(labels[key]),
    );
    final ThirdPartyConnectorDef youtube = thirdPartyDefById('youtube')!;
    await store.connect(youtube, 'key-a');
    ThirdPartyConnection conn = await store.connect(youtube, 'key-b');
    expect(conn.accounts.length, 2);
    final List<String> ids =
        conn.accounts.map((a) => a.accountId).toList();
    expect(
      <String?>[
        await store.readKey('youtube', accountId: ids[0]),
        await store.readKey('youtube', accountId: ids[1]),
      ],
      containsAll(<String>['key-a', 'key-b']),
    );
    labels['key-a'] = 'Renamed Channel';
    conn = await store.connect(youtube, 'key-a');
    expect(conn.accounts.length, 2);
    expect(
      conn.accounts.map((a) => a.accountLabel),
      containsAll(<String>['Renamed Channel', 'Same Channel']),
    );
  });

  test('YouTube 一键登录: 无 readonly scope 或校验失败零落盘 (F2)', () async {
    final _MemorySecretStore secrets = _MemorySecretStore();
    bool failVerify = false;
    final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
      secrets: secrets,
      verifier: (ThirdPartyConnectorDef def, String key) async {
        if (failVerify) {
          throw const ThirdPartyConnectException('校验失败');
        }
        return _v('My Channel', <String>['youtube-channel:UC-mine']);
      },
    );
    final ThirdPartyConnectorDef youtube = thirdPartyDefById('youtube')!;
    await expectLater(
      store.connectGoogleTokens(
        youtube,
        accessToken: 'tok',
        secretValue: 'bundle',
        label: 'a@example.com',
        grantedScope: 'openid email profile',
      ),
      throwsA(isA<ThirdPartyConnectException>()),
    );
    expect(secrets.values, isEmpty);
    failVerify = true;
    await expectLater(
      store.connectGoogleTokens(
        youtube,
        accessToken: 'tok',
        secretValue: 'bundle',
        label: 'a@example.com',
        grantedScope:
            'openid https://www.googleapis.com/auth/youtube.readonly',
      ),
      throwsA(isA<ThirdPartyConnectException>()),
    );
    expect(secrets.values, isEmpty);
    failVerify = false;
    final ThirdPartyConnection conn = await store.connectGoogleTokens(
      youtube,
      accessToken: 'tok',
      secretValue: 'bundle',
      label: 'a@example.com',
      grantedScope:
          'openid https://www.googleapis.com/auth/youtube.readonly',
    );
    expect(conn.connected, isTrue);
    expect(conn.accountLabel, 'a@example.com');
  });

  test('YouTube 粘贴去重认频道 id: 同名不同账号不覆盖, 改名不重复 (F1-a)',
      () async {
    final _MemorySecretStore secrets = _MemorySecretStore();
    final Map<String, ThirdPartyVerifiedAccount> byToken =
        <String, ThirdPartyVerifiedAccount>{
      'tok-acct1': _v('Same Name', <String>['youtube-channel:UC-1']),
      'tok-acct2': _v('Same Name', <String>['youtube-channel:UC-2']),
      'tok-acct1-new': _v('Renamed', <String>['youtube-channel:UC-1']),
    };
    final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
      secrets: secrets,
      verifier: (ThirdPartyConnectorDef def, String key) async =>
          byToken[key],
    );
    final ThirdPartyConnectorDef youtube = thirdPartyDefById('youtube')!;
    await store.connect(youtube, 'tok-acct1');
    ThirdPartyConnection conn = await store.connect(youtube, 'tok-acct2');
    // A7: 同名不同频道双存, 第一把令牌不被静默覆盖。
    expect(conn.accounts.length, 2);
    final List<String> ids =
        conn.accounts.map((ThirdPartyAccount a) => a.accountId).toList();
    expect(
      <String?>[
        await store.readKey('youtube', accountId: ids[0]),
        await store.readKey('youtube', accountId: ids[1]),
      ],
      containsAll(<String>['tok-acct1', 'tok-acct2']),
    );
    // A7b: 同频道改名 + 令牌轮换只更新自己, 不新增死条目。
    conn = await store.connect(youtube, 'tok-acct1-new');
    expect(conn.accounts.length, 2);
    final ThirdPartyAccount renamed = conn.accounts.firstWhere(
      (ThirdPartyAccount a) =>
          a.identities.contains('youtube-channel:UC-1'),
    );
    expect(renamed.accountLabel, 'Renamed');
    expect(
      await store.readKey('youtube', accountId: renamed.accountId),
      'tok-acct1-new',
    );
  });

  test('YouTube 一键 email 为空认频道 id: 同名不同账号不覆盖 (F1-a A7c)',
      () async {
    final _MemorySecretStore secrets = _MemorySecretStore();
    final Map<String, ThirdPartyVerifiedAccount> byToken =
        <String, ThirdPartyVerifiedAccount>{
      'tok-1': _v('Same Name', <String>['youtube-channel:UC-1']),
      'tok-2': _v('Same Name', <String>['youtube-channel:UC-2']),
    };
    final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
      secrets: secrets,
      verifier: (ThirdPartyConnectorDef def, String key) async =>
          byToken[key],
    );
    final ThirdPartyConnectorDef youtube = thirdPartyDefById('youtube')!;
    const String scope =
        'openid https://www.googleapis.com/auth/youtube.readonly';
    await store.connectGoogleTokens(
      youtube,
      accessToken: 'tok-1',
      secretValue: 'bundle1',
      label: null,
      grantedScope: scope,
    );
    final ThirdPartyConnection conn = await store.connectGoogleTokens(
      youtube,
      accessToken: 'tok-2',
      secretValue: 'bundle2',
      label: '',
      grantedScope: scope,
    );
    expect(conn.accounts.length, 2);
    final List<String> ids =
        conn.accounts.map((ThirdPartyAccount a) => a.accountId).toList();
    expect(
      <String?>[
        await store.readKey('youtube', accountId: ids[0]),
        await store.readKey('youtube', accountId: ids[1]),
      ],
      containsAll(<String>['bundle1', 'bundle2']),
    );
  });

  test('YouTube 旧条目无身份: 同令牌重连回填频道 id, 身份定不了新增不覆盖',
      () async {
    final _MemorySecretStore secrets = _MemorySecretStore();
    // 旧粘贴条目: 只有频道名 label, 无 identities。
    secrets.values['third_party_connector.youtube.accounts'] =
        '[{"id":"acct-old","label":"Old Name"}]';
    secrets.values['third_party_connector.youtube.account.acct-old.key'] =
        'tok-old';
    final Map<String, ThirdPartyVerifiedAccount> byToken =
        <String, ThirdPartyVerifiedAccount>{
      'tok-old': _v('Old Name', <String>['youtube-channel:UC-old']),
      'tok-unknown': _v('Old Name'),
    };
    final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
      secrets: secrets,
      verifier: (ThirdPartyConnectorDef def, String key) async =>
          byToken[key],
    );
    final ThirdPartyConnectorDef youtube = thirdPartyDefById('youtube')!;
    ThirdPartyConnection conn = await store.connect(youtube, 'tok-old');
    expect(conn.accounts.length, 1);
    expect(
      conn.accounts.single.identities,
      contains('youtube-channel:UC-old'),
    );
    // 身份定不了 (无频道 id) 且令牌不同: 新增, 不覆盖旧条目。
    conn = await store.connect(youtube, 'tok-unknown');
    expect(conn.accounts.length, 2);
    expect(
      await store.readKey('youtube', accountId: 'acct-old'),
      'tok-old',
    );
  });

  test('YouTube 旧一键 email 条目回填频道 id, 跨路同频道合并 (m4)', () async {
    final _MemorySecretStore secrets = _MemorySecretStore();
    secrets.values['third_party_connector.youtube.accounts'] =
        '[{"id":"acct-old","label":"a@example.com"}]';
    secrets.values['third_party_connector.youtube.account.acct-old.key'] =
        'bundle-old';
    final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
      secrets: secrets,
      verifier: (ThirdPartyConnectorDef def, String key) async =>
          _v('My Channel', <String>['youtube-channel:UC-1']),
    );
    final ThirdPartyConnectorDef youtube = thirdPartyDefById('youtube')!;
    ThirdPartyConnection conn = await store.connectGoogleTokens(
      youtube,
      accessToken: 'tok',
      secretValue: 'bundle-new',
      label: 'a@example.com',
      grantedScope:
          'openid https://www.googleapis.com/auth/youtube.readonly',
    );
    expect(conn.accounts.length, 1);
    expect(
      conn.accounts.single.identities,
      containsAll(<String>[
        'email:a@example.com',
        'youtube-channel:UC-1',
      ]),
    );
    // 粘贴路同频道再连: 按频道 id 合并, 不跨路重复。
    conn = await store.connect(youtube, 'tok-paste');
    expect(conn.accounts.length, 1);
    expect(await store.readKey('youtube'), 'tok-paste');
  });

  test('YouTube 同邮箱不同频道一键双存双保, 邮箱不越频道冲突 (A18)',
      () async {
    final _MemorySecretStore secrets = _MemorySecretStore();
    final Map<String, ThirdPartyVerifiedAccount> byToken =
        <String, ThirdPartyVerifiedAccount>{
      'tok-1': _v('Brand One', <String>['youtube-channel:UC-1']),
      'tok-2': _v('Brand Two', <String>['youtube-channel:UC-2']),
      'tok-1b': _v('Brand One', <String>['youtube-channel:UC-1']),
    };
    final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
      secrets: secrets,
      verifier: (ThirdPartyConnectorDef def, String key) async =>
          byToken[key],
    );
    final ThirdPartyConnectorDef youtube = thirdPartyDefById('youtube')!;
    const String scope =
        'openid https://www.googleapis.com/auth/youtube.readonly';
    Future<ThirdPartyConnection> oneClick(String tok, String bundle) =>
        store.connectGoogleTokens(
          youtube,
          accessToken: tok,
          secretValue: bundle,
          label: 'a@example.com',
          grantedScope: scope,
        );
    await oneClick('tok-1', 'bundle-brand1');
    ThirdPartyConnection conn = await oneClick('tok-2', 'bundle-brand2');
    // A18: 同一 Google 邮箱下两个品牌频道是两个条目,
    // 第一把令牌包不被邮箱相交静默覆盖。
    expect(conn.accounts.length, 2);
    final ThirdPartyAccount brand1 = conn.accounts.firstWhere(
      (ThirdPartyAccount a) =>
          a.identities.contains('youtube-channel:UC-1'),
    );
    final ThirdPartyAccount brand2 = conn.accounts.firstWhere(
      (ThirdPartyAccount a) =>
          a.identities.contains('youtube-channel:UC-2'),
    );
    expect(
      brand1.identities,
      isNot(contains('youtube-channel:UC-2')),
    );
    expect(
      brand2.identities,
      isNot(contains('youtube-channel:UC-1')),
    );
    expect(
      await store.readKey('youtube', accountId: brand1.accountId),
      'bundle-brand1',
    );
    expect(
      await store.readKey('youtube', accountId: brand2.accountId),
      'bundle-brand2',
    );
    // UC-1 重连只更新自己, 不累积冲突频道 id, UC-2 不受影响。
    conn = await oneClick('tok-1b', 'bundle-brand1b');
    expect(conn.accounts.length, 2);
    expect(
      await store.readKey('youtube', accountId: brand1.accountId),
      'bundle-brand1b',
    );
    expect(
      await store.readKey('youtube', accountId: brand2.accountId),
      'bundle-brand2',
    );
  });

  test('YouTube 粘贴 UC-1 后一键 UC-2 同邮箱不合并 (A19)', () async {
    final _MemorySecretStore secrets = _MemorySecretStore();
    final Map<String, ThirdPartyVerifiedAccount> byToken =
        <String, ThirdPartyVerifiedAccount>{
      'tok-1': _v('Brand One', <String>['youtube-channel:UC-1']),
      'tok-2': _v('Brand Two', <String>['youtube-channel:UC-2']),
    };
    final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
      secrets: secrets,
      verifier: (ThirdPartyConnectorDef def, String key) async =>
          byToken[key],
    );
    final ThirdPartyConnectorDef youtube = thirdPartyDefById('youtube')!;
    await store.connect(youtube, 'tok-1');
    final ThirdPartyConnection conn = await store.connectGoogleTokens(
      youtube,
      accessToken: 'tok-2',
      secretValue: 'bundle-brand2',
      label: 'a@example.com',
      grantedScope:
          'openid https://www.googleapis.com/auth/youtube.readonly',
    );
    expect(conn.accounts.length, 2);
    expect(
      conn.accounts.map((ThirdPartyAccount a) => a.accountId).toSet().length,
      2,
    );
  });

  test('YouTube 频道未知邮箱命中双频道不猜合并, 后续只更新认准频道',
      () async {
    final _MemorySecretStore secrets = _MemorySecretStore();
    secrets.values['third_party_connector.youtube.accounts'] =
        '[{"id":"acct-1","label":"a@example.com",'
        '"identities":["youtube-channel:UC-1","email:a@example.com"]},'
        '{"id":"acct-2","label":"a@example.com",'
        '"identities":["youtube-channel:UC-2","email:a@example.com"]}]';
    secrets.values['third_party_connector.youtube.account.acct-1.key'] =
        'bundle-1';
    secrets.values['third_party_connector.youtube.account.acct-2.key'] =
        'bundle-2';
    ThirdPartyVerifiedAccount verified = _v('Unknown Channel');
    final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
      secrets: secrets,
      verifier: (ThirdPartyConnectorDef def, String key) async => verified,
    );
    final ThirdPartyConnectorDef youtube = thirdPartyDefById('youtube')!;
    const String scope =
        'openid https://www.googleapis.com/auth/youtube.readonly';
    // 频道定不了时邮箱同时命中 UC-1/UC-2: 不猜, 新增条目,
    // 两把令牌包都保住。
    ThirdPartyConnection conn = await store.connectGoogleTokens(
      youtube,
      accessToken: 'tok-x',
      secretValue: 'bundle-x',
      label: 'a@example.com',
      grantedScope: scope,
    );
    expect(conn.accounts.length, 3);
    expect(await store.readKey('youtube', accountId: 'acct-1'), 'bundle-1');
    expect(await store.readKey('youtube', accountId: 'acct-2'), 'bundle-2');
    // 之后 UC-1 一键: 只更新 UC-1; 邮箱条目到底是哪个频道
    // 定不了 (同邮箱另有 UC-2), 不猜合并, 三把令牌都保住。
    verified = _v('Brand One', <String>['youtube-channel:UC-1']);
    conn = await store.connectGoogleTokens(
      youtube,
      accessToken: 'tok-1',
      secretValue: 'bundle-1b',
      label: 'a@example.com',
      grantedScope: scope,
    );
    expect(conn.accounts.length, 3);
    expect(await store.readKey('youtube', accountId: 'acct-1'), 'bundle-1b');
    expect(await store.readKey('youtube', accountId: 'acct-2'), 'bundle-2');
    expect(
      conn.accounts
          .firstWhere(
            (ThirdPartyAccount a) =>
                a.identities.contains('youtube-channel:UC-1'),
          )
          .identities,
      isNot(contains('youtube-channel:UC-2')),
    );
  });

}
