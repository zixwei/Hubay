part of 'third_party_connectors_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerThirdPartyConnectorsTestCatalogPart3() {
  test('YouTube 冲突身份并集自愈 + 同密钥不越频道冲突', () async {
    final _MemorySecretStore secrets = _MemorySecretStore();
    // 修复前 A18 攒下的冲突条目: 一条里累积 UC-1 与 UC-2。
    secrets.values['third_party_connector.youtube.accounts'] =
        '[{"id":"acct-old","label":"a@example.com",'
        '"identities":["youtube-channel:UC-1","email:a@example.com",'
        '"youtube-channel:UC-2"]}]';
    secrets.values['third_party_connector.youtube.account.acct-old.key'] =
        'bundle-old';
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
    const String scope =
        'openid https://www.googleapis.com/auth/youtube.readonly';
    ThirdPartyConnection conn = await store.connectGoogleTokens(
      youtube,
      accessToken: 'tok-1',
      secretValue: 'bundle-1',
      label: 'a@example.com',
      grantedScope: scope,
    );
    expect(conn.accounts.length, 1);
    expect(
      conn.accounts.single.identities,
      containsAll(<String>['youtube-channel:UC-1', 'email:a@example.com']),
    );
    expect(
      conn.accounts.single.identities,
      isNot(contains('youtube-channel:UC-2')),
    );
    // 同一把密钥字符串也不能越过频道冲突合并 UC-2。
    conn = await store.connectGoogleTokens(
      youtube,
      accessToken: 'tok-2',
      secretValue: 'bundle-1',
      label: 'a@example.com',
      grantedScope: scope,
    );
    expect(conn.accounts.length, 2);
  });

  test('身份规范化: 坏形状丢弃, 邮箱小写统一, 合法不误拦', () {
    expect(cleanThirdPartyIdentities(null), isEmpty);
    expect(cleanThirdPartyIdentities('email:a@example.com'), isEmpty);
    expect(
      cleanThirdPartyIdentities(<Object?>[
        'email:A@Example.COM',
        'email:a@example.com',
        'email:not-an-email',
        'email:a@b',
        'youtube-channel:UC-1',
        'youtube-channel: UC-2',
        'youtube-channel:UC\u200B3',
        'nocolon',
        ':UC-4',
        'youtube-channel:',
        42,
        <String>['email:b@example.com'],
        null,
      ]),
      <String>['email:a@example.com', 'youtube-channel:UC-1'],
    );
    // 频道 id 坏形状: 身份为空不猜, 合法 id 不误拦。
    for (final Object? badId in <Object?>[
      42,
      <String, String>{'id': 'UC-1'},
      '',
      '   ',
      'UC\u200B1',
      'UC 1',
    ]) {
      expect(
        youtubeVerifiedAccount(<String, Object?>{
          'items': <Object?>[
            <String, Object?>{'id': badId},
          ],
        }).identities,
        isEmpty,
        reason: '$badId',
      );
    }
    expect(
      youtubeVerifiedAccount(<String, Object?>{
        'items': <Object?>[
          <String, Object?>{'id': 'UC-1'},
        ],
      }).identities,
      <String>['youtube-channel:UC-1'],
    );
  });

  test('connectVerified 对 YouTube 抛错零落盘 (m1)', () async {
    final _MemorySecretStore secrets = _MemorySecretStore();
    final ThirdPartyConnectorStore store =
        ThirdPartyConnectorStore(secrets: secrets);
    expect(
      () => store.connectVerified(
        thirdPartyDefById('youtube')!,
        'bundle',
        label: 'a@example.com',
      ),
      throwsA(isA<ThirdPartyConnectException>()),
    );
    expect(secrets.values, isEmpty);
  });

  test('空 label 旧条目同密钥重连不重复 (F1-b)', () async {
    final _MemorySecretStore secrets = _MemorySecretStore();
    // 索引含 legacy id 条目 (label 空), 密钥在 per-account 槽。
    secrets.values['third_party_connector.slack.accounts'] =
        '[{"id":"legacy"}]';
    secrets.values['third_party_connector.slack.account.legacy.key'] =
        'same-key';
    final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
      secrets: secrets,
      verifier: (ThirdPartyConnectorDef def, String key) async => _v(null),
    );
    final ThirdPartyConnection conn = await store.connect(
      thirdPartyDefById('slack')!,
      'same-key',
    );
    expect(conn.accounts.length, 1);
    expect(conn.accounts.single.accountId, 'legacy');
    expect(await store.readKey('slack'), 'same-key');
  });

  test('同密钥重复条目重连清理为一条 (m3)', () async {
    final _MemorySecretStore secrets = _MemorySecretStore();
    secrets.values['third_party_connector.youtube.accounts'] =
        '[{"id":"acct-1","label":"Same Channel"},'
        '{"id":"acct-2","label":"Same Channel"}]';
    secrets.values['third_party_connector.youtube.account.acct-1.key'] =
        'dup-key';
    secrets.values['third_party_connector.youtube.account.acct-2.key'] =
        'dup-key';
    final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
      secrets: secrets,
      verifier: (ThirdPartyConnectorDef def, String key) async =>
          _v('Renamed Channel'),
    );
    final ThirdPartyConnection conn = await store.connect(
      thirdPartyDefById('youtube')!,
      'dup-key',
    );
    expect(conn.accounts.length, 1);
    expect(conn.accounts.single.accountLabel, 'Renamed Channel');
    expect(
      secrets.values.keys.where(
        (String k) => k.contains('youtube.account.'),
      ),
      hasLength(1),
    );
  });

  group('索引损坏仍可达可删 (F1)', () {
    // 每种坏索引都种一把 per-account 密钥 + 旧单账号键: 清理判定
    // (hasStoredResidue) 必须为真, disconnect 后 github 键清零。
    final Map<String, String> corruptIndexes = <String, String>{
      '截断 JSON': '[{"id":"acct-1","label":"a"',
      '非 List 字符串': '"acct-1"',
      '非 List 数字': '123',
      '非 List 对象': '{"id":"acct-1"}',
      'List 全非 Map': '["x", 1, null]',
      '空 List 但有孤儿密钥': '[]',
    };
    corruptIndexes.forEach((String name, String rawIndex) {
      test(name, () async {
        final _MemorySecretStore secrets = _MemorySecretStore();
        secrets.values['third_party_connector.github.accounts'] = rawIndex;
        secrets.values['third_party_connector.github.account.acct-1.key'] =
            'orphan-key';
        secrets.values['third_party_connector.github.key'] = 'legacy-key';
        secrets.values['third_party_connector.github.label'] = 'old';
        final ThirdPartyConnectorStore store =
            ThirdPartyConnectorStore(secrets: secrets);
        final ThirdPartyConnection conn =
            await store.connectionFor(thirdPartyDefById('github')!);
        expect(conn.connected, isFalse, reason: name);
        expect(conn.hasStoredResidue, isTrue, reason: name);
        await store.disconnect(thirdPartyDefById('github')!);
        expect(
          secrets.values.keys.where((String k) => k.contains('github')),
          isEmpty,
          reason: name,
        );
        final ThirdPartyConnection after =
            await store.connectionFor(thirdPartyDefById('github')!);
        expect(after.hasStoredResidue, isFalse, reason: name);
      });
    });

    test('List 含非 Map 但有有效账号: 已连接, disconnect 清零', () async {
      final _MemorySecretStore secrets = _MemorySecretStore();
      secrets.values['third_party_connector.github.accounts'] =
          '["x", {"id":"acct-1","label":"a"}, 1]';
      secrets.values['third_party_connector.github.account.acct-1.key'] = 'k1';
      secrets.values['third_party_connector.github.account.acct-9.key'] =
          'orphan';
      final ThirdPartyConnectorStore store =
          ThirdPartyConnectorStore(secrets: secrets);
      final ThirdPartyConnection conn =
          await store.connectionFor(thirdPartyDefById('github')!);
      expect(conn.connected, isTrue);
      expect(conn.accounts.single.accountId, 'acct-1');
      await store.disconnect(thirdPartyDefById('github')!);
      expect(
        secrets.values.keys.where((String k) => k.contains('github')),
        isEmpty,
      );
    });

    test('legacy 单 key 残留: 检测可见, clearStoredResidue 清零', () async {
      // 迁移删除后只剩 legacy 四键 (无索引/无账号): 残留必须
      // 为真 (清理入口可见), 清理后四键清零且不再报残留。
      final _MemorySecretStore secrets = _MemorySecretStore();
      secrets.values['third_party_connector.github.key'] = 'legacy-key';
      secrets.values['third_party_connector.github.label'] = 'old';
      secrets.values['third_party_connector.github.connected_at'] =
          '2026-01-01T00:00:00Z';
      secrets.values['third_party_connector.github.base_url'] =
          'https://example.com';
      final ThirdPartyConnectorStore store =
          ThirdPartyConnectorStore(secrets: secrets);
      final ThirdPartyConnection conn =
          await store.connectionFor(thirdPartyDefById('github')!);
      expect(conn.connected, isFalse);
      expect(conn.hasStoredResidue, isTrue);
      await store.clearStoredResidue(thirdPartyDefById('github')!);
      expect(
        secrets.values.keys.where((String k) => k.contains('github')),
        isEmpty,
      );
      final ThirdPartyConnection after =
          await store.connectionFor(thirdPartyDefById('github')!);
      expect(after.hasStoredResidue, isFalse);
    });

    test('legacy 残留与已连接账号并存: 清理只删 legacy 不动账号', () async {
      final _MemorySecretStore secrets = _MemorySecretStore();
      secrets.values['third_party_connector.github.accounts'] =
          '[{"id":"acct-1","label":"a"}]';
      secrets.values['third_party_connector.github.account.acct-1.key'] =
          'k1';
      secrets.values['third_party_connector.github.key'] = 'legacy-key';
      final ThirdPartyConnectorStore store =
          ThirdPartyConnectorStore(secrets: secrets);
      final ThirdPartyConnection conn =
          await store.connectionFor(thirdPartyDefById('github')!);
      expect(conn.connected, isTrue);
      expect(conn.hasStoredResidue, isTrue);
      await store.clearStoredResidue(thirdPartyDefById('github')!);
      expect(secrets.values['third_party_connector.github.key'], isNull);
      expect(
        secrets.values['third_party_connector.github.account.acct-1.key'],
        'k1',
      );
      final ThirdPartyConnection after =
          await store.connectionFor(thirdPartyDefById('github')!);
      expect(after.connected, isTrue);
      expect(after.hasStoredResidue, isFalse);
    });

    test('已移除六家存量键: listConnections purge 清零', () async {
      // crosswalk + 模型 API 五家目录已删 (#475): 索引/账号密钥/
      // legacy 四键存量必须在 list 时 purge, 不留孤儿密钥。
      const List<String> removed = <String>[
        'crosswalk',
        'openai-api',
        'anthropic-api',
        'grok-api',
        'perplexity-api',
        'gemini',
      ];
      final _MemorySecretStore secrets = _MemorySecretStore();
      for (final String id in removed) {
        secrets.values['third_party_connector.$id.accounts'] =
            '[{"id":"acct-1","label":"a"}]';
        secrets.values['third_party_connector.$id.account.acct-1.key'] =
            'k-$id';
        secrets.values['third_party_connector.$id.account.orphan.key'] =
            'orphan-$id';
        secrets.values['third_party_connector.$id.key'] = 'legacy-$id';
        secrets.values['third_party_connector.$id.label'] = 'old';
        secrets.values['third_party_connector.$id.connected_at'] =
            '2026-01-01T00:00:00Z';
        secrets.values['third_party_connector.$id.base_url'] =
            'https://example.com';
      }
      secrets.values['third_party_connector.github.key'] = 'keep-me';
      final ThirdPartyConnectorStore store =
          ThirdPartyConnectorStore(secrets: secrets);
      await store.listConnections();
      for (final String id in removed) {
        expect(
          secrets.values.keys.where(
            (String k) => k.startsWith('third_party_connector.$id.'),
          ),
          isEmpty,
          reason: id,
        );
      }
      // 目录内家的 legacy 残留不被 purge 误清 (走可见清理入口)。
      expect(secrets.values['third_party_connector.github.key'], 'keep-me');
    });

    test('无任何记录: 无残留, 清理区不显示', () async {
      final ThirdPartyConnectorStore store =
          ThirdPartyConnectorStore(secrets: _MemorySecretStore());
      final ThirdPartyConnection conn =
          await store.connectionFor(thirdPartyDefById('github')!);
      expect(conn.connected, isFalse);
      expect(conn.hasStoredResidue, isFalse);
    });
  });

  group('账号标识解析', () {
    test('GitHub login 字段', () {
      expect(githubAccountLabel(<String, Object>{'login': 'octo'}), 'octo');
      expect(githubAccountLabel(<String, Object>{'id': 1}), isNull);
      expect(githubAccountLabel('nope'), isNull);
    });

    test('Notion / Slack / Google 标识解析', () {
      expect(
        notionAccountLabel(<String, Object>{'name': 'Fleet Bot'}),
        'Fleet Bot',
      );
      expect(
        notionAccountLabel(<String, Object>{
          'bot': <String, Object>{'workspace_name': 'My WS'},
        }),
        'My WS',
      );
      expect(
        slackAccountLabel(<String, Object>{
          'ok': true,
          'team': 'Fleet',
          'user': 'octo',
        }),
        'Fleet · octo',
      );
      expect(
        slackAccountLabel(<String, Object>{'ok': false, 'error': 'x'}),
        isNull,
      );
      expect(
        googleAccountLabel(<String, Object>{'email': 'a@example.com'}),
        'a@example.com',
      );
    });

    test('通讯类标识解析 (Discord/Telegram/WhatsApp/Zoom/Microsoft)', () {
      expect(
        discordAccountLabel(<String, Object>{
          'id': '123456789',
          'username': 'fleetbot',
          'bot': true,
        }),
        'fleetbot',
      );
      // B1: 个人账号形状 (bot:false/缺失) 与 Bearer 前缀一律拒绝。
      expect(
        discordAccountLabel(<String, Object>{
          'id': '123456789',
          'username': 'realperson',
          'bot': false,
        }),
        isNull,
      );
      expect(
        discordAccountLabel(
            <String, Object>{'id': '123456789', 'username': 'realperson'}),
        isNull,
      );
      expect(discordAuthorization('tok'), 'Bot tok');
      expect(discordAuthorization('Bot tok'), 'Bot tok');
      expect(discordAuthorization('bot tok'), 'Bot tok');
      expect(discordAuthorization('Bot bot tok'), 'Bot tok');
      expect(
        () => discordAuthorization('Bot'),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      expect(normalizeBearerToken('Bearer'), '');
      expect(
        () => discordAuthorization('Bearer tok'),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      expect(
        () => discordAuthorization('bearer tok'),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      expect(
        telegramAccountLabel(<String, Object>{
          'ok': true,
          'result': <String, Object>{
            'id': 123456,
            'is_bot': true,
            'username': 'fleet_bot',
          },
        }),
        '@fleet_bot',
      );
      expect(
        telegramAccountLabel(<String, Object>{'ok': false}),
        isNull,
      );
      expect(
        whatsappAccountLabel(
          <String, Object>{
            'id': '1234567890',
            'verified_name': 'Fleet Shop',
            'display_phone_number': '+1 555-0100',
          },
          expectedPhoneNumberId: '1234567890',
        ),
        'Fleet Shop · +1 555-0100',
      );
      // 返回 id 与请求不一致 = 账号错绑, 拒绝。
      expect(
        whatsappAccountLabel(
          <String, Object>{
            'id': '9999999999',
            'display_phone_number': '+1 555-0100',
          },
          expectedPhoneNumberId: '1234567890',
        ),
        isNull,
      );
      expect(
        zoomAccountLabel(
            <String, Object>{'id': 'z1', 'email': 'a@example.com'}),
        'a@example.com',
      );
      // Zoom 只有 id 无 email 应成功, label 回退 id。
      expect(zoomAccountLabel(<String, Object>{'id': 'z1'}), 'z1');
      expect(
        microsoftAccountLabel(<String, Object?>{
          'id': 'u1',
          'mail': null,
          'userPrincipalName': 'a@contoso.com',
          'displayName': 'A',
        }),
        'a@contoso.com',
      );
    });

    test('WhatsApp 复合凭据解析: 数字 ID + 令牌, 格式不对拒绝', () {
      final ({String phoneNumberId, String accessToken})? parsed =
          parseWhatsAppCredential('1234567890:EAA-token');
      expect(parsed!.phoneNumberId, '1234567890');
      expect(parsed.accessToken, 'EAA-token');
      expect(parseWhatsAppCredential('EAA-token'), isNull);
      expect(parseWhatsAppCredential('abc:EAA-token'), isNull);
      expect(parseWhatsAppCredential('1234567890:'), isNull);
      expect(parseWhatsAppCredential(':EAA-token'), isNull);
      expect(
        parseWhatsAppCredential('1234567890:Bearer EAA-token')!.accessToken,
        'EAA-token',
      );
      expect(parseWhatsAppCredential('1234567890:EAA\ntoken'), isNull);
    });
  });

}
