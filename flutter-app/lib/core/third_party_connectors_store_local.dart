part of 'third_party_connectors.dart';

String _keyKey(String id) => 'third_party_connector.$id.key';

String _labelKey(String id) => 'third_party_connector.$id.label';

String _atKey(String id) => 'third_party_connector.$id.connected_at';

String _urlKey(String id) => 'third_party_connector.$id.base_url';

String _accountsKey(String id) => 'third_party_connector.$id.accounts';

String _accountKeyKey(String id, String accountId) =>
    'third_party_connector.$id.account.$accountId.key';

/// 旧条目无 identities 时的身份回填派生: YouTube 旧一键条目
/// label 是邮箱 (当时即身份), 派生 email 身份供下次校验合并
/// 回填频道 id; 旧粘贴条目 label 是频道名, 非身份, 不派生
/// (宁重复勿误覆盖)。派生走同一规范化层校验邮箱形状。
List<String> _withDerivedIdentity(
  ThirdPartyConnectorDef def,
  String? label,
  List<String> identities,
) {
  if (identities.isNotEmpty || def.id != 'youtube') return identities;
  final String clean = (label ?? '').trim().toLowerCase();
  if (clean.isEmpty) return identities;
  return cleanThirdPartyIdentities(<String>['email:$clean']);
}

String _accountKeyPrefix(String id) =>
    'third_party_connector.$id.account.';

mixin _ThirdPartyStoreLocal on _ThirdPartyConnectorStoreCore {
  // 旧单账号存储键 (只在断开/清理时删, 不再读/迁移)。

  // 多账号存储: 索引 JSON + 每账号一把密钥。

  @override
  Future<List<ThirdPartyAccount>> _readAccounts(
    ThirdPartyConnectorDef def,
  ) async {
    final String? raw = await _secrets.read(_accountsKey(def.id));
    if (raw != null && raw.trim().isNotEmpty) {
      try {
        final Object? decoded = jsonDecode(raw);
        if (decoded is List) {
          return decoded
              .whereType<Map>()
              .map((Map<dynamic, dynamic> m) {
                String? text(String k) {
                  final Object? v = m[k];
                  return v is String && v.trim().isNotEmpty ? v.trim() : null;
                }

                final String? label = cleanThirdPartyLabel(text('label'));
                return ThirdPartyAccount(
                  accountId: text('id') ?? '',
                  accountLabel: label,
                  // 未合入的第 5 批旧构建把身份存在 identity
                  // 键下, 但 Replicate/HF 存的是展示值: 回退只
                  // 认带家族前缀的真稳定 id (见
                  // legacyIdentityStableId), 展示值绝不当身份。
                  // 下次写入只写 stableId, 同一条目原地迁移,
                  // 不产生双份记录。
                  stableId: cleanThirdPartyStableId(text('stableId')) ??
                      legacyIdentityStableId(def.id, text('identity')),
                  identities: _withDerivedIdentity(
                    def,
                    label,
                    cleanThirdPartyIdentities(m['identities']),
                  ),
                  connectedAt: DateTime.tryParse(text('at') ?? ''),
                  baseUrl: text('baseUrl'),
                  cloudFingerprint: text('cloudFingerprint'),
                );
              })
              .where((ThirdPartyAccount a) => a.accountId.isNotEmpty)
              .toList();
        }
      } catch (_) {
        return <ThirdPartyAccount>[];
      }
      return <ThirdPartyAccount>[];
    }
    return <ThirdPartyAccount>[];
  }


  @override
  Future<void> _writeAccounts(
    ThirdPartyConnectorDef def,
    List<ThirdPartyAccount> accounts,
  ) {
    return _secrets.write(
      _accountsKey(def.id),
      jsonEncode(
        accounts
            .map(
              (ThirdPartyAccount a) => <String, Object?>{
                'id': a.accountId,
                if (a.accountLabel != null) 'label': a.accountLabel,
                if (a.stableId != null) 'stableId': a.stableId,
                if (a.identities.isNotEmpty) 'identities': a.identities,
                if (a.connectedAt != null)
                  'at': a.connectedAt!.toIso8601String(),
                if (a.baseUrl != null) 'baseUrl': a.baseUrl,
                if (a.cloudFingerprint != null)
                  'cloudFingerprint': a.cloudFingerprint,
              },
            )
            .toList(),
      ),
    );
  }

  @override
  Future<void> _clearLegacy(ThirdPartyConnectorDef def) async {
    await _secrets.delete(_keyKey(def.id));
    await _secrets.delete(_labelKey(def.id));
    await _secrets.delete(_atKey(def.id));
    await _secrets.delete(_urlKey(def.id));
  }


  /// 本机是否仍有原始记录残留: legacy 单 key 四键 (key/label/
  /// connected_at/base_url, 迁移已删后只剩孤儿, 账号在不在都算),
  /// 或账号列表为空时索引键有内容 (含损坏/非 List/全非 Map),
  /// 或任一 per-account 密钥键还在。枚举失败不挡其余判定。
  /// 清理入口 (clearStoredResidue) 必须凭它可见, 不留不可见孤儿。
  @override
  Future<bool> _hasStoredResidue(
    ThirdPartyConnectorDef def,
    List<ThirdPartyAccount> accounts,
  ) async {
    for (final String k in <String>[
      _keyKey(def.id),
      _labelKey(def.id),
      _atKey(def.id),
      _urlKey(def.id),
    ]) {
      final String? v = await _secrets.read(k);
      if (v != null && v.trim().isNotEmpty) return true;
    }
    if (accounts.isNotEmpty) return false;
    final String? raw = await _secrets.read(_accountsKey(def.id));
    if (raw != null && raw.trim().isNotEmpty && raw.trim() != '[]') {
      return true;
    }
    try {
      final String prefix = _accountKeyPrefix(def.id);
      final List<String> allKeys = await _secrets.keys();
      return allKeys.any(
        (String k) => k.startsWith(prefix) && k.endsWith('.key'),
      );
    } catch (_) {
      return false;
    }
  }

  /// 按键名前缀删这家全部 per-account 密钥键: 索引损坏枚举不到
  /// 账号时靠它清孤儿。枚举失败不挡索引/旧键的删除 (best-effort)。
  @override
  Future<void> _deleteAccountKeysByPrefix(String id) async {
    try {
      final String prefix = _accountKeyPrefix(id);
      final List<String> allKeys = await _secrets.keys();
      for (final String k in allKeys) {
        if (k.startsWith(prefix) && k.endsWith('.key')) {
          await _secrets.delete(k);
        }
      }
    } catch (_) {
      // best-effort: 调用方继续删索引。
    }
  }

  @override
  Future<ThirdPartyConnection> _connection(
    ThirdPartyConnectorDef def,
  ) async {
    // comingSoon 只挡新增连接, 不挡存量条目的展示与逐个断开
    // 删除: 降级前已存的账号 (如 Runway) 不能变成看不见删不掉
    // 的孤儿密钥。readKey 仍对 comingSoon 返回 null。
    final List<ThirdPartyAccount> accounts = await _readAccounts(def);
    return ThirdPartyConnection(
      def: def,
      accounts: accounts,
      hasStoredResidue: await _hasStoredResidue(def, accounts),
    );
  }

  /// 只清本机残留 (hasStoredResidue 为真时的可见清理入口):
  /// legacy 单 key 四键必删; 账号列表为空时再删 per-account
  /// 孤儿密钥键与索引键。已连接账号条目与密钥不动。
  Future<void> clearStoredResidue(ThirdPartyConnectorDef def) async {
    await _clearLegacy(def);
    final List<ThirdPartyAccount> accounts = await _readAccounts(def);
    if (accounts.isEmpty) {
      await _deleteAccountKeysByPrefix(def.id);
      await _secrets.delete(_accountsKey(def.id));
    }
  }

  /// 已移除连接器的本机残留清理: Magpie (主人 2026-12-15 定) +
  /// crosswalk 与模型 API 五家 (openai-api/anthropic-api/grok-api/
  /// perplexity-api/gemini, #475 目录删除) 的存量键: 账号索引、
  /// 每账号密钥与旧单账号键一起删, 不留孤儿密钥。
  @override
  Future<void> _purgeRemovedConnectors() async {
    for (final String id in <String>[
      'magpie',
      'crosswalk',
      'openai-api',
      'anthropic-api',
      'grok-api',
      'perplexity-api',
      'gemini',
    ]) {
      final String? raw = await _secrets.read(_accountsKey(id));
      if (raw != null && raw.trim().isNotEmpty) {
        try {
          final Object? decoded = jsonDecode(raw);
          if (decoded is List) {
            for (final Object? item in decoded) {
              if (item is Map && item['id'] is String) {
                await _secrets.delete(
                  _accountKeyKey(id, item['id'] as String),
                );
              }
            }
          }
        } catch (_) {
          // 索引损坏也继续清其余键。
        }
      }
      // 索引损坏时枚举不到账号, 再按前缀扫一遍孤儿密钥键。
      await _deleteAccountKeysByPrefix(id);
      await _secrets.delete(_accountsKey(id));
      await _secrets.delete(_keyKey(id));
      await _secrets.delete(_labelKey(id));
      await _secrets.delete(_atKey(id));
      await _secrets.delete(_urlKey(id));
    }
  }
}
