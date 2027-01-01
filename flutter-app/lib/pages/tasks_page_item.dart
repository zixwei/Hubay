part of 'tasks_page.dart';

enum _TaskFilter {
  open,
  submitted,
  working,
  completed,
  failed,
  cancelled,
  archived,
  all;

  String get label => switch (this) {
        _TaskFilter.open => tr('未完成'),
        _TaskFilter.submitted => tr('已派发'),
        _TaskFilter.working => tr('进行中'),
        _TaskFilter.completed => tr('已完成'),
        _TaskFilter.failed => tr('失败'),
        _TaskFilter.cancelled => tr('已取消'),
        _TaskFilter.archived => tr('已归档'),
        _TaskFilter.all => tr('全部'),
      };
}

class _TaskListItem extends StatelessWidget {
  const _TaskListItem({
    required this.task,
    required this.onTap,
    this.selecting = false,
    this.selected = false,
    this.onSelect,
    this.onArchive,
    this.onDelete,
    this.onAction,
  });

  final TaskItem task;
  final VoidCallback onTap;
  final bool selecting;
  final bool selected;
  final ValueChanged<bool?>? onSelect;
  final VoidCallback? onArchive;
  final VoidCallback? onDelete;
  final ValueChanged<String>? onAction;

  @override
  Widget build(BuildContext context) {
    // 扁平 (#1): 任务行平铺实底, 去卡片背景/描边, 整行可点不变;
    // 行间靠组内间距 (#2) 分组, 不靠卡片套卡片。
    return Material(
      color: Colors.transparent,
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(AppRadius.continuous),
        child: Padding(
          padding: const EdgeInsets.symmetric(
              horizontal: AppSpacing.groupInner,
              vertical: AppSpacing.groupGap / 2),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  if (selecting)
                    Checkbox(value: selected, onChanged: onSelect),
                  Expanded(
                    child: Text(task.title,
                        style: Theme.of(context).textTheme.titleMedium),
                  ),
                  Chip(
                      label: Text(task.isArchived
                          ? tr('已归档')
                          : task.statusLabel)),
                  PopupMenuButton<String>(
                    onSelected: (String v) {
                      if (v == 'archive') onArchive?.call();
                      if (v == 'delete') onDelete?.call();
                      if (v != 'archive' && v != 'delete') onAction?.call(v);
                    },
                    itemBuilder: (_) => [
                      if (!task.isArchived &&
                          task.status != 'completed' &&
                          task.status != 'cancelled') ...[
                        PopupMenuItem<String>(
                            value: 'edit', child: Text(tr('编辑'))),
                        PopupMenuItem<String>(
                            value: 'assign', child: Text(tr('改派'))),
                      ],
                      PopupMenuItem<String>(
                          value: 'copy', child: Text(tr('复制'))),
                      if (task.status == 'failed' && !task.isArchived)
                        PopupMenuItem<String>(
                            value: 'retry', child: Text(tr('重试'))),
                      PopupMenuItem<String>(
                        value: 'archive',
                        child: Text(task.isArchived ? tr('取消归档') : tr('归档')),
                      ),
                      PopupMenuItem<String>(
                        value: 'delete',
                        child: Text(tr('删除')),
                      ),
                    ],
                  ),
                ],
              ),
              const SizedBox(height: AppSpacing.xs),
              // A2: 负责人走统一 identity row (logo/中性占位 + 命名),
              // 不再直显 Agent: agentId; 内部 ID 收进技术详情。
              AgentIdentityRow(
                name: task.agentId.isEmpty ? tr('未指派') : task.agentId,
                vendor: task.agentId,
                logoSize: 20,
              ),
              ExpansionTile(
                tilePadding: EdgeInsets.zero,
                childrenPadding: EdgeInsets.zero,
                title: Text(tr('技术详情'),
                    style: Theme.of(context).textTheme.bodySmall),
                children: <Widget>[
                  Align(
                    alignment: Alignment.centerLeft,
                    child: Text(trf('任务编号: {0}', <Object?>[task.taskId]),
                        style: Theme.of(context).textTheme.bodySmall),
                  ),
                  Align(
                    alignment: Alignment.centerLeft,
                    child: Text(trf('负责人编号: {0}', <Object?>[task.agentId]),
                        style: Theme.of(context).textTheme.bodySmall),
                  ),
                  Align(
                    alignment: Alignment.centerLeft,
                    child: Text(
                        trf('重试次数: {0}', <Object?>[task.attemptCount]),
                        style: Theme.of(context).textTheme.bodySmall),
                  ),
                ],
              ),
              if (task.failureReason != null && task.failureReason!.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: AppSpacing.xs),
                  child: Text(
                    trf('失败原因: {0}', <Object?>[task.failureReason]),
                    style: Theme.of(context)
                        .textTheme
                        .bodySmall
                        ?.copyWith(color: Theme.of(context).colorScheme.error),
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}
