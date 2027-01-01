part of 'third_party_connectors_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerThirdPartyConnectorsTestBatchesPart3() {
  group('第 5 批 B0/B2 回归 (wuse FAIL)', () {
    // 用真实 payload 派生展示+稳定 id, 不用合成 label。
    ThirdPartyVerifiedIdentity eleven(String userId, String tier) {
      final Map<String, Object> payload = <String, Object>{
        'user_id': userId,
        'subscription': <String, Object>{'tier': tier},
        'xi_api_key': 'sk-should-not-show',
      };
      return ThirdPartyVerifiedIdentity(
        label: elevenLabsAccountLabel(payload),
        stableId: elevenLabsStableId(payload),
      );
    }

  });
  testWidgets('第三方连接区: 连接后可再连接一个账号, 独立断开', (WidgetTester tester) async {
    final _MemorySecretStore secrets = _MemorySecretStore();
    int githubSeq = 0;
    final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
      secrets: secrets,
      verifier: (ThirdPartyConnectorDef def, String key) async =>
          ThirdPartyVerifiedIdentity(
            label: def.id == 'github' ? 'octo-user-${++githubSeq}' : null,
          ),
    );
    await tester.pumpWidget(
      ProviderScope(
        overrides: <Override>[
          thirdPartyConnectorStoreProvider.overrideWithValue(store),
          customConnectorStoreProvider.overrideWithValue(
            CustomConnectorStore(secrets: _MemorySecretStore()),
          ),
        ],
        child: const MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(child: ThirdPartyConnectorsSection()),
          ),
        ),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));

    expect(find.text('第三方连接'), findsOneWidget);
    // 横排分类标签 (2026-12-22): 全部 + 七类带计数。
    expect(find.textContaining('全部 ('), findsOneWidget);
    for (final String label in <String>[
      '通讯 (', '办公协作 (', '开发与云 (', '数据与支付 (', 'AI (', '社交与内容 (', '设计 (',
    ]) {
      expect(find.textContaining(label), findsOneWidget, reason: label);
    }
    // 默认热门 5 (已连接优先, 其次预置目录序): 前五家在, 第六家不在。
    expect(find.text('热门连接器'), findsOneWidget);
    expect(find.text('GitHub'), findsOneWidget);
    expect(find.text('Google Workspace'), findsOneWidget);
    expect(find.text('Gmail'), findsOneWidget);
    expect(find.text('Notion'), findsOneWidget);
    expect(find.text('Slack'), findsOneWidget);
    expect(find.text('Discord'), findsNothing);
    expect(find.text('Gemini'), findsNothing);
    expect(find.text('已连接'), findsNothing);
    // 点分类只显该类。
    await tester.tap(find.textContaining('通讯 ('));
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.text('Slack'), findsOneWidget);
    expect(find.text('GitHub'), findsNothing);
    // 点全部恢复热门 5。
    await tester.tap(find.textContaining('全部 ('));
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.text('GitHub'), findsOneWidget);

    // 连 GitHub: 热门 5 里按卡片定位它的连接按钮。
    final Finder githubCard = find.ancestor(
      of: find.text('GitHub'),
      matching: find.byType(Card),
    );
    await tester.ensureVisible(githubCard);
    await tester.pump();
    await tester.tap(
      find.descendant(
        of: githubCard,
        matching: find.widgetWithText(FilledButton, '连接'),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('连接 GitHub'), findsOneWidget);
    await tester.enterText(find.byType(TextFormField), 'ghp-test-token');
    await tester.tap(find.text('校验并连接'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(find.textContaining('octo-user-1'), findsOneWidget);
    // "已连接"只在卡片头出现一次, 账号行不重复 (主人 2026-12-13)。
    expect(find.text('已连接'), findsOneWidget);
    // 密钥不回显在页面上。
    expect(find.textContaining('ghp-test-token'), findsNothing);
    expect(await store.readKey('github'), 'ghp-test-token');

    // 再连接一个 GitHub 账号, 不覆盖第一个。
    await tester.tap(find.widgetWithText(OutlinedButton, '再连接一个').first);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('再连接一个 GitHub 账号'), findsOneWidget);
    await tester.enterText(find.byType(TextFormField), 'ghp-second-token');
    await tester.tap(find.text('校验并连接'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.textContaining('octo-user-1'), findsOneWidget);
    expect(find.textContaining('octo-user-2'), findsOneWidget);
    expect(find.text('已连接 2 个账号'), findsOneWidget);
    expect(find.text('已连接'), findsNothing);

    // 独立断开第一个账号, 第二个还在。
    await tester.tap(find.widgetWithText(OutlinedButton, '断开').first);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.widgetWithText(FilledButton, '断开'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.textContaining('octo-user-1'), findsNothing);
    expect(find.textContaining('octo-user-2'), findsOneWidget);
    expect(await store.readKey('github'), 'ghp-second-token');
  });

  group('官方 logo 与自定义连接器', () {
    test('47 家全有官方 logo 且在资产目录 (2026-12-22 补齐)', () {
      // 47 家官方 logo 全覆盖, 资产必是连接器目录下官方文件,
      // 来源见 assets/connectors/SOURCES.md。
      for (final ThirdPartyConnectorDef def in thirdPartyConnectorCatalog) {
        if (def.logoAsset != null) {
          expect(
            def.logoAsset,
            startsWith('assets/connectors/'),
            reason: def.id,
          );
        }
      }
      for (final String id in <String>[
        'github',
        'google-workspace',
        'gmail',
        'notion',
        'slack',
      ]) {
        expect(thirdPartyDefById(id)!.logoAsset, isNotNull, reason: id);
      }
      // 全目录 47 家 logoAsset 逐个钉死: 丢图或换图都不能滑过。
      const Map<String, String?> pinnedLogos = <String, String?>{
        'github': 'assets/connectors/logo-github.png',
        'google-workspace': 'assets/connectors/logo-google-workspace.png',
        'gmail': 'assets/connectors/logo-gmail.png',
        'notion': 'assets/connectors/logo-notion.png',
        'slack': 'assets/connectors/logo-slack.png',
        'dropbox': 'assets/connectors/logo-dropbox.png',
        'airtable': 'assets/connectors/logo-airtable.png',
        'jira': 'assets/connectors/logo-jira.png',
        'linear': 'assets/connectors/logo-linear.png',
        'asana': 'assets/connectors/logo-asana.png',
        'trello': 'assets/connectors/logo-trello.png',
        'gitlab': 'assets/connectors/logo-gitlab.png',
        'figma': 'assets/connectors/logo-figma.png',
        'canva': 'assets/connectors/logo-canva.png',
        'salesforce': 'assets/connectors/logo-salesforce.png',
        'hubspot': 'assets/connectors/logo-hubspot.png',
        'vercel': 'assets/connectors/logo-vercel.png',
        'aws': 'assets/connectors/logo-aws.png',
        'azure': 'assets/connectors/logo-azure.png',
        'gcp': 'assets/connectors/logo-gcp.png',
        'sentry': 'assets/connectors/logo-sentry.png',
        'runway': 'assets/connectors/logo-runway.png',
        'elevenlabs': 'assets/connectors/logo-elevenlabs.png',
        'suno': 'assets/connectors/logo-suno.png',
        'kling': 'assets/connectors/logo-kling.png',
        'replicate': 'assets/connectors/logo-replicate.png',
        'hugging-face': 'assets/connectors/logo-hugging-face.png',
        'youtube': 'assets/connectors/logo-youtube.png',
        'x': 'assets/connectors/logo-x.png',
        'instagram': 'assets/connectors/logo-instagram.png',
        'tiktok': 'assets/connectors/logo-tiktok.png',
        'linkedin': 'assets/connectors/logo-linkedin.png',
        'reddit': 'assets/connectors/logo-reddit.png',
        'postgresql': 'assets/connectors/logo-postgresql.png',
        'mongodb': 'assets/connectors/logo-mongodb.png',
        'supabase': 'assets/connectors/logo-supabase.png',
        'firebase': 'assets/connectors/logo-firebase.png',
        'stripe': 'assets/connectors/logo-stripe.png',
        'shopify': 'assets/connectors/logo-shopify.png',
        'paypal': 'assets/connectors/logo-paypal.png',
        'discord': 'assets/connectors/logo-discord.png',
        'telegram': 'assets/connectors/logo-telegram.png',
        'whatsapp': 'assets/connectors/logo-whatsapp.png',
        'zoom': 'assets/connectors/logo-zoom.png',
        'microsoft-365': 'assets/connectors/logo-microsoft-365.png',
        'outlook': 'assets/connectors/logo-outlook.png',
        'microsoft-teams': 'assets/connectors/logo-microsoft-teams.png',
      };
      expect(pinnedLogos.length, 47);
      expect(
        <String, String?>{
          for (final ThirdPartyConnectorDef def in thirdPartyConnectorCatalog)
            def.id: def.logoAsset,
        },
        pinnedLogos,
      );
    });

    test('分类分组: 47 家每家一类, 七类计数守恒', () {
      final Map<ThirdPartyCategory, int> counts =
          <ThirdPartyCategory, int>{};
      for (final ThirdPartyConnectorDef def in thirdPartyConnectorCatalog) {
        counts[def.category] = (counts[def.category] ?? 0) + 1;
      }
      expect(counts, <ThirdPartyCategory, int>{
        ThirdPartyCategory.communication: 6,
        ThirdPartyCategory.office: 13,
        ThirdPartyCategory.development: 8,
        ThirdPartyCategory.dataPayment: 6,
        ThirdPartyCategory.ai: 6,
        ThirdPartyCategory.social: 6,
        ThirdPartyCategory.design: 2,
      });
      expect(
        counts.values.fold<int>(0, (int a, int b) => a + b),
        thirdPartyConnectorCatalog.length,
      );
      // 代表家分类钉死, 防随手挪类。
      expect(thirdPartyDefById('discord')!.category,
          ThirdPartyCategory.communication);
      expect(thirdPartyDefById('github')!.category,
          ThirdPartyCategory.development);
      expect(thirdPartyDefById('stripe')!.category,
          ThirdPartyCategory.dataPayment);
      expect(thirdPartyDefById('elevenlabs')!.category,
          ThirdPartyCategory.ai);
      expect(thirdPartyDefById('youtube')!.category,
          ThirdPartyCategory.social);
      expect(thirdPartyDefById('figma')!.category,
          ThirdPartyCategory.design);
      expect(thirdPartyDefById('notion')!.category,
          ThirdPartyCategory.office);
    });

    test('自定义连接器新建/连接/断开/删除, 密钥只存本机', () async {
      final _MemorySecretStore secrets = _MemorySecretStore();
      final CustomConnectorStore store = CustomConnectorStore(
        secrets: secrets,
      );
      final CustomConnector added = await store.add(
        name: '我的服务',
        description: '测试',
        baseUrl: 'https://api.example.com',
        key: 'custom-key-1',
      );
      expect(added.connected, isTrue);
      List<CustomConnector> list = await store.list();
      expect(list.single.name, '我的服务');
      expect(list.single.connected, isTrue);
      expect(await store.readKey(added.id), 'custom-key-1');

      await store.disconnect(added.id);
      list = await store.list();
      expect(list.single.connected, isFalse);
      expect(await store.readKey(added.id), isNull);

      await store.connect(added.id, 'custom-key-2', accountLabel: '工作账号');
      expect((await store.list()).single.connected, isTrue);
      // 再连接一个账号, 两条独立。
      await store.connect(added.id, 'custom-key-3', accountLabel: '个人账号');
      List<CustomConnector> multi = await store.list();
      expect(multi.single.accounts.length, 2);
      expect(
        multi.single.accounts.map((a) => a.accountLabel),
        containsAll(<String>['工作账号', '个人账号']),
      );
      final String firstId = multi.single.accounts.first.accountId;
      await store.disconnect(added.id, accountId: firstId);
      multi = await store.list();
      expect(multi.single.accounts.single.accountLabel, '个人账号');
      expect(await store.readKey(added.id), 'custom-key-3');

      await store.delete(added.id);
      expect(await store.list(), isEmpty);
      expect(await store.readKey(added.id), isNull);
    });

    test('自定义连接器名称必填, 图标过大拒绝', () async {
      final CustomConnectorStore store = CustomConnectorStore(
        secrets: _MemorySecretStore(),
      );
      expect(
        () => store.add(name: '  '),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      expect(
        () => store.add(
          name: 'x',
          iconBase64: 'a' * (CustomConnectorStore.maxIconBase64Length + 1),
        ),
        throwsA(isA<ThirdPartyConnectException>()),
      );
    });
  });

}
