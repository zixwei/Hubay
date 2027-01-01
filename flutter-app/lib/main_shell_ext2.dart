part of 'main.dart';

// ignore_for_file: invalid_use_of_protected_member

extension _MainShellExt2 on _MainShellState {
  int _badgeCountFor(int index) => switch (index) {
        0 => _unreadCount,
        1 => _taskCount,
        _MainShellState._approvalsNavIndex => _pendingCount,
        _ => 0,
      };

  /// 只在应用最小化或挂后台时弹 (§4.13); "仅在空闲时通知" 按"窗口未聚焦"判定。
  Future<void> _notify(String title, String body, String payload) async {
    if (appPrefs.value['desktopNotifications'] != true) return;
    final bool minimized = await windowManager.isMinimized();
    final bool focused = await windowManager.isFocused();
    if (!minimized && focused) return;
    if (appPrefs.value['notifyOnlyWhenIdle'] == true && focused) return;
    try {
      await notifications.show(
        id: Random().nextInt(1 << 30),
        title: title,
        body: body,
        notificationDetails: const NotificationDetails(),
        payload: payload,
      );
    } catch (_swE, _swSt) { logSwallowed('main.dart', _swE, _swSt);
      // 通知通道不可用: 静默, 角标仍在。
    }
  }

  Future<void> _openSettings() async {
    await showDialog<void>(
      context: context,
      builder: (_) => SettingsPanel(
        streamStatus: _status,
        streamError: _stream?.lastError,
        updates: _updates,
        hubMode: embeddedHub.mode,
        // 远程: 重新配对; 内嵌: 改连远程 Hub。保存成功后由启动门按新方式重进。
        onRepair: () async {
          Navigator.of(context, rootNavigator: true).pop();
          await Navigator.of(context).push(MaterialPageRoute<void>(
            builder: (BuildContext ctx) => SettingsPage(
              onCredentialsSaved: () {
                Navigator.of(ctx).pop();
                widget.onCredentialsCleared?.call();
              },
            ),
          ));
        },
        onUseEmbedded: kEmbeddedHubDisabled
            ? null
            : () async {
                if (!await confirmUseEmbeddedHub(context)) return;
                if (!context.mounted) return;
                Navigator.of(context, rootNavigator: true).pop();
                await ref
                    .read(authStoreProvider)
                    .setHubMode(HubMode.embedded);
                widget.onCredentialsCleared?.call();
              },
        onRestartEmbedded: () {
          Navigator.of(context, rootNavigator: true).pop();
          unawaited(embeddedHub.restart());
        },
      ),
    );
  }

  Widget? _updateBanner() {
    final UpdateInfo? info = _updates.available;
    final bool failed = _updates.state == UpdateState.failed;
    if (info == null && !failed) return null;
    // 按版本/错误关横条: 关掉这一版不挡下一版, 新错误也会再出现。
    final String bannerKey =
        info?.version ?? 'failed:${_updates.error ?? ''}';
    if (_dismissedBannerKey == bannerKey) return null;
    final String size = info?.sizeMb == null ? tr('未知') : '${info!.sizeMb}';
    final String text;
    if (info == null) {
      text = trf('检查更新失败: {0}', <Object?>[_updates.error ?? tr('未知原因')]);
    } else if (_updates.state == UpdateState.ready) {
      text = trf('新版本 v{0} 已下载, 重启应用时自动安装; 也可以现在立即更新。', <Object?>[info.version]);
    } else if (failed) {
      text = trf('更新到 v{0} 失败: {1} (当前版本未受影响)', <Object?>[info.version, _updates.error ?? tr('未知原因')]);
    } else if (_updates.error != null) {
      text = trf('有新版本 v{0} 可用。{1}', <Object?>[info.version, _updates.error]);
    } else {
      text = trf('有新版本 v{0} 可用, 应用内直接更新, 不用再重新下载安装包。', <Object?>[info.version]) +
          trf('更新包约 {0} MB, 装好后重启生效。', <Object?>[size]);
    }
    return GlassPanel(
      child: Row(
        children: <Widget>[
          Icon(
            failed && info == null
                ? Icons.error_outline
                : Icons.system_update_alt,
            color: AppColors.accent,
          ),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Text(text, maxLines: 3, overflow: TextOverflow.ellipsis),
          ),
          if (info == null)
            FilledButton(
              onPressed: () => unawaited(_updates.check(
                  autoDownload: appPrefs.value['autoUpdate'] == true)),
              child: Text(tr('重试')),
            )
          else
            FilledButton(
              onPressed: () => showUpdateDialog(context, _updates),
              child: Text(failed ? tr('重试更新') : tr('立即更新')),
            ),
          TextButton(
            onPressed: () =>
                setState(() => _dismissedBannerKey = bannerKey),
            child: Text(tr('关闭')),
          ),
        ],
      ),
    );
  }

}
