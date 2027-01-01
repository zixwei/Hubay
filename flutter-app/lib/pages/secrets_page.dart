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
import '../widgets/content_column.dart';
import '../widgets/password_field.dart';
import '../core/l10n.dart';
import '../core/app_log.dart';
import '../core/time_format.dart';

part 'secrets_page_load.dart';
part 'secrets_page_body.dart';
part 'secrets_page_smtp_card.dart';
part 'secrets_page_smtp_dialog.dart';
part 'secrets_page_card.dart';
part 'secrets_page_dialogs.dart';
part 'secrets_page_grants_actions.dart';
part 'secrets_page_temp_grants.dart';
part 'secrets_page_audit.dart';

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

/// secrets_page 拆分 (2026-12-31): 状态字段与生命周期/build 留门面类,
/// 方法按域逐字搬进 part mixin; core 抽象声明字段与跨域方法,
/// 公开 API 与行为不变。
abstract class _SecretsPageStateCore extends ConsumerState<SecretsPage> {
  static const String wakeSmtpSecretName = 'octopus-wake-smtp';
  SecretEntry? get _wakeSmtp; // ignore: unused_element
  List<SecretEntry> get _genericSecrets; // ignore: unused_element
  List<SecretEntry> get _visibleSecrets; // ignore: unused_element
  List<SecretEntry> get _secrets; // ignore: unused_element
  set _secrets(List<SecretEntry> value); // ignore: unused_element
  List<Agent> get _agents; // ignore: unused_element
  set _agents(List<Agent> value); // ignore: unused_element
  TextEditingController get _searchController; // ignore: unused_element
  String get _query; // ignore: unused_element
  set _query(String value); // ignore: unused_element
  String get _filter; // ignore: unused_element
  set _filter(String value); // ignore: unused_element
  String get _sort; // ignore: unused_element
  set _sort(String value); // ignore: unused_element
  List<SecretExpiryReminder> get _reminders; // ignore: unused_element
  set _reminders(List<SecretExpiryReminder> value); // ignore: unused_element
  bool get _loading; // ignore: unused_element
  set _loading(bool value); // ignore: unused_element
  String? get _error; // ignore: unused_element
  set _error(String? value); // ignore: unused_element
  int get _loadSeq; // ignore: unused_element
  set _loadSeq(int value); // ignore: unused_element
  bool get _hasLoaded; // ignore: unused_element
  set _hasLoaded(bool value); // ignore: unused_element
  Future<void> _load({bool silent = false}); // ignore: unused_element
  String _agentLabel(String agentId); // ignore: unused_element
  String _agentProduct(String agentId); // ignore: unused_element
  String _expiryLabel(SecretEntry secret); // ignore: unused_element
  int? _parseValidityDays(String text); // ignore: unused_element
  void _showError(Object e); // ignore: unused_element
  Widget _buildBody(ThemeData theme); // ignore: unused_element
  Widget _buildSearchBar(ThemeData theme); // ignore: unused_element
  Widget _buildReminderBanner(ThemeData theme); // ignore: unused_element
  Widget _buildWakeSmtpCard(ThemeData theme); // ignore: unused_element
  Future<void> _openWakeSmtpDialog(); // ignore: unused_element
  Widget _buildSecretCard(ThemeData theme, SecretEntry secret); // ignore: unused_element
  Widget _agentCheckboxes(Set<String> selected, StateSetter setDialogState); // ignore: unused_element
  Future<void> _openAddDialog(); // ignore: unused_element
  Future<void> _openUpdateValueDialog(SecretEntry secret); // ignore: unused_element
  Future<void> _openGrantsDialog(SecretEntry secret); // ignore: unused_element
  String _enc(String name); // ignore: unused_element
  String _grantChipLabel(SecretEntry secret, String agentId); // ignore: unused_element
  void _showMessage(String message); // ignore: unused_element
  Future<void> _confirmRotate(); // ignore: unused_element
  Future<void> _toggleEnabled(SecretEntry secret); // ignore: unused_element
  Future<void> _openMetadataDialog(SecretEntry secret); // ignore: unused_element
  Future<void> _openTempGrantsDialog(SecretEntry secret); // ignore: unused_element
  String _auditActionLabel(String action); // ignore: unused_element
  Future<void> _openAuditDialog(SecretEntry secret); // ignore: unused_element
  Future<void> _openRenameDialog(SecretEntry secret); // ignore: unused_element
  Future<void> _confirmDelete(SecretEntry secret); // ignore: unused_element
}

class _SecretsPageState extends _SecretsPageStateCore
    with _SecretsPageLoadMixin, _SecretsPageBodyMixin, _SecretsPageSmtpCardMixin, _SecretsPageSmtpDialogMixin, _SecretsPageCardMixin, _SecretsPageDialogsMixin, _SecretsPageGrantsActionsMixin, _SecretsPageTempGrantsMixin, _SecretsPageAuditMixin {
  SecretEntry? get _wakeSmtp {
    for (final SecretEntry secret in _secrets) {
      if (secret.name == _SecretsPageStateCore.wakeSmtpSecretName) return secret;
    }
    return null;
  }

  List<SecretEntry> get _genericSecrets => _secrets
      .where((SecretEntry s) => s.name != _SecretsPageStateCore.wakeSmtpSecretName)
      .toList();

  List<SecretEntry> _secrets = const <SecretEntry>[];
  List<Agent> _agents = const <Agent>[];
  // 回收站 (软删) 列表; 旧 Hub 无此接口时为空, 不挡页面。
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

  @override
  Widget build(BuildContext context) {
    final ThemeData theme = Theme.of(context);
    return Scaffold(
      body: ContentColumn(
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
}
