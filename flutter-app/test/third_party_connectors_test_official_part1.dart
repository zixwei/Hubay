part of 'third_party_connectors_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerThirdPartyConnectorsTestOfficialPart1() {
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

  });
}
