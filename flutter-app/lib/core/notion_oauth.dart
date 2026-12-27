import 'dart:async';

import 'api_client.dart';
import 'google_oauth.dart';
import 'l10n.dart';

/// A-class connector OAuth runs on the Hub (docs/oauth-plan.md
/// C1/C5, PR465 B-WIRE r2): the client never holds a connector
/// client_secret or refresh_token and never exchanges codes
/// locally. It asks the Hub which providers are configured
/// (greying the login button when not), starts the Hub flow,
/// opens the Hub-issued authorize URL in the system browser,
/// and polls Hub bindings until the callback has bound the
/// account server-side. Paste/advanced fallback stays local
/// UI only and is never presented as OAuth-connected.

/// Connector def id -> Hub logical provider (C4). Gmail and
/// YouTube are separate logical providers, never a scope union
/// with google_workspace.
const Map<String, String> hubOAuthProviderByConnectorId =
    <String, String>{
  'notion': 'notion',
  'gmail': 'gmail',
  'youtube': 'youtube',
  'google-workspace': 'google_workspace',
};

typedef HubOAuthGet = Future<Map<String, dynamic>> Function(String path);
typedef HubOAuthPost = Future<Map<String, dynamic>> Function(
    String path, Object? data);

class HubOAuthBinding {
  const HubOAuthBinding({
    required this.provider,
    required this.account,
    required this.connectionState,
    required this.countsAsConnected,
    this.tokenVersion = 0,
    this.updatedAt = 0,
  });

  final String provider;
  final String account;
  final String connectionState;
  final bool countsAsConnected;

  /// Hub binding version + update time (B-WIRE r3): a
  /// same-account reauthorization bumps these server-side,
  /// which is how the sign-in poll sees it.
  final int tokenVersion;
  final num updatedAt;

  static HubOAuthBinding? fromJson(dynamic raw) {
    if (raw is! Map) return null;
    final dynamic provider = raw['provider'];
    final dynamic account = raw['account'];
    if (provider is! String || account is! String) return null;
    return HubOAuthBinding(
      provider: provider,
      account: account,
      connectionState: raw['connection_state'] is String
          ? raw['connection_state'] as String
          : '',
      countsAsConnected: raw['counts_as_connected'] == true,
      tokenVersion:
          raw['token_version'] is num ? (raw['token_version'] as num).toInt() : 0,
      updatedAt: raw['updated_at'] is num ? raw['updated_at'] as num : 0,
    );
  }
}

class HubOAuthFlow {
  HubOAuthFlow({
    required HubOAuthGet get,
    required HubOAuthPost post,
    BrowserLauncher? launchBrowser,
    Duration pollInterval = const Duration(seconds: 2),
    Duration timeout = const Duration(minutes: 5),
  })  : _get = get,
        _post = post,
        _launchBrowser = launchBrowser ?? launchSystemBrowser,
        _pollInterval = pollInterval,
        _timeout = timeout;

  factory HubOAuthFlow.fromApi(ApiClient api,
      {BrowserLauncher? launchBrowser}) {
    return HubOAuthFlow(
      get: (String path) => api.get(path),
      post: (String path, Object? data) => api.post(path, data: data),
      launchBrowser: launchBrowser,
    );
  }

  final HubOAuthGet _get;
  final HubOAuthPost _post;
  final BrowserLauncher _launchBrowser;
  final Duration _pollInterval;
  final Duration _timeout;

  /// Grey-state source of truth: Hub GET /oauth/providers.
  /// Any failure means unconfigured (greyed), never a guess
  /// from a bundled config file.
  Future<Map<String, bool>> providerConfigured() async {
    try {
      final Map<String, dynamic> data = await _get('/oauth/providers');
      final dynamic providers = data['providers'];
      if (providers is! List) return const <String, bool>{};
      return <String, bool>{
        for (final dynamic row in providers)
          if (row is Map && row['provider'] is String)
            row['provider'] as String: row['configured'] == true,
      };
    } catch (_) {
      return const <String, bool>{};
    }
  }

  Future<bool> isConfigured(String provider) async =>
      (await providerConfigured())[provider] ?? false;

  Future<List<HubOAuthBinding>> bindings() async {
    final Map<String, dynamic> data = await _get('/oauth/bindings');
    final dynamic rows = data['bindings'];
    if (rows is! List) return const <HubOAuthBinding>[];
    return <HubOAuthBinding>[
      for (final dynamic row in rows)
        if (HubOAuthBinding.fromJson(row) != null)
          HubOAuthBinding.fromJson(row)!,
    ];
  }

  /// Start on the Hub, open the authorize URL, poll bindings
  /// for this provider's oauth binding to appear OR change
  /// (B-WIRE r3): a same-account reauthorization returns on
  /// a token_version/updated_at bump or a counts_as_connected
  /// false->true transition, not only on a brand-new account,
  /// so reauth never polls until timeout. No code, token,
  /// secret or refresh ever reaches this client.
  Future<HubOAuthBinding> signIn(String provider) async {
    if (!await isConfigured(provider)) {
      throw GoogleSignInException(GoogleSignInError.notConfigured,
          trf('未配置: 管理员尚未配置 {0} OAuth, 暂不可连接', <Object?>[provider]));
    }
    final Map<String, HubOAuthBinding> before =
        <String, HubOAuthBinding>{
      for (final HubOAuthBinding b in await bindings())
        if (b.provider == provider) b.account: b,
    };
    final Map<String, dynamic> started =
        await _post('/oauth/$provider/start', <String, dynamic>{});
    final dynamic url = started['authorize_url'];
    if (url is! String || url.isEmpty) {
      throw GoogleSignInException(
          GoogleSignInError.authFailed, tr('Hub 没有返回授权地址, 请重试'));
    }
    try {
      await _launchBrowser(Uri.parse(url));
    } catch (_) {
      throw GoogleSignInException(
          GoogleSignInError.browserFailed, tr('无法打开系统浏览器, 请检查默认浏览器设置'));
    }
    final DateTime deadline = DateTime.now().add(_timeout);
    while (DateTime.now().isBefore(deadline)) {
      await Future<void>.delayed(_pollInterval);
      for (final HubOAuthBinding b in await bindings()) {
        if (b.provider != provider || !b.countsAsConnected) {
          continue;
        }
        final HubOAuthBinding? prior = before[b.account];
        if (prior == null ||
            !prior.countsAsConnected ||
            b.tokenVersion != prior.tokenVersion ||
            b.updatedAt != prior.updatedAt) {
          return b;
        }
      }
    }
    throw GoogleSignInException(
        GoogleSignInError.timeout, tr('等待登录超时, 请重试'));
  }
}

/// Notion entry point, Hub flow only (no local secret/refresh).
class NotionSignIn {
  NotionSignIn({HubOAuthFlow? flow}) : _flow = flow;

  final HubOAuthFlow? _flow;

  Future<bool> isConfigured() async =>
      _flow != null && await _flow.isConfigured('notion');

  Future<HubOAuthBinding> signIn() async {
    final HubOAuthFlow? flow = _flow;
    if (flow == null) {
      throw GoogleSignInException(GoogleSignInError.notConfigured,
          tr('未配置: 管理员尚未配置 notion OAuth, 暂不可连接'));
    }
    return flow.signIn('notion');
  }
}
