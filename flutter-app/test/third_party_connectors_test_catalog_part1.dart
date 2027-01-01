part of 'third_party_connectors_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerThirdPartyConnectorsTestCatalogPart1() {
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

}
