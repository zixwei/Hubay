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
                      // 强调色行已下线 (审计摆设): 固定不可改的展示行
                      // 只会误导, 与权限开关同标准移除。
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
