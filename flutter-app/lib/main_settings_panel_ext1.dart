part of 'main.dart';

// ignore_for_file: invalid_use_of_protected_member

extension _MainSettingsPanelExt1 on _SettingsPanelState {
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

}
