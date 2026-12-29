import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:window_manager/window_manager.dart';

import '../theme/app_theme.dart';
import 'window_controls.dart';
import '../core/l10n.dart';

/// 统一顶栏 (PR-A 顶栏重做): 全应用同一条 32px 顶栏, 不再各页各排。
///
/// 布局固定为一行同线:
/// - 左: (可选返回按钮) logo + Hubay + 分隔线 + 当前页标题;
/// - 中: 整段空白都是拖动区 (DragToMoveArea), 无边框窗口靠它拖动;
/// - 右: SSE 状态胶囊常显 (主壳/任务详情传入真实状态时), 其后给
///   MaterialApp.builder 覆盖层的窗口按钮 (最小化/最大化/关闭) 留位,
///   胶囊与三按钮同高同线、不重叠。
///
/// 登录/启动/报错等尚无 SSE 连接的页面不传 [sseLabel]: 不伪造连接
/// 状态, 但品牌、页标题、拖动区与窗口按钮留位与主壳完全一致。
/// 底部一条发丝线与下方内容区衔接, 各页不再自带 AppBar 叠第二层。
class AppTopBar extends StatelessWidget {
  const AppTopBar({
    super.key,
    this.pageTitle,
    this.orgName,
    this.sseLabel,
    this.sseColor,
    this.leading,
    this.actions,
    this.onLogoTap,
    this.onSseTap,
    this.onOrgTap,
    this.showWindowToggles = false,
  });

  /// 当前页标题 (如 '任务'); 为空时只显示品牌。
  final String? pageTitle;

  /// 用户给 agent 组织取的显示名 (设置-个性化, prefs displayName);
  /// 非空时显示在品牌旁, 不再只藏在设置里。为空不占位。
  final String? orgName;

  /// SSE 状态文案 (已连接/重连中/已断开); 为空时不显示胶囊。
  final String? sseLabel;

  /// SSE 状态点颜色, 与 [sseLabel] 同传。
  final Color? sseColor;

  /// 左侧附加按钮 (如任务详情的返回), 放在 logo 之前。
  final Widget? leading;

  /// 右侧附加操作 (如主壳的全局搜索按钮), 放在 SSE 胶囊之前。
  final Widget? actions;

  /// 点 logo/Hubay 回工作台 (主壳传; 登录等页不传则不可点)。
  final VoidCallback? onLogoTap;

  /// 点 SSE 胶囊立即重连 (主壳传 _connectStream)。
  final VoidCallback? onSseTap;

  /// 点组织名改名 (主壳传改名弹窗; 组织名为空时显占位也可点)。
  final VoidCallback? onOrgTap;

  /// 窗口置顶/全屏开关 (主壳开; 登录/启动页不开, 免挤顶栏)。
  final bool showWindowToggles;

  /// 双击顶栏空白区最大化/还原 (与窗口按钮同一 windowManager 路)。
  static Future<void> toggleMaximize() async {
    try {
      if (await windowManager.isMaximized()) {
        await windowManager.unmaximize();
      } else {
        await windowManager.maximize();
      }
    } catch (_) {
      // 非桌面/测试环境无窗口通道: 静默, 不崩界面。
    }
  }

  /// 顶栏高与窗口按钮同高, 保证右端同线。
  static const double height = WindowControls.height;

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final String? title = pageTitle;
    final String org = (orgName ?? '').trim();
    return Container(
      key: const Key('app-top-bar'),
      height: height,
      // 导航实底 (液态玻璃八点 #3): 顶栏用 surface 实色,
      // 不铺液金/玻璃; 液金只给主按钮。
      color: theme.colorScheme.surface,
      child: Row(
        children: <Widget>[
          if (leading != null) leading!,
          Padding(
                padding: EdgeInsets.only(
                  left: leading == null ? AppSpacing.lg : AppSpacing.xs,
                ),
                child: Row(
              mainAxisSize: MainAxisSize.min,
                  children: <Widget>[
                    // 新 LOGO 落统一顶栏: 22px 在 32px 顶栏内居中,
                    // 顶栏高 = WindowControls.height, 与窗口按钮同线。
                InkWell(
                  key: const Key('top-bar-logo'),
                  borderRadius: BorderRadius.circular(7),
                  onTap: onLogoTap,
                  child: Tooltip(
                    message: onLogoTap == null ? 'Hubay' : tr('回工作台'),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: <Widget>[
                    ClipRRect(
                      borderRadius: BorderRadius.circular(7),
                      child: Image.asset(
                        AppColors.logoAsset(context),
                        width: 22,
                        height: 22,
                      ),
                    ),
                    const SizedBox(width: AppSpacing.sm),
                    Text('Hubay', style: theme.textTheme.labelMedium),
                      ],
                    ),
                  ),
                ),
                if (org.isNotEmpty || onOrgTap != null) ...<Widget>[
                      const SizedBox(width: AppSpacing.md),
                      Container(
                        width: 1,
                        height: 14,
                        color: theme.dividerColor,
                      ),
                      const SizedBox(width: AppSpacing.md),
                  ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 160),
                    child: InkWell(
                      key: const Key('org-name-tap'),
                      onTap: onOrgTap,
                      child: Tooltip(
                        message: onOrgTap == null ? org : tr('点击改组织名'),
                        child: Text(
                          org.isEmpty ? tr('组织名') : org,
                          key: const Key('org-name'),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: theme.textTheme.labelMedium?.copyWith(
                            // 小字用文本安全紫 (AA 4.5), 不用 accent。
                            color: theme.brightness == Brightness.dark
                                ? AppColors.accentTextDark
                                : AppColors.accentTextLight,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                      ),
                    ),
                  ),
                    ],
                    if (title != null && title.isNotEmpty) ...<Widget>[
                      const SizedBox(width: AppSpacing.md),
                      Container(
                        width: 1,
                        height: 14,
                        color: theme.dividerColor,
                      ),
                      const SizedBox(width: AppSpacing.md),
                  ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 140),
                        child: Text(
                          title,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: theme.textTheme.labelMedium?.copyWith(
                            color: theme.colorScheme.onSurface,
                          ),
                        ),
                      ),
                    ],
                  ],
                ),
              ),
          // 中段空白: 拖动移窗 + 双击最大化/还原。
          Expanded(
            child: GestureDetector(
              key: const Key('top-bar-drag-area'),
              behavior: HitTestBehavior.opaque,
              onDoubleTap: toggleMaximize,
              child: const DragToMoveArea(
                child: SizedBox(height: height),
              ),
            ),
          ),
          if (actions != null) actions!,
          if (showWindowToggles) const _WindowToggleButtons(),
          if (sseLabel != null)
            SseStatusPill(
                label: sseLabel!,
                color: sseColor ?? AppColors.accent,
                onTap: onSseTap),
          // 给右上角窗口按钮覆盖层留位: SSE 胶囊常显且不被三按钮遮挡,
          // 左侧与中部 DragToMoveArea 拖拽区不受影响。
          const SizedBox(width: WindowControls.totalWidth + AppSpacing.sm),
        ],
      ),
    );
  }
}

/// SSE 状态胶囊: 状态点 + 'SSE <状态>', 主壳与任务详情共用同一外观。
class SseStatusPill extends StatelessWidget {
  const SseStatusPill(
      {super.key, required this.label, required this.color, this.onTap});

  final String label;
  final Color color;

  /// 点击立即重连 SSE (主壳传); 不传只展示状态。
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final bool dark = Theme.of(context).brightness == Brightness.dark;
    return Tooltip(
      message: onTap == null ? tr('真实连接状态') : tr('点击立即重连'),
      child: InkWell(
        key: const Key('sse-status-tap'),
        borderRadius: BorderRadius.circular(999),
        onTap: onTap,
      child: Container(
        key: const Key('sse-status-pill'),
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.md,
          vertical: AppSpacing.xs,
        ),
        decoration: BoxDecoration(
          color: dark ? AppColors.glassFillDark : AppColors.lightSurface,
          borderRadius: BorderRadius.circular(999),
          border: Border.all(
            color: dark ? AppColors.glassBorderDark : AppColors.lightBorder,
          ),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            Container(
              width: 8,
              height: 8,
              decoration: BoxDecoration(shape: BoxShape.circle, color: color),
            ),
            const SizedBox(width: AppSpacing.xs),
            Text(
              'SSE $label',
              style: Theme.of(context).textTheme.labelMedium,
            ),
          ],
        ),
      ),
      ),
    );
  }
}

/// 窗口置顶/全屏开关: 状态以 windowManager 为准, 点击翻转;
/// 非桌面/测试环境拿不到状态时按钮照显, 点击静默失败不崩。
class _WindowToggleButtons extends StatefulWidget {
  const _WindowToggleButtons();

  @override
  State<_WindowToggleButtons> createState() => _WindowToggleButtonsState();
}

class _WindowToggleButtonsState extends State<_WindowToggleButtons> {
  bool _alwaysOnTop = false;
  bool _fullScreen = false;

  @override
  void initState() {
    super.initState();
    _sync();
  }

  Future<void> _sync() async {
    try {
      final bool top = await windowManager.isAlwaysOnTop();
      final bool full = await windowManager.isFullScreen();
      if (mounted) {
        setState(() {
          _alwaysOnTop = top;
          _fullScreen = full;
        });
      }
    } catch (_) {
      // 测试环境无窗口通道: 保持默认关。
    }
  }

  Future<void> _toggleTop() async {
    try {
      await windowManager.setAlwaysOnTop(!await windowManager.isAlwaysOnTop());
    } catch (_) {}
    await _sync();
  }

  Future<void> _toggleFull() async {
    try {
      final bool next = !await windowManager.isFullScreen();
      // Tell the native work-area clamp before toggling (#zw471a).
      try {
        await const MethodChannel('octopus/window_frame')
            .invokeMethod<void>('setFullScreen', next);
      } catch (_) {}
      await windowManager.setFullScreen(next);
    } catch (_) {}
    await _sync();
  }

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        IconButton(
          key: const Key('window-always-on-top-button'),
          tooltip: _alwaysOnTop ? tr('取消窗口置顶') : tr('窗口置顶'),
          iconSize: 18,
          visualDensity: VisualDensity.compact,
          color: _alwaysOnTop ? AppColors.accent : null,
          onPressed: _toggleTop,
          icon: Icon(_alwaysOnTop ? Icons.push_pin : Icons.push_pin_outlined),
        ),
        IconButton(
          key: const Key('window-fullscreen-button'),
          tooltip: _fullScreen ? tr('退出全屏') : tr('全屏'),
          iconSize: 18,
          visualDensity: VisualDensity.compact,
          color: _fullScreen ? AppColors.accent : null,
          onPressed: _toggleFull,
          icon: Icon(_fullScreen ? Icons.fullscreen_exit : Icons.fullscreen),
        ),
      ],
    );
  }
}

/// 各页标题区统一件: 大标题 (titleLarge) + 可选副标题 + 右侧操作,
/// 与顶栏的页标题衔接。各页外边距统一用 [pagePadding], 标题字号、
/// 操作间距不再各页各定 (此前连接器 titleMedium、预算无标题等)。
class PageHeader extends StatelessWidget {
  const PageHeader({
    super.key,
    required this.title,
    this.subtitle,
    this.titleTrailing,
    this.actions = const <Widget>[],
  });

  final String title;
  final String? subtitle;

  /// 紧跟标题右侧的小件 (如任务页的连接模式文字)。
  final Widget? titleTrailing;

  /// 右侧操作按钮, 间距统一 AppSpacing.sm。
  final List<Widget> actions;

  /// 页面内容区统一外边距。
  static const EdgeInsets pagePadding = EdgeInsets.all(AppSpacing.lg);

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    // 被 push 打开的页 (Skillpedia/搜索等顶栏入口) 必须有返回键:
    // 主壳 tab 页 canPop=false 不显示, push 页自动显示, 不靠各页记得加。
    final bool canPop = Navigator.of(context).canPop();
    return Row(
      crossAxisAlignment: CrossAxisAlignment.center,
      children: <Widget>[
        if (canPop) ...<Widget>[
          IconButton(
            key: const Key('page-header-back'),
            tooltip: tr('返回'),
            icon: const Icon(Icons.arrow_back),
            onPressed: () => Navigator.of(context).maybePop(),
          ),
          const SizedBox(width: AppSpacing.sm),
        ],
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              Row(
                children: <Widget>[
                  Flexible(
                    child: Text(
                      title,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.titleLarge,
                    ),
                  ),
                  if (titleTrailing != null) ...<Widget>[
                    const SizedBox(width: AppSpacing.sm),
                    titleTrailing!,
                  ],
                ],
              ),
              if (subtitle != null) ...<Widget>[
                const SizedBox(height: AppSpacing.xs),
                Text(subtitle!, style: theme.textTheme.labelMedium),
              ],
            ],
          ),
        ),
        for (int i = 0; i < actions.length; i++) ...<Widget>[
          if (i > 0) const SizedBox(width: AppSpacing.sm),
          actions[i],
        ],
      ],
    );
  }
}
