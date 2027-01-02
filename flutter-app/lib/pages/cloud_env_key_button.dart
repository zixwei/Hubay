import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/api_client.dart';
import '../core/errors.dart';
import '../core/l10n.dart';

/// Shared helper: calls owner-only POST /connect-codes/cloud-env to mint an
/// Active agent_key once, copies it to the clipboard for pasting into cloud
/// Settings > Environment, and never retains the secret in widget state/logs.
Future<void> issueAndCopyCloudEnvKey({
  required WidgetRef ref,
  required ScaffoldMessengerState messenger,
  required String agentId,
  required String name,
  String vendor = '',
  bool Function()? isMounted,
}) async {
  final String trimmedId = agentId.trim();
  if (trimmedId.isEmpty) return;
  try {
    final Map<String, dynamic> res = await ref.read(apiClientProvider).post(
      '/connect-codes/cloud-env',
      data: <String, dynamic>{
        'agent_id': trimmedId,
        'name': name.trim(),
        if (vendor.trim().isNotEmpty) 'vendor': vendor.trim(),
      },
    );
    final String key = (res['agent_key'] ?? '').toString();
    if (key.isEmpty) {
      throw ApiException(statusCode: 500, message: tr('未返回云端环境变量 Key'));
    }
    await Clipboard.setData(ClipboardData(text: key));
    if (isMounted != null && !isMounted()) return;
    messenger.showSnackBar(
      SnackBar(
        content: Text(tr('已复制 FLEET_AGENT_KEY（仅显示一次, 粘进云端 Settings > Environment）')),
      ),
    );
  } on ApiException catch (e) {
    if (isMounted != null && !isMounted()) return;
    messenger.showSnackBar(SnackBar(content: Text(e.message)));
  } catch (_) {
    if (isMounted != null && !isMounted()) return;
    messenger.showSnackBar(
      SnackBar(content: Text(tr('签发云端环境变量 Key 失败, 请重试'))),
    );
  }
}

/// Pure-cloud connect helper button reusing [issueAndCopyCloudEnvKey].
class CloudEnvKeyButton extends ConsumerStatefulWidget {
  const CloudEnvKeyButton({
    super.key,
    required this.agentId,
    required this.name,
    this.vendor = '',
  });

  final String agentId;
  final String name;
  final String vendor;

  @override
  ConsumerState<CloudEnvKeyButton> createState() => _CloudEnvKeyButtonState();
}

class _CloudEnvKeyButtonState extends ConsumerState<CloudEnvKeyButton> {
  bool _busy = false;

  Future<void> _issueAndCopy() async {
    if (_busy || widget.agentId.trim().isEmpty) return;
    setState(() => _busy = true);
    final ScaffoldMessengerState messenger = ScaffoldMessenger.of(context);
    try {
      await issueAndCopyCloudEnvKey(
        ref: ref,
        messenger: messenger,
        agentId: widget.agentId,
        name: widget.name,
        vendor: widget.vendor,
        isMounted: () => mounted,
      );
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return OutlinedButton.icon(
      onPressed: _busy ? null : _issueAndCopy,
      icon: _busy
          ? const SizedBox(
              width: 14,
              height: 14,
              child: CircularProgressIndicator(strokeWidth: 2),
            )
          : const Icon(Icons.vpn_key_outlined, size: 16),
      label: Text(tr('复制云端环境变量 Key')),
    );
  }
}
