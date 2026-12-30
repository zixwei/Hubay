part of 'main.dart';

/// 连接远程服务器 (高级设置, 给自托管远程 Hub 的用户): 填写 Hub 地址与租户密钥,
/// 保存后切到远程模式并用带密钥的 /agents 校验, 失败则恢复原连接方式; 支持清除凭据。
/// 默认的内置 Hub 不经过这个表单。
class SettingsPage extends ConsumerStatefulWidget {
  const SettingsPage({super.key, this.onCredentialsSaved, this.onUseEmbedded});

  final VoidCallback? onCredentialsSaved;

  /// 非空时显示"使用内置 Hub"按钮 (远程模式下还没有凭据时)。
  final VoidCallback? onUseEmbedded;

  @override
  ConsumerState<SettingsPage> createState() => _SettingsPageState();
}

class _SettingsPageState extends ConsumerState<SettingsPage> {
  final TextEditingController _hubUrlController = TextEditingController();
  final TextEditingController _tenantKeyController = TextEditingController();
  final TextEditingController _tenantIdController = TextEditingController();
  bool _verifying = false;
  bool _hasExistingCreds = false;

  @override
  void initState() {
    super.initState();
    _hubUrlController.addListener(() {
      if (mounted) setState(() {});
    });
    _loadCurrent();
  }

  /// 明文 http 且非本机: 访问密钥将明文传输。
  bool get _isPlainHttpNonLoopback {
    final uri = Uri.tryParse(_hubUrlController.text.trim());
    if (uri == null || uri.scheme != 'http') return false;
    final host = uri.host.toLowerCase();
    return host != 'localhost' && host != '127.0.0.1' && host != '[::1]';
  }

  Future<void> _loadCurrent() async {
    final AuthStore authStore = ref.read(authStoreProvider);
    final String hubUrl = await authStore.readHubUrl();
    final String? tenantId = await authStore.readTenantId();
    final existing = await authStore.readRawRemoteCredentials();
    _hasExistingCreds = existing.key != null && existing.url != null;
    if (!mounted) {
      return;
    }
    setState(() {
      _hubUrlController.text = hubUrl;
      _tenantIdController.text = tenantId ?? '';
    });
  }

  @override
  void dispose() {
    _hubUrlController.dispose();
    _tenantKeyController.dispose();
    _tenantIdController.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    final String hubUrl = _hubUrlController.text.trim();
    final String tenantKey = _tenantKeyController.text.trim();
    if (hubUrl.isEmpty || tenantKey.isEmpty) {
      showGlobalError(tr('请填写服务器地址和访问密钥'));
      return;
    }
    setState(() {
      _verifying = true;
    });
    final AuthStore authStore = ref.read(authStoreProvider);
    final String tenantId = _tenantIdController.text.trim();
    final HubMode previousMode = await authStore.readHubMode();
    final previousCreds = await authStore.readRawRemoteCredentials();
    await authStore.saveCredentials(
      tenantKey: tenantKey,
      hubUrl: hubUrl,
      tenantId: tenantId.isEmpty ? null : tenantId,
    );
    // 先切到远程, 下面的校验请求才会发往刚填的地址 (而不是内置 Hub)。
    await authStore.setHubMode(HubMode.remote);
    try {
      final ApiClient apiClient = ref.read(apiClientProvider);
      // 用带密钥的 /agents 校验: /health 无鉴权, 错密钥也能过。
      await apiClient.getList('/agents');
      if (!mounted) {
        return;
      }
      widget.onCredentialsSaved?.call();
    } on ApiException catch (error) {
      // Roll back to previous good credentials; never clear() here,
      // that would destroy a working remote config on a typo.
      if (previousCreds.key != null && previousCreds.url != null) {
        await authStore.saveCredentials(
          tenantKey: previousCreds.key!, hubUrl: previousCreds.url!,
          tenantId: previousCreds.tenantId);
      } else {
        await authStore.clear();
      }
      await authStore.setHubMode(previousMode);
      if (!mounted) {
        return;
      }
      showGlobalError(error.message);
    } finally {
      if (mounted) {
        setState(() {
          _verifying = false;
        });
      }
    }
  }


  /// 一键轮换访问密钥: 服务器生成新 key 并吊销旧 key, 新 key 直接写安全
  /// 存储, 全程不显示明文, 用户不用填任何东西。
  Future<void> _rotateKey() async {
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(tr('一键轮换访问密钥')),
        content: Text(tr('服务器将生成新密钥并立即作废旧密钥, 本机自动换上新密钥。其他用旧密钥连接的设备将断开。继续?')),
        actions: <Widget>[
          TextButton(onPressed: () => Navigator.of(ctx).pop(false), child: Text(tr('取消'))),
          ElevatedButton(onPressed: () => Navigator.of(ctx).pop(true), child: Text(tr('轮换'))),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    setState(() { _verifying = true; });
    try {
      final ApiClient apiClient = ref.read(apiClientProvider);
      final Map<String, dynamic> res = await apiClient.post('/tenant-key/rotate');
      final String newKey = (res['tenant_key'] ?? '').toString();
      if (newKey.isEmpty) throw ApiException(statusCode: 0, message: tr('轮换失败: 服务器未返回新密钥'));
      final AuthStore authStore = ref.read(authStoreProvider);
      final existing = await authStore.readRawRemoteCredentials();
      await authStore.saveCredentials(
        tenantKey: newKey,
        hubUrl: existing.url ?? _hubUrlController.text.trim(),
        tenantId: existing.tenantId,
      );
      await apiClient.getList('/agents');
      if (!mounted) return;
      widget.onCredentialsSaved?.call();
    } on ApiException catch (error) {
      if (mounted) showGlobalError(error.message);
    } finally {
      if (mounted) setState(() { _verifying = false; });
    }
  }

  Future<void> _clear() async {
    final AuthStore authStore = ref.read(authStoreProvider);
    await authStore.clear();
    _tenantKeyController.clear();
    _tenantIdController.clear();
    if (!mounted) {
      return;
    }
    widget.onCredentialsSaved?.call();
  }

  /// A1: push 进来的连接页必须能退回去 (返回/取消/Esc);
  /// 根页面 (远程无凭据) canPop 为假, 不显返回也不退。
  void _cancel() {
    if (_verifying) return;
    if (Navigator.of(context).canPop()) Navigator.of(context).pop();
  }

  @override
  Widget build(BuildContext context) {
    final bool canPop = Navigator.of(context).canPop();
    return CallbackShortcuts(
      bindings: <ShortcutActivator, VoidCallback>{
        const SingleActivator(LogicalKeyboardKey.escape): _cancel,
      },
      child: Focus(
        autofocus: true,
        child: Scaffold(
      body: Column(
        children: <Widget>[
          AppTopBar(
            pageTitle: tr('连接远程服务器'),
            leading: canPop
                ? IconButton(
                    icon: const Icon(Icons.arrow_back),
                    tooltip: tr('返回'),
                    onPressed: _verifying ? null : _cancel,
                  )
                : null,
          ),
          Expanded(
            child: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 420),
                child: Padding(
                  padding: const EdgeInsets.all(24),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: <Widget>[
                      Text(tr('连接远程服务器'), style: Theme.of(context).textTheme.titleLarge),
                      const SizedBox(height: 4),
                      Text(tr('默认连接云端。高级自托管可填写自己的服务器地址与访问密钥。')),
                      const SizedBox(height: 16),
                      TextField(
                        controller: _hubUrlController,
                        decoration: InputDecoration(labelText: tr('服务器地址')),
                      ),
                      if (_isPlainHttpNonLoopback) ...[
                        const SizedBox(height: 8),
                        Text(
                          tr('注意: 该地址为明文 http 且非本机, 访问密钥将明文传输, ') +
                          tr('建议使用 https 或本机地址。'),
                          style: TextStyle(
                            color: Theme.of(context).colorScheme.error,
                          ),
                        ),
                      ],
                      const SizedBox(height: 12),
                      PasswordTextField(
                        controller: _tenantKeyController,
                        labelText: tr('访问密钥'),
                      ),
                      const SizedBox(height: 12),
                      TextField(
                        controller: _tenantIdController,
                        decoration: InputDecoration(
                          labelText: tr('团队编号 (可空)'),
                        ),
                      ),
                      const SizedBox(height: 20),
                      ElevatedButton(
                        onPressed: _verifying ? null : _save,
                        child: _verifying
                            ? const SizedBox(
                                width: 16,
                                height: 16,
                                child: CircularProgressIndicator(strokeWidth: 2),
                              )
                            : Text(tr('保存并验证')),
                      ),
                      if (_hasExistingCreds) ...<Widget>[
                        const SizedBox(height: 8),
                        OutlinedButton(
                          onPressed: _verifying ? null : _rotateKey,
                          child: Text(tr('一键轮换访问密钥')),
                        ),
                      ],
                      if (canPop) ...<Widget>[
                        const SizedBox(height: 8),
                        TextButton(
                          onPressed: _verifying ? null : _cancel,
                          child: Text(tr('取消')),
                        ),
                      ],
                      const SizedBox(height: 8),
                      TextButton(
                        onPressed: _verifying ? null : _clear,
                        child: Text(tr('清除凭据')),
                      ),
                      if (!kEmbeddedHubDisabled &&
                          widget.onUseEmbedded != null)
                        TextButton(
                          onPressed: _verifying ? null : widget.onUseEmbedded,
                          child: Text(tr('高级: 改用本机服务')),
                        ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
        ),
      ),
    );
  }
}
