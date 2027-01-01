part of 'third_party_connectors_section.dart';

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
