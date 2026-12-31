part of 'third_party_connectors_test.dart';

// move-only 拆分: 官方校验/第 2 批协作/B1-B2 回归 (原文件 1445-2844 行逐字搬移)。
void _registerOfficialGroups() {
  group('官方校验 (假 HTTP 层)', () {
    test('Discord: Bot 前缀打官方 /users/@me', () async {
      final _ScriptedAdapter adapter = _ScriptedAdapter(
        <String, (int, Object?)>{
          'discord.com/api/v10/users/@me': (
            200,
            <String, Object?>{
              'id': '123456789',
              'username': 'fleetbot',
              'bot': true,
            },
          ),
        },
      );
      final ThirdPartyVerifiedIdentity identity = await verifyThirdPartyKey(
        thirdPartyDefById('discord')!,
        'discord-secret',
        dio: _scriptedDio(adapter),
      );
      expect(identity.label, 'fleetbot');
      expect(identity.stableId, 'discord:user:123456789');
      expect(
        adapter.requests.single.headers['Authorization'],
        'Bot discord-secret',
      );
    });

    test('Telegram: 官方 Bot API getMe, 格式不对不发请求', () async {
      final _ScriptedAdapter adapter = _ScriptedAdapter(
        <String, (int, Object?)>{
          'api.telegram.org/bot123456:AA-secret/getMe': (
            200,
            <String, Object?>{
              'ok': true,
              'result': <String, Object>{
                'id': 123456,
                'is_bot': true,
                'username': 'fleet_bot',
              },
            },
          ),
        },
      );
      final ThirdPartyVerifiedIdentity identity = await verifyThirdPartyKey(
        thirdPartyDefById('telegram')!,
        '123456:AA-secret',
        dio: _scriptedDio(adapter),
      );
      expect(identity.label, '@fleet_bot');
      expect(identity.stableId, 'telegram:bot:123456');
      await expectLater(
        verifyThirdPartyKey(
          thirdPartyDefById('telegram')!,
          'not a token',
          dio: _scriptedDio(adapter),
        ),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      expect(adapter.requests.length, 1);
    });

    test('WhatsApp: Cloud API 号码节点, 令牌只进 Bearer 头', () async {
      final _ScriptedAdapter adapter = _ScriptedAdapter(
        <String, (int, Object?)>{
          'graph.facebook.com/v26.0/1234567890': (
            200,
            <String, Object?>{
              'id': '1234567890',
              'verified_name': 'Fleet Shop',
              'display_phone_number': '+1 555-0100',
            },
          ),
        },
      );
      final ThirdPartyVerifiedIdentity identity = await verifyThirdPartyKey(
        thirdPartyDefById('whatsapp')!,
        '1234567890:EAA-secret',
        dio: _scriptedDio(adapter),
      );
      expect(identity.label, 'Fleet Shop · +1 555-0100');
      expect(identity.stableId, 'whatsapp:phone-number-id:1234567890');
      expect(
        adapter.requests.single.headers['Authorization'],
        'Bearer EAA-secret',
      );
      expect(
        adapter.requests.single.uri.toString(),
        isNot(contains('EAA-secret')),
      );
      // 格式不对: 不发请求, 报错不回显输入。
      await expectLater(
        verifyThirdPartyKey(
          thirdPartyDefById('whatsapp')!,
          'EAA-secret',
          dio: _scriptedDio(adapter),
        ),
        throwsA(
          isA<ThirdPartyConnectException>().having(
            (ThirdPartyConnectException e) => e.message,
            'message',
            isNot(contains('EAA-secret')),
          ),
        ),
      );
      expect(adapter.requests.length, 1);
    });

    test('Zoom: OAuth Bearer 打 /v2/users/me, 401 报过期', () async {
      final _ScriptedAdapter ok = _ScriptedAdapter(
        <String, (int, Object?)>{
          'api.zoom.us/v2/users/me': (
            200,
            <String, Object?>{'id': 'z1', 'email': 'a@example.com'},
          ),
        },
      );
      final ThirdPartyVerifiedIdentity zoomIdentity =
          await verifyThirdPartyKey(
        thirdPartyDefById('zoom')!,
        'zoom-secret',
        dio: _scriptedDio(ok),
      );
      expect(zoomIdentity.label, 'a@example.com');
      expect(zoomIdentity.stableId, 'zoom:user:z1');
      expect(ok.requests.single.headers['Authorization'], 'Bearer zoom-secret');
      final _ScriptedAdapter expired = _ScriptedAdapter(
        <String, (int, Object?)>{
          'api.zoom.us/v2/users/me': (401, <String, Object?>{}),
        },
      );
      await expectLater(
        verifyThirdPartyKey(
          thirdPartyDefById('zoom')!,
          'zoom-secret',
          dio: _scriptedDio(expired),
        ),
        throwsA(
          isA<ThirdPartyConnectException>().having(
            (ThirdPartyConnectException e) => e.message,
            'message',
            allOf(contains('1 小时过期'), isNot(contains('zoom-secret'))),
          ),
        ),
      );
    });

    test('Microsoft 365/Outlook/Teams: Graph /me + 服务权限探针', () async {
      final _ScriptedAdapter adapter = _ScriptedAdapter(
        <String, (int, Object?)>{
          'graph.microsoft.com/v1.0/me': (
            200,
            <String, Object?>{'id': 'u1', 'mail': 'a@contoso.com'},
          ),
          'graph.microsoft.com/v1.0/me/mailFolders/inbox': (
            200,
            <String, Object?>{'id': 'inbox1', 'displayName': 'Inbox'},
          ),
          'graph.microsoft.com/v1.0/me/joinedTeams': (
            200,
            <String, Object?>{'value': <Object?>[]},
          ),
        },
      );
      for (final String id in <String>[
        'microsoft-365',
        'outlook',
        'microsoft-teams',
      ]) {
        final ThirdPartyVerifiedIdentity identity =
            await verifyThirdPartyKey(
          thirdPartyDefById(id)!,
          'graph-secret',
          dio: _scriptedDio(adapter),
        );
        expect(identity.label, 'a@contoso.com', reason: id);
        expect(identity.stableId, 'microsoft:user:u1', reason: id);
      }
      final List<String> paths = adapter.requests
          .map((RequestOptions r) => r.uri.path)
          .toList();
      expect(paths, contains('/v1.0/me/mailFolders/inbox'));
      expect(paths, contains('/v1.0/me/joinedTeams'));
      // 只有 User.Read 的令牌连 Outlook: 探针 403, 报缺 Mail.ReadBasic。
      final _ScriptedAdapter noMail = _ScriptedAdapter(
        <String, (int, Object?)>{
          'graph.microsoft.com/v1.0/me': (
            200,
            <String, Object?>{'id': 'u1', 'mail': 'a@contoso.com'},
          ),
          'graph.microsoft.com/v1.0/me/mailFolders/inbox': (
            403,
            <String, Object?>{},
          ),
        },
      );
      await expectLater(
        verifyThirdPartyKey(
          thirdPartyDefById('outlook')!,
          'graph-secret',
          dio: _scriptedDio(noMail),
        ),
        throwsA(
          isA<ThirdPartyConnectException>().having(
            (ThirdPartyConnectException e) => e.message,
            'message',
            allOf(
              contains('Mail.ReadBasic'),
              isNot(contains('graph-secret')),
            ),
          ),
        ),
      );
    });

    test('B1/B2: 200 身份未确认一律拒绝且不落盘 (7 家)', () async {
      // 每家给一组 200 坏形状: 空对象/数组/HTML/error/类型错。
      final Map<String, List<Object?>> badBodies =
          <String, List<Object?>>{
        'discord': <Object?>[
          <String, Object?>{},
          <Object?>[],
          '<html>login</html>',
          <String, Object?>{
            'id': '1',
            'username': 'realperson',
            'bot': false,
          },
          <String, Object?>{'id': '1', 'username': 'x'},
          <String, Object?>{'username': 'x', 'bot': true},
          <String, Object?>{'id': 1, 'username': 'x', 'bot': true},
          <String, Object?>{
            'message': '401: Unauthorized',
            'code': 0,
          },
        ],
        'telegram': <Object?>[
          <String, Object?>{'ok': true, 'result': 'fleet_bot'},
          <String, Object?>{'ok': true, 'result': <String, Object?>{}},
          <String, Object?>{
            'ok': true,
            'result': <String, Object?>{
              'id': 1,
              'is_bot': false,
              'username': 'x',
            },
          },
          <String, Object?>{
            'ok': true,
            'result': <String, Object?>{'is_bot': true, 'username': 'x'},
          },
          <String, Object?>{
            'ok': true,
            'result': <String, Object?>{
              'id': '1',
              'is_bot': true,
              'username': 'x',
            },
          },
          <Object?>[],
          '<html>oops</html>',
        ],
        'whatsapp': <Object?>[
          <String, Object?>{},
          <Object?>[],
          '<html>oops</html>',
          <String, Object?>{
            'error': <String, Object?>{'code': 190, 'message': 'bad'},
          },
          // id 与请求号码不一致 (错绑)。
          <String, Object?>{
            'id': '9999999999',
            'display_phone_number': '+1 555-0100',
          },
          // id 一致但无展示字段。
          <String, Object?>{'id': '1234567890'},
          <String, Object?>{
            'id': 1234567890,
            'display_phone_number': '+1 555-0100',
          },
        ],
        'zoom': <Object?>[
          <String, Object?>{},
          <Object?>[],
          '<html>oops</html>',
          <String, Object?>{'code': 124, 'message': 'Invalid token'},
          <String, Object?>{'email': 'a@example.com'},
          <String, Object?>{'id': ''},
          <String, Object?>{'id': 42, 'email': 'a@example.com'},
        ],
        'microsoft-365': <Object?>[
          <String, Object?>{},
          <Object?>[],
          '<html>oops</html>',
          <String, Object?>{
            'error': <String, Object?>{'code': 'InvalidAuthenticationToken'},
          },
          <String, Object?>{'mail': 'a@contoso.com'},
          <String, Object?>{'id': 'u1'},
          <String, Object?>{'id': 1, 'mail': 'a@contoso.com'},
        ],
      };
      final Map<String, String> routes = <String, String>{
        'discord': 'discord.com/api/v10/users/@me',
        'telegram': 'api.telegram.org/bot123456:AA-secret/getMe',
        'whatsapp': 'graph.facebook.com/v26.0/1234567890',
        'zoom': 'api.zoom.us/v2/users/me',
        'microsoft-365': 'graph.microsoft.com/v1.0/me',
      };
      final Map<String, String> keys = <String, String>{
        'discord': 'discord-secret',
        'telegram': '123456:AA-secret',
        'whatsapp': '1234567890:EAA-secret',
        'zoom': 'zoom-secret',
        'microsoft-365': 'graph-secret',
      };
      for (final MapEntry<String, List<Object?>> entry in badBodies.entries) {
        for (final Object? body in entry.value) {
          final _ScriptedAdapter adapter =
              _ScriptedAdapter(<String, (int, Object?)>{
            routes[entry.key]!: (200, body),
          });
          await expectLater(
            verifyThirdPartyKey(
              thirdPartyDefById(entry.key)!,
              keys[entry.key]!,
              dio: _scriptedDio(adapter),
            ),
            throwsA(isA<ThirdPartyConnectException>()),
            reason: '${entry.key} body=$body',
          );
        }
      }
      // Outlook/Teams: /me 合法但探针 200 坏形状同样拒绝。
      for (final Object? probeBody in <Object?>[
        <String, Object?>{},
        <Object?>[],
        '<html>oops</html>',
        <String, Object?>{
          'error': <String, Object?>{'code': 'ErrorAccessDenied'},
        },
        <String, Object?>{'displayName': 'Inbox'},
        <String, Object?>{'id': 'inbox1'},
      ]) {
        final _ScriptedAdapter adapter =
            _ScriptedAdapter(<String, (int, Object?)>{
          'graph.microsoft.com/v1.0/me': (
            200,
            <String, Object?>{'id': 'u1', 'mail': 'a@contoso.com'},
          ),
          'graph.microsoft.com/v1.0/me/mailFolders/inbox': (200, probeBody),
        });
        await expectLater(
          verifyThirdPartyKey(
            thirdPartyDefById('outlook')!,
            'graph-secret',
            dio: _scriptedDio(adapter),
          ),
          throwsA(isA<ThirdPartyConnectException>()),
          reason: 'outlook probe=$probeBody',
        );
      }
      for (final Object? probeBody in <Object?>[
        <String, Object?>{},
        <Object?>[],
        '<html>oops</html>',
        <String, Object?>{
          'error': <String, Object?>{'code': 'ErrorAccessDenied'},
        },
        <String, Object?>{'value': 'team'},
        <String, Object?>{
          'value': <Object?>[42],
        },
      ]) {
        final _ScriptedAdapter adapter =
            _ScriptedAdapter(<String, (int, Object?)>{
          'graph.microsoft.com/v1.0/me': (
            200,
            <String, Object?>{'id': 'u1', 'mail': 'a@contoso.com'},
          ),
          'graph.microsoft.com/v1.0/me/joinedTeams': (200, probeBody),
        });
        await expectLater(
          verifyThirdPartyKey(
            thirdPartyDefById('microsoft-teams')!,
            'graph-secret',
            dio: _scriptedDio(adapter),
          ),
          throwsA(isA<ThirdPartyConnectException>()),
          reason: 'teams probe=$probeBody',
        );
      }
      // 身份未确认不落盘: store 连接失败后密钥库为空。
      final _MemorySecretStore secrets = _MemorySecretStore();
      final _ScriptedAdapter adapter =
          _ScriptedAdapter(<String, (int, Object?)>{
        'discord.com/api/v10/users/@me': (
          200,
          <String, Object?>{
            'id': '1',
            'username': 'realperson',
            'bot': false,
          },
        ),
      });
      final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
        secrets: secrets,
        verifier: (ThirdPartyConnectorDef def, String key) =>
            verifyThirdPartyKey(def, key, dio: _scriptedDio(adapter)),
      );
      await expectLater(
        store.connect(thirdPartyDefById('discord')!, 'discord-secret'),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      expect(secrets.values, isEmpty);
    });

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
    test('Stripe / Supabase / Firebase 标识解析', () {
      expect(
        stripeAccountLabel(<String, Object>{
          'id': 'acct_1',
          'livemode': true,
          'settings': <String, Object>{
            'dashboard': <String, Object>{'display_name': 'My Shop'},
          },
        }),
        'My Shop · live',
      );
      expect(
        stripeAccountLabel(<String, Object>{
          'id': 'acct_2',
          'livemode': false,
          'email': 'a@example.com',
        }),
        'a@example.com · test',
      );
      expect(stripeAccountLabel('nope'), isNull);
      expect(
        supabaseAccountLabel(<Object>[
          <String, Object>{'name': 'prod', 'ref': 'abc'},
          <String, Object>{'name': 'dev', 'ref': 'def'},
        ]),
        'prod 等 2 个项目',
      );
      expect(supabaseAccountLabel(<Object>[]), 'Supabase · 0 个项目');
      expect(supabaseAccountLabel(<String, Object>{}), isNull);
      expect(
        firebaseAccountLabel(<String, Object>{
          'results': <Object>[
            <String, Object>{
              'displayName': 'My App',
              'projectId': 'my-app',
            },
          ],
        }),
        'My App',
      );
      expect(
        firebaseAccountLabel(<String, Object>{'results': <Object>[]}),
        'Firebase · 0 个项目',
      );
    });

    test('Shopify 复合粘贴: 域名校验, 防令牌发去别处', () {
      final ({String domain, String token})? ok =
          parseShopifyCredential('My-Store.myshopify.com|shpat_abc');
      expect(ok?.domain, 'my-store.myshopify.com');
      expect(ok?.token, 'shpat_abc');
      expect(
        parseShopifyCredential('https://my-store.myshopify.com shpat_abc')
            ?.domain,
        'my-store.myshopify.com',
      );
      // 非 myshopify 域名一律拒绝, 不把令牌发给第三方域名。
      expect(parseShopifyCredential('evil.example.com|shpat_abc'), isNull);
      expect(
        parseShopifyCredential('my-store.myshopify.com.evil.com|shpat_abc'),
        isNull,
      );
      expect(parseShopifyCredential('shpat_abc'), isNull);
      expect(parseShopifyCredential('my-store.myshopify.com|'), isNull);
      expect(
        shopifyAccountLabel(
          <String, Object>{
            'shop': <String, Object>{'name': 'My Store'},
          },
          'my-store.myshopify.com',
        ),
        'My Store · my-store.myshopify.com',
      );
    });

    test('PayPal 复合粘贴: 环境必须显式写明', () {
      final ({String environment, String clientId, String secret})? ok =
          parsePayPalCredential('live|client-id|secret');
      expect(ok?.environment, 'live');
      expect(ok?.clientId, 'client-id');
      expect(
        parsePayPalCredential('sandbox|id|sec')?.environment,
        'sandbox',
      );
      // 不写环境不猜, 写错环境不猜。
      expect(parsePayPalCredential('client-id|secret'), isNull);
      expect(parsePayPalCredential('prod|id|sec'), isNull);
      expect(parsePayPalCredential('live|id'), isNull);
      expect(parsePayPalCredential('live|id with space|sec'), isNull);
      expect(
        paypalAccountLabel(
          <String, Object>{'app_id': 'APP-123', 'access_token': 'x'},
          'live',
        ),
        'PayPal live · APP-123',
      );
    });
  });

  test('第 2 批协作标识解析', () {
      expect(
        dropboxAccountLabel(<String, Object>{
          'email': 'a@example.com',
          'name': <String, Object>{'display_name': 'Octo'},
        }),
        'a@example.com',
      );
      expect(
        dropboxAccountLabel(<String, Object>{
          'name': <String, Object>{'display_name': 'Octo'},
        }),
        'Octo',
      );
      expect(
        airtableAccountLabel(<String, Object>{'id': 'usr1'}),
        'usr1',
      );
      expect(
        airtableAccountLabel(
          <String, Object>{'id': 'usr1', 'email': 'a@example.com'},
        ),
        'a@example.com',
      );
      expect(
        jiraAccountLabel(<String, Object>{'displayName': 'Octo'}),
        'Octo',
      );
      expect(
        linearAccountLabel(<String, Object>{
          'data': <String, Object>{
            'viewer': <String, Object>{'email': 'a@example.com'},
          },
        }),
        'a@example.com',
      );
      expect(
        linearAccountLabel(<String, Object>{
          'errors': <Object>[<String, Object>{'message': 'bad key'}],
        }),
        isNull,
      );
      expect(
        asanaAccountLabel(<String, Object>{
          'data': <String, Object>{'name': 'Octo'},
        }),
        'Octo',
      );
      expect(
        trelloAccountLabel(
          <String, Object>{'fullName': 'Octo Cat', 'username': 'octo'},
        ),
        'Octo Cat (@octo)',
      );
      expect(
        gitlabAccountLabel(<String, Object>{'username': 'octo'}),
        'octo',
      );
      expect(
        figmaAccountLabel(<String, Object>{'handle': 'octo'}),
        'octo',
      );
      expect(dropboxAccountLabel('nope'), isNull);
      expect(asanaAccountLabel(<String, Object>{'data': 'nope'}), isNull);
    });

    test('Jira/Trello 整串凭据拆解与主机白名单', () {
      final ({String site, String email, String token})? jira =
          jiraCredentialParts(
        'https://Team-1.atlassian.net/|a@example.com|tok123',
      );
      expect(jira!.site, 'team-1.atlassian.net');
      expect(jira.email, 'a@example.com');
      expect(jira.token, 'tok123');
      // 非 atlassian.net 主机拒绝, 防令牌发去任意主机。
      expect(
        jiraCredentialParts('evil.example.com|a@example.com|tok'),
        isNull,
      );
      expect(
        jiraCredentialParts('team.atlassian.net.evil.com|a@b.co|tok'),
        isNull,
      );
      expect(jiraCredentialParts('team.atlassian.net|tok'), isNull);
      expect(
        jiraCredentialParts('team.atlassian.net|not-email|tok'),
        isNull,
      );
      final ({String apiKey, String token})? trello =
          trelloCredentialParts('key123|tok456');
      expect(trello!.apiKey, 'key123');
      expect(trello.token, 'tok456');
      expect(trelloCredentialParts('onlykey'), isNull);
      expect(trelloCredentialParts('key|'), isNull);
      expect(trelloCredentialParts('a|b|c'), isNull);
  });

  group('第 2 批协作官方校验', () {
    test('各家打官方 whoami 接口, 鉴权头形状正确', () async {
      final Map<String, Object> bodies = <String, Object>{
        'api.dropboxapi.com': <String, Object>{
          'account_id': 'dbid:AAA1',
          'email': 'db@example.com',
        },
        'api.airtable.com': <String, Object>{'id': 'usr1'},
        'team.atlassian.net': <String, Object>{
          'accountId': 'jira-acct-1',
          'displayName': 'Octo',
        },
        'api.linear.app': <String, Object>{
          'data': <String, Object>{
            'viewer': <String, Object>{
              'id': 'lin-viewer-1',
              'email': 'lin@example.com',
            },
          },
        },
        'app.asana.com': <String, Object>{
          'data': <String, Object>{
            'gid': 'asana-gid-1',
            'email': 'as@example.com',
          },
        },
        'api.trello.com': <String, Object>{
          'id': 'trello-id-1',
          'username': 'octo',
        },
        'gitlab.com': <String, Object>{'id': 42, 'username': 'octo'},
        'api.figma.com': <String, Object>{
          'id': 'figma-id-1',
          'email': 'fig@example.com',
        },
      };
      final _RecordingAdapter adapter = _RecordingAdapter(
        (RequestOptions o) =>
            (status: 200, body: bodies[o.uri.host] ?? <String, Object>{}),
      );
      final Dio dio = _dioWith(adapter);
      Future<String?> verify(String id, String key) async =>
          (await verifyThirdPartyKey(thirdPartyDefById(id)!, key, dio: dio))
              .label;

      expect(await verify('dropbox', 'db-tok'), 'db@example.com');
      expect(await verify('airtable', 'pat-tok'), 'usr1');
      expect(
        await verify('jira', 'team.atlassian.net|a@example.com|jira-tok'),
        'Octo · team.atlassian.net',
      );
      expect(await verify('linear', 'lin_api_x'), 'lin@example.com');
      expect(await verify('asana', 'as-tok'), 'as@example.com');
      expect(await verify('trello', 'trello-key|trello-tok'), 'octo');
      expect(await verify('gitlab', 'glpat-x'), 'octo');
      expect(await verify('figma', 'figd_x'), 'fig@example.com');

      final Map<String, RequestOptions> byHost = <String, RequestOptions>{
        for (final RequestOptions r in adapter.requests) r.uri.host: r,
      };
      expect(
        byHost['api.dropboxapi.com']!.uri.path,
        '/2/users/get_current_account',
      );
      expect(
        byHost['api.dropboxapi.com']!.headers['Authorization'],
        'Bearer db-tok',
      );
      expect(byHost['api.airtable.com']!.uri.path, '/v0/meta/whoami');
      expect(
        byHost['team.atlassian.net']!.uri.path,
        '/rest/api/3/myself',
      );
      expect(
        byHost['team.atlassian.net']!.headers['Authorization'],
        'Basic ${base64Encode(utf8.encode('a@example.com:jira-tok'))}',
      );
      // Linear 个人密钥不加 Bearer 前缀。
      expect(
        byHost['api.linear.app']!.headers['Authorization'],
        'lin_api_x',
      );
      expect(byHost['app.asana.com']!.uri.path, '/api/1.0/users/me');
      // Trello 官方只认 key/token 查询参数。
      expect(
        byHost['api.trello.com']!.uri.queryParameters['key'],
        'trello-key',
      );
      expect(
        byHost['api.trello.com']!.uri.queryParameters['token'],
        'trello-tok',
      );
      expect(byHost['gitlab.com']!.uri.path, '/api/v4/user');
      expect(byHost['api.figma.com']!.uri.path, '/v1/me');
      expect(
        byHost['api.figma.com']!.headers['X-Figma-Token'],
        'figd_x',
      );
    });

    test('401 拒绝且报错不带密钥; Linear GraphQL errors 也拒绝', () async {
      final _RecordingAdapter unauthorized = _RecordingAdapter(
        (RequestOptions o) => (status: 401, body: <String, Object>{}),
      );
      await expectLater(
        verifyThirdPartyKey(
          thirdPartyDefById('gitlab')!,
          'glpat-secret',
          dio: _dioWith(unauthorized),
        ),
        throwsA(
          isA<ThirdPartyConnectException>().having(
            (ThirdPartyConnectException e) => e.message,
            'message',
            isNot(contains('glpat-secret')),
          ),
        ),
      );
      final _RecordingAdapter gqlError = _RecordingAdapter(
        (RequestOptions o) => (
          status: 200,
          body: <String, Object>{
            'errors': <Object>[
              <String, Object>{'message': 'Authentication required'},
            ],
          },
        ),
      );
      await expectLater(
        verifyThirdPartyKey(
          thirdPartyDefById('linear')!,
          'lin_api_bad',
          dio: _dioWith(gqlError),
        ),
        throwsA(isA<ThirdPartyConnectException>()),
      );
    });

    test('Jira/Trello 格式不对不发请求; Canva 不能连接不落盘', () async {
      final _RecordingAdapter adapter = _RecordingAdapter(
        (RequestOptions o) => (status: 200, body: <String, Object>{}),
      );
      final Dio dio = _dioWith(adapter);
      await expectLater(
        verifyThirdPartyKey(
          thirdPartyDefById('jira')!,
          'just-a-token',
          dio: dio,
        ),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      await expectLater(
        verifyThirdPartyKey(
          thirdPartyDefById('trello')!,
          'just-a-key',
          dio: dio,
        ),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      expect(adapter.requests, isEmpty);

      final _MemorySecretStore secrets = _MemorySecretStore();
      final ThirdPartyConnectorStore store =
          ThirdPartyConnectorStore(secrets: secrets);
      await expectLater(
        store.connect(thirdPartyDefById('canva')!, 'client-secret-x'),
        throwsA(isA<ThirdPartyConnectException>()),
      );
      expect(secrets.values, isEmpty);
      final List<ThirdPartyConnection> list = await store.listConnections();
      expect(
        list.firstWhere((c) => c.def.id == 'canva').comingSoon,
        isTrue,
      );
    });
  });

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
