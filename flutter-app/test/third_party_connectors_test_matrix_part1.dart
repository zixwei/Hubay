part of 'third_party_connectors_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerThirdPartyConnectorsTestMatrixPart1() {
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

    test('合法形状七家全连通, 稳定 id 落盘, 请求只去官方主机', () async {
      for (final MapEntry<
          String,
          ({
            String key,
            Object? body,
            String label,
            String stableId,
          })> fam in legal.entries) {
        final _MemorySecretStore secrets = _MemorySecretStore();
        final _RawAdapter adapter = adapterFor(fam.key, fam.value.body);
        final ThirdPartyConnectorStore store = storeFor(secrets, adapter);
        final ThirdPartyConnection conn = await store.connect(
          thirdPartyDefById(fam.key)!,
          fam.value.key,
        );
        expect(conn.accounts.single.accountLabel, fam.value.label,
            reason: fam.key);
        expect(conn.accounts.single.stableId, fam.value.stableId,
            reason: fam.key);
        expect(await store.readKey(fam.key), fam.value.key, reason: fam.key);
        for (final RequestOptions req in adapter.requests) {
          expect(req.uri.toString(), isNot(contains('sf-token')),
              reason: fam.key);
          expect(req.uri.toString(), isNot(contains('aws-secret')),
              reason: fam.key);
          expect(req.uri.toString(), isNot(contains('azure-secret')),
              reason: fam.key);
        }
        if (fam.key == 'aws') {
          // 中国区 STS 走 .amazonaws.com.cn (F3)。
          expect(adapter.requests.single.uri.host,
              'sts.cn-north-1.amazonaws.com.cn');
        }
        if (fam.key == 'azure') {
          expect(adapter.requests.length, 2);
          expect(adapter.requests.first.uri.host, 'login.microsoftonline.com');
          expect(adapter.requests.last.uri.host, 'management.azure.com');
        }
        if (fam.key == 'salesforce') {
          expect(adapter.requests.single.uri.host, 'acme.my.salesforce.com');
        }
      }
    });

    test('200+坏形状/只有 label/嵌套捞取/凭据回声, 七家全拒绝零落盘', () async {
      // 通用坏形状: 非对象、空、HTML、数字、布尔、纯字符串。
      final List<Object?> commonBad = <Object?>[
        <String, Object>{},
        <Object>[],
        null,
        123,
        true,
        '<html>portal</html>',
        'plain-string',
      ];
      // 各家专属变体: label-only、类型混淆、空白/零宽/全角、
      // 嵌套包裹捞取、凭据包字段回声、组合变体。
      final Map<String, List<Object?>> familyBad = <String, List<Object?>>{
        'salesforce': <Object?>[
          <String, Object>{'email': 'a@example.com', 'name': 'Octo'},
          <String, Object>{'organization_id': 123, 'email': 'a@example.com'},
          <String, Object>{'organization_id': true},
          <String, Object>{'organization_id': '00D xx'},
          <String, Object>{'organization_id': '00D\u200Bxx'},
          <String, Object>{'organization_id': '００Ｄｘｘ'},
          <String, Object>{'organization_id': ''},
          <String, Object>{
            'data': <String, Object>{'organization_id': '00Dxx0000001gE'},
          },
          <String, Object>{
            'instance_url': 'https://acme.my.salesforce.com',
            'access_token': 'sf-token',
          },
          <String, Object>{'sub': 'not-a-url'},
          <String, Object>{'sub': 'https://login.salesforce.com/id/'},
          <String, Object>{'user_id': '005xx000001', 'email': 'a@example.com'},
          // F5: sub 主机/路径捞取与 org/sub 不一致。
          <String, Object>{
            'sub': 'https://evil.example/id/00DORG123/005u',
          },
          <String, Object>{
            'sub':
                'https://login.salesforce.com@evil.example/id/00Dxx0000001gE/005xx',
          },
          <String, Object>{
            'sub':
                'https://login.salesforce.com/foo/bar/id/00Dxx0000001gE/005xx',
          },
          <String, Object>{
            'sub': 'https://login.salesforce.com/id/00Dxx0000001gE',
          },
          <String, Object>{
            'sub':
                'https://login.salesforce.com/id/00Dxx0000001gE/id/005xx',
          },
          <String, Object>{
            'organization_id': '00Daaa000000001',
            'sub': 'https://login.salesforce.com/id/00Dbbb000000002/005xx',
          },
          <String, Object>{
            'organization_id': '00D xx',
            'sub': 'https://login.salesforce.com/id/00Dxx0000001gE/005xx',
          },
          <String, Object>{
            'organization_id': '00Dxx0000001gE',
            'sub': 'https://evil.example/id/00Dxx0000001gE/005xx',
          },
          <String, Object>{
            'sub': 'http://login.salesforce.com/id/00Dxx0000001gE/005xx',
          },
          <String, Object>{
            'sub':
                'https://login.salesforce.com.evil.example/id/00Dxx0000001gE/005xx',
          },
          <String, Object>{
            'sub': 'https://login.salesforce.com/id/00Dxx0000001gE/005xx/',
          },
          <String, Object>{
            'sub':
                'https://login.salesforce.com/id/00Dxx0000001gE/005xx?x=1',
          },
          <String, Object>{
            'sub':
                'https://login.salesforce.com/id/%30%30Dxx0000001gE/005xx',
          },
          <String, Object>{'sub': 123, 'email': 'a@example.com'},
          <String, Object>{
            'sub': 'https://@login.salesforce.com/id/00Dxx0000001gE/005xx',
          },
        ],
        'hubspot': <Object?>[
          <String, Object>{'portalId': 'pat-test'},
          <String, Object>{'portalId': 1.5},
          <String, Object>{'portalId': 0},
          <String, Object>{'portalId': -3},
          <String, Object>{'portalId': true},
          <String, Object>{'portalId': '１２３４５'},
          <String, Object>{'portalId': '9007199254740992'},
          <String, Object>{'portalId': 9007199254740992},
          <String, Object>{'portalId': '12 345'},
          <String, Object>{
            'data': <String, Object>{'portalId': 12345},
          },
          <String, Object>{'hub_id': 12345},
          <String, Object>{'portal_id': 12345},
          <String, Object>{'portalId': '1e3'},
          <String, Object>{'portalId': '+12345'},
          <Object>[
            <String, Object>{'portalId': 12345},
          ],
        ],
        'vercel': <Object?>[
          <String, Object>{
            'user': <String, Object>{'username': 'octo', 'email': 'o@x.com'},
          },
          <String, Object>{
            'user': <String, Object>{'id': 123, 'username': 'octo'},
          },
          <String, Object>{
            'user': <String, Object>{'id': true, 'username': 'octo'},
          },
          <String, Object>{
            'user': <String, Object>{'id': 'user 123', 'username': 'octo'},
          },
          <String, Object>{
            'user': <String, Object>{'id': 'ｕｓｅｒ_123', 'username': 'octo'},
          },
          <String, Object>{
            'data': <String, Object>{
              'user': <String, Object>{'id': 'user_123'},
            },
          },
          <String, Object>{'username': 'octo', 'email': 'o@x.com'},
          <String, Object>{
            'team': <String, Object>{'name': 'Fleet', 'slug': 'fleet'},
          },
          // F7: 裸顶层 id / 在场坏 user.id 不回退 team / team 不一致。
          <String, Object>{'id': 'user_123', 'username': 'octo'},
          <String, Object>{
            'id': 'user_123',
            'user': <String, Object>{'id': 'user_123', 'username': 'octo'},
          },
          <String, Object>{
            'user': <String, Object>{'id': 123, 'username': 'octo'},
            'team': <String, Object>{'id': 'team_9'},
          },
          <String, Object>{
            'user': <String, Object>{
              'username': 'octo',
              'team': <String, Object>{'id': 'team_A'},
            },
            'team': <String, Object>{'id': 'team_B'},
          },
          <String, Object>{
            'user': <String, Object>{'username': 'octo', 'teamId': 'team_X'},
            'team': <String, Object>{'id': 'team_Y'},
          },
          <String, Object>{
            'user': <String, Object>{'id': 'user_123', 'username': 'octo'},
            'team': <String, Object>{'id': 123},
          },
          <String, Object>{
            'user': 'octo',
            'team': <String, Object>{'id': 'team_9'},
          },
          <String, Object>{
            'user': <String, Object>{'username': 'octo'},
            'team': 'team_9',
          },
          <String, Object>{'teamId': 'team_9', 'username': 'octo'},
        ],
        'aws': <Object?>[
          '<GetCallerIdentityResponse><Arn>arn:aws:iam::123456789012:user/octo</Arn></GetCallerIdentityResponse>',
          '<Account>123456789012</Account><Account>210987654321</Account>',
          '<Account>123456789012</Account><Account>123456789012</Account>',
          '<Account>12345678901a</Account>',
          '<Account>1234567890123</Account>',
          '<Account>1234&#53;6789012</Account>',
          '<Account></Account>',
          '<Account>  </Account>',
          '<ErrorResponse><Error><Code>InvalidClientTokenId</Code></Error><Account>123456789012</Account></ErrorResponse>',
          '<Arn>arn:aws:iam::210987654321:user/octo</Arn><Account>123456789012</Account>',
          '<Arn>not-an-arn</Arn><Account>123456789012</Account>',
          <String, Object>{'Account': '123456789012'},
          <String, Object>{'access_key_id': 'AKIAEXAMPLE'},
          // F6: Account 位置捞取, 无文档包装一律拒绝。
          '<Account>123456789012</Account>',
          '<!-- <Account>123456789012</Account> -->',
          '<![CDATA[<Account>123456789012</Account>]]>',
          '<html><body><Account>123456789012</Account></body></html>',
          '<GetCallerIdentityResponse><Account>123456789012</Account>'
              '</GetCallerIdentityResponse>',
          '<GetCallerIdentityResult><Account>123456789012</Account>'
              '</GetCallerIdentityResult>',
          '<GetCallerIdentityResponse xmlns="https://evil.example/doc">'
              '<GetCallerIdentityResult><Account>123456789012</Account>'
              '</GetCallerIdentityResult></GetCallerIdentityResponse>',
          '<GetCallerIdentityResponse><GetCallerIdentityResult>'
              '<Account>123456789012</Account><Extra>x</Extra>'
              '</GetCallerIdentityResult></GetCallerIdentityResponse>',
          '<GetCallerIdentityResponse><GetCallerIdentityResult>'
              '<Account>123456789012</Account></GetCallerIdentityResult>'
              '<ResponseMetadata><Account>123456789012</Account>'
              '</ResponseMetadata></GetCallerIdentityResponse>',
          '<GetCallerIdentityResponse><GetCallerIdentityResult>'
              '<!--x--><Account>123456789012</Account>'
              '</GetCallerIdentityResult></GetCallerIdentityResponse>',
        ],
        'azure': <Object?>[
          <String, Object>{'displayName': 'Sub A'},
          // 凭据包字段回声: tenant_id/subscription_id 不是服务器
          // 确认的 tenantId, 拒绝。
          <String, Object>{
            'tenant_id': '11111111-2222-3333-4444-555555555555',
            'subscription_id': 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
            'displayName': 'Sub A',
          },
          <String, Object>{
            'subscriptionId': 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
            'displayName': 'Sub A',
          },
          <String, Object>{
            'tenantId': '11111111-2222-3333-4444-555555555555',
            'displayName': 'Sub A',
          },
          <String, Object>{
            'tenantId': 123,
            'subscriptionId': 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
          },
          <String, Object>{
            'tenantId': '11111111-2222-3333-4444-555555555555',
            'subscriptionId': 'bbbbbbbb-cccc-dddd-eeee-ffffffffffff',
          },
          <String, Object>{
            'tenantId': '99999999-8888-7777-6666-555555555555',
            'subscriptionId': 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
          },
          <String, Object>{
            'id': '/subscriptions/bbbbbbbb-cccc-dddd-eeee-ffffffffffff',
            'subscriptionId': 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
            'tenantId': '11111111-2222-3333-4444-555555555555',
          },
          <String, Object>{
            'data': <String, Object>{
              'tenantId': '11111111-2222-3333-4444-555555555555',
              'subscriptionId': 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
            },
          },
          <String, Object>{
            'id': '/subscriptions/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee/extra',
            'subscriptionId': 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
            'tenantId': '11111111-2222-3333-4444-555555555555',
          },
          <String, Object>{
            'id': 123,
            'subscriptionId': 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
            'tenantId': '11111111-2222-3333-4444-555555555555',
          },
          // F9: subscriptionId 在场坏形状 + 合法资源 id, 不许
          // 静默回退资源 id 落盘 (共享解析器整体拒绝)。
          <String, Object>{
            'id': '/subscriptions/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
            'subscriptionId': 123,
            'tenantId': '11111111-2222-3333-4444-555555555555',
          },
          <String, Object>{
            'id': '/subscriptions/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
            'subscriptionId': 'bad sub!',
            'tenantId': '11111111-2222-3333-4444-555555555555',
          },
          <String, Object>{
            'id': '/subscriptions/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
            'subscriptionId': <String>[
              'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
            ],
            'tenantId': '11111111-2222-3333-4444-555555555555',
          },
          // F9 兄弟变体: 空串/bool/map/带空白/带斜杠同样在场
          // 坏形状, 不许越过损坏字段捞资源 id。
          <String, Object>{
            'id': '/subscriptions/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
            'subscriptionId': '',
            'tenantId': '11111111-2222-3333-4444-555555555555',
          },
          <String, Object>{
            'id': '/subscriptions/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
            'subscriptionId': true,
            'tenantId': '11111111-2222-3333-4444-555555555555',
          },
          <String, Object>{
            'id': '/subscriptions/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
            'subscriptionId': <String, String>{
              'id': 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
            },
            'tenantId': '11111111-2222-3333-4444-555555555555',
          },
          <String, Object>{
            'id': '/subscriptions/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
            'subscriptionId': ' aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee ',
            'tenantId': '11111111-2222-3333-4444-555555555555',
          },
          <String, Object>{
            'id': '/subscriptions/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
            'subscriptionId': '/subscriptions/aaaaaaaa-bbbb-cccc-dddd-'
                'eeeeeeeeeeee',
            'tenantId': '11111111-2222-3333-4444-555555555555',
          },
        ],
        'gcp': <Object?>[
          <String, Object>{'projects': <Object>[]},
          <String, Object>{'projects': 'my-project-1'},
          <String, Object>{},
          <Object>[
            <String, Object>{'projectId': 'my-project-1'},
          ],
          <String, Object>{
            'projects': <Object>[
              <String, Object>{'name': 'My Project'},
            ],
          },
          <String, Object>{
            'projects': <Object>[
              <String, Object>{'projectId': 123, 'name': 'My Project'},
            ],
          },
          <String, Object>{
            'projects': <Object>[
              <String, Object>{'projectId': 'projects/my-project-1'},
            ],
          },
          <String, Object>{
            'projects': <Object>[
              <String, Object>{'projectId': 'my project'},
            ],
          },
          <String, Object>{
            'projects': <Object>['my-project-1'],
          },
          // 首项坏、次项好: 不往后捞, 拒绝。
          <String, Object>{
            'projects': <Object>[
              <String, Object>{'name': 'Bad First'},
              <String, Object>{'projectId': 'my-project-1'},
            ],
          },
          <String, Object>{
            'data': <String, Object>{
              'projects': <Object>[
                <String, Object>{'projectId': 'my-project-1'},
              ],
            },
          },
        ],
        'sentry': <Object?>[
          <Object>[],
          <String, Object>{'slug': 'fleet-org', 'name': 'Fleet Org'},
          <Object>[
            <String, Object>{'name': 'Fleet Org'},
          ],
          <Object>[
            <String, Object>{'slug': 'fleet org', 'name': 'Fleet Org'},
          ],
          <Object>[
            <String, Object>{'slug': 'ｆｌｅｅｔ', 'name': 'Fleet Org'},
          ],
          <Object>[
            <String, Object>{'slug': '', 'id': ''},
          ],
          <Object>[
            <String, Object>{'slug': true, 'id': false},
          ],
          <Object>['fleet-org'],
          // F8: 在场坏 slug/id 不切换表示法。
          <Object>[
            <String, Object>{'slug': 'fleet org', 'id': '42'},
          ],
          <Object>[
            <String, Object>{'slug': 'fleet-org', 'id': 'bad'},
          ],
          <Object>[
            <String, Object>{'slug': 'fleet-org', 'id': 42.0},
          ],
          <Object>[
            <String, Object>{'slug': 'fleet-org', 'id': '9007199254740992'},
          ],
          <Object>[
            <String, Object>{'slug': 123, 'id': '42'},
          ],
          // 首项坏、次项好: 不往后捞, 拒绝。
          <Object>[
            <String, Object>{'name': 'Bad First'},
            <String, Object>{'slug': 'fleet-org', 'name': 'Fleet Org'},
          ],
        ],
      };
      int cases = 0;
      for (final MapEntry<String, List<Object?>> fam in familyBad.entries) {
        for (final Object? body in <Object?>[
          ...commonBad,
          ...fam.value,
        ]) {
          cases++;
          final _MemorySecretStore secrets = _MemorySecretStore();
          final _RawAdapter adapter = adapterFor(fam.key, body);
          final ThirdPartyConnectorStore store = storeFor(secrets, adapter);
          await expectLater(
            store.connect(thirdPartyDefById(fam.key)!, legal[fam.key]!.key),
            throwsA(isA<ThirdPartyConnectException>()),
            reason: '${fam.key} body=$body',
          );
          expect(secrets.values, isEmpty, reason: '${fam.key} body=$body 零落盘');
        }
      }
      // 矩阵规模自证: 通用 7x7 + 各家专属变体。
      expect(cases, greaterThanOrEqualTo(110));
    });

  });
}
