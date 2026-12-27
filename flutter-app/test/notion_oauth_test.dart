import 'package:octopus/core/google_oauth.dart';
import 'package:octopus/core/notion_oauth.dart';
import 'package:octopus/core/third_party_connectors.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('Hub flow: grey state from /oauth/providers, gmail/youtube entries',
      () async {
    final HubOAuthFlow flow = HubOAuthFlow(
      get: (String path) async => <String, dynamic>{
        'providers': <Map<String, dynamic>>[
          <String, dynamic>{'provider': 'notion', 'configured': true},
          <String, dynamic>{'provider': 'gmail', 'configured': false},
          <String, dynamic>{'provider': 'youtube', 'configured': true},
        ],
      },
      post: (String path, Object? data) async => <String, dynamic>{},
    );
    expect(await flow.isConfigured('notion'), isTrue);
    expect(await flow.isConfigured('gmail'), isFalse);
    expect(hubOAuthProviderByConnectorId['gmail'], 'gmail');
    expect(hubOAuthProviderByConnectorId['youtube'], 'youtube');
    expect(hubOAuthProviderByConnectorId['google-workspace'],
        'google_workspace');
  });

  test('Hub flow signIn polls bindings, no local token bundle', () async {
    int polls = 0;
    Uri? launched;
    final HubOAuthFlow flow = HubOAuthFlow(
      get: (String path) async {
        if (path == '/oauth/providers') {
          return <String, dynamic>{
            'providers': <Map<String, dynamic>>[
              <String, dynamic>{'provider': 'notion', 'configured': true},
            ],
          };
        }
        polls++;
        return <String, dynamic>{
          'bindings': polls < 2
              ? <dynamic>[]
              : <Map<String, dynamic>>[
                  <String, dynamic>{
                    'provider': 'notion',
                    'account': 'ws-1',
                    'connection_state': 'connected',
                    'counts_as_connected': true,
                  },
                ],
        };
      },
      post: (String path, Object? data) async => <String, dynamic>{
        'authorize_url': 'https://api.notion.com/v1/oauth/authorize?x=1',
      },
      launchBrowser: (Uri url) async => launched = url,
      pollInterval: const Duration(milliseconds: 1),
    );
    final HubOAuthBinding binding = await flow.signIn('notion');
    expect(binding.account, 'ws-1');
    expect(launched?.host, 'api.notion.com');
  });

  // B-WIRE r3: same-account reauth bumps token_version /
  // updated_at on the Hub; signIn must return on that change
  // instead of polling for a new account until timeout.
  test('Hub flow signIn returns on same-account reauth version change',
      () async {
    int polls = 0;
    Map<String, dynamic> binding(int version, num updatedAt,
            {bool connected = true}) =>
        <String, dynamic>{
          'provider': 'notion',
          'account': 'ws-1',
          'connection_state': connected ? 'connected' : 'manual_token',
          'counts_as_connected': connected,
          'token_version': version,
          'updated_at': updatedAt,
        };
    final HubOAuthFlow flow = HubOAuthFlow(
      get: (String path) async {
        if (path == '/oauth/providers') {
          return <String, dynamic>{
            'providers': <Map<String, dynamic>>[
              <String, dynamic>{'provider': 'notion', 'configured': true},
            ],
          };
        }
        polls++;
        // Poll 1 is the before-snapshot (version 3); the
        // callback then rebinds the same account at version 4.
        return <String, dynamic>{
          'bindings': <Map<String, dynamic>>[
            polls < 3 ? binding(3, 100) : binding(4, 200),
          ],
        };
      },
      post: (String path, Object? data) async => <String, dynamic>{
        'authorize_url': 'https://api.notion.com/v1/oauth/authorize?x=1',
      },
      launchBrowser: (Uri url) async {},
      pollInterval: const Duration(milliseconds: 1),
      timeout: const Duration(seconds: 5),
    );
    final HubOAuthBinding result = await flow.signIn('notion');
    expect(result.account, 'ws-1');
    expect(result.tokenVersion, 4);
  });

  // B-WIRE r3: paste fallback upgraded to OAuth for the same
  // account flips counts_as_connected false->true.
  test('Hub flow signIn returns on counts_as_connected transition',
      () async {
    int polls = 0;
    final HubOAuthFlow flow = HubOAuthFlow(
      get: (String path) async {
        if (path == '/oauth/providers') {
          return <String, dynamic>{
            'providers': <Map<String, dynamic>>[
              <String, dynamic>{'provider': 'gmail', 'configured': true},
            ],
          };
        }
        polls++;
        final bool connected = polls >= 3;
        return <String, dynamic>{
          'bindings': <Map<String, dynamic>>[
            <String, dynamic>{
              'provider': 'gmail',
              'account': 'sub-1',
              'connection_state':
                  connected ? 'connected' : 'manual_token',
              'counts_as_connected': connected,
              'token_version': 1,
              'updated_at': 100,
            },
          ],
        };
      },
      post: (String path, Object? data) async => <String, dynamic>{
        'authorize_url': 'https://accounts.google.com/o/oauth2/v2/auth?x=1',
      },
      launchBrowser: (Uri url) async {},
      pollInterval: const Duration(milliseconds: 1),
      timeout: const Duration(seconds: 5),
    );
    final HubOAuthBinding result = await flow.signIn('gmail');
    expect(result.account, 'sub-1');
    expect(result.countsAsConnected, isTrue);
  });

  test('目录里 Notion 开一键登录, 粘贴备路保留', () {
    final ThirdPartyConnectorDef def = thirdPartyDefById('notion')!;
    expect(def.notionSignIn, isTrue);
    expect(def.keyHelp, contains('用 Notion 登录连接'));
    expect(def.keyHelp, contains('已粘贴连接的账号不受影响'));
  });

  test('未配置时 signIn 明说未配置, 不假装能连', () async {
    final NotionSignIn flow = NotionSignIn();
    expect(await flow.isConfigured(), isFalse);
    await expectLater(flow.signIn(), throwsA(isA<Exception>()));
  });

  // 回归: 取消文案曾串话 (取消 Notion 登录显示「已取消 Google 登录」)。
  group('LoopbackReceiver 取消文案按服务区分', () {
    Future<void> expectCancelMessage(
        LoopbackReceiver receiver, String message) async {
      final Future<Map<String, String>> pending =
          receiver.waitForCallback(expectedState: 'st');
      // 先挂断言再 close: close 同步 completeError, 晚挂会变未处理错误。
      final Future<void> expectation = expectLater(
        pending,
        throwsA(isA<GoogleSignInException>()
            .having((GoogleSignInException e) => e.error, 'error',
                GoogleSignInError.cancelled)
            .having((GoogleSignInException e) => e.message, 'message',
                message)),
      );
      await receiver.close();
      await expectation;
    }

    test('Notion 路径取消显示 Notion', () async {
      final LoopbackReceiver receiver =
          await LoopbackReceiver.start(providerName: 'Notion');
      await expectCancelMessage(receiver, '已取消 Notion 登录');
    });

    test('默认 (Google) 路径取消显示 Google', () async {
      final LoopbackReceiver receiver = await LoopbackReceiver.start();
      await expectCancelMessage(receiver, '已取消 Google 登录');
    });
  });
}
