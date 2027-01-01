part of 'third_party_connectors_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerThirdPartyConnectorsTestBatchesPart2() {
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

    test('旧 identity 键回退迁移: 同条目原地转 stableId, 不双份', () async {
      final _MemorySecretStore secrets = _MemorySecretStore();
      secrets.values['third_party_connector.elevenlabs.accounts'] =
          '[{"id":"acct-old","label":"套餐 free",'
          '"identity":"elevenlabs:user:user-a"}]';
      secrets.values['third_party_connector.elevenlabs.account.acct-old.key'] =
          'el-key-a';
      final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
        secrets: secrets,
        verifier: (ThirdPartyConnectorDef def, String key) async =>
            eleven('user-a', 'creator'),
      );
      final ThirdPartyConnection conn = await store.connect(
        thirdPartyDefById('elevenlabs')!,
        'el-key-a2',
      );
      expect(conn.accounts.length, 1);
      expect(conn.accounts.single.accountId, 'acct-old');
      expect(conn.accounts.single.stableId, 'elevenlabs:user:user-a');
      expect(await store.readKey('elevenlabs'), 'el-key-a2');
      final String? index =
          secrets.values['third_party_connector.elevenlabs.accounts'];
      expect(index, contains('"stableId":"elevenlabs:user:user-a"'));
      expect(index, isNot(contains('"identity"')));
    });

    test('B3: Replicate/HF 旧 identity 展示值不当 stableId, 不覆盖旧密钥',
        () async {
      // wuse 探针 M5: 旧构建 name-only 响应把显示名 octo 写进
      // identity, 真 username 是 victim; 异账号 username octo
      // 连接不得按 identity 命中并覆盖 victim 的密钥。
      final _MemorySecretStore secrets = _MemorySecretStore();
      secrets.values['third_party_connector.replicate.accounts'] =
          '[{"id":"acct-old","label":"octo","identity":"octo"}]';
      secrets.values['third_party_connector.replicate.account.acct-old.key'] =
          'victim-key';
      final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
        secrets: secrets,
        verifier: (ThirdPartyConnectorDef def, String key) async =>
            const ThirdPartyVerifiedIdentity(
          label: 'octo',
          stableId: 'octo',
        ),
      );
      ThirdPartyConnection conn = await store.connect(
        thirdPartyDefById('replicate')!,
        'other-key',
      );
      expect(conn.accounts.length, 2);
      expect(
        conn.accounts
            .firstWhere((a) => a.accountId == 'acct-old')
            .stableId,
        isNull,
      );
      expect(
        await store.readKey('replicate', accountId: 'acct-old'),
        'victim-key',
      );

      // 同一把密钥重连: 凭据证明收编旧条目并补真 stableId,
      // 不新增, 索引不再写 identity 键。
      final _MemorySecretStore secrets2 = _MemorySecretStore();
      secrets2.values['third_party_connector.replicate.accounts'] =
          '[{"id":"acct-old","label":"octo","identity":"octo"}]';
      secrets2.values['third_party_connector.replicate.account.acct-old.key'] =
          'victim-key';
      final ThirdPartyConnectorStore store2 = ThirdPartyConnectorStore(
        secrets: secrets2,
        verifier: (ThirdPartyConnectorDef def, String key) async =>
            const ThirdPartyVerifiedIdentity(
          label: 'victim',
          stableId: 'victim',
        ),
      );
      conn = await store2.connect(
        thirdPartyDefById('replicate')!,
        'victim-key',
      );
      expect(conn.accounts.length, 1);
      expect(conn.accounts.single.accountId, 'acct-old');
      expect(conn.accounts.single.stableId, 'victim');
      final String? index2 =
          secrets2.values['third_party_connector.replicate.accounts'];
      expect(index2, contains('"stableId":"victim"'));
      expect(index2, isNot(contains('"identity"')));

      // wuse 探针 M5b: HF fullname-only 旧条目同理不被同名
      // 异账号 (name=octo) 覆盖。
      final _MemorySecretStore secrets3 = _MemorySecretStore();
      secrets3.values['third_party_connector.hugging-face.accounts'] =
          '[{"id":"acct-old","label":"octo","identity":"octo"}]';
      secrets3.values[
              'third_party_connector.hugging-face.account.acct-old.key'] =
          'hf-victim-key';
      final ThirdPartyConnectorStore store3 = ThirdPartyConnectorStore(
        secrets: secrets3,
        verifier: (ThirdPartyConnectorDef def, String key) async =>
            const ThirdPartyVerifiedIdentity(
          label: 'octo',
          stableId: 'octo',
        ),
      );
      conn = await store3.connect(
        thirdPartyDefById('hugging-face')!,
        'hf-other-key',
      );
      expect(conn.accounts.length, 2);
      expect(
        await store3.readKey('hugging-face', accountId: 'acct-old'),
        'hf-victim-key',
      );

      // wuse M6: HF email 旧 identity 不挡凭据证明收编, 同
      // 密钥重连原地补 stableId, 不产生重复条目。
      final _MemorySecretStore secrets4 = _MemorySecretStore();
      secrets4.values['third_party_connector.hugging-face.accounts'] =
          '[{"id":"acct-old","label":"o@example.com",'
          '"identity":"o@example.com"}]';
      secrets4.values[
              'third_party_connector.hugging-face.account.acct-old.key'] =
          'hf-key-a';
      final ThirdPartyConnectorStore store4 = ThirdPartyConnectorStore(
        secrets: secrets4,
        verifier: (ThirdPartyConnectorDef def, String key) async =>
            const ThirdPartyVerifiedIdentity(
          label: 'octo-hf',
          stableId: 'octo-hf',
        ),
      );
      conn = await store4.connect(
        thirdPartyDefById('hugging-face')!,
        'hf-key-a',
      );
      expect(conn.accounts.length, 1);
      expect(conn.accounts.single.accountId, 'acct-old');
      expect(conn.accounts.single.stableId, 'octo-hf');
      expect(
        secrets4.values['third_party_connector.hugging-face.accounts'],
        isNot(contains('"identity"')),
      );
    });

    test('B3: identity 回退只认本家族真稳定 id 格式', () async {
      final String klingId = klingStableId('ak-one:x')!;
      // 格式判定: 本家族前缀才认, 跨家族/展示值/畸形全不认。
      expect(
        legacyIdentityStableId('elevenlabs', 'elevenlabs:user:user-a'),
        'elevenlabs:user:user-a',
      );
      expect(legacyIdentityStableId('elevenlabs', 'elevenlabs:user:'), isNull);
      expect(legacyIdentityStableId('elevenlabs', klingId), isNull);
      expect(legacyIdentityStableId('kling', klingId), klingId);
      expect(
        legacyIdentityStableId('kling', 'kling:ak:sha256:nothex'),
        isNull,
      );
      expect(
        legacyIdentityStableId('kling', 'elevenlabs:user:user-a'),
        isNull,
      );
      expect(legacyIdentityStableId('replicate', klingId), isNull);
      expect(legacyIdentityStableId('hugging-face', 'octo'), isNull);
      expect(legacyIdentityStableId('runway', 'octo'), isNull);

      // Kling 带前缀旧 identity 仍原地迁移 (含首尾空白),
      // 换 SecretKey 只更新自己不新增。
      final _MemorySecretStore secrets = _MemorySecretStore();
      secrets.values['third_party_connector.kling.accounts'] = jsonEncode(
        <Map<String, String>>[
          <String, String>{'id': 'acct-old', 'identity': '  $klingId  '},
        ],
      );
      secrets.values['third_party_connector.kling.account.acct-old.key'] =
          'ak-one:sk-old';
      final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
        secrets: secrets,
        verifier: (ThirdPartyConnectorDef def, String key) async =>
            ThirdPartyVerifiedIdentity(
          label: '账号',
          stableId: klingStableId(key),
        ),
      );
      ThirdPartyConnection conn = await store.connect(
        thirdPartyDefById('kling')!,
        'ak-one:sk-new',
      );
      expect(conn.accounts.length, 1);
      expect(conn.accounts.single.accountId, 'acct-old');
      expect(conn.accounts.single.stableId, klingId);
      expect(
        await store.readKey('kling', accountId: 'acct-old'),
        'ak-one:sk-new',
      );

      // Kling 畸形 identity 不当 stableId 挡路: 同 AccessKey
      // 换 SecretKey 靠 AK 哈希凭据证明收编, 不新增。
      final _MemorySecretStore secrets2 = _MemorySecretStore();
      secrets2.values['third_party_connector.kling.accounts'] =
          '[{"id":"acct-old","identity":"kling:ak:sha256:nothex"}]';
      secrets2.values['third_party_connector.kling.account.acct-old.key'] =
          'ak-one:sk-old';
      final ThirdPartyConnectorStore store2 = ThirdPartyConnectorStore(
        secrets: secrets2,
        verifier: (ThirdPartyConnectorDef def, String key) async =>
            ThirdPartyVerifiedIdentity(
          label: '账号',
          stableId: klingStableId(key),
        ),
      );
      conn = await store2.connect(
        thirdPartyDefById('kling')!,
        'ak-one:sk-new',
      );
      expect(conn.accounts.length, 1);
      expect(conn.accounts.single.stableId, klingId);

      // 跨家族前缀冒充: Replicate 旧 identity 是 Kling 格式
      // 字符串, 同字符串 username 的异账号也不得覆盖旧密钥。
      final _MemorySecretStore secrets3 = _MemorySecretStore();
      secrets3.values['third_party_connector.replicate.accounts'] = jsonEncode(
        <Map<String, String>>[
          <String, String>{
            'id': 'acct-old',
            'label': klingId,
            'identity': klingId,
          },
        ],
      );
      secrets3.values['third_party_connector.replicate.account.acct-old.key'] =
          'victim-key';
      final ThirdPartyConnectorStore store3 = ThirdPartyConnectorStore(
        secrets: secrets3,
        verifier: (ThirdPartyConnectorDef def, String key) async =>
            ThirdPartyVerifiedIdentity(label: klingId, stableId: klingId),
      );
      conn = await store3.connect(
        thirdPartyDefById('replicate')!,
        'other-key',
      );
      expect(conn.accounts.length, 2);
      expect(
        await store3.readKey('replicate', accountId: 'acct-old'),
        'victim-key',
      );
    });

    test('Runway/Suno 即将支持: 新连拒绝不落盘, Runway 存量可列可删',
        () async {
      final _MemorySecretStore secrets = _MemorySecretStore();
      secrets.values['third_party_connector.runway.accounts'] =
          '[{"id":"acct-r1","label":"剩余额度 900 credits"}]';
      secrets.values['third_party_connector.runway.account.acct-r1.key'] =
          'runway-old-key';
      final ThirdPartyConnectorStore store =
          ThirdPartyConnectorStore(secrets: secrets);
      final ThirdPartyConnectorDef runway = thirdPartyDefById('runway')!;
      await expectLater(
        store.connect(runway, 'runway-new-key'),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      await expectLater(
        store.connect(thirdPartyDefById('suno')!, 'any-key'),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      // 存量条目列得出、逐个删得掉; comingSoon 密钥不读回。
      expect(await store.readKey('runway'), isNull);
      final List<ThirdPartyConnection> list = await store.listConnections();
      final ThirdPartyConnection shown =
          list.firstWhere((c) => c.def.id == 'runway');
      expect(shown.comingSoon, isTrue);
      expect(shown.accounts.single.accountId, 'acct-r1');
      await store.disconnectAccount(runway, 'acct-r1');
      expect(
        secrets.values.keys.where((String k) => k.contains('runway')),
        isEmpty,
      );
      expect(
        secrets.values.keys.where((String k) => k.contains('suno')),
        isEmpty,
      );
    });

    test('官方接口形状: 鉴权头只带密钥, Kling 业务码拒绝', () async {
      final Map<String, Object> bodies = <String, Object>{
        'elevenlabs': <String, Object>{
          'user_id': 'user-1',
          'subscription': <String, Object>{'tier': 'free'},
        },
        'replicate': <String, Object>{'username': 'octo'},
        'hugging-face': <String, Object>{'name': 'octo-hf'},
        'kling': <String, Object>{'code': 0, 'data': <Object>[]},
      };
      for (final MapEntry<String, Object> fam in bodies.entries) {
        final _RecordingAdapter adapter = _RecordingAdapter(
          (RequestOptions o) => (status: 200, body: fam.value),
        );
        final ThirdPartyVerifiedIdentity identity = await verifyThirdPartyKey(
          thirdPartyDefById(fam.key)!,
          fam.key == 'kling' ? 'ak-one:sk-one' : 'key-${fam.key}',
          dio: _dioWith(adapter),
        );
        expect(identity.stableId, isNotNull, reason: fam.key);
        final RequestOptions req = adapter.requests.single;
        expect(req.uri.toString(), isNot(contains('key-')), reason: fam.key);
        expect(req.uri.toString(), isNot(contains('sk-one')), reason: fam.key);
        if (fam.key == 'elevenlabs') {
          expect(req.headers['xi-api-key'], 'key-elevenlabs');
          expect(identity.stableId, 'elevenlabs:user:user-1');
        } else if (fam.key == 'kling') {
          expect(
            (req.headers['Authorization'] as String).startsWith('Bearer '),
            isTrue,
          );
          expect(req.headers['Authorization'], isNot(contains('sk-one')));
          expect(identity.stableId, klingStableId('ak-one:sk-one'));
        } else {
          expect(req.headers['Authorization'], 'Bearer key-${fam.key}');
        }
      }
      // Kling 业务失败 HTTP 200 + code 非 0: 拒绝。
      final _RecordingAdapter badCode = _RecordingAdapter(
        (RequestOptions o) =>
            (status: 200, body: <String, Object>{'code': 1002}),
      );
      await expectLater(
        verifyThirdPartyKey(
          thirdPartyDefById('kling')!,
          'ak-one:sk-one',
          dio: _dioWith(badCode),
        ),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      // Kling 格式不对不发请求; Runway 校验兜底不发请求。
      final _RecordingAdapter noReq = _RecordingAdapter(
        (RequestOptions o) => (status: 200, body: <String, Object>{}),
      );
      await expectLater(
        verifyThirdPartyKey(
          thirdPartyDefById('kling')!,
          'only-one-key',
          dio: _dioWith(noReq),
        ),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      await expectLater(
        verifyThirdPartyKey(
          thirdPartyDefById('runway')!,
          'runway-key',
          dio: _dioWith(noReq),
        ),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      expect(noReq.requests, isEmpty);
    });
  });
}
