part of 'secrets_page.dart';

mixin _SecretsPageSmtpCardMixin on _SecretsPageStateCore {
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
                      (smtp.updatedAt == null ? '' : trf(' 更新于 {0}。', <Object?>[formatLocalDateTime(smtp.updatedAt)])) +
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
}
