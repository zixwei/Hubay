part of 'agents_page.dart';

/// 连接弹窗里的复制按钮: 复制后统一给 SnackBar 反馈, 让用户确认复制成功。
/// label/copyText/feedback 由调用方先 tr() 好再传进来。
class ConnectCopyButton extends StatelessWidget {
  const ConnectCopyButton({
    super.key,
    required this.label,
    required this.copyText,
    required this.feedback,
    this.filled = false,
  });

  final String label;
  final String copyText;
  final String feedback;
  final bool filled;

  Future<void> _copy(BuildContext context) async {
    await Clipboard.setData(ClipboardData(text: copyText));
    if (context.mounted) {
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(feedback)));
    }
  }

  @override
  Widget build(BuildContext context) {
    if (filled) {
      return FilledButton(
        onPressed: () => _copy(context),
        child: Text(label),
      );
    }
    return OutlinedButton(
      onPressed: () => _copy(context),
      child: Text(label),
    );
  }
}

class _EditMemberDialog extends ConsumerStatefulWidget {
  const _EditMemberDialog({required this.agent, required this.initialRole});

  final Agent agent;
  final String initialRole;

  @override
  ConsumerState<_EditMemberDialog> createState() => _EditMemberDialogState();
}

class _EditMemberDialogState extends ConsumerState<_EditMemberDialog> {
  late final TextEditingController _name =
      TextEditingController(text: widget.agent.displayName);
  late final TextEditingController _role =
      TextEditingController(text: widget.initialRole);
  late final TextEditingController _capabilities =
      TextEditingController(text: widget.agent.capabilities.join(', '));
  bool get _isNative =>
      widget.agent.nativeHandshakeState.isNotEmpty &&
          widget.agent.nativeHandshakeState != 'not_native' ||
      const <String>{'chatgpt', 'codex', 'grok', 'grok bot', 'cursor'}
          .contains(widget.agent.product.trim().toLowerCase());
  // 本体成员档位锁实时: 旧的准实时/日询行保存时一并改回, 不再冒充。
  late String _responseTier =
      _isNative ? 'realtime' : widget.agent.responseTier;
  late bool _canDispatch = widget.agent.canDispatch;
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _name.dispose();
    _role.dispose();
    _capabilities.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    final String name = _name.text.trim();
    if (name.isEmpty) {
      setState(() => _error = tr('名字不能为空'));
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final String role = _role.text.trim();
      await ref.read(apiClientProvider).updateAgentProfile(
            widget.agent.agentId,
            name: name,
            role: role,
            capabilities: _capabilities.text
                .split(RegExp(r'[,，/]'))
                .map((String t) => t.trim())
                .where((String t) => t.isNotEmpty)
                .toList(),
            responseTier: _responseTier,
            canDispatch: _canDispatch,
          );
      // 本地旧映射同步一份, 兜底显示与 Hub 一致。
      await ref.read(vendorStoreProvider).setRole(widget.agent.agentId, role);
      if (mounted) Navigator.of(context).pop(true);
    } on ApiException catch (e) {
      if (mounted) {
        setState(() => _error = e.message.contains('invalid_name')
            ? tr('名字不能用, 换个名字')
            : e.message.contains('invalid_role')
                ? tr('职责不能用, 改一下')
                : e.message);
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    return AlertDialog(
      title: Text(tr('编辑成员')),
      content: SizedBox(
        width: 420,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            TextField(
              controller: _name,
              enabled: !_busy,
              decoration: InputDecoration(labelText: tr('姓名')),
            ),
            const SizedBox(height: AppSpacing.md),
            TextField(
              controller: _role,
              enabled: !_busy,
              decoration: InputDecoration(
                labelText: tr('职责'),
                hintText: tr('如 总协调 · 主脑'),
              ),
            ),
            const SizedBox(height: AppSpacing.md),
            DropdownButtonFormField<String>(
              initialValue: _responseTier,
              decoration: InputDecoration(
                labelText: tr('响应等级'),
                helperText: _isNative
                    ? tr('本体产品成员只走官方通道, 不能改成 API 模型') +
                        tr('(准实时)或网页攒批(日询)冒充; API 模型请另建成员')
                    : tr('实时=自己进程推送唤醒; 准实时=Hub 直调 API; ') + tr('日询=网页类攒批'),
              ),
              items: <DropdownMenuItem<String>>[
                DropdownMenuItem<String>(
                    value: 'realtime', child: Text(tr('实时'))),
                if (!_isNative) ...<DropdownMenuItem<String>>[
                  DropdownMenuItem<String>(
                      value: 'near_realtime', child: Text(tr('准实时'))),
                  DropdownMenuItem<String>(
                      value: 'daily', child: Text(tr('日询'))),
                ],
              ],
              onChanged: _busy
                  ? null
                  : (String? v) {
                      if (v != null) setState(() => _responseTier = v);
                    },
            ),
            const SizedBox(height: AppSpacing.md),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: Text(tr('允许派活给其他成员')),
              subtitle: Text(tr('关掉后该成员派活会被拒绝, 并收到明确提示')),
              value: _canDispatch,
              onChanged:
                  _busy ? null : (bool v) => setState(() => _canDispatch = v),
            ),
            const SizedBox(height: AppSpacing.md),
            Text(
              trf('agent_id: {0} (不变, 连接不断)', <Object?>[widget.agent.agentId]) +
                  (widget.agent.productLabel.isEmpty
                      ? ''
                      : trf('\n产品: {0} (agent 自报, 不在这里改)',
                          <Object?>[widget.agent.productLabel])),
              style: theme.textTheme.labelMedium,
            ),
            if (_error != null) ...<Widget>[
              const SizedBox(height: AppSpacing.sm),
              Text(_error!, style: TextStyle(color: theme.colorScheme.error)),
            ],
          ],
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: _busy ? null : () => Navigator.of(context).pop(false),
          child: Text(tr('取消')),
        ),
        FilledButton(
          onPressed: _busy ? null : _save,
          child: Text(_busy ? tr('保存中…') : tr('保存')),
        ),
      ],
    );
  }
}

class _RegisterAgentDialog extends ConsumerStatefulWidget {
  const _RegisterAgentDialog(
      {this.initialName = '',
      this.vendor,
      this.nativeProduct,
      this.productPrefill,
      this.existingAgentId,
      this.allowGenericConnectCode = false});

  /// 已有成员重连: 档案已建, 直接生成连接码, 不重建档案。
  final String? existingAgentId;

  /// 本体未支持/已有成员以普通成员身份发连接码: 不预填产品、
  /// 不冒充本体, 绕过本体未支持硬拦 (仅此显式入口)。
  final bool allowGenericConnectCode;

  /// 从「可连接的 agent」入口进来时预填成员名 (可改) 与厂商 logo。
  final String initialName;
  final String? vendor;

  /// 目录入口的产品名预填 (entry.name): 生成连接码时传 vendor,
  /// redeem 落库 product 以此为准。通用添加成员为 null, 靠自报。
  final String? productPrefill;

  /// 本体产品名 (ChatGPT/Codex/Grok/Grok Bot/Cursor): 连接码由
  /// 主人本人激活并预填产品, 不发给产品; 激活后还要 OAuth/runner
  /// 握手, 未握手显示待握手, 不算已连接。
  final String? nativeProduct;

  @override
  ConsumerState<_RegisterAgentDialog> createState() =>
      _RegisterAgentDialogState();
}

class _RegisterAgentDialogState extends ConsumerState<_RegisterAgentDialog> {
  late final TextEditingController _name =
      TextEditingController(text: widget.initialName);
  bool _busy = false;
  String? _error;
  String? _registeredId;

  @override
  void initState() {
    super.initState();
    _registeredId = widget.existingAgentId;
  }

  String? _connectString;
  String? _nativeCode;
  bool _nativeActivated = false;
  String? _codeError;

  /// 等候态自动确认: 生成码时刻 + 轮询定时器 + 确认/过期结果。
  DateTime? _codeGeneratedAt;
  DateTime? _codeExpiresAt;
  Timer? _waitTimer;
  bool _waitPollInFlight = false;
  bool _waitConfirmed = false;
  bool _waitExpired = false;

  // 连接表单不选角色 (主人 2026-12-12 定): 连好后用户自行取名定职责,
  // 这里内部默认执行能力与角色标签, 不让用户在连接时选。
  static const String _defaultRole = '执行'; // 存储的角色原值, 显示时再译

  /// agent_id 预览: 英文名按原规则取全小写字母数字; 纯中文等取不到
  /// 字母数字时自动生成 agent-<短码> (名称的 FNV-1a 哈希, 同名同码,
  /// 预览稳定), 显示名照填中文不受影响。
  String get _slug {
    final String name = _name.text.trim();
    if (name.isEmpty) return '';
    final String slug = name.toLowerCase().replaceAll(RegExp(r'[^a-z0-9]'), '');
    if (slug.isNotEmpty) return slug;
    int hash = 0x811c9dc5;
    for (final int unit in name.codeUnits) {
      hash ^= unit;
      hash = (hash * 0x01000193) & 0xffffffff;
    }
    return 'agent-${hash.toRadixString(36).padLeft(6, '0')}';
  }

  @override
  void dispose() {
    _waitTimer?.cancel();
    _name.dispose();
    super.dispose();
  }

  bool get _canMakeCode =>
      tunnel.isConnected || ref.read(authStoreProvider).isRemote;

  /// 本体未支持硬守卫: 按最终 slug/agent_id/名字/预填产品判定,
  /// 不只看入口 vendor。通用注册输入 Gemini/Perplexity (含折叠
  /// 变体) 即拦; 已注册分支同样拦, 不直达一键生成码。显式
  /// vendor 不在目录 (未知) fail-closed 一并拦。
  bool get _bodyUnsupported =>
      !widget.allowGenericConnectCode &&
      (isBodyUnsupportedSlug(widget.vendor) ||
      isBodyUnsupportedSlug(_slug) ||
      isBodyUnsupportedSlug(_registeredId) ||
      isBodyUnsupportedSlug(_name.text) ||
      isBodyUnsupportedSlug(widget.nativeProduct) ||
      isBodyUnsupportedSlug(widget.productPrefill) ||
      ((widget.vendor ?? '').trim().isNotEmpty &&
              !canGenerateConnectCodeFor(vendor: widget.vendor)));

  bool get _codeGuardOk =>
      widget.allowGenericConnectCode ||
      (!_bodyUnsupported &&
      canGenerateConnectCodeFor(
        vendor: widget.vendor,
        agentId: _registeredId ?? _slug,
        name: _name.text,
        product: widget.nativeProduct ?? widget.productPrefill,
          ));

  /// 一键串联: 创建成员成功后直接生成连接码, 不让主人再点第二下。
  /// 创建失败停在原地报错; 生成码失败保留已建档案, 下方按钮可重试
  /// 生成 (不回滚创建)。远程连接没开时只建档案, 界面已有开远程
  /// 连接的提示, 开好后回来点生成连接码。
  Future<void> _registerAndMakeCode() async {
    final bool registered = await _register();
    if (!registered || !mounted) return;
    if (_canMakeCode) await _makeCode();
  }

  Future<bool> _register() async {
    final String id = _slug;
    if (id.isEmpty) {
      setState(() => _error = tr('请填写成员名称'));
      return false;
    }
    // 建档案前按最终身份复核 (一键路径第一道): 本体未支持
    // 不建档案、不生成连接码。
    if (!_codeGuardOk) {
      setState(() => _error = tr('本体未支持: 这里不建成员档案、不生成连接码'));
      return false;
    }
    if (kSeedAgentIds.contains(id)) {
      // 种子 id 是系统预留行, 撞名会拿到 Hub 英文 already registered;
      // 本地先拦下, 给中文改名提示。
      setState(() => _error = tr('这个名字是系统预留的, 换个名字再连接'));
      return false;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await () async {
        await ref
            .read(apiClientProvider)
            .post('/agents', data: <String, dynamic>{
              'agent_id': id,
              'name': _name.text.trim(),
              // endpoint 连接时才有, 不传 (Hub 侧可选); 此前传空串被
              // Hub 的 min_length=1 拦下, 每次连接都报英文 422。
              'capabilities': <String>['execute'],
            });
        final VendorStore store = ref.read(vendorStoreProvider);
        await store.setRole(id, _defaultRole);
        if (widget.vendor != null) await store.setVendor(id, widget.vendor!);
      }()
          .timeout(kConnectDialogTimeout);
      if (!mounted) return false;
      // 只给人话状态, 不展示 Hub 原始 JSON (真机反馈看不懂)。
      setState(() => _registeredId = id);
      return true;
    } on TimeoutException {
      // 整条链超时: 可能其实已建好, 按幂等进下一步, 不卡死。
      if (mounted) setState(() => _registeredId = id);
      return mounted;
    } on ApiException catch (e) {
      // 幂等重试: 超时可能其实已建好 (远程慢), 或成员本就存在
      // (guse/gemini 等批准行)。两种都直接进入生成连接码一步,
      // 不卡死在「名字已被占用」。真撞别人名字由兑换时再拦。
      if (connectRegisterCountsAsDone(e)) {
        if (mounted) setState(() => _registeredId = id);
        return mounted;
      }
      if (mounted) setState(() => _error = e.message);
      return false;
    } catch (_) {
      // 非 ApiException (安全存储异常等) 以前直接抛掉, 界面毫无
      // 反应像卡死; 现在给人话错误, 按钮复位可重试。
      if (mounted) setState(() => _error = tr('创建失败, 请再点一次; 还不行就重启 Hubay 再试'));
      return false;
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// 批准接入是死路: Hub 准入要订阅+确认, 无订阅必被拦 (真机
  /// subscription_missing 点了像没反应)。云 agent 的正路是连接码:
  /// 兑换即 Active, 不用批准。隧道已连就在弹窗里直接生成。
  Future<void> _makeCode() async {
    // 已注册/一键分支生成码前再复核一道, 不直达发码。
    if (!_codeGuardOk) {
      setState(() => _codeError = tr('本体未支持: 这里不建成员档案、不生成连接码'));
      return;
    }
    setState(() {
      _busy = true;
      _codeError = null;
    });
    try {
      final String connectString = await () async {
        final Map<String, dynamic> res =
            await ref.read(apiClientProvider).createConnectCode(
                  agentId: _registeredId!,
                  name: _name.text.trim(),
                  // 本体产品与目录入口都预填 vendor=产品名 (entry.name),
                  // redeem 落库 product 以主人预填为准。
                  vendor: widget.nativeProduct ?? widget.productPrefill ?? '',
                );
        _nativeCode = res['code'] as String;
        _codeExpiresAt =
            DateTime.tryParse((res['expires_at'] ?? '').toString());
        final String? hubUrl =
            await ref.read(authStoreProvider).connectHubUrl(tunnel.url);
        return buildConnectString(hubUrl!, res['code'] as String);
      }()
          .timeout(kConnectDialogTimeout);
      if (!mounted) return;
      setState(() {
        _connectString = connectString;
        _codeGeneratedAt = DateTime.now().toUtc();
        _waitConfirmed = false;
        _waitExpired = false;
      });
      _startWaitPoll();
    } on TimeoutException {
      if (mounted) {
        setState(() => _codeError = tr('生成连接码超时, 请再点一次'));
      }
    } on ApiException catch (e) {
      if (mounted) setState(() => _codeError = e.message);
    } catch (_) {
      if (mounted) setState(() => _codeError = tr('生成连接码失败, 请再点一次'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// 等候态自动确认: 连接码发出去后每 3 秒看一次成员列表, 它
  /// redeem 并 heartbeat 后 last_seen 刷新, 这里自动变已确认,
  /// 主人不用关弹窗再去列表里找。连接码过期 (60 分钟,
  /// 按 Hub expires_at) 就停并提示
  /// 重新生成。本体产品由主人本人激活, 不轮询。轮询失败静默
  /// 等下一轮, 不拿一次失败当没连上。
  void _startWaitPoll() {
    _waitTimer?.cancel();
    if (widget.nativeProduct != null) return;
    _waitTimer = Timer.periodic(const Duration(seconds: 3), (_) async {
      if (!mounted || _waitPollInFlight || _codeGeneratedAt == null) return;
      final DateTime deadline = _codeExpiresAt ??
          _codeGeneratedAt!.add(const Duration(minutes: 60));
      if (DateTime.now().toUtc().isAfter(deadline)) {
        _waitTimer?.cancel();
        if (mounted) setState(() => _waitExpired = true);
        return;
      }
      _waitPollInFlight = true;
      try {
        final List<Agent> agents =
            await ref.read(apiClientProvider).listAgents();
        if (!mounted) return;
        Agent? mine;
        for (final Agent a in agents) {
          if (a.agentId == _registeredId) mine = a;
        }
        if (connectWaitConfirmed(mine, _codeGeneratedAt!)) {
          _waitTimer?.cancel();
          setState(() => _waitConfirmed = true);
        }
      } catch (_) {
        // 下一轮再看。
      } finally {
        _waitPollInFlight = false;
      }
    });
  }

  /// 本体成员本人激活: 主人在本机 redeem 预填产品的连接码, 成员
  /// Active 且 product 落库; 发的 agent key 只由主人保管 (授权页
  /// 绑定用), 不展示不外发。激活不等于握手: 之后仍待 OAuth/runner。
  Future<void> _activateNative() async {
    if (_nativeCode == null || widget.nativeProduct == null) return;
    setState(() {
      _busy = true;
      _codeError = null;
    });
    try {
      await ref
          .read(apiClientProvider)
          .post('/connect/redeem', data: <String, dynamic>{
        'code': _nativeCode,
        'display_name': _name.text.trim(),
        'product': widget.nativeProduct,
      }).timeout(kConnectDialogTimeout);
      if (!mounted) return;
      setState(() => _nativeActivated = true);
    } on ApiException catch (e) {
      if (mounted) setState(() => _codeError = e.message);
    } catch (_) {
      if (mounted) {
        setState(() => _codeError = tr('激活失败, 连接码可能已过期, 重新生成再试'));
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final String previewName =
        _name.text.trim().isEmpty ? '?' : _name.text.trim();
    return AlertDialog(
      title: Text(tr('连接 agent')),
      content: SizedBox(
        width: 420,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Row(
                children: <Widget>[
                  VendorAvatar(
                    vendor: widget.vendor,
                    name: previewName,
                    size: 48,
                  ),
                  const SizedBox(width: AppSpacing.md),
                  Expanded(
                    child: Text(
                      _slug.isEmpty ? 'agent_id: -' : 'agent_id: $_slug',
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.labelMedium,
                    ),
                  ),
                ],
              ),
              const SizedBox(height: AppSpacing.md),
              TextField(
                controller: _name,
                enabled: _registeredId == null,
                decoration: InputDecoration(labelText: tr('成员名称')),
                onChanged: (_) => setState(() {}),
              ),
              const SizedBox(height: AppSpacing.sm),
              Text(widget.nativeProduct != null
                  ? trf(
                      '原理: {0} 是本体产品, 不是普通轮询成员。先在这里建档案, 连接码由你本人激活 (不要发给 {0}), 再按指引在产品会话里完成 OAuth 绑定或配置官方 runner。未握手前显示待本体握手, 不算已连接, Hub 也不会用 API 模型冒充它回复。',
                      <Object?>[
                          widget.nativeProduct
                        ])
                  : tr(
                      '原理: 先在这里给成员起个名字建档案 (如 xuse)。云上的 agent 还要在设置里开远程连接、生成连接码发给它, 它凭连接码连进来, 自报产品, 界面自动显示。')),
              if (_bodyUnsupported) ...<Widget>[
                const SizedBox(height: AppSpacing.sm),
                Text(tr('本体未支持: 这里不建成员档案、不生成连接码。') +
                    tr('API 模型成员只是模型自动应答, 不是本体, ') +
                    tr('不带你的历史会话/任务。')),
              ],
              if (widget.allowGenericConnectCode &&
                  widget.nativeProduct == null) ...<Widget>[
                const SizedBox(height: AppSpacing.sm),
                Text(tr('以普通成员添加: 连接码只建普通成员身份, '
                    '不是该产品本体, 不带它的历史会话/任务。')),
              ],
              if (_error != null) ...<Widget>[
                const SizedBox(height: AppSpacing.sm),
                Text(_error!, style: TextStyle(color: theme.colorScheme.error)),
              ],
              if (_registeredId != null) ...<Widget>[
                const SizedBox(height: AppSpacing.md),
                Text(trf('档案已建好: {0}', <Object?>[_name.text.trim()]),
                    style: theme.textTheme.titleSmall),
                const SizedBox(height: AppSpacing.xs),
                Text(widget.nativeProduct != null
                    ? trf(
                        '状态: 档案已建, 本体未握手。下一步生成连接码由你本人激活这个 {0} 成员, 再按指引完成 OAuth/runner 握手; 握手前它不能接活。',
                        <Object?>[
                            widget.nativeProduct
                          ])
                    : tr('状态: 还没连上。不用批准接入, 下一步把连接码发给它, ') +
                        tr('它凭连接码连进来就会自动出现在左侧列表里, 并自报产品。')),
                const SizedBox(height: AppSpacing.sm),
                ListenableBuilder(
                  listenable: tunnel,
                  builder: (BuildContext context, _) {
                    if (_connectString != null) {
                      final String instructionPack =
                          buildConnectInstructionPack(
                        connectString: _connectString!,
                        name: _name.text.trim(),
                        agentId: _registeredId!,
                        product: widget.productPrefill,
                      );
                      return Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: <Widget>[
                          Text(widget.nativeProduct != null
                              ? trf('这串由你本人激活, 不要发给 {0} (60 分钟内有效, 只能用一次):',
                                  <Object?>[widget.nativeProduct])
                              : tr(
                                  '把下面整段指令发给它, 它照着做就能连上 (连接码 60 分钟内有效, 只能用一次):')),
                          const SizedBox(height: AppSpacing.xs),
                          SelectableText(widget.nativeProduct != null
                              ? _connectString!
                              : instructionPack),
                          const SizedBox(height: AppSpacing.xs),
                          if (widget.nativeProduct == null) ...<Widget>[
                            Wrap(
                              spacing: AppSpacing.sm,
                              runSpacing: AppSpacing.xs,
                              children: <Widget>[
                                ConnectCopyButton(
                                  filled: true,
                                  label: tr('复制完整指令包'),
                                  copyText: instructionPack,
                                  feedback: tr('已复制完整指令包, 发给它就行'),
                                ),
                                ConnectCopyButton(
                                  label: tr('只复制连接码'),
                                  copyText: _connectString!,
                                  feedback: tr('已复制连接码'),
                                ),
                              ],
                            ),
                            const SizedBox(height: AppSpacing.xs),
                            Text(
                              _waitConfirmed
                                  ? trf('已确认连上: {0} 已在线, 可以关掉这个窗口了。',
                                      <Object?>[_name.text.trim()])
                                  : _waitExpired
                                      ? tr('等了 60 分钟还没连上, 连接码已过期。重新生成一个再发给它。')
                                      : tr('等它连上…它 redeem 后这里会自动确认, 不用你去列表里找。'),
                              style: theme.textTheme.bodySmall?.copyWith(
                                  color: _waitConfirmed
                                      ? AppColors.statusGreen
                                      : null),
                            ),
                          ] else
                            ConnectCopyButton(
                              label: tr('复制连接码'),
                              copyText: _connectString!,
                              feedback: tr('已复制连接码'),
                            ),
                          if (widget.nativeProduct != null) ...<Widget>[
                            const SizedBox(height: AppSpacing.xs),
                            if (_nativeActivated)
                              Text(tr('已激活: 本体未握手。按指引在产品') +
                                  tr('会话完成 OAuth 绑定或配置官方 runner, ') +
                                  tr('握手后状态才会变已握手。'))
                            else
                              FilledButton(
                                onPressed: _busy ? null : _activateNative,
                                child: Text(tr('本人激活这个本体成员')),
                              ),
                          ],
                        ],
                      );
                    }
                    if (!tunnel.isConnected &&
                        !ref.read(authStoreProvider).isRemote) {
                      return Text(
                          tr('远程连接还没打开: 先到设置里打开') + tr('「远程连接」, 连上后再回来生成连接码。'));
                    }
                    return const SizedBox.shrink();
                  },
                ),
                if (_codeError != null) ...<Widget>[
                  const SizedBox(height: AppSpacing.sm),
                  Text(_codeError!,
                      style: TextStyle(color: theme.colorScheme.error)),
                ],
              ],
            ],
          ),
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(_registeredId),
          child: Text(_registeredId == null ? tr('取消') : tr('完成')),
        ),
        if (_registeredId == null && !_bodyUnsupported)
          FilledButton(
            onPressed: _busy ? null : _registerAndMakeCode,
            child: Text(_busy ? tr('创建中…') : tr('创建成员并生成连接码')),
          )
        else if (_connectString == null && !_bodyUnsupported)
          ListenableBuilder(
            listenable: tunnel,
            builder: (BuildContext context, _) => FilledButton(
              onPressed: (_busy ||
                      (!tunnel.isConnected &&
                          !ref.read(authStoreProvider).isRemote))
                  ? null
                  : _makeCode,
              child: Text(_busy ? tr('生成中…') : tr('生成连接码')),
            ),
          ),
      ],
    );
  }
}

/// 「可连接的 agent」一行: 官方 logo + 产品名 + 形态说明, 点开指引。
/// 标题只显示产品名, 不带公司名 (主人 2026-12-13 定); 公司名只留
/// 搜索匹配与指引弹窗。
class _ConnectableAgentRow extends StatelessWidget {
  const _ConnectableAgentRow({
    required this.def,
    required this.compact,
    required this.onTap,
  });

  final ConnectableAgentDef def;
  final bool compact;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.xs),
      child: PressScale(
        onTap: onTap,
        child: Container(
          padding: EdgeInsets.symmetric(
              horizontal: AppSpacing.md,
              vertical: compact ? AppSpacing.xs : AppSpacing.sm),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(AppRadius.md),
          ),
          child: Row(
            children: <Widget>[
              VendorAvatar(
                  vendor: def.id, name: def.name, size: compact ? 30 : 36),
              const SizedBox(width: AppSpacing.md),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(def.name,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: theme.textTheme.bodyMedium
                            ?.copyWith(fontWeight: FontWeight.w600)),
                    Tooltip(
                      message: def.form,
                      child: Text(def.form,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: theme.textTheme.labelMedium),
                    ),
                  ],
                ),
              ),
              const Icon(Icons.chevron_right, size: 18),
            ],
          ),
        ),
      ),
    );
  }
}

/// 接入指引弹窗: 形态 + 指引全文 + 添加成员入口。
class _ConnectableAgentGuideDialog extends ConsumerStatefulWidget {
  const _ConnectableAgentGuideDialog({required this.def});

  final ConnectableAgentDef def;

  @override
  ConsumerState<_ConnectableAgentGuideDialog> createState() =>
      _ConnectableAgentGuideDialogState();
}

class _ConnectableAgentGuideDialogState
    extends ConsumerState<_ConnectableAgentGuideDialog> {
  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final ConnectableAgentDef def = widget.def;
    return AlertDialog(
      title: Row(
        children: <Widget>[
          VendorAvatar(vendor: def.id, name: def.name, size: 36),
          const SizedBox(width: AppSpacing.md),
          Expanded(child: Text(trf('连接 {0}', <Object?>[def.name]))),
        ],
      ),
      content: SizedBox(
        width: 460,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Text('${def.vendorLabel} · ${def.form}',
                  style: theme.textTheme.labelMedium),
              const SizedBox(height: AppSpacing.md),
              SelectableText(def.guide),
            ],
          ),
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: Text(tr('关闭')),
        ),
        // 本体未支持: 只说明, 不给添加成员/连接码入口。
        if (def.canGenerateConnectCode)
          FilledButton(
            onPressed: () => Navigator.of(context).pop('add'),
            child: Text(tr('添加成员')),
          ),
      ],
    );
  }
}

/// 唤醒方式对话框: 新任务/消息/群聊 @ 时 Hub 怎么叫醒这个成员。
/// webhook 立即生效 (带签名 POST, 不带消息内容); 邮箱是兜底唤醒,
/// Hub 配了 SMTP 就发带任务摘要的提醒邮件, 没配如实标注。密钥只写不读:
/// 留空表示不动现有密钥, 清空 webhook 会一并清掉密钥。
class WakeChannelDialog extends StatefulWidget {
  const WakeChannelDialog({
    super.key,
    required this.agentName,
    required this.load,
    required this.save,
  });

  final String agentName;
  final Future<AgentWakeChannel> Function() load;
  final Future<AgentWakeChannel> Function(
      String? email, String? webhookUrl, String? webhookSecret) save;

  @override
  State<WakeChannelDialog> createState() => _WakeChannelDialogState();
}

class _WakeChannelDialogState extends State<WakeChannelDialog> {
  final TextEditingController _email = TextEditingController();
  final TextEditingController _webhook = TextEditingController();
  final TextEditingController _secret = TextEditingController();
  AgentWakeChannel? _current;
  bool _loading = true;
  bool _busy = false;
  String? _error;
  String? _notice;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _email.dispose();
    _webhook.dispose();
    _secret.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final AgentWakeChannel channel = await widget.load();
      if (!mounted) return;
      setState(() {
        _current = channel;
        _email.text = channel.email ?? '';
        _webhook.text = channel.webhookUrl ?? '';
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _error = trf('读不到唤醒方式: {0}', <Object?>[e]);
      });
    }
  }

  Future<void> _save() async {
    setState(() {
      _busy = true;
      _error = null;
      _notice = null;
    });
    try {
      final String email = _email.text.trim();
      final String webhook = _webhook.text.trim();
      final String secret = _secret.text.trim();
      final AgentWakeChannel saved = await widget.save(
        email.isEmpty ? null : email,
        webhook.isEmpty ? null : webhook,
        secret.isEmpty ? null : secret,
      );
      if (!mounted) return;
      setState(() {
        _current = saved;
        _secret.clear();
        _busy = false;
        _notice = saved.hasAny ? tr('已保存') : tr('已清除, 不再唤醒');
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = trf('保存失败: {0}', <Object?>[e]);
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final AgentWakeChannel? current = _current;
    return AlertDialog(
      title: Text(trf('{0} 的唤醒方式', <Object?>[widget.agentName])),
      content: SizedBox(
        width: 440,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Text(tr('有新任务、新消息或群聊里 @ 它时, Hub 按这里登记的') +
                  tr('方式叫醒它。webhook 只发提醒本身; 邮箱发带任务摘要的') +
                  tr('提醒邮件, 它收到后回 Hub 处理。')),
              const SizedBox(height: AppSpacing.md),
              if (_loading)
                const Center(child: CircularProgressIndicator())
              else ...<Widget>[
                TextField(
                  controller: _webhook,
                  decoration: InputDecoration(
                    labelText: tr('Webhook 地址'),
                    hintText: tr('https://... (留空清除)'),
                  ),
                ),
                const SizedBox(height: AppSpacing.sm),
                PasswordTextField(
                  controller: _secret,
                  labelText: tr('Webhook 签名密钥'),
                  hintText: (current?.hasWebhookSecret ?? false)
                      ? tr('已设置, 留空不改')
                      : tr('可选, 设置后请求带签名'),
                ),
                const SizedBox(height: AppSpacing.sm),
                TextField(
                  controller: _email,
                  decoration: InputDecoration(
                    labelText: tr('唤醒邮箱'),
                    hintText: tr('name@example.com (留空清除)'),
                  ),
                ),
                const SizedBox(height: AppSpacing.sm),
                Text(
                  current != null && current.emailDelivery == 'not_configured'
                      ? tr('Hub 还没配发信账号, 邮箱暂时只是登记; ') +
                          tr('去密钥库页「唤醒发信 (SMTP)」填好就能发。') +
                          tr('webhook 立即生效。')
                      : tr('邮箱会收到带任务摘要的提醒邮件, 与 webhook 双通道兜底。'),
                  style: theme.textTheme.labelMedium,
                ),
                if (current?.lastStatus != null) ...<Widget>[
                  const SizedBox(height: AppSpacing.sm),
                  Text(
                      trf('上次唤醒: {0}', <Object?>[current!.lastStatus]) +
                      '${current.lastError == null ? '' : ' (${current.lastError})'}',
                      style: theme.textTheme.labelMedium),
                ],
              ],
              if (_notice != null) ...<Widget>[
                const SizedBox(height: AppSpacing.sm),
                Text(_notice!, style: theme.textTheme.labelMedium),
              ],
              if (_error != null) ...<Widget>[
                const SizedBox(height: AppSpacing.sm),
                Text(_error!, style: TextStyle(color: theme.colorScheme.error)),
              ],
            ],
          ),
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: Text(tr('关闭')),
        ),
        FilledButton(
          onPressed: (_loading || _busy) ? null : _save,
          child: Text(tr('保存')),
        ),
      ],
    );
  }
}

class _ProjectPill extends StatelessWidget {
  const _ProjectPill({
    super.key,
    required this.index,
    required this.label,
    required this.selected,
    required this.onTap,
    this.onSecondaryTapDown,
    this.onLongPress,
  });

  final int index;
  final String label;
  final bool selected;
  final VoidCallback onTap;
  final GestureTapDownCallback? onSecondaryTapDown;
  final VoidCallback? onLongPress;

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final TextStyle? style = theme.textTheme.labelSmall?.copyWith(
      color: selected
          ? AppColors.accentTextDark
          : theme.textTheme.bodyMedium?.color,
      fontWeight: FontWeight.w600,
    );
    // 标签尾数走 Animate UI SlidingNumber 逐位滚动。
    final RegExpMatch? m = RegExp(r'^(.* · )(\d+)$').firstMatch(label);
    final Widget labelWidget = m == null
        ? Text(label,
            maxLines: 1, overflow: TextOverflow.ellipsis, style: style)
        : Row(
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              Flexible(
                child: Text(m.group(1)!,
                    maxLines: 1, overflow: TextOverflow.ellipsis, style: style),
              ),
              SlidingNumber(int.parse(m.group(2)!), style: style),
            ],
          );
    // 主人定: pill 不放液金, 克制玻璃; 动效靠 Cult Dock 放大。
    return DockItem(
      index: index,
      child: InkWell(
        borderRadius: BorderRadius.circular(AppRadius.small),
        onTap: onTap,
        onSecondaryTapDown: onSecondaryTapDown,
        onLongPress: onLongPress,
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(AppRadius.small),
            color: selected
                ? AppColors.accentMuted
                : theme.colorScheme.surface.withValues(alpha: 0.45),
            border: Border.all(
              color: selected ? AppColors.accent : theme.dividerColor,
              width: selected ? 1.5 : 1,
            ),
          ),
          alignment: Alignment.center,
          child: labelWidget,
        ),
      ),
    );
  }
}

/// 三栏间隙里的拖动分隔线: 间隙宽度不变, 在间隙处左右拖调相邻栏宽,
/// 双击复位默认。悬停/拖动时中间亮一条细线, 平时透明, 毛玻璃背景不动。
class _PaneDivider extends StatefulWidget {
  const _PaneDivider({
    required this.width,
    required this.onDrag,
    required this.onDragEnd,
    required this.onReset,
  });

  final double width;
  final ValueChanged<double> onDrag;
  final VoidCallback onDragEnd;
  final VoidCallback onReset;

  @override
  State<_PaneDivider> createState() => _PaneDividerState();
}

class _PaneDividerState extends State<_PaneDivider> {
  bool _hover = false;
  bool _dragging = false;

  @override
  Widget build(BuildContext context) {
    final bool active = _hover || _dragging;
    return MouseRegion(
      cursor: SystemMouseCursors.resizeColumn,
      onEnter: (_) => setState(() => _hover = true),
      onExit: (_) => setState(() => _hover = false),
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onHorizontalDragStart: (_) => setState(() => _dragging = true),
        onHorizontalDragUpdate: (DragUpdateDetails d) =>
            widget.onDrag(d.delta.dx),
        onHorizontalDragEnd: (_) {
          setState(() => _dragging = false);
          widget.onDragEnd();
        },
        onHorizontalDragCancel: () {
          setState(() => _dragging = false);
          widget.onDragEnd();
        },
        onDoubleTap: widget.onReset,
        child: SizedBox(
          width: widget.width,
          child: Center(
            child: AnimatedContainer(
              duration: const Duration(milliseconds: 120),
              width: _dragging ? 3 : 2,
              decoration: BoxDecoration(
                color: active
                    ? AppColors.accent.withValues(alpha: _dragging ? 0.9 : 0.55)
                    : Colors.transparent,
                borderRadius: BorderRadius.circular(2),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
