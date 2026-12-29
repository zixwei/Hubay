import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/theme/app_theme.dart';
import 'package:octopus/widgets/app_top_bar.dart';

// 液态玻璃八点落点 (任务 476310fe, muse 验收):
// 液态金属只给主按钮; 导航/弹窗/正文实底, 不铺液金。
void main() {
  test('#2 间距 token 8/18/32', () {
    expect(AppSpacing.groupInner, 8);
    expect(AppSpacing.groupGap, 18);
    expect(AppSpacing.sectionGap, 32);
  });

  test('#7 同心圆角 inner = outer - padding, 下限 0', () {
    expect(AppRadius.concentric(20, 8), 12);
    expect(AppRadius.concentric(12, 8), 4);
    expect(AppRadius.concentric(12, 12), 0);
    expect(AppRadius.concentric(12, 18), 0);
  });

  test('#6 按钮/卡片/弹窗统一 continuous 圆角 token', () {
    for (final ThemeData theme in <ThemeData>[AppTheme.light, AppTheme.dark]) {
      final OutlinedBorder? filled =
          theme.filledButtonTheme.style?.shape?.resolve(<WidgetState>{});
      final OutlinedBorder? elevated =
          theme.elevatedButtonTheme.style?.shape?.resolve(<WidgetState>{});
      expect(filled, isA<ContinuousRectangleBorder>());
      expect(elevated, isA<ContinuousRectangleBorder>());
      expect(
        (filled! as ContinuousRectangleBorder).borderRadius,
        BorderRadius.circular(AppRadius.continuous),
      );
      expect(theme.cardTheme.shape, isA<ContinuousRectangleBorder>());
      expect(theme.dialogTheme.shape, isA<ContinuousRectangleBorder>());
      expect(theme.snackBarTheme.shape, isA<ContinuousRectangleBorder>());
    }
  });

  test('#3 液金只给主按钮, 导航/Toast 实底, 弹窗液态玻璃 tint', () {
    final Map<ThemeData, Color> surfaces = <ThemeData, Color>{
      AppTheme.light: AppColors.lightSurface,
      AppTheme.dark: AppColors.darkSurface,
    };
    surfaces.forEach((ThemeData theme, Color surface) {
      expect(
        theme.filledButtonTheme.style?.backgroundColor
            ?.resolve(<WidgetState>{}),
        AppColors.liquidGoldBase,
      );
      expect(
        theme.elevatedButtonTheme.style?.backgroundColor
            ?.resolve(<WidgetState>{}),
        AppColors.liquidGoldBase,
      );
      // 导航/Toast: surface 实色 (alpha=1), 不是液金。
      for (final Color? c in <Color?>[
        theme.navigationRailTheme.backgroundColor,
        theme.navigationBarTheme.backgroundColor,
        theme.snackBarTheme.backgroundColor,
      ]) {
        expect(c, surface);
        expect(c!.a, 1.0);
        expect(c, isNot(AppColors.liquidGoldBase));
      }
      // 弹窗 (muse 2026-12-29 FAIL 整改): 液态玻璃半透明 tint,
      // 不是实底也不是液金; 大圆角 28 + 半透明白边。
      final Color dialogBg = theme.dialogTheme.backgroundColor!;
      expect(dialogBg.a, lessThan(1.0));
      expect(dialogBg.a, greaterThan(0.5));
      expect(dialogBg, isNot(AppColors.liquidGoldBase));
      final ContinuousRectangleBorder dialogShape =
          theme.dialogTheme.shape! as ContinuousRectangleBorder;
      expect(dialogShape.borderRadius, BorderRadius.circular(AppRadius.glass));
      expect(dialogShape.side.color.a, greaterThan(0.3));
    });
  });

  test('#4 弹窗/Toast 字更大更粗', () {
    for (final ThemeData theme in <ThemeData>[AppTheme.light, AppTheme.dark]) {
      expect(
          theme.dialogTheme.titleTextStyle?.fontSize, greaterThanOrEqualTo(20));
      expect(theme.dialogTheme.titleTextStyle?.fontWeight, FontWeight.w700);
      expect(theme.dialogTheme.contentTextStyle?.fontSize,
          greaterThanOrEqualTo(16));
      expect(theme.dialogTheme.contentTextStyle?.fontWeight, FontWeight.w500);
      expect(theme.snackBarTheme.contentTextStyle?.fontSize,
          greaterThanOrEqualTo(15));
      expect(theme.snackBarTheme.contentTextStyle?.fontWeight, FontWeight.w600);
    }
  });

  test('#5 主按钮白字对比度: 液金底与渐变每段均达 WCAG AA 4.5', () {
    double luminance(Color c) {
      double channel(double v) => v <= 0.03928
          ? v / 12.92
          : math.pow((v + 0.055) / 1.055, 2.4).toDouble();
      return 0.2126 * channel(c.r) +
          0.7152 * channel(c.g) +
          0.0722 * channel(c.b);
    }

    double contrast(Color a, Color b) {
      final double la = luminance(a);
      final double lb = luminance(b);
      return (math.max(la, lb) + 0.05) / (math.min(la, lb) + 0.05);
    }

    // 日夜两模式主按钮同为液金深紫底白字。
    expect(contrast(Colors.white, AppColors.liquidGoldBase),
        greaterThanOrEqualTo(4.5));
    for (final Color stop in AppColors.liquidGoldGradient) {
      expect(contrast(Colors.white, stop), greaterThanOrEqualTo(4.5),
          reason: 'gradient stop $stop');
    }
  });

  testWidgets('#1/#3 正文面 solid: 实色无模糊无描边', (tester) async {
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.light,
      home: const Scaffold(
        body: GlassPanel(solid: true, child: Text('正文')),
      ),
    ));
    expect(find.byType(BackdropFilter), findsNothing);
    final DecoratedBox box = tester.widget<DecoratedBox>(
      find.descendant(
        of: find.byType(GlassPanel),
        matching: find.byType(DecoratedBox),
      ),
    );
    final BoxDecoration deco = box.decoration as BoxDecoration;
    expect(deco.color, AppColors.lightSurface);
    expect(deco.gradient, isNull);
    expect(deco.border, isNull);
  });

  testWidgets('整改 LiquidGlassSurface 有 BackdropFilter 模糊', (tester) async {
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.light,
      home: const Scaffold(
        body: LiquidGlassSurface(child: Text('玻璃弹窗')),
      ),
    ));
    expect(find.byType(BackdropFilter), findsOneWidget);
    expect(find.text('玻璃弹窗'), findsOneWidget);
  });

  testWidgets('#3 顶栏导航实底', (tester) async {
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.dark,
      home: const Scaffold(body: AppTopBar(pageTitle: '工作台')),
    ));
    final Container bar =
        tester.widget<Container>(find.byKey(const Key('app-top-bar')));
    expect(bar.color, AppColors.darkSurface);
  });
}
