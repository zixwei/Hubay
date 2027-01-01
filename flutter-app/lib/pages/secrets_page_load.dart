part of 'secrets_page.dart';

mixin _SecretsPageLoadMixin on _SecretsPageStateCore {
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
      if (!mounted || seq != _loadSeq) return;
      setState(() {
        _secrets = secrets;
        _agents = agents;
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

  /// 到期状态一行: 已过期 (Hub 判定, 或到期时刻已过) 明说成员
  /// 取不到、须填新有效期续期; expires_at 解析不出时用无日期版,
  /// 绝不误报「永不过期」。未过期有到期时刻报剩余天数 (Hub 给的
  /// days_remaining 优先, 缺失时本地按到期时刻向上取整); 无到期
  /// 时刻才是永不过期。
  String _expiryLabel(SecretEntry secret) {
    final DateTime? expiresAt = secret.expiresAt;
    if (secret.expired ||
        (expiresAt != null && !expiresAt.isAfter(DateTime.now()))) {
      return expiresAt == null
          ? tr('已过期, 成员已取不到, 须填新有效期续期 (只更新值不恢复)。')
          : trf('已过期 (到期 {0}), 成员已取不到, 须填新有效期续期 (只更新值不恢复)。',
              <Object?>[formatLocalDateTime(expiresAt)]);
    }
    if (expiresAt == null) return tr('永不过期');
    final int days = secret.daysRemaining ??
        (expiresAt.difference(DateTime.now()).inMinutes / (60 * 24)).ceil();
    return trf('还剩 {0} 天到期 ({1}), 到期前 7/3/1 天各提醒一次。',
        <Object?>[days, formatLocalDateTime(expiresAt)]);
  }

  /// 有效期输入解析: 留空返回 null (新建=永不过期, 更新=保持
  /// 原到期时间, 由调用方按场景解释); 1 到 3650 的整数原样
  /// 返回; 非数字/小数/越界返回 -1 哨兵, 调用方据此报错不保存。
  int? _parseValidityDays(String text) {
    final String trimmed = text.trim();
    if (trimmed.isEmpty) return null;
    final int? days = int.tryParse(trimmed);
    if (days == null || days < 1 || days > 3650) return -1;
    return days;
  }

  void _showError(Object e) {
    if (!mounted) return;
    final String message =
        e is ApiException ? e.message : tr('操作失败, 请稍后重试。');
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(message)));
  }
}
