import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/api_client.dart';
import '../core/errors.dart';
import '../core/load_coalescer.dart';
import '../core/models.dart';
import '../core/vendor_logos.dart';
import '../theme/app_theme.dart';
import '../widgets/chat_bubble_row.dart';
import '../core/l10n.dart';
import '../core/time_format.dart';
import '../core/upload_helpers.dart';
import 'agents_page.dart'
    show
        LocalSendState,
        newDispatchKey,
        taskStatusLabel;

part 'group_chat_pane_dialogs.dart';
part 'group_chat_pane_view.dart';
part 'group_chat_pane_entry.dart';
part 'group_chat_pane_actions.dart';

/// 群聊 v0.1 (docs/group-chat-spec-v0.1.md §5) 的客户端部件。单独成文件,
/// agents_page.dart 只接入口、左侧分区与右侧面板, 少改以免冲突。
///
/// 群聊 = 主人把已有的多个成员放进同一会话; 它不是任务也不是 agent。
/// 每条群消息在 Hub 内扇出成每个成员各自一份普通任务, 这里只负责展示与操作,
/// 投递 / 幂等 / 预算 / 推送全在 Hub, 客户端不持有任何新密钥。

/// 客户端代发身份, 永远不能当群成员 (§2)。
const String kConsoleAgentId = 'console';

/// @全体 的结构化 mention 哨兵: Hub 展开为全体成员 (除发送者) 并
/// urgent 唤醒, 客户端不自己展开, 免得成员快照与 Hub 不一致。
const String kMentionAllId = 'all';

/// 每群成员上限 (§2 [Q定]), 与 Hub 一致; 超出由 Hub 返回 409。
const int kGroupMembersMax = 8;

/// 群名上限 (§2 [Q定])。
const int kGroupNameMaxLength = 64;

/// 单条群消息上限 (§2 [Q定])。
const int kGroupTextMaxLength = 4000;

/// 可以拉进群的成员: 本租户 Active, 且不是 console (不列 Pending/Suspended)。
bool isGroupEligible(Agent agent) =>
    agent.agentId != kConsoleAgentId && agent.status.toLowerCase() == 'active';

/// 群文件标记: 发文件 = 先上传共享文件库 (POST /files), 再发一条带
/// file_id 标记的群消息; 气泡与群文件列表都解析这行渲染文件卡。
/// 标记行被编辑删掉后退回纯文本, 不残留假文件卡。
class GroupFileRef {
  const GroupFileRef(
      {required this.fileId, required this.name, this.sizeLabel = ''});

  final String fileId;
  final String name;
  final String sizeLabel;
}

final RegExp _groupFileRefRe = RegExp(r'【群文件】(.+?) file_id=([A-Za-z0-9._:-]+)');

GroupFileRef? parseGroupFileRef(String text) {
  final RegExpMatch? m = _groupFileRefRe.firstMatch(text);
  if (m == null) return null;
  String name = m.group(1)!.trim();
  String size = '';
  final RegExpMatch? sized = RegExp(r'^(.*) \(([^()]*)\)$').firstMatch(name);
  if (sized != null) {
    name = sized.group(1)!.trim();
    size = sized.group(2)!.trim();
  }
  return GroupFileRef(fileId: m.group(2)!, name: name, sizeLabel: size);
}

String buildGroupFileMessage({
  required String name,
  required int size,
  required String fileId,
  String caption = '',
}) {
  final String marker =
      '【群文件】$name (${formatFileSize(size)}) file_id=$fileId';
  final String cap = caption.trim();
  return cap.isEmpty ? marker : '$marker\n$cap';
}

/// 文件卡下方的附言: 去掉标记行后的剩余正文。
String groupFileCaption(String text) {
  final List<String> lines = text.split('\n');
  lines.removeWhere((String l) => _groupFileRefRe.hasMatch(l));
  return lines.join('\n').trim();
}

/// 建群成员搜索: 按名字 / agent_id / 产品 / 角色过滤 (大小写不敏感)。
List<Agent> filterGroupCandidates(List<Agent> agents, String query) {
  final String q = query.trim().toLowerCase();
  if (q.isEmpty) return agents;
  return agents.where((Agent a) {
    return a.displayName.toLowerCase().contains(q) ||
        a.agentId.toLowerCase().contains(q) ||
        a.product.toLowerCase().contains(q) ||
        a.role.toLowerCase().contains(q);
  }).toList();
}

/// 群消息搜索: 正文 / 发送者名命中 (大小写不敏感); 空查询全中。
bool groupEntryMatches(
    GroupTimelineEntry entry, String query, String Function(String) nameOf) {
  final String q = query.trim().toLowerCase();
  if (q.isEmpty) return true;
  final String sender = entry.isMessage
      ? (entry.senderDisplayName.isEmpty
          ? nameOf(entry.senderAgentId)
          : entry.senderDisplayName)
      : entry.displayName;
  return entry.text.toLowerCase().contains(q) ||
      sender.toLowerCase().contains(q);
}

/// 转交灰显原因: 非 completed 时给人话, completed 为空串。
String handoffDisabledReason(String taskStatus) {
  if (taskStatus == 'completed') return '';
  return trf('任务未完成 ({0}), 完成后才能转交', <Object?>[taskStatusLabel(taskStatus)]);
}

/// 文件预览种类: image / text / other (按 content_type, 缺失看扩展名)。
String groupFilePreviewKind(String name, String contentType) {
  final String ct = contentType.toLowerCase();
  if (ct.startsWith('image/')) return 'image';
  if (ct.startsWith('text/') ||
      ct == 'application/json' ||
      ct == 'application/xml') {
    return 'text';
  }
  final String lower = name.toLowerCase();
  const List<String> imageExt = <String>[
    '.png',
    '.jpg',
    '.jpeg',
    '.gif',
    '.webp',
    '.bmp',
  ];
  const List<String> textExt = <String>[
    '.txt',
    '.md',
    '.csv',
    '.json',
    '.xml',
    '.log',
    '.yaml',
    '.yml',
  ];
  if (imageExt.any(lower.endsWith)) return 'image';
  if (textExt.any(lower.endsWith)) return 'text';
  return 'other';
}

/// 自动 ack 是状态不是正文: 连续 ack 折叠成一组渲染一行状态标记,
/// 不进气泡、不顶走真实消息。每组要么是单个非 ack 条目, 要么是一串 ack。
List<List<GroupTimelineEntry>> groupAckRuns(List<GroupTimelineEntry> entries) {
  final List<List<GroupTimelineEntry>> runs = <List<GroupTimelineEntry>>[];
  for (final GroupTimelineEntry e in entries) {
    if (e.isAck && runs.isNotEmpty && runs.last.first.isAck) {
      runs.last.add(e);
    } else {
      runs.add(<GroupTimelineEntry>[e]);
    }
  }
  return runs;
}

void _snack(BuildContext context, String text) {
  ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
}

String _errorText(Object e, String fallback) {
  if (e is ApiException) {
    return e.message;
  }
  return fallback;
}

/// 超时 / 网络错误 (结果未知) 时用同一个幂等键再试一次; 有状态码的错误不重试。
Future<T> _withRetry<T>(Future<T> Function() action) async {
  try {
    return await action();
  } on ApiException catch (e) {
    if (e.statusCode != null) rethrow;
    return action();
  }
}

/// 群聊乐观发送 (#pbluyv, 与单聊 #udc1vb 同口径): 点击立即本地上屏,
/// 投递串行排队保序, 渲染不等 Hub。localId 同时是 client 幂等键,
/// 重试复用同键不产生第二条; mentions 是发送那一刻的快照。
class GroupLocalSend {
  GroupLocalSend({
    required this.localId,
    required this.text,
    this.mentions = const <String>[],
    this.replyTo,
  });

  final String localId;
  final String text;
  final List<String> mentions;
  final String? replyTo;
  LocalSendState state = LocalSendState.sending;
  String? serverGroupMessageId;
  String? error;
}

/// 群聊回声对账: 时间线 message 条目的 client_idempotency_key 等于
/// localId, 或 group_message_id 等于已确认的 serverGroupMessageId 时,
/// 本地气泡撤下, 只留服务端那条。失败但其实已落 Hub 的 (超时) 也在
/// 这里被回声收走; 同文案不同键不误撤。
List<GroupLocalSend> reconcileGroupLocalSends(
    List<GroupLocalSend> locals, List<GroupTimelineEntry> server) {
  final Set<String> echoKeys = <String>{
    for (final GroupTimelineEntry e in server)
      if (e.clientIdempotencyKey != null) e.clientIdempotencyKey!,
  };
  final Set<String> echoIds = <String>{
    for (final GroupTimelineEntry e in server)
      if (e.groupMessageId != null) e.groupMessageId!,
  };
  return locals.where((GroupLocalSend l) {
    if (echoKeys.contains(l.localId)) return false;
    if (l.serverGroupMessageId != null &&
        echoIds.contains(l.serverGroupMessageId)) {
      return false;
    }
    return true;
  }).toList();
}

/// 左侧栏 "群聊" 分区里的一行 (置顶在前由 Hub 排好)。右键 / 触屏长按出菜单。
class GroupChatRow extends StatelessWidget {
  const GroupChatRow({
    super.key,
    required this.chat,
    required this.selected,
    required this.compact,
    required this.onTap,
    required this.onMenu,
  });

  final GroupChat chat;
  final bool selected;
  final bool compact;
  final VoidCallback onTap;

  /// 右键或长按位置 (全局坐标)。
  final ValueChanged<Offset> onMenu;

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    final String sub = chat.preview.isEmpty
        ? trf('{0} 个成员', <Object?>[chat.members.length])
        : chat.preview;
    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.xs),
      child: GestureDetector(
        onLongPressStart: (LongPressStartDetails d) => onMenu(d.globalPosition),
        child: PressScale(
          onTap: onTap,
          onSecondaryTapDown: (TapDownDetails d) => onMenu(d.globalPosition),
          child: Container(
            padding: EdgeInsets.symmetric(horizontal: compact ? AppSpacing.sm : AppSpacing.md, vertical: AppSpacing.sm),
            decoration: BoxDecoration(
              color: selected ? AppColors.accentMuted : Colors.transparent,
              borderRadius: BorderRadius.circular(AppRadius.md),
            ),
            child: Row(
              children: <Widget>[
                GroupAvatar(size: compact ? 32 : 40),
                const SizedBox(width: AppSpacing.md),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      Row(
                        children: <Widget>[
                          Expanded(
                            // 注意: 这里不能包 Tooltip —— Tooltip 自带长按识别器,
                            // 会在手势竞技场里抢赢本行的 onLongPressStart, 导致
                            // 触屏长按只弹出名字提示、不出菜单 (group_chat_test
                            // long-press 用例曾因此失败)。
                            child: Text(
                              chat.name,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: theme.textTheme.bodyMedium
                                  ?.copyWith(fontWeight: FontWeight.w600),
                            ),
                          ),
                          if (chat.isPinned)
                            Tooltip(
                              message: tr('已置顶'),
                              child: Icon(Icons.push_pin,
                                  size: 14, color: AppColors.accent),
                            ),
                        ],
                      ),
                      // 同上: 副标题也不包 Tooltip, 否则同样抢长按。
                      Text(sub,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: theme.textTheme.labelMedium),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// 群头像: 群聊没有厂商, 用统一图标。
class GroupAvatar extends StatelessWidget {
  const GroupAvatar({super.key, this.size = 40});

  final double size;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: size,
      height: size,
      decoration: const BoxDecoration(
        shape: BoxShape.circle,
        color: AppColors.accentMuted,
      ),
      child: Icon(Icons.groups, size: size * 0.55, color: AppColors.accent),
    );
  }
}

