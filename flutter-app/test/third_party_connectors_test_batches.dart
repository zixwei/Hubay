part of 'third_party_connectors_test.dart';

// move-only 拆分: 第 5 批 B0-B2 回归/官方 logo 与自定义连接器 (原文件 2845-3872 行逐字搬移)。
void _registerBatchGroups() {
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
