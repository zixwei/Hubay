part of 'third_party_connectors_test.dart';

// move-only 拆分: 目录/连接与断开/索引损坏/账号标识解析 (原文件 146-1444 行逐字搬移)。
void _registerCatalogGroups() {
  group('目录', () {
    test('目录: 通讯 6 家 + 第 2/3/4/5/6 批共 47 家, 社交/Canva/Runway/Suno 即将支持', () {
      final Map<String, ThirdPartyConnectorDef> byId =
          <String, ThirdPartyConnectorDef>{
        for (final ThirdPartyConnectorDef def in thirdPartyConnectorCatalog)
          def.id: def,
      };
      expect(byId['github']!.canConnect, isTrue);
      expect(byId['google-workspace']!.canConnect, isTrue);
      expect(byId['notion']!.canConnect, isTrue);
      expect(byId['slack']!.canConnect, isTrue);
      // agent 产品不在连接器目录: Gemini/Antigravity/Manus/Cue 移到
      // Agents 页「可连接的 agent」入口。连接器页只留第三方应用。
      expect(byId.keys.toSet(), <String>{
        'github',
        'google-workspace',
        'gmail',
        'notion',
        'slack',
        'discord',
        'telegram',
        'whatsapp',
        'zoom',
        'microsoft-365',
        'outlook',
        'microsoft-teams',
        'youtube',
        'x',
        'instagram',
        'tiktok',
        'linkedin',
        'reddit',
        // 第 4 批: 数据与支付。
        'postgresql',
        'mongodb',
        'supabase',
        'firebase',
        'stripe',
        'shopify',
        'paypal',
        'dropbox',
        'airtable',
        'jira',
        'linear',
        'asana',
        'trello',
        'gitlab',
        'figma',
        'canva',
        'salesforce',
        'hubspot',
        'vercel',
        'aws',
        'azure',
        'gcp',
        'sentry',
        'runway',
        'elevenlabs',
        'suno',
        'kling',
        'replicate',
        'hugging-face',
      });
      expect(thirdPartyConnectorCatalog.length, 47);
      // 构造级目录扫描 (wuse #317 R1 根治): 每 def 单 id 且
      // 全目录 id 无重复, 通讯 7 + 第 3 批 7 + 第 4 批 7
      // 三批并集逐项在场 (防合并时 def 边界丢失/整批掉队)。
      final List<String> catalogIds = <String>[
        for (final ThirdPartyConnectorDef def in thirdPartyConnectorCatalog)
          def.id,
      ];
      expect(catalogIds.toSet().length, catalogIds.length);
      expect(
        catalogIds.toSet(),
        containsAll(<String>[
          'discord', 'telegram', 'whatsapp', 'zoom',
          'microsoft-365', 'outlook', 'microsoft-teams',
          'salesforce', 'hubspot', 'vercel', 'aws', 'azure',
          'gcp', 'sentry',
          'postgresql', 'mongodb', 'supabase', 'firebase',
          'stripe', 'shopify', 'paypal',
        ]),
      );
      // 通讯类第 1 批: 全部官方路真连, 无即将支持占位;
      for (final String id in <String>[
        'discord',
        'telegram',
        'whatsapp',
        'zoom',
        'microsoft-365',
        'outlook',
        'microsoft-teams',
      ]) {
        expect(byId[id]!.canConnect, isTrue, reason: id);
        expect(byId[id]!.logoAsset, isNotNull, reason: id);
        expect(byId[id]!.keyHelp, contains('加密存入云端 Hub 密钥库'), reason: id);
      }
      expect(byId['discord']!.keyHelp, contains('discord.com/developers'));
      expect(byId['discord']!.keyHelp, contains('不要粘贴个人账号 token'));
      expect(byId['telegram']!.keyHelp, contains('@BotFather'));
      expect(byId['telegram']!.keyHelp, contains('连的是 Bot 不是个人账号'));
      expect(byId['whatsapp']!.keyHelp, contains('Meta 官方 WhatsApp Cloud API'));
      expect(byId['whatsapp']!.keyHelp, contains('不是个人 WhatsApp'));
      expect(
        byId['whatsapp']!.keyHint,
        'phone_number_id:access_token',
      );
      expect(byId['zoom']!.keyHelp, contains('marketplace.zoom.us'));
      expect(byId['zoom']!.keyHelp, contains('user:read:admin'));
      expect(byId['zoom']!.keyHelp, contains('user:read:user'));
      expect(byId['microsoft-365']!.keyHelp, contains('User.Read'));
      // B3: 探针只证明 Mail.ReadBasic, 文案不宣称能读正文。
      expect(byId['outlook']!.keyHint, contains('Mail.ReadBasic'));
      expect(byId['outlook']!.keyHelp, contains('Mail.ReadBasic'));
      expect(byId['outlook']!.keyHelp, contains('不证明能读邮件正文'));
      expect(byId['microsoft-teams']!.keyHelp, contains('Team.ReadBasic.All'));
      expect(byId['microsoft-teams']!.keyHelp, contains('工作/学校账号'));
      // YouTube 复用 Google 官方 OAuth 只读登录。
      expect(byId['youtube']!.canConnect, isTrue);
      expect(byId['youtube']!.googleSignIn, isTrue);
      expect(byId['youtube']!.googleScope, contains('youtube.readonly'));
      expect(byId['youtube']!.googleScope, isNot(contains('gmail')));
      // 社交无官方自带密钥直连路: comingSoon + 官方 OAuth 标注。
      for (final String id in <String>[
        'x',
        'instagram',
        'tiktok',
        'linkedin',
        'reddit',
      ]) {
        expect(byId[id]!.canConnect, isFalse, reason: id);
        expect(byId[id]!.authKind, ThirdPartyAuthKind.comingSoon, reason: id);
        expect(byId[id]!.description, contains('官方 OAuth'), reason: id);
        expect(byId[id]!.keyHelp, contains('不接受粘贴账号密码'), reason: id);
        expect(byId[id]!.logoAsset, isNotNull, reason: id);
      }
      for (final String id in <String>[
        'postgresql',
        'mongodb',
        'supabase',
        'firebase',
        'stripe',
        'shopify',
        'paypal',
      ]) {
        expect(byId[id]!.canConnect, isTrue, reason: id);
        expect(byId[id]!.logoAsset, isNotNull, reason: id);
        expect(byId[id]!.keyHelp, contains('加密存入云端 Hub 密钥库'), reason: id);
        expect(byId[id]!.keyHelp, contains('只做连接与账号状态'), reason: id);
      }
      expect(byId['stripe']!.keyHelp, contains('rk_'));
      expect(byId['shopify']!.keyHelp, contains('myshopify.com|shpat_'));
      expect(byId['paypal']!.keyHelp, contains('live|'));
      expect(byId['supabase']!.keyHelp, contains('sbp_'));
      expect(byId['mongodb']!.keyHelp, contains('mongodb+srv:// 暂不支持'));
      // 第 2 批协作: 官方 API + 自带令牌可真连; Canva 官方只走
      // OAuth 且需注册应用, 无个人密钥路, 标即将支持不收密钥。
      for (final String id in <String>[
        'dropbox',
        'airtable',
        'jira',
        'linear',
        'asana',
        'trello',
        'gitlab',
        'figma',
      ]) {
        expect(byId[id]!.canConnect, isTrue, reason: id);
        expect(byId[id]!.logoAsset, isNotNull, reason: id);
        expect(byId[id]!.keyHelp, contains('加密存入云端 Hub 密钥库'), reason: id);
      }
      expect(byId['canva']!.canConnect, isFalse);
      expect(byId['canva']!.authKind, ThirdPartyAuthKind.comingSoon);
      expect(byId['canva']!.logoAsset, isNotNull);
      expect(byId['canva']!.keyHelp, contains('OAuth'));
      expect(byId['canva']!.keyHelp, contains('client secret'));
      // 第 3 批 CRM/云/DevOps: 官方 API 可真连, 无官方合规
      for (final String id in <String>[
        'salesforce',
        'hubspot',
        'vercel',
        'aws',
        'azure',
        'gcp',
        'sentry',
      ]) {
        expect(byId[id]!.canConnect, isTrue, reason: id);
        expect(byId[id]!.logoAsset, isNotNull, reason: id);
        expect(byId[id]!.keyHelp, contains('加密存入云端 Hub 密钥库'), reason: id);
      }
      expect(byId['gcp']!.keyHelp, contains('不要粘贴服务账号 JSON'));
      expect(byId['aws']!.keyHelp, contains('access_key_id'));
      expect(byId['azure']!.keyHelp, contains('subscription_id'));
      expect(byId['salesforce']!.keyHelp, contains('instance_url'));
      // 第 5 批 AI 媒体: 四家官方 API 可真连; Suno 无官方公开
      // API 占位, Runway 官方无稳定账号 id 占位 (额度不当身份)。
      for (final String id in <String>[
        'elevenlabs',
        'kling',
        'replicate',
        'hugging-face',
      ]) {
        expect(byId[id]!.canConnect, isTrue, reason: id);
        expect(byId[id]!.keyHelp, contains('加密存入云端 Hub 密钥库'), reason: id);
        expect(byId[id]!.logoAsset, isNotNull, reason: id);
      }
      expect(byId['runway']!.canConnect, isFalse);
      expect(byId['runway']!.authKind, ThirdPartyAuthKind.comingSoon);
      expect(byId['runway']!.logoAsset, isNotNull);
      expect(byId['runway']!.keyHelp, contains('稳定账号标识'));
      expect(byId['suno']!.canConnect, isFalse);
      expect(byId['suno']!.authKind, ThirdPartyAuthKind.comingSoon);
      expect(byId['suno']!.logoAsset, isNotNull);
      expect(byId['suno']!.keyHelp, contains('platform.suno.com'));
      expect(byId['suno']!.keyHelp, contains('不接非官方逆向接口'));
      expect(byId['kling']!.keyHint, 'AccessKey:SecretKey');
      expect(byId['dropbox']!.keyHelp, contains('developers/apps'));
      expect(byId['airtable']!.keyHelp, contains('create/tokens'));
      expect(byId['jira']!.keyHelp, contains('atlassian.net|'));
      expect(byId['linear']!.keyHelp, contains('Security & access'));
      expect(byId['asana']!.keyHelp, contains('Manage Developer Apps'));
      expect(byId['trello']!.keyHelp, contains('API Key|Token'));
      expect(byId['gitlab']!.keyHelp, contains('personal_access_tokens'));
      expect(byId['figma']!.keyHelp, contains('Personal access tokens'));
      // Gmail: 网页 OAuth 一键登录 + 官方 logo + 只读明示。
      expect(byId['gmail']!.googleSignIn, isTrue);
      expect(byId['gmail']!.googleScope, contains('gmail.readonly'));
      expect(byId['gmail']!.googleScope, isNot(contains('drive')));
      expect(byId['gmail']!.logoAsset, 'assets/connectors/logo-gmail.png');
      expect(byId['gmail']!.keyHelp, contains('只申请 Gmail 只读'));
      expect(byId['gmail']!.keyHelp, contains('agent 还不能经 Hubay 读邮件'));
      for (final String agentId in <String>[
        'gemini',
        'antigravity',
        'manus',
        'cue',
      ]) {
        expect(byId.containsKey(agentId), isFalse, reason: agentId);
        expect(connectableAgentById(agentId), isNotNull, reason: agentId);
      }
      expect(byId['youtube']!.labelIsIdentity, isFalse);
      expect(byId['google-workspace']!.canConnect, isTrue);
      expect(byId['notion']!.canConnect, isTrue);
      expect(byId['slack']!.canConnect, isTrue);
      expect(byId['notion']!.keyHelp, contains('my-integrations'));
      expect(byId['slack']!.keyHelp, contains('api.slack.com/apps'));
      expect(byId['google-workspace']!.keyHelp, contains('OAuth'));
    });
  });

  test('已移除连接器的本机残留密钥被清理', () async {
    final _MemorySecretStore secrets = _MemorySecretStore();
    secrets.values['third_party_connector.magpie.accounts'] =
        '[{"id":"acct-1","label":"3 个模型"}]';
    secrets.values['third_party_connector.magpie.account.acct-1.key'] = 'k1';
    secrets.values['third_party_connector.magpie.key'] = 'legacy-k';
    secrets.values['third_party_connector.magpie.base_url'] =
        'http://127.0.0.1:8321';
    final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
      secrets: secrets,
    );
    final List<ThirdPartyConnection> list = await store.listConnections();
    expect(list.map((c) => c.def.id), isNot(contains('magpie')));
    expect(
      secrets.values.keys.where((k) => k.contains('magpie')),
      isEmpty,
    );
  });

  test('已移除连接器索引损坏时孤儿密钥也被清理', () async {
    final _MemorySecretStore secrets = _MemorySecretStore();
    secrets.values['third_party_connector.magpie.accounts'] = '[{"id":';
    secrets.values['third_party_connector.magpie.account.acct-1.key'] = 'k1';
    final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
      secrets: secrets,
    );
    await store.listConnections();
    expect(
      secrets.values.keys.where((k) => k.contains('magpie')),
      isEmpty,
    );
  });

  group('连接与断开', () {
    test('校验通过才落盘, 状态可见, 断开删密钥', () async {
      final _MemorySecretStore secrets = _MemorySecretStore();
      final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
        secrets: secrets,
        verifier: (ThirdPartyConnectorDef def, String key) async =>
            ThirdPartyVerifiedIdentity(
              label: def.id == 'slack' ? 'fleet-room' : null,
            ),
      );
      final ThirdPartyConnectorDef slack = thirdPartyDefById('slack')!;

      List<ThirdPartyConnection> list = await store.listConnections();
      expect(
        list.firstWhere((c) => c.def.id == 'slack').connected,
        isFalse,
      );

      final ThirdPartyConnection connected = await store.connect(
        slack,
        '  test-key-123  ',
      );
      expect(connected.connected, isTrue);
      expect(connected.accountLabel, 'fleet-room');
      expect(await store.readKey('slack'), 'test-key-123');

      list = await store.listConnections();
      final ThirdPartyConnection shown = list.firstWhere(
        (c) => c.def.id == 'slack',
      );
      expect(shown.connected, isTrue);
      expect(shown.accountLabel, 'fleet-room');
      expect(shown.connectedAt, isNotNull);

      await store.disconnect(slack);
      expect(await store.readKey('slack'), isNull);
      expect(
        secrets.values.keys.where((k) => k.contains('slack')),
        isEmpty,
      );
      list = await store.listConnections();
      expect(
        list.firstWhere((c) => c.def.id == 'slack').connected,
        isFalse,
      );
    });

    test('校验失败不保存密钥, 报错不带密钥', () async {
      final _MemorySecretStore secrets = _MemorySecretStore();
      final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
        secrets: secrets,
        verifier: (ThirdPartyConnectorDef def, String key) async {
          throw const ThirdPartyConnectException('Slack 拒绝了这个密钥');
        },
      );
      await expectLater(
        store.connect(thirdPartyDefById('slack')!, 'secret-xyz'),
        throwsA(
          isA<ThirdPartyConnectException>().having(
            (ThirdPartyConnectException e) => e.message,
            'message',
            isNot(contains('secret-xyz')),
          ),
        ),
      );
      expect(secrets.values, isEmpty);
    });

    test('空密钥拒绝连接', () async {
      final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
        secrets: _MemorySecretStore(),
        verifier: (ThirdPartyConnectorDef def, String key) async =>
            const ThirdPartyVerifiedIdentity(),
      );
      await expectLater(
        store.connect(thirdPartyDefById('github')!, '   '),
        throwsA(isA<ThirdPartyConnectException>()),
      );
    });

    test('同一连接器多账号: 第二个不覆盖第一个, 独立断开', () async {
      final _MemorySecretStore secrets = _MemorySecretStore();
      final Map<String, String> labels = <String, String>{
        'key-a': 'octo-a',
        'key-b': 'octo-b',
        'key-a2': 'octo-a',
      };
      final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
        secrets: secrets,
        verifier: (ThirdPartyConnectorDef def, String key) async =>
            ThirdPartyVerifiedIdentity(label: labels[key]),
      );
      final ThirdPartyConnectorDef github = thirdPartyDefById('github')!;
      await store.connect(github, 'key-a');
      ThirdPartyConnection conn = await store.connect(github, 'key-b');
      expect(conn.accounts.length, 2);
      expect(
        conn.accounts.map((a) => a.accountLabel),
        containsAll(<String>['octo-a', 'octo-b']),
      );
      final String idA =
          conn.accounts.firstWhere((a) => a.accountLabel == 'octo-a').accountId;
      final String idB =
          conn.accounts.firstWhere((a) => a.accountLabel == 'octo-b').accountId;
      expect(await store.readKey('github', accountId: idA), 'key-a');
      expect(await store.readKey('github', accountId: idB), 'key-b');

      // 同一账号重连只更新自己的密钥, 不新增条目。
      conn = await store.connect(github, 'key-a2');
      expect(conn.accounts.length, 2);
      expect(await store.readKey('github', accountId: idA), 'key-a2');
      expect(await store.readKey('github', accountId: idB), 'key-b');

      // 独立断开一个, 另一个还在。
      await store.disconnectAccount(github, idA);
      final List<ThirdPartyConnection> list = await store.listConnections();
      final ThirdPartyConnection shown =
          list.firstWhere((c) => c.def.id == 'github');
      expect(shown.accounts.single.accountLabel, 'octo-b');
      expect(await store.readKey('github', accountId: idA), isNull);
      expect(await store.readKey('github'), 'key-b');
    });

    test('旧单账号记录不再迁移: 不展示, 新连只建新账号, 断开清旧键', () async {
      final _MemorySecretStore secrets = _MemorySecretStore();
      secrets.values['third_party_connector.github.key'] = 'legacy-key';
      secrets.values['third_party_connector.github.label'] = 'old-octo';
      secrets.values['third_party_connector.github.connected_at'] =
          DateTime.now().toIso8601String();
      final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
        secrets: secrets,
        verifier: (ThirdPartyConnectorDef def, String key) async =>
            const ThirdPartyVerifiedIdentity(label: 'new-octo'),
      );
      List<ThirdPartyConnection> list = await store.listConnections();
      expect(
        list.firstWhere((c) => c.def.id == 'github').accounts,
        isEmpty,
      );
      expect(await store.readKey('github'), isNull);
      final ThirdPartyConnection conn =
          await store.connect(thirdPartyDefById('github')!, 'new-key');
      expect(conn.accounts.length, 1);
      expect(conn.accounts.single.accountLabel, 'new-octo');
      expect(await store.readKey('github'), 'new-key');
      await store.disconnect(thirdPartyDefById('github')!);
      expect(
        secrets.values.keys.where((k) => k.contains('github')),
        isEmpty,
      );
      list = await store.listConnections();
      expect(
        list.firstWhere((c) => c.def.id == 'github').accounts,
        isEmpty,
      );
    });
  });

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
