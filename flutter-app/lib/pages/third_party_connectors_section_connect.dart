part of 'third_party_connectors_section.dart';

mixin _SectionConnectMixin on _ThirdPartyConnectorsSectionStateCore {
  Future<void> _load() async {
    try {
      final List<ThirdPartyConnection> connections = await ref
          .read(thirdPartyConnectorStoreProvider)
          .listConnections();
      if (!mounted) return;
      setState(() {
        _connections = connections;
        _loading = false;
        _error = null;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _error = tr('读不到本机连接记录, 请重试');
      });
    }
    // Hub 绑定后补合并: 读不到只缺 Hub 行, 不挡本机目录。
    try {
      final List<HubOAuthBinding> hub =
          await HubOAuthFlow.fromApi(ref.read(apiClientProvider)).bindings();
      if (!mounted) return;
      setState(() => _hubBindings = hub);
    } catch (_) {}
    // 自定义连接器后补, 读不到不挡第三方目录。
    try {
      final List<CustomConnector> custom = await ref
          .read(customConnectorStoreProvider)
          .list();
      if (!mounted) return;
      setState(() => _custom = custom);
    } catch (_) {}
  }

  Future<void> _connect(
    ThirdPartyConnection connection, {
    bool pasteExpanded = false,
  }) async {
    // B-WIRE/C5 r2: grey state comes from Hub
    // GET /oauth/providers for every A-class entry (notion /
    // gmail / youtube / google-workspace), never from a
    // bundled local config. Unconfigured greys the button.
    final String? hubProvider =
        hubOAuthProviderByConnectorId[connection.def.id];
    bool oauthConfigured = true;
    if (hubProvider != null) {
      oauthConfigured = await HubOAuthFlow.fromApi(
              ref.read(apiClientProvider))
          .isConfigured(hubProvider);
    } else if (connection.def.googleSignIn) {
      oauthConfigured = await GoogleWorkspaceSignIn().isConfigured();
    }
    if (!mounted) return;
    final ConnectorConnectResult? result =
        await showDialog<ConnectorConnectResult>(
          context: context,
          builder: (BuildContext dialogContext) =>
              ConnectorConnectDialog(
                def: connection.def,
                again: connection.connected,
                pasteExpanded: pasteExpanded,
                oauthConfigured: oauthConfigured,
                hubMode: hubProvider != null,
              ),
        );
    if (result == null || !mounted) return;
    setState(() => _busyIds.add(connection.def.id));
    try {
      String? hubNote;
      if (hubProvider != null && result.hubFallback != null) {
        // audit-s3 #4/#5: 备路接 Hub 信封, 本机不存令牌;
        // 两档都不计已连接, 回显如实标。
        final HubOAuthFlow flow =
            HubOAuthFlow.fromApi(ref.read(apiClientProvider));
        if (result.hubFallback == 'paste') {
          await flow.pasteToken(hubProvider, result.hubAccount, result.key);
          hubNote = tr('已保存手动令牌 (只读, 24 小时有效, 不计已连接)');
        } else {
          await flow.advancedCredential(
              hubProvider, result.hubAccount, result.key);
          hubNote = tr('已保存长期凭据 (高级备选, 不计已连接)');
        }
      } else if (hubProvider != null &&
          (result.notionLogin || result.googleLogin)) {
        // A-class Hub flow (notion/gmail/youtube/workspace):
        // binding lands on the Hub; no secret/refresh/token
        // bundle is stored on this client.
        await HubOAuthFlow.fromApi(ref.read(apiClientProvider))
            .signIn(hubProvider);
      } else if (result.googleLogin) {
        // Google 一键登录: 浏览器选账号 -> 令牌包存本机, 按邮箱分条目,
        // 再连第二个 Google 账号不会覆盖第一个。Gmail 只申请 Gmail
        // 只读, Workspace 申请 Drive/Gmail/Calendar 只读。
        final GoogleWorkspaceTokens tokens = await GoogleWorkspaceSignIn(
          scope: connection.def.googleScope.isEmpty
              ? googleWorkspaceScope
              : connection.def.googleScope,
        ).signIn();
        await ref
            .read(thirdPartyConnectorStoreProvider)
            .connectGoogleTokens(
              connection.def,
              accessToken: tokens.accessToken,
              secretValue: tokens.toJsonString(),
              label: tokens.email,
              grantedScope: tokens.scope,
            );
      } else {
        await ref
            .read(thirdPartyConnectorStoreProvider)
            .connect(connection.def, result.key);
      }
      await _load();
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(
          content: Text(hubNote ??
              trf('{0} 已连接', <Object?>[connection.def.name]))));
    } catch (error) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            error is ThirdPartyConnectException
                ? error.message
                : error is GoogleSignInException
                    ? error.message
                    : tr('连接失败, 请重试'),
          ),
        ),
      );
      // 一键登录失败 (非用户取消) 自动展开高级粘贴备路, 不让用户
      // 卡在折叠里找入口; 只自动重开一次。
      if ((result.googleLogin || result.notionLogin) &&
          !pasteExpanded &&
          oneClickFailureShouldExpandPaste(error)) {
        await _connect(connection, pasteExpanded: true);
      }
    } finally {
      if (mounted) setState(() => _busyIds.remove(connection.def.id));
    }
  }

  Future<void> _disconnect(
    ThirdPartyConnection connection,
    ThirdPartyAccount account,
  ) async {
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext dialogContext) {
        return AlertDialog(
          title: Text(trf('断开 {0} · {1}', <Object?>[connection.def.name, account.displayLabel])),
          content: Text(
            tr('断开后会删掉这个账号存在这台电脑上的密钥, ') +
            tr('其他账号不受影响, 需要时重新粘贴即可。'),
          ),
          actions: <Widget>[
            TextButton(
              onPressed: () => Navigator.of(dialogContext).pop(false),
              child: Text(tr('取消')),
            ),
            FilledButton(
              onPressed: () => Navigator.of(dialogContext).pop(true),
              child: Text(tr('断开')),
            ),
          ],
        );
      },
    );
    if (confirmed != true || !mounted) return;
    setState(() => _busyIds.add(connection.def.id));
    try {
      await ref
          .read(thirdPartyConnectorStoreProvider)
          .disconnectAccount(connection.def, account.accountId);
      await _load();
    } catch (_) {
      if (!mounted) return;
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(tr('断开失败, 请重试'))));
    } finally {
      if (mounted) setState(() => _busyIds.remove(connection.def.id));
    }
  }


  /// legacy 单 key 等本机残留的可见清理: 只清残留键,
  /// 已连接账号不动 (store.clearStoredResidue)。
  Future<void> _clearResidue(ThirdPartyConnection connection) async {
    setState(() => _busyIds.add(connection.def.id));
    try {
      await ref
          .read(thirdPartyConnectorStoreProvider)
          .clearStoredResidue(connection.def);
      await _load();
    } catch (_) {
      if (!mounted) return;
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(tr('清理残留失败, 请重试'))));
    } finally {
      if (mounted) setState(() => _busyIds.remove(connection.def.id));
    }
  }

  HubOAuthFlow get _hubFlow =>
      HubOAuthFlow.fromApi(ref.read(apiClientProvider));

  List<HubOAuthBinding> _hubFor(ThirdPartyConnection connection) {
    final String? provider =
        hubOAuthProviderByConnectorId[connection.def.id];
    if (provider == null) return const <HubOAuthBinding>[];
    // 合并去重: 本机条目已认领同一账号 (label/stableId) 时
    // 不再重复出一行 Hub 行。
    final Set<String> local = <String>{
      for (final ThirdPartyAccount a in connection.accounts) ...<String>[
        if (a.accountLabel != null) a.accountLabel!,
        if (a.stableId != null) a.stableId!,
      ],
    };
    return _hubBindings
        .where((HubOAuthBinding b) =>
            b.provider == provider && !local.contains(b.account))
        .toList();
  }

  void _snack(String text) {
    if (!mounted) return;
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(text)));
  }

  String _hubErrorText(Object error, String fallback) {
    if (error is ApiException) {
      if (error.message.contains('oauth_reauth_required')) {
        return tr('需要重新授权, 点重新授权继续');
      }
      if (error.message.contains('oauth_already_bound')) {
        return tr('该账号已绑定, 换一个账号标识或先断开原绑定');
      }
      return error.message;
    }
    return fallback;
  }

}
