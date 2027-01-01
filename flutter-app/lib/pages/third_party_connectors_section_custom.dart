part of 'third_party_connectors_section.dart';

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
