part of 'group_chat_pane.dart';

class _EditGroupMessageDialog extends StatefulWidget {
  const _EditGroupMessageDialog({required this.initial});

  final String initial;

  @override
  State<_EditGroupMessageDialog> createState() =>
      _EditGroupMessageDialogState();
}

class _EditGroupMessageDialogState extends State<_EditGroupMessageDialog> {
  late final TextEditingController _controller =
      TextEditingController(text: widget.initial);

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text(tr('编辑消息')),
      content: TextField(
        key: const Key('group-edit-field'),
        controller: _controller,
        autofocus: true,
        maxLines: 5,
        maxLength: kGroupTextMaxLength,
      ),
      actions: <Widget>[
        TextButton(
            onPressed: () => Navigator.of(context).pop(),
            child: Text(tr('取消'))),
        FilledButton(
            onPressed: () => Navigator.of(context).pop(_controller.text),
            child: Text(tr('保存'))),
      ],
    );
  }
}

class _HandoffChoice {
  const _HandoffChoice(this.agentId, this.note);

  final String agentId;
  final String note;
}

class _HandoffDialog extends StatefulWidget {
  const _HandoffDialog({required this.from, required this.targets});

  final GroupTimelineEntry from;
  final List<GroupChatMember> targets;

  @override
  State<_HandoffDialog> createState() => _HandoffDialogState();
}

class _HandoffDialogState extends State<_HandoffDialog> {
  final TextEditingController _note = TextEditingController();
  late String _target = widget.targets.first.agentId;

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text(trf('转交 {0} 的结果', <Object?>[widget.from.displayName])),
      content: SizedBox(
        width: 420,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            DropdownButtonFormField<String>(
              initialValue: _target,
              decoration: InputDecoration(labelText: tr('转交给')),
              items: <DropdownMenuItem<String>>[
                for (final GroupChatMember m in widget.targets)
                  DropdownMenuItem<String>(
                      value: m.agentId,
                      child: AgentIdentityRow(
                        name: m.displayName,
                        product: m.product,
                      )),
              ],
              onChanged: (String? v) => setState(() => _target = v ?? _target),
            ),
            const SizedBox(height: AppSpacing.md),
            TextField(
              controller: _note,
              maxLines: 3,
              maxLength: kGroupTextMaxLength,
              decoration: InputDecoration(labelText: tr('附言 (可空)')),
            ),
          ],
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: Text(tr('取消')),
        ),
        FilledButton(
          onPressed: () =>
              Navigator.of(context).pop(_HandoffChoice(_target, _note.text)),
          child: Text(tr('转交')),
        ),
      ],
    );
  }
}
