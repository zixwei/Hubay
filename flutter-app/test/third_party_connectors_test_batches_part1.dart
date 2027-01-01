part of 'third_party_connectors_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerThirdPartyConnectorsTestBatchesPart1() {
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

    test('标识解析: 展示与稳定 id 拆分, 不展示密钥字段', () {
      expect(
        runwayAccountLabel(<String, Object>{'creditBalance': 1250}),
        '剩余额度 1250 credits',
      );
      expect(runwayAccountLabel(<String, Object>{}), isNull);
      expect(
        elevenLabsAccountLabel(<String, Object>{
          'subscription': <String, Object>{'tier': 'creator'},
          'xi_api_key': 'sk-should-not-show',
        }),
        '套餐 creator',
      );
      expect(
        elevenLabsStableId(<String, Object>{
          'user_id': 'user-1',
          'subscription': <String, Object>{'tier': 'free'},
        }),
        'elevenlabs:user:user-1',
      );
      // 缺 user_id / 空白 user_id: 稳定 id 为空, 上层拒绝保存。
      expect(
        elevenLabsStableId(<String, Object>{
          'subscription': <String, Object>{'tier': 'free'},
        }),
        isNull,
      );
      expect(elevenLabsStableId(<String, Object>{'user_id': '  '}), isNull);
      expect(elevenLabsStableId('nope'), isNull);
      // Replicate/HF: 显示名回退只作展示, 稳定 id 只认
      // username/name (B2: name/fullname-only 不得当身份)。
      expect(
        replicateAccountLabel(
          <String, Object>{'username': 'octo', 'name': 'Octo'},
        ),
        'octo',
      );
      expect(
        replicateAccountLabel(<String, Object>{'name': 'Octo'}),
        'Octo',
      );
      expect(
        replicateStableId(<String, Object>{'username': 'octo'}),
        'octo',
      );
      expect(
        replicateStableId(<String, Object>{'name': 'Octo'}),
        isNull,
      );
      expect(
        huggingFaceAccountLabel(
          <String, Object>{'name': 'octo-hf', 'fullname': 'Octo HF'},
        ),
        'octo-hf',
      );
      expect(
        huggingFaceAccountLabel(
          <String, Object>{'fullname': 'Octo HF', 'email': 'o@x.com'},
        ),
        'Octo HF',
      );
      expect(
        huggingFaceStableId(<String, Object>{'name': 'octo-hf'}),
        'octo-hf',
      );
      expect(
        huggingFaceStableId(
          <String, Object>{'fullname': 'Octo HF', 'email': 'o@x.com'},
        ),
        isNull,
      );
      expect(huggingFaceAccountLabel('nope'), isNull);
    });

    test('Kling 凭据拆分与官方 JWT 形状', () {
      final ({String accessKey, String secretKey})? credential =
          parseKlingCredential(' ak-test : sk-test ');
      expect(credential!.accessKey, 'ak-test');
      expect(credential.secretKey, 'sk-test');
      expect(parseKlingCredential('only-one-key'), isNull);
      expect(parseKlingCredential(':sk'), isNull);
      expect(parseKlingCredential('ak:'), isNull);
      expect(parseKlingCredential('ak\u200B:sk'), isNull);

      final String jwt =
          klingJwtToken('ak-test', 'sk-test', nowSeconds: 1700000000);
      final List<String> parts = jwt.split('.');
      expect(parts.length, 3);
      Map<String, Object?> decode(String segment) =>
          (jsonDecode(utf8.decode(
                  base64Url.decode(base64Url.normalize(segment))))
              as Map)
              .cast<String, Object?>();
      expect(decode(parts[0]), <String, Object?>{
        'alg': 'HS256',
        'typ': 'JWT',
      });
      expect(decode(parts[1]), <String, Object?>{
        'iss': 'ak-test',
        'exp': 1700001800,
        'nbf': 1699999995,
      });
      // 签名段是 32 字节 HMAC-SHA256, 且不含 SecretKey 原文。
      expect(base64Url.decode(base64Url.normalize(parts[2])).length, 32);
      expect(jwt, isNot(contains('sk-test')));
      // 稳定 id 是 AccessKey 哈希, 不含原文, 换 SK 不变。
      expect(klingStableId('ak-test:sk-1'), klingStableId('ak-test:sk-2'));
      expect(klingStableId('ak-test:sk-1'), isNot(contains('ak-test')));
    });

    test('ElevenLabs 同套餐异账号不覆盖, 同账号换套餐只更新自己', () async {
      final _MemorySecretStore secrets = _MemorySecretStore();
      final Map<String, ThirdPartyVerifiedIdentity> byKey =
          <String, ThirdPartyVerifiedIdentity>{
        'el-key-a': eleven('user-a', 'free'),
        'el-key-b': eleven('user-b', 'free'),
        'el-key-a2': eleven('user-a', 'creator'),
      };
      final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
        secrets: secrets,
        verifier: (ThirdPartyConnectorDef def, String key) async =>
            byKey[key]!,
      );
      final ThirdPartyConnectorDef def = thirdPartyDefById('elevenlabs')!;
      await store.connect(def, 'el-key-a');
      ThirdPartyConnection conn = await store.connect(def, 'el-key-b');
      // 两个 free 账号展示相同但稳定 id 不同: 两条都在, 密钥不丢。
      expect(conn.accounts.length, 2);
      expect(
        conn.accounts.map((a) => a.accountLabel).toSet(),
        <String>{'套餐 free'},
      );
      final String idA = conn.accounts
          .firstWhere((a) => a.stableId == 'elevenlabs:user:user-a')
          .accountId;
      final String idB = conn.accounts
          .firstWhere((a) => a.stableId == 'elevenlabs:user:user-b')
          .accountId;
      expect(await store.readKey('elevenlabs', accountId: idA), 'el-key-a');
      expect(await store.readKey('elevenlabs', accountId: idB), 'el-key-b');
      // 同 user_id 换密钥+套餐变化: 只更新自己, 不新增不覆盖别人。
      conn = await store.connect(def, 'el-key-a2');
      expect(conn.accounts.length, 2);
      expect(await store.readKey('elevenlabs', accountId: idA), 'el-key-a2');
      expect(await store.readKey('elevenlabs', accountId: idB), 'el-key-b');
      expect(
        conn.accounts.firstWhere((a) => a.accountId == idA).accountLabel,
        '套餐 creator',
      );
      // 稳定 id 落盘 (stableId 键), 重读仍在; 密钥字段不进索引。
      final List<ThirdPartyConnection> list = await store.listConnections();
      expect(
        list
            .firstWhere((c) => c.def.id == 'elevenlabs')
            .accounts
            .map((a) => a.stableId),
        containsAll(<String>[
          'elevenlabs:user:user-a',
          'elevenlabs:user:user-b',
        ]),
      );
      final String? index =
          secrets.values['third_party_connector.elevenlabs.accounts'];
      expect(index, contains('"stableId"'));
      expect(index, isNot(contains('sk-should-not-show')));
    });

    test('B2: Replicate/HF 只有显示名无稳定 id, 异密钥同名也拒绝零落盘',
        () async {
      // wuse 探针 F2/F3: name-only / fullname-only 响应下, 两把
      // 不同密钥同显示名曾互相覆盖 (count=1)。现在两把都拒绝。
      final Map<String, Object> nameOnly = <String, Object>{
        'replicate': <String, Object>{'name': 'Same Name'},
        'hugging-face': <String, Object>{
          'fullname': 'Same Name',
          'email': 'same@example.com',
        },
        'elevenlabs': <String, Object>{
          'subscription': <String, Object>{'tier': 'free'},
        },
      };
      for (final MapEntry<String, Object> fam in nameOnly.entries) {
        final _MemorySecretStore secrets = _MemorySecretStore();
        final _RecordingAdapter adapter = _RecordingAdapter(
          (RequestOptions o) => (status: 200, body: fam.value),
        );
        final Dio dio = _dioWith(adapter);
        final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
          secrets: secrets,
          verifier: (ThirdPartyConnectorDef def, String key) =>
              verifyThirdPartyKey(def, key, dio: dio),
        );
        for (final String key in <String>['key-one', 'key-two']) {
          await expectLater(
            store.connect(thirdPartyDefById(fam.key)!, key),
            throwsA(isA<ThirdPartyConnectException>()),
            reason: '${fam.key} $key',
          );
        }
        expect(secrets.values, isEmpty, reason: fam.key);
      }
      // 显式落盘路径同样 fail-closed: 只有 label 不给 stableId。
      final _MemorySecretStore secrets2 = _MemorySecretStore();
      final ThirdPartyConnectorStore store2 =
          ThirdPartyConnectorStore(secrets: secrets2);
      await expectLater(
        store2.connectVerified(
          thirdPartyDefById('replicate')!,
          'key-x',
          label: 'Same Name',
        ),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      expect(secrets2.values, isEmpty);
    });

    test('B2: Replicate/HF 同显示名异 username/name 不覆盖', () async {
      final Map<String, List<Object>> bodies = <String, List<Object>>{
        'replicate': <Object>[
          <String, Object>{'username': 'octo-a', 'name': 'Same Name'},
          <String, Object>{'username': 'octo-b', 'name': 'Same Name'},
        ],
        'hugging-face': <Object>[
          <String, Object>{'name': 'octo-a', 'fullname': 'Same Name'},
          <String, Object>{'name': 'octo-b', 'fullname': 'Same Name'},
        ],
      };
      for (final MapEntry<String, List<Object>> fam in bodies.entries) {
        final _MemorySecretStore secrets = _MemorySecretStore();
        int seq = 0;
        final _RecordingAdapter adapter = _RecordingAdapter(
          (RequestOptions o) => (status: 200, body: fam.value[seq++]),
        );
        final Dio dio = _dioWith(adapter);
        final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
          secrets: secrets,
          verifier: (ThirdPartyConnectorDef def, String key) =>
              verifyThirdPartyKey(def, key, dio: dio),
        );
        final ThirdPartyConnectorDef def = thirdPartyDefById(fam.key)!;
        await store.connect(def, 'key-a');
        final ThirdPartyConnection conn = await store.connect(def, 'key-b');
        expect(conn.accounts.length, 2, reason: fam.key);
        expect(
          conn.accounts.map((a) => a.stableId).toSet(),
          <String>{'octo-a', 'octo-b'},
          reason: fam.key,
        );
        final String idA = conn.accounts
            .firstWhere((a) => a.stableId == 'octo-a')
            .accountId;
        final String idB = conn.accounts
            .firstWhere((a) => a.stableId == 'octo-b')
            .accountId;
        expect(await store.readKey(fam.key, accountId: idA), 'key-a');
        expect(await store.readKey(fam.key, accountId: idB), 'key-b');
      }
    });

    test('Kling 同凭据重连不新增, 异 AccessKey 独立, 索引无原文', () async {
      final _MemorySecretStore secrets = _MemorySecretStore();
      final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
        secrets: secrets,
        verifier: (ThirdPartyConnectorDef def, String key) async =>
            ThirdPartyVerifiedIdentity(
          label: '账号',
          stableId: klingStableId(key),
        ),
      );
      final ThirdPartyConnectorDef def = thirdPartyDefById('kling')!;
      await store.connect(def, 'ak-one:sk-one');
      ThirdPartyConnection conn = await store.connect(def, 'ak-one:sk-one');
      expect(conn.accounts.length, 1);
      conn = await store.connect(def, 'ak-two:sk-two');
      expect(conn.accounts.length, 2);
      // 同 AccessKey 换 SecretKey: 更新自己那条。
      conn = await store.connect(def, 'ak-one:sk-rotated');
      expect(conn.accounts.length, 2);
      final String idOne = conn.accounts
          .firstWhere((a) => a.stableId == klingStableId('ak-one:x'))
          .accountId;
      expect(
        await store.readKey('kling', accountId: idOne),
        'ak-one:sk-rotated',
      );
      final String? index =
          secrets.values['third_party_connector.kling.accounts'];
      expect(index, isNot(contains('ak-one')));
      expect(index, isNot(contains('sk-one')));
    });

    test('旧条目收编只认凭据证明, 不按展示值合并; 重复残留回收', () async {
      // Kling: 无稳定 id 的重复旧条目, 重连收编并回收残留密钥;
      // 换 SecretKey 也靠 AccessKey 哈希收编。
      final _MemorySecretStore secrets = _MemorySecretStore();
      secrets.values['third_party_connector.kling.accounts'] =
          '[{"id":"acct-old1"},{"id":"acct-old2"}]';
      secrets.values['third_party_connector.kling.account.acct-old1.key'] =
          'ak-one:sk-old';
      secrets.values['third_party_connector.kling.account.acct-old2.key'] =
          'ak-one:sk-old';
      final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
        secrets: secrets,
        verifier: (ThirdPartyConnectorDef def, String key) async =>
            ThirdPartyVerifiedIdentity(
          label: '账号',
          stableId: klingStableId(key),
        ),
      );
      final ThirdPartyConnection conn = await store.connect(
        thirdPartyDefById('kling')!,
        'ak-one:sk-new',
      );
      expect(conn.accounts.length, 1);
      expect(conn.accounts.single.stableId, klingStableId('ak-one:x'));
      expect(
        await store.readKey('kling', accountId: conn.accounts.single.accountId),
        'ak-one:sk-new',
      );
      expect(
        secrets.values.keys
            .where((String k) => k.contains('kling.account.'))
            .length,
        1,
      );

      // ElevenLabs: 旧条目 label 同为套餐 free 但密钥不同 (换了
      // 密钥), 不按套餐合并, 新增条目且旧密钥不丢。
      final _MemorySecretStore secrets2 = _MemorySecretStore();
      secrets2.values['third_party_connector.elevenlabs.accounts'] =
          '[{"id":"acct-old","label":"套餐 free"}]';
      secrets2.values['third_party_connector.elevenlabs.account.acct-old.key'] =
          'el-key-old';
      final ThirdPartyConnectorStore store2 = ThirdPartyConnectorStore(
        secrets: secrets2,
        verifier: (ThirdPartyConnectorDef def, String key) async =>
            eleven('user-a', 'free'),
      );
      final ThirdPartyConnection conn2 = await store2.connect(
        thirdPartyDefById('elevenlabs')!,
        'el-key-new',
      );
      expect(conn2.accounts.length, 2);
      expect(
        await store2.readKey('elevenlabs', accountId: 'acct-old'),
        'el-key-old',
      );

      // 同一把密钥重连: 凭据证明收编旧条目并补稳定 id, 不新增。
      final _MemorySecretStore secrets3 = _MemorySecretStore();
      secrets3.values['third_party_connector.elevenlabs.accounts'] =
          '[{"id":"acct-old","label":"套餐 free"}]';
      secrets3.values['third_party_connector.elevenlabs.account.acct-old.key'] =
          'el-key-a';
      final ThirdPartyConnectorStore store3 = ThirdPartyConnectorStore(
        secrets: secrets3,
        verifier: (ThirdPartyConnectorDef def, String key) async =>
            eleven('user-a', 'free'),
      );
      final ThirdPartyConnection conn3 = await store3.connect(
        thirdPartyDefById('elevenlabs')!,
        'el-key-a',
      );
      expect(conn3.accounts.length, 1);
      expect(conn3.accounts.single.accountId, 'acct-old');
      expect(conn3.accounts.single.stableId, 'elevenlabs:user:user-a');
    });

  });
}
