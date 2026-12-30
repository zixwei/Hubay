import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/vendor_logos.dart';

void main() {
  test('Gemini/Antigravity 产品自报名映射到官方 logo', () {
    expect(vendorKey('Gemini'), 'gemini');
    expect(vendorKey('Google Gemini'), 'gemini');
    expect(vendorKey('Gemini CLI'), 'gemini');
    expect(vendorKey('Antigravity'), 'antigravity');
    expect(vendorKey('Google Antigravity'), 'antigravity');
    expect(VENDOR_LOGOS['antigravity'], 'assets/vendor/logo-antigravity.png');
    expect(vendorKey('Grok'), 'grok');
    expect(vendorKey('xAI Grok'), 'grok');
    expect(vendorKey('Grok Bot'), 'grok-bot');
    expect(VENDOR_LOGOS['grok-bot'], 'assets/vendor/logo-grok-bot.png');
    expect(VENDOR_LOGOS['grok'], 'assets/vendor/logo-grok.png');
    expect(vendorKey('Cursor'), 'cursor');
    expect(vendorKey('Cursor AI'), 'cursor');
    expect(vendorKey('Perplexity'), 'perplexity');
    expect(vendorKey('Perplexity AI'), 'perplexity');
    expect(vendorKey('Claude'), 'claude');
    expect(vendorKey('Claude Code'), 'claude');
    expect(vendorKey('Anthropic Claude'), 'claude');
    expect(vendorKey('ChatGPT'), 'chatgpt');
    expect(vendorKey('OpenAI ChatGPT'), 'chatgpt');
    expect(vendorKey('Codex'), 'codex');
    expect(vendorKey('OpenAI Codex'), 'codex');
    expect(vendorKey('Codex CLI'), 'codex');
    expect(VENDOR_LOGOS['codex'], 'assets/vendor/logo-codex.png');
    expect(kVendorChoices.map((MapEntry<String, String> e) => e.key),
        containsAll(<String>['chatgpt', 'codex']));
    expect(vendorKey('unknown'), isNull);
    // #u260ol: spelling variants must not drop to the letter circle.
    expect(vendorKey('  GROK_BOT '), 'grok-bot');
    expect(vendorKey('Grok-Bot'), 'grok-bot');
    expect(vendorKey('Google   Gemini'), 'gemini');
    expect(vendorKey('Claude Code (Anthropic)'), 'claude');
    expect(vendorKey('openai_codex'), 'codex');
    // DeepSeek Harness 黑鲸标钉子: 官方仓 icon-512 原文件, 蓝鲸不混。
    expect(vendorKey('DeepSeek Harness'), 'deepseek-harness');
    expect(vendorKey('dsh'), 'deepseek-harness');
    expect(vendorKey('deepseek-harness'), 'deepseek-harness');
    expect(VENDOR_LOGOS['deepseek-harness'],
        'assets/vendor/logo-deepseek-harness.png');
    expect(vendorKey('DeepSeek'), isNull);
  });

  testWidgets('product 为空时按名字显示官方 logo (DSH/Grok Bot/cue)',
      (WidgetTester tester) async {
    for (final MapEntry<String, String> e in <String, String>{
      'DeepSeek Harness': 'assets/vendor/logo-deepseek-harness.png',
      'Grok Bot': 'assets/vendor/logo-grok-bot.png',
      'cue': 'assets/vendor/logo-cue.png',
    }.entries) {
      await tester.pumpWidget(MaterialApp(
        home: Scaffold(body: VendorAvatar(vendor: '', name: e.key)),
      ));
      await tester.pump();
      final Image img = tester.widget<Image>(find.byType(Image));
      expect((img.image as AssetImage).assetName, e.value, reason: e.key);
      expect(tester.takeException(), isNull);
    }
  });

  testWidgets('product 已填但查不到时不拿名字冒充 logo',
      (WidgetTester tester) async {
    await tester.pumpWidget(const MaterialApp(
      home: Scaffold(
        body: VendorAvatar(vendor: 'DeepSeek', name: 'DeepSeek Harness'),
      ),
    ));
    await tester.pump();
    expect(find.byType(Image), findsNothing);
    expect(find.byIcon(Icons.smart_toy_outlined), findsOneWidget);
  });
}
