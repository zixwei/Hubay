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
import '../core/time_format.dart';

part 'third_party_connectors_section_connect.dart';
part 'third_party_connectors_section_hub.dart';
part 'third_party_connectors_section_ui.dart';
part 'third_party_connectors_section_custom_ops.dart';
part 'third_party_connectors_section_card.dart';
part 'third_party_connectors_section_account.dart';
part 'third_party_connectors_section_dialog.dart';
part 'third_party_connectors_section_custom.dart';
part 'third_party_connectors_section_hub_rows.dart';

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


/// third_party_connectors_section 拆分 (2026-12-31): 状态字段与
/// 生命周期/build 留门面类, 方法按域逐字搬进 part mixin;
/// core 抽象声明字段与跨域方法, 公开 API 与行为不变。
abstract class _ThirdPartyConnectorsSectionStateCore
    extends ConsumerState<ThirdPartyConnectorsSection> {
  List<ThirdPartyConnection> get _connections; // ignore: unused_element
  set _connections(List<ThirdPartyConnection> value); // ignore: unused_element
  bool get _loading; // ignore: unused_element
  set _loading(bool value); // ignore: unused_element
  String? get _error; // ignore: unused_element
  set _error(String? value); // ignore: unused_element
  Set<String> get _busyIds; // ignore: unused_element
  List<CustomConnector> get _custom; // ignore: unused_element
  set _custom(List<CustomConnector> value); // ignore: unused_element
  List<HubOAuthBinding> get _hubBindings; // ignore: unused_element
  set _hubBindings(List<HubOAuthBinding> value); // ignore: unused_element
  ThirdPartyCategory? get _category; // ignore: unused_element
  set _category(ThirdPartyCategory? value); // ignore: unused_element
  String get _query; // ignore: unused_element
  set _query(String value); // ignore: unused_element
  Future<void> _load(); // ignore: unused_element
  Future<void> _connect(ThirdPartyConnection connection, {bool pasteExpanded}); // ignore: unused_element, unused_element_parameter
  Future<void> _disconnect(ThirdPartyConnection connection, ThirdPartyAccount account); // ignore: unused_element
  Future<void> _clearResidue(ThirdPartyConnection connection); // ignore: unused_element
  HubOAuthFlow get _hubFlow; // ignore: unused_element
  List<HubOAuthBinding> _hubFor(ThirdPartyConnection connection); // ignore: unused_element
  void _snack(String text); // ignore: unused_element
  String _hubErrorText(Object error, String fallback); // ignore: unused_element
  Future<void> _disconnectHub(ThirdPartyConnection connection, HubOAuthBinding binding); // ignore: unused_element
  Future<void> _refreshHub(ThirdPartyConnection connection, HubOAuthBinding binding); // ignore: unused_element
  Future<void> _reauthHub(ThirdPartyConnection connection, HubOAuthBinding binding); // ignore: unused_element
  List<ThirdPartyConnection> get _visible; // ignore: unused_element
  Widget _expiryBanner(BuildContext context); // ignore: unused_element
  Widget _buildCategoryBar(BuildContext context); // ignore: unused_element
  Future<void> _addCustom(); // ignore: unused_element
  Future<void> _connectCustom(CustomConnector custom); // ignore: unused_element
  ThirdPartyConnectorDef _customDef(CustomConnector custom); // ignore: unused_element
  Future<void> _disconnectCustom(CustomConnector custom, ThirdPartyAccount account); // ignore: unused_element
  Future<void> _deleteCustom(CustomConnector custom); // ignore: unused_element
}
class _ThirdPartyConnectorsSectionState
    extends _ThirdPartyConnectorsSectionStateCore
    with _SectionConnectMixin,
        _SectionHubMixin,
        _SectionUiMixin,
        _SectionCustomOpsMixin {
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

}
