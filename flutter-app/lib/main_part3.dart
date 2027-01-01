part of 'main.dart';

class _EmbeddedHubStartingPage extends StatelessWidget {
  const _EmbeddedHubStartingPage();

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Column(
        children: <Widget>[
          AppTopBar(pageTitle: tr('启动')),
          Expanded(
            child: Center(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: <Widget>[
                  ClipRRect(
                    borderRadius: BorderRadius.circular(24),
                    child: Image.asset(AppColors.logoAsset(context),
                        width: 96, height: 96),
                  ),
                  const SizedBox(height: 20),
                  const CircularProgressIndicator(),
                  const SizedBox(height: 16),
                  Text(tr('正在启动 Hubay…'), style: Theme.of(context).textTheme.titleMedium),
                  const SizedBox(height: 4),
                  Text(tr('首次启动需要多等几秒')),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _EmbeddedHubErrorPage extends StatelessWidget {
  const _EmbeddedHubErrorPage({
    required this.message,
    required this.onRetry,
    required this.onUseRemote,
  });

  final String message;
  final VoidCallback onRetry;
  final VoidCallback onUseRemote;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Column(
        children: <Widget>[
          AppTopBar(pageTitle: tr('本机服务')),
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
                      Text(tr('本机服务未能启动'), style: Theme.of(context).textTheme.titleLarge),
                      const SizedBox(height: 12),
                      SelectableText(message),
                      const SizedBox(height: 20),
                      FilledButton(onPressed: onRetry, child: Text(tr('重试'))),
                      const SizedBox(height: 8),
                      TextButton(
                        onPressed: onUseRemote,
                        child: Text(tr('改为连接远程服务器 (高级)')),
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

/// 切到本地内置 Hub 的二次确认 (高级自托管): 本地数据与云端
/// 不互通, 确认后才切换。公开版入口隐藏, 不会走到这里。
Future<bool> confirmUseEmbeddedHub(BuildContext context) async {
  final bool? ok = await showDialog<bool>(
    context: context,
    builder: (BuildContext ctx) => AlertDialog(
      title: Text(tr('改用本机服务?')),
      content: Text(tr(
          '本地 Hub 是高级自托管方式: 数据只存在这台电脑上, 与云端不互通, 云上的成员和任务不会出现在这里。确定要切换吗?')),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(ctx).pop(false),
          child: Text(tr('取消')),
        ),
        FilledButton(
          onPressed: () => Navigator.of(ctx).pop(true),
          child: Text(tr('确定改用本机服务')),
        ),
      ],
    ),
  );
  return ok ?? false;
}
