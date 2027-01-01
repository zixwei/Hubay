part of 'third_party_connectors_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerThirdPartyConnectorsTestOfficialPart2() {
  group('官方校验 (假 HTTP 层)', () {
    test('次要: 令牌归一化/控制字符/Zoom 403/WhatsApp 190/label 净化', () async {
      // Discord Bearer 前缀不发请求直接拒绝。
      final _ScriptedAdapter discord = _ScriptedAdapter(
        <String, (int, Object?)>{},
      );
      await expectLater(
        verifyThirdPartyKey(
          thirdPartyDefById('discord')!,
          'Bearer personal-token',
          dio: _scriptedDio(discord),
        ),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      expect(discord.requests, isEmpty);
      // 控制字符显式预检, 不发请求。
      for (final (String, String) c in <(String, String)>[
        ('discord', 'tok\nen'),
        ('zoom', 'tok\ren'),
        ('microsoft-365', 'tok\x00en'),
        ('whatsapp', '1234567890:EAA\ntoken'),
      ]) {
        final _ScriptedAdapter a =
            _ScriptedAdapter(<String, (int, Object?)>{});
        await expectLater(
          verifyThirdPartyKey(
            thirdPartyDefById(c.$1)!,
            c.$2,
            dio: _scriptedDio(a),
          ),
          throwsA(isA<ThirdPartyConnectException>()),
          reason: c.$1,
        );
        expect(a.requests, isEmpty, reason: c.$1);
      }
      // Zoom/MS 误粘 Bearer 前缀归一化, 不叠前缀。
      final _ScriptedAdapter zoom = _ScriptedAdapter(
        <String, (int, Object?)>{
          'api.zoom.us/v2/users/me': (
            200,
            <String, Object?>{'id': 'z1'},
          ),
        },
      );
      expect(
        (await verifyThirdPartyKey(
          thirdPartyDefById('zoom')!,
          'bearer zoom-secret',
          dio: _scriptedDio(zoom),
        ))
            .label,
        'z1',
      );
      expect(zoom.requests.single.headers['Authorization'], 'Bearer zoom-secret');
      final _ScriptedAdapter graph = _ScriptedAdapter(
        <String, (int, Object?)>{
          'graph.microsoft.com/v1.0/me': (
            200,
            <String, Object?>{'id': 'u1', 'mail': 'a@contoso.com'},
          ),
        },
      );
      await verifyThirdPartyKey(
        thirdPartyDefById('microsoft-365')!,
        'Bearer graph-secret',
        dio: _scriptedDio(graph),
      );
      expect(
        graph.requests.single.headers['Authorization'],
        'Bearer graph-secret',
      );
      // Zoom 403 报缺 scope, 不误报过期。
      final _ScriptedAdapter zoom403 = _ScriptedAdapter(
        <String, (int, Object?)>{
          'api.zoom.us/v2/users/me': (403, <String, Object?>{}),
        },
      );
      await expectLater(
        verifyThirdPartyKey(
          thirdPartyDefById('zoom')!,
          'zoom-secret',
          dio: _scriptedDio(zoom403),
        ),
        throwsA(
          isA<ThirdPartyConnectException>().having(
            (ThirdPartyConnectException e) => e.message,
            'message',
            allOf(
              contains('user:read:admin'),
              contains('user:read:user'),
              isNot(contains('1 小时过期')),
            ),
          ),
        ),
      );
      // WhatsApp 400 code 190 指向令牌无效/过期。
      final _ScriptedAdapter wa190 = _ScriptedAdapter(
        <String, (int, Object?)>{
          'graph.facebook.com/v26.0/1234567890': (
            400,
            <String, Object?>{
              'error': <String, Object?>{'code': 190, 'message': 'expired'},
            },
          ),
        },
      );
      await expectLater(
        verifyThirdPartyKey(
          thirdPartyDefById('whatsapp')!,
          '1234567890:EAA-secret',
          dio: _scriptedDio(wa190),
        ),
        throwsA(
          isA<ThirdPartyConnectException>().having(
            (ThirdPartyConnectException e) => e.message,
            'message',
            allOf(contains('令牌无效或已过期'), isNot(contains('EAA-secret'))),
          ),
        ),
      );
      // label 净化: 控制字符/RTL override 去掉, 超长截断 80。
      expect(sanitizeAccountLabel('a\x00b\u202Ec\u2066d'), 'a bcd');
      expect(sanitizeAccountLabel('\u202E\x01'), isNull);
      expect(sanitizeAccountLabel('x' * 200)!.length, 80);
      expect(
        discordAccountLabel(<String, Object>{
          'id': '1',
          'username': 'bot\u202Ename',
          'bot': true,
        }),
        'botname',
      );
    });

    test('Slack 已有核对: auth.test ok:false 即拒绝 (HTTP 200 也不放行)', () async {
      final _ScriptedAdapter adapter = _ScriptedAdapter(
        <String, (int, Object?)>{
          'slack.com/api/auth.test': (
            200,
            <String, Object?>{'ok': false, 'error': 'invalid_auth'},
          ),
        },
      );
      await expectLater(
        verifyThirdPartyKey(
          thirdPartyDefById('slack')!,
          'xoxb-secret',
          dio: _scriptedDio(adapter),
        ),
        throwsA(
          isA<ThirdPartyConnectException>().having(
            (ThirdPartyConnectException e) => e.message,
            'message',
            isNot(contains('xoxb-secret')),
          ),
        ),
      );
      expect(
        adapter.requests.single.headers['Authorization'],
        'Bearer xoxb-secret',
      );
    });

    test('R1 随修变体矩阵: m3 Slack 空身份/m5 Cf 全集/m6 code190 形态', () async {
      // m5: Cf 格式控制符全集 (具名 200B/2060 + 兄弟变体)
      // 在三处规范化入口同口径: label 剥净为空, stable 拒绝,
      // sanitize 剥净为空; 混在可见字符里只剥 Cf 不拒连接。
      const List<String> cfOnly = <String>[
        '\u200B', '\u200C', '\u200D', '\u200E', '\u200F',
        '\u2060', '\u2061', '\u2064', '\u2066', '\u2069', '\u206F',
        '\u202A', '\u202E', '\uFEFF', '\u00AD', '\u061C', '\u180E',
        '\uFFF9', '\uFFFB', '\u200B\u2060\uFEFF',
        // m7 补全段 (wuse 四审探针漏检 19 码点 + 兄弟):
        '\u0600', '\u0605', '\u06DD', '\u070F', '\u0890',
        '\u0891', '\u08E2', '\u2065',
        '\u{110BD}', '\u{110CD}', '\u{13430}', '\u{1343F}',
        '\u{1BCA0}', '\u{1BCA3}', '\u{1D173}', '\u{1D17A}',
        '\u{E0001}', '\u{E0020}', '\u{E007F}',
      ];
      for (final String cf in cfOnly) {
        expect(cleanThirdPartyLabel(cf), isNull, reason: cf.codeUnits.toString());
        expect(sanitizeAccountLabel(cf), isNull, reason: cf.codeUnits.toString());
        expect(cleanThirdPartyStableId('id${cf}x'), isNull,
            reason: cf.codeUnits.toString());
        expect(hasBadCredentialChars('tok${cf}en'), isTrue,
            reason: cf.codeUnits.toString());
      }
      expect(cleanThirdPartyLabel('张\u200B三\u2060'), '张 三');
      expect(sanitizeAccountLabel('张\u200B三\u2060'), '张三');
      expect(sanitizeAccountLabel('a\u0085b\u2028c'), 'a b c');
      // 合法路径零误拦: 中文/阿拉伯/希伯来名与普通 stable id 原样。
      expect(cleanThirdPartyLabel('张三'), '张三');
      expect(sanitizeAccountLabel('أحمد'), 'أحمد');
      expect(sanitizeAccountLabel('דוד'), 'דוד');
      expect(cleanThirdPartyStableId('T1|U1'), 'T1|U1');
      expect(hasBadCredentialChars('xoxb-123-abc'), isFalse);

      // m3: Slack ok:true 但 label/stable 皆空 (含零宽-only
      // 字段) 拒绝不落盘; 任一在场放行 (合法零误拦)。
      Future<ThirdPartyVerifiedIdentity> slackVerify(
        Map<String, Object?> body,
      ) => verifyThirdPartyKey(
            thirdPartyDefById('slack')!,
            'xoxb-secret',
            dio: _scriptedDio(_ScriptedAdapter(
              <String, (int, Object?)>{
                'slack.com/api/auth.test': (200, body),
              },
            )),
          );
      for (final Map<String, Object?> body in <Map<String, Object?>>[
        <String, Object?>{'ok': true},
        <String, Object?>{'ok': true, 'team': '', 'user': '  '},
        <String, Object?>{'ok': true, 'team': '\u200B', 'user': '\u2060'},
        <String, Object?>{'ok': true, 'team_id': 'T1'},
        <String, Object?>{'ok': true, 'user_id': 'U1'},
        <String, Object?>{
          'ok': true, 'team': 123, 'user': true,
          'team_id': 123, 'user_id': null,
        },
      ]) {
        await expectLater(
          slackVerify(body),
          throwsA(isA<ThirdPartyConnectException>()),
          reason: body.toString(),
        );
      }
      final ThirdPartyVerifiedIdentity labelOnly = await slackVerify(
        <String, Object?>{'ok': true, 'team': 'Acme', 'user': 'alice'},
      );
      expect(labelOnly.label, 'Acme · alice');
      expect(labelOnly.stableId, isNull);
      final ThirdPartyVerifiedIdentity stableOnly = await slackVerify(
        <String, Object?>{
          'ok': true, 'team': '\u200B', 'team_id': 'T1', 'user_id': 'U1',
        },
      );
      expect(stableOnly.label, isNull);
      expect(stableOnly.stableId, 'T1|U1');
      final ThirdPartyVerifiedIdentity both = await slackVerify(
        <String, Object?>{
          'ok': true, 'team': 'Acme', 'user': 'alice',
          'team_id': 'T1', 'user_id': 'U1',
        },
      );
      expect(both.label, 'Acme · alice');
      expect(both.stableId, 'T1|U1');

      // m6: WhatsApp code 190 的 int/double/字符串形态都
      // 指向令牌无效; 其他 code/畸形形状落通用文案不误判。
      Future<String> waMessage(Object? code) async {
        try {
          await verifyThirdPartyKey(
            thirdPartyDefById('whatsapp')!,
            '1234567890:EAA-secret',
            dio: _scriptedDio(_ScriptedAdapter(
              <String, (int, Object?)>{
                'graph.facebook.com/v26.0/1234567890': (
                  400,
                  <String, Object?>{
                    'error': <String, Object?>{'code': code},
                  },
                ),
              },
            )),
          );
          return 'NO-THROW';
        } on ThirdPartyConnectException catch (e) {
          return e.message;
        }
      }
      for (final Object? code in <Object?>[190, 190.0, '190', ' 190 ', '190.0']) {
        expect(await waMessage(code), contains('令牌无效或已过期'),
            reason: '$code');
      }
      for (final Object? code in <Object?>[4, '80004', 'abc', null, true]) {
        final String msg = await waMessage(code);
        expect(msg, contains('Phone Number ID'), reason: '$code');
        expect(msg, isNot(contains('EAA-secret')), reason: '$code');
      }
    });

    test('合 main 变体: connect 归一化/稳定去重/Slack stableId', () async {
      // 归一化层: 误粘 Bot/Bearer 前缀经 connect 入口剥掉,
      // 不被空白门误拒, 存的也是归一化凭据。
      expect(normalizeThirdPartyCredential('discord', 'Bot tok'), 'tok');
      expect(normalizeThirdPartyCredential('discord', 'bot bot tok'), 'tok');
      expect(normalizeThirdPartyCredential('zoom', 'Bearer tok'), 'tok');
      expect(
        normalizeThirdPartyCredential('whatsapp', '123:Bearer tok'),
        '123:tok',
      );
      expect(
        normalizeThirdPartyCredential('github', 'Bearer tok'),
        'Bearer tok',
      );
      expect(
        () => normalizeThirdPartyCredential('discord', 'Bearer tok'),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      final _MemorySecretStore secrets = _MemorySecretStore();
      final List<String> seenKeys = <String>[];
      final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
        secrets: secrets,
        verifier: (ThirdPartyConnectorDef def, String key) async {
          seenKeys.add(key);
          return const ThirdPartyVerifiedIdentity(
            label: 'fleetbot',
            stableId: 'discord:user:123456789',
          );
        },
      );
      final ThirdPartyConnectorDef discord = thirdPartyDefById('discord')!;
      ThirdPartyConnection conn = await store.connect(discord, 'Bot tok-1');
      expect(seenKeys, <String>['tok-1']);
      expect(await store.readKey('discord'), 'tok-1');
      expect(conn.accounts.single.stableId, 'discord:user:123456789');
      // 同稳定 id 换令牌重连只更新自己, 不新增条目。
      conn = await store.connect(discord, 'bot tok-2');
      expect(conn.accounts.length, 1);
      expect(await store.readKey('discord'), 'tok-2');
      // 通讯类无稳定 id 不落盘 (connectVerified 显式路径同门)。
      await expectLater(
        store.connectVerified(discord, 'tok-3', label: 'fleetbot'),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      expect(await store.readKey('discord'), 'tok-2');
      // Slack: team_id|user_id 作稳定 id; 缺失时 ok:true 仍可连
      // 但 stableId 为空, 不冒充身份确认。
      expect(
        slackStableId(<String, Object>{
          'ok': true,
          'team_id': 'T1',
          'user_id': 'U1',
        }),
        'T1|U1',
      );
      expect(slackStableId(<String, Object>{'ok': true}), isNull);
      expect(
        slackStableId(<String, Object>{
          'ok': false,
          'team_id': 'T1',
          'user_id': 'U1',
        }),
        isNull,
      );
      final _ScriptedAdapter slackOk = _ScriptedAdapter(
        <String, (int, Object?)>{
          'slack.com/api/auth.test': (
            200,
            <String, Object?>{
              'ok': true,
              'team': 'Fleet',
              'user': 'bot',
              'team_id': 'T1',
              'user_id': 'U1',
            },
          ),
        },
      );
      final ThirdPartyVerifiedIdentity slackIdentity =
          await verifyThirdPartyKey(
        thirdPartyDefById('slack')!,
        'xoxb-secret',
        dio: _scriptedDio(slackOk),
      );
      expect(slackIdentity.stableId, 'T1|U1');
      expect(slackIdentity.label, isNotNull);
    });
  });
}
