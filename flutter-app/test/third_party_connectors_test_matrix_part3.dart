part of 'third_party_connectors_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerThirdPartyConnectorsTestMatrixPart3() {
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
}
