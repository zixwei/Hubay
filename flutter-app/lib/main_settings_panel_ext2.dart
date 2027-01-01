part of 'main.dart';

// ignore_for_file: invalid_use_of_protected_member

extension _MainSettingsPanelExt2 on _SettingsPanelState {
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

}
