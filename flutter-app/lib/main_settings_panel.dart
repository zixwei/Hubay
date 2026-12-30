part of 'main.dart';

/// 设置面板 (§4.6): 语言 / 外观 / 权限 / 通知 / 个性化 / 订阅 / 软件更新 / 高级设置。
/// "连接 Hub" 移进高级设置: 默认内置 Hub 不显示地址 / 密钥 / 租户 ID。
class SettingsPanel extends ConsumerStatefulWidget {
  const SettingsPanel({
    super.key,
    required this.streamStatus,
    required this.streamError,
    required this.updates,
    required this.onRepair,
    this.hubMode = HubMode.remote,
    this.onUseEmbedded,
    this.onRestartEmbedded,
  });

  final EventStreamStatus streamStatus;
  final String? streamError;
  final UpdateService updates;

  /// 远程: 重新配对; 内嵌: 打开"连接远程服务器"表单。
  final VoidCallback onRepair;
  final HubMode hubMode;
  final VoidCallback? onUseEmbedded;
  final VoidCallback? onRestartEmbedded;

  @override
  ConsumerState<SettingsPanel> createState() => _SettingsPanelState();
}

class _SettingsPanelState extends ConsumerState<SettingsPanel> {
  String _hubUrl = '';
  String _tenantId = '';
  List<Agent>? _agents;
  String? _agentsError;
  BillingPurchaseState _billing = const BillingPurchaseState();
  // 购买时 fresh 拉成员表建快照期间的双击守卫: 拉取未完成前
  // phase 仍是 idle, 不守卫会重复建会话。
  bool _billingSnapshotLoading = false;
  late final TextEditingController _displayName = TextEditingController(
      text: prefString(appPrefs.value, 'displayName'));

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _displayName.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    // 内置 Hub 的地址 / 租户 ID 不展示, 只有远程模式才读。
    if (widget.hubMode == HubMode.remote) {
      final AuthStore auth = ref.read(authStoreProvider);
      final String hub = await auth.readHubUrl();
      final String? tenant = await auth.readTenantId();
      if (mounted) setState(() {
        _hubUrl = hub;
        _tenantId = tenant ?? '';
      });
    }
    try {
      final List<Agent> agents = await ref.read(apiClientProvider).listAgents();
      // Hub 预置种子不是成员, 订阅区不列 (同 Agents 页)。
      if (mounted) {
        setState(() => _agents = agents.where(isDisplayMember).toList());
      }
    } catch (e) {
      if (mounted) {
        setState(() => _agentsError = e is ApiException ? e.message : tr('加载订阅失败'));
      }
    }
    await _loadBillingPlans();
  }

  Future<void> _loadBillingPlans() async {
    if (mounted) {
      setState(() => _billing = BillingPurchaseMachine.startLoading(_billing));
    }
    try {
      final Map<String, dynamic> data =
          await ref.read(apiClientProvider).getBillingPlans();
      if (mounted) {
        setState(() => _billing =
            BillingPurchaseMachine.plansLoaded(_billing, parseBillingPlans(data)));
      }
    } catch (e) {
      if (mounted) {
        setState(() => _billing = BillingPurchaseMachine.failed(
            _billing, e is ApiException ? e.message : tr('加载套餐失败, 重试')));
      }
    }
  }

  Future<void> _startCheckout() async {
    if (_billingSnapshotLoading) return;
    setState(() => _billingSnapshotLoading = true);
    try {
      // 购买前快照必须取购买时 fresh 数据 (B3'): 面板 init 时的
      // _agents 可能已陈旧, 久开期间他处到账/续费不在旧表内,
      // 用旧表建快照会假报到账。现拉 listAgents (同
      // isDisplayMember 过滤) 建快照; 拉取失败 fail-closed
      // 转 failed, 不建会话、不报到账。
      final BillingPurchaseState next =
          await startCheckoutWithFreshSnapshot<Agent>(
        _billing,
        fetchAgents: () async {
          final List<Agent> agents =
              await ref.read(apiClientProvider).listAgents();
          if (mounted) {
            setState(() =>
                _agents = agents.where(isDisplayMember).toList());
          }
          return agents;
        },
        include: isDisplayMember,
        agentId: (Agent a) => a.agentId,
        subscriptionStatus: (Agent a) => a.subscriptionStatus,
        subscriptionExpiresAt: (Agent a) => a.subscriptionExpiresAt,
        newIdempotencyKey: () =>
            'checkout-${DateTime.now().microsecondsSinceEpoch}-'
            '${Random.secure().nextInt(1 << 31)}',
      );
      if (!mounted) return;
      if (next.phase != BillingPurchasePhase.creatingSession) return;
      setState(() => _billing = next);
      final String planId = _billing.selectedPlanId ?? '';
      final Map<String, dynamic> data = await ref
          .read(apiClientProvider)
          .createBillingCheckoutSession(
              planId, _billing.idempotencyKey ?? '');
      final CheckoutSession? session = parseCheckoutSession(data);
      if (!mounted) return;
      setState(() => _billing = session == null
          ? BillingPurchaseMachine.failed(_billing, tr('支付会话无效, 重试'))
          : BillingPurchaseMachine.sessionCreated(_billing, session));
    } catch (e) {
      // fresh 拉取失败与建会话失败同走这里: 转 failed, 不建会话。
      if (mounted) {
        setState(() => _billing = BillingPurchaseMachine.failed(
            _billing, e is ApiException ? e.message : tr('创建支付会话失败, 重试')));
      }
    } finally {
      if (mounted) setState(() => _billingSnapshotLoading = false);
    }
  }

  /// 待回跳 -> 待到账: 只刷新 Hub 订阅核验, 不本地授予权益。
  Future<void> _verifyCredit() async {
    if (_billing.phase == BillingPurchasePhase.awaitingRedirect) {
      setState(() => _billing = BillingPurchaseMachine.markPaid(_billing));
    }
    try {
      final List<Agent> agents = await ref.read(apiClientProvider).listAgents();
      if (!mounted) return;
      final List<Agent> shown = agents.where(isDisplayMember).toList();
      // 只认相对购买前快照的变化; 无快照不报到账 (fail-closed)。
      final bool credited = _billing.creditSnapshot?.isCredited(
              <String, DateTime?>{
                for (final Agent a in shown)
                  if (a.subscriptionStatus == 'valid')
                    a.agentId: a.subscriptionExpiresAt,
              }) ??
          false;
      setState(() {
        _agents = shown;
        _billing = credited
            ? BillingPurchaseMachine.creditConfirmed(_billing)
            : BillingPurchaseMachine.tick(_billing);
      });
      showGlobalError(credited ? tr('订阅已到账') : tr('尚未到账, 请稍后再核验'));
    } catch (e) {
      if (mounted) {
        setState(() => _billing = BillingPurchaseMachine.failed(
            _billing, e is ApiException ? e.message : tr('购买失败, 重试')));
      }
    }
  }

  Widget _billingPurchase() {
    final BillingPurchaseState b = _billing;
    final List<Widget> children = <Widget>[];
    // A6: 收款未开放时套餐下拉收起, 只留禁用按钮说明。
    if (b.gateOpen && b.plans != null && b.plans!.plans.isNotEmpty) {
      children.add(Row(
        children: <Widget>[
          Expanded(child: Text(tr('选择套餐'))),
          DropdownButton<String>(
            value: b.selectedPlanId,
            items: <DropdownMenuItem<String>>[
              for (final BillingPlan plan in b.plans!.plans)
                DropdownMenuItem<String>(
                    value: plan.id,
                    enabled: plan.purchasable,
                    child: Text(plan.display)),
            ],
            onChanged: b.gateOpen && !b.busy && !_billingSnapshotLoading
                ? (String? v) => setState(
                    () => _billing = b.copyWith(selectedPlanId: v))
                : null,
          ),
        ],
      ));
    }
    switch (b.phase) {
      case BillingPurchasePhase.loadingPlans:
        children.add(FilledButton(
            onPressed: null, child: Text(tr('加载套餐中'))));
      case BillingPurchasePhase.creatingSession:
        children.add(FilledButton(
            onPressed: null, child: Text(tr('创建支付会话中'))));
      case BillingPurchasePhase.awaitingRedirect:
        children.add(Text(tr('支付会话已创建, 完成支付后点下方核验')));
        children.add(FilledButton(
            onPressed: _verifyCredit, child: Text(tr('我已完成支付, 核验到账'))));
      case BillingPurchasePhase.awaitingCredit:
        children.add(Text(tr('待到账核验中')));
        children.add(FilledButton(
            onPressed: _verifyCredit, child: Text(tr('再次核验'))));
      case BillingPurchasePhase.failed:
        if (b.error != null) children.add(Text(b.error!));
        if (b.plans != null && !b.gateOpen) {
          // A6: 已知收款未开放, 不再显可点的购买重试。
          children.add(FilledButton(
              onPressed: null, child: Text(tr('收款未开放'))));
        } else {
          children.add(FilledButton(
              onPressed: () {
                setState(
                    () => _billing = BillingPurchaseMachine.retry(_billing));
                _loadBillingPlans();
              },
              child: Text(tr('重新加载套餐'))));
        }
      case BillingPurchasePhase.idle:
        children.add(FilledButton(
          onPressed:
              b.gateOpen && !_billingSnapshotLoading ? _startCheckout : null,
          child: Text(b.gateOpen ? tr('购买') : tr('收款未开放')),
        ));
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        for (final Widget c in children) ...<Widget>[
          c,
          const SizedBox(height: AppSpacing.sm),
        ],
      ],
    );
  }

  Widget _group(String title, List<Widget> children) {
    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.lg),
      child: GlassPanel(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: <Widget>[
            Text(title, style: Theme.of(context).textTheme.titleMedium),
            const SizedBox(height: AppSpacing.md),
            ...children,
          ],
        ),
      ),
    );
  }

  Widget _switch(String label, String key) {
    return SwitchListTile(
      contentPadding: EdgeInsets.zero,
      title: Text(label),
      value: appPrefs.value[key] == true,
      onChanged: (bool v) async {
        try {
          await updatePref(key, v);
        } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
          showGlobalError(tr('保存设置失败, 已恢复原值'));
        }
        // 刚打开自动更新就立刻查一次, 不等下个定时复查 (#jfkinx)。
        if (key == 'autoUpdate' && v) {
          unawaited(widget.updates.check(autoDownload: true));
        }
        if (mounted) setState(() {});
      },
    );
  }

  Widget _choice(String label, String key, List<MapEntry<String, String>> options) {
    return Row(
      children: <Widget>[
        Expanded(child: Text(label)),
        DropdownButton<String>(
          value: appPrefs.value[key] as String?,
          items: <DropdownMenuItem<String>>[
            for (final MapEntry<String, String> o in options)
              DropdownMenuItem<String>(value: o.key, child: Text(o.value)),
          ],
          onChanged: (String? v) async {
            if (v == null) return;
            try {
              await updatePref(key, v);
            } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
              showGlobalError(tr('保存设置失败, 已恢复原值'));
            }
            if (mounted) setState(() {});
          },
        ),
      ],
    );
  }

  Future<void> _showSubscription(Agent agent) async {
    await showDialog<void>(
      context: context,
      builder: (BuildContext ctx) => FutureBuilder<Map<String, dynamic>>(
        future: ref.read(apiClientProvider).getAgentSubscription(agent.agentId),
        builder: (BuildContext ctx, AsyncSnapshot<Map<String, dynamic>> snap) {
          Widget body;
          if (snap.connectionState != ConnectionState.done) {
            body = const Center(child: CircularProgressIndicator());
          } else if (snap.hasError) {
            final Object? e = snap.error;
            body = Text(e is ApiException ? e.message : tr('加载订阅详情失败'));
          } else {
            final Map<String, dynamic> data = snap.data!;
            final Map<String, dynamic> sub = asJsonMap(data['subscription']);
            final String status = readString(data, 'subscription_status') ?? '';
            body = Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(trf('当前套餐: {0}', <Object?>[readString(sub, 'plan_label') ?? tr('未知')])),
                Text(trf('有效期: {0}', <Object?>[formatEt(DateTime.tryParse(readString(sub, 'expires_at') ?? ''))])),
                Text(trf('订阅状态: {0}', <Object?>[subscriptionStatusLabel(status)])),
                if (data['subscription'] == null) Text(tr('该成员暂无订阅记录')),
              ],
            );
          }
          return AlertDialog(
            title: Text(trf('{0} 的订阅', <Object?>[agent.name.isEmpty ? agent.agentId : agent.name])),
            content: SizedBox(width: 360, child: body),
            actions: <Widget>[
              TextButton(onPressed: () => Navigator.of(ctx).pop(), child: Text(tr('关闭'))),
            ],
          );
        },
      ),
    );
  }

  String get _pairingText {
    switch (widget.streamStatus) {
      case EventStreamStatus.connected:
        return tr('已配对 · SSE 长连接正常');
      case EventStreamStatus.connecting:
        return tr('连接中');
      case EventStreamStatus.disconnected:
        final String? err = widget.streamError;
        return err == null || err.isEmpty ? tr('未配对') : trf('连接失败: {0}', <Object?>[err]);
    }
  }

  Future<void> _openHubLogs() async {
    final String? dir = embeddedHub.logDir;
    if (dir == null) return;
    try {
      await Process.start('explorer.exe', <String>[dir]);
    } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
      showGlobalError(trf('无法打开日志文件夹: {0}', <Object?>[dir]));
    }
  }

  /// 账号: 已登录显示 Google 头像 (失败回退首字母) + 打码邮箱 + 退出登录。
  Widget _accountGroup() {
    return ListenableBuilder(
      listenable: loginController,
      builder: (BuildContext context, Widget? child) {
        final LoginIdentity? identity = loginController.identity;
        if (loginController.isSignedIn && identity != null) {
          return _group(tr('账号'), <Widget>[
            ListTile(
              contentPadding: EdgeInsets.zero,
              leading: AccountAvatar(
                  initial: identity.avatarInitial,
                  imageUrl: identity.avatarUrl,
                  imageBytes: identity.avatarBytes),
              title: Text(identity.maskedEmail.isEmpty ? tr('Google 账号') : identity.maskedEmail,
                  overflow: TextOverflow.ellipsis),
              subtitle: Text(loginController.needsAvatarRefresh
                  ? tr('已用 Google 登录 · 头像还没同步, 重新登录一次即可显示')
                  : tr('已用 Google 登录 · 成员订阅与该账号绑定')),
            ),
            Align(
              alignment: Alignment.centerLeft,
              child: Wrap(
                spacing: AppSpacing.sm,
                children: <Widget>[
                  if (loginController.needsAvatarRefresh)
                    FilledButton(
                      // A6: Google 登录未配置时禁用, 不先关设置再扑空。
                      onPressed: loginController.configured
                          ? () {
                              Navigator.of(context).pop();
                              unawaited(loginController.signInWithGoogle());
                            }
                          : null,
                      child: Text(tr('重新登录刷新头像')),
                    ),
                  if (loginController.needsAvatarBackfill)
                    OutlinedButton(
                      onPressed: () =>
                          unawaited(loginController.retryAvatarBackfill()),
                      child: Text(tr('重试获取头像')),
                    ),
                  OutlinedButton(
                    onPressed: () {
                      Navigator.of(context).pop();
                      unawaited(loginController.signOut());
                    },
                    child: Text(tr('退出登录')),
                  ),
                ],
              ),
            ),
          ]);
        }
        return _group(tr('账号'), <Widget>[
          Text(tr('未登录 · 本地模式 (本机服务不需要登录)')),
          const SizedBox(height: AppSpacing.sm),
          Align(
            alignment: Alignment.centerLeft,
            child: FilledButton(
              key: const Key('settings-google-login'),
              // A6: Google 登录未配置时禁用收起, 下面给用户话说明。
              onPressed: loginController.configured
                  ? () {
                      Navigator.of(context).pop();
                      unawaited(loginController.openLoginPage());
                    }
                  : null,
              child: Text(tr('使用 Google 登录…')),
            ),
          ),
          if (!loginController.configured) ...<Widget>[
            const SizedBox(height: AppSpacing.sm),
            Text(tr('Google 登录尚未配置, 可先本地使用')),
          ],
        ]);
      },
    );
  }

  /// 外围插件 (卡 A): 推送/崩溃分项同意开关 + 三态明示。
  /// 默认全关零行为变化; Windows 无厂商实现显示不可用 (平台不支持),
  /// 同意开关仍可预先打开并持久化, 但门控不激活、不假装工作。
  Widget _peripheralPluginGroup() {
    return _group(tr('外围插件'), <Widget>[
      Text(tr('推送与崩溃统计是可选外围插件, 默认关闭。打开同意后, 还需主人开关开启且平台支持才会生效; 关闭即停发并注销本地。')),
      Text(kCrashPrivacyNote),
      _peripheralConsentSwitch(
        tr('推送通知 (外围插件)'),
        PeripheralKind.push,
        tr('Windows 不支持厂商推送, 现用实时连接 + 本地通知 + 邮件提醒。'),
      ),
      _peripheralConsentSwitch(
        tr('崩溃统计 (外围插件)'),
        PeripheralKind.crash,
        kCrashPrivacyNote,
      ),
    ]);
  }

  Widget _peripheralConsentSwitch(
      String label, PeripheralKind kind, String unavailableNote) {
    // 崩溃三态按 Sentry 口径 (Windows 支持, DSN 配置才算有实现);
    // 推送仍按厂商口径 (Windows 不可用明示).
    final PluginGate gate = kind == PeripheralKind.crash
        ? PluginGate.fromPrefs(
            kind,
            appPrefs.value,
            implementationPresent:
                SentryCrashPort.fromEnvironment().isConfigured,
            platformSupportedOverride:
                sentryPlatformSupported(currentPlatformName),
            // 主人门控以 Hub 下发值为准, 本地偏好不作数。
            ownerEnabledOverride: crashOwnerEnabledFromHub,
          )
        : PluginGate.fromPrefs(kind, appPrefs.value);
    final String stateText = pluginStateLabel(gate.state);
    return SwitchListTile(
      contentPadding: EdgeInsets.zero,
      title: Text(label),
      subtitle: Text(gate.state == PluginState.unavailable ||
              kind == PeripheralKind.crash
          ? '$stateText: $unavailableNote'
          : stateText),
      value: appPrefs.value[pluginConsentPrefKey(kind)] == true,
      onChanged: (bool v) async {
        try {
          await updatePref(pluginConsentPrefKey(kind), v);
          // 撤回/给予同意真接线: 关即 unregister/stop, 开按门控重判,
          // 不只写偏好 (wuse B-REVOKE-LIE).
          await applyPeripheralConsentChange(
            kind,
            prefs: appPrefs.value,
            ownerEnabledOverride: kind == PeripheralKind.crash
                ? crashOwnerEnabledFromHub
                : null,
          );
        } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
          showGlobalError(tr('保存设置失败, 已恢复原值'));
        }
        if (mounted) setState(() {});
      },
    );
  }

  /// 远程连接 (隧道): 打开后云上的 agent 凭一次性连接码连进来。
  /// 电脑关机/休眠即断; 隧道地址每次打开可能变化, 已连接的 agent
  /// 凭自己的钥匙 + 新地址重连 (重新生成连接码即可)。
  Widget _remoteGroup() {
    return ListenableBuilder(
      listenable: tunnel,
      builder: (BuildContext context, _) {
        final bool on = appPrefs.value['remoteTunnel'] == true;
        return _group(tr('远程连接'), <Widget>[
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: Text(tr('允许云上的 agent 连进来')),
            subtitle: Text(tr('打开后生成连接码发给 agent, 它就能连上这台电脑里的 Hubay。电脑关机或休眠就会断开。')),
            value: on,
            onChanged: (bool v) async {
              await updatePref('remoteTunnel', v);
              if (v) {
                await embeddedHub.start();
                await tunnel.start();
              } else {
                await tunnel.stop();
              }
              if (mounted) setState(() {});
            },
          ),
          Text(trf('隧道状态: {0}', <Object?>[tunnelStatusLabel(switchOn: on, phase: tunnel.phase)]) +
              '${tunnel.provider != null && tunnel.phase != TunnelPhase.off ? ' (${tunnelProviderLabel(tunnel.provider!)})' : ''}'),
          if (on && tunnel.phase == TunnelPhase.off)
            Text(tr('开关已开但隧道还没启动, 点重新连接即可。')),
          if (tunnel.url != null)
            SelectableText(trf('隧道地址: {0}', <Object?>[tunnel.url])),
          if (tunnel.notice != null) Text(tunnel.notice!),
          if (tunnel.error != null) Text(tunnel.error!),
          const SizedBox(height: AppSpacing.sm),
          Align(
            alignment: Alignment.centerLeft,
            child: Wrap(
              spacing: AppSpacing.sm,
              children: <Widget>[
                FilledButton(
                  onPressed: tunnel.isConnected ? _showConnectCodeDialog : null,
                  child: Text(tr('生成连接码')),
                ),
                if (on &&
                    (tunnel.phase == TunnelPhase.off ||
                        tunnel.phase == TunnelPhase.failed))
                  OutlinedButton(
                    onPressed: () async {
                      await embeddedHub.start();
                      await tunnel.ensureStarted();
                      if (mounted) setState(() {});
                    },
                    child: Text(tr('重新连接')),
                  ),
              ],
            ),
          ),
        ]);
      },
    );
  }

  Future<void> _showConnectCodeDialog() async {
    final String? entered = await showDialog<String>(
      context: context,
      builder: (BuildContext ctx) =>
          ConnectCodeNameDialog(hint: connectCodeHint(tunnel.provider)),
    );
    if (entered == null || !mounted) return;
    final String agentName = entered.trim();
    // 弹窗内已校验, 发请求前再按最终名字/agent_id 复核一道:
    // 空名不发 (防空名码自报本体), Gemini/Perplexity 不发。
    final String derivedId =
        RegExp(r'^[a-z0-9][a-z0-9._-]{0,63}$').hasMatch(agentName.toLowerCase())
            ? agentName.toLowerCase()
            : '';
    if (!canGenerateConnectCodeFor(agentId: derivedId, name: agentName)) {
      showGlobalError(agentName.isEmpty
          ? tr('请填写成员名称')
          : tr('本体未支持: 这里不建成员档案、不生成连接码'));
      return;
    }
    try {
      final Map<String, dynamic> res =
          await ref.read(apiClientProvider).createConnectCode(
                // 中文名等不能作 agent_id 时留空, Hub 兑换时再定 id,
                // 预填名字照样优先显示。名字必填且已过本体守卫。
                agentId: derivedId,
                name: agentName,
              );
      final String connectString =
          buildConnectString((await ref.read(authStoreProvider).connectHubUrl(tunnel.url))!, res['code'] as String);
      if (!mounted) return;
      // 本体产品 (nativeOnly) 连接码由主人本人激活, 不发指令包
      // 给产品; 其余给完整指令包替代只复制不透明串。
      final bool nativeOnly = isNativeOnlyProduct(agentName);
      final String instructionPack = nativeOnly
          ? connectString
          : buildConnectInstructionPack(
              connectString: connectString,
              agentId: derivedId.isEmpty ? 'agent' : derivedId,
              name: agentName,
            );
      await showDialog<void>(
        context: context,
        builder: (BuildContext ctx) => AlertDialog(
          title: Text(trf('把这段指令发给 {0}', <Object?>[agentName])),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(tr('60 分钟内有效, 只能用一次。它照指令领自己的钥匙连进来, 连上后自动显示它的名字。')),
                const SizedBox(height: AppSpacing.sm),
                SelectableText(instructionPack),
              ],
            ),
          ),
          actions: <Widget>[
            TextButton(
              onPressed: () async {
                await Clipboard.setData(ClipboardData(text: connectString));
                if (ctx.mounted) Navigator.of(ctx).pop();
              },
              child: Text(tr('只复制连接码')),
            ),
            if (!nativeOnly)
              FilledButton(
                onPressed: () async {
                  await Clipboard.setData(ClipboardData(text: instructionPack));
                  if (ctx.mounted) Navigator.of(ctx).pop();
                },
                child: Text(tr('复制完整指令包')),
              ),
          ],
        ),
      );
    } catch (e) {
      showGlobalError(e is ApiException ? e.message : tr('生成连接码失败'));
    }
  }

  /// 高级设置: 连接方式。内嵌只显示状态与操作, 不显示地址 / 密钥 / 租户 ID。
  Widget _advancedGroup() {
    final bool embedded = widget.hubMode == HubMode.embedded;
    return _group(tr('高级设置'), <Widget>[
      Text(embedded ? tr('连接方式: 本机服务 (高级自托管)') : tr('连接方式: 云端 (默认)')),
      if (embedded)
        ListenableBuilder(
          listenable: embeddedHub,
          builder: (BuildContext context, _) =>
              Text(trf('本机服务: {0}', <Object?>[embeddedHubPhaseLabel(embeddedHub.phase)])),
        )
      else ...<Widget>[
        Text(trf('服务器地址: {0}', <Object?>[_hubUrl]), overflow: TextOverflow.ellipsis),
        Text(trf('团队编号: {0}', <Object?>[_tenantId.isEmpty ? tr('未填写') : _tenantId]),
            overflow: TextOverflow.ellipsis),
        Text(tr('服务器地址与团队编号只读, 点下方重新配对可改'),
            style: Theme.of(context).textTheme.bodySmall),
      ],
      Tooltip(
        message: _pairingText,
        child: Text(trf('配对状态: {0}', <Object?>[_pairingText]),
            maxLines: 2, overflow: TextOverflow.ellipsis),
      ),
      const SizedBox(height: AppSpacing.sm),
      Wrap(
        spacing: AppSpacing.sm,
        runSpacing: AppSpacing.sm,
        children: <Widget>[
          if (embedded && widget.onRestartEmbedded != null)
            OutlinedButton(
              onPressed: widget.onRestartEmbedded,
              child: Text(tr('重启本机服务')),
            ),
          if (embedded)
            TextButton(onPressed: _openHubLogs, child: Text(tr('打开日志文件夹'))),
          OutlinedButton(
            onPressed: widget.onRepair,
            child: Text(embedded ? tr('连接远程服务器…') : tr('重新配对')),
          ),
          if (!kEmbeddedHubDisabled &&
              !embedded &&
              widget.onUseEmbedded != null)
            FilledButton(
              onPressed: widget.onUseEmbedded,
              child: Text(tr('高级: 改用本机服务')),
            ),
        ],
      ),
    ]);
  }

  String _updateStateText(UpdateService u) {
    switch (u.state) {
      case UpdateState.idle:
      case UpdateState.checking:
        return tr('正在检查…');
      case UpdateState.upToDate:
        return tr('已是最新版本');
      case UpdateState.notFound:
        return tr('未找到版本清单');
      case UpdateState.available:
        return trf('有新版本 v{0}', <Object?>[u.available?.version]);
      case UpdateState.downloading:
        return tr('正在下载…');
      case UpdateState.ready:
        return tr('新版本已下载, 重启时安装');
      case UpdateState.failed:
        return trf('更新失败: {0}', <Object?>[u.error ?? tr('未知原因')]);
    }
  }

  @override
  Widget build(BuildContext context) {
    final List<Agent> agents = _agents ?? <Agent>[];
    final int members = agents
        .where((Agent a) =>
            a.status.toLowerCase() == 'active' && a.subscriptionStatus == 'valid')
        .length;
    final Size window = MediaQuery.sizeOf(context);
    return Dialog(
      backgroundColor: Colors.transparent,
      insetPadding: const EdgeInsets.symmetric(horizontal: 24, vertical: 24),
      child: ConstrainedBox(
        // 响应式上限: 宽不超过 560/窗口 90%, 高不超过 720/窗口 90%,
        // 内容区滚动、底部按钮固定可见 (DPI 缩放下逻辑高度变小也不贴边)。
        constraints: BoxConstraints(
          maxWidth: min(560.0, window.width * 0.9),
          maxHeight: min(720.0, window.height * 0.9),
        ),
        child: GlassPanel(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              Text(tr('设置'), style: Theme.of(context).textTheme.titleLarge),
              const SizedBox(height: AppSpacing.md),
              Expanded(
                child: ListView(
                  children: <Widget>[
                    _accountGroup(),
                    _group(tr('语言'), <Widget>[
                      // 简中/英文真切换: tr() 字典 + appLanguage, 即时生效并持久化。
                      _choice(tr('界面语言'), 'language', <MapEntry<String, String>>[
                        MapEntry<String, String>('zh-CN', tr('简体中文')),
                        MapEntry<String, String>('en', 'English'),
                      ]),
                      _choice(tr('日期与时间'), 'timeFormat', <MapEntry<String, String>>[
                        MapEntry<String, String>('24h', tr('24 小时')),
                        MapEntry<String, String>('12h', tr('12 小时')),
                      ]),
                      _choice(tr('时区显示'), 'timezone', <MapEntry<String, String>>[
                        MapEntry<String, String>('America/New_York', tr('美东 ET')),
                        MapEntry<String, String>('system', tr('跟随系统')),
                        MapEntry<String, String>('UTC', 'UTC'),
                      ]),
                    ]),
                    _group(tr('外观'), <Widget>[
                      _choice(tr('主题'), 'theme', <MapEntry<String, String>>[
                        MapEntry<String, String>('dark', tr('夜间模式')),
                        MapEntry<String, String>('light', tr('日间模式')),
                        MapEntry<String, String>('system', tr('跟随系统')),
                      ]),
                      _switch(tr('毛玻璃'), 'glass'),
                      ListTile(
                        contentPadding: EdgeInsets.zero,
                        title: Text(tr('强调色')),
                        subtitle: Text(tr('固定, 暂不可改')),
                        trailing: Text(tr('紫罗兰 #8B5CFF'), style: TextStyle(color: AppColors.accent)),
                      ),
                      _switch(tr('减少动态'), 'reduceMotion'),
                      _switch(tr('紧凑列表'), 'compactList'),
                    ]),
                    // 权限开关已下线 (摆设 A): perm* 五开关从未接任何
                    // 门控, 留着只会误导。真权限在「权限」页: 审批、
                    // 常允、成员 scopes、紧急停机。
                    _group(tr('通知'), <Widget>[
                      _switch(tr('新的待批准项弹系统通知'), 'notifyNewApprovals'),
                      _switch(tr('任务完成通知'), 'notifyTaskCompleted'),
                      _switch(tr('仅在空闲时通知'), 'notifyOnlyWhenIdle'),
                    ]),
                    _peripheralPluginGroup(),
                    _group(tr('个性化设置'), <Widget>[
                      // 显式标签在输入框上方: 浮动标签上浮会压进
                      // 分区标题叠字 (用户截图), 不再用 labelText。
                      Text(tr('组织显示名称')),
                      const SizedBox(height: AppSpacing.xs),
                      TextField(
                        key: const Key('org-name-field'),
                        controller: _displayName,
                        decoration: InputDecoration(
                          hintText: tr('例如 Fleet, 显示在顶栏 Hubay 旁'),
                          floatingLabelBehavior:
                              FloatingLabelBehavior.never,
                        ),
                        onChanged: (String v) => updatePref('displayName', v)
                            .catchError((Object _) => showGlobalError(tr('保存设置失败'))),
                      ),
                      const SizedBox(height: AppSpacing.sm),
                      _choice(tr('启动时打开'), 'startPage', <MapEntry<String, String>>[
                        MapEntry<String, String>('agents', tr('工作台 (Agents)')),
                        MapEntry<String, String>('tasks', tr('任务')),
                        MapEntry<String, String>('approvals', tr('批准')),
                        MapEntry<String, String>('workflows', tr('工作流')),
                        MapEntry<String, String>('secrets', tr('密钥库')),
                        MapEntry<String, String>('files', tr('文件')),
                        MapEntry<String, String>('tools', tr('连接器')),
                      ]),
                      _switch(tr('恢复上次会话'), 'restoreLastSession'),
                      _switch(tr('桌面通知'), 'desktopNotifications'),
                      _switch(tr('提示音'), 'sound'),
                    ]),
                    _group(tr('订阅'), <Widget>[
                      if (_agentsError != null)
                        Text(_agentsError!)
                      else if (_agents == null)
                        const LinearProgressIndicator()
                      else ...<Widget>[
                        // 用户视角: 我的套餐 / 到期日 / 成员上限已用 / 续费入口。
                        // 成员上限 Hub 未下发时显示未知, 不编数。
                        Builder(builder: (BuildContext _) {
                          final List<Agent> valid = agents
                              .where((Agent a) => a.subscriptionStatus == 'valid')
                              .toList();
                          DateTime? expiry;
                          for (final Agent a in valid) {
                            final DateTime? e = a.subscriptionExpiresAt;
                            if (e != null && (expiry == null || e.isBefore(expiry))) {
                              expiry = e;
                            }
                          }
                          return Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: <Widget>[
                              Text(trf('我的套餐: {0}', <Object?>[
                                valid.isEmpty ? tr('无有效订阅') : tr('有效')
                              ])),
                              Text(trf('到期日: {0}', <Object?>[
                                expiry == null ? tr('未知') : formatEt(expiry)
                              ])),
                              Text(trf('成员数: 已用 {0} / 上限 {1}',
                                  <Object?>[members, tr('未知')])),
                              const SizedBox(height: AppSpacing.sm),
                              FilledButton(
                                onPressed: agents.isEmpty
                                    ? null
                                    : () => _showSubscription(
                                        valid.isEmpty ? agents.first : valid.first),
                                child: Text(tr('查看订阅详情')),
                              ),
                              const SizedBox(height: AppSpacing.sm),
                              _billingPurchase(),
                            ],
                          );
                        }),
                        ExpansionTile(
                          tilePadding: EdgeInsets.zero,
                          title: Text(tr('高级: 成员订阅明细')),
                          children: <Widget>[
                            for (final Agent a in agents)
                              ListTile(
                                contentPadding: EdgeInsets.zero,
                                dense: true,
                                title: AgentIdentityRow(
                                    name: a.displayName, product: a.product),
                                trailing: Builder(builder: (BuildContext _) {
                                  final SubscriptionReminder r = subscriptionReminder(
                                      a.subscriptionStatus, a.subscriptionExpiresAt);
                                  final Color? c = switch (r.level) {
                                    SubscriptionReminderLevel.expiringSoon =>
                                      Colors.amber,
                                    SubscriptionReminderLevel.expired => Colors.red,
                                    _ => null,
                                  };
                                  return Text(
                                      r.text.isEmpty
                                          ? subscriptionStatusLabel(a.subscriptionStatus)
                                          : r.text,
                                      style: TextStyle(color: c));
                                }),
                                onTap: () => _showSubscription(a),
                              ),
                          ],
                        ),
                      ],
                    ]),
                    ListenableBuilder(
                      listenable: widget.updates,
                      builder: (BuildContext context, _) => _group(tr('关于 Hubay'), <Widget>[
                        Text(trf('Hubay 当前版本: v{0}', <Object?>[kAppVersion])),
                        Text(_updateStateText(widget.updates)),
                        if ((widget.updates.available?.notes ?? '').isNotEmpty)
                          Text(trf('新版本说明: {0}', <Object?>[widget.updates.available!.notes])),
                        _switch(tr('自动更新'), 'autoUpdate'),
                        Wrap(
                          spacing: AppSpacing.sm,
                          children: <Widget>[
                            OutlinedButton(
                              onPressed: () => widget.updates.check(
                                  autoDownload:
                                      appPrefs.value['autoUpdate'] == true),
                              child: Text(tr('检查更新')),
                            ),
                            FilledButton(
                              onPressed: widget.updates.available == null
                                  ? null
                                  : () => showUpdateDialog(context, widget.updates),
                              child: Text(tr('立即更新')),
                            ),
                          ],
                        ),
                      ]),
                    ),
                    _group(tr('诊断日志'), <Widget>[
                      Text(tr('本地崩溃诊断日志 (默认关): 打开后未处理异常只记类型与堆栈符号到本机, 不含消息正文与密钥, 不自动发送。关闭即停写并删除本地日志。')),
                      _switch(tr('记录本地崩溃诊断日志'), 'permDiagnostics'),
                      Wrap(
                        spacing: AppSpacing.sm,
                        children: <Widget>[
                          OutlinedButton(
                            onPressed: () {
                              final File? out = CrashLocalLog.instance
                                  .exportDiagnosticBundleToFile();
                              showGlobalError(out == null
                                  ? tr('导出诊断包失败')
                                  : trf('诊断包已导出: {0}',
                                      <Object?>[out.path]));
                            },
                            child: Text(tr('导出诊断包')),
                          ),
                        ],
                      ),
                    ]),
                    if (widget.hubMode == HubMode.embedded) _remoteGroup(),
                    _advancedGroup(),
                  ],
                ),
              ),
              Row(
                mainAxisAlignment: MainAxisAlignment.end,
                children: <Widget>[
                  TextButton(
                    onPressed: () async {
                      appPrefs.value = Map<String, dynamic>.of(kDefaultPrefs);
                      await PrefsStore.write(appPrefs.value);
                      syncCrashLocalLogConsent();
                      _displayName.text = '';
                      if (mounted) setState(() {});
                    },
                    child: Text(tr('恢复默认')),
                  ),
                  const SizedBox(width: AppSpacing.sm),
                  FilledButton(
                    onPressed: () => Navigator.of(context).pop(),
                    child: Text(tr('完成')),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _NavEntry {
  const _NavEntry(
      {required this.id,
      required this.pageIndex,
      required this.label,
      required this.icon});

  /// 稳定 id (导航顺序/显隐持久化用), 不随语言/排序变。
  final String id;

  /// LazyKeepAliveStack 页序 (固定), 与导航显示序无关。
  final int pageIndex;
  final String label;
  final IconData icon;
}

class _ZhHansMaterialLocalizationsDelegate
    extends LocalizationsDelegate<MaterialLocalizations> {
  const _ZhHansMaterialLocalizationsDelegate();

  @override
  bool isSupported(Locale locale) =>
      locale.languageCode == 'zh' || locale.languageCode == 'en';

  @override
  Future<MaterialLocalizations> load(Locale locale) =>
      DefaultMaterialLocalizations.load(locale);

  @override
  bool shouldReload(_ZhHansMaterialLocalizationsDelegate old) => false;
}

class _ZhHansCupertinoLocalizationsDelegate
    extends LocalizationsDelegate<CupertinoLocalizations> {
  const _ZhHansCupertinoLocalizationsDelegate();

  @override
  bool isSupported(Locale locale) =>
      locale.languageCode == 'zh' || locale.languageCode == 'en';

  @override
  Future<CupertinoLocalizations> load(Locale locale) =>
      DefaultCupertinoLocalizations.load(locale);

  @override
  bool shouldReload(_ZhHansCupertinoLocalizationsDelegate old) => false;
}

class _ZhHansWidgetsLocalizationsDelegate
    extends LocalizationsDelegate<WidgetsLocalizations> {
  const _ZhHansWidgetsLocalizationsDelegate();

  @override
  bool isSupported(Locale locale) =>
      locale.languageCode == 'zh' || locale.languageCode == 'en';

  @override
  Future<WidgetsLocalizations> load(Locale locale) =>
      DefaultWidgetsLocalizations.load(locale);

  @override
  bool shouldReload(_ZhHansWidgetsLocalizationsDelegate old) => false;
}

/// 设置页生成连接码的名字弹窗: 名字必填, 本体未支持
/// (Gemini/Perplexity) 在弹窗内就拦下并说明, 不关闭、不发请求。
/// 返回校验通过的名字, 取消返回 null。
class ConnectCodeNameDialog extends StatefulWidget {
  const ConnectCodeNameDialog({super.key, required this.hint});

  final String hint;

  @override
  State<ConnectCodeNameDialog> createState() => _ConnectCodeNameDialogState();
}

class _ConnectCodeNameDialogState extends State<ConnectCodeNameDialog> {
  final TextEditingController _name = TextEditingController();
  String? _error;

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  void _submit() {
    final String agentName = _name.text.trim();
    if (agentName.isEmpty) {
      setState(() => _error = tr('请填写成员名称'));
      return;
    }
    if (!canGenerateConnectCodeFor(name: agentName)) {
      setState(
          () => _error = tr('本体未支持: 这里不建成员档案、不生成连接码'));
      return;
    }
    Navigator.of(context).pop(agentName);
  }

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    return AlertDialog(
      title: Text(tr('连接 agent')),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          TextField(
            controller: _name,
            decoration: InputDecoration(
                labelText: tr('agent 名字 (必填)'),
                hintText: tr('填成员名字, 如 xuse')),
            onChanged: (_) {
              if (_error != null) setState(() => _error = null);
            },
            onSubmitted: (_) => _submit(),
          ),
          const SizedBox(height: AppSpacing.sm),
          Text(tr('不用选产品, 但名字必填: agent 连上时会自报产品, 界面自动显示。') +
              tr('Gemini / Perplexity 本体未支持, 填这两个名字不会生成连接码。')),
          if (_error != null) ...<Widget>[
            const SizedBox(height: AppSpacing.sm),
            Text(_error!, style: TextStyle(color: theme.colorScheme.error)),
          ],
          const SizedBox(height: AppSpacing.sm),
          Text(widget.hint),
        ],
      ),
      actions: <Widget>[
        TextButton(
            onPressed: () => Navigator.of(context).pop(),
            child: Text(tr('取消'))),
        FilledButton(onPressed: _submit, child: Text(tr('生成'))),
      ],
    );
  }
}

/// 远程 Hub 配置丢失恢复页: 更新后安全存储读不到/不全时停在这里,
/// 一键恢复快照或重新填写, 明确点选才用本地 Hub。
class _HubConfigRecoveryPage extends StatelessWidget {
  const _HubConfigRecoveryPage({
    required this.snapshot,
    required this.onRestore,
    required this.onRetry,
    required this.onUseEmbedded,
  });

  final HubConnectionSnapshot? snapshot;
  final Future<void> Function() onRestore;
  final VoidCallback onRetry;
  final Future<void> Function() onUseEmbedded;

  @override
  Widget build(BuildContext context) {
    final String? url = snapshot?.hubUrl;
    return Scaffold(
      body: Column(
        children: <Widget>[
          AppTopBar(pageTitle: tr('连接远程服务器')),
          Expanded(
            child: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 480),
                child: Padding(
                  padding: const EdgeInsets.all(24),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: <Widget>[
                      Text(tr('远程连接配置读不到'),
                          style: Theme.of(context).textTheme.titleLarge),
                      const SizedBox(height: 12),
                      SelectableText(url != null && url.isNotEmpty
                          ? trf('更新后没能读到已保存的远程连接配置, 已停在这里, 没有切换到本机空服务。上次连接的服务器: {0}', <Object?>[url])
                          : tr('更新后没能读到已保存的连接配置, 已停在这里, 没有切换到本机空服务。')),
                      const SizedBox(height: 20),
                      FilledButton(
                        onPressed: () => unawaited(onRestore()),
                        child: Text(tr('一键恢复上次的远程连接')),
                      ),
                      const SizedBox(height: 8),
                      TextButton(onPressed: onRetry, child: Text(tr('重试读取配置'))),
                      if (!kEmbeddedHubDisabled)
                        TextButton(
                          onPressed: () => unawaited(onUseEmbedded()),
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
    );
  }
}
