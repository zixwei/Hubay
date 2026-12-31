import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/pages/agents_page.dart' show ConnectCopyButton;

// 连接弹窗复制按钮反馈: 点「只复制连接码」/「复制连接码」后必须出现
// SnackBar「已复制连接码」, 且剪贴板拿到的是连接码本身。
void main() {
  String? copied;

  setUp(() {
    copied = null;
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(SystemChannels.platform,
            (MethodCall call) async {
      if (call.method == 'Clipboard.setData') {
        copied = (call.arguments as Map<dynamic, dynamic>)['text'] as String?;
      }
      return null;
    });
  });

  tearDown(() {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(SystemChannels.platform, null);
  });

  testWidgets('只复制连接码: 点击后 SnackBar 反馈 + 剪贴板是连接码',
      (WidgetTester tester) async {
    await tester.pumpWidget(
      const MaterialApp(
        home: Scaffold(
          body: ConnectCopyButton(
            label: '只复制连接码',
            copyText: 'CODE123',
            feedback: '已复制连接码',
          ),
        ),
      ),
    );
    await tester.tap(find.text('只复制连接码'));
    await tester.pump();
    expect(copied, 'CODE123');
    expect(find.text('已复制连接码'), findsOneWidget);
  });

  testWidgets('复制连接码 (本体成员): 点击后 SnackBar 反馈 + 剪贴板是连接码',
      (WidgetTester tester) async {
    await tester.pumpWidget(
      const MaterialApp(
        home: Scaffold(
          body: ConnectCopyButton(
            label: '复制连接码',
            copyText: 'CODE456',
            feedback: '已复制连接码',
          ),
        ),
      ),
    );
    await tester.tap(find.text('复制连接码'));
    await tester.pump();
    expect(copied, 'CODE456');
    expect(find.text('已复制连接码'), findsOneWidget);
  });

  testWidgets('复制完整指令包 (filled): 反馈文案不变', (WidgetTester tester) async {
    await tester.pumpWidget(
      const MaterialApp(
        home: Scaffold(
          body: ConnectCopyButton(
            filled: true,
            label: '复制完整指令包',
            copyText: 'PACK789',
            feedback: '已复制完整指令包, 发给它就行',
          ),
        ),
      ),
    );
    await tester.tap(find.text('复制完整指令包'));
    await tester.pump();
    expect(copied, 'PACK789');
    expect(find.text('已复制完整指令包, 发给它就行'), findsOneWidget);
  });
}
