part of 'third_party_connectors_section.dart';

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
