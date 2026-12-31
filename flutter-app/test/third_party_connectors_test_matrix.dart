part of 'third_party_connectors_test.dart';

// move-only 拆分: 第 3 批 id 门禁矩阵/第6批官方校验 (原文件 3873-5190 行逐字搬移)。
void _registerMatrixGroups() {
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

    test('F9 Azure subscriptionId 缺失时回退资源 id 合法落盘', () async {
      final _MemorySecretStore secrets = _MemorySecretStore();
      final _RawAdapter adapter = adapterFor('azure', <String, Object>{
        'id': '/subscriptions/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
        'tenantId': '11111111-2222-3333-4444-555555555555',
        'displayName': 'Sub A',
      });
      final ThirdPartyConnectorStore store = storeFor(secrets, adapter);
      final ThirdPartyConnection conn = await store.connect(
        thirdPartyDefById('azure')!,
        azureKey,
      );
      expect(
        conn.accounts.single.stableId,
        'azure:11111111-2222-3333-4444-555555555555|'
        'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
      );
      expect(await store.readKey('azure'), azureKey);
    });

    test('HubSpot portalId 坏形状 null 不抛错, num/字符串上限统一 (F1)', () {
      for (final Object? bad in <Object?>[
        double.infinity,
        double.negativeInfinity,
        double.nan,
        1.5,
        0,
        0.0,
        -3,
        true,
        false,
        'abc',
        '1.5',
        '0',
        '-3',
        '',
        '  ',
        null,
        '9007199254740992',
        '99999999999999999999999999',
        9007199254740992,
      ]) {
        expect(hubspotAccountLabel(<String, Object?>{'portalId': bad}), isNull,
            reason: '$bad');
        expect(hubspotStableId(<String, Object?>{'portalId': bad}), isNull,
            reason: '$bad');
      }
      expect(hubspotAccountLabel(<String, Object>{'portalId': 12345}),
          'Portal 12345');
      expect(hubspotAccountLabel(<String, Object>{'portalId': 12345.0}),
          'Portal 12345');
      expect(hubspotAccountLabel(<String, Object>{'portalId': '12345'}),
          'Portal 12345');
      expect(hubspotAccountLabel(<String, Object>{'portalId': ' 12345 '}),
          'Portal 12345');
      expect(hubspotStableId(<String, Object>{'portalId': '9007199254740991'}),
          'hubspot:portal:9007199254740991');
      expect(hubspotStableId(<String, Object>{'portalId': 9007199254740991}),
          'hubspot:portal:9007199254740991');
    });

    test('Vercel user 深嵌套迭代深度帽 8 超帽 null 不爆栈 (F2)', () {
      Map<String, Object?> nest(int layers) {
        Map<String, Object?> current = <String, Object?>{
          'id': 'user_1',
          'username': 'octo'
        };
        for (int i = 0; i < layers; i++) {
          current = <String, Object?>{'user': current};
        }
        return current;
      }

      expect(vercelAccountLabel(nest(1)), 'octo');
      expect(vercelAccountLabel(nest(8)), 'octo');
      expect(vercelAccountLabel(nest(9)), isNull);
      expect(vercelAccountLabel(nest(200000)), isNull);
      expect(vercelStableId(nest(8)), 'vercel:user:user_1');
      expect(vercelStableId(nest(9)), isNull);
      expect(vercelStableId(nest(200000)), isNull);
      final Map<String, Object?> cyclic = <String, Object?>{};
      cyclic['user'] = cyclic;
      expect(vercelAccountLabel(cyclic), isNull);
      expect(vercelStableId(cyclic), isNull);
    });

    test('AWS STS 端点按分区选后缀含中国区 (F3)', () {
      expect(awsStsHost('cn-north-1'), 'sts.cn-north-1.amazonaws.com.cn');
      expect(
          awsStsHost('cn-northwest-1'), 'sts.cn-northwest-1.amazonaws.com.cn');
      expect(awsStsHost('us-east-1'), 'sts.amazonaws.com');
      expect(awsStsHost('eu-west-1'), 'sts.eu-west-1.amazonaws.com');
      expect(awsStsHost('us-gov-west-1'), 'sts.us-gov-west-1.amazonaws.com');
    });

    test('Salesforce instance_url 只许官方域名拒 userinfo/非443', () {
      final ThirdPartyConnectorDef sf = thirdPartyDefById('salesforce')!;
      expect(salesforceInstanceBase(sf, 'https://acme.my.salesforce.com/'),
          'https://acme.my.salesforce.com');
      expect(salesforceInstanceBase(sf, 'https://acme.my.salesforce.com:443/'),
          'https://acme.my.salesforce.com');
      for (final String bad in <String>[
        'https://evil.example.com',
        'http://acme.my.salesforce.com',
        'https://user@acme.my.salesforce.com',
        'https://user:pass@acme.my.salesforce.com',
        'https://acme.my.salesforce.com:8443',
        'https://acme.my.salesforce.com:80',
        'https://acme.my.salesforce.com.evil.example.com',
        'https://evil-salesforce.com',
      ]) {
        expect(() => salesforceInstanceBase(sf, bad),
            throwsA(isA<ThirdPartyConnectException>()),
            reason: bad);
      }
    });

    test('Azure tenant 拒 dot 段且入 URL 编码', () {
      expect(azureTokenUrl('contoso.onmicrosoft.com'),
          'https://login.microsoftonline.com/contoso.onmicrosoft.com/oauth2/v2.0/token');
      expect(azureTokenUrl('12345678-1234-1234-1234-123456789abc'),
          contains('/12345678-1234-1234-1234-123456789abc/'));
      for (final String bad in <String>[
        '..',
        '.',
        'a..b',
        '.a',
        'a.',
        'a/b',
        'a b',
        'a%2fb',
      ]) {
        expect(() => azureTokenUrl(bad),
            throwsA(isA<ThirdPartyConnectException>()),
            reason: bad);
      }
    });

    test('多字段凭据 JSON 解析与缺字段报错不带原文, 坏形状不发请求', () async {
      final ThirdPartyConnectorDef aws = thirdPartyDefById('aws')!;
      final Map<String, String> bundle = parseCredentialBundle(
        aws,
        '{"access_key_id":"AKIAX","secret_access_key":"shh"}',
        <String>['access_key_id', 'secret_access_key'],
      );
      expect(bundle['access_key_id'], 'AKIAX');
      expect(
        () => parseCredentialBundle(
            aws, '{"access_key_id":"AKIAX"}', <String>['secret_access_key']),
        throwsA(isA<ThirdPartyConnectException>().having(
          (ThirdPartyConnectException e) => e.message,
          'message',
          allOf(contains('secret_access_key'), isNot(contains('AKIAX'))),
        )),
      );
      for (final String bad in <String>[
        'not-json',
        '[]',
        '"aws-secret"',
        '123',
        'null',
        '{"access_key_id":{"nested":"AKIAX"},"secret_access_key":"shh"}',
        '{"access_key_id":123,"secret_access_key":"shh"}',
        '{"access_key_id":["AKIAX"],"secret_access_key":"shh"}',
        '{"access_key_id":"AKIA X","secret_access_key":"shh"}',
      ]) {
        expect(
          () => parseCredentialBundle(
              aws, bad, <String>['access_key_id', 'secret_access_key']),
          throwsA(isA<ThirdPartyConnectException>()),
          reason: bad,
        );
      }
      // 凭据坏形状 / 官方域名外 / region 注入: 本地拒绝不发请求。
      final List<({String id, String key})> noRequest =
          <({String id, String key})>[
        (
          id: 'salesforce',
          key: '{"instance_url":"https://evil.example.com",'
              '"access_token":"sf-token"}',
        ),
        (
          id: 'aws',
          key: '{"access_key_id":"AKIAX","secret_access_key":"shh",'
              '"region":"us-east-1.evil.example.com"}',
        ),
        (
          id: 'azure',
          key: '{"tenant_id":"..","client_id":"c","client_secret":"s",'
              '"subscription_id":"aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"}',
        ),
      ];
      for (final ({String id, String key}) c in noRequest) {
        final _MemorySecretStore secrets = _MemorySecretStore();
        final _RawAdapter adapter = adapterFor(c.id, legal[c.id]!.body);
        final ThirdPartyConnectorStore store = storeFor(secrets, adapter);
        await expectLater(
          store.connect(thirdPartyDefById(c.id)!, c.key),
          throwsA(isA<ThirdPartyConnectException>()),
          reason: c.id,
        );
        expect(adapter.requests, isEmpty, reason: c.id);
        expect(secrets.values, isEmpty, reason: c.id);
      }
    });

    test('AWS SigV4 签名向量', () {
      final String auth = awsSigV4Authorization(
        accessKeyId: 'AKIAEXAMPLE',
        secretAccessKey: 'test-secret',
        region: 'us-east-1',
        host: 'sts.amazonaws.com',
        body: 'Action=GetCallerIdentity&Version=2011-06-15',
        nowUtc: DateTime.utc(2026, 12, 17, 12),
      );
      expect(
          auth,
          'AWS4-HMAC-SHA256 '
          'Credential=AKIAEXAMPLE/20261217/us-east-1/sts/aws4_request, '
          'SignedHeaders=content-type;host;x-amz-date, '
          'Signature=615ce1818646aeb7dc87ed36fb2bee6a3198da4cad59762f8368498c23b4ded8');
    });
  });
  group('第6批官方校验 (假适配器, 不联网)', () {
    Future<({String? label, RequestOptions req})> runVerify(
      String id,
      Object body, {
      int status = 200,
    }) async {
      final _FakeAdapter adapter = _FakeAdapter(body, status: status);
      final Dio dio = Dio()..httpClientAdapter = adapter;
      final ThirdPartyVerifiedAccount? verified = await verifyThirdPartyKey(
        thirdPartyDefById(id)!,
        'test-secret-key',
        dio: dio,
      );
      return (label: verified?.label, req: adapter.last!);
    }

    test('YouTube 粘贴令牌走 channels mine 校验并显示频道名', () async {
      final ({String? label, RequestOptions req}) r = await runVerify(
        'youtube',
        <String, Object?>{
          'items': <Object?>[
            <String, Object?>{
              'id': 'UC-mine',
              'snippet': <String, String>{'title': 'My Channel'},
            },
          ],
        },
      );
      expect(r.label, 'My Channel');
      expect(r.req.uri.host, 'www.googleapis.com');
      expect(r.req.uri.path, '/youtube/v3/channels');
      expect(r.req.uri.queryParameters['mine'], 'true');
      expect(r.req.headers['Authorization'], 'Bearer test-secret-key');
    });

    test('密钥被拒 (401) 抛错且文案不带密钥', () async {
      await expectLater(
        runVerify('youtube', <String, Object?>{}, status: 401),
        throwsA(
          isA<ThirdPartyConnectException>().having(
            (ThirdPartyConnectException e) => e.message,
            'message',
            isNot(contains('test-secret-key')),
          ),
        ),
      );
    });

    test('社交 comingSoon 不能连接, 校验不发请求', () async {
      final _MemorySecretStore secrets = _MemorySecretStore();
      final ThirdPartyConnectorStore store =
          ThirdPartyConnectorStore(secrets: secrets);
      for (final String id in <String>[
        'x',
        'instagram',
        'tiktok',
        'linkedin',
        'reddit',
      ]) {
        await expectLater(
          store.connect(thirdPartyDefById(id)!, 'whatever'),
          throwsA(isA<ThirdPartyConnectException>()),
          reason: id,
        );
      }
      expect(secrets.values, isEmpty);
    });

    test('频道响应形状不对返回 null 不抛', () {
      expect(youtubeAccountLabel(<String, Object?>{'items': <Object?>[]}),
          isNull);
      expect(youtubeAccountLabel('x'), isNull);
      // 频道 id 是身份, 频道名只是展示; 无 id 时身份为空不猜。
      final ThirdPartyVerifiedAccount withId = youtubeVerifiedAccount(
        <String, Object?>{
          'items': <Object?>[
            <String, Object?>{
              'id': 'UC-1',
              'snippet': <String, String>{'title': 'Same Name'},
            },
          ],
        },
      );
      expect(withId.label, 'Same Name');
      expect(withId.identities, <String>['youtube-channel:UC-1']);
      expect(
        youtubeVerifiedAccount(<String, Object?>{'items': <Object?>[]})
            .identities,
        isEmpty,
      );
    });
  });
}
