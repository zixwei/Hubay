part of 'third_party_connectors_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerThirdPartyConnectorsTestMatrixPart4() {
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
