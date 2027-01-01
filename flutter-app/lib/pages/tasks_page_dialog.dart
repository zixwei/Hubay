part of 'tasks_page.dart';

class _NewTaskFormResult {
  _NewTaskFormResult({
    required this.agentId,
    required this.title,
    required this.taskClass,
    required this.body,
  });

  final String agentId;
  final String title;
  final String taskClass;
  final String body;
}

/// 下拉框选项: agent_id 安全转字符串, 空的跳过, 重复 id 以第一个为准, name 取不到时用 id。
List<MapEntry<String, String>> _agentOptions(
    List<Map<String, dynamic>> agents) {
  final Map<String, String> out = <String, String>{};
  for (final Map<String, dynamic> agent in agents) {
    final String? id = agent['agent_id']?.toString();
    if (id == null || id.isEmpty || out.containsKey(id)) continue;
    final String? name = agent['name']?.toString();
    final String label = (name == null || name.isEmpty) ? id : name;
    final String? blocked =
        assignmentBlockReason(agent['status']?.toString() ?? '');
    final List<dynamic> caps =
        agent['capabilities'] as List<dynamic>? ?? <dynamic>[];
    final String extra = <String>[
      if (caps.isNotEmpty) trf('能力: {0}', <Object?>[caps.join('/')]),
    ].join(' · ');
    final String full = extra.isEmpty ? label : '$label ($extra)';
    out[id] = blocked == null ? full : '$full ($blocked)';
  }
  return out.entries.toList();
}

class _NewTaskDialog extends StatefulWidget {
  const _NewTaskDialog({required this.agents, this.defaultAgentId});

  final List<Map<String, dynamic>> agents;
  final String? defaultAgentId;

  @override
  State<_NewTaskDialog> createState() => _NewTaskDialogState();
}

class _NewTaskDialogState extends State<_NewTaskDialog> {
  final _formKey = GlobalKey<FormState>();
  final _titleController = TextEditingController();
  final _bodyController = TextEditingController();
  String? _selectedAgentId;
  String _taskClass = 'REQUIRED';

  @override
  void initState() {
    super.initState();
    final List<MapEntry<String, String>> options = _agentOptions(widget.agents);
    final bool slotActive = options
        .any((MapEntry<String, String> o) => o.key == widget.defaultAgentId);
    bool blocked(String id) => widget.agents.any((Map<String, dynamic> a) =>
        a['agent_id']?.toString() == id &&
        assignmentBlockReason(a['status']?.toString() ?? '') != null);
    if (slotActive && !blocked(widget.defaultAgentId!)) {
      _selectedAgentId = widget.defaultAgentId;
    } else {
      for (final MapEntry<String, String> o in options) {
        if (!blocked(o.key)) {
          _selectedAgentId = o.key;
          break;
        }
      }
      _selectedAgentId ??= options.isEmpty ? null : options.first.key;
    }
  }

  @override
  void dispose() {
    _titleController.dispose();
    _bodyController.dispose();
    super.dispose();
  }

  /// 字段标题放输入框上方 (muse 复验: 浮动标签被边框穿过)。
  Widget _fieldLabel(String text) => Padding(
        padding: const EdgeInsets.only(bottom: 6, left: 2),
        child: Text(
          text,
          style: Theme.of(context).textTheme.labelMedium,
        ),
      );

  @override
  Widget build(BuildContext context) {
    if (widget.agents.isEmpty) {
      return _glassDialog(
        context,
        content: Text(tr('还没有连接 agent, 先连接一个再派任务')),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.of(context).pop(),
            child: Text(tr('取消')),
          ),
          FilledButton(
            onPressed: null,
            child: Text(tr('创建并派发')),
          ),
        ],
      );
    }
    return _glassDialog(
      context,
      content: SizedBox(
        width: 420,
        child: Form(
          key: _formKey,
          child: SingleChildScrollView(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                _fieldLabel(tr('指派给')),
                DropdownButtonFormField<String>(
                  // suspended 标签带拦截原因较长, 不展开会溢出。
                  isExpanded: true,
                  initialValue: _selectedAgentId,
                  decoration: const InputDecoration(),
                  items: <DropdownMenuItem<String>>[
                    for (final MapEntry<String, String> o
                        in _agentOptions(widget.agents))
                      DropdownMenuItem<String>(
                          value: o.key, child: Text(o.value)),
                  ],
                  onChanged: (value) =>
                      setState(() => _selectedAgentId = value),
                  validator: (value) {
                    if (value == null || value.isEmpty) return tr('请选择 Agent');
                    for (final Map<String, dynamic> a in widget.agents) {
                      if (a['agent_id']?.toString() == value) {
                        final String? blocked = assignmentBlockReason(
                            a['status']?.toString() ?? '');
                        if (blocked != null) return blocked;
                        return null;
                      }
                    }
                    return null;
                  },
                ),
                const SizedBox(height: AppSpacing.md),
                _fieldLabel(tr('任务标题')),
                TextFormField(
                  controller: _titleController,
                  decoration: const InputDecoration(),
                  validator: (value) =>
                      (value == null || value.trim().isEmpty) ? tr('请输入标题') : null,
                ),
                const SizedBox(height: AppSpacing.md),
                _fieldLabel(tr('任务类别')),
                DropdownButtonFormField<String>(
                  initialValue: _taskClass,
                  decoration: const InputDecoration(),
                  items: [
                    DropdownMenuItem(value: 'REQUIRED', child: Text(tr('必需'))),
                    DropdownMenuItem(
                        value: 'NON_ESSENTIAL', child: Text(tr('非必需'))),
                  ],
                  onChanged: (value) {
                    if (value != null) setState(() => _taskClass = value);
                  },
                ),
                const SizedBox(height: AppSpacing.md),
                _fieldLabel(tr('任务正文')),
                TextFormField(
                  controller: _bodyController,
                  decoration: const InputDecoration(),
                  maxLines: 5,
                  validator: (value) => (value == null || value.trim().isEmpty)
                      ? tr('请输入任务正文')
                      : null,
                ),
              ],
            ),
          ),
        ),
      ),
      actions: <Widget>[
        TextButton(
          onPressed: () => Navigator.of(context).pop(),
          child: Text(tr('取消')),
        ),
        // 液态金属主按钮 (muse FAIL 整改): 金属高光渐变 +
        // ShinyText 扫光微动效, 不再实底紫按钮。
        InkWell(
          key: const Key('new-task-submit'),
          borderRadius: BorderRadius.circular(AppRadius.continuous),
          onTap: () {
            if (!(_formKey.currentState?.validate() ?? false)) return;
            Navigator.of(context).pop(
              _NewTaskFormResult(
                agentId: _selectedAgentId!,
                title: _titleController.text.trim(),
                taskClass: _taskClass,
                body: _bodyController.text.trim(),
              ),
            );
          },
          child: LiquidMetalSurface(
            child: Padding(
              padding:
                  const EdgeInsets.symmetric(horizontal: 22, vertical: 14),
              child: ShinyText(
                tr('创建并派发'),
                style: const TextStyle(
                  color: Colors.white,
                  fontSize: 14,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ),
          ),
        ),
      ],
    );
  }

  /// 液态玻璃弹窗壳 (muse FAIL 整改 + AMD/Qwen 建议):
  /// 半透明 tint + blur/saturate + 白边/折射边/内高光/柔影 +
  /// 大圆角, 入场弹性缩放; 标题字更大更粗保可读。
  Widget _glassDialog(
    BuildContext context, {
    required Widget content,
    required List<Widget> actions,
  }) {
    final ThemeData theme = Theme.of(context);
    return Dialog(
      backgroundColor: Colors.transparent,
      elevation: 0,
      // 主题 continuous 形状圆角视觉近方, 与玻璃面 28 圆角
      // 错位露方形细框 (muse 复验); 本体显式同半径圆角无边。
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadius.glass + 1),
      ),
      clipBehavior: Clip.antiAlias,
      insetPadding: const EdgeInsets.symmetric(horizontal: 40, vertical: 24),
      child: TweenAnimationBuilder<double>(
        tween: Tween<double>(begin: 0.92, end: 1),
        duration: const Duration(milliseconds: 320),
        curve: Curves.easeOutBack,
        builder: (BuildContext context, double scale, Widget? child) =>
            Transform.scale(scale: scale, child: child),
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 480),
          child: LiquidGlassSurface(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Text(
                tr('新建任务'),
                style: theme.dialogTheme.titleTextStyle,
              ),
              const SizedBox(height: AppSpacing.groupGap),
              Flexible(child: SingleChildScrollView(child: content)),
              const SizedBox(height: AppSpacing.groupGap),
              Row(
                mainAxisAlignment: MainAxisAlignment.end,
                children: <Widget>[
                  for (int i = 0; i < actions.length; i++) ...<Widget>[
                    if (i > 0) const SizedBox(width: AppSpacing.sm),
                    actions[i],
                  ],
                ],
              ),
            ],
          ),
          ),
        ),
      ),
    );
  }
}
