part of 'third_party_connectors_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerThirdPartyConnectorsTestOfficialPart3() {
  group('官方校验 (假 HTTP 层)', () {
    test('Stripe / Supabase / Firebase 标识解析', () {
      expect(
        stripeAccountLabel(<String, Object>{
          'id': 'acct_1',
          'livemode': true,
          'settings': <String, Object>{
            'dashboard': <String, Object>{'display_name': 'My Shop'},
          },
        }),
        'My Shop · live',
      );
      expect(
        stripeAccountLabel(<String, Object>{
          'id': 'acct_2',
          'livemode': false,
          'email': 'a@example.com',
        }),
        'a@example.com · test',
      );
      expect(stripeAccountLabel('nope'), isNull);
      expect(
        supabaseAccountLabel(<Object>[
          <String, Object>{'name': 'prod', 'ref': 'abc'},
          <String, Object>{'name': 'dev', 'ref': 'def'},
        ]),
        'prod 等 2 个项目',
      );
      expect(supabaseAccountLabel(<Object>[]), 'Supabase · 0 个项目');
      expect(supabaseAccountLabel(<String, Object>{}), isNull);
      expect(
        firebaseAccountLabel(<String, Object>{
          'results': <Object>[
            <String, Object>{
              'displayName': 'My App',
              'projectId': 'my-app',
            },
          ],
        }),
        'My App',
      );
      expect(
        firebaseAccountLabel(<String, Object>{'results': <Object>[]}),
        'Firebase · 0 个项目',
      );
    });

    test('Shopify 复合粘贴: 域名校验, 防令牌发去别处', () {
      final ({String domain, String token})? ok =
          parseShopifyCredential('My-Store.myshopify.com|shpat_abc');
      expect(ok?.domain, 'my-store.myshopify.com');
      expect(ok?.token, 'shpat_abc');
      expect(
        parseShopifyCredential('https://my-store.myshopify.com shpat_abc')
            ?.domain,
        'my-store.myshopify.com',
      );
      // 非 myshopify 域名一律拒绝, 不把令牌发给第三方域名。
      expect(parseShopifyCredential('evil.example.com|shpat_abc'), isNull);
      expect(
        parseShopifyCredential('my-store.myshopify.com.evil.com|shpat_abc'),
        isNull,
      );
      expect(parseShopifyCredential('shpat_abc'), isNull);
      expect(parseShopifyCredential('my-store.myshopify.com|'), isNull);
      expect(
        shopifyAccountLabel(
          <String, Object>{
            'shop': <String, Object>{'name': 'My Store'},
          },
          'my-store.myshopify.com',
        ),
        'My Store · my-store.myshopify.com',
      );
    });

    test('PayPal 复合粘贴: 环境必须显式写明', () {
      final ({String environment, String clientId, String secret})? ok =
          parsePayPalCredential('live|client-id|secret');
      expect(ok?.environment, 'live');
      expect(ok?.clientId, 'client-id');
      expect(
        parsePayPalCredential('sandbox|id|sec')?.environment,
        'sandbox',
      );
      // 不写环境不猜, 写错环境不猜。
      expect(parsePayPalCredential('client-id|secret'), isNull);
      expect(parsePayPalCredential('prod|id|sec'), isNull);
      expect(parsePayPalCredential('live|id'), isNull);
      expect(parsePayPalCredential('live|id with space|sec'), isNull);
      expect(
        paypalAccountLabel(
          <String, Object>{'app_id': 'APP-123', 'access_token': 'x'},
          'live',
        ),
        'PayPal live · APP-123',
      );
    });
  });
  test('第 2 批协作标识解析', () {
      expect(
        dropboxAccountLabel(<String, Object>{
          'email': 'a@example.com',
          'name': <String, Object>{'display_name': 'Octo'},
        }),
        'a@example.com',
      );
      expect(
        dropboxAccountLabel(<String, Object>{
          'name': <String, Object>{'display_name': 'Octo'},
        }),
        'Octo',
      );
      expect(
        airtableAccountLabel(<String, Object>{'id': 'usr1'}),
        'usr1',
      );
      expect(
        airtableAccountLabel(
          <String, Object>{'id': 'usr1', 'email': 'a@example.com'},
        ),
        'a@example.com',
      );
      expect(
        jiraAccountLabel(<String, Object>{'displayName': 'Octo'}),
        'Octo',
      );
      expect(
        linearAccountLabel(<String, Object>{
          'data': <String, Object>{
            'viewer': <String, Object>{'email': 'a@example.com'},
          },
        }),
        'a@example.com',
      );
      expect(
        linearAccountLabel(<String, Object>{
          'errors': <Object>[<String, Object>{'message': 'bad key'}],
        }),
        isNull,
      );
      expect(
        asanaAccountLabel(<String, Object>{
          'data': <String, Object>{'name': 'Octo'},
        }),
        'Octo',
      );
      expect(
        trelloAccountLabel(
          <String, Object>{'fullName': 'Octo Cat', 'username': 'octo'},
        ),
        'Octo Cat (@octo)',
      );
      expect(
        gitlabAccountLabel(<String, Object>{'username': 'octo'}),
        'octo',
      );
      expect(
        figmaAccountLabel(<String, Object>{'handle': 'octo'}),
        'octo',
      );
      expect(dropboxAccountLabel('nope'), isNull);
      expect(asanaAccountLabel(<String, Object>{'data': 'nope'}), isNull);
    });

    test('Jira/Trello 整串凭据拆解与主机白名单', () {
      final ({String site, String email, String token})? jira =
          jiraCredentialParts(
        'https://Team-1.atlassian.net/|a@example.com|tok123',
      );
      expect(jira!.site, 'team-1.atlassian.net');
      expect(jira.email, 'a@example.com');
      expect(jira.token, 'tok123');
      // 非 atlassian.net 主机拒绝, 防令牌发去任意主机。
      expect(
        jiraCredentialParts('evil.example.com|a@example.com|tok'),
        isNull,
      );
      expect(
        jiraCredentialParts('team.atlassian.net.evil.com|a@b.co|tok'),
        isNull,
      );
      expect(jiraCredentialParts('team.atlassian.net|tok'), isNull);
      expect(
        jiraCredentialParts('team.atlassian.net|not-email|tok'),
        isNull,
      );
      final ({String apiKey, String token})? trello =
          trelloCredentialParts('key123|tok456');
      expect(trello!.apiKey, 'key123');
      expect(trello.token, 'tok456');
      expect(trelloCredentialParts('onlykey'), isNull);
      expect(trelloCredentialParts('key|'), isNull);
      expect(trelloCredentialParts('a|b|c'), isNull);
  });

  group('第 2 批协作官方校验', () {
    test('各家打官方 whoami 接口, 鉴权头形状正确', () async {
      final Map<String, Object> bodies = <String, Object>{
        'api.dropboxapi.com': <String, Object>{
          'account_id': 'dbid:AAA1',
          'email': 'db@example.com',
        },
        'api.airtable.com': <String, Object>{'id': 'usr1'},
        'team.atlassian.net': <String, Object>{
          'accountId': 'jira-acct-1',
          'displayName': 'Octo',
        },
        'api.linear.app': <String, Object>{
          'data': <String, Object>{
            'viewer': <String, Object>{
              'id': 'lin-viewer-1',
              'email': 'lin@example.com',
            },
          },
        },
        'app.asana.com': <String, Object>{
          'data': <String, Object>{
            'gid': 'asana-gid-1',
            'email': 'as@example.com',
          },
        },
        'api.trello.com': <String, Object>{
          'id': 'trello-id-1',
          'username': 'octo',
        },
        'gitlab.com': <String, Object>{'id': 42, 'username': 'octo'},
        'api.figma.com': <String, Object>{
          'id': 'figma-id-1',
          'email': 'fig@example.com',
        },
      };
      final _RecordingAdapter adapter = _RecordingAdapter(
        (RequestOptions o) =>
            (status: 200, body: bodies[o.uri.host] ?? <String, Object>{}),
      );
      final Dio dio = _dioWith(adapter);
      Future<String?> verify(String id, String key) async =>
          (await verifyThirdPartyKey(thirdPartyDefById(id)!, key, dio: dio))
              .label;

      expect(await verify('dropbox', 'db-tok'), 'db@example.com');
      expect(await verify('airtable', 'pat-tok'), 'usr1');
      expect(
        await verify('jira', 'team.atlassian.net|a@example.com|jira-tok'),
        'Octo · team.atlassian.net',
      );
      expect(await verify('linear', 'lin_api_x'), 'lin@example.com');
      expect(await verify('asana', 'as-tok'), 'as@example.com');
      expect(await verify('trello', 'trello-key|trello-tok'), 'octo');
      expect(await verify('gitlab', 'glpat-x'), 'octo');
      expect(await verify('figma', 'figd_x'), 'fig@example.com');

      final Map<String, RequestOptions> byHost = <String, RequestOptions>{
        for (final RequestOptions r in adapter.requests) r.uri.host: r,
      };
      expect(
        byHost['api.dropboxapi.com']!.uri.path,
        '/2/users/get_current_account',
      );
      expect(
        byHost['api.dropboxapi.com']!.headers['Authorization'],
        'Bearer db-tok',
      );
      expect(byHost['api.airtable.com']!.uri.path, '/v0/meta/whoami');
      expect(
        byHost['team.atlassian.net']!.uri.path,
        '/rest/api/3/myself',
      );
      expect(
        byHost['team.atlassian.net']!.headers['Authorization'],
        'Basic ${base64Encode(utf8.encode('a@example.com:jira-tok'))}',
      );
      // Linear 个人密钥不加 Bearer 前缀。
      expect(
        byHost['api.linear.app']!.headers['Authorization'],
        'lin_api_x',
      );
      expect(byHost['app.asana.com']!.uri.path, '/api/1.0/users/me');
      // Trello 官方只认 key/token 查询参数。
      expect(
        byHost['api.trello.com']!.uri.queryParameters['key'],
        'trello-key',
      );
      expect(
        byHost['api.trello.com']!.uri.queryParameters['token'],
        'trello-tok',
      );
      expect(byHost['gitlab.com']!.uri.path, '/api/v4/user');
      expect(byHost['api.figma.com']!.uri.path, '/v1/me');
      expect(
        byHost['api.figma.com']!.headers['X-Figma-Token'],
        'figd_x',
      );
    });

    test('401 拒绝且报错不带密钥; Linear GraphQL errors 也拒绝', () async {
      final _RecordingAdapter unauthorized = _RecordingAdapter(
        (RequestOptions o) => (status: 401, body: <String, Object>{}),
      );
      await expectLater(
        verifyThirdPartyKey(
          thirdPartyDefById('gitlab')!,
          'glpat-secret',
          dio: _dioWith(unauthorized),
        ),
        throwsA(
          isA<ThirdPartyConnectException>().having(
            (ThirdPartyConnectException e) => e.message,
            'message',
            isNot(contains('glpat-secret')),
          ),
        ),
      );
      final _RecordingAdapter gqlError = _RecordingAdapter(
        (RequestOptions o) => (
          status: 200,
          body: <String, Object>{
            'errors': <Object>[
              <String, Object>{'message': 'Authentication required'},
            ],
          },
        ),
      );
      await expectLater(
        verifyThirdPartyKey(
          thirdPartyDefById('linear')!,
          'lin_api_bad',
          dio: _dioWith(gqlError),
        ),
        throwsA(isA<ThirdPartyConnectException>()),
      );
    });

    test('Jira/Trello 格式不对不发请求; Canva 不能连接不落盘', () async {
      final _RecordingAdapter adapter = _RecordingAdapter(
        (RequestOptions o) => (status: 200, body: <String, Object>{}),
      );
      final Dio dio = _dioWith(adapter);
      await expectLater(
        verifyThirdPartyKey(
          thirdPartyDefById('jira')!,
          'just-a-token',
          dio: dio,
        ),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      await expectLater(
        verifyThirdPartyKey(
          thirdPartyDefById('trello')!,
          'just-a-key',
          dio: dio,
        ),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      expect(adapter.requests, isEmpty);

      final _MemorySecretStore secrets = _MemorySecretStore();
      final ThirdPartyConnectorStore store =
          ThirdPartyConnectorStore(secrets: secrets);
      await expectLater(
        store.connect(thirdPartyDefById('canva')!, 'client-secret-x'),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      expect(secrets.values, isEmpty);
      final List<ThirdPartyConnection> list = await store.listConnections();
      expect(
        list.firstWhere((c) => c.def.id == 'canva').comingSoon,
        isTrue,
      );
    });
  });

}
