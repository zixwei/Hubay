part of 'third_party_connectors_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerThirdPartyConnectorsTestMatrixPart2() {
  group('第 3 批 CRM/云/DevOps 稳定 id 门禁 (F4 变体矩阵)', () {
    const String sfKey = '{"instance_url":"https://acme.my.salesforce.com",'
        '"access_token":"sf-token"}';
    const String awsKey =
        '{"access_key_id":"AKIAEXAMPLE","secret_access_key":"aws-secret",'
        '"region":"cn-north-1"}';
    const String azureKey =
        '{"tenant_id":"11111111-2222-3333-4444-555555555555",'
        '"client_id":"client-1","client_secret":"azure-secret",'
        '"subscription_id":"aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"}';
    const String azureKey2 =
        '{"tenant_id":"11111111-2222-3333-4444-555555555555",'
        '"client_id":"client-1","client_secret":"azure-secret-2",'
        '"subscription_id":"bbbbbbbb-cccc-dddd-eeee-ffffffffffff"}';
    const String awsXml = '<GetCallerIdentityResponse><GetCallerIdentityResult>'
        '<Arn>arn:aws:iam::123456789012:user/octo</Arn>'
        '<Account>123456789012</Account>'
        '</GetCallerIdentityResult></GetCallerIdentityResponse>';

    // 合法形状 / 展示 label / 稳定 id / 凭据, 七家一张表。
    final Map<
        String,
        ({
          String key,
          Object? body,
          String label,
          String stableId,
        })> legal = <String,
        ({
      String key,
      Object? body,
      String label,
      String stableId,
    })>{
      'salesforce': (
        key: sfKey,
        body: <String, Object>{
          'organization_id': '00Dxx0000001gE',
          'email': 'a@example.com',
          'sub': 'https://login.salesforce.com/id/00Dxx0000001gE/005xx000001',
        },
        label: 'a@example.com',
        stableId: 'salesforce:org:00Dxx0000001gE',
      ),
      'hubspot': (
        key: 'pat-test',
        body: <String, Object>{'portalId': 12345},
        label: 'Portal 12345',
        stableId: 'hubspot:portal:12345',
      ),
      'vercel': (
        key: 'vercel-token',
        body: <String, Object>{
          'user': <String, Object>{
            'id': 'user_123',
            'username': 'octo',
            'email': 'o@example.com',
          },
        },
        label: 'octo',
        stableId: 'vercel:user:user_123',
      ),
      'aws': (
        key: awsKey,
        body: awsXml,
        label: 'arn:aws:iam::123456789012:user/octo',
        stableId: 'aws:account:123456789012',
      ),
      'azure': (
        key: azureKey,
        body: <String, Object>{
          'id': '/subscriptions/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
          'subscriptionId': 'AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE',
          'tenantId': '11111111-2222-3333-4444-555555555555',
          'displayName': 'Sub A',
        },
        label: 'Sub A',
        stableId: 'azure:11111111-2222-3333-4444-555555555555|'
            'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
      ),
      'gcp': (
        key: 'gcp-token',
        body: <String, Object>{
          'projects': <Object>[
            <String, Object>{
              'projectId': 'my-project-1',
              'name': 'My Project',
            },
          ],
        },
        label: 'My Project',
        stableId: 'gcp:project:my-project-1',
      ),
      'sentry': (
        key: 'sentry-token',
        body: <Object>[
          <String, Object>{
            'id': '42',
            'slug': 'Fleet-Org',
            'name': 'Fleet Org'
          },
        ],
        label: 'Fleet Org',
        stableId: 'sentry:org-id:42',
      ),
    };

    _RawAdapter adapterFor(String id, Object? body, {int status = 200}) {
      return _RawAdapter((RequestOptions o) {
        if (o.uri.host == 'login.microsoftonline.com') {
          return (
            status: 200,
            body: jsonEncode(<String, Object>{
              'access_token': 'azure-access-token',
              'token_type': 'Bearer',
            }),
            contentType: Headers.jsonContentType,
          );
        }
        if (id == 'aws') {
          return (
            status: status,
            body: body is String ? body : jsonEncode(body),
            contentType: 'text/xml',
          );
        }
        return (
          status: status,
          body: body is String ? body : jsonEncode(body),
          contentType: Headers.jsonContentType,
        );
      });
    }

    ThirdPartyConnectorStore storeFor(
      _MemorySecretStore secrets,
      _RawAdapter adapter,
    ) {
      final Dio dio = _dioWith(adapter);
      return ThirdPartyConnectorStore(
        secrets: secrets,
        verifier: (ThirdPartyConnectorDef def, String key) =>
            verifyThirdPartyKey(def, key, dio: dio),
      );
    }

    test('同稳定 id 改名重连不重复, 同名异账号不覆盖 (七家)', () async {
      // 第二账号形状: label 与第一账号相同, 稳定 id 不同。
      final Map<String, ({String key, Object? body, String stableId})> second =
          <String, ({String key, Object? body, String stableId})>{
        'salesforce': (
          key: sfKey,
          body: <String, Object>{
            'organization_id': '00Dyy0000002hF',
            'email': 'a@example.com',
          },
          stableId: 'salesforce:org:00Dyy0000002hF',
        ),
        'hubspot': (
          key: 'pat-test-2',
          body: <String, Object>{'portalId': '67890'},
          stableId: 'hubspot:portal:67890',
        ),
        'vercel': (
          key: 'vercel-token-2',
          body: <String, Object>{
            'user': <String, Object>{'id': 'user_456', 'username': 'octo'},
          },
          stableId: 'vercel:user:user_456',
        ),
        'aws': (
          key: awsKey,
          body: '<GetCallerIdentityResponse><GetCallerIdentityResult>'
              '<Arn>arn:aws:iam::210987654321:user/octo</Arn>'
              '<Account>210987654321</Account>'
              '</GetCallerIdentityResult></GetCallerIdentityResponse>',
          stableId: 'aws:account:210987654321',
        ),
        'azure': (
          key: azureKey2,
          body: <String, Object>{
            'subscriptionId': 'bbbbbbbb-cccc-dddd-eeee-ffffffffffff',
            'tenantId': '11111111-2222-3333-4444-555555555555',
            'displayName': 'Sub A',
          },
          stableId: 'azure:11111111-2222-3333-4444-555555555555|'
              'bbbbbbbb-cccc-dddd-eeee-ffffffffffff',
        ),
        'gcp': (
          key: 'gcp-token-2',
          body: <String, Object>{
            'projects': <Object>[
              <String, Object>{
                'projectId': 'other-project-2',
                'name': 'My Project',
              },
            ],
          },
          stableId: 'gcp:project:other-project-2',
        ),
        'sentry': (
          key: 'sentry-token-2',
          body: <Object>[
            <String, Object>{
              'id': '43',
              'slug': 'other-org',
              'name': 'Fleet Org'
            },
          ],
          stableId: 'sentry:org-id:43',
        ),
      };
      for (final String id in legal.keys) {
        final _MemorySecretStore secrets = _MemorySecretStore();
        final List<Object?> bodies = <Object?>[
          legal[id]!.body,
          second[id]!.body,
          legal[id]!.body,
        ];
        int seq = 0;
        final _RawAdapter adapter = _RawAdapter((RequestOptions o) {
          if (o.uri.host == 'login.microsoftonline.com') {
            return (
              status: 200,
              body: jsonEncode(<String, Object>{
                'access_token': 'azure-access-token',
              }),
              contentType: Headers.jsonContentType,
            );
          }
          final Object? body = bodies[seq++];
          return (
            status: 200,
            body: body is String ? body : jsonEncode(body),
            contentType: id == 'aws' ? 'text/xml' : Headers.jsonContentType,
          );
        });
        final ThirdPartyConnectorStore store = storeFor(secrets, adapter);
        final ThirdPartyConnectorDef def = thirdPartyDefById(id)!;
        await store.connect(def, legal[id]!.key);
        ThirdPartyConnection conn = await store.connect(def, second[id]!.key);
        expect(conn.accounts.length, 2, reason: '$id 同名异账号');
        expect(
          conn.accounts.map((ThirdPartyAccount a) => a.stableId),
          containsAll(<String>[legal[id]!.stableId, second[id]!.stableId]),
          reason: id,
        );
        // 第一账号重连: 仍 2 条, 不新增不覆盖第二账号。
        conn = await store.connect(def, legal[id]!.key);
        expect(conn.accounts.length, 2, reason: '$id 重连不重复');
      }
    });

    test('非 200 即使带合法 id 也拒绝零落盘; Azure 令牌坏形状不查订阅', () async {
      for (final String id in legal.keys) {
        for (final int status in <int>[201, 204, 301, 401, 500]) {
          final _MemorySecretStore secrets = _MemorySecretStore();
          final _RawAdapter adapter =
              adapterFor(id, legal[id]!.body, status: status);
          final ThirdPartyConnectorStore store = storeFor(secrets, adapter);
          await expectLater(
            store.connect(thirdPartyDefById(id)!, legal[id]!.key),
            throwsA(isA<ThirdPartyConnectException>()),
            reason: '$id HTTP $status',
          );
          expect(secrets.values, isEmpty, reason: '$id HTTP $status');
        }
      }
      // Azure 令牌响应无 access_token: 拒绝且不发订阅请求。
      final _MemorySecretStore secrets = _MemorySecretStore();
      final _RawAdapter adapter = _RawAdapter((RequestOptions o) {
        return (
          status: 200,
          body: jsonEncode(<String, Object>{'token_type': 'Bearer'}),
          contentType: Headers.jsonContentType,
        );
      });
      final ThirdPartyConnectorStore store = storeFor(secrets, adapter);
      await expectLater(
        store.connect(thirdPartyDefById('azure')!, azureKey),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      expect(adapter.requests.length, 1);
      expect(secrets.values, isEmpty);
    });

    test('GCP 无可见项目: 两个令牌都拒绝, 不塌缩成共享条目', () async {
      final _MemorySecretStore secrets = _MemorySecretStore();
      final _RawAdapter adapter = adapterFor(
        'gcp',
        <String, Object>{'projects': <Object>[]},
      );
      final ThirdPartyConnectorStore store = storeFor(secrets, adapter);
      for (final String token in <String>['gcp-token-a', 'gcp-token-b']) {
        await expectLater(
          store.connect(thirdPartyDefById('gcp')!, token),
          throwsA(isA<ThirdPartyConnectException>().having(
            (ThirdPartyConnectException e) => e.message,
            'message',
            contains('没有可见项目'),
          )),
        );
      }
      expect(secrets.values, isEmpty);
      expect(
          gcpAccountLabel(<String, Object>{'projects': <Object>[]}), '无可见项目');
      expect(gcpStableId(<String, Object>{'projects': <Object>[]}), isNull);
    });

    test('显式落盘路径同样 fail-closed: 只有 label 不给 stableId', () async {
      for (final String id in legal.keys) {
        final _MemorySecretStore secrets = _MemorySecretStore();
        final ThirdPartyConnectorStore store =
            ThirdPartyConnectorStore(secrets: secrets);
        await expectLater(
          store.connectVerified(
            thirdPartyDefById(id)!,
            legal[id]!.key,
            label: legal[id]!.label,
          ),
          throwsA(isA<ThirdPartyConnectException>()),
          reason: id,
        );
        expect(secrets.values, isEmpty, reason: id);
      }
    });

    test('深嵌套/重复键走真实 JSON 解码路径不爆栈不捞取', () async {
      // Vercel 200000 层 user 嵌套原始 JSON: 深度帽拒绝, 无原始
      // 错误逃逸, 零落盘。
      final String deep = '${'{"user":' * 200000}'
          '{"id":"user_1","username":"octo"}'
          '${'}' * 200000}';
      final _MemorySecretStore secrets = _MemorySecretStore();
      final ThirdPartyConnectorStore store =
          storeFor(secrets, adapterFor('vercel', deep));
      await expectLater(
        store.connect(thirdPartyDefById('vercel')!, 'vercel-token'),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      expect(secrets.values, isEmpty);
      // HubSpot portalId 藏在深层包裹里: 不深搜, 拒绝。
      final String wrapped = '${'{"data":' * 5000}'
          '{"portalId":12345}'
          '${'}' * 5000}';
      final _MemorySecretStore secrets2 = _MemorySecretStore();
      final ThirdPartyConnectorStore store2 =
          storeFor(secrets2, adapterFor('hubspot', wrapped));
      await expectLater(
        store2.connect(thirdPartyDefById('hubspot')!, 'pat-test'),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      expect(secrets2.values, isEmpty);
      // 重复键: JSON 解码后键确定性取后值, 身份与 label 一致。
      final _MemorySecretStore secrets3 = _MemorySecretStore();
      final ThirdPartyConnectorStore store3 = storeFor(
        secrets3,
        adapterFor('hubspot', '{"portalId":111,"portalId":222}'),
      );
      final ThirdPartyConnection conn =
          await store3.connect(thirdPartyDefById('hubspot')!, 'pat-test');
      expect(conn.accounts.single.stableId, 'hubspot:portal:222');
      expect(conn.accounts.single.accountLabel, 'Portal 222');
    });

    test('各家 whoami 标识与稳定 id 解析 (规范化单源)', () {
      expect(salesforceAccountLabel(<String, Object>{'email': 'a@b.com'}),
          'a@b.com');
      expect(
        salesforceStableId(<String, Object>{
          'sub': 'https://login.salesforce.com/id/00Dxx0000001gE/005xx',
        }),
        'salesforce:org:00Dxx0000001gE',
      );
      expect(hubspotAccountLabel(<String, Object>{'portalId': 12345}),
          'Portal 12345');
      expect(hubspotStableId(<String, Object>{'portalId': '0042'}),
          'hubspot:portal:42');
      expect(
          vercelAccountLabel(<String, Object>{
            'user': <String, Object>{'username': 'octo'}
          }),
          'octo');
      // team 范围令牌: 无 user id 回退 team id, 不回退 label。
      expect(
        vercelStableId(<String, Object>{
          'user': <String, Object>{'username': 'octo'},
          'team': <String, Object>{'id': 'team_9', 'name': 'Fleet'},
        }),
        'vercel:team:team_9',
      );
      expect(
        vercelStableId(<String, Object>{
          'team': <String, Object>{'id': 'team_9', 'slug': 'fleet'},
        }),
        'vercel:team:team_9',
      );
      expect(
          sentryAccountLabel(<Object>[
            <String, Object>{'name': 'Fleet Org', 'slug': 'fleet'}
          ]),
          'Fleet Org');
      expect(sentryAccountLabel(<Object>[]), isNull);
      expect(
        sentryStableId(<Object>[
          <String, Object>{'id': '0042'},
        ]),
        'sentry:org-id:42',
      );
      expect(
          gcpAccountLabel(<String, Object>{
            'projects': <Object>[
              <String, Object>{'name': 'My Project', 'projectId': 'p1'}
            ]
          }),
          'My Project');
      expect(
        gcpStableId(<String, Object>{
          'projects': <Object>[
            <String, Object>{'projectId': 'My-Project-1'},
          ],
        }),
        'gcp:project:my-project-1',
      );
      expect(
          azureAccountLabel(<String, Object>{'displayName': 'Sub A'}), 'Sub A');
      expect(
        azureStableId(<String, Object>{
          'id': '/subscriptions/AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE',
          'tenantId': 'contoso.onmicrosoft.com',
        }),
        'azure:contoso.onmicrosoft.com|'
        'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
      );
      expect(
          awsAccountLabel(
              '<GetCallerIdentityResponse><GetCallerIdentityResult>'
              '<Arn>arn:aws:iam::123:user/octo</Arn>'
              '<Account>123</Account></GetCallerIdentityResult>'
              '</GetCallerIdentityResponse>'),
          'arn:aws:iam::123:user/octo');
      expect(
          awsStableId('<GetCallerIdentityResponse>'
              '<GetCallerIdentityResult>'
              '<Account>000000000123</Account>'
              '</GetCallerIdentityResult></GetCallerIdentityResponse>'),
          'aws:account:000000000123');
      // F6: 裸 Account 不再捞取。
      expect(awsStableId('<Account>000000000123</Account>'), isNull);
      expect(awsAccountLabel('<Account>000000000123</Account>'), isNull);
    });

    test('F5-F9 共享规则: 在场坏形状/不一致拒绝, 规范形去重', () {
      // F5: 15/18 位 org 规范形同一条目; test/force.com 主机合法。
      expect(
        salesforceStableId(<String, Object>{
          'organization_id': '00Dxx0000001gEAAAA',
        }),
        'salesforce:org:00Dxx0000001gEA',
      );
      expect(
        salesforceStableId(<String, Object>{
          'organization_id': '00Dxx0000001gEA',
          'sub':
              'https://test.salesforce.com/id/00Dxx0000001gEAAAA/005xx000001',
        }),
        'salesforce:org:00Dxx0000001gEA',
      );
      expect(
        salesforceStableId(<String, Object>{
          'sub': 'https://acme.my.force.com/id/00Dxx0000001gE/005xx000001',
        }),
        'salesforce:org:00Dxx0000001gE',
      );
      // F6: 官方 xmlns + UserId + ResponseMetadata 合法。
      expect(
        awsStableId(
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<GetCallerIdentityResponse '
            'xmlns="https://sts.amazonaws.com/doc/2011-06-15/">'
            '<GetCallerIdentityResult>'
            '<Arn>arn:aws:iam::123456789012:user/octo</Arn>'
            '<UserId>AIDAEXAMPLE</UserId>'
            '<Account>123456789012</Account>'
            '</GetCallerIdentityResult>'
            '<ResponseMetadata><RequestId>req-1</RequestId>'
            '</ResponseMetadata></GetCallerIdentityResponse>'),
        'aws:account:123456789012',
      );
      // F7: team 多处同值一致可回退; user 合法 + team 同值不拒。
      // (team 范围令牌 /v2/user 真形状未实测, UNKNOWN; 此处只
      // 固定已记录的 team.id / user.teamId 位置语义。)
      expect(
        vercelStableId(<String, Object>{
          'user': <String, Object>{'username': 'octo', 'teamId': 'team_9'},
          'team': <String, Object>{'id': 'team_9'},
        }),
        'vercel:team:team_9',
      );
      expect(
        vercelStableId(<String, Object>{
          'user': <String, Object>{
            'id': 'user_123',
            'username': 'octo',
            'team': <String, Object>{'id': 'team_9'},
          },
          'team': <String, Object>{'id': 'team_9'},
        }),
        'vercel:user:user_123',
      );
      // F8: 数字 id 规范形优先于 slug, 改 slug 不换身份;
      // slug-only 仍可用。
      expect(
        sentryStableId(<Object>[
          <String, Object>{'id': '0042', 'slug': 'renamed-org'},
        ]),
        'sentry:org-id:42',
      );
      expect(
        sentryStableId(<Object>[
          <String, Object>{'slug': 'Fleet-Org'},
        ]),
        'sentry:org:fleet-org',
      );
      // F9: subscriptionId 缺失才回退资源 id; 两处同值 (大小写
      // 折叠后一致) 合法; 在场坏形状不回退 (矩阵端到端覆盖)。
      expect(
        azureStableId(<String, Object>{
          'id': '/subscriptions/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
          'tenantId': '11111111-2222-3333-4444-555555555555',
        }),
        'azure:11111111-2222-3333-4444-555555555555|'
        'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
      );
      expect(
        azureStableId(<String, Object>{
          'id': '/subscriptions/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
          'subscriptionId': 'AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE',
          'tenantId': '11111111-2222-3333-4444-555555555555',
        }),
        'azure:11111111-2222-3333-4444-555555555555|'
        'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
      );
    });

  });
}
