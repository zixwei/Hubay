import 'package:flutter/material.dart';

import '../core/login_controller.dart';
import '../theme/app_theme.dart';
import '../widgets/app_top_bar.dart';

export '../widgets/account_avatar.dart' show AccountAvatar;
import '../core/l10n.dart';

/// 首启登录页: Hubay logo、"使用 Google 登录"、"跳过, 先本地使用"。
/// 内嵌 Hub 本地模式不登录也能用; 登录只为身份与订阅绑定。
class LoginPage extends StatelessWidget {
  const LoginPage({super.key, required this.controller});

  final LoginController controller;

  @override
  Widget build(BuildContext context) {
    final TextTheme text = Theme.of(context).textTheme;
    return Scaffold(
      body: Column(
        children: <Widget>[
          AppTopBar(pageTitle: tr('登录')),
          Expanded(
            child: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 420),
                child: Padding(
                  padding: const EdgeInsets.all(AppSpacing.lg),
                  child: ListenableBuilder(
                    listenable: controller,
                    builder: (BuildContext context, Widget? child) {
                      final bool signingIn = controller.phase == LoginPhase.signingIn;
                      final String? message = controller.message;
                      return Column(
                        mainAxisSize: MainAxisSize.min,
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: <Widget>[
                          Center(
                            child: ClipRRect(
                              borderRadius: BorderRadius.circular(24),
                              child: Image.asset(AppColors.logoAsset(context),
                                  width: 96, height: 96),
                            ),
                          ),
                          const SizedBox(height: AppSpacing.lg),
                          Text(tr('欢迎使用 Hubay'),
                              textAlign: TextAlign.center, style: text.titleLarge),
                          const SizedBox(height: AppSpacing.sm),
                          Text(
                            tr('登录后, 你名下成员的订阅会与 Google 账号绑定。\n') +
                            tr('不登录也可以直接在本机使用。'),
                            textAlign: TextAlign.center,
                            style: text.bodyMedium,
                          ),
                          const SizedBox(height: AppSpacing.x6),
                          if (signingIn) ...<Widget>[
                            Row(
                              mainAxisAlignment: MainAxisAlignment.center,
                              children: <Widget>[
                                SizedBox(
                                  width: 18,
                                  height: 18,
                                  child: CircularProgressIndicator(strokeWidth: 2),
                                ),
                                SizedBox(width: AppSpacing.sm),
                                Flexible(child: Text(tr('已在浏览器中打开 Google 登录页, 完成后回到这里…'))),
                              ],
                            ),
                            const SizedBox(height: AppSpacing.md),
                            OutlinedButton(
                              key: const Key('login-cancel'),
                              onPressed: controller.cancelSignIn,
                              child: Text(tr('取消')),
                            ),
                          ] else ...<Widget>[
                            FilledButton.icon(
                              key: const Key('login-google'),
                              onPressed: controller.configured
                                  ? () => controller.signInWithGoogle()
                                  : null,
                              icon: const _GoogleMark(),
                              label: Text(tr('使用 Google 登录')),
                            ),
                            if (!controller.configured) ...<Widget>[
                              const SizedBox(height: AppSpacing.xs),
                              Text(tr('Google 登录尚未配置, 可先本地使用'),
                                  textAlign: TextAlign.center, style: text.bodySmall),
                            ],
                            const SizedBox(height: AppSpacing.sm),
                            TextButton(
                              key: const Key('login-skip'),
                              onPressed: () => controller.skip(),
                              child: Text(tr('跳过, 先本地使用')),
                            ),
                            Text(
                              tr('其他登录方式: 目前只有 Google 和本地使用两种, 暂无邮箱/手机号登录。'),
                              textAlign: TextAlign.center,
                              style: text.bodySmall,
                            ),
                            Wrap(
                              alignment: WrapAlignment.center,
                              children: <Widget>[
                                TextButton(
                                  onPressed: () => _showInfo(
                                      context,
                                      tr('帮助'),
                                      tr('登录只为身份与订阅绑定, 不登录也能在本机使用全部本地功能。登录失败时先确认网络和浏览器能打开 Google, 再点重试; 还不行就先本地使用。')),
                                  child: Text(tr('帮助')),
                                ),
                                TextButton(
                                  onPressed: () => _showInfo(
                                      context,
                                      tr('隐私'),
                                      tr('Hubay 不把你的密钥和文件发给第三方登录服务; Google 登录只用于确认账号身份与订阅绑定。')),
                                  child: Text(tr('隐私')),
                                ),
                                TextButton(
                                  onPressed: () => _showInfo(
                                      context,
                                      tr('条款'),
                                      tr('使用 Hubay 即同意: 密钥只存 Hub 密钥库, 不进记忆和文件; 危险技能安装需你确认风险。')),
                                  child: Text(tr('条款')),
                                ),
                              ],
                            ),
                          ],
                          if (message != null) ...<Widget>[
                            const SizedBox(height: AppSpacing.md),
                            Text(message,
                                textAlign: TextAlign.center,
                                style: text.bodySmall?.copyWith(color: AppColors.error)),
                            const SizedBox(height: AppSpacing.sm),
                            OutlinedButton(
                              key: const Key('login-retry'),
                              onPressed: controller.configured
                                  ? () => controller.signInWithGoogle()
                                  : () => controller.skip(),
                              child: Text(controller.configured
                                  ? tr('重试登录')
                                  : tr('先本地使用')),
                            ),
                          ],
                        ],
                      );
                    },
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

void _showInfo(BuildContext context, String title, String body) {
  showDialog<void>(
    context: context,
    builder: (BuildContext ctx) => AlertDialog(
      title: Text(title),
      content: Text(body),
      actions: <Widget>[
        TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: Text(tr('关闭'))),
      ],
    ),
  );
}

/// 按钮里的 "G" 标记 (纯文字, 不引入额外图片资源)。
class _GoogleMark extends StatelessWidget {
  const _GoogleMark();

  @override
  Widget build(BuildContext context) {
    return Container(
      width: 20,
      height: 20,
      alignment: Alignment.center,
      decoration: const BoxDecoration(color: Colors.white, shape: BoxShape.circle),
      child: const Text('G',
          style: TextStyle(
              color: Color(0xFF4285F4), fontWeight: FontWeight.w700, fontSize: 13)),
    );
  }
}
