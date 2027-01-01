part of 'secrets_page.dart';

mixin _SecretsPageSmtpDialogMixin on _SecretsPageStateCore {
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
            .getSecretDetail(_SecretsPageStateCore.wakeSmtpSecretName);
      } catch (_swE, _swSt) { logSwallowed('secrets_page.dart', _swE, _swSt);
        detailFailed = true;
      }
      if (!mounted) return;
      // detail 200 不等于字段完整 (#mcmor2 F1-R): 旧 Hub / 降级
      // 响应可能 fields 缺 username、为空 map, 甚至非对象 (fromJson
      // 折成空 map)。不完整就按 detailFailed 降级, 复用下方省略
      // 分支 -- 否则空白账号 + 空密码走全量 payload, 会把已存
      // SMTP 账号密码一起清掉。
      if (saved != null && !_SecretsPageSmtpCardMixin._isCompleteWakeSmtpDetail(saved)) {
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
        TextEditingController(text: _SecretsPageSmtpCardMixin._smtpStringField(saved, 'host'));
    final TextEditingController port =
        TextEditingController(text: _SecretsPageSmtpCardMixin._smtpPortField(saved));
    final TextEditingController username =
        TextEditingController(text: _SecretsPageSmtpCardMixin._smtpStringField(saved, 'username'));
    final TextEditingController password = TextEditingController();
    final TextEditingController from =
        TextEditingController(text: _SecretsPageSmtpCardMixin._smtpStringField(saved, 'from'));
    final TextEditingController hubUrl =
        TextEditingController(text: _SecretsPageSmtpCardMixin._smtpStringField(saved, 'hub_url'));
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
                                  name: _SecretsPageStateCore.wakeSmtpSecretName,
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
}
