import 'dart:async';
import 'dart:convert';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/api_client.dart';
import '../core/auth_store.dart';
import '../core/errors.dart';
import '../core/event_stream.dart';
import '../core/event_stream_fallback.dart';
import '../core/models.dart';
import '../core/vendor_logos.dart';
import '../theme/app_theme.dart';
import '../widgets/app_top_bar.dart';
import '../widgets/chat_bubble_row.dart';
import '../core/seed_agents.dart' show kSeedAgentIds;
import 'audit_page.dart';
import '../core/l10n.dart';
import '../core/time_format.dart';

part 'task_detail_page_ext1.dart';
part 'task_detail_page_ext2.dart';
part 'task_detail_page_ext3.dart';

class TaskDetailPage extends ConsumerStatefulWidget {
  const TaskDetailPage({super.key, required this.taskId});

  final String taskId;

  @override
  ConsumerState<TaskDetailPage> createState() => _TaskDetailPageState();
}

class _TaskDetailPageState extends ConsumerState<TaskDetailPage> {
  TaskItem? _task;
  String? _taskError;
  bool _loadingTask = true;
  List<TaskMessage> _messages = [];
  TaskTimeline? _timeline;
  String? _messagesError;
  List<ArtifactMeta> _artifacts = [];
  String? _artifactsError;
  final _messageController = TextEditingController();
  bool _sending = false;
  bool _busyAction = false;
  // 后端尚无任务编辑/改派路由 (404/405) 后禁用并给原因。
  bool _editUnsupported = false;
  bool _reassignUnsupported = false;

  // 实时推送: 收到本任务的事件即刷新; 30s 轮询只在 SSE 断开超过
  // AppConfig.eventStreamFallbackAfter 未恢复时才启用 (回退)。
  EventStream? _eventStream;
  StreamSubscription<HubEvent>? _eventSubscription;
  StreamSubscription<EventStreamStatus>? _statusSubscription;
  Timer? _refreshDebounce;
  bool _streamLive = false;
  bool _fallbackPolling = false;
  late final EventStreamFallback _fallback = EventStreamFallback(
    onPoll: () {
      _loadTaskDetail(showSpinner: false);
      _loadMessages();
      _loadTimeline();
      _loadArtifacts();
    },
    onPollingChanged: (bool polling) {
      if (mounted) setState(() => _fallbackPolling = polling);
    },
  );

  @override
  void initState() {
    super.initState();
    _loadTaskDetail(showSpinner: true);
    _loadMessages();
    _loadTimeline();
    _loadArtifacts();
    _startEventStream();
  }

  @override
  void dispose() {
    _refreshDebounce?.cancel();
    _fallback.dispose();
    unawaited(_eventSubscription?.cancel());
    unawaited(_statusSubscription?.cancel());
    unawaited(_eventStream?.dispose());
    _messageController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      endDrawer: _buildDrawer(),
      body: Column(
        children: <Widget>[
          // 统一顶栏替代系统 AppBar: 不再与窗口按钮覆盖层叠第二层,
          // 返回 + 品牌 + 任务标题 + SSE 胶囊 + 窗口按钮同一行。
          // 连接模式: 实时 = SSE 已连接; 轮询回退 = 已断开超 30s。
          AppTopBar(
            pageTitle: _task?.title ?? tr('任务详情'),
            leading: IconButton(
              tooltip: tr('返回'),
              icon: const Icon(Icons.arrow_back, size: 18),
              onPressed: () => Navigator.of(context).maybePop(),
            ),
            sseLabel: _streamLive
                ? tr('已连接')
                : (_fallbackPolling ? tr('连接异常') : tr('重连中')),
            // 与 hubStatusView 同语义: 正常绿; 降级轮询/重连中 =
            // 已连接但异常, 黄 (页面仍可工作, 不是未连接的红)。
            sseColor: _streamLive
                ? AppColors.statusGreen
                : AppColors.statusAmber,
          ),
          Expanded(
            child: _loadingTask
                ? const Center(child: CircularProgressIndicator())
                : _taskError != null && _task == null
                    ? Center(
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          children: <Widget>[
                            Text(_taskError!),
                            const SizedBox(height: AppSpacing.md),
                            FilledButton(
                              onPressed: () =>
                                  _loadTaskDetail(showSpinner: true),
                              child: Text(tr('重试')),
                            ),
                          ],
                        ),
                      )
                    : _buildContent(),
          ),
        ],
      ),
    );
  }

}

class _RelayFormResult {
  _RelayFormResult({required this.agentId, this.title});

  final String agentId;
  final String? title;
}

/// 下拉框选项: agent_id 安全转字符串, 空的跳过, 重复 id 以第一个为准, name 取不到时用 id。
List<MapEntry<String, String>> _agentOptions(List<Map<String, dynamic>> agents) {
  final Map<String, String> out = <String, String>{};
  for (final Map<String, dynamic> agent in agents) {
    final String? id = agent['agent_id']?.toString();
    if (id == null || id.isEmpty || out.containsKey(id)) continue;
    if (kSeedAgentIds.contains(id)) continue;
    final String? name = agent['name']?.toString();
    out[id] = (name == null || name.isEmpty) ? id : name;
  }
  return out.entries.toList();
}

class _RelayDialog extends StatefulWidget {
  const _RelayDialog({required this.agents});

  final List<Map<String, dynamic>> agents;

  @override
  State<_RelayDialog> createState() => _RelayDialogState();
}

class _RelayDialogState extends State<_RelayDialog> {
  final _titleController = TextEditingController();
  String? _selectedAgentId;

  @override
  void initState() {
    super.initState();
    final List<MapEntry<String, String>> options = _agentOptions(widget.agents);
    if (options.isNotEmpty) {
      _selectedAgentId = options.first.key;
    }
  }

  @override
  void dispose() {
    _titleController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text(tr('转交任务')),
      content: SizedBox(
        width: 420,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            DropdownButtonFormField<String>(
              initialValue: _selectedAgentId,
              decoration: InputDecoration(labelText: tr('目标 Agent')),
              items: <DropdownMenuItem<String>>[
                for (final MapEntry<String, String> o in _agentOptions(widget.agents))
                  DropdownMenuItem<String>(value: o.key, child: Text(o.value)),
              ],
              onChanged: (value) => setState(() => _selectedAgentId = value),
            ),
            const SizedBox(height: AppSpacing.md),
            TextField(
              controller: _titleController,
              decoration: InputDecoration(labelText: tr('标题 (可空)')),
            ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: Text(tr('取消')),
        ),
        FilledButton(
          onPressed: _selectedAgentId == null
              ? null
              : () {
                  Navigator.of(context).pop(
                    _RelayFormResult(
                      agentId: _selectedAgentId!,
                      title: _titleController.text.trim().isEmpty
                          ? null
                          : _titleController.text.trim(),
                    ),
                  );
                },
          child: Text(tr('确认转交')),
        ),
      ],
    );
  }
}
