import 'dart:convert';
import 'dart:typed_data';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/api_client.dart';
import '../core/errors.dart';
import '../core/google_oauth.dart';
import '../core/notion_oauth.dart';
import '../core/third_party_connectors.dart';
import '../theme/app_theme.dart';
import '../widgets/password_field.dart';
import '../core/l10n.dart';

/// 一键登录失败后是否自动展开粘贴备路 (第 8 条 B2): 除明确
/// 用户取消外任何失败都展开, 不限异常类型 -- Notion 失败不全是
/// GoogleSignInException (存令牌等路径会抛别型), 只认那一型会
/// 让 Notion 失败永不展开。Google 与 Notion 的取消同为
/// GoogleSignInException cancelled, 一并排除。
/// 连接弹窗结果。hubFallback: 'paste' (手动令牌 24h) /
/// 'advanced' (长期凭据) / null (一键登录或本机粘贴);
/// hubAccount 是备路在 Hub 上的账号标识 (用户填)。
typedef ConnectorConnectResult = ({
  String key,
  String accountLabel,
  bool googleLogin,
  bool notionLogin,
  String? hubFallback,
  String hubAccount,
});

bool oneClickFailureShouldExpandPaste(Object error) =>
    !(error is GoogleSignInException &&
        error.error == GoogleSignInError.cancelled);

/// 连接器页顶部的"第三方连接"区: 每家填密钥/令牌真连, 同一家可连
/// 多个账号, 每账号独立条目独立断开。密钥只进本机安全存储,
/// 页面不回显明文。
class ThirdPartyConnectorsSection extends ConsumerStatefulWidget {
  const ThirdPartyConnectorsSection({super.key});

  @override
  ConsumerState<ThirdPartyConnectorsSection> createState() =>
      _ThirdPartyConnectorsSectionState();
}

class _ThirdPartyConnectorsSectionState
    extends ConsumerState<ThirdPartyConnectorsSection> {
  List<ThirdPartyConnection> _connections = <ThirdPartyConnection>[];
  bool _loading = true;
  String? _error;
  final Set<String> _busyIds = <String>{};
  List<CustomConnector> _custom = <CustomConnector>[];
  // audit-s3 #1: Hub 绑定回显, 与本机条目合并展示。
  List<HubOAuthBinding> _hubBindings = <HubOAuthBinding>[];
  // 横排分类标签: null = 全部 (默认显热门 5); 搜索跨分类。
  ThirdPartyCategory? _category;
  String _query = '';

  @override
  void initState() {
    super.initState();
    _load();
  }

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

  /// audit-s3 #2: Hub 断开走 DELETE, revoke_status 如实回显。
  Future<void> _disconnectHub(
      ThirdPartyConnection connection, HubOAuthBinding binding) async {
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext dialogContext) => AlertDialog(
        title: Text(trf('断开 {0} · {1}',
            <Object?>[connection.def.name, binding.account])),
        content: Text(tr('断开后会删掉 Hub 上这个账号的绑定, 其他账号不受影响。')),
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
      ),
    );
    if (confirmed != true || !mounted) return;
    setState(() => _busyIds.add(connection.def.id));
    try {
      final Map<String, dynamic> result =
          await _hubFlow.disconnect(binding.provider, binding.account);
      await _load();
      final String revoke = result['revoke_status'] is String
          ? result['revoke_status'] as String
          : '';
      _snack(switch (revoke) {
        'revoke_requested_unmeasured' =>
          tr('已断开, 已向服务商请求撤销 (撤销效果未测得)'),
        'not_revoked_fallback_credential' =>
          tr('已断开, 备路凭据未向服务商撤销, 请自行作废该令牌'),
        'unknown_no_revoke_endpoint' => tr('已断开 (该服务无撤销接口)'),
        _ => tr('已断开, 撤销请求未成功, 请到服务商处手动撤销'),
      });
    } catch (error) {
      _snack(_hubErrorText(error, tr('断开失败, 请重试')));
    } finally {
      if (mounted) setState(() => _busyIds.remove(connection.def.id));
    }
  }

  /// audit-s3 #3: 手动刷新; needs_reauth 时提示重授权。
  Future<void> _refreshHub(
      ThirdPartyConnection connection, HubOAuthBinding binding) async {
    setState(() => _busyIds.add(connection.def.id));
    try {
      await _hubFlow.refresh(binding.provider, binding.account);
      await _load();
      _snack(tr('已刷新'));
    } catch (error) {
      await _load();
      _snack(_hubErrorText(error, tr('刷新失败, 请重试')));
    } finally {
      if (mounted) setState(() => _busyIds.remove(connection.def.id));
    }
  }

  /// audit-s3 #3: needs_reauth 重授权入口 (同账号重绑)。
  Future<void> _reauthHub(
      ThirdPartyConnection connection, HubOAuthBinding binding) async {
    setState(() => _busyIds.add(connection.def.id));
    try {
      await _hubFlow.signIn(binding.provider);
      await _load();
      _snack(trf('{0} 已连接', <Object?>[connection.def.name]));
    } catch (error) {
      _snack(error is GoogleSignInException
          ? error.message
          : _hubErrorText(error, tr('连接失败, 请重试')));
    } finally {
      if (mounted) setState(() => _busyIds.remove(connection.def.id));
    }
  }

  /// 默认热门 5: 已连接优先, 其次预置目录序 (调用量无数据不编)。
  List<ThirdPartyConnection> get _visible {
    final String q = _query.trim().toLowerCase();
    if (q.isNotEmpty) {
      return _connections
          .where((ThirdPartyConnection c) =>
              c.def.name.toLowerCase().contains(q) ||
              c.def.id.toLowerCase().contains(q))
          .toList();
    }
    if (_category != null) {
      return _connections
          .where((ThirdPartyConnection c) => c.def.category == _category)
          .toList();
    }
    final List<ThirdPartyConnection> sorted =
        List<ThirdPartyConnection>.of(_connections);
    sorted.sort((ThirdPartyConnection a, ThirdPartyConnection b) {
      if (a.connected != b.connected) return a.connected ? -1 : 1;
      return _connections.indexOf(a).compareTo(_connections.indexOf(b));
    });
    return sorted.take(5).toList();
  }

  /// 过期提醒横幅 (第 8 条): 短命令牌可能过期/即将过期的账号
  /// 汇总一行, 不用逐家翻卡。只是按 TTL 的提醒, 点对应卡片
  /// 「再连接一个」重新粘贴即可。
  Widget _expiryBanner(BuildContext context) {
    final DateTime now = DateTime.now();
    int expired = 0;
    int expiring = 0;
    for (final ThirdPartyConnection c in _connections) {
      for (final ThirdPartyAccount a in c.accounts) {
        final ConnectorAccountHealth h =
            connectorAccountHealth(c.def, a, now: now);
        if (h == ConnectorAccountHealth.likelyExpired) expired++;
        if (h == ConnectorAccountHealth.expiringSoon) expiring++;
      }
    }
    if (expired == 0 && expiring == 0) return const SizedBox.shrink();
    final ColorScheme colorScheme = Theme.of(context).colorScheme;
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
        decoration: BoxDecoration(
          color: colorScheme.errorContainer,
          borderRadius: BorderRadius.circular(AppRadius.small),
        ),
        child: Row(
          children: <Widget>[
            Icon(Icons.schedule_outlined,
                size: 18, color: colorScheme.onErrorContainer),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                <String>[
                  if (expired > 0)
                    trf('有 {0} 个连接的令牌可能已过期, 重新粘贴即可恢复',
                        <Object?>[expired]),
                  if (expiring > 0)
                    trf('有 {0} 个连接的令牌即将过期, 记得重新粘贴',
                        <Object?>[expiring]),
                ].join(' '),
                style: Theme.of(context).textTheme.bodySmall?.copyWith(
                      color: colorScheme.onErrorContainer,
                    ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildCategoryBar(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: Row(
            children: <Widget>[
              Padding(
                padding: const EdgeInsets.only(right: 8),
                child: ChoiceChip(
                  label: Text('${tr('全部')} (${_connections.length})'),
                  selected: _category == null,
                  onSelected: (_) => setState(() => _category = null),
                ),
              ),
              for (final ThirdPartyCategory category
                  in ThirdPartyCategory.values)
                if (_connections.any(
                    (ThirdPartyConnection c) => c.def.category == category))
                  Padding(
                    padding: const EdgeInsets.only(right: 8),
                    child: ChoiceChip(
                      label: Text(
                          '${category.label} (${_connections.where((ThirdPartyConnection c) => c.def.category == category).length})'),
                      selected: _category == category,
                      onSelected: (_) =>
                          setState(() => _category = category),
                    ),
                  ),
            ],
          ),
        ),
        const SizedBox(height: 8),
        TextField(
          decoration: InputDecoration(
            hintText: tr('搜索连接器'),
            prefixIcon: const Icon(Icons.search, size: 18),
            isDense: true,
            border: const OutlineInputBorder(),
          ),
          onChanged: (String v) => setState(() => _query = v),
        ),
        if (_category == null && _query.trim().isEmpty)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Text(tr('热门连接器'),
                style: Theme.of(context).textTheme.titleSmall),
          ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Text(tr('第三方连接'), style: Theme.of(context).textTheme.titleSmall),
        const SizedBox(height: 4),
        Text(
          tr('连上后 agent 可以用这些服务干活。密钥加密存入云端密钥库, 本机只作缓存。'),
          style: Theme.of(context).textTheme.bodySmall
              ?.copyWith(color: Theme.of(context).colorScheme.onSurfaceVariant),
        ),
        const SizedBox(height: 12),
        if (!_loading && _error == null) _expiryBanner(context),
        if (_loading)
          const Padding(
            padding: EdgeInsets.symmetric(vertical: 16),
            child: Center(child: CircularProgressIndicator()),
          )
        else if (_error != null)
          Row(
            children: <Widget>[
              Expanded(child: Text(_error!)),
              TextButton(onPressed: _load, child: Text(tr('重试'))),
            ],
          )
        else
          // 横排分类标签 + 默认热门 5 (2026-12-22 主人定):
          // 全部 = 热门 5 (已连接优先, 其次预置目录序, 调用量
          // 无数据不编); 点分类只显该类; 搜索跨分类全库匹配。
          _buildCategoryBar(context),
          const SizedBox(height: 8),
          // A4: comingSoon 不再成排禁用卡占版面, 收进底部折叠区;
          // 搜索命中时自动展开, 存量账号仍在卡内可断开。
          for (final ThirdPartyConnection connection
              in _visible.where((ThirdPartyConnection c) => !c.comingSoon))
            ...<Widget>[
              _ThirdPartyCard(
                connection: connection,
                busy: _busyIds.contains(connection.def.id),
                hubBindings: _hubFor(connection),
                onConnect: () => _connect(connection),
                onDisconnectAccount: (ThirdPartyAccount account) =>
                    _disconnect(connection, account),
                onClearResidue: () => _clearResidue(connection),
                onDisconnectHub: (HubOAuthBinding b) =>
                    _disconnectHub(connection, b),
                onRefreshHub: (HubOAuthBinding b) =>
                    _refreshHub(connection, b),
                onReauthHub: (HubOAuthBinding b) =>
                    _reauthHub(connection, b),
              ),
              const SizedBox(height: 8),
            ],
          if (_visible.any((ThirdPartyConnection c) => c.comingSoon))
            ExpansionTile(
              key: ValueKey<String>(
                  'coming-soon-${_query.trim().isNotEmpty}'),
              initiallyExpanded: _query.trim().isNotEmpty,
              tilePadding: EdgeInsets.zero,
              childrenPadding: EdgeInsets.zero,
              title: Text(
                trf('即将支持 ({0})', <Object?>[
                  _visible
                      .where((ThirdPartyConnection c) => c.comingSoon)
                      .length
                ]),
                style: Theme.of(context).textTheme.titleSmall,
              ),
              children: <Widget>[
                for (final ThirdPartyConnection connection in _visible
                    .where((ThirdPartyConnection c) => c.comingSoon))
                  ...<Widget>[
                    _ThirdPartyCard(
                      connection: connection,
                      busy: _busyIds.contains(connection.def.id),
                      hubBindings: _hubFor(connection),
                      onConnect: () => _connect(connection),
                      onDisconnectAccount: (ThirdPartyAccount account) =>
                          _disconnect(connection, account),
                      onClearResidue: () => _clearResidue(connection),
                      onDisconnectHub: (HubOAuthBinding b) =>
                          _disconnectHub(connection, b),
                      onRefreshHub: (HubOAuthBinding b) =>
                          _refreshHub(connection, b),
                      onReauthHub: (HubOAuthBinding b) =>
                          _reauthHub(connection, b),
                    ),
                    const SizedBox(height: 8),
                  ],
              ],
            ),
          if (_visible.isEmpty)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 16),
              child: Text(tr('这一类暂无连接器')),
            ),
        if (!_loading && _error == null) ...<Widget>[
          const SizedBox(height: 16),
          _SecretSwitchAdminTile(flow: _hubFlow),
          const SizedBox(height: 16),
          Row(
            children: <Widget>[
              Expanded(
                child: Text(
                  tr('自定义连接器'),
                  style: Theme.of(context).textTheme.titleSmall,
                ),
              ),
              OutlinedButton.icon(
                onPressed: _addCustom,
                icon: const Icon(Icons.add, size: 18),
                label: Text(tr('新建自定义连接器')),
              ),
            ],
          ),
          const SizedBox(height: 4),
          Text(
            tr('自己加的服务: 填名称、服务地址和密钥, 密钥只存在这台电脑的安全存储里。'),
            style: Theme.of(context).textTheme.bodySmall?.copyWith(
              color: Theme.of(context).colorScheme.onSurfaceVariant,
            ),
          ),
          const SizedBox(height: 12),
          if (_custom.isEmpty)
            Text(
              tr('还没有自定义连接器'),
              style: Theme.of(context).textTheme.bodySmall?.copyWith(
                color: Theme.of(context).colorScheme.onSurfaceVariant,
              ),
            )
          else
            for (final CustomConnector custom in _custom) ...<Widget>[
              _CustomCard(
                custom: custom,
                busy: _busyIds.contains(custom.id),
                onConnect: () => _connectCustom(custom),
                onDisconnectAccount: (ThirdPartyAccount account) =>
                    _disconnectCustom(custom, account),
                onDelete: () => _deleteCustom(custom),
              ),
              const SizedBox(height: 8),
            ],
        ],
      ],
    );
  }

  Future<void> _addCustom() async {
    final _CustomFormResult? result = await showDialog<_CustomFormResult>(
      context: context,
      builder: (BuildContext dialogContext) => const _CustomConnectorDialog(),
    );
    if (result == null || !mounted) return;
    try {
      await ref
          .read(customConnectorStoreProvider)
          .add(
            name: result.name,
            description: result.description,
            baseUrl: result.baseUrl,
            iconBase64: result.iconBase64,
            key: result.key,
            accountLabel: result.accountLabel,
          );
      await _load();
      if (!mounted) return;
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(trf('{0} 已添加', <Object?>[result.name]))));
    } catch (error) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            error is ThirdPartyConnectException ? error.message : tr('添加失败, 请重试'),
          ),
        ),
      );
    }
  }

  Future<void> _connectCustom(CustomConnector custom) async {
    final ConnectorConnectResult? result =
        await showDialog<ConnectorConnectResult>(
          context: context,
          builder: (BuildContext dialogContext) =>
              ConnectorConnectDialog(def: _customDef(custom), askAccountLabel: true),
        );
    if (result == null || !mounted) return;
    setState(() => _busyIds.add(custom.id));
    try {
      await ref
          .read(customConnectorStoreProvider)
          .connect(custom.id, result.key, accountLabel: result.accountLabel);
      await _load();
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
    } finally {
      if (mounted) setState(() => _busyIds.remove(custom.id));
    }
  }

  ThirdPartyConnectorDef _customDef(CustomConnector custom) {
    return ThirdPartyConnectorDef(
      id: custom.id,
      name: custom.name,
      description: custom.description,
      authKind: ThirdPartyAuthKind.apiKey,
      keyHint: tr('密钥 / 令牌'),
      keyHelp: trf('粘贴 {0} 的密钥。密钥加密存入云端密钥库, 本机只作缓存。', <Object?>[custom.name]),
    );
  }

  Future<void> _disconnectCustom(
    CustomConnector custom,
    ThirdPartyAccount account,
  ) async {
    setState(() => _busyIds.add(custom.id));
    try {
      await ref
          .read(customConnectorStoreProvider)
          .disconnect(custom.id, accountId: account.accountId);
      await _load();
    } finally {
      if (mounted) setState(() => _busyIds.remove(custom.id));
    }
  }

  Future<void> _deleteCustom(CustomConnector custom) async {
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext dialogContext) {
        return AlertDialog(
          title: Text(trf('删除 {0}', <Object?>[custom.name])),
          content: Text(tr('删除后这个自定义连接器和存在这台电脑上的密钥都会删掉。')),
          actions: <Widget>[
            TextButton(
              onPressed: () => Navigator.of(dialogContext).pop(false),
              child: Text(tr('取消')),
            ),
            FilledButton(
              onPressed: () => Navigator.of(dialogContext).pop(true),
              child: Text(tr('删除')),
            ),
          ],
        );
      },
    );
    if (confirmed != true || !mounted) return;
    await ref.read(customConnectorStoreProvider).delete(custom.id);
    await _load();
  }
}

class _ThirdPartyCard extends StatelessWidget {
  const _ThirdPartyCard({
    required this.connection,
    required this.busy,
    required this.onConnect,
    required this.onDisconnectAccount,
    this.onClearResidue,
    this.hubBindings = const <HubOAuthBinding>[],
    this.onDisconnectHub,
    this.onRefreshHub,
    this.onReauthHub,
  });

  final ThirdPartyConnection connection;
  final bool busy;
  final VoidCallback onConnect;
  final void Function(ThirdPartyAccount account) onDisconnectAccount;

  /// 本机残留 (legacy 单 key 等) 可见清理入口。
  final VoidCallback? onClearResidue;

  /// audit-s3 #1: 合并回显的 Hub 绑定 (已与本机去重)。
  final List<HubOAuthBinding> hubBindings;
  final void Function(HubOAuthBinding binding)? onDisconnectHub;
  final void Function(HubOAuthBinding binding)? onRefreshHub;
  final void Function(HubOAuthBinding binding)? onReauthHub;

  bool get _hubConnected =>
      hubBindings.any((HubOAuthBinding b) => b.countsAsConnected);
  bool get _connected => connection.connected || _hubConnected;

  String get _statusLabel {
    if (connection.comingSoon) return tr('即将支持');
    if (hubBindings.any((HubOAuthBinding b) => b.needsReauth)) {
      return tr('需要重新授权');
    }
    if (!_connected) {
      // 只有备路凭据时如实标, 不冒充已连接 (#5)。
      return hubBindings.isEmpty ? tr('未连接') : tr('仅备路凭据');
    }
    // 健康状态优先 (第 8 条): 过期提醒盖过笼统的「已连接」。
    switch (connectorHealth(connection, now: DateTime.now())) {
      case ConnectorAccountHealth.likelyExpired:
        return tr('令牌可能已过期');
      case ConnectorAccountHealth.expiringSoon:
        return tr('令牌即将过期');
      case ConnectorAccountHealth.degraded:
        return tr('云端降级');
      case ConnectorAccountHealth.pendingSync:
        // 待同步账号行已标, 卡片头仍说已连接, 不盖过连接事实。
        break;
      case ConnectorAccountHealth.ok:
      case null:
        break;
    }
    final int total = connection.accounts.length +
        hubBindings.where((HubOAuthBinding b) => b.countsAsConnected).length;
    return total > 1
        ? trf('已连接 {0} 个账号', <Object?>[total])
        : tr('已连接');
  }

  @override
  Widget build(BuildContext context) {
    final ColorScheme colorScheme = Theme.of(context).colorScheme;
    return Card(
      elevation: 0,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadius.large),
        side: BorderSide(color: colorScheme.outlineVariant),
      ),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Row(
              children: <Widget>[
                _ConnectorLogo(logoAsset: connection.def.logoAsset),
                const SizedBox(width: 14),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      Text(
                        connection.def.name,
                        style: Theme.of(context).textTheme.titleSmall,
                      ),
                      const SizedBox(height: 4),
                      Text(
                        connection.def.description,
                        style: Theme.of(context).textTheme.bodySmall
                            ?.copyWith(color: colorScheme.onSurfaceVariant),
                      ),
                    ],
                  ),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 8,
                    vertical: 4,
                  ),
                  decoration: BoxDecoration(
                    color: _connected
                        ? colorScheme.primaryContainer
                        : colorScheme.surfaceContainerHighest,
                    borderRadius: BorderRadius.circular(AppRadius.small),
                  ),
                  child: Text(
                    _statusLabel,
                    style: Theme.of(context).textTheme.labelSmall,
                  ),
                ),
                const SizedBox(width: 12),
                if (connection.comingSoon)
                  OutlinedButton(onPressed: null, child: Text(tr('即将支持')))
                else if (_connected)
                  OutlinedButton.icon(
                    onPressed: busy ? null : onConnect,
                    icon: const Icon(Icons.add, size: 18),
                    label: Text(tr('再连接一个')),
                  )
                else
                  FilledButton(
                    onPressed: busy ? null : onConnect,
                    child: busy
                        ? const SizedBox(
                            width: 16,
                            height: 16,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : Text(tr('连接')),
                  ),
              ],
            ),
            for (final ThirdPartyAccount account
                in connection.accounts) ...<Widget>[
              const SizedBox(height: 10),
              _AccountRow(
                account: account,
                def: connection.def,
                busy: busy,
                onDisconnect: () => onDisconnectAccount(account),
              ),
            ],
            if (connection.hasStoredResidue) ...<Widget>[
              const SizedBox(height: 10),
              Row(
                children: <Widget>[
                  Expanded(
                    child: Text(
                      tr('本机有旧版残留记录'),
                      style: Theme.of(context).textTheme.bodySmall
                          ?.copyWith(
                              color: colorScheme.onSurfaceVariant),
                    ),
                  ),
                  OutlinedButton(
                    onPressed: busy ? null : onClearResidue,
                    child: Text(tr('清理残留')),
                  ),
                ],
              ),
            ],
            for (final HubOAuthBinding binding in hubBindings) ...<Widget>[
              const SizedBox(height: 10),
              _HubAccountRow(
                binding: binding,
                busy: busy,
                onDisconnect: onDisconnectHub == null
                    ? null
                    : () => onDisconnectHub!(binding),
                onRefresh: onRefreshHub == null
                    ? null
                    : () => onRefreshHub!(binding),
                onReauth: onReauthHub == null
                    ? null
                    : () => onReauthHub!(binding),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

/// 已连接账号一行: 中性占位图标 + 账号名 + 独立断开。
class _AccountRow extends StatelessWidget {
  const _AccountRow({
    required this.account,
    required this.busy,
    required this.onDisconnect,
    this.def,
  });

  final ThirdPartyAccount account;

  /// 自定义连接器无目录定义, 健康/过期行只对目录连接器显示。
  final ThirdPartyConnectorDef? def;
  final bool busy;
  final VoidCallback onDisconnect;

  /// 健康副行: 连接时间 + 过期提醒。无数据不编。
  String? get _healthLine {
    final ThirdPartyConnectorDef? d = def;
    if (d == null) return null;
    final List<String> parts = <String>[];
    final DateTime? at = account.connectedAt;
    if (at != null) {
      String two(int v) => v.toString().padLeft(2, '0');
      parts.add(trf('连接于 {0}', <Object?>[
        '${two(at.month)}-${two(at.day)} ${two(at.hour)}:${two(at.minute)}'
      ]));
    }
    switch (connectorAccountHealth(d, account, now: DateTime.now())) {
      case ConnectorAccountHealth.likelyExpired:
        parts.add(tr('令牌可能已过期, 重新粘贴恢复'));
      case ConnectorAccountHealth.expiringSoon:
        parts.add(tr('令牌即将过期'));
      case ConnectorAccountHealth.degraded:
        parts.add(tr('云端降级'));
      case ConnectorAccountHealth.pendingSync:
        parts.add(tr('待同步'));
      case ConnectorAccountHealth.ok:
        if (d.tokenTtl != null && at != null) {
          parts.add(trf('令牌约 {0} 小时有效',
              <Object?>[d.tokenTtl!.inHours]));
        }
    }
    return parts.isEmpty ? null : parts.join(' · ');
  }

  @override
  Widget build(BuildContext context) {
    final ColorScheme colorScheme = Theme.of(context).colorScheme;
    final String label = account.displayLabel;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      decoration: BoxDecoration(
        color: colorScheme.surfaceContainerHighest.withValues(alpha: 0.5),
        borderRadius: BorderRadius.circular(AppRadius.small),
      ),
      child: Row(
        children: <Widget>[
          CircleAvatar(
            radius: 14,
            backgroundColor: colorScheme.primaryContainer,
            // A5: 无 logo 不拿账号首字母冒充头像, 中性占位图标。
            child: Icon(
              Icons.person_outline,
              size: 16,
              color: colorScheme.onPrimaryContainer,
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(
                  account.cloudPendingSync
                      ? '$label · ${tr('待同步')}'
                      : account.cloudDegraded
                          ? '$label · ${tr('云端降级')}'
                          : label,
                  style: Theme.of(context).textTheme.bodyMedium,
                  overflow: TextOverflow.ellipsis,
                ),
                if (_healthLine != null)
                  Text(
                    _healthLine!,
                    style: Theme.of(context).textTheme.bodySmall?.copyWith(
                          color: colorScheme.onSurfaceVariant,
                        ),
                    overflow: TextOverflow.ellipsis,
                  ),
              ],
            ),
          ),
          // 状态只在卡片头显示, 账号行不重复"已连接" (主人 2026-12-13)。
          OutlinedButton(
            onPressed: busy ? null : onDisconnect,
            child: Text(tr('断开')),
          ),
        ],
      ),
    );
  }
}

/// 连接弹窗 (公开给 widget 测试钉首格拆分 UI 路径)。
class ConnectorConnectDialog extends StatefulWidget {
  const ConnectorConnectDialog({
    required this.def,
    this.again = false,
    this.askAccountLabel = false,
    this.pasteExpanded = false,
    this.oauthConfigured = true,
    this.hubMode = false,
  });

  final ThirdPartyConnectorDef def;

  /// 已有账号时再连一个, 标题明示不会覆盖已有账号。
  final bool again;

  /// 自定义连接器没有探活标识, 让用户给账号起备注名。
  final bool askAccountLabel;

  /// 一键登录失败后重开时直接展开粘贴备路。
  final bool pasteExpanded;

  /// A-class C5: false greys the login button with explicit
  /// unconfigured wording; paste fallback stays available.
  final bool oauthConfigured;

  /// audit-s3 #4/#5: A-class 备路接 Hub, 弹窗拆两档
  /// (手动令牌 24h / 长期凭据) 并要求填 Hub 账号标识。
  final bool hubMode;

  @override
  State<ConnectorConnectDialog> createState() => _ConnectDialogState();
}

class _ConnectDialogState extends State<ConnectorConnectDialog> {
  final GlobalKey<FormState> _formKey = GlobalKey<FormState>();
  final TextEditingController _keyController = TextEditingController();
  final TextEditingController _labelController = TextEditingController();
  final TextEditingController _hubAccountController = TextEditingController();
  String _hubFallback = 'paste';
  late final List<TextEditingController> _fieldControllers =
      <TextEditingController>[
    for (int i = 0; i < widget.def.keyFields.length; i++)
      TextEditingController(),
  ];

  /// 有一键登录时粘贴默认折叠为高级选项 (第 8 条);
  /// 无一键登录时粘贴就是主路, 不折叠。
  late bool _showPaste =
      !widget.def.hasOneClickLogin || widget.pasteExpanded;

  @override
  void dispose() {
    _keyController.dispose();
    _labelController.dispose();
    _hubAccountController.dispose();
    for (final TextEditingController c in _fieldControllers) {
      c.dispose();
    }
    super.dispose();
  }

  /// 整串粘进第一格自动拆到各格 (老格式兼容)。只在后面各格
  /// 全空时拆: 后格已有手工编辑时逐字改首格永不重拆覆盖 (B3)。
  void _maybeSplitWhole(String value) {
    if (widget.def.keyFields.isEmpty) return;
    if (_fieldControllers
        .skip(1)
        .any((TextEditingController c) => c.text.trim().isNotEmpty)) {
      return;
    }
    final List<String>? parts = splitConnectorKey(widget.def, value);
    if (parts == null) return;
    for (int i = 0; i < parts.length; i++) {
      _fieldControllers[i].text = parts[i];
    }
  }

  String get _composedKey => widget.def.keyFields.isEmpty
      ? _keyController.text
      : composeConnectorKey(
          widget.def,
          <String>[
            for (final TextEditingController c in _fieldControllers) c.text,
          ],
        );

  Widget _pasteForm(BuildContext context) {
    if (widget.def.keyFields.isEmpty) {
      return PasswordTextFormField(
        controller: _keyController,
        labelText: widget.def.keyHint,
        validator: (String? value) =>
            (value == null || value.trim().isEmpty)
                ? tr('请先粘贴密钥')
                : null,
      );
    }
    // 复合凭据拆多字段 (第 8 条): 逐格填, 不用记分隔符格式;
    // 提交时拼回原整串走原校验。整串粘第一格自动拆格。
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        for (int i = 0; i < widget.def.keyFields.length; i++) ...<Widget>[
          if (i > 0) const SizedBox(height: 12),
          if (widget.def.keyFields[i].secret)
            PasswordTextFormField(
              controller: _fieldControllers[i],
              labelText: widget.def.keyFields[i].label,
              hintText: widget.def.keyFields[i].hint,
              // 首格是密钥格 (Trello/Kling) 也要接整串拆分 (B1)。
              onChanged: i == 0 ? _maybeSplitWhole : null,
              validator: (String? value) =>
                  !widget.def.keyFields[i].optional &&
                          (value == null || value.trim().isEmpty)
                      ? trf('请先填 {0}',
                          <Object?>[widget.def.keyFields[i].label])
                      : null,
            )
          else
            TextFormField(
              controller: _fieldControllers[i],
              decoration: InputDecoration(
                labelText: widget.def.keyFields[i].label,
                hintText: widget.def.keyFields[i].hint,
              ),
              autocorrect: false,
              enableSuggestions: false,
              onChanged: i == 0 ? _maybeSplitWhole : null,
              validator: (String? value) =>
                  !widget.def.keyFields[i].optional &&
                          (value == null || value.trim().isEmpty)
                      ? trf('请先填 {0}',
                          <Object?>[widget.def.keyFields[i].label])
                      : null,
            ),
        ],
        const SizedBox(height: 8),
        Text(
          tr('逐格填即可, 不用拼格式; 整串粘进第一格会自动拆开。'),
          style: Theme.of(context).textTheme.bodySmall?.copyWith(
                color: Theme.of(context).colorScheme.onSurfaceVariant,
              ),
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text(
        widget.again
            ? trf('再连接一个 {0} 账号', <Object?>[widget.def.name])
            : trf('连接 {0}', <Object?>[widget.def.name]),
      ),
      content: SizedBox(
        width: 420,
        child: Form(
          key: _formKey,
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(
                  widget.again
                      ? trf('{0}\n这是新增一个账号, 已连接的账号不会被覆盖。',
                          <Object?>[widget.def.keyHelp])
                      : widget.def.keyHelp,
                  style: Theme.of(context).textTheme.bodySmall,
                ),
                if (widget.def.hasOneClickLogin) ...<Widget>[
                  const SizedBox(height: 16),
                  FilledButton.icon(
                    onPressed: widget.oauthConfigured
                        ? () => Navigator.of(context).pop((
                          key: '',
                          accountLabel: '',
                          googleLogin: widget.def.googleSignIn,
                          notionLogin: widget.def.notionSignIn,
                          hubFallback: null,
                          hubAccount: '',
                        ))
                        : null,
                    icon: const Icon(Icons.login, size: 18),
                    label: Text(widget.def.notionSignIn
                        ? tr('用 Notion 登录连接')
                        : tr('用 Google 登录连接')),
                  ),
                  if (!widget.oauthConfigured) ...<Widget>[
                    const SizedBox(height: 8),
                    Text(
                      trf('未配置: 管理员尚未配置 {0} OAuth, 暂不可连接',
                          <Object?>[widget.def.name]),
                      style: Theme.of(context).textTheme.bodySmall,
                    ),
                  ],
                  const SizedBox(height: 8),
                  // Fill-key collapsed by default (C5 advanced
                  // fallback): manual token / advanced credential
                  // are labelled as such, never as connected.
                  // 粘贴降高级折叠: 默认只露一键登录。
                  TextButton.icon(
                    onPressed: () =>
                        setState(() => _showPaste = !_showPaste),
                    icon: Icon(
                      _showPaste ? Icons.expand_less : Icons.expand_more,
                      size: 18,
                    ),
                    label: Text(tr('高级备选: 手动令牌 (24h) / 长期凭据')),
                  ),
                ],
                if (_showPaste) ...<Widget>[
                  if (widget.hubMode) ...<Widget>[
                    const SizedBox(height: 12),
                    Wrap(
                      spacing: 8,
                      children: <Widget>[
                        ChoiceChip(
                          label: Text(tr('手动令牌 (只读, 24 小时)')),
                          selected: _hubFallback == 'paste',
                          onSelected: (_) =>
                              setState(() => _hubFallback = 'paste'),
                        ),
                        ChoiceChip(
                          label: Text(tr('长期凭据 (高级备选)')),
                          selected: _hubFallback == 'advanced',
                          onSelected: (_) =>
                              setState(() => _hubFallback = 'advanced'),
                        ),
                      ],
                    ),
                    const SizedBox(height: 8),
                    Text(
                      tr('两档都只存 Hub, 不计已连接; 长期凭据只读使用。'),
                      style: Theme.of(context).textTheme.bodySmall,
                    ),
                    const SizedBox(height: 12),
                    TextFormField(
                      controller: _hubAccountController,
                      decoration: InputDecoration(
                        labelText: tr('Hub 账号标识'),
                        hintText: tr('如 工作区名 / 邮箱, 用于区分账号'),
                      ),
                      autocorrect: false,
                      enableSuggestions: false,
                      validator: (String? value) =>
                          (value == null || value.trim().isEmpty)
                              ? tr('请先填 Hub 账号标识')
                              : null,
                    ),
                  ],
                  if (widget.askAccountLabel) ...<Widget>[
                    const SizedBox(height: 12),
                    TextFormField(
                      controller: _labelController,
                      decoration: InputDecoration(
                        labelText: tr('账号备注名 (可选)'),
                        hintText: tr('如 工作账号 / 个人账号'),
                      ),
                    ),
                  ],
                  const SizedBox(height: 12),
                  _pasteForm(context),
                ],
              ],
            ),
          ),
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: Text(tr('取消')),
        ),
        if (_showPaste)
          FilledButton(
            onPressed: () {
              if (!_formKey.currentState!.validate()) return;
              Navigator.of(context).pop((
                key: _composedKey,
                accountLabel: _labelController.text.trim(),
                googleLogin: false,
                notionLogin: false,
                hubFallback: widget.hubMode ? _hubFallback : null,
                hubAccount: _hubAccountController.text.trim(),
              ));
            },
            child: Text(tr('校验并连接')),
          ),
      ],
    );
  }
}

/// 官方 logo 瓦片: 44px 圆角, 深色底可辨; 无 logo 时用插头图标。
class _ConnectorLogo extends StatelessWidget {
  const _ConnectorLogo({this.logoAsset, this.iconBytes});

  final String? logoAsset;
  final Uint8List? iconBytes;

  @override
  Widget build(BuildContext context) {
    final ColorScheme colorScheme = Theme.of(context).colorScheme;
    Widget child;
    if (iconBytes != null) {
      child = Image.memory(iconBytes!, fit: BoxFit.cover);
    } else if (logoAsset != null) {
      child = Padding(
        padding: const EdgeInsets.all(6),
        child: Image.asset(logoAsset!, fit: BoxFit.contain),
      );
    } else {
      // 自定义连接器默认专属图标。
      child = Icon(
        Icons.extension,
        size: 24,
        color: colorScheme.onPrimaryContainer,
      );
    }
    return Container(
      width: 44,
      height: 44,
      decoration: BoxDecoration(
        color: colorScheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(AppRadius.small),
      ),
      clipBehavior: Clip.antiAlias,
      child: child,
    );
  }
}

class _CustomCard extends StatelessWidget {
  const _CustomCard({
    required this.custom,
    required this.busy,
    required this.onConnect,
    required this.onDisconnectAccount,
    required this.onDelete,
  });

  final CustomConnector custom;
  final bool busy;
  final VoidCallback onConnect;
  final void Function(ThirdPartyAccount account) onDisconnectAccount;
  final VoidCallback onDelete;

  Uint8List? get _iconBytes {
    final String? icon = custom.iconBase64;
    if (icon == null) return null;
    try {
      return base64Decode(icon);
    } catch (_) {
      return null;
    }
  }

  String get _subtitle {
    final List<String> parts = <String>[
      if (custom.description.isNotEmpty) custom.description,
      if (custom.baseUrl.isNotEmpty) custom.baseUrl,
    ];
    return parts.isEmpty ? tr('自定义连接器') : parts.join(' · ');
  }

  String get _statusLabel {
    if (!custom.connected) return tr('未连接');
    return custom.accounts.length > 1
        ? trf('已连接 {0} 个账号', <Object?>[custom.accounts.length])
        : tr('已连接');
  }

  @override
  Widget build(BuildContext context) {
    final ColorScheme colorScheme = Theme.of(context).colorScheme;
    return Card(
      elevation: 0,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadius.large),
        side: BorderSide(color: colorScheme.outlineVariant),
      ),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Row(
              children: <Widget>[
                _ConnectorLogo(iconBytes: _iconBytes),
                const SizedBox(width: 14),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      Text(
                        custom.name,
                        style: Theme.of(context).textTheme.titleSmall,
                      ),
                      const SizedBox(height: 4),
                      Text(
                        _subtitle,
                        style: Theme.of(context).textTheme.bodySmall
                            ?.copyWith(color: colorScheme.onSurfaceVariant),
                      ),
                    ],
                  ),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 8,
                    vertical: 4,
                  ),
                  decoration: BoxDecoration(
                    color: custom.connected
                        ? colorScheme.primaryContainer
                        : colorScheme.surfaceContainerHighest,
                    borderRadius: BorderRadius.circular(AppRadius.small),
                  ),
                  child: Text(
                    _statusLabel,
                    style: Theme.of(context).textTheme.labelSmall,
                  ),
                ),
                const SizedBox(width: 12),
                if (custom.connected)
                  OutlinedButton.icon(
                    onPressed: busy ? null : onConnect,
                    icon: const Icon(Icons.add, size: 18),
                    label: Text(tr('再连接一个')),
                  )
                else
                  FilledButton(
                    onPressed: busy ? null : onConnect,
                    child: Text(tr('连接')),
                  ),
                IconButton(
                  tooltip: tr('删除'),
                  onPressed: busy ? null : onDelete,
                  icon: const Icon(Icons.delete_outline),
                ),
              ],
            ),
            for (final ThirdPartyAccount account
                in custom.accounts) ...<Widget>[
              const SizedBox(height: 10),
              _AccountRow(
                account: account,
                busy: busy,
                onDisconnect: () => onDisconnectAccount(account),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _CustomFormResult {
  const _CustomFormResult({
    required this.name,
    required this.description,
    required this.baseUrl,
    required this.key,
    this.iconBase64,
    this.accountLabel = '',
  });

  final String name;
  final String description;
  final String baseUrl;
  final String key;
  final String? iconBase64;
  final String accountLabel;
}

/// 新建自定义连接器表单: 名称必填, 说明/服务地址/密钥可选,
/// 图标可上传图片, 不上传用默认专属图标。
class _CustomConnectorDialog extends StatefulWidget {
  const _CustomConnectorDialog();

  @override
  State<_CustomConnectorDialog> createState() => _CustomConnectorDialogState();
}

class _CustomConnectorDialogState extends State<_CustomConnectorDialog> {
  final GlobalKey<FormState> _formKey = GlobalKey<FormState>();
  final TextEditingController _nameController = TextEditingController();
  final TextEditingController _descController = TextEditingController();
  final TextEditingController _urlController = TextEditingController();
  final TextEditingController _keyController = TextEditingController();
  final TextEditingController _labelController = TextEditingController();
  Uint8List? _iconBytes;
  String? _iconError;

  @override
  void dispose() {
    _nameController.dispose();
    _descController.dispose();
    _urlController.dispose();
    _keyController.dispose();
    _labelController.dispose();
    super.dispose();
  }

  Future<void> _pickIcon() async {
    final FilePickerResult? picked = await FilePicker.platform.pickFiles(
      type: FileType.image,
      withData: true,
    );
    final Uint8List? bytes = picked?.files.single.bytes;
    if (bytes == null || !mounted) return;
    if (base64Encode(bytes).length > CustomConnectorStore.maxIconBase64Length) {
      setState(() => _iconError = tr('图标图片太大了, 换一张小一点的'));
      return;
    }
    setState(() {
      _iconBytes = bytes;
      _iconError = null;
    });
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text(tr('新建自定义连接器')),
      content: SizedBox(
        width: 440,
        child: Form(
          key: _formKey,
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Row(
                  children: <Widget>[
                    _ConnectorLogo(iconBytes: _iconBytes),
                    const SizedBox(width: 12),
                    OutlinedButton.icon(
                      onPressed: _pickIcon,
                      icon: const Icon(Icons.image_outlined, size: 18),
                      label: Text(_iconBytes == null ? tr('上传图标') : tr('换图标')),
                    ),
                    if (_iconBytes != null)
                      TextButton(
                        onPressed: () => setState(() => _iconBytes = null),
                        child: Text(tr('用默认图标')),
                      ),
                  ],
                ),
                if (_iconError != null) ...<Widget>[
                  const SizedBox(height: 6),
                  Text(
                    _iconError!,
                    style: TextStyle(
                      color: Theme.of(context).colorScheme.error,
                    ),
                  ),
                ],
                const SizedBox(height: 12),
                TextFormField(
                  controller: _nameController,
                  decoration: InputDecoration(labelText: tr('名称')),
                  validator: (String? value) =>
                      (value == null || value.trim().isEmpty)
                      ? tr('请先填连接器名称')
                      : null,
                ),
                const SizedBox(height: 12),
                TextFormField(
                  controller: _descController,
                  decoration: InputDecoration(
                    labelText: tr('说明 (可选)'),
                    hintText: tr('这个服务是干什么的'),
                  ),
                ),
                const SizedBox(height: 12),
                TextFormField(
                  controller: _urlController,
                  decoration: InputDecoration(
                    labelText: tr('服务地址 (可选)'),
                    hintText: 'https://api.example.com',
                  ),
                  keyboardType: TextInputType.url,
                ),
                const SizedBox(height: 12),
                TextFormField(
                  controller: _labelController,
                  decoration: InputDecoration(
                    labelText: tr('账号备注名 (可选)'),
                    hintText: tr('如 工作账号 / 个人账号'),
                  ),
                ),
                const SizedBox(height: 12),
                PasswordTextFormField(
                  controller: _keyController,
                  labelText: tr('密钥 / 令牌 (可选)'),
                  hintText: tr('填了即已连接, 只存在这台电脑的安全存储里'),
                ),
              ],
            ),
          ),
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: Text(tr('取消')),
        ),
        FilledButton(
          onPressed: () {
            if (!_formKey.currentState!.validate()) return;
            Navigator.of(context).pop(
              _CustomFormResult(
                name: _nameController.text.trim(),
                description: _descController.text.trim(),
                baseUrl: _urlController.text.trim(),
                key: _keyController.text.trim(),
                iconBase64: _iconBytes == null
                    ? null
                    : base64Encode(_iconBytes!),
                accountLabel: _labelController.text.trim(),
              ),
            );
          },
          child: Text(tr('添加')),
        ),
      ],
    );
  }
}

/// audit-s3 #1/#2/#3: Hub 绑定一行。状态如实标: OAuth 已连接 /
/// 手动令牌·长期凭据不计已连接 / needs_reauth 露重新授权。
class _HubAccountRow extends StatelessWidget {
  const _HubAccountRow({
    required this.binding,
    required this.busy,
    this.onDisconnect,
    this.onRefresh,
    this.onReauth,
  });

  final HubOAuthBinding binding;
  final bool busy;
  final VoidCallback? onDisconnect;
  final VoidCallback? onRefresh;
  final VoidCallback? onReauth;

  String get _stateLabel {
    if (binding.needsReauth) return tr('需要重新授权');
    return switch (binding.connectionState) {
      'connected' => tr('Hub 已连接'),
      'manual_token' => tr('手动令牌 (不计已连接)'),
      'advanced_credential' => tr('长期凭据 (不计已连接)'),
      _ => binding.countsAsConnected
          ? tr('Hub 已连接')
          : tr('备路凭据 (不计已连接)'),
    };
  }

  @override
  Widget build(BuildContext context) {
    final ColorScheme colorScheme = Theme.of(context).colorScheme;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      decoration: BoxDecoration(
        color: colorScheme.surfaceContainerHighest.withValues(alpha: 0.5),
        borderRadius: BorderRadius.circular(AppRadius.small),
      ),
      child: Row(
        children: <Widget>[
          CircleAvatar(
            radius: 14,
            backgroundColor: colorScheme.primaryContainer,
            child: Icon(
              Icons.cloud_outlined,
              size: 16,
              color: colorScheme.onPrimaryContainer,
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(binding.account,
                    style: Theme.of(context).textTheme.bodyMedium,
                    overflow: TextOverflow.ellipsis),
                Text(_stateLabel,
                    style: Theme.of(context).textTheme.bodySmall?.copyWith(
                          color: binding.needsReauth
                              ? colorScheme.error
                              : colorScheme.onSurfaceVariant,
                        ),
                    overflow: TextOverflow.ellipsis),
              ],
            ),
          ),
          if (binding.needsReauth && onReauth != null)
            FilledButton(
              onPressed: busy ? null : onReauth,
              child: Text(tr('重新授权')),
            )
          else if (binding.origin == 'oauth' && onRefresh != null)
            OutlinedButton(
              onPressed: busy ? null : onRefresh,
              child: Text(tr('刷新')),
            ),
          const SizedBox(width: 8),
          OutlinedButton(
            onPressed: busy ? null : onDisconnect,
            child: Text(tr('断开')),
          ),
        ],
      ),
    );
  }
}

/// audit-s3 #6/#7: 管理员 OAuth 密钥切换入口。secret 只进
/// 密码框与请求体, 提交后立即清空, 不回显、不落日志;
/// 状态读 (GET) 只显窗口/回滚状态。非管理员由 Hub 403。
class _SecretSwitchAdminTile extends StatefulWidget {
  const _SecretSwitchAdminTile({required this.flow});

  final HubOAuthFlow flow;

  @override
  State<_SecretSwitchAdminTile> createState() =>
      _SecretSwitchAdminTileState();
}

class _SecretSwitchAdminTileState extends State<_SecretSwitchAdminTile> {
  static const List<String> _providers = <String>[
    'notion',
    'gmail',
    'youtube',
    'google_workspace',
  ];
  String _provider = 'notion';
  Map<String, dynamic>? _status;
  bool _busy = false;
  final TextEditingController _oldController = TextEditingController();
  final TextEditingController _newController = TextEditingController();

  @override
  void dispose() {
    _oldController.dispose();
    _newController.dispose();
    super.dispose();
  }

  void _snack(String text) {
    if (!mounted) return;
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(text)));
  }

  Future<void> _loadStatus() async {
    setState(() => _busy = true);
    try {
      final Map<String, dynamic> status =
          await widget.flow.secretSwitchStatus(_provider);
      if (!mounted) return;
      setState(() => _status = status);
    } catch (error) {
      _snack(error is ApiException
          ? error.message
          : tr('读不到切换状态, 请重试'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _run(Future<Map<String, dynamic>> Function() action,
      String done) async {
    setState(() => _busy = true);
    try {
      await action();
      _snack(done);
      await _loadStatus();
    } catch (error) {
      _snack(error is ApiException ? error.message : tr('操作失败, 请重试'));
    } finally {
      // secret 不留输入框, 不回显。
      _oldController.clear();
      _newController.clear();
      if (mounted) setState(() => _busy = false);
    }
  }

  String get _statusLabel {
    final Map<String, dynamic>? status = _status;
    if (status == null) return tr('尚未读取切换状态');
    if (status['rolled_back'] == true) {
      return tr('已回滚到旧密钥 (窗口内)');
    }
    if (status['switch_active'] == true) {
      return tr('切换窗口开启中 (72 小时双读)');
    }
    return tr('无进行中的切换');
  }

  @override
  Widget build(BuildContext context) {
    return ExpansionTile(
      tilePadding: EdgeInsets.zero,
      childrenPadding: EdgeInsets.zero,
      title: Text(tr('管理员: OAuth 密钥切换'),
          style: Theme.of(context).textTheme.titleSmall),
      subtitle: Text(_statusLabel,
          style: Theme.of(context).textTheme.bodySmall),
      children: <Widget>[
        Row(
          children: <Widget>[
            DropdownButton<String>(
              value: _provider,
              items: <DropdownMenuItem<String>>[
                for (final String provider in _providers)
                  DropdownMenuItem<String>(
                      value: provider, child: Text(provider)),
              ],
              onChanged: _busy
                  ? null
                  : (String? value) {
                      if (value == null) return;
                      setState(() {
                        _provider = value;
                        _status = null;
                      });
                    },
            ),
            const SizedBox(width: 8),
            OutlinedButton(
              onPressed: _busy ? null : _loadStatus,
              child: Text(tr('查看状态')),
            ),
          ],
        ),
        const SizedBox(height: 8),
        PasswordTextFormField(
          controller: _oldController,
          labelText: tr('旧密钥'),
        ),
        const SizedBox(height: 8),
        PasswordTextFormField(
          controller: _newController,
          labelText: tr('新密钥'),
        ),
        const SizedBox(height: 8),
        Row(
          children: <Widget>[
            FilledButton(
              onPressed: _busy
                  ? null
                  : () => _run(
                        () => widget.flow.secretSwitch(_provider,
                            _oldController.text, _newController.text),
                        tr('已开始切换, 72 小时内新旧密钥双读'),
                      ),
              child: Text(tr('开始切换')),
            ),
            const SizedBox(width: 8),
            OutlinedButton(
              onPressed: _busy
                  ? null
                  : () => _run(
                        () => widget.flow
                            .secretRollback(_provider, _oldController.text),
                        tr('已回滚到旧密钥'),
                      ),
              child: Text(tr('回滚到旧密钥')),
            ),
          ],
        ),
        const SizedBox(height: 4),
        Text(
          tr('密钥只发 Hub, 本机不保存、不回显。回滚只在切换窗口内可用。'),
          style: Theme.of(context).textTheme.bodySmall,
        ),
      ],
    );
  }
}
