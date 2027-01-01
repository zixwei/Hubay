import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/api_client.dart';
import 'package:octopus/core/auth_store.dart';
import 'package:octopus/core/errors.dart';
import 'package:octopus/pages/cloud_env_key_button.dart';

class _FakeCloudEnvClient extends ApiClient {
  _FakeCloudEnvClient({this.fail = false}) : super(authStore: AuthStore());

  final bool fail;
  String? lastPath;
  Map<String, dynamic>? lastData;

  @override
  Future<Map<String, dynamic>> post(
    String path, {
    Object? data,
    Map<String, String>? headers,
    bool retryable = false,
  }) async {
    lastPath = path;
    lastData = data is Map<String, dynamic> ? data : null;
    if (fail) {
      throw const ApiException(statusCode: 409, message: 'agent_not_approved');
    }
    return <String, dynamic>{
      'agent_id': 'antigravity',
      'agent_key': 'oct_fake_cloud_env_key',
      'status': 'Active',
    };
  }
}

void main() {
  testWidgets('mints cloud env key once and copies to clipboard',
      (WidgetTester tester) async {
    String? clipboardText;
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
      SystemChannels.platform,
      (MethodCall call) async {
        if (call.method == 'Clipboard.setData') {
          final Map<dynamic, dynamic> args =
              call.arguments as Map<dynamic, dynamic>;
          clipboardText = args['text'] as String?;
        }
        return null;
      },
    );
    addTearDown(() => tester.binding.defaultBinaryMessenger
        .setMockMethodCallHandler(SystemChannels.platform, null));

    final _FakeCloudEnvClient client = _FakeCloudEnvClient();
    await tester.pumpWidget(
      ProviderScope(
        overrides: <Override>[apiClientProvider.overrideWithValue(client)],
        child: const MaterialApp(
          home: Scaffold(
            body: CloudEnvKeyButton(
              agentId: 'antigravity',
              name: 'Antigravity',
              vendor: 'Antigravity',
            ),
          ),
        ),
      ),
    );

    await tester.tap(find.text('复制云端环境变量 Key'));
    await tester.pumpAndSettle();

    expect(client.lastPath, '/connect-codes/cloud-env');
    expect(client.lastData, <String, dynamic>{
      'agent_id': 'antigravity',
      'name': 'Antigravity',
      'vendor': 'Antigravity',
    });
    expect(clipboardText, 'oct_fake_cloud_env_key');
    expect(
      find.text('已复制 FLEET_AGENT_KEY（仅显示一次, 粘进云端 Settings > Environment）'),
      findsOneWidget,
    );
  });

  testWidgets('shows API error message in SnackBar on failure',
      (WidgetTester tester) async {
    final _FakeCloudEnvClient client = _FakeCloudEnvClient(fail: true);
    await tester.pumpWidget(
      ProviderScope(
        overrides: <Override>[apiClientProvider.overrideWithValue(client)],
        child: const MaterialApp(
          home: Scaffold(
            body: CloudEnvKeyButton(
              agentId: 'antigravity',
              name: 'Antigravity',
            ),
          ),
        ),
      ),
    );

    await tester.tap(find.text('复制云端环境变量 Key'));
    await tester.pumpAndSettle();
    expect(find.text('agent_not_approved'), findsOneWidget);
  });
}
