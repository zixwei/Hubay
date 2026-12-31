part of 'fleet_board_pane.dart';

/// 未回清单抽屉 (B8): tenant 身份查全部, 只读无 ack/void 入口,
/// 403 显无权不显空清单, 渲染上限 100 条展开不丢条, 计数以
/// board.named_acks_open 为准不一致明示。
Future<void> showFleetNamedAcksSheet(
  BuildContext context, {
  required Future<List<FleetNamedAck>> Function() loader,
  required int? expectedCount,
  required DateTime now,
  Future<void> Function(FleetNamedAck ack, String reason)? onVoid,
  Future<void> Function(FleetNamedAck ack)? onUrge,
}) {
  return showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    builder: (BuildContext sheetContext) => _NamedAcksSheet(
      loader: loader,
      expectedCount: expectedCount,
      now: now,
      onVoid: onVoid,
      onUrge: onUrge,
    ),
  );
}

class _NamedAcksSheet extends StatefulWidget {
  const _NamedAcksSheet({
    required this.loader,
    required this.expectedCount,
    required this.now,
    this.onVoid,
    this.onUrge,
  });

  final Future<List<FleetNamedAck>> Function() loader;
  final int? expectedCount;
  final DateTime now;

  /// 作废 (POST /fleet/named-acks/{ref}/void, tenant/lead 可) 与
  /// 催办 (后端无催办接口, 页面注入真实发消息通道) 回调;
  /// 未注入时不显按钮, 清单保持只读 (B8), 不做假按钮。
  /// ack 只认被点名人本人, 本抽屉永不代 ack。
  final Future<void> Function(FleetNamedAck ack, String reason)? onVoid;
  final Future<void> Function(FleetNamedAck ack)? onUrge;

  @override
  State<_NamedAcksSheet> createState() => _NamedAcksSheetState();
}

class _NamedAcksSheetState extends State<_NamedAcksSheet> {
  late Future<List<FleetNamedAck>> _future;
  bool _expanded = false;

  @override
  void initState() {
    super.initState();
    _future = widget.loader();
  }

  void _reload() {
    setState(() {
      _future = widget.loader();
      _expanded = false;
    });
  }

  Future<void> _urge(BuildContext context, FleetNamedAck r) async {
    try {
      await widget.onUrge!(r);
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text(trf('已催办 {0}', <Object?>[r.namedFor]))));
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text(trf('催办失败: {0}', <Object?>[e]))));
      }
    }
  }

  Future<void> _void(BuildContext context, FleetNamedAck r) async {
    final TextEditingController ctl = TextEditingController();
    final bool? ok = await showDialog<bool>(
      context: context,
      builder: (BuildContext d) => AlertDialog(
        title: Text(tr('取消此条未回')),
        content: Column(mainAxisSize: MainAxisSize.min, children: <Widget>[
          Text(trf('{0} 的未回记录将取消, 不再计数。', <Object?>[r.namedFor])),
          TextField(
            controller: ctl,
            decoration: InputDecoration(labelText: tr('原因 (可空)')),
          ),
        ]),
        actions: <Widget>[
          TextButton(
              onPressed: () => Navigator.pop(d, false),
              child: Text(tr('取消'))),
          FilledButton(
              onPressed: () => Navigator.pop(d, true),
              child: Text(tr('确认取消'))),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    try {
      await widget.onVoid!(r, ctl.text.trim());
      if (mounted) _reload();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text(trf('取消失败: {0}', <Object?>[e]))));
      }
    }
  }

  void _showAckDetail(BuildContext context, FleetNamedAck r) {
    showDialog<void>(
      context: context,
      builder: (BuildContext d) => AlertDialog(
        title: Text(trf('点名记录: {0}', <Object?>[r.namedFor])),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text(trf('来自: {0}', <Object?>[r.sender])),
            Text(trf('渠道: {0}', <Object?>[r.channel])),
            Text(trf('消息引用: {0}', <Object?>[r.messageRef])),
            Text(trf('状态: {0}', <Object?>[r.state])),
            Text(r.createdAt == null
                ? tr('等待时长未知')
                : fleetWaitingText(r.createdAt!, widget.now)),
            if (r.remindedAt != null) Text(tr('已提醒')),
            if (r.escalatedAt != null) Text(tr('已升级')),
            Text(tr('确认收到只认被点名人本人, 主人不能代确认。')),
          ],
        ),
        actions: <Widget>[
          if (widget.onUrge != null)
            TextButton(
              onPressed: () {
                Navigator.pop(d);
                _urge(context, r);
              },
              child: Text(tr('催办')),
            ),
          if (widget.onVoid != null)
            TextButton(
              onPressed: () {
                Navigator.pop(d);
                _void(context, r);
              },
              child: Text(tr('取消此条')),
            ),
          FilledButton(
              onPressed: () => Navigator.pop(d), child: Text(tr('关闭'))),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      child: SizedBox(
        height: MediaQuery.of(context).size.height * 0.7,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Padding(
              padding: const EdgeInsets.all(AppSpacing.md),
              child: Row(children: <Widget>[
                Expanded(
                  child: Text(tr('未回清单'),
                      style: Theme.of(context).textTheme.titleMedium),
                ),
                IconButton(
                  icon: const Icon(Icons.refresh),
                  tooltip: tr('刷新'),
                  onPressed: _reload,
                ),
                IconButton(
                  key: const Key('fleet-sheet-close-acks'),
                  icon: const Icon(Icons.close),
                  tooltip: tr('关闭'),
                  onPressed: () => Navigator.of(context).pop(),
                ),
              ]),
            ),
            Expanded(
              child: FutureBuilder<List<FleetNamedAck>>(
                future: _future,
                builder: (BuildContext context,
                    AsyncSnapshot<List<FleetNamedAck>> snapshot) {
                  if (snapshot.connectionState == ConnectionState.waiting) {
                    return const Center(child: CircularProgressIndicator());
                  }
                  if (snapshot.hasError) {
                    final Object error = snapshot.error!;
                    final bool forbidden =
                        error is ApiException && error.statusCode == 403;
                    return Center(
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: <Widget>[
                          Text(forbidden ? tr('无权查看未回清单') : tr('未回清单没拉到, 请重试')),
                          const SizedBox(height: AppSpacing.sm),
                          FilledButton(
                            onPressed: _reload,
                            child: Text(tr('重试')),
                          ),
                        ],
                      ),
                    );
                  }
                  final List<FleetNamedAck> rows =
                      snapshot.data ?? const <FleetNamedAck>[];
                  final int shown =
                      _expanded || rows.length <= 100 ? rows.length : 100;
                  return Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      if (widget.expectedCount != null &&
                          widget.expectedCount != rows.length)
                        Padding(
                          padding: const EdgeInsets.symmetric(
                              horizontal: AppSpacing.md),
                          child: Text(
                            trf('清单 {0} 条与计数 {1} 不一致, 以计数为准',
                                <Object?>[rows.length, widget.expectedCount]),
                            style: Theme.of(context).textTheme.bodySmall,
                          ),
                        ),
                      Expanded(
                        child: rows.isEmpty
                            ? Center(child: Text(tr('暂无未回')))
                            : ListView.builder(
                                itemCount: shown,
                                itemBuilder: (BuildContext context, int i) {
                                  final FleetNamedAck r = rows[i];
                                  final List<String> marks = <String>[
                                    if (r.remindedAt != null) tr('已提醒'),
                                    if (r.escalatedAt != null) tr('已升级'),
                                  ];
                                  return ListTile(
                                    key: ValueKey<String>(
                                        'fleet-ack-${r.messageRef}-${r.namedFor}'),
                                    onTap: () => _showAckDetail(context, r),
                                    trailing: (widget.onVoid == null &&
                                            widget.onUrge == null)
                                        ? const Icon(Icons.chevron_right)
                                        : Row(
                                            mainAxisSize: MainAxisSize.min,
                                            children: <Widget>[
                                              if (widget.onUrge != null)
                                                IconButton(
                                                  key: ValueKey<String>(
                                                      'fleet-ack-urge-${r.namedFor}'),
                                                  icon: const Icon(
                                                      Icons.notifications_active_outlined),
                                                  tooltip: tr('催办'),
                                                  onPressed: () =>
                                                      _urge(context, r),
                                                ),
                                              if (widget.onVoid != null)
                                                IconButton(
                                                  key: ValueKey<String>(
                                                      'fleet-ack-void-${r.namedFor}'),
                                                  icon: const Icon(
                                                      Icons.block_outlined),
                                                  tooltip: tr('取消此条'),
                                                  onPressed: () =>
                                                      _void(context, r),
                                                ),
                                            ],
                                          ),
                                    title: Text(trf('{0} 未回', <Object?>[
                                      r.namedFor.isEmpty
                                          ? tr('未知')
                                          : r.namedFor,
                                    ])),
                                    subtitle: Text(
                                      trf('来自 {0} · {1} · {2}{3}', <Object?>[
                                        r.sender.isEmpty ? tr('未知') : r.sender,
                                        r.channel.isEmpty
                                            ? tr('未知渠道')
                                            : r.channel,
                                        r.createdAt == null
                                            ? tr('等待时长未知')
                                            : fleetWaitingText(
                                                r.createdAt!, widget.now),
                                        marks.isEmpty
                                            ? ''
                                            : ' · ${marks.join(' · ')}',
                                      ]),
                                    ),
                                  );
                                },
                              ),
                      ),
                      if (!_expanded && rows.length > 100)
                        Padding(
                          padding: const EdgeInsets.all(AppSpacing.md),
                          child: FilledButton.tonal(
                            style: AppColors.tonalButtonStyle(context),
                            onPressed: () => setState(() => _expanded = true),
                            child: Text(trf('还有 {0} 条, 点开全部',
                                <Object?>[rows.length - 100])),
                          ),
                        ),
                    ],
                  );
                },
              ),
            ),
          ],
        ),
      ),
    );
  }
}
