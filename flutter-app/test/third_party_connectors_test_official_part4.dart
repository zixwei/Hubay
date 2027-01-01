part of 'third_party_connectors_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerThirdPartyConnectorsTestOfficialPart4() {
  group('第 2 批 B1/B2 回归 (wuse FAIL)', () {
    // 每家合法整串凭据与只有 label 没有稳定 id 的 200 响应。
    final Map<String, ({String key, Object labelOnly})> families =
        <String, ({String key, Object labelOnly})>{
      'dropbox': (
        key: 'db-tok',
        labelOnly: <String, Object>{'email': 'db@example.com'},
      ),
      'airtable': (
        key: 'pat-tok',
        labelOnly: <String, Object>{'email': 'at@example.com'},
      ),
      'jira': (
        key: 'team.atlassian.net|a@example.com|jira-tok',
        labelOnly: <String, Object>{'displayName': 'Octo'},
      ),
      'linear': (
        key: 'lin_api_x',
        labelOnly: <String, Object>{
          'data': <String, Object>{
            'viewer': <String, Object>{'email': 'lin@example.com'},
          },
        },
      ),
      'asana': (
        key: 'as-tok',
        labelOnly: <String, Object>{
          'data': <String, Object>{'email': 'as@example.com'},
        },
      ),
      'trello': (
        key: 'trello-key|trello-tok',
        labelOnly: <String, Object>{'username': 'octo'},
      ),
      'gitlab': (
        key: 'glpat-x',
        labelOnly: <String, Object>{'username': 'octo'},
      ),
      'figma': (
        key: 'figd_x',
        labelOnly: <String, Object>{'email': 'fig@example.com'},
      ),
    };

    test('B1: 200+坏形状/只有 label 无稳定 id, 八家全拒绝且零落盘', () async {
      final List<Object?> badBodies = <Object?>[
        <String, Object>{},
        '<html>portal</html>',
        <Object>[],
        null,
        <String, Object>{
          'account_id': 1,
          'id': true,
          'accountId': 2,
          'email': 3,
          'displayName': 4,
          'username': 5,
          'handle': 6,
          'data': <String, Object>{
            'gid': 7,
            'email': 8,
            'viewer': <String, Object>{'id': 9, 'email': 10},
          },
        },
        <String, Object>{
          'account_id': '  ',
          'id': ' ',
          'accountId': '',
          'email': ' ',
          'displayName': ' ',
          'username': ' ',
          'handle': ' ',
          'data': <String, Object>{
            'gid': ' ',
            'email': ' ',
            'viewer': <String, Object>{'id': ' ', 'email': ' '},
          },
        },
      ];
      for (final MapEntry<String, ({String key, Object labelOnly})> fam
          in families.entries) {
        for (final Object? body in <Object?>[...badBodies, fam.value.labelOnly]) {
          final _MemorySecretStore secrets = _MemorySecretStore();
          final _RecordingAdapter adapter = _RecordingAdapter(
            (RequestOptions o) => (status: 200, body: body),
          );
          final Dio dio = _dioWith(adapter);
          final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
            secrets: secrets,
            verifier: (ThirdPartyConnectorDef def, String key) =>
                verifyThirdPartyKey(def, key, dio: dio),
          );
          await expectLater(
            store.connect(thirdPartyDefById(fam.key)!, fam.value.key),
            throwsA(isA<ThirdPartyConnectException>()),
            reason: '${fam.key} body=$body',
          );
          expect(secrets.values, isEmpty, reason: '${fam.key} body=$body');
        }
      }
    });

    test('B2: Jira 同名双账号不覆盖, 改名重连不重复', () async {
      final _MemorySecretStore secrets = _MemorySecretStore();
      final List<Object> bodies = <Object>[
        <String, Object>{'accountId': 'acct-1', 'displayName': 'Octo'},
        <String, Object>{'accountId': 'acct-2', 'displayName': 'Octo'},
        <String, Object>{'accountId': 'acct-1', 'displayName': 'Renamed'},
      ];
      int seq = 0;
      final _RecordingAdapter adapter = _RecordingAdapter(
        (RequestOptions o) => (status: 200, body: bodies[seq++]),
      );
      final Dio dio = _dioWith(adapter);
      final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
        secrets: secrets,
        verifier: (ThirdPartyConnectorDef def, String key) =>
            verifyThirdPartyKey(def, key, dio: dio),
      );
      final ThirdPartyConnectorDef jira = thirdPartyDefById('jira')!;
      await store.connect(jira, 'team.atlassian.net|a@example.com|tok-1');
      ThirdPartyConnection conn =
          await store.connect(jira, 'team.atlassian.net|b@example.com|tok-2');
      expect(conn.accounts.length, 2);
      expect(
        conn.accounts.map((ThirdPartyAccount a) => a.stableId),
        containsAll(<String>[
          'team.atlassian.net|acct-1',
          'team.atlassian.net|acct-2',
        ]),
      );
      final String id1 = conn.accounts
          .firstWhere(
            (ThirdPartyAccount a) =>
                a.stableId == 'team.atlassian.net|acct-1',
          )
          .accountId;
      final String id2 = conn.accounts
          .firstWhere(
            (ThirdPartyAccount a) =>
                a.stableId == 'team.atlassian.net|acct-2',
          )
          .accountId;
      expect(await store.readKey('jira', accountId: id1), contains('tok-1'));
      expect(await store.readKey('jira', accountId: id2), contains('tok-2'));
      // 同账号改 displayName 后重连: 仍 2 条, label 更新, 密钥更新。
      conn =
          await store.connect(jira, 'team.atlassian.net|a@example.com|tok-1b');
      expect(conn.accounts.length, 2);
      expect(
        conn.accounts
            .firstWhere((ThirdPartyAccount a) => a.accountId == id1)
            .accountLabel,
        'Renamed · team.atlassian.net',
      );
      expect(await store.readKey('jira', accountId: id1), contains('tok-1b'));
      expect(await store.readKey('jira', accountId: id2), contains('tok-2'));
    });

    test('B2: 旧数据迁移补稳定 id; 同名多条旧记录不乱合并', () async {
      final _MemorySecretStore secrets = _MemorySecretStore();
      secrets.values['third_party_connector.gitlab.accounts'] =
          '[{"id":"acct-old","label":"octo"}]';
      secrets.values['third_party_connector.gitlab.account.acct-old.key'] =
          'old-key';
      final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
        secrets: secrets,
        verifier: (ThirdPartyConnectorDef def, String key) async =>
            const ThirdPartyVerifiedIdentity(label: 'octo', stableId: '42'),
      );
      ThirdPartyConnection conn =
          await store.connect(thirdPartyDefById('gitlab')!, 'new-key');
      expect(conn.accounts.length, 1);
      expect(conn.accounts.single.accountId, 'acct-old');
      expect(conn.accounts.single.stableId, '42');
      expect(await store.readKey('gitlab'), 'new-key');

      // 同名两条旧记录: 不猜哪条是本人, 新增带稳定 id 的条目。
      final _MemorySecretStore secrets2 = _MemorySecretStore();
      secrets2.values['third_party_connector.gitlab.accounts'] =
          '[{"id":"a1","label":"octo"},{"id":"a2","label":"octo"}]';
      final ThirdPartyConnectorStore store2 = ThirdPartyConnectorStore(
        secrets: secrets2,
        verifier: (ThirdPartyConnectorDef def, String key) async =>
            const ThirdPartyVerifiedIdentity(label: 'octo', stableId: '42'),
      );
      conn = await store2.connect(thirdPartyDefById('gitlab')!, 'new-key');
      expect(conn.accounts.length, 3);
      expect(
        conn.accounts
            .where((ThirdPartyAccount a) => a.stableId == '42')
            .length,
        1,
      );
    });

    test('次要: label 清洗限长, Jira DNS/邮箱, 零宽令牌, Canva readKey', () async {
      expect(cleanThirdPartyLabel('a\nb\u200Bc\u0000d'), 'a b c d');
      final String long = cleanThirdPartyLabel('x' * 100000)!;
      expect(long.runes.length, 128);
      expect(cleanThirdPartyStableId(' \u200B'), isNull);
      expect(gitlabStableId(<String, Object>{'id': 42}), '42');
      expect(gitlabStableId(<String, Object>{'id': '42'}), isNull);
      expect(gitlabStableId(<String, Object>{'id': 4.2}), isNull);
      // Jira 站点标签 DNS 合法性与邮箱形状。
      expect(
        jiraCredentialParts('team-.atlassian.net|a@example.com|tok'),
        isNull,
      );
      expect(
        jiraCredentialParts('${'a' * 64}.atlassian.net|a@example.com|tok'),
        isNull,
      );
      expect(jiraCredentialParts('team.atlassian.net|@|tok'), isNull);
      expect(jiraCredentialParts('team.atlassian.net|a@b|tok'), isNull);
      expect(
        jiraCredentialParts('team.atlassian.net|a@example.com|tok\u200B'),
        isNull,
      );
      expect(trelloCredentialParts('key|tok\u200B'), isNull);

      // 令牌含零宽字符本地拒绝, 不落盘。
      final _MemorySecretStore secrets = _MemorySecretStore();
      final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
        secrets: secrets,
        verifier: (ThirdPartyConnectorDef def, String key) async =>
            const ThirdPartyVerifiedIdentity(label: 'octo', stableId: '1'),
      );
      await expectLater(
        store.connect(thirdPartyDefById('gitlab')!, 'glpat-\u200Bx'),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      expect(secrets.values, isEmpty);

      // Canva 残留索引也读不回密钥。
      secrets.values['third_party_connector.canva.accounts'] =
          '[{"id":"acct-1","label":"x"}]';
      secrets.values['third_party_connector.canva.account.acct-1.key'] =
          'residue-key';
      expect(await store.readKey('canva'), isNull);
    });
  });

}
