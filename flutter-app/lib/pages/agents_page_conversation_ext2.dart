part of 'agents_page.dart';

// ignore_for_file: invalid_use_of_protected_member

extension _AgentsPageConversationExt2 on _ConversationPaneState {
  void _markLocalFailed(LocalSend local, String message) {
    if (!mounted) return;
    setState(() {
      local.state = LocalSendState.failed;
      local.error = message;
    });
  }

  /// 发文件 (#ejjauf): 选单个文件 -> (无当前任务先按既有模式派发)
  /// -> 分块上传 -> complete -> 在该任务下发 task.body 通知 agent。
  /// 任一步失败即停并 SnackBar 报错。
  Future<void> _sendFile() async {
    if (_uploading) return;
    final FilePickerResult? picked;
    try {
      picked = await FilePicker.platform
          .pickFiles(allowMultiple: false, withData: true);
    } catch (_) {
      if (mounted) _snack(tr('发文件失败: 无法打开文件选择'));
      return;
    }
    if (picked == null || picked.files.isEmpty || !mounted) return;
    final PlatformFile file = picked.files.single;
    final String fileName = file.name;
    if (file.size > kUploadMaxBytes) {
      _snack(trf('发文件失败: 文件超过 {0} 上限 ',
              <Object?>[formatFileSize(kUploadMaxBytes)]) +
          '(${formatFileSize(file.size)})');
      return;
    }
    final Uint8List? bytes = file.bytes;
    if (bytes == null) {
      _snack(tr('发文件失败: 无法读取文件内容'));
      return;
    }
    if (bytes.length > kUploadMaxBytes) {
      _snack(trf('发文件失败: 文件超过 {0} 上限 ',
              <Object?>[formatFileSize(kUploadMaxBytes)]) +
          '(${formatFileSize(bytes.length)})');
      return;
    }
    setState(() {
      _uploading = true;
      _uploadStatus = trf('准备上传 {0}', <Object?>[fileName]);
    });
    final ApiClient api = ref.read(apiClientProvider);
    String stage = tr('派发');
    try {
      String? taskId = _current?.taskId;
      if (taskId == null) {
        final Map<String, dynamic> request = <String, dynamic>{
          'agent_id': _agentId,
          'title': String.fromCharCodes(fileName.runes.take(20)),
          'task_class': 'REQUIRED',
          'body': trf('发文件: {0}', <Object?>[fileName]),
          'client_idempotency_key': newDispatchKey(),
        };
        TaskItem? created;
        String? errorText;
        for (int attempt = 0; attempt < 2 && created == null; attempt++) {
          try {
            created = await api.createTask(request);
          } on ApiException catch (e) {
            if (e.statusCode != null) {
              errorText = e.message;
              break;
            }
            errorText = tr('派发结果未知, 请稍后在任务列表确认');
          } catch (_) {
            errorText = tr('派发结果未知, 请稍后在任务列表确认');
          }
        }
        if (!mounted) return;
        if (created == null) {
          _snack(trf('发文件失败: {0}', <Object?>[errorText ?? tr('派发失败')]));
          return;
        }
        taskId = created.taskId;
      }
      final String contentType = uploadMimeFor(fileName);
      stage = tr('创建产出物');
      final Map<String, dynamic> artifact = await api.createTaskArtifact(
        taskId,
        <String, dynamic>{
          'content_type': contentType,
          'total_size': bytes.length,
        },
      );
      final dynamic nested = artifact['artifact'];
      final String artifactId = (artifact['artifact_id'] ??
              (nested is Map ? nested['artifact_id'] : null) ??
              '')
          .toString();
      if (artifactId.isEmpty) {
        if (mounted) _snack(tr('发文件失败: Hub 未返回 artifact_id'));
        return;
      }
      final int total = bytes.isEmpty
          ? 1
          : (bytes.length + kUploadChunkBytes - 1) ~/ kUploadChunkBytes;
      for (int index = 0; index < total; index++) {
        final int start = index * kUploadChunkBytes;
        final int end = min(start + kUploadChunkBytes, bytes.length);
        final Uint8List chunk = Uint8List.sublistView(bytes, start, end);
        if (mounted) {
          setState(() => _uploadStatus =
              trf('上传 {0} {1}/{2}', <Object?>[fileName, index + 1, total]));
        }
        stage = trf('上传第 {0}/{1} 块', <Object?>[index + 1, total]);
        await api.uploadTaskArtifactChunk(taskId, artifactId, <String, dynamic>{
          'index': index,
          'sha256': sha256.convert(chunk).toString(),
          'size': chunk.length,
          'lastChunk': index == total - 1,
          'content_type': contentType,
          'data': base64Encode(chunk),
        });
      }
      stage = tr('完成校验');
      final Map<String, dynamic> done =
          await api.completeTaskArtifact(taskId, artifactId);
      final dynamic doneNested = done['artifact'];
      final String status = (done['status'] ??
              (doneNested is Map ? doneNested['status'] : null) ??
              '')
          .toString()
          .toUpperCase();
      if (status.isNotEmpty && status != 'COMPLETED') {
        if (mounted) _snack(trf('发文件失败: 上传未完成 ({0})', <Object?>[status]));
        return;
      }
      stage = tr('通知 agent');
      await api.sendTaskMessage(taskId, <String, dynamic>{
        'sender_agent_id': 'console',
        'recipient_agent_id': _agentId,
        'event_type': 'task.body',
        'payload': <String, dynamic>{
          'text': trf('已发送文件 {0} ({1}, ',
                  <Object?>[fileName, formatFileSize(bytes.length)]) +
              'artifact_id $artifactId)',
        },
      });
    } on ApiException catch (e) {
      if (mounted) _snack(trf('发文件失败 ({0}): {1}', <Object?>[stage, e.message]));
    } catch (_) {
      if (mounted) _snack(trf('发文件失败 ({0}), 请重试', <Object?>[stage]));
    } finally {
      if (mounted) {
        setState(() {
          _uploading = false;
          _uploadStatus = null;
        });
      }
    }
  }

  Future<void> _terminate() async {
    final TaskItem? task = _current;
    if (task == null) return;
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext ctx) => AlertDialog(
        title: Text(tr('终止任务')),
        content: Text(trf('确定终止「{0}」吗?', <Object?>[task.title])),
        actions: <Widget>[
          TextButton(
              onPressed: () => Navigator.of(ctx).pop(false),
              child: Text(tr('不终止'))),
          FilledButton(
              onPressed: () => Navigator.of(ctx).pop(true),
              child: Text(tr('终止'))),
        ],
      ),
    );
    if (ok != true) return;
    try {
      await ref.read(apiClientProvider).setTaskStatus(task.taskId,
          <String, dynamic>{'status': 'cancelled', 'reason': tr('控制台终止')});
    } catch (e) {
      if (mounted) _snack(e is ApiException ? e.message : tr('终止任务失败, 请重试'));
    }
  }

}
