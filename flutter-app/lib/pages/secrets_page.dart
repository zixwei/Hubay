import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../core/api_client.dart';
import '../core/errors.dart';
import '../core/models.dart';
import '../core/vendor_logos.dart';
import '../theme/app_theme.dart';
import '../widgets/app_top_bar.dart';
import '../widgets/password_field.dart';
import '../core/l10n.dart';
import '../core/app_log.dart';

/// 密钥库管理页 (docs/secret-vault.md): 新增 / 更新值 / 删除 /
/// 授权给哪些 agent。已保存项再次点击显示内容 (#r9bsit): 结构化值
/// 的非密码字段 (服务器/账号/端口等) 回显, 密码字段不回显 --
/// Hub 不把密码发给管理端, 留空保存即保留已存密码, 改账号不用
/// 重填。只有被授权的 agent 能取用原文。
///
/// 例外是页顶「唤醒发信 (SMTP)」: 发信账号以保留名 octopus-wake-smtp
/// (JSON) 存进同一密钥库, 只由 Hub 自己读来发唤醒邮件, 不授权给
/// 任何成员、成员也取不到。不走 .env, 不走外部密钥库。
class SecretsPage extends ConsumerStatefulWidget {
  const SecretsPage({super.key, this.visitGeneration = 0});

  /// 顶层导航 visit 代际 (壳层切回本页时 +1): 保活后切回靠
  /// didUpdateWidget 察觉代际变化静默重拉, 不转圈不丢 State。
  final int visitGeneration;

  @override
  ConsumerState<SecretsPage> createState() => _SecretsPageState();
}

class _SecretsPageState extends ConsumerState<SecretsPage> {
  static const String wakeSmtpSecretName = 'octopus-wake-smtp';

  SecretEntry? get _wakeSmtp {
    for (final SecretEntry secret in _secrets) {
      if (secret.name == wakeSmtpSecretName) return secret;
    }
    return null;
  }

  List<SecretEntry> get _genericSecrets => _secrets
      .where((SecretEntry s) => s.name != wakeSmtpSecretName)
      .toList();

  List<SecretEntry> _secrets = const <SecretEntry>[];
  List<Agent> _agents = const <Agent>[];
  // 回收站 (软删) 列表; 旧 Hub 无此接口时为空, 不挡页面。
  List<SecretEntry> _trash = const <SecretEntry>[];
  // 搜索 / 筛选 / 排序全在前端对已拉列表做, 不发请求。
  final TextEditingController _searchController = TextEditingController();
  String _query = '';
  String _filter = 'all';
  String _sort = 'name';
  // 本次打开页面领到的到期提醒 (到期前 7/3/1 天各一条, 只发一次)。
  List<SecretExpiryReminder> _reminders = const <SecretExpiryReminder>[];
  bool _loading = true;
  String? _error;
  int _loadSeq = 0;
  bool _hasLoaded = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _searchController.dispose();
    super.dispose();
  }

  @override
  void didUpdateWidget(SecretsPage oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.visitGeneration != widget.visitGeneration) {
      unawaited(_load(silent: true));
    }
  }

  Future<void> _load({bool silent = false}) async {
    final int seq = ++_loadSeq;
    if (!silent) {
      setState(() {
        _loading = true;
        _error = null;
      });
    }
    try {
      final ApiClient api = ref.read(apiClientProvider);
      final List<SecretEntry> secrets = await api.listSecrets();
      final List<Agent> agents = await api.listAgents();
      final List<SecretExpiryReminder> reminders =
          await api.fetchSecretExpiryReminders();
      List<SecretEntry> trash = const <SecretEntry>[];
      try {
        final Map<String, dynamic> data =
            await api.get('/secrets/trash/list');
        final Object? raw = data['secrets'];
        if (raw is List) {
          trash = raw
              .whereType<Map<String, dynamic>>()
              .map(SecretEntry.fromJson)
              .toList();
        }
      } catch (_swE, _swSt) {
        logSwallowed('secrets_page.dart', _swE, _swSt);
      }
      if (!mounted || seq != _loadSeq) return;
      setState(() {
        _secrets = secrets;
        _agents = agents;
        _trash = trash;
        if (reminders.isNotEmpty) _reminders = reminders;
        _loading = false;
        _error = null;
        _hasLoaded = true;
      });
    } catch (e) {
      if (!mounted || seq != _loadSeq) return;
      setState(() {
        _loading = false;
        // 静默重拉失败保留旧列表, 不进错误屏。
        if (!silent || !_hasLoaded) {
          _error = e is ApiException ? e.message : tr('密钥库加载失败, 点重试再试。');
        }
      });
    }
  }

  String _agentLabel(String agentId) {
    for (final Agent agent in _agents) {
      if (agent.agentId == agentId) return agent.displayName;
    }
    return agentId;
  }

  String _agentProduct(String agentId) {
    for (final Agent agent in _agents) {
      if (agent.agentId == agentId) return agent.product;
    }
    return '';
  }

  String _formatTime(DateTime? time) {
    if (time == null) return '';
    final DateTime local = time.toLocal();
    String two(int v) => v.toString().padLeft(2, '0');
    return '${local.year}-${two(local.month)}-${two(local.day)} '
        '${two(local.hour)}:${two(local.minute)}';
  }

  void _showError(Object e) {
    if (!mounted) return;
    final String message =
        e is ApiException ? e.message : tr('操作失败, 请稍后重试。');
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(message)));
  }

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    return Scaffold(
      body: Padding(
        padding: PageHeader.pagePadding,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            PageHeader(
              title: tr('密钥库'),
              subtitle: tr('密钥加密存在 Hub 里; 点已保存项看内容, 密码不回显、留空保留。'),
              actions: <Widget>[
                IconButton(
                  tooltip: tr('轮换主密钥'),
                  onPressed: _loading ? null : _confirmRotate,
                  icon: const Icon(Icons.autorenew),
                ),
                IconButton(
                  tooltip: tr('刷新'),
                  onPressed: _loading ? null : () => _load(),
                  icon: const Icon(Icons.refresh),
                ),
                FilledButton.icon(
                  onPressed: _loading ? null : () => _openAddDialog(),
                  icon: const Icon(Icons.add),
                  label: Text(tr('新增密钥')),
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.md),
            Expanded(child: _buildBody(theme)),
          ],
        ),
      ),
    );
  }

  Widget _buildBody(ThemeData theme) {
    if (_loading) {
      return const Center(child: CircularProgressIndicator());
    }
    if (_error != null) {
      return Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            Text(_error!, style: TextStyle(color: theme.colorScheme.error)),
            const SizedBox(height: AppSpacing.sm),
            FilledButton(onPressed: () => _load(), child: Text(tr('重试'))),
          ],
        ),
      );
    }
    final List<SecretEntry> visible = _visibleSecrets;
    return ListView(
      children: <Widget>[
        _buildReminderBanner(theme),
        if (_reminders.isNotEmpty) const SizedBox(height: AppSpacing.md),
        _buildWakeSmtpCard(theme),
        const SizedBox(height: AppSpacing.md),
        if (_genericSecrets.isNotEmpty) ...<Widget>[
          _buildSearchBar(theme),
          const SizedBox(height: AppSpacing.md),
        ],
        if (_genericSecrets.isEmpty)
          SizedBox(
            height: 220,
            child: EmptyState(
              icon: Icons.key_outlined,
              title: tr('还没有密钥'),
              hint: tr('点右上角「新增密钥」, 存好后授权给需要用的成员。'),
            ),
          )
        else if (visible.isEmpty)
          SizedBox(
            height: 160,
            child: EmptyState(
              icon: Icons.search_off_outlined,
              title: tr('没有符合条件的密钥'),
              hint: tr('换个关键词, 或清掉筛选再看。'),
            ),
          )
        else
          for (final SecretEntry secret in visible) ...<Widget>[
            _buildSecretCard(theme, secret),
            const SizedBox(height: AppSpacing.sm),
          ],
        if (_trash.isNotEmpty) ...<Widget>[
          const SizedBox(height: AppSpacing.md),
          _buildTrashSection(theme),
        ],
      ],
    );
  }

  /// 前端搜索 (名字/备注/标签/成员) + 筛选 + 排序, 不发请求。
  List<SecretEntry> get _visibleSecrets {
    final String query = _query.trim().toLowerCase();
    final List<SecretEntry> list = _genericSecrets.where((SecretEntry s) {
      final bool filterOk = switch (_filter) {
        'enabled' => s.enabled,
        'disabled' => !s.enabled,
        'expired' => s.expired,
        'granted' => s.agentIds.isNotEmpty,
        'ungranted' => s.agentIds.isEmpty,
        _ => true,
      };
      if (!filterOk) return false;
      if (query.isEmpty) return true;
      final String haystack = <String>[
        s.name,
        s.note,
        ...s.tags,
        ...s.agentIds,
        for (final String id in s.agentIds) _agentLabel(id),
      ].join(' ').toLowerCase();
      return haystack.contains(query);
    }).toList();
    int byTime(DateTime? a, DateTime? b, {bool desc = false}) {
      if (a == null && b == null) return 0;
      if (a == null) return 1; // 无时间排最后
      if (b == null) return -1;
      return desc ? b.compareTo(a) : a.compareTo(b);
    }

    switch (_sort) {
      case 'updatedDesc':
        list.sort((SecretEntry a, SecretEntry b) =>
            byTime(a.updatedAt, b.updatedAt, desc: true));
      case 'updatedAsc':
        list.sort((SecretEntry a, SecretEntry b) =>
            byTime(a.updatedAt, b.updatedAt));
      case 'expiry':
        list.sort((SecretEntry a, SecretEntry b) =>
            byTime(a.expiresAt, b.expiresAt));
      default:
        list.sort((SecretEntry a, SecretEntry b) =>
            a.name.toLowerCase().compareTo(b.name.toLowerCase()));
    }
    return list;
  }

  Widget _buildSearchBar(ThemeData theme) {
    final List<(String, String)> filters = <(String, String)>[
      ('all', tr('全部')),
      ('enabled', tr('启用中')),
      ('disabled', tr('已停用')),
      ('expired', tr('已过期')),
      ('granted', tr('已授权')),
      ('ungranted', tr('未授权')),
    ];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Row(
          children: <Widget>[
            Expanded(
              child: TextField(
                controller: _searchController,
                onChanged: (String v) => setState(() => _query = v),
                decoration: InputDecoration(
                  labelText: tr('搜索密钥'),
                  hintText: tr('名字、备注、标签或成员'),
                  prefixIcon: const Icon(Icons.search),
                  suffixIcon: _query.isEmpty
                      ? null
                      : IconButton(
                          tooltip: tr('清空搜索'),
                          icon: const Icon(Icons.clear),
                          onPressed: () => setState(() {
                            _query = '';
                            _searchController.clear();
                          }),
                        ),
                ),
              ),
            ),
            const SizedBox(width: AppSpacing.sm),
            DropdownButton<String>(
              value: _sort,
              onChanged: (String? v) =>
                  setState(() => _sort = v ?? 'name'),
              items: <DropdownMenuItem<String>>[
                DropdownMenuItem<String>(
                    value: 'name', child: Text(tr('按名字'))),
                DropdownMenuItem<String>(
                    value: 'updatedDesc', child: Text(tr('最近更新'))),
                DropdownMenuItem<String>(
                    value: 'updatedAsc', child: Text(tr('最早更新'))),
                DropdownMenuItem<String>(
                    value: 'expiry', child: Text(tr('到期优先'))),
              ],
            ),
          ],
        ),
        const SizedBox(height: AppSpacing.sm),
        Wrap(
          spacing: AppSpacing.sm,
          children: <Widget>[
            for (final (String value, String label) in filters)
              ChoiceChip(
                label: Text(label),
                selected: _filter == value,
                onSelected: (_) => setState(() => _filter = value),
              ),
          ],
        ),
      ],
    );
  }

  Widget _buildTrashSection(ThemeData theme) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Row(
          children: <Widget>[
            const Icon(Icons.delete_outline, size: 20),
            const SizedBox(width: AppSpacing.sm),
            Text(trf('回收站 ({0})', <Object?>[_trash.length]),
                style: theme.textTheme.titleMedium),
          ],
        ),
        const SizedBox(height: AppSpacing.xs),
        Text(tr('删掉的密钥先到回收站, 成员取不到; 恢复后授权不变, 彻底删除找不回来。'),
            style: theme.textTheme.bodySmall),
        const SizedBox(height: AppSpacing.sm),
        for (final SecretEntry secret in _trash) ...<Widget>[
          Card(
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(AppRadius.md),
            ),
            child: Padding(
              padding: const EdgeInsets.all(AppSpacing.md),
              child: Row(
                children: <Widget>[
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: <Widget>[
                        Text(secret.name,
                            style: theme.textTheme.titleSmall,
                            overflow: TextOverflow.ellipsis),
                        if (secret.deletedAt != null)
                          Text(
                              trf('删除于 {0}', <Object?>[
                                _formatTime(secret.deletedAt)
                              ]),
                              style: theme.textTheme.bodySmall),
                      ],
                    ),
                  ),
                  TextButton(
                    onPressed: () => _restoreTrash(secret),
                    child: Text(tr('恢复')),
                  ),
                  TextButton(
                    onPressed: () => _confirmPurge(secret),
                    child: Text(tr('彻底删除'),
                        style: TextStyle(color: theme.colorScheme.error)),
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: AppSpacing.sm),
        ],
      ],
    );
  }

  /// 有效期输入解析: 空 = 没填 (null), 合法正整数 1-3650 = 天数,
  /// 其余返回 -1 表示填错了。
  static int? _parseValidityDays(String text) {
    final String trimmed = text.trim();
    if (trimmed.isEmpty) return null;
    final int? days = int.tryParse(trimmed);
    if (days == null || days < 1 || days > 3650) return -1;
    return days;
  }

  String _expiryLabel(SecretEntry secret) {
    // expired first: a malformed stored expires_at parses to null
    // here while the Hub already refuses agent reads, so checking
    // expiresAt first would wrongly say "never expires".
    if (secret.expired) {
      if (secret.expiresAt == null) {
        return tr('已过期, 成员已取不到, 须填新有效期续期 (只更新值不恢复)。');
      }
      return trf('已过期 (到期 {0}), 成员已取不到, 须填新有效期续期 (只更新值不恢复)。',
          <Object?>[_formatTime(secret.expiresAt)]);
    }
    if (secret.expiresAt == null) return tr('永不过期');
    return trf('还剩 {0} 天到期 ({1}), 到期前 7/3/1 天各提醒一次。',
        <Object?>[secret.daysRemaining ?? '', _formatTime(secret.expiresAt)]);
  }

  Widget _buildReminderBanner(ThemeData theme) {
    if (_reminders.isEmpty) return const SizedBox.shrink();
    return Card(
      color: theme.colorScheme.errorContainer,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadius.md),
      ),
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Row(
              children: <Widget>[
                Icon(Icons.schedule,
                    size: 20, color: theme.colorScheme.onErrorContainer),
                const SizedBox(width: AppSpacing.sm),
                Expanded(
                  child: Text(tr('密钥到期提醒'),
                      style: theme.textTheme.titleMedium?.copyWith(
                          color: theme.colorScheme.onErrorContainer)),
                ),
                IconButton(
                  tooltip: tr('知道了'),
                  onPressed: () =>
                      setState(() => _reminders = const <SecretExpiryReminder>[]),
                  icon: const Icon(Icons.close),
                ),
              ],
            ),
            for (final SecretExpiryReminder reminder in _reminders)
              Text(
                trf('{0} 还剩 {1} 天到期 ({2}), 请及时填新有效期续期。',
                    <Object?>[
                      reminder.name,
                      reminder.daysRemaining ?? reminder.thresholdDays,
                      _formatTime(reminder.expiresAt),
                    ]),
                style: theme.textTheme.bodyMedium?.copyWith(
                    color: theme.colorScheme.onErrorContainer),
              ),
          ],
        ),
      ),
    );
  }

  Widget _buildWakeSmtpCard(ThemeData theme) {
    final SecretEntry? smtp = _wakeSmtp;
    return Card(
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadius.md),
      ),
      child: InkWell(
        borderRadius: BorderRadius.circular(AppRadius.md),
        onTap: _openWakeSmtpDialog,
        child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Row(
              children: <Widget>[
                const Icon(Icons.mail_outline, size: 20),
                const SizedBox(width: AppSpacing.sm),
                Expanded(
                  child: Text(tr('唤醒发信 (SMTP)'),
                      style: theme.textTheme.titleMedium),
                ),
                Chip(
                  label: Text(smtp == null ? tr('未配置') : tr('已配置')),
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.sm),
            Text(
              smtp == null
                  ? tr('还没配发信账号, 成员的唤醒邮箱暂时只是登记, 发不出提醒邮件。') +
                      tr('在这里填 SMTP 账号, 加密存在 Hub 密钥库里, 成员取不到。')
                  : tr('发信账号已存在 Hub 密钥库里, Hub 发唤醒邮件时自己读, ') +
                      tr('成员取不到。') +
                      (smtp.updatedAt == null ? '' : trf(' 更新于 {0}。', <Object?>[_formatTime(smtp.updatedAt)])) +
                      tr('点开看已填内容: 服务器、账号等会回显, 密码不回显、') +
                      tr('留空保留, 改账号不用重填密码。'),
              style: theme.textTheme.bodySmall,
            ),
            if (smtp != null && (smtp.expired || smtp.expiresAt != null)) ...<Widget>[
              const SizedBox(height: AppSpacing.xs),
              Text(_expiryLabel(smtp), style: theme.textTheme.bodySmall),
            ],
            const SizedBox(height: AppSpacing.sm),
            Row(
              mainAxisAlignment: MainAxisAlignment.end,
              children: <Widget>[
                if (smtp != null)
                  TextButton(
                    onPressed: () => _confirmDelete(smtp),
                    child: Text(tr('删除'),
                        style: TextStyle(color: theme.colorScheme.error)),
                  ),
                FilledButton(
                  onPressed: _openWakeSmtpDialog,
                  child: Text(smtp == null ? tr('填写发信账号') : tr('更新发信账号')),
                ),
              ],
            ),
          ],
        ),
        ),
      ),
    );
  }

  /// 唤醒 SMTP 详情完整性判据 (#mcmor2 F1-R): structured 为 true,
  /// password_set 是 bool (非 bool/缺失时不知道有没有已存密码,
  /// 不能按「没密码」套账号密码成对校验逼用户清空或重填),
  /// host/from/username 非空字符串, port 可解析且 1-65535,
  /// use_ssl/use_tls 是 bool, hub_url 键存在且是字符串 (可空)。
  /// 任一不满足即视为降级响应, 保存走 detailFailed 省略分支保留
  /// 已存账号密码; 完整详情仍走全量 payload, 主动清空账号密码的
  /// intentional clear 不变。
  static bool _isCompleteWakeSmtpDetail(SecretDetail detail) {
    if (!detail.structured || !detail.passwordSetKnown) return false;
    final Map<String, Object?> fields = detail.fields;
    bool nonEmptyString(String key) {
      final Object? value = fields[key];
      return value is String && value.trim().isNotEmpty;
    }

    if (!nonEmptyString('host') ||
        !nonEmptyString('from') ||
        !nonEmptyString('username')) {
      return false;
    }
    final Object? rawPort = fields['port'];
    final int? port = rawPort is int
        ? rawPort
        : rawPort is String
            ? int.tryParse(rawPort.trim())
            : null;
    if (port == null || port < 1 || port > 65535) return false;
    if (fields['use_ssl'] is! bool || fields['use_tls'] is! bool) {
      return false;
    }
    return fields.containsKey('hub_url') && fields['hub_url'] is String;
  }

  /// SMTP 对话框文本字段回填只认字符串 (#msof8e F2): 非字符串
  /// (int/bool/数组/嵌套对象) 按空处理, 绝不 toString 成垃圾串
  /// 回填 -- 省略分支只省略空字段, 非空垃圾照送会覆盖已存
  /// host/username, hub_url/from 的垃圾还要用户手动清。回填为空
  /// 后降级省略分支自然省略该字段, 已存值保留; host/from 为空
  /// 时校验拦下保存, 用户真填了才送真填的值。
  static String _smtpStringField(SecretDetail? detail, String key) {
    final Object? value = detail?.fields[key];
    return value is String ? value : '';
  }

  /// port 回填只认 int 或可解析字符串且在 1-65535 (#msof8e F2):
  /// bool/double/数组/对象/不可解析/越界一律按未知, 显示默认
  /// 465; 降级时未改动即省略不送, 不覆盖已存端口。
  static String _smtpPortField(SecretDetail? detail) {
    final Object? rawPort = detail?.fields['port'];
    final int? port = rawPort is int
        ? rawPort
        : rawPort is String
            ? int.tryParse(rawPort.trim())
            : null;
    return port != null && port >= 1 && port <= 65535 ? '$port' : '465';
  }

  Future<void> _openWakeSmtpDialog() async {
    // #r9bsit: 已保存过就先拉脱敏详情回填非密码字段。密码永不回填。
    // 拉不到详情 (如云 Hub 还是没有 GET /secrets/{name} 的旧版) 也要
    // 打开编辑, 不能点卡无反应、无法修改。detailFailed 时字段是空白
    // 或默认值, 不是已存值: 保存只送 host/from 与用户真填/真改的
    // 字段, 其余省略不送 -- Hub 的 keep_sensitive_fields merge 对
    // 省略字段保留已存值, 对送来的空非敏感字段却按 intentional
    // clear 清掉, 非空默认值 (port 465 / SSL 开) 也会直接覆盖已存
    // 非默认配置, username='' + 密码空还会连密码一起清。省略是与
    // Hub merge 语义一致的唯一不破坏式写法 (wuse PR #293 F1)。
    SecretDetail? saved;
    bool detailFailed = false;
    if (_wakeSmtp != null) {
      try {
        saved = await ref
            .read(apiClientProvider)
            .getSecretDetail(wakeSmtpSecretName);
      } catch (_swE, _swSt) { logSwallowed('secrets_page.dart', _swE, _swSt);
        detailFailed = true;
      }
      if (!mounted) return;
      // detail 200 不等于字段完整 (#mcmor2 F1-R): 旧 Hub / 降级
      // 响应可能 fields 缺 username、为空 map, 甚至非对象 (fromJson
      // 折成空 map)。不完整就按 detailFailed 降级, 复用下方省略
      // 分支 -- 否则空白账号 + 空密码走全量 payload, 会把已存
      // SMTP 账号密码一起清掉。
      if (saved != null && !_isCompleteWakeSmtpDetail(saved)) {
        detailFailed = true;
      }
    }
    final bool passwordSaved =
        detailFailed || (saved?.passwordSet ?? false);
    // 回填只认类型 (#msof8e F2, 见 _smtpStringField/_smtpPortField):
    // 非字符串文本字段按空、坏 port 按默认 465, 不把垃圾串带进
    // 对话框再照送覆盖已存值。use_ssl/use_tls 的 fieldBool 本就
    // 只认 bool, 非 bool 显示默认值, 降级时未改动即省略不送。
    final TextEditingController host =
        TextEditingController(text: _smtpStringField(saved, 'host'));
    final TextEditingController port =
        TextEditingController(text: _smtpPortField(saved));
    final TextEditingController username =
        TextEditingController(text: _smtpStringField(saved, 'username'));
    final TextEditingController password = TextEditingController();
    final TextEditingController from =
        TextEditingController(text: _smtpStringField(saved, 'from'));
    final TextEditingController hubUrl =
        TextEditingController(text: _smtpStringField(saved, 'hub_url'));
    bool useSsl = saved?.fieldBool('use_ssl', fallback: true) ?? true;
    bool useTls = saved?.fieldBool('use_tls', fallback: true) ?? true;
    // detailFailed 时 port/SSL/STARTTLS 显示的是默认值而非已存值,
    // 只有用户真改过才送, 没改就省略保留已存配置。
    bool portTouched = false;
    bool useSslTouched = false;
    bool useTlsTouched = false;
    String? dialogError;
    bool saving = false;
    await showDialog<void>(
      context: context,
      builder: (BuildContext dialogContext) {
        return StatefulBuilder(
          builder: (BuildContext context, StateSetter setDialogState) {
            Widget field(TextEditingController controller, String label,
                {String? hint,
                bool obscure = false,
                ValueChanged<String>? onChanged}) {
              if (obscure) {
                return PasswordTextField(
                  controller: controller,
                  labelText: label,
                  hintText: hint,
                );
              }
              return TextField(
                controller: controller,
                onChanged: onChanged,
                decoration: InputDecoration(labelText: label, hintText: hint),
              );
            }

            return AlertDialog(
              title: Text(tr('唤醒发信 (SMTP)')),
              content: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(detailFailed
                        ? tr('已保存内容暂时拉不到 (Hub 可能是旧版), 请重填服务器、') +
                            tr('发件人; 账号、密码、Hub 地址留空即保留已存值, ') +
                            tr('端口和 SSL/STARTTLS 没改动也保留已存配置。')
                        : saved == null
                        ? tr('填好后加密存进 Hub 密钥库, 不授权给任何成员。') +
                            tr('Yahoo 邮箱用应用专用密码, 服务器 ') +
                            tr('smtp.mail.yahoo.com, 端口 465, 开 SSL。')
                        : tr('已保存的内容: 服务器、账号等非密码字段已回显, ') +
                            trf('密码不回显{0}。', <Object?>[passwordSaved ? tr(', 留空即保留已存密码, 改账号不用重填') : '']) +
                            tr('不授权给任何成员。')),
                    const SizedBox(height: AppSpacing.sm),
                    field(host, tr('SMTP 服务器'), hint: 'smtp.mail.yahoo.com'),
                    const SizedBox(height: AppSpacing.sm),
                    field(port, tr('端口'),
                        hint: tr('465 (SSL) 或 587 (STARTTLS)'),
                        onChanged: (_) => portTouched = true),
                    const SizedBox(height: AppSpacing.sm),
                    field(username, tr('发信邮箱账号'), hint: 'name@yahoo.com'),
                    const SizedBox(height: AppSpacing.sm),
                    field(password, tr('密码 / 应用专用密码'),
                        hint: passwordSaved ? tr('已设置, 留空不修改') : null,
                        obscure: true),
                    const SizedBox(height: AppSpacing.sm),
                    field(from, tr('发件人邮箱'), hint: tr('通常同发信账号')),
                    const SizedBox(height: AppSpacing.sm),
                    field(hubUrl, tr('Hub 地址 (可选, 写进提醒邮件)'),
                        hint: 'https://...'),
                    SwitchListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      title: Text(tr('SSL 直连 (端口 465)')),
                      value: useSsl,
                      onChanged: (bool v) => setDialogState(() {
                        useSsl = v;
                        useSslTouched = true;
                      }),
                    ),
                    SwitchListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      title: Text(tr('STARTTLS (端口 587, 非 SSL 时)')),
                      value: useTls,
                      onChanged: (bool v) => setDialogState(() {
                        useTls = v;
                        useTlsTouched = true;
                      }),
                    ),
                    if (dialogError != null) ...<Widget>[
                      const SizedBox(height: AppSpacing.sm),
                      Text(dialogError!,
                          style: TextStyle(
                              color: Theme.of(context).colorScheme.error)),
                    ],
                  ],
                ),
              ),
              actions: <Widget>[
                TextButton(
                  onPressed:
                      saving ? null : () => Navigator.of(dialogContext).pop(),
                  child: Text(tr('取消')),
                ),
                FilledButton(
                  onPressed: saving
                      ? null
                      : () async {
                          final int? portValue =
                              int.tryParse(port.text.trim());
                          final String hostValue = host.text.trim();
                          final String fromValue = from.text.trim();
                          final String hubUrlValue = hubUrl.text.trim();
                          // Mirror the Hub rules (validate_email /
                          // validate_webhook_url) so a saved account is
                          // never shown 已配置 while the Hub rejects it
                          // as malformed: dotted domain for the sender,
                          // http(s) + host + no embedded credentials
                          // for the optional Hub URL.
                          final bool fromValid = fromValue.length <= 254 &&
                              RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
                                  .hasMatch(fromValue);
                          final Uri? hubUri = hubUrlValue.isEmpty
                              ? null
                              : Uri.tryParse(hubUrlValue);
                          final bool hubUrlValid = hubUrlValue.isEmpty ||
                              (hubUrlValue.length <= 2048 &&
                                  hubUri != null &&
                                  (hubUri.scheme == 'http' ||
                                      hubUri.scheme == 'https') &&
                                  hubUri.host.isNotEmpty &&
                                  hubUri.userInfo.isEmpty);
                          // detailFailed 时没改的 port 显示默认值、留空
                          // 的账号/密码/Hub 地址都不是已存值: 这些字段
                          // 省略不送保留已存 (见下方 payload), 不校验
                          // port 默认值, 也不套用账号密码成对规则 --
                          // 留空不是清空, 填了哪个就只改哪个。
                          final bool omitPort = detailFailed &&
                              (!portTouched || port.text.trim().isEmpty);
                          String? error;
                          if (hostValue.isEmpty ||
                              hostValue.contains(RegExp(r'\s|@|/'))) {
                            error = tr('SMTP 服务器不合法, 如 smtp.mail.yahoo.com。');
                          } else if (!omitPort &&
                              (portValue == null ||
                                  portValue < 1 ||
                                  portValue > 65535)) {
                            error = tr('端口不合法, 填 465 或 587。');
                          } else if (!fromValid) {
                            error = tr('发件人邮箱不合法, 要带域名, 如 name@yahoo.com。');
                          } else if (!hubUrlValid) {
                            error = tr('Hub 地址不合法, 填 http(s):// 开头、') +
                                tr('不带账号密码的地址, 或留空。');
                          } else if (!detailFailed &&
                              !passwordSaved &&
                              username.text.trim().isEmpty !=
                                  password.text.isEmpty) {
                            // 已存密码时留空=保留, 只改账号不用重填;
                            // 账号清空且密码留空=两个一起清 (#r9bsit)。
                            error = tr('账号和密码要么都填, 要么都留空。');
                          } else if (!detailFailed &&
                              passwordSaved &&
                              username.text.trim().isEmpty &&
                              password.text.isNotEmpty) {
                            error = tr('填了新密码就要填账号; ') +
                                tr('想清掉账号密码就两个都留空。');
                          }
                          if (error != null) {
                            setDialogState(() => dialogError = error);
                            return;
                          }
                          setDialogState(() {
                            saving = true;
                            dialogError = null;
                          });
                          // detailFailed: 只送 host/from 与真填/真改的
                          // 字段。留空的 username/password/hub_url、
                          // 没改的 port/use_ssl/use_tls 一律省略 --
                          // Hub merge 对省略字段保留已存值, 送空或
                          // 默认值则会清账号密码/Hub 地址、覆盖已存
                          // 非默认端口与 SSL 配置 (wuse PR #293 F1)。
                          // 完整详情拉到 (或首次填写) 时照旧送全字段,
                          // intentional clear 语义不变; detail 200
                          // 但字段不完整已在打开时降级 detailFailed。
                          final Map<String, Object?> payload = detailFailed
                              ? <String, Object?>{
                                  'host': hostValue,
                                  if (!omitPort) 'port': portValue,
                                  if (username.text.trim().isNotEmpty)
                                    'username': username.text.trim(),
                                  if (password.text.isNotEmpty)
                                    'password': password.text,
                                  'from': fromValue,
                                  if (useSslTouched) 'use_ssl': useSsl,
                                  if (useTlsTouched) 'use_tls': useTls,
                                  if (hubUrlValue.isNotEmpty)
                                    'hub_url': hubUrlValue,
                                }
                              : <String, Object?>{
                                  'host': hostValue,
                                  'port': portValue,
                                  'username': username.text.trim(),
                                  'password': password.text,
                                  'from': fromValue,
                                  'use_ssl': useSsl,
                                  'use_tls': useTls,
                                  'hub_url': hubUrlValue,
                                };
                          try {
                            await ref.read(apiClientProvider).putSecret(
                                  name: wakeSmtpSecretName,
                                  keepSensitiveFields:
                                      saved != null || detailFailed,
                                  value: jsonEncode(payload),
                                  agentIds: const <String>[],
                                );
                            if (dialogContext.mounted) {
                              Navigator.of(dialogContext).pop();
                            }
                            await _load();
                          } catch (e) {
                            if (!dialogContext.mounted) return;
                            setDialogState(() {
                              saving = false;
                              dialogError = e is ApiException
                                  ? e.message
                                  : tr('保存失败, 请稍后重试。');
                            });
                          }
                        },
                  child: Text(tr('保存到密钥库')),
                ),
              ],
            );
          },
        );
      },
    );
    unawaited(Future<void>.delayed(const Duration(milliseconds: 400), () {
      for (final TextEditingController c in <TextEditingController>[
        host, port, username, password, from, hubUrl,
      ]) {
        c.dispose();
      }
    }));
  }

  Widget _buildSecretCard(ThemeData theme, SecretEntry secret) {
    return Card(
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadius.md),
      ),
      child: InkWell(
        borderRadius: BorderRadius.circular(AppRadius.md),
        // 已保存项再次点击显示内容 (#r9bsit): 非密码字段回显,
        // 密码字段不回显。
        onTap: () => _openUpdateValueDialog(secret),
        child: Padding(
        padding: const EdgeInsets.all(AppSpacing.md),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Row(
              children: <Widget>[
                const Icon(Icons.key_outlined, size: 20),
                const SizedBox(width: AppSpacing.sm),
                Expanded(
                  child: Text(secret.name,
                      style: theme.textTheme.titleMedium,
                      overflow: TextOverflow.ellipsis),
                ),
                if (secret.updatedAt != null)
                  Text(trf('更新于 {0}', <Object?>[_formatTime(secret.updatedAt)]),
                      style: theme.textTheme.bodySmall),
              ],
            ),
            const SizedBox(height: AppSpacing.sm),
            if (secret.agentIds.isEmpty)
              Text(tr('还没授权给任何成员, 谁都取不到。'),
                  style: theme.textTheme.bodySmall)
            else
              Wrap(
                spacing: AppSpacing.sm,
                runSpacing: AppSpacing.xs,
                children: <Widget>[
                  for (final String agentId in secret.agentIds)
                    Chip(
                      label: AgentIdentityRow(
                        name: _grantChipLabel(secret, agentId),
                        product: _agentProduct(agentId),
                        logoSize: 18,
                      ),
                    ),
                ],
              ),
            if (secret.note.isNotEmpty || secret.tags.isNotEmpty) ...<Widget>[
              const SizedBox(height: AppSpacing.sm),
              if (secret.note.isNotEmpty)
                Text(secret.note, style: theme.textTheme.bodySmall),
              if (secret.tags.isNotEmpty)
                Wrap(
                  spacing: AppSpacing.xs,
                  runSpacing: AppSpacing.xs,
                  children: <Widget>[
                    for (final String tag in secret.tags)
                      Chip(
                        label: Text(tag),
                        visualDensity: VisualDensity.compact,
                      ),
                  ],
                ),
            ],
            const SizedBox(height: AppSpacing.sm),
            Row(
              children: <Widget>[
                Icon(
                  secret.expired
                      ? Icons.error_outline
                      : Icons.schedule_outlined,
                  size: 16,
                  color: secret.expired ? theme.colorScheme.error : null,
                ),
                const SizedBox(width: AppSpacing.xs),
                Expanded(
                  child: Text(
                    _expiryLabel(secret),
                    style: theme.textTheme.bodySmall?.copyWith(
                      color:
                          secret.expired ? theme.colorScheme.error : null,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: AppSpacing.xs),
            Text(
              <String>[
                if (!secret.enabled) tr('已停用, 成员取不到'),
                trf('版本 v{0}', <Object?>[secret.version]),
                if (secret.lastAccessedAt != null)
                  trf('最近取用 {0} ({1})', <Object?>[
                    _formatTime(secret.lastAccessedAt),
                    _agentLabel(secret.lastAccessedBy ?? ''),
                  ])
                else
                  tr('还没被取用过'),
              ].join(' · '),
              style: theme.textTheme.bodySmall?.copyWith(
                color: secret.enabled ? null : theme.colorScheme.error,
              ),
            ),
            const SizedBox(height: AppSpacing.sm),
            Wrap(
              alignment: WrapAlignment.end,
              children: <Widget>[
                TextButton(
                  onPressed: () => _openGrantsDialog(secret),
                  child: Text(tr('授权')),
                ),
                TextButton(
                  onPressed: () => _openTempGrantsDialog(secret),
                  child: Text(tr('临时授权')),
                ),
                TextButton(
                  onPressed: () => _openMetadataDialog(secret),
                  child: Text(tr('备注标签')),
                ),
                TextButton(
                  onPressed: () => _toggleEnabled(secret),
                  child: Text(secret.enabled ? tr('停用') : tr('启用')),
                ),
                TextButton(
                  onPressed: () => _openVersionsDialog(secret),
                  child: Text(tr('历史')),
                ),
                TextButton(
                  onPressed: () => _openAuditDialog(secret),
                  child: Text(tr('审计')),
                ),
                TextButton(
                  onPressed: () => _openUpdateValueDialog(secret),
                  child: Text(tr('更新值')),
                ),
                TextButton(
                  onPressed: () => _confirmDelete(secret),
                  child: Text(tr('删除'),
                      style: TextStyle(color: theme.colorScheme.error)),
                ),
              ],
            ),
          ],
        ),
        ),
      ),
    );
  }

  /// 成员勾选列表, 新增与授权两个对话框共用。
  Widget _agentCheckboxes(Set<String> selected, StateSetter setDialogState) {
    if (_agents.isEmpty) {
      return Text(tr('还没有接入的成员, 先在 Agents 页接入, 再回来授权。'));
    }
    final bool allSelected =
        _agents.every((Agent a) => selected.contains(a.agentId));
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        CheckboxListTile(
          dense: true,
          contentPadding: EdgeInsets.zero,
          title: Text(allSelected ? tr('全不选') : tr('全选')),
          value: allSelected,
          onChanged: (bool? checked) {
            setDialogState(() {
              if (checked ?? false) {
                selected.addAll(_agents.map((Agent a) => a.agentId));
              } else {
                selected.clear();
              }
            });
          },
        ),
        const Divider(height: 1),
        for (final Agent agent in _agents)
          CheckboxListTile(
            dense: true,
            contentPadding: EdgeInsets.zero,
            title: AgentIdentityRow(name: agent.displayName, product: agent.product),
            subtitle: agent.status == 'Active'
                ? null
                : Text(trf('状态: {0}', <Object?>[agent.status])),
            value: selected.contains(agent.agentId),
            onChanged: (bool? checked) {
              setDialogState(() {
                if (checked ?? false) {
                  selected.add(agent.agentId);
                } else {
                  selected.remove(agent.agentId);
                }
              });
            },
          ),
      ],
    );
  }

  Future<void> _openAddDialog() async {
    final TextEditingController nameController = TextEditingController();
    final TextEditingController valueController = TextEditingController();
    final TextEditingController validityController = TextEditingController();
    final Set<String> selected = <String>{};
    String? dialogError;
    bool saving = false;
    await showDialog<void>(
      context: context,
      builder: (BuildContext dialogContext) {
        return StatefulBuilder(
          builder: (BuildContext context, StateSetter setDialogState) {
            return AlertDialog(
              title: Text(tr('新增密钥')),
              content: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    TextField(
                      controller: nameController,
                      decoration: InputDecoration(
                        labelText: tr('名字'),
                        hintText: tr('如 groq-api-key'),
                      ),
                    ),
                    const SizedBox(height: AppSpacing.sm),
                    PasswordTextField(
                      controller: valueController,
                      labelText: tr('密钥内容'),
                      hintText: tr('密码字段存好后不回显, 留空保留'),
                    ),
                    const SizedBox(height: AppSpacing.sm),
                    TextField(
                      controller: validityController,
                      keyboardType: TextInputType.number,
                      decoration: InputDecoration(
                        labelText: tr('有效期 (天, 可不填)'),
                        hintText: tr('如 30; 新建不填永不过期, 同名覆盖不填保持原到期时间, 到期前 7/3/1 天各提醒一次'),
                      ),
                    ),
                    const SizedBox(height: AppSpacing.md),
                    Text(tr('授权给哪些成员取用')),
                    _agentCheckboxes(selected, setDialogState),
                    if (dialogError != null) ...<Widget>[
                      const SizedBox(height: AppSpacing.sm),
                      Text(dialogError!,
                          style: TextStyle(
                              color: Theme.of(context).colorScheme.error)),
                    ],
                  ],
                ),
              ),
              actions: <Widget>[
                TextButton(
                  onPressed:
                      saving ? null : () => Navigator.of(dialogContext).pop(),
                  child: Text(tr('取消')),
                ),
                FilledButton(
                  onPressed: saving
                      ? null
                      : () async {
                          final String name = nameController.text.trim();
                          if (!RegExp(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')
                              .hasMatch(name)) {
                            setDialogState(() => dialogError =
                                tr('名字不合法: 用字母或数字开头, 只用字母、数字、点、下划线、连字符 (如 test-key)。'));
                            return;
                          }
                          if (valueController.text.isEmpty) {
                            setDialogState(
                                () => dialogError = tr('密钥内容不能为空。'));
                            return;
                          }
                          final int? validityDays =
                              _parseValidityDays(validityController.text);
                          if (validityDays == -1) {
                            setDialogState(() => dialogError =
                                tr('有效期填 1 到 3650 之间的天数, 或留空永不过期。'));
                            return;
                          }
                          setDialogState(() {
                            saving = true;
                            dialogError = null;
                          });
                          try {
                            await ref.read(apiClientProvider).putSecret(
                                  name: name,
                                  value: valueController.text,
                                  agentIds: selected.toList(),
                                  validityDays: validityDays,
                                  validityTouched: validityDays != null,
                                );
                            if (dialogContext.mounted) {
                              Navigator.of(dialogContext).pop();
                            }
                            await _load();
                          } catch (e) {
                            if (!dialogContext.mounted) return;
                            setDialogState(() {
                              saving = false;
                              dialogError = e is ApiException
                                  ? e.message
                                  : tr('保存失败, 请稍后重试。');
                            });
                          }
                        },
                  child: Text(tr('保存')),
                ),
              ],
            );
          },
        );
      },
    );
    // showDialog 的 Future 在 pop 时就完成, 但退出动画还会重建
    // 对话框里的 TextField; 立即 dispose 会报 used after disposed。
    // 等动画结束再释放 (值也随之清掉)。
    unawaited(Future<void>.delayed(const Duration(milliseconds: 400), () {
      nameController.dispose();
      valueController.dispose();
      validityController.dispose();
    }));
  }

  Future<void> _openUpdateValueDialog(SecretEntry secret) async {
    // #r9bsit: 点击已保存项先拉脱敏详情显示内容 -- 非密码字段回显,
    // 密码字段只有「已设置」标记。拉不到详情 (Hub 旧版) 也打开:
    // 留空保存不发请求保留已存值, 填新值才覆盖, 不会误覆盖。
    SecretDetail? detail;
    try {
      detail = await ref.read(apiClientProvider).getSecretDetail(secret.name);
    } catch (_swE, _swSt) { logSwallowed('secrets_page.dart', _swE, _swSt);
      detail = null;
    }
    if (!mounted) return;
    final TextEditingController valueController = TextEditingController();
    final TextEditingController validityController = TextEditingController();
    bool neverExpires = false;
    String? dialogError;
    bool saving = false;
    await showDialog<void>(
      context: context,
      builder: (BuildContext dialogContext) {
        return StatefulBuilder(
          builder: (BuildContext context, StateSetter setDialogState) {
            return AlertDialog(
              title: Text(secret.name),
              content: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    if (detail == null)
                      Text(tr('已保存内容暂时拉不到 (Hub 可能是旧版); ') +
                          tr('留空保存保留已存值, 填新值才覆盖。')),
                    if (detail != null && detail.fields.isNotEmpty) ...<Widget>[
                      Text(tr('已保存内容 (非密码字段):')),
                      const SizedBox(height: AppSpacing.xs),
                      for (final MapEntry<String, Object?> field
                          in detail.fields.entries)
                        Text('${field.key}: ${field.value}'),
                      const SizedBox(height: AppSpacing.sm),
                    ],
                    if (detail != null &&
                        detail.sensitiveFieldNames.isNotEmpty)
                      Text(tr('密码字段已设置 ') +
                          trf('({0}), 不回显。', <Object?>[detail.sensitiveFieldNames.join(', ')])),
                    if (detail != null && !detail.structured)
                      Text(tr('密钥内容已设置, 属于密码字段, 不回显。')),
                    const SizedBox(height: AppSpacing.sm),
                    Text(tr('写入新值后, 被授权的成员下次取到的就是新值; ') +
                        tr('授权名单不变。留空保存即保留已存值。')),
                    const SizedBox(height: AppSpacing.sm),
                    PasswordTextField(
                      controller: valueController,
                      labelText: tr('新密钥内容'),
                      hintText: tr('已设置, 留空不修改'),
                    ),
                    const SizedBox(height: AppSpacing.sm),
                    Text(_expiryLabel(secret),
                        style: Theme.of(context).textTheme.bodySmall),
                    const SizedBox(height: AppSpacing.xs),
                    TextField(
                      controller: validityController,
                      keyboardType: TextInputType.number,
                      enabled: !neverExpires,
                      decoration: InputDecoration(
                        labelText: tr('新有效期 (天, 可不填)'),
                        hintText: tr('填了从今天重新计时; 不填保持原到期时间'),
                      ),
                    ),
                    CheckboxListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      title: Text(tr('永不过期')),
                      value: neverExpires,
                      onChanged: (bool? checked) {
                        setDialogState(
                            () => neverExpires = checked ?? false);
                      },
                    ),
                    if (dialogError != null) ...<Widget>[
                      const SizedBox(height: AppSpacing.sm),
                      Text(dialogError!,
                          style: TextStyle(
                              color: Theme.of(context).colorScheme.error)),
                    ],
                  ],
                ),
              ),
              actions: <Widget>[
                TextButton(
                  onPressed:
                      saving ? null : () => Navigator.of(dialogContext).pop(),
                  child: Text(tr('取消')),
                ),
                FilledButton(
                  onPressed: saving
                      ? null
                      : () async {
                          final int? validityDays =
                              _parseValidityDays(validityController.text);
                          if (!neverExpires && validityDays == -1) {
                            setDialogState(() => dialogError =
                                tr('有效期填 1 到 3650 之间的天数, 或留空保持不变。'));
                            return;
                          }
                          final bool validityTouched =
                              neverExpires || validityDays != null;
                          if (valueController.text.isEmpty &&
                              !validityTouched) {
                            // 值和有效期都没改 = 保留已存, 不发请求。
                            Navigator.of(dialogContext).pop();
                            return;
                          }
                          setDialogState(() {
                            saving = true;
                            dialogError = null;
                          });
                          try {
                            final ApiClient api =
                                ref.read(apiClientProvider);
                            if (valueController.text.isEmpty) {
                              // 只改有效期, 不用重填密钥值。
                              await api.setSecretExpiry(
                                secret.name,
                                neverExpires ? null : validityDays,
                              );
                            } else {
                              await api.putSecret(
                                name: secret.name,
                                value: valueController.text,
                                validityDays:
                                    neverExpires ? null : validityDays,
                                validityTouched: validityTouched,
                              );
                            }
                            if (dialogContext.mounted) {
                              Navigator.of(dialogContext).pop();
                            }
                            await _load();
                          } catch (e) {
                            if (!dialogContext.mounted) return;
                            setDialogState(() {
                              saving = false;
                              dialogError = e is ApiException
                                  ? e.message
                                  : tr('保存失败, 请稍后重试。');
                            });
                          }
                        },
                  child: Text(tr('保存')),
                ),
              ],
            );
          },
        );
      },
    );
    unawaited(Future<void>.delayed(const Duration(milliseconds: 400), () {
      valueController.dispose();
      validityController.dispose();
    }));
  }

  Future<void> _openGrantsDialog(SecretEntry secret) async {
    final Set<String> selected = secret.agentIds.toSet();
    bool saving = false;
    await showDialog<void>(
      context: context,
      builder: (BuildContext dialogContext) {
        return StatefulBuilder(
          builder: (BuildContext context, StateSetter setDialogState) {
            return AlertDialog(
              title: Text(trf('授权 {0}', <Object?>[secret.name])),
              content: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(tr('勾选的成员能取用这条密钥; 取消勾选立即收回。')),
                    const SizedBox(height: AppSpacing.sm),
                    _agentCheckboxes(selected, setDialogState),
                  ],
                ),
              ),
              actions: <Widget>[
                TextButton(
                  onPressed:
                      saving ? null : () => Navigator.of(dialogContext).pop(),
                  child: Text(tr('取消')),
                ),
                FilledButton(
                  onPressed: saving
                      ? null
                      : () async {
                          setDialogState(() => saving = true);
                          try {
                            await ref
                                .read(apiClientProvider)
                                .setSecretGrants(
                                    secret.name, selected.toList());
                            if (dialogContext.mounted) {
                              Navigator.of(dialogContext).pop();
                            }
                            await _load();
                          } catch (e) {
                            setDialogState(() => saving = false);
                            _showError(e);
                          }
                        },
                  child: Text(tr('保存')),
                ),
              ],
            );
          },
        );
      },
    );
  }

  String _enc(String name) => Uri.encodeComponent(name);

  String _grantChipLabel(SecretEntry secret, String agentId) {
    for (final SecretGrant grant in secret.grants) {
      if (grant.agentId != agentId || grant.expiresAt == null) continue;
      if (grant.expired) {
        return trf('{0} (临时授权已到期)', <Object?>[_agentLabel(agentId)]);
      }
      return trf('{0} (临时至 {1})',
          <Object?>[_agentLabel(agentId), _formatTime(grant.expiresAt)]);
    }
    return _agentLabel(agentId);
  }

  void _showMessage(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(message)));
  }

  /// 轮换主密钥入口: Hub 把全部密钥 (含回收站与历史版本) 用当前
  /// 主密钥重新加密。换主密钥前先在 Hub 配置新旧密钥, 再点这里。
  Future<void> _confirmRotate() async {
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext dialogContext) {
        return AlertDialog(
          title: Text(tr('轮换主密钥?')),
          content: Text(tr('Hub 会把全部密钥 (含回收站和历史版本) 用当前主密钥重新加密。') +
              tr('换了主密钥时, 先确认 Hub 已配置新密钥和旧密钥, 再轮换; ') +
              tr('轮换后旧密钥即可移除。')),
          actions: <Widget>[
            TextButton(
              onPressed: () => Navigator.of(dialogContext).pop(false),
              child: Text(tr('取消')),
            ),
            FilledButton(
              onPressed: () => Navigator.of(dialogContext).pop(true),
              child: Text(tr('开始轮换')),
            ),
          ],
        );
      },
    );
    if (confirmed != true) return;
    try {
      final Map<String, dynamic> result = await ref
          .read(apiClientProvider)
          .post('/secrets/rotate', data: <String, dynamic>{});
      final Object? failed = result['failed'];
      _showMessage(trf('轮换完成: {0} 条, 历史版本 {1} 条, 失败 {2} 条。',
          <Object?>[
            result['rotated'] ?? 0,
            result['versions_rotated'] ?? 0,
            failed is List ? failed.length : 0,
          ]));
      await _load();
    } catch (e) {
      _showError(e);
    }
  }

  Future<void> _toggleEnabled(SecretEntry secret) async {
    try {
      await ref.read(apiClientProvider).patch(
        '/secrets/${_enc(secret.name)}/enabled',
        data: <String, dynamic>{'enabled': !secret.enabled},
      );
      _showMessage(secret.enabled
          ? trf('已停用 {0}, 成员取不到了。', <Object?>[secret.name])
          : trf('已启用 {0}。', <Object?>[secret.name]));
      await _load();
    } catch (e) {
      _showError(e);
    }
  }

  Future<void> _openMetadataDialog(SecretEntry secret) async {
    final TextEditingController noteController =
        TextEditingController(text: secret.note);
    final TextEditingController tagsController =
        TextEditingController(text: secret.tags.join(', '));
    bool saving = false;
    String? dialogError;
    await showDialog<void>(
      context: context,
      builder: (BuildContext dialogContext) {
        return StatefulBuilder(
          builder: (BuildContext context, StateSetter setDialogState) {
            return AlertDialog(
              title: Text(trf('备注标签 {0}', <Object?>[secret.name])),
              content: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    TextField(
                      controller: noteController,
                      maxLines: 3,
                      decoration: InputDecoration(labelText: tr('备注')),
                    ),
                    const SizedBox(height: AppSpacing.sm),
                    TextField(
                      controller: tagsController,
                      decoration: InputDecoration(
                        labelText: tr('标签'),
                        hintText: tr('用逗号分隔, 如 ai, prod'),
                      ),
                    ),
                    if (dialogError != null) ...<Widget>[
                      const SizedBox(height: AppSpacing.sm),
                      Text(dialogError!,
                          style: TextStyle(
                              color: Theme.of(context).colorScheme.error)),
                    ],
                  ],
                ),
              ),
              actions: <Widget>[
                TextButton(
                  onPressed:
                      saving ? null : () => Navigator.of(dialogContext).pop(),
                  child: Text(tr('取消')),
                ),
                FilledButton(
                  onPressed: saving
                      ? null
                      : () async {
                          final List<String> tags = tagsController.text
                              .split(RegExp(r'[,，、]'))
                              .map((String t) => t.trim())
                              .where((String t) => t.isNotEmpty)
                              .toList();
                          setDialogState(() {
                            saving = true;
                            dialogError = null;
                          });
                          try {
                            await ref.read(apiClientProvider).patch(
                              '/secrets/${_enc(secret.name)}/metadata',
                              data: <String, dynamic>{
                                'note': noteController.text,
                                'tags': tags,
                              },
                            );
                            if (dialogContext.mounted) {
                              Navigator.of(dialogContext).pop();
                            }
                            await _load();
                          } catch (e) {
                            if (!dialogContext.mounted) return;
                            setDialogState(() {
                              saving = false;
                              dialogError = e is ApiException
                                  ? e.message
                                  : tr('保存失败, 请稍后重试。');
                            });
                          }
                        },
                  child: Text(tr('保存')),
                ),
              ],
            );
          },
        );
      },
    );
    unawaited(Future<void>.delayed(const Duration(milliseconds: 400), () {
      noteController.dispose();
      tagsController.dispose();
    }));
  }

  /// 单成员临时授权: 给某个成员限时取用, 到期自动失效; 也可把
  /// 已有授权改成临时/永久, 或单独收回某个成员。
  Future<void> _openTempGrantsDialog(SecretEntry secret) async {
    SecretEntry current = secret;
    String? selectedAgent =
        _agents.isEmpty ? null : _agents.first.agentId;
    final TextEditingController hoursController = TextEditingController();
    bool saving = false;
    String? dialogError;
    await showDialog<void>(
      context: context,
      builder: (BuildContext dialogContext) {
        return StatefulBuilder(
          builder: (BuildContext context, StateSetter setDialogState) {
            Future<void> run(Future<Map<String, dynamic>> Function() op) async {
              setDialogState(() {
                saving = true;
                dialogError = null;
              });
              try {
                final Map<String, dynamic> data = await op();
                if (!dialogContext.mounted) return;
                setDialogState(() {
                  current = SecretEntry.fromJson(data);
                  saving = false;
                });
              } catch (e) {
                if (!dialogContext.mounted) return;
                setDialogState(() {
                  saving = false;
                  dialogError =
                      e is ApiException ? e.message : tr('操作失败, 请稍后重试。');
                });
              }
            }

            return AlertDialog(
              title: Text(trf('临时授权 {0}', <Object?>[secret.name])),
              content: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(tr('临时授权到期后, 该成员自动取不到; 不填时长为永久授权。')),
                    const SizedBox(height: AppSpacing.sm),
                    if (current.grants.isEmpty)
                      Text(tr('还没授权给任何成员, 谁都取不到。'))
                    else
                      for (final SecretGrant grant in current.grants)
                        Row(
                          children: <Widget>[
                            Expanded(
                              child: Text(
                                grant.expiresAt == null
                                    ? trf('{0} · 永久', <Object?>[
                                        _agentLabel(grant.agentId)
                                      ])
                                    : grant.expired
                                        ? trf('{0} · 临时授权已到期 ({1})',
                                            <Object?>[
                                              _agentLabel(grant.agentId),
                                              _formatTime(grant.expiresAt),
                                            ])
                                        : trf('{0} · 临时至 {1}', <Object?>[
                                            _agentLabel(grant.agentId),
                                            _formatTime(grant.expiresAt),
                                          ]),
                              ),
                            ),
                            IconButton(
                              tooltip: tr('收回授权'),
                              onPressed: saving
                                  ? null
                                  : () => run(() => ref
                                      .read(apiClientProvider)
                                      .delete(
                                          '/secrets/${_enc(secret.name)}/grants/${_enc(grant.agentId)}')),
                              icon: const Icon(Icons.person_remove_outlined),
                            ),
                          ],
                        ),
                    const Divider(),
                    if (_agents.isEmpty)
                      Text(tr('还没有接入的成员, 先在 Agents 页接入, 再回来授权。'))
                    else ...<Widget>[
                      DropdownButton<String>(
                        value: selectedAgent,
                        isExpanded: true,
                        onChanged: (String? v) =>
                            setDialogState(() => selectedAgent = v),
                        items: <DropdownMenuItem<String>>[
                          for (final Agent agent in _agents)
                            DropdownMenuItem<String>(
                              value: agent.agentId,
                              child: Text(agent.displayName),
                            ),
                        ],
                      ),
                      const SizedBox(height: AppSpacing.sm),
                      TextField(
                        controller: hoursController,
                        keyboardType: TextInputType.number,
                        decoration: InputDecoration(
                          labelText: tr('授权时长 (小时, 可不填)'),
                          hintText: tr('如 24; 不填为永久授权'),
                        ),
                      ),
                    ],
                    if (dialogError != null) ...<Widget>[
                      const SizedBox(height: AppSpacing.sm),
                      Text(dialogError!,
                          style: TextStyle(
                              color: Theme.of(context).colorScheme.error)),
                    ],
                  ],
                ),
              ),
              actions: <Widget>[
                TextButton(
                  onPressed:
                      saving ? null : () => Navigator.of(dialogContext).pop(),
                  child: Text(tr('关闭')),
                ),
                FilledButton(
                  onPressed: saving || selectedAgent == null
                      ? null
                      : () {
                          final String text = hoursController.text.trim();
                          final int? hours =
                              text.isEmpty ? null : int.tryParse(text);
                          if (text.isNotEmpty &&
                              (hours == null || hours < 1)) {
                            setDialogState(() => dialogError =
                                tr('授权时长填正整数小时, 或留空为永久授权。'));
                            return;
                          }
                          final String agentId = selectedAgent!;
                          run(() => ref.read(apiClientProvider).put(
                                '/secrets/${_enc(secret.name)}/grants/${_enc(agentId)}',
                                data: <String, dynamic>{
                                  'expires_at': hours == null
                                      ? null
                                      : DateTime.now()
                                          .toUtc()
                                          .add(Duration(hours: hours))
                                          .toIso8601String(),
                                },
                              ));
                        },
                  child: Text(tr('授权')),
                ),
              ],
            );
          },
        );
      },
    );
    unawaited(Future<void>.delayed(
        const Duration(milliseconds: 400), hoursController.dispose));
    await _load(silent: true);
  }

  Future<void> _openVersionsDialog(SecretEntry secret) async {
    List<SecretVersion> versions = const <SecretVersion>[];
    try {
      final Map<String, dynamic> data = await ref
          .read(apiClientProvider)
          .get('/secrets/${_enc(secret.name)}/versions');
      final Object? raw = data['versions'];
      if (raw is List) {
        versions = raw
            .whereType<Map<String, dynamic>>()
            .map(SecretVersion.fromJson)
            .toList();
      }
    } catch (e) {
      _showError(e);
      return;
    }
    if (!mounted) return;
    await showDialog<void>(
      context: context,
      builder: (BuildContext dialogContext) {
        return AlertDialog(
          title: Text(trf('版本历史 {0}', <Object?>[secret.name])),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(tr('每次更新值都会留一版历史; 回滚会把旧值恢复为新版本, 当前值也留档, 可再回滚回来。')),
                const SizedBox(height: AppSpacing.sm),
                for (final SecretVersion version in versions)
                  Row(
                    children: <Widget>[
                      Expanded(
                        child: Text(
                          version.current
                              ? trf('v{0} · 当前 · {1}', <Object?>[
                                  version.version,
                                  _formatTime(version.createdAt),
                                ])
                              : trf('v{0} · {1}', <Object?>[
                                  version.version,
                                  _formatTime(version.createdAt),
                                ]),
                        ),
                      ),
                      if (!version.current)
                        TextButton(
                          onPressed: () async {
                            Navigator.of(dialogContext).pop();
                            await _confirmRollback(secret, version);
                          },
                          child: Text(tr('回滚到此版')),
                        ),
                    ],
                  ),
              ],
            ),
          ),
          actions: <Widget>[
            TextButton(
              onPressed: () => Navigator.of(dialogContext).pop(),
              child: Text(tr('关闭')),
            ),
          ],
        );
      },
    );
  }

  Future<void> _confirmRollback(
      SecretEntry secret, SecretVersion version) async {
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext dialogContext) {
        return AlertDialog(
          title: Text(trf('回滚 {0} 到 v{1}?',
              <Object?>[secret.name, version.version])),
          content: Text(tr('被授权的成员下次取到的就是这一版的值; 授权名单不变。')),
          actions: <Widget>[
            TextButton(
              onPressed: () => Navigator.of(dialogContext).pop(false),
              child: Text(tr('取消')),
            ),
            FilledButton(
              onPressed: () => Navigator.of(dialogContext).pop(true),
              child: Text(tr('回滚')),
            ),
          ],
        );
      },
    );
    if (confirmed != true) return;
    try {
      await ref.read(apiClientProvider).post(
            '/secrets/${_enc(secret.name)}/versions/${version.version}/rollback',
            data: <String, dynamic>{},
          );
      _showMessage(trf('已回滚 {0} 到 v{1} 的值。',
          <Object?>[secret.name, version.version]));
      await _load();
    } catch (e) {
      _showError(e);
    }
  }

  String _auditActionLabel(String action) {
    return switch (action) {
      'secret.create' => tr('创建'),
      'secret.update' => tr('更新值'),
      'secret.access' => tr('成员取用'),
      'secret.detail_view' => tr('查看详情'),
      'secret.grants' => tr('授权变更'),
      'secret.expiry' => tr('有效期变更'),
      'secret.metadata' => tr('备注标签变更'),
      'secret.enabled' => tr('启用'),
      'secret.disabled' => tr('停用'),
      'secret.rollback' => tr('版本回滚'),
      'secret.delete' => tr('移入回收站'),
      'secret.restore' => tr('从回收站恢复'),
      'secret.purge' => tr('彻底删除'),
      'secret.rotate' => tr('主密钥轮换'),
      _ => action,
    };
  }

  Future<void> _openAuditDialog(SecretEntry secret) async {
    Map<String, dynamic> data;
    try {
      data = await ref
          .read(apiClientProvider)
          .get('/secrets/${_enc(secret.name)}/audit');
    } catch (e) {
      _showError(e);
      return;
    }
    if (!mounted) return;
    final Object? raw = data['entries'];
    final List<SecretAuditEntry> entries = raw is List
        ? raw
            .whereType<Map<String, dynamic>>()
            .map(SecretAuditEntry.fromJson)
            .toList()
        : const <SecretAuditEntry>[];
    final DateTime? lastAccessedAt =
        DateTime.tryParse('${data['last_accessed_at'] ?? ''}');
    final Object? lastBy = data['last_accessed_by'];
    await showDialog<void>(
      context: context,
      builder: (BuildContext dialogContext) {
        return AlertDialog(
          title: Text(trf('审计 {0}', <Object?>[secret.name])),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(lastAccessedAt == null
                    ? tr('还没被取用过')
                    : trf('最近取用 {0} ({1}), 共取用 {2} 次', <Object?>[
                        _formatTime(lastAccessedAt),
                        _agentLabel(lastBy is String ? lastBy : ''),
                        data['access_count'] ?? 0,
                      ])),
                const SizedBox(height: AppSpacing.sm),
                if (entries.isEmpty)
                  Text(tr('暂无审计记录'))
                else
                  for (final SecretAuditEntry entry in entries)
                    Text(
                      <String>[
                        _formatTime(entry.createdAt),
                        _auditActionLabel(entry.action),
                        if (entry.agentId != null)
                          _agentLabel(entry.agentId!),
                      ].join(' · '),
                    ),
              ],
            ),
          ),
          actions: <Widget>[
            TextButton(
              onPressed: () => Navigator.of(dialogContext).pop(),
              child: Text(tr('关闭')),
            ),
          ],
        );
      },
    );
  }

  Future<void> _restoreTrash(SecretEntry secret) async {
    try {
      await ref.read(apiClientProvider).post(
            '/secrets/${_enc(secret.name)}/restore',
            data: <String, dynamic>{},
          );
      _showMessage(trf('已恢复 {0}。', <Object?>[secret.name]));
      await _load();
    } catch (e) {
      _showError(e);
    }
  }

  Future<void> _confirmPurge(SecretEntry secret) async {
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext dialogContext) {
        return AlertDialog(
          title: Text(trf('彻底删除 {0}?', <Object?>[secret.name])),
          content: Text(tr('连同授权和历史版本一起删掉, 找不回来。')),
          actions: <Widget>[
            TextButton(
              onPressed: () => Navigator.of(dialogContext).pop(false),
              child: Text(tr('取消')),
            ),
            FilledButton(
              onPressed: () => Navigator.of(dialogContext).pop(true),
              child: Text(tr('彻底删除')),
            ),
          ],
        );
      },
    );
    if (confirmed != true) return;
    try {
      await ref
          .read(apiClientProvider)
          .delete('/secrets/${_enc(secret.name)}/purge');
      await _load();
    } catch (e) {
      _showError(e);
    }
  }

  Future<void> _confirmDelete(SecretEntry secret) async {
    final bool? confirmed = await showDialog<bool>(
      context: context,
      builder: (BuildContext dialogContext) {
        return AlertDialog(
          title: Text(trf('删除 {0}?', <Object?>[secret.name])),
          content: Text(tr('删掉后先进入回收站, 成员取不到; 可在回收站恢复或彻底删除。')),
          actions: <Widget>[
            TextButton(
              onPressed: () => Navigator.of(dialogContext).pop(false),
              child: Text(tr('取消')),
            ),
            FilledButton(
              onPressed: () => Navigator.of(dialogContext).pop(true),
              child: Text(tr('删除')),
            ),
          ],
        );
      },
    );
    if (confirmed != true) return;
    try {
      await ref.read(apiClientProvider).deleteSecret(secret.name);
      await _load();
    } catch (e) {
      _showError(e);
    }
  }
}
