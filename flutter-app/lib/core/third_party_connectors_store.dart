part of 'third_party_connectors.dart';

class ThirdPartyAccount {
  const ThirdPartyAccount({
    required this.accountId,
    this.accountLabel,
    this.stableId,
    this.identities = const <String>[],
    this.connectedAt,
    this.baseUrl,
    this.cloudOnly = false,
    this.cloudDegraded = false,
    this.cloudFingerprint,
    this.cloudPendingSync = false,
  });

  /// 本机生成的账号条目 id (只用于区分条目与存密钥, 不是对方账号 id)。
  final String accountId;

  /// 校验时对方返回的账号标识 (GitHub 登录名 / 工作区名 / 邮箱等),
  /// 只用于展示"连的是谁", 不是密钥。
  final String? accountLabel;

  /// 对方官方账号的稳定 id (如 Dropbox account_id / Jira
  /// 站点|accountId), 只作去重键, 不是密钥。旧记录可为空,
  /// 重连时按 label 唯一匹配迁移补上。
  final String? stableId;

  /// 稳定账号身份集合 (带命名空间, 如 youtube-channel:UC... /
  /// email:you@example.com): 一个账号可由多条路认出 (一键登录
  /// 认邮箱+频道, 粘贴令牌只认频道), 任一相交即同账号合并,
  /// 但排他命名空间 (youtube-channel) 双方都有且不相交时是
  /// 不同账号, 其余相交不得越过冲突合并。旧记录可为空。
  final List<String> identities;
  final DateTime? connectedAt;
  final String? baseUrl;

  /// 只在云端密钥库有凭据, 本机无密钥 (切 Hub/换设备恢复条目)。
  final bool cloudOnly;

  /// 云端条目降级: 过期/零授权/值形状坏/云端版本更新于本机。
  /// 展示如实标降级, 不冒充已连可用 (B-DEGRADED)。
  final bool cloudDegraded;

  /// 上次与云端对齐的密钥指纹 (本机索引, 非密钥): 轮换裁决
  /// 基线。云端指纹==基线且本机变了 = 本机轮换可推; 本机==
  /// 基线且云端变了 = 云端轮换不覆盖; 不靠墙钟比大小。
  final String? cloudFingerprint;

  /// 删除意图已落本地待删队列, 云端还没刷完 (Hub 宕机/墓碑
  /// PUT 失败): UI 如实标待同步, 不静默 (B-RESURRECT-R2 d)。
  final bool cloudPendingSync;

  String get displayLabel {
    final String? label = accountLabel;
    if (label != null && label.trim().isNotEmpty) return label.trim();
    final String? url = baseUrl;
    if (url != null && url.trim().isNotEmpty) return url.trim();
    return tr('账号');
  }
}

/// 一家第三方连接器的可见状态: 可含多个已连接账号。
class ThirdPartyConnection {
  const ThirdPartyConnection({
    required this.def,
    this.accounts = const <ThirdPartyAccount>[],
    this.hasStoredResidue = false,
  });

  final ThirdPartyConnectorDef def;
  final List<ThirdPartyAccount> accounts;

  /// 账号列表为空, 但本机仍有原始记录 (账号索引损坏/非 List, 或
  /// per-account 密钥键残留)。清理入口必须凭它可见,
  /// 不能只看 [connected], 否则索引一坏已存密钥就删不掉。
  final bool hasStoredResidue;

  bool get connected => accounts.isNotEmpty;
  bool get comingSoon => !def.canConnect;

  /// 第一个账号的标识 (旧单账号展示兼容)。
  String? get accountLabel =>
      accounts.isEmpty ? null : accounts.first.accountLabel;
  DateTime? get connectedAt =>
      accounts.isEmpty ? null : accounts.first.connectedAt;
  String? get baseUrl => accounts.isEmpty ? null : accounts.first.baseUrl;
}

/// 连接失败 (文案可直接给用户看, 不含密钥与响应原文)。
class ThirdPartyConnectException implements Exception {
  const ThirdPartyConnectException(this.message);

  final String message;

  @override
  String toString() => message;
}

/// 密钥存储抽象: 生产走 flutter_secure_storage, 测试用内存实现。
abstract class SecretStore {
  Future<String?> read(String key);
  Future<void> write(String key, String value);
  Future<void> delete(String key);

  /// 全部键名 (只要名字, 不回值): 账号索引损坏时枚举 per-account
  /// 密钥键做清理, 否则孤儿密钥无从删除。
  Future<List<String>> keys();
}

class FlutterSecureSecretStore implements SecretStore {
  FlutterSecureSecretStore([FlutterSecureStorage? storage])
    : _storage = storage ?? const FlutterSecureStorage();

  final FlutterSecureStorage _storage;

  @override
  Future<String?> read(String key) => _storage.read(key: key);

  @override
  Future<void> write(String key, String value) =>
      _storage.write(key: key, value: value);

  @override
  Future<void> delete(String key) => _storage.delete(key: key);

  @override
  Future<List<String>> keys() async =>
      (await _storage.readAll()).keys.toList();
}

/// 校验通过的账号身份: [label] 只作展示, [stableId] 与
/// [identities] 作去重键 (identities 可为空 = 身份定不了,
/// 去重不得靠 label 猜)。
class ThirdPartyVerifiedIdentity {
  const ThirdPartyVerifiedIdentity({
    this.label,
    this.stableId,
    this.identities = const <String>[],
  });

  final String? label;
  final String? stableId;
  final List<String> identities;
}

/// 第 6 批校验结果的旧名 (与 [ThirdPartyVerifiedIdentity] 同一类型,
/// stableId 与 identities 两套去重键在同一规范化层共存)。
typedef ThirdPartyVerifiedAccount = ThirdPartyVerifiedIdentity;

/// Unicode Cf 格式控制符全集 (零宽/BOM/bidi/软连字符等,
/// wuse #317 m5): 规范化层一处定义, label 清洗/stable id
/// 清洗/凭据预检/通讯 label 净化共用同一集合, 不各自维护
/// 覆盖面 (漂移即漏检)。合法账号名/令牌不含 Cf; label 里
/// 剥掉只影响展示, 不拒绝连接 (合法路径零误拦)。
// m7 补全 (wuse #317 四审): BMP 段 0600-0605/06DD/070F/
// 0890-0891/08E2/2065 进字符类; 星平面段 (110BD/110CD/
// 13430-1343F/1BCA0-1BCA3/1D173-1D17A/E0001/E0020-E007F)
// 用代理对序列做交替分支 (字符类里写代理对只会拆成两个
// 独立码元, 误伤同高位代理的合法星平面字符), 与
// _isFormatControlRune 的 rune 口径逐段对应。
const String _formatControlBmpPattern =
    connectorFormatControlBmpPattern;
const String _formatControlAstralPattern =
    connectorFormatControlAstralPattern;

final RegExp _labelBadChars = RegExp(
  r'[\u0000-\u001F\u007F-\u009F' +
      _formatControlBmpPattern +
      r']|' +
      _formatControlAstralPattern,
);
final RegExp _stableBadChars = connectorStableBadChars;

bool _isFormatControlRune(int rune) =>
    rune == 0x00AD ||
    (rune >= 0x0600 && rune <= 0x0605) ||
    rune == 0x061C ||
    rune == 0x06DD ||
    rune == 0x070F ||
    rune == 0x0890 ||
    rune == 0x0891 ||
    rune == 0x08E2 ||
    rune == 0x180E ||
    (rune >= 0x200B && rune <= 0x200F) ||
    (rune >= 0x202A && rune <= 0x202E) ||
    (rune >= 0x2060 && rune <= 0x206F) ||
    rune == 0xFEFF ||
    (rune >= 0xFFF9 && rune <= 0xFFFB) ||
    rune == 0x110BD ||
    rune == 0x110CD ||
    (rune >= 0x13430 && rune <= 0x1343F) ||
    (rune >= 0x1BCA0 && rune <= 0x1BCA3) ||
    (rune >= 0x1D173 && rune <= 0x1D17A) ||
    rune == 0xE0001 ||
    (rune >= 0xE0020 && rune <= 0xE007F);

/// label 清洗: 控制/Cf 格式字符换空格, 空白折叠, 上限 128
/// 个字符 (按 runes 截, 不劈代理对); 清完为空返回 null。
String? cleanThirdPartyLabel(String? raw) {
  if (raw == null) return null;
  String cleaned = raw.replaceAll(_labelBadChars, ' ');
  cleaned = cleaned.replaceAll(RegExp(r'\s+'), ' ').trim();
  if (cleaned.isEmpty) return null;
  if (cleaned.runes.length > 128) {
    cleaned = String.fromCharCodes(cleaned.runes.take(128)).trim();
  }
  return cleaned.isEmpty ? null : cleaned;
}

/// 稳定 id 清洗: 空白/控制/零宽/BOM 一律视为无效 (返回 null),
/// 不做修剪后接受, 防幽灵身份与去重键分叉。
String? cleanThirdPartyStableId(String? raw) =>
    cleanConnectorStableId(raw);

/// 旧构建 identity 存储键回退: 只认真稳定 id 格式。未合入的
/// 第 5 批旧构建对 Replicate/Hugging Face 把展示值 (name/
/// fullname/email) 写进了 identity, 无条件回退会让同显示名的
/// 异账号按 stableId 命中并覆盖旧条目密钥 (wuse B3)。只有
/// ElevenLabs (elevenlabs:user:<user_id>) 与 Kling
/// (kling:ak:sha256:<64 位小写 hex>) 的旧 identity 是真稳定
/// id 且带家族前缀; 其余家族/格式一律当无 stableId, 旧条目
/// 走凭据证明收编 (同密钥/AK 哈希), 换密钥则新增条目、旧
/// 条目保留可删, 不丢数据。跨家族前缀同样不认。
String? legacyIdentityStableId(String defId, String? raw) {
  final String? value = cleanThirdPartyStableId(raw);
  if (value == null) return null;
  if (defId == 'elevenlabs') {
    const String prefix = 'elevenlabs:user:';
    return value.startsWith(prefix) && value.length > prefix.length
        ? value
        : null;
  }
  if (defId == 'kling') {
    return RegExp(r'^kling:ak:sha256:[0-9a-f]{64}$').hasMatch(value)
        ? value
        : null;
  }
  return null;
}

/// 身份集合规范化 (规范化层统一判定, 读索引/校验结果/显式
/// 落盘三路共用): 每条必须是带命名空间的干净字符串
/// (namespace:value, 无空白/控制/零宽/BOM, 不修剪后接受,
/// 防幽灵身份与去重键分叉); email 身份须是邮箱形状并统一
/// 小写; 坏形状条目直接丢弃 (fail-closed, 宁重复勿误覆盖),
/// 去重保序。非 List/嵌套形状整体当无身份。
List<String> cleanThirdPartyIdentities(Object? raw) =>
    cleanConnectorIdentities(raw);

/// 排他命名空间: 一个条目在该命名空间只能是一个账号
/// (YouTube 频道; stableId 由调用方以 stable: 前缀并入)。
/// 双方都有该命名空间身份且不相交 = 不同账号, 其余相交
/// (email/label/同密钥) 不得越过冲突合并 (A18: 同邮箱
/// 不同品牌频道一键连接不得互相覆盖)。
const Set<String> _exclusiveIdentityNamespaces = <String>{
  'youtube-channel',
  'stable',
};

bool _identityNamespacesConflict(
  Iterable<String> a,
  Iterable<String> b,
) {
  for (final String namespace in _exclusiveIdentityNamespaces) {
    final Set<String> inA = a
        .where((String e) => e.startsWith('$namespace:'))
        .toSet();
    if (inA.isEmpty) continue;
    final Set<String> inB = b
        .where((String e) => e.startsWith('$namespace:'))
        .toSet();
    if (inB.isNotEmpty && inA.intersection(inB).isEmpty) return true;
  }
  return false;
}

/// 凭据里不许有空白/控制/零宽/BOM 字符 (粘贴带入的隐形字符
/// 本地就拒, 不靠服务器报错)。
bool hasBadCredentialChars(String value) =>
    value.contains(_stableBadChars);

/// 拿密钥向对方验一次, 返回账号身份; 失败抛
/// [ThirdPartyConnectException]。
typedef ThirdPartyVerifier = Future<ThirdPartyVerifiedIdentity?> Function(
  ThirdPartyConnectorDef def,
  String key,
);

class ThirdPartyConnectorStore {
  ThirdPartyConnectorStore({
    SecretStore? secrets,
    ThirdPartyVerifier? verifier,
    ConnectorCloudSync? cloudSync,
  }) : _secrets = secrets ?? FlutterSecureSecretStore(),
       _verifier = verifier ?? verifyThirdPartyKey,
       _cloud = cloudSync;

  final SecretStore _secrets;
  final ThirdPartyVerifier _verifier;

  /// 云端同步 (Hub 密钥库为准, 本机只缓存); 为空 = 纯本机 (测试)。
  final ConnectorCloudSync? _cloud;

  // 旧单账号存储键 (只在断开/清理时删, 不再读/迁移)。
  static String _keyKey(String id) => 'third_party_connector.$id.key';
  static String _labelKey(String id) => 'third_party_connector.$id.label';
  static String _atKey(String id) => 'third_party_connector.$id.connected_at';
  static String _urlKey(String id) => 'third_party_connector.$id.base_url';

  // 多账号存储: 索引 JSON + 每账号一把密钥。
  static String _accountsKey(String id) => 'third_party_connector.$id.accounts';
  static String _accountKeyKey(String id, String accountId) =>
      'third_party_connector.$id.account.$accountId.key';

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

  /// 旧条目无 identities 时的身份回填派生: YouTube 旧一键条目
  /// label 是邮箱 (当时即身份), 派生 email 身份供下次校验合并
  /// 回填频道 id; 旧粘贴条目 label 是频道名, 非身份, 不派生
  /// (宁重复勿误覆盖)。派生走同一规范化层校验邮箱形状。
  static List<String> _withDerivedIdentity(
    ThirdPartyConnectorDef def,
    String? label,
    List<String> identities,
  ) {
    if (identities.isNotEmpty || def.id != 'youtube') return identities;
    final String clean = (label ?? '').trim().toLowerCase();
    if (clean.isEmpty) return identities;
    return cleanThirdPartyIdentities(<String>['email:$clean']);
  }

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

  Future<void> _clearLegacy(ThirdPartyConnectorDef def) async {
    await _secrets.delete(_keyKey(def.id));
    await _secrets.delete(_labelKey(def.id));
    await _secrets.delete(_atKey(def.id));
    await _secrets.delete(_urlKey(def.id));
  }

  static String _accountKeyPrefix(String id) =>
      'third_party_connector.$id.account.';

  /// 本机是否仍有原始记录残留: legacy 单 key 四键 (key/label/
  /// connected_at/base_url, 迁移已删后只剩孤儿, 账号在不在都算),
  /// 或账号列表为空时索引键有内容 (含损坏/非 List/全非 Map),
  /// 或任一 per-account 密钥键还在。枚举失败不挡其余判定。
  /// 清理入口 (clearStoredResidue) 必须凭它可见, 不留不可见孤儿。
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

  /// 身份命中 (B-IDENTITY-R2): 排他命名空间冲突否决优先于
  /// 一切命中 (含 accountId 相同): 双方排他身份 (stable:/
  /// youtube-channel:) 都有且不相交 = 不同账号, 邮箱等非排他
  /// 相交不得越过, 否则同邮箱不同频道 A 的密钥会写进 B 的
  /// 云端条目、A 墓碑误杀 B、去重误删 B。与本机去重共用
  /// _identityNamespacesConflict 同一裁决; match/墓碑/去重/
  /// 认领四处共用本函数。无冲突时: accountId 相同, 或
  /// stableId 双方都有且相同, 或 identities 相交。
  static bool _sameCloudIdentity({
    required String accountId,
    required String? stableId,
    required List<String> identities,
    required String otherAccountId,
    required String? otherStableId,
    required List<String> otherIdentities,
  }) {
    final List<String> mine = <String>[
      ...identities,
      if (stableId != null) 'stable:$stableId',
    ];
    final List<String> other = <String>[
      ...otherIdentities,
      if (otherStableId != null) 'stable:$otherStableId',
    ];
    if (_identityNamespacesConflict(mine, other)) return false;
    if (accountId.isNotEmpty && accountId == otherAccountId) return true;
    if (stableId != null && otherStableId != null && stableId == otherStableId) {
      return true;
    }
    return identities.toSet().intersection(otherIdentities.toSet()).isNotEmpty;
  }

  // 本地待删队列 (B-RESURRECT-R2 c/d): Hub 宕机或墓碑 PUT
  // 失败时删除意图落本机, 快照恢复时刷; 刷完前 UI 标待同步。
  // accountId='*' = 批量断开时云端独有条目未知, 刷时展开
  // (本机仍有同 id 条目 = 已重连, 跳过不误杀)。
  static const String _pendingDeletesKey =
      'third_party_connector.pending_cloud_deletes';

  // 队列 JSON 损坏不静默丢弃: 以 corrupt 哨兵条目保留,
  // UI 标待同步, 刷队列时原样留存不执行 (不知删谁不乱删)。
  static const Map<String, Object?> _pendingCorruptEntry =
      <String, Object?>{
    'connectorId': '*',
    'accountId': '*',
    'corrupt': true,
  };

  // 待删队列读-改-写串行化 (B-DELETE-R4): 入队/取消与刷队列
  // 尾部合并写共用一条 Future 链, 重读->写之间不被本进程
  // 另一路入队/取消插队覆盖。刷队列主体不持锁 (期间入队/
  // 取消照常落盘, 靠合并写与逐条在队重查收敛)。
  Future<void> _pendingQueueTail = Future<void>.value();

  Future<T> _withPendingQueueLock<T>(Future<T> Function() fn) {
    final Future<T> run = _pendingQueueTail.then((_) => fn());
    _pendingQueueTail = run.then((_) {}, onError: (_) {});
    return run;
  }

  Future<List<Map<String, Object?>>> _readPendingDeletes() async {
    final String? raw = await _secrets.read(_pendingDeletesKey);
    if (raw == null || raw.trim().isEmpty) return <Map<String, Object?>>[];
    try {
      final Object? decoded = jsonDecode(raw);
      if (decoded is! List) {
        return <Map<String, Object?>>[
          Map<String, Object?>.of(_pendingCorruptEntry),
        ];
      }
      final List<Map<String, Object?>> queue = decoded
          .whereType<Map>()
          .map((Map<dynamic, dynamic> m) => m.map(
                (dynamic k, dynamic v) =>
                    MapEntry<String, Object?>(k.toString(), v),
              ))
          .where((Map<String, Object?> m) =>
              m['connectorId'] is String && m['accountId'] is String)
          .toList();
      // 条目形状坏到被过滤且原队列非空 = 损坏, 同样标哨兵。
      if (queue.isEmpty && decoded.isNotEmpty) {
        return <Map<String, Object?>>[
          Map<String, Object?>.of(_pendingCorruptEntry),
        ];
      }
      return queue;
    } catch (_) {
      return <Map<String, Object?>>[
        Map<String, Object?>.of(_pendingCorruptEntry),
      ];
    }
  }

  // ---------------------------------------------------------------------
  // #342 硬化: 五路径切单一管线。采集 (三读) + 身份聚类在本层,
  // 裁决只走 connector_sync_pipeline.adjudicate, 本层只执行动作清单、
  // 执行前重查、fallback 落盘与展示映射, 不自带裁决分支。
  // 删表: _flushPendingDeletes / repushIfReconnected (含 tombstoneThreat /
  // addRepushIntent / stillQueued) 裁决代码删除, 语义由管线 A3/A5 +
  // 执行器承接; _cancelPendingDeletesFor / _enqueuePendingDelete /
  // _enqueuePendingRepush / _clearPendingRepushFor / _clearPendingRepush
  // 改为下方意图登记/清除原语 (带上下文), 不再各自裁决。
  // ---------------------------------------------------------------------

  /// 计数日志 (无密钥值、无身份值): tombstoneAmbiguous /
  /// supersededByNewIntent / identityChanged / persistenceError /
  /// retainOrphanForRetry。文件现行无日志设施, 用 debugPrint。
  final Map<String, int> _syncCounters = <String, int>{};

  void _countSync(String name) {
    final int next = (_syncCounters[name] ?? 0) + 1;
    _syncCounters[name] = next;
    debugPrint('[connector-sync] counter $name=$next');
  }

  /// qid 解析: 新条目 int; 遗留 'micros-seq' 解析 micros*1000+seq;
  /// 'q1' 类解析尾数; 纯数字串解析自身; 无 qid/不可解析遗留条目用
  /// 整条 JSON 哈希合成负数 (同条目跨重读稳定, 供 raw qid 集比对与
  /// 合并写结算, 不落盘)。
  static int _parseQid(Map<String, Object?> m) {
    final Object? raw = m['qid'];
    if (raw is int) return raw;
    if (raw is String) {
      final String s = raw.trim();
      final RegExpMatch? microsSeq =
          RegExp(r'^(\d+)-(\d+)$').firstMatch(s);
      if (microsSeq != null) {
        final int? micros = int.tryParse(microsSeq.group(1)!);
        final int? seq = int.tryParse(microsSeq.group(2)!);
        if (micros != null && seq != null) return micros * 1000 + seq;
      }
      final RegExpMatch? tail = RegExp(r'(\d+)$').firstMatch(s);
      if (tail != null) {
        final int? value = int.tryParse(tail.group(1)!);
        if (value != null) return value;
      }
    }
    return -((jsonEncode(m).hashCode & 0x3fffffff) + 1);
  }

  static _IntentEntry _parseIntentEntry(Map<String, Object?> m) {
    final Object? observed = m['observedTombStamp'];
    return _IntentEntry(
      raw: m,
      qid: _parseQid(m),
      // kind 缺省/未知按 delete 读 (遗留条目形状, 安全侧)。
      kind: m['kind'] == 'repush' ? 'repush' : 'delete',
      connectorId: m['connectorId'] as String,
      accountId: m['accountId'] as String,
      label: m['label'] is String ? m['label'] as String : null,
      stableId: m['stableId'] is String ? m['stableId'] as String : null,
      identities: cleanThirdPartyIdentities(m['identities']),
      targetFingerprint: m['targetFingerprint'] is String
          ? m['targetFingerprint'] as String
          : null,
      observedTombStamp: observed is int
          ? observed
          : (observed is num ? observed.toInt() : null),
      origin: m['origin'] is String ? m['origin'] as String : null,
      corrupt: m['corrupt'] == true,
    );
  }

  /// IdentityFields 适配单点: stableId 单独字段, identities 传排序后
  /// 原始全集 (不含 stable: 派生, 全队一致), channel/email 从
  /// identities 抽 youtube-channel:/email: 首条。
  static IdentityFields _identityFields(
    String? stableId,
    List<String> identities,
  ) {
    final List<String> sorted = <String>[...identities]..sort();
    String? channel;
    String? email;
    for (final String e in sorted) {
      if (channel == null && e.startsWith('youtube-channel:')) {
        channel = e.substring('youtube-channel:'.length);
      }
      if (email == null && e.startsWith('email:')) {
        email = e.substring('email:'.length);
      }
    }
    return IdentityFields(
      stableId: stableId,
      channel: channel,
      email: email,
      identities: sorted,
    );
  }

  static SyncIntent _toSyncIntent(_IntentEntry e) {
    return SyncIntent(
      kind: e.kind == 'repush' ? IntentKind.repush : IntentKind.delete,
      qid: e.qid,
      identity: _identityFields(e.stableId, e.identities),
      targetFingerprint: e.targetFingerprint,
      observedTombStamp: e.observedTombStamp,
      // 遗留 repush 无 origin: 传 null, 管线按 recovery 读 (安全侧)。
      origin: e.origin == 'explicitSave'
          ? RepushOrigin.explicitSave
          : (e.origin == 'recovery' ? RepushOrigin.recovery : null),
    );
  }

  Future<void> _writePendingDeletes(
    List<Map<String, Object?>> queue,
  ) async {
    if (queue.isEmpty) {
      await _secrets.delete(_pendingDeletesKey);
    } else {
      await _secrets.write(_pendingDeletesKey, jsonEncode(queue));
    }
  }

  static bool _entryMatchesCluster(_IntentEntry e, _Cluster c) {
    if (e.corrupt || e.connectorId != c.def.id || e.accountId == '*') {
      return false;
    }
    return _sameCloudIdentity(
      accountId: c.accountId,
      stableId: c.stableId,
      identities: c.identities,
      otherAccountId: e.accountId,
      otherStableId: e.stableId,
      otherIdentities: e.identities,
    );
  }

  /// 意图登记原语 (取代 _enqueuePendingDelete/_enqueuePendingRepush):
  /// 锁内重读, 先过 canRegisterNewIntent 复核 (期望外新增意图不登记,
  /// 断开胜, 记 supersededByNewIntent), 同上下文已存在不重复堆积,
  /// qid 锁内单调分配 max(队列现存解析值, nowMicros)+1。
  /// 返回新/已有 qid; 复核不过返回 null。
  Future<int?> _registerIntentDraft({
    required _Cluster cluster,
    required IntentDraft draft,
    required Set<int> expectedQids,
  }) {
    return _withPendingQueueLock(() async {
      final List<Map<String, Object?>> queue =
          await _readPendingDeletes();
      final List<_IntentEntry> entries =
          queue.map(_parseIntentEntry).toList();
      final Set<int> current = <int>{};
      for (final _IntentEntry e in entries) {
        if (e.corrupt || e.connectorId != cluster.def.id) continue;
        if (e.accountId == '*') {
          // 快照后新出现的通配断开同样算期望外新增。
          if (!cluster.wildcardQids.contains(e.qid)) current.add(e.qid);
        } else if (_entryMatchesCluster(e, cluster)) {
          current.add(e.qid);
        }
      }
      if (!canRegisterNewIntent(
        expectedRawIntentQids: expectedQids,
        currentRawIntentQids: current,
      )) {
        _countSync('supersededByNewIntent');
        return null;
      }
      final String kindName =
          draft.kind == IntentKind.repush ? 'repush' : 'delete';
      for (final _IntentEntry e in entries) {
        if (e.kind == kindName &&
            _entryMatchesCluster(e, cluster) &&
            e.targetFingerprint == draft.targetFingerprint &&
            e.observedTombStamp == draft.observedTombStamp &&
            e.origin == draft.origin?.name) {
          return e.qid;
        }
      }
      int maxQid = DateTime.now().microsecondsSinceEpoch;
      for (final _IntentEntry e in entries) {
        if (e.qid > maxQid) maxQid = e.qid;
      }
      final int qid = maxQid + 1;
      queue.add(<String, Object?>{
        'qid': qid,
        'kind': kindName,
        'connectorId': cluster.def.id,
        'accountId': cluster.accountId,
        if (cluster.label != null) 'label': cluster.label,
        if (cluster.stableId != null) 'stableId': cluster.stableId,
        if (cluster.identities.isNotEmpty)
          'identities': cluster.identities,
        if (draft.targetFingerprint != null)
          'targetFingerprint': draft.targetFingerprint,
        if (draft.observedTombStamp != null)
          'observedTombStamp': draft.observedTombStamp,
        if (draft.origin != null) 'origin': draft.origin!.name,
      });
      await _writePendingDeletes(queue);
      return qid;
    });
  }

  /// 意图清除原语 (SetIntent(null) 落盘): 锁内合并写, 只结算快照
  /// qid 集, 期间入队的新条目原样保留 (B-DELETE-R4 语义保留)。
  Future<void> _clearIntentQids(String connectorId, Set<int> qids) {
    if (qids.isEmpty) return Future<void>.value();
    return _withPendingQueueLock(() async {
      final List<Map<String, Object?>> queue =
          await _readPendingDeletes();
      final int before = queue.length;
      queue.removeWhere((Map<String, Object?> m) {
        final _IntentEntry e = _parseIntentEntry(m);
        return !e.corrupt &&
            e.connectorId == connectorId &&
            qids.contains(e.qid);
      });
      if (queue.length != before) await _writePendingDeletes(queue);
    });
  }

  /// 手势取代原语 (取代 _cancelPendingDeletesFor /
  /// _clearPendingRepushFor): 保存手势清同身份 delete 意图, 断开
  /// 手势清同身份 repush 意图; 通配与 corrupt 不动。kind 为 null
  /// 时清该家全部该 kind 意图 (批量断开)。
  Future<void> _supersedeIntents({
    required String connectorId,
    required String kind,
    String? accountId,
    String? stableId,
    List<String> identities = const <String>[],
  }) {
    return _withPendingQueueLock(() async {
      final List<Map<String, Object?>> queue =
          await _readPendingDeletes();
      final int before = queue.length;
      queue.removeWhere((Map<String, Object?> m) {
        final _IntentEntry e = _parseIntentEntry(m);
        if (e.corrupt ||
            e.connectorId != connectorId ||
            e.kind != kind ||
            e.accountId == '*') {
          return false;
        }
        if (accountId == null) return true;
        return _sameCloudIdentity(
          accountId: accountId,
          stableId: stableId,
          identities: identities,
          otherAccountId: e.accountId,
          otherStableId: e.stableId,
          otherIdentities: e.identities,
        );
      });
      if (queue.length != before) await _writePendingDeletes(queue);
    });
  }

  /// 离线批量断开通配意图登记 (遗留形状 {accountId:'*'},
  /// target=null, 恢复后按 R-LEGACY 展开规则展开)。
  Future<void> _registerWildcardDelete(String connectorId) {
    return _withPendingQueueLock(() async {
      final List<Map<String, Object?>> queue =
          await _readPendingDeletes();
      final List<_IntentEntry> entries =
          queue.map(_parseIntentEntry).toList();
      final bool exists = entries.any((_IntentEntry e) =>
          !e.corrupt &&
          e.connectorId == connectorId &&
          e.accountId == '*' &&
          e.kind == 'delete');
      if (exists) return;
      int maxQid = DateTime.now().microsecondsSinceEpoch;
      for (final _IntentEntry e in entries) {
        if (e.qid > maxQid) maxQid = e.qid;
      }
      queue.add(<String, Object?>{
        'qid': maxQid + 1,
        'kind': 'delete',
        'connectorId': connectorId,
        'accountId': '*',
      });
      await _writePendingDeletes(queue);
    });
  }

  static TombstonePair _pairOf(CloudConnectorTombstone t) {
    return TombstonePair(
      tombStamp: t.tombStamp,
      clearedStamp: t.clearedStamp,
      clearedKind: t.clearedKind == 'real'
          ? ClearedKind.real
          : (t.clearedKind == 'migrationFence'
              ? ClearedKind.migrationFence
              : null),
      pairKnown: t.pairKnown,
    );
  }

  /// 身份聚类: local/cloud/墓碑对/intent 按 _sameCloudIdentity
  /// 单点对齐成簇。cloud 同身份多条取最高 version, 其余进
  /// orphanClouds 待 orphanCleanupAction; 墓碑对多条取 eff 最大
  /// (pairKnown=false 的未知对排最前, 安全侧); 通配 delete 意图
  /// 按 R-LEGACY 展开规则展开: 只展开云端独有且本机无同身份
  /// 带密钥者, target=该云 fingerprint, 本机已重连者不展开
  /// (防遗留通配误杀重连, 见 integration_notes 歧义)。
  List<_Cluster> _buildClusters({
    required ThirdPartyConnectorDef def,
    required List<({ThirdPartyAccount account, String? key})> locals,
    required CloudConnectorSnapshot? snap,
    required List<Map<String, Object?>> queue,
  }) {
    final bool cloudOk = snap != null && snap.ok;
    final List<_IntentEntry> entries =
        queue.map(_parseIntentEntry).toList();
    final bool corrupt = entries.any((_IntentEntry e) => e.corrupt);
    final Set<int> wildcardQids = entries
        .where((_IntentEntry e) =>
            !e.corrupt && e.connectorId == def.id && e.accountId == '*')
        .map((_IntentEntry e) => e.qid)
        .toSet();
    final List<_Cluster> clusters = <_Cluster>[];

    _Cluster? findCluster(
      String accountId,
      String? stableId,
      List<String> identities,
    ) {
      for (final _Cluster c in clusters) {
        for (final ({String id, String? stable, List<String> ids}) m
            in c.members) {
          if (_sameCloudIdentity(
            accountId: accountId,
            stableId: stableId,
            identities: identities,
            otherAccountId: m.id,
            otherStableId: m.stable,
            otherIdentities: m.ids,
          )) {
            return c;
          }
        }
      }
      return null;
    }

    _Cluster clusterFor(
      String accountId,
      String? stableId,
      List<String> identities,
    ) {
      final _Cluster? found = findCluster(accountId, stableId, identities);
      if (found != null) {
        found.members
            .add((id: accountId, stable: stableId, ids: identities));
        return found;
      }
      final _Cluster created = _Cluster(
        def: def,
        cloudOk: cloudOk,
        corrupt: corrupt,
        wildcardQids: wildcardQids,
      );
      created.members
          .add((id: accountId, stable: stableId, ids: identities));
      clusters.add(created);
      return created;
    }

    for (final ({ThirdPartyAccount account, String? key}) local
        in locals) {
      final ThirdPartyAccount a = local.account;
      final _Cluster c = clusterFor(a.accountId, a.stableId, a.identities);
      if (c.localAccount == null) {
        c.localAccount = a;
        c.localKey = local.key;
      } else {
        // 同身份重复本机条目: 管线只收一条 local, 其余只展示
        // 不写 (见 integration_notes 歧义)。
        c.extraLocals.add(a);
      }
    }
    if (cloudOk) {
      final List<CloudConnectorAccount> clouds = <CloudConnectorAccount>[
        ...(snap.accounts[def.id] ?? const <CloudConnectorAccount>[]),
      ]..sort((CloudConnectorAccount x, CloudConnectorAccount y) =>
          y.version.compareTo(x.version));
      for (final CloudConnectorAccount cloud in clouds) {
        final _Cluster c =
            clusterFor(cloud.accountId, cloud.stableId, cloud.identities);
        if (c.cloud == null) {
          c.cloud = cloud;
        } else {
          c.orphanClouds.add(cloud);
        }
      }
      for (final CloudConnectorTombstone t
          in snap.tombstones[def.id] ??
              const <CloudConnectorTombstone>[]) {
        final _Cluster c =
            clusterFor(t.accountId, t.stableId, t.identities);
        c.pairRecords.add(t);
      }
    }
    for (final _IntentEntry e in entries) {
      if (e.corrupt || e.connectorId != def.id || e.accountId == '*') {
        continue;
      }
      final _Cluster c = clusterFor(e.accountId, e.stableId, e.identities);
      c.rawEntries.add(e);
    }
    // 通配展开 (R-LEGACY): 见上方注释。
    if (cloudOk) {
      for (final _IntentEntry e in entries) {
        if (e.corrupt ||
            e.connectorId != def.id ||
            e.accountId != '*' ||
            e.kind != 'delete') {
          continue;
        }
        for (final _Cluster c in clusters) {
          final CloudConnectorAccount? cloud = c.cloud;
          if (cloud == null) continue;
          final bool localKeyed =
              c.localKey != null && c.localKey!.isNotEmpty;
          if (localKeyed) continue;
          c.fromWildcardQids.add(e.qid);
          c.rawIntents.add(SyncIntent(
            kind: IntentKind.delete,
            qid: e.qid,
            identity: _identityFields(cloud.stableId, cloud.identities),
            targetFingerprint: cloud.fingerprint,
          ));
        }
      }
    }
    for (final _Cluster c in clusters) {
      c.finalize();
    }
    return clusters;
  }

  /// 三读采集单家: cloud snapshot -> 本机 -> 队列 (N2 顺序)。
  Future<({List<_Cluster> clusters, bool cloudOk})> _collectClusters(
    ThirdPartyConnectorDef def, {
    bool forceSnapshot = false,
  }) async {
    final CloudConnectorSnapshot? snap =
        await _cloud?.snapshot(force: forceSnapshot);
    final List<ThirdPartyAccount> accounts = await _readAccounts(def);
    final List<({ThirdPartyAccount account, String? key})> locals =
        <({ThirdPartyAccount account, String? key})>[];
    for (final ThirdPartyAccount a in accounts) {
      locals.add((account: a, key: await _storedSecret(def, a)));
    }
    final List<Map<String, Object?>> queue = await _readPendingDeletes();
    return (
      clusters: _buildClusters(
        def: def,
        locals: locals,
        snap: snap,
        queue: queue,
      ),
      cloudOk: snap != null && snap.ok,
    );
  }

  _Cluster? _findClusterFor(
    List<_Cluster> clusters, {
    required String accountId,
    String? stableId,
    List<String> identities = const <String>[],
  }) {
    for (final _Cluster c in clusters) {
      if (c.members.any(
          (({String id, String? stable, List<String> ids}) m) =>
              m.id == accountId)) {
        return c;
      }
      if (_sameCloudIdentity(
        accountId: accountId,
        stableId: stableId,
        identities: identities,
        otherAccountId: c.accountId,
        otherStableId: c.stableId,
        otherIdentities: c.identities,
      )) {
        return c;
      }
    }
    return null;
  }

  _Cluster _syntheticCluster({
    required ThirdPartyConnectorDef def,
    required String accountId,
    String? label,
    String? stableId,
    List<String> identities = const <String>[],
    ThirdPartyAccount? localAccount,
    String? localKey,
    required bool cloudOk,
    bool corrupt = false,
    Set<int> wildcardQids = const <int>{},
  }) {
    final _Cluster c = _Cluster(
      def: def,
      cloudOk: cloudOk,
      corrupt: corrupt,
      wildcardQids: wildcardQids,
    );
    c.members.add((id: accountId, stable: stableId, ids: identities));
    c.localAccount = localAccount;
    c.localKey = localKey;
    c.syntheticLabel = label;
    c.syntheticStableId = stableId;
    c.syntheticIdentities = identities;
    c.syntheticAccountId = accountId;
    c.finalize();
    return c;
  }

  /// 执行前本机重查: 重读本机条目 + 队列该身份 raw qid 集
  /// (含快照后新出现的通配 qid)。
  Future<LocalRecheck> _localRecheck(_Cluster cluster) async {
    final List<ThirdPartyAccount> accounts =
        await _readAccounts(cluster.def);
    ThirdPartyAccount? found;
    for (final ThirdPartyAccount a in accounts) {
      if (cluster.localAccount != null &&
          a.accountId == cluster.localAccount!.accountId) {
        found = a;
        break;
      }
    }
    if (found == null && cluster.localAccount == null) {
      for (final ThirdPartyAccount a in accounts) {
        if (_sameCloudIdentity(
          accountId: cluster.accountId,
          stableId: cluster.stableId,
          identities: cluster.identities,
          otherAccountId: a.accountId,
          otherStableId: a.stableId,
          otherIdentities: a.identities,
        )) {
          found = a;
          break;
        }
      }
    }
    LocalEntry? entry;
    if (found != null) {
      final String? key = await _storedSecret(cluster.def, found);
      if (key != null && key.isNotEmpty) {
        entry = LocalEntry(
          identity: _identityFields(found.stableId, found.identities),
          accountId: found.accountId,
          fingerprint: ConnectorCloudSync.fingerprintOf(key),
          cloudFingerprint: found.cloudFingerprint,
        );
      }
    }
    final List<Map<String, Object?>> queue = await _readPendingDeletes();
    final Set<int> qids = <int>{};
    for (final Map<String, Object?> m in queue) {
      final _IntentEntry e = _parseIntentEntry(m);
      if (e.corrupt || e.connectorId != cluster.def.id) continue;
      if (e.accountId == '*') {
        if (!cluster.wildcardQids.contains(e.qid)) qids.add(e.qid);
      } else if (_entryMatchesCluster(e, cluster)) {
        qids.add(e.qid);
      }
    }
    // 通配展开的合成意图 qid 在快照期望集内, 重读集补回已展开者。
    qids.addAll(cluster.fromWildcardQids);
    return LocalRecheck(local: entry, rawIntentQids: qids);
  }

  /// 执行前云端重查: detailTriple 一次读凭据+墓碑对。
  Future<CloudRecheck> _cloudRecheck(_Cluster cluster) async {
    final ConnectorCloudSync? cloud = _cloud;
    if (cloud == null) return const CloudRecheck.failed();
    final String detailId = cluster.cloud?.accountId ??
        cluster.pairAccountId ??
        cluster.accountId;
    final CloudDetailTriple triple =
        await cloud.detailTriple(cluster.def.id, detailId);
    if (!triple.readOk) return const CloudRecheck.failed();
    final CloudEntry? entry = triple.exists
        ? CloudEntry(
            identity: cluster.identityFields,
            accountId: detailId,
            fingerprint: triple.fingerprint ?? '',
            serverStamp:
                triple.credStamp ?? cluster.cloud?.version ?? 0,
            badShape: triple.fingerprint == null,
          )
        : null;
    return CloudRecheck(
      readOk: true,
      cloud: entry,
      tombstonePair: triple.pair,
    );
  }

  /// 否决比对用快照: 墓碑对换成 detail 目标 accountId 自己的对
  /// (簇内多 accountId 时 eff 最大对可能属另一 id, 直比会恒否决;
  /// 见 integration_notes 歧义)。
  AccountInput _vetoSnapshot(_Cluster cluster, AccountInput input) {
    final String detailId = cluster.cloud?.accountId ??
        cluster.pairAccountId ??
        cluster.accountId;
    final TombstonePair? ownPair = cluster.pairByAccountId[detailId];
    if (ownPair == null || ownPair == input.tombstonePair) return input;
    return AccountInput(
      identity: input.identity,
      local: input.local,
      cloud: input.cloud,
      tombstonePair: ownPair,
      rawIntents: input.rawIntents,
      explicit: input.explicit,
      cloudOk: input.cloudOk,
      rawIntentQids: input.rawIntentQids,
    );
  }

  Future<bool> _deleteLocalEntry(_Cluster cluster) async {
    final ThirdPartyAccount? local = cluster.localAccount;
    if (local == null) return true;
    try {
      await _secrets.delete(_accountKeyKey(cluster.def.id, local.accountId));
      final List<ThirdPartyAccount> accounts =
          await _readAccounts(cluster.def);
      accounts.removeWhere(
          (ThirdPartyAccount a) => a.accountId == local.accountId);
      if (accounts.isEmpty) {
        await _secrets.delete(_accountsKey(cluster.def.id));
        await _clearLegacy(cluster.def);
      } else {
        await _writeAccounts(cluster.def, accounts);
      }
      return true;
    } catch (_) {
      _countSync('persistenceError');
      return false;
    }
  }

  Future<bool> _setBaselineEntry(
    _Cluster cluster,
    String fingerprint,
  ) async {
    final ThirdPartyAccount? local = cluster.localAccount;
    if (local == null) return false;
    try {
      final List<ThirdPartyAccount> accounts =
          await _readAccounts(cluster.def);
      bool found = false;
      for (int i = 0; i < accounts.length; i++) {
        if (accounts[i].accountId != local.accountId) continue;
        found = true;
        final ThirdPartyAccount a = accounts[i];
        accounts[i] = ThirdPartyAccount(
          accountId: a.accountId,
          accountLabel: a.accountLabel,
          stableId: a.stableId,
          identities: a.identities,
          connectedAt: a.connectedAt,
          baseUrl: a.baseUrl,
          cloudFingerprint: fingerprint,
        );
      }
      if (!found) return false;
      await _writeAccounts(cluster.def, accounts);
      return true;
    } catch (_) {
      _countSync('persistenceError');
      return false;
    }
  }

  /// fallback 落盘照 FallbackDeclaration: registerDraft 登记新意图
  /// 带上下文 (受 canRegisterNewIntent 复核), retainIntentVerbatim
  /// 不动队列, retryNextRoundNoIntent 不登记,
  /// reportPersistenceError 计数日志不吞错 (outcome 标失败)。
  Future<void> _applyFallback(
    _Cluster cluster,
    SyncAction action,
    Set<int> expectedQids,
  ) async {
    final FallbackDeclaration fallback = action.fallback;
    switch (fallback.kind) {
      case FallbackKind.registerDraft:
        final IntentDraft? draft = fallback.draft;
        if (draft == null) {
          _countSync('persistenceError');
          return;
        }
        try {
          final int? qid = await _registerIntentDraft(
            cluster: cluster,
            draft: draft,
            expectedQids: expectedQids,
          );
          if (qid != null) expectedQids.add(qid);
        } catch (_) {
          _countSync('persistenceError');
        }
        return;
      case FallbackKind.retainIntentVerbatim:
      case FallbackKind.retryNextRoundNoIntent:
      case FallbackKind.none:
        return;
      case FallbackKind.retainOrphanForRetry:
        _countSync('retainOrphanForRetry');
        return;
      case FallbackKind.reportPersistenceError:
        _countSync('persistenceError');
        return;
    }
  }

  /// 去重孤儿清理执行: orphanCleanupAction 只删云凭据不写身份
  /// 墓碑, 执行前本机重查, 失败保留计数下一轮重试。
  Future<void> _executeOrphanCleanup(
    _Cluster cluster,
    String orphanAccountId,
    AccountInput input,
    Set<int>? expectedQids,
  ) async {
    final SyncAction action = orphanCleanupAction(cluster.identityFields);
    final ConnectorCloudSync? cloud = _cloud;
    if (cloud == null) return;
    final LocalRecheck reread = await _localRecheck(cluster);
    final Set<int> expected = expectedQids ?? reread.rawIntentQids;
    final VetoResult veto = destructiveVeto(
      input,
      reread,
      expectedRawIntentQids: expected,
    );
    if (veto.vetoed) {
      await _applyFallback(cluster, action, expected);
      return;
    }
    final bool ok =
        await cloud.deleteCredentialOnly(cluster.def.id, orphanAccountId);
    if (!ok) await _applyFallback(cluster, action, expected);
  }

  /// 执行器: 动作按清单序, requiresSuccessOf 依赖跳过; 破坏性/
  /// Push 执行前本机重查, Push 另加云 detailTriple 否决并按
  /// pushVetoDisposition 分格, ClearTombstone 执行前 C2 整对
  /// 比对 + 成功后 clearTombstoneAftermath; 否决标记重跑一轮
  /// (重采快照+队列再裁决该身份, 至多一轮防循环)。
  Future<_ExecOutcome> _executeCluster(
    _Cluster cluster, {
    ExplicitAction? explicit,
    bool allowRerun = true,
  }) async {
    final AccountInput input = cluster.toInput(explicit);
    final AdjudicationResult result = adjudicate(input);
    if (result.countTombstoneAmbiguous) {
      _countSync('tombstoneAmbiguous');
    }
    if (result.duplicateQidConflict) {
      _countSync('supersededByNewIntent');
    }
    final Set<int> expectedQids = <int>{...input.rawIntentQids};
    final Set<WriteActionKind> succeeded = <WriteActionKind>{};
    bool allOk = true;
    bool deletedLocal = false;
    bool cloudDeleted = false;
    bool identityChanged = false;
    String? baseline;
    bool rerun = false;
    final ConnectorCloudSync? cloud = _cloud;
    final int nowMs = DateTime.now().millisecondsSinceEpoch;

    // 去重孤儿先清: 与主写独立, 本机重查保护重连竞态。
    for (final CloudConnectorAccount orphan in cluster.orphanClouds) {
      await _executeOrphanCleanup(
        cluster,
        orphan.accountId,
        input,
        expectedQids,
      );
    }
    for (final SyncAction action in result.writes) {
      if (!action.requiresSuccessOf.every(succeeded.contains)) {
        allOk = false;
        continue;
      }
      bool ok = false;
      bool vetoed = false;
      bool alreadyHandled = false;
      switch (action.kind) {
        case WriteActionKind.pushCredential:
          final LocalRecheck localReread = await _localRecheck(cluster);
          final CloudRecheck cloudReread = await _cloudRecheck(cluster);
          final VetoResult veto = pushVeto(
            _vetoSnapshot(cluster, input),
            localReread,
            cloudReread,
            expectedRawIntentQids: expectedQids,
          );
          if (veto.vetoed) {
            vetoed = true;
            final PushSource source =
                action.pushSource ?? PushSource.a7a8Recovery;
            final PushVetoDisposition disposition =
                pushVetoDisposition(source, input, veto);
            switch (disposition.kind) {
              case PushVetoDispositionKind.registerExplicitSaveAndRerun:
                // A2 登记 explicitSave, observed=快照 eff/未知 null
                // (草案由管线分格给出)。
                final IntentDraft? draft = disposition.draft;
                if (draft != null) {
                  try {
                    final int? qid = await _registerIntentDraft(
                      cluster: cluster,
                      draft: draft,
                      expectedQids: expectedQids,
                    );
                    if (qid != null) expectedQids.add(qid);
                  } catch (_) {
                    _countSync('persistenceError');
                  }
                }
                break;
              case PushVetoDispositionKind.retainIntentVerbatimAndRerun:
                // A5 保留逐字, 不动队列。
                break;
              case PushVetoDispositionKind.noIntentRerun:
                // A7/A8 不登记。
                break;
              case PushVetoDispositionKind
                    .noRegisterIdentityChangedRerun:
                // (iii) identityChanged 降级计数, 旧/新身份均不登记。
                identityChanged = true;
                _countSync('identityChanged');
                break;
              case PushVetoDispositionKind.notVetoed:
                break;
            }
            break;
          }
          final ThirdPartyAccount? local = cluster.localAccount;
          final String? key = local == null
              ? null
              : await _storedSecret(cluster.def, local);
          if (cloud == null ||
              local == null ||
              key == null ||
              key.isEmpty) {
            ok = false;
          } else {
            ok = await cloud.pushAccount(
              connectorId: cluster.def.id,
              accountId: cluster.cloud?.accountId ?? local.accountId,
              key: key,
              label: local.accountLabel ?? cluster.cloud?.label,
              stableId: local.stableId ?? cluster.cloud?.stableId,
              identities: local.identities.isNotEmpty
                  ? local.identities
                  : (cluster.cloud?.identities ?? local.identities),
              connectedAt: local.connectedAt ?? cluster.cloud?.connectedAt,
              baseUrl: local.baseUrl ?? cluster.cloud?.baseUrl,
              version: nowMs,
            );
          }
          break;
        case WriteActionKind.clearTombstone:
          final LocalRecheck localReread = await _localRecheck(cluster);
          final CloudRecheck cloudReread = await _cloudRecheck(cluster);
          final VetoResult veto = clearTombstoneVeto(
            _vetoSnapshot(cluster, input),
            localReread,
            cloudReread,
            expectedRawIntentQids: expectedQids,
          );
          if (veto.vetoed) {
            vetoed = true;
            break;
          }
          final String clearId = cluster.pairAccountId ??
              cluster.cloud?.accountId ??
              cluster.accountId;
          ok = cloud != null &&
              (await cloud.clearTombstone(cluster.def.id, clearId));
          if (ok) {
            // S3-1 aftermath: 重读失败登记 delete target=null 载体,
            // 凭据消失补 WriteTombstoneOnly, 仍在无动作; 登记受
            // canRegisterNewIntent 复核 (在登记原语内)。
            final CloudDetailTriple triple =
                await cloud.detailTriple(cluster.def.id, clearId);
            final ClearAftermath aftermath = clearTombstoneAftermath(
              cluster.identityFields,
              rereadOk: triple.readOk,
              cloudExists: triple.exists,
            );
            switch (aftermath.kind) {
              case ClearAftermathKind.none:
                break;
              case ClearAftermathKind.registerDeleteCarrier:
                final IntentDraft? draft = aftermath.draft;
                if (draft != null) {
                  try {
                    final int? qid = await _registerIntentDraft(
                      cluster: cluster,
                      draft: draft,
                      expectedQids: expectedQids,
                    );
                    if (qid != null) expectedQids.add(qid);
                  } catch (_) {
                    _countSync('persistenceError');
                  }
                }
                break;
              case ClearAftermathKind.writeTombstoneOnly:
                final SyncAction supplementAction =
                    writeTombstoneOnlyAfterClearAction(
                        cluster.identityFields);
                final bool supplementOk = await cloud.writeTombstoneOnly(
                  cluster.def.id,
                  clearId,
                  label: cluster.label,
                  stableId: cluster.stableId,
                  identities: cluster.identities,
                );
                if (!supplementOk) {
                  allOk = false;
                  await _applyFallback(cluster, supplementAction, expectedQids);
                }
                break;
            }
          }
          break;
        case WriteActionKind.writeTombstoneAndDeleteCredential:
        case WriteActionKind.writeTombstoneOnly:
        case WriteActionKind.deleteCredentialOnly:
          if (!action.unconditional) {
            final LocalRecheck localReread =
                await _localRecheck(cluster);
            final VetoResult veto = destructiveVeto(
              input,
              localReread,
              expectedRawIntentQids: expectedQids,
            );
            if (veto.vetoed) {
              vetoed = true;
              if (explicit != null) {
                // 显式断开云写被否决: 登记 delete target=快照
                // cloud fp (fallback 草案), DeleteLocal 无条件
                // 照常执行, 不重跑丢手势。
                allOk = false;
                alreadyHandled = true;
                await _applyFallback(cluster, action, expectedQids);
                break;
              }
              break;
            }
          }
          if (cloud == null) {
            ok = false;
          } else if (action.kind ==
              WriteActionKind.writeTombstoneAndDeleteCredential) {
            ok = await cloud.removeAccount(
              cluster.def.id,
              cluster.cloud?.accountId ?? cluster.accountId,
              label: cluster.label,
              stableId: cluster.stableId,
              identities: cluster.identities,
              version: nowMs,
            );
            if (ok) cloudDeleted = true;
          } else if (action.kind == WriteActionKind.writeTombstoneOnly) {
            ok = await cloud.writeTombstoneOnly(
              cluster.def.id,
              cluster.cloud?.accountId ?? cluster.accountId,
              label: cluster.label,
              stableId: cluster.stableId,
              identities: cluster.identities,
            );
          } else {
            ok = await cloud.deleteCredentialOnly(
              cluster.def.id,
              cluster.cloud?.accountId ?? cluster.accountId,
            );
            if (ok) cloudDeleted = true;
          }
          break;
        case WriteActionKind.deleteLocal:
          if (!action.unconditional) {
            final LocalRecheck localReread =
                await _localRecheck(cluster);
            final VetoResult veto = destructiveVeto(
              input,
              localReread,
              expectedRawIntentQids: expectedQids,
            );
            if (veto.vetoed) {
              vetoed = true;
              break;
            }
          }
          ok = await _deleteLocalEntry(cluster);
          if (ok) deletedLocal = true;
          break;
        case WriteActionKind.setBaseline:
          final String? fp = action.baselineFingerprint;
          ok = fp != null && await _setBaselineEntry(cluster, fp);
          if (ok) baseline = fp;
          break;
        case WriteActionKind.setIntent:
          try {
            final IntentDraft? draft = action.intentDraft;
            if (draft == null) {
              // 清快照 raw qid 集 (合并写保留期间入队);
              // 通配 qid 不在此清, 全部展开簇结算后统一清。
              final Set<int> toClear = expectedQids
                  .intersection(input.rawIntentQids)
                  .difference(cluster.fromWildcardQids);
              await _clearIntentQids(cluster.def.id, toClear);
              expectedQids.removeAll(toClear);
            } else {
              final int? qid = await _registerIntentDraft(
                cluster: cluster,
                draft: draft,
                expectedQids: expectedQids,
              );
              if (qid != null) expectedQids.add(qid);
            }
            ok = true;
          } catch (_) {
            _countSync('persistenceError');
            ok = false;
          }
          break;
      }
      // 破坏性云写 aftermath 救回 (R4-3/R5-1/R5-2): 快照时
      // 本机无条目、云写进行中重连保存本机落盘时, 执行前重查
      // 已错过该落盘, 若照计划结算 delete 意图, 新本机条目
      // 下一轮会被墓碑判死。写后重读本机, 见新条目即登记
      // repush explicitSave (observed=写后 eff, eff 已知才
      // 登记; 期望外新意图已在队列时不重复登记) 并重跑一轮
      // 由 A5 裁决。显式断开手势不救回, 不逆手势语义。
      if (!vetoed &&
          !alreadyHandled &&
          explicit == null &&
          allowRerun &&
          input.local == null &&
          (action.kind ==
                  WriteActionKind.writeTombstoneAndDeleteCredential ||
              action.kind == WriteActionKind.writeTombstoneOnly ||
              action.kind == WriteActionKind.deleteCredentialOnly)) {
        final LocalRecheck afterLocal = await _localRecheck(cluster);
        if (afterLocal.local != null) {
          final CloudRecheck afterCloud = await _cloudRecheck(cluster);
          final TombstonePair? afterPair = afterCloud.tombstonePair;
          if (afterCloud.readOk &&
              afterPair != null &&
              afterPair.effKnown) {
            final bool hasNewIntent = afterLocal.rawIntentQids
                .difference(expectedQids)
                .isNotEmpty;
            if (!hasNewIntent) {
              try {
                final int? qid = await _registerIntentDraft(
                  cluster: cluster,
                  draft: IntentDraft(
                    kind: IntentKind.repush,
                    identity: cluster.identityFields,
                    observedTombStamp: effTombStamp(afterPair),
                    origin: RepushOrigin.explicitSave,
                  ),
                  expectedQids: expectedQids,
                );
                if (qid != null) expectedQids.add(qid);
              } catch (_) {
                _countSync('persistenceError');
              }
            }
            if (!ok) {
              allOk = false;
              await _applyFallback(cluster, action, expectedQids);
            } else {
              succeeded.add(action.kind);
            }
            rerun = true;
            break;
          }
        }
      }
      if (alreadyHandled) continue;
      if (vetoed) {
        allOk = false;
        rerun = allowRerun;
        break;
      }
      if (ok) {
        succeeded.add(action.kind);
      } else {
        allOk = false;
        await _applyFallback(cluster, action, expectedQids);
      }
    }

    if (rerun) {
      // 重跑一轮: 重采快照+队列再裁决该身份 (explicit 清空,
      // A2 已登记 explicitSave 意图由 A5 承接)。
      final ({List<_Cluster> clusters, bool cloudOk}) freshCollected =
          await _collectClusters(cluster.def);
      final List<_Cluster> fresh = freshCollected.clusters;
      final _Cluster? again = _findClusterFor(
        fresh,
        accountId: cluster.accountId,
        stableId: cluster.stableId,
        identities: cluster.identities,
      );
      if (again != null) {
        final _ExecOutcome rerunOutcome = await _executeCluster(
          again,
          allowRerun: false,
        );
        return _ExecOutcome(
          cluster: again,
          displays: rerunOutcome.displays,
          deletedLocal: deletedLocal || rerunOutcome.deletedLocal,
          cloudDeleted: cloudDeleted || rerunOutcome.cloudDeleted,
          allOk: rerunOutcome.allOk,
          identityChanged:
              identityChanged || rerunOutcome.identityChanged,
          baseline: rerunOutcome.baseline ?? baseline,
          cell: rerunOutcome.cell,
        );
      }
    }

    // 云已删而本机只剩无密钥条目: 索引一并清, 不留幽灵条目。
    if (!deletedLocal &&
        cloudDeleted &&
        cluster.localAccount != null &&
        (cluster.localKey == null || cluster.localKey!.isEmpty) &&
        result.displays.isEmpty) {
      deletedLocal = await _deleteLocalEntry(cluster);
    }

    return _ExecOutcome(
      cluster: cluster,
      displays: result.displays,
      deletedLocal: deletedLocal,
      cloudDeleted: cloudDeleted,
      allOk: allOk,
      identityChanged: identityChanged,
      baseline: baseline,
      cell: result.cell,
    );
  }

  /// 保存手势入口: explicit 置位点之一 (保存)。先取代同身份
  /// delete 意图, 再三读采集单身份管线轮; cloud 不可达或
  /// _cloud==null 时 cloudOk=false 走 A0 登记 repush
  /// explicitSave observed=null。
  Future<_ExecOutcome> _explicitSaveRound(
    ThirdPartyConnectorDef def,
    ThirdPartyAccount account,
    String key,
  ) async {
    await _supersedeIntents(
      connectorId: def.id,
      kind: 'delete',
      accountId: account.accountId,
      stableId: account.stableId,
      identities: account.identities,
    );
    // 保存手势探活绕退避: 离线保存失败不毒化恢复后首轮 list。
    final List<_Cluster> clusters =
        (await _collectClusters(def, forceSnapshot: true)).clusters;
    final _Cluster cluster = _findClusterFor(
          clusters,
          accountId: account.accountId,
          stableId: account.stableId,
          identities: account.identities,
        ) ??
        _syntheticCluster(
          def: def,
          accountId: account.accountId,
          label: account.accountLabel,
          stableId: account.stableId,
          identities: account.identities,
          localAccount: account,
          localKey: key,
          cloudOk: false,
        );
    return _executeCluster(cluster, explicit: ExplicitAction.save);
  }

  /// 断开手势入口: explicit 置位点之一 (断开)。逐身份管线轮
  /// (含云端独有), DeleteLocal 无条件 (A1/A0), 失败 fallback
  /// 登记 delete target=快照 cloud fp。
  Future<_ExecOutcome> _explicitDisconnectRound(
    ThirdPartyConnectorDef def, {
    required String accountId,
    String? label,
    String? stableId,
    List<String> identities = const <String>[],
    ThirdPartyAccount? localAccount,
    _Cluster? precollected,
  }) async {
    if (precollected == null) {
      await _supersedeIntents(
        connectorId: def.id,
        kind: 'repush',
        accountId: accountId,
        stableId: stableId,
        identities: identities,
      );
    }
    final ({List<_Cluster> clusters, bool cloudOk}) collected =
        precollected == null
            ? await _collectClusters(def)
            : (clusters: <_Cluster>[], cloudOk: false);
    final List<_Cluster> clusters = collected.clusters;
    final _Cluster cluster = precollected ??
        _findClusterFor(
          clusters,
          accountId: accountId,
          stableId: stableId,
          identities: identities,
        ) ??
        _syntheticCluster(
          def: def,
          accountId: accountId,
          label: label,
          stableId: stableId,
          identities: identities,
          localAccount: localAccount,
          cloudOk: collected.cloudOk,
        );
    final _ExecOutcome outcome =
        await _executeCluster(cluster, explicit: ExplicitAction.disconnect);
    // 无密钥本机条目管线 local 为空不输出 DeleteLocal, 手势
    // 语义仍无条件删本机条目。
    if (!outcome.deletedLocal && cluster.localAccount != null) {
      await _deleteLocalEntry(cluster);
    }
    return outcome;
  }

  /// 目录里每家的当前状态 (含各自的账号列表)。
  ///
  /// 三读顺序 cloud snapshot -> 本机 -> 队列, 按身份聚类,
  /// explicit 为空逐簇 adjudicate 后执行器执行; 展示类映射
  /// ThirdPartyAccount (normal/degraded/cloudOnly),
  /// cloudPendingSync=执行后该身份仍有意图或 corrupt。
  Future<List<ThirdPartyConnection>> listConnections() async {
    await _purgeRemovedConnectors();
    final CloudConnectorSnapshot? snap = await _cloud?.snapshot();
    final Map<String, List<({ThirdPartyAccount account, String? key})>>
        localsByDef =
        <String, List<({ThirdPartyAccount account, String? key})>>{};
    for (final ThirdPartyConnectorDef def in thirdPartyConnectorCatalog) {
      final List<ThirdPartyAccount> accounts = await _readAccounts(def);
      final List<({ThirdPartyAccount account, String? key})> locals =
          <({ThirdPartyAccount account, String? key})>[];
      for (final ThirdPartyAccount a in accounts) {
        locals.add((account: a, key: await _storedSecret(def, a)));
      }
      localsByDef[def.id] = locals;
    }
    final List<Map<String, Object?>> queue = await _readPendingDeletes();

    final List<ThirdPartyConnection> out = <ThirdPartyConnection>[];
    for (final ThirdPartyConnectorDef def in thirdPartyConnectorCatalog) {
      final List<_Cluster> clusters = _buildClusters(
        def: def,
        locals: localsByDef[def.id] ??
            const <({ThirdPartyAccount account, String? key})>[],
        snap: snap,
        queue: queue,
      );
      final List<_ExecOutcome> outcomes = <_ExecOutcome>[];
      // 意图簇按最早 qid 序执行 (队列刷序, B-DELETE-R4):
      // 刷序外执行会让后入队意图抢先于先入队者, 期间取消/
      // 重连的交错语义失效。无意图簇保持采集序在其后。
      final List<int> order = <int>[
        for (int i = 0; i < clusters.length; i++) i,
      ]..sort((int x, int y) {
          int earliest(_Cluster c) => c.rawIntents.isEmpty
              ? 1 << 62
              : c.rawIntents
                  .map((SyncIntent e) => e.qid)
                  .reduce((int a, int b) => a < b ? a : b);
          final int byQid = earliest(clusters[x])
              .compareTo(earliest(clusters[y]));
          return byQid != 0 ? byQid : x.compareTo(y);
        });
      for (final int i in order) {
        outcomes.add(await _executeCluster(clusters[i]));
      }
      // 通配结算: 全部展开簇都已结算 (执行成功且无残留意图)
      // 或无展开对象时清通配条目; 任一失败保留逐字下一轮重试。
      final Set<int> wildcardQids = queue
          .map(_parseIntentEntry)
          .where((_IntentEntry e) =>
              !e.corrupt && e.connectorId == def.id && e.accountId == '*')
          .map((_IntentEntry e) => e.qid)
          .toSet();
      if (snap != null && snap.ok && wildcardQids.isNotEmpty) {
        final List<Map<String, Object?>> afterQueue =
            await _readPendingDeletes();
        final List<_IntentEntry> afterEntries =
            afterQueue.map(_parseIntentEntry).toList();
        for (final int wqid in wildcardQids) {
          final List<_ExecOutcome> expanded = outcomes
              .where((_ExecOutcome o) =>
                  o.cluster.fromWildcardQids.contains(wqid))
              .toList();
          final bool settled = expanded.every((_ExecOutcome o) =>
              o.allOk &&
              !afterEntries.any((_IntentEntry e) =>
                  e.qid != wqid && _entryMatchesCluster(e, o.cluster)));
          if (settled) {
            await _clearIntentQids(def.id, <int>{wqid});
          }
        }
      }
      final List<Map<String, Object?>> finalQueue =
          await _readPendingDeletes();
      final List<_IntentEntry> finalEntries =
          finalQueue.map(_parseIntentEntry).toList();
      final bool corrupt =
          finalEntries.any((_IntentEntry e) => e.corrupt);
      bool pendingFor(_Cluster c) =>
          corrupt ||
          finalEntries.any((_IntentEntry e) =>
              e.connectorId == def.id &&
              (e.accountId == '*' || _entryMatchesCluster(e, c)));

      final List<ThirdPartyAccount> merged = <ThirdPartyAccount>[];
      for (final _ExecOutcome outcome in outcomes) {
        final _Cluster c = outcome.cluster;
        final bool pending = pendingFor(c);
        for (final ThirdPartyAccount extra in c.extraLocals) {
          merged.add(ThirdPartyAccount(
            accountId: extra.accountId,
            accountLabel: extra.accountLabel,
            stableId: extra.stableId,
            identities: extra.identities,
            connectedAt: extra.connectedAt,
            baseUrl: extra.baseUrl,
            cloudDegraded: true,
            cloudFingerprint: extra.cloudFingerprint,
            cloudPendingSync: pending,
          ));
        }
        if (outcome.displays.isEmpty) {
          // 删除格无展示; 执行失败/否决后本机条目仍在则降级
          // 展示不静默消失。
          final ThirdPartyAccount? local = c.localAccount;
          if (local != null && !outcome.deletedLocal && !outcome.allOk) {
            merged.add(ThirdPartyAccount(
              accountId: local.accountId,
              accountLabel: local.accountLabel,
              stableId: local.stableId,
              identities: local.identities,
              connectedAt: local.connectedAt,
              baseUrl: local.baseUrl,
              cloudDegraded: true,
              cloudFingerprint: outcome.baseline ?? local.cloudFingerprint,
              cloudPendingSync: pending,
            ));
          } else if (local != null &&
              !outcome.deletedLocal &&
              c.cloud == null &&
              (c.localKey == null || c.localKey!.isEmpty)) {
            // 无密钥本机残留条目 (无云无墓碑): 保留可见可删。
            merged.add(ThirdPartyAccount(
              accountId: local.accountId,
              accountLabel: local.accountLabel,
              stableId: local.stableId,
              identities: local.identities,
              connectedAt: local.connectedAt,
              baseUrl: local.baseUrl,
              cloudFingerprint: local.cloudFingerprint,
              cloudPendingSync: pending,
            ));
          }
          continue;
        }
        final DisplayAction display = outcome.displays.first;
        final ThirdPartyAccount? local = c.localAccount;
        if (display.kind == DisplayKind.cloudOnly && local == null) {
          final CloudConnectorAccount? cloud = c.cloud;
          if (cloud == null || outcome.cloudDeleted) continue;
          merged.add(ThirdPartyAccount(
            accountId: cloud.accountId,
            accountLabel: cloud.label ?? tr('云端已存'),
            stableId: cloud.stableId,
            identities: cloud.identities,
            connectedAt: cloud.connectedAt,
            baseUrl: cloud.baseUrl,
            cloudOnly: true,
            cloudDegraded: display.reason != null || !cloud.usable,
            cloudPendingSync: pending,
          ));
        } else if (local != null && !outcome.deletedLocal) {
          final bool degraded = outcome.identityChanged ||
              !outcome.allOk ||
              (display.kind == DisplayKind.keepLocalDegraded &&
                  display.reason != DegradedReason.pendingSync) ||
              (display.kind == DisplayKind.cloudOnly &&
                  display.reason != null);
          merged.add(ThirdPartyAccount(
            accountId: local.accountId,
            accountLabel: local.accountLabel,
            stableId: local.stableId,
            identities: local.identities,
            connectedAt: local.connectedAt,
            baseUrl: local.baseUrl,
            cloudDegraded: c.cloudOk && degraded,
            cloudFingerprint: outcome.baseline ?? local.cloudFingerprint,
            cloudPendingSync: pending,
          ));
        } else if (c.cloud != null && !outcome.cloudDeleted) {
          final CloudConnectorAccount cloud = c.cloud!;
          merged.add(ThirdPartyAccount(
            accountId: cloud.accountId,
            accountLabel: cloud.label ?? tr('云端已存'),
            stableId: cloud.stableId,
            identities: cloud.identities,
            connectedAt: cloud.connectedAt,
            baseUrl: cloud.baseUrl,
            cloudOnly: true,
            cloudDegraded: display.reason != null || !cloud.usable,
            cloudPendingSync: pending,
          ));
        }
      }
      out.add(ThirdPartyConnection(
        def: def,
        accounts: merged,
        hasStoredResidue: await _hasStoredResidue(
          def,
          merged
              .where((ThirdPartyAccount a) => !a.cloudOnly)
              .toList(),
        ),
      ));
    }
    return out;
  }
  /// 单个定义的当前状态。
  Future<ThirdPartyConnection> connectionFor(
    ThirdPartyConnectorDef def,
  ) {
    return _connection(def);
  }

  /// 校验通过才保存; 新增一个账号条目, 同一账号 (标识+地址相同)
  /// 重连只更新它自己的密钥。校验失败什么都不落盘。
  Future<ThirdPartyConnection> connect(
    ThirdPartyConnectorDef def,
    String rawKey,
  ) async {
    if (!def.canConnect) {
      throw ThirdPartyConnectException(trf('{0} 即将支持, 还不能连接', <Object?>[def.name]));
    }
    final String trimmed = rawKey.trim();
    final String key =
        trimmed.isEmpty ? trimmed : normalizeThirdPartyCredential(def.id, trimmed);
    if (key.isEmpty) {
      throw ThirdPartyConnectException(tr('请先粘贴密钥'));
    }
    if (hasBadCredentialChars(key)) {
      throw ThirdPartyConnectException(
        trf('{0} 拒绝了这个密钥, 请确认密钥没填错、没过期', <Object?>[def.name]),
      );
    }
    final ThirdPartyVerifiedIdentity? identity = await _verifier(def, key);
    return _saveAccount(
      def,
      key,
      label: identity?.label,
      stableId: identity?.stableId,
      identities: identity?.identities ?? const <String>[],
    );
  }

  /// 已在别处完成校验的连接直接落盘 (如 Google 一键登录拿到的令牌包:
  /// secretValue 是令牌包 JSON, label 是邮箱)。多账号规则与 connect
  /// 相同: 同标识重连只更新自己的条目, 新账号新增条目。
  Future<ThirdPartyConnection> connectVerified(
    ThirdPartyConnectorDef def,
    String secretValue, {
    required String? label,
    String? stableId,
    List<String> identities = const <String>[],
  }) {
    if (!def.canConnect) {
      throw ThirdPartyConnectException(trf('{0} 即将支持, 还不能连接', <Object?>[def.name]));
    }
    if (def.id == 'youtube') {
      // YouTube 必须走 connectGoogleTokens: 先断言 readonly
      // scope 并校验频道, 不许绕过校验直接落盘。
      throw ThirdPartyConnectException(
        tr('YouTube 请用 Google 登录连接, 不能直接保存令牌'),
      );
    }
    if (secretValue.trim().isEmpty) {
      throw ThirdPartyConnectException(tr('没有拿到令牌, 请重试'));
    }
    return _saveAccount(
      def,
      secretValue.trim(),
      label: label,
      stableId: stableId,
      identities: identities,
    );
  }

  /// Google 一键登录落盘: YouTube 必须先断言 granted scope 含
  /// youtube.readonly, 再用 access token 走 channels?mine=true
  /// 官方校验, 验通才落盘; 失败抛错零落盘。Workspace/Gmail 沿用
  /// 既有行为 (令牌交换时已验身份, label 邮箱即身份)。
  Future<ThirdPartyConnection> connectGoogleTokens(
    ThirdPartyConnectorDef def, {
    required String accessToken,
    required String secretValue,
    required String? label,
    required String grantedScope,
  }) async {
    if (!def.canConnect) {
      throw ThirdPartyConnectException(
        trf('{0} 即将支持, 还不能连接', <Object?>[def.name]),
      );
    }
    if (secretValue.trim().isEmpty || accessToken.trim().isEmpty) {
      throw ThirdPartyConnectException(tr('没有拿到令牌, 请重试'));
    }
    String? cleanLabel = label;
    List<String> identities = const <String>[];
    if (def.id == 'youtube') {
      final Set<String> scopes = grantedScope
          .split(RegExp(r'\s+'))
          .where((String e) => e.isNotEmpty)
          .toSet();
      if (!scopes.contains(
        'https://www.googleapis.com/auth/youtube.readonly',
      )) {
        throw ThirdPartyConnectException(
          tr('没有拿到 YouTube 只读权限, 请重新登录并允许该权限'),
        );
      }
      final ThirdPartyVerifiedIdentity? channel =
          await _verifier(def, accessToken.trim());
      if (cleanLabel == null || cleanLabel.trim().isEmpty) {
        cleanLabel = channel?.label;
      }
      // 身份认频道 id + 邮箱: 任一相交可合并跨粘贴/一键两路,
      // 但频道冲突否决邮箱合并 (同邮箱不同品牌频道是不同
      // 条目, 见 _saveAccount); 两者都定不了时 identities
      // 为空, 新增不覆盖。邮箱身份走规范化层校验形状。
      identities = cleanThirdPartyIdentities(<String>[
        ...?channel?.identities,
        if (label != null && label.trim().isNotEmpty)
          'email:${label.trim().toLowerCase()}',
      ]);
    }
    return _saveAccount(
      def,
      secretValue.trim(),
      label: cleanLabel,
      identities: identities,
    );
  }

  /// 第 3 批七家 + 第 5 批四家 + 通讯类 7 家: 展示值 (邮箱/组织名/
  /// 套餐/显示名/全名/Bot 名) 不是身份, 必须带稳定 id 才落盘,
  /// 旧条目只认凭据证明收编, 不走 label 合并。
  static const Set<String> _stableIdentityConnectorIds = <String>{
    'salesforce',
    'hubspot',
    'vercel',
    'aws',
    'azure',
    'gcp',
    'sentry',
    'elevenlabs',
    'kling',
    'replicate',
    'hugging-face',
    'discord',
    'telegram',
    'whatsapp',
    'zoom',
    'microsoft-365',
    'outlook',
    'microsoft-teams',
  };

  Future<ThirdPartyConnection> _saveAccount(
    ThirdPartyConnectorDef def,
    String key, {
    required String? label,
    String? stableId,
    List<String> identities = const <String>[],
  }) async {
    // 规范化层统一判定: label/stableId/identities 三路身份
    // 在这里一次清洗, 坏形状丢弃, 不在各调用方分叉。
    final String? cleanLabel = cleanThirdPartyLabel(label);
    final String? cleanStableId = cleanThirdPartyStableId(stableId);
    final List<String> cleanIdentities =
        cleanThirdPartyIdentities(identities);
    final bool requireStableId =
        _stableIdentityConnectorIds.contains(def.id);
    if (requireStableId && cleanStableId == null) {
      // fail-closed: 无稳定 id 什么都不落盘, 绝不回退展示值
      // 作身份 (同套餐/同显示名的异账号会互相覆盖丢密钥),
      // 也不静默新增。校验层 _requireStableIdentity 已先拦,
      // 这里兜住 connectVerified 等显式落盘路径。
      throw ThirdPartyConnectException(
        trf(
          '{0} 没有返回可区分账号的稳定标识, 为免多账号互相覆盖, 本次没有保存',
          <Object?>[def.name],
        ),
      );
    }
    final DateTime now = DateTime.now();
    final List<ThirdPartyAccount> accounts = await _readAccounts(def);
    // 去重命中分四档, 排他命名空间冲突一票否决:
    // 1) 排他身份命中 (stableId 相同 / youtube-channel 相交);
    // 2) 凭据证明 (同一把密钥, 或 Kling AccessKey 哈希相同);
    // 3) 非排他身份相交 (email);
    // 4) labelIsIdentity 的 label 相同 (展示 label 非身份的
    //    个」、YouTube 频道名不是身份, 永不走这一档)。
    // 双方排他身份都有且不相交 = 不同账号 (A18 同邮箱不同
    // 频道 / 同名不同 stableId), 其余档相交不得越过冲突
    // 合并; 命中集内部互相冲突且无更强档区分时整档不合并
    // (宁重复勿误覆盖), 身份定不了且无命中时新增。
    final List<String> incomingExclusive = <String>[
      ...cleanIdentities,
      if (cleanStableId != null) 'stable:$cleanStableId',
    ];
    List<String> exclusiveOf(ThirdPartyAccount a) => <String>[
      ...a.identities,
      if (a.stableId != null) 'stable:${a.stableId}',
    ];
    final Set<int> exclusiveHits = <int>{};
    final Set<int> keyHits = <int>{};
    final Set<int> identityHits = <int>{};
    final List<int> labelCandidates = <int>[];
    for (int i = 0; i < accounts.length; i++) {
      final ThirdPartyAccount a = accounts[i];
      if (_identityNamespacesConflict(incomingExclusive, exclusiveOf(a))) {
        continue;
      }
      final bool stableHit =
          cleanStableId != null && a.stableId == cleanStableId;
      final Set<String> shared =
          a.identities.toSet().intersection(cleanIdentities.toSet());
      final bool channelHit = shared.any(
        (String e) => e.startsWith('youtube-channel:'),
      );
      if (stableHit || channelHit) {
        exclusiveHits.add(i);
      } else if (shared.isNotEmpty) {
        identityHits.add(i);
      }
      if (key.isNotEmpty) {
        // 凭据扫描读 per-account 槽, 见 _storedSecret。
        final String? stored = await _storedSecret(def, a);
        if (stored != null &&
            (stored == key ||
                (def.id == 'kling' &&
                    a.stableId == null &&
                    cleanStableId != null &&
                    klingStableId(stored) == cleanStableId))) {
          keyHits.add(i);
        }
      }
      if (def.labelIsIdentity &&
          !requireStableId &&
          cleanLabel != null &&
          a.accountLabel == cleanLabel &&
          !(cleanStableId != null && a.stableId != null) &&
          !(cleanIdentities.isNotEmpty && a.identities.isNotEmpty)) {
        labelCandidates.add(i);
      }
    }
    // 带稳定身份时 label 只作旧条目唯一收编 (同名多条不猜),
    // 且已有更强档命中时不再靠 label 拉人合并。
    List<int> labelHits = labelCandidates;
    if (cleanStableId != null || cleanIdentities.isNotEmpty) {
      labelHits = labelCandidates.length == 1 &&
              exclusiveHits.isEmpty &&
              keyHits.isEmpty &&
              identityHits.isEmpty
          ? labelCandidates
          : <int>[];
    }
    bool conflictsWithAccepted(int i, Set<int> accepted) => accepted.any(
      (int j) => _identityNamespacesConflict(
        exclusiveOf(accounts[i]),
        exclusiveOf(accounts[j]),
      ),
    );
    final Set<int> accepted = <int>{};
    // 排他档与凭据档逐个收, 与已收集合冲突的留下不合并
    // (同密钥重复条目/同稳定 id 重复条目在此顺手清理)。
    for (final Set<int> tier in <Set<int>>[exclusiveHits, keyHits]) {
      for (final int i in tier) {
        if (!conflictsWithAccepted(i, accepted)) accepted.add(i);
      }
    }
    // 非排他身份档与 label 档: 先剔与已收冲突的, 剩余内部
    // 互相冲突 (如邮箱相同但频道不同且本次频道未知) 时整档
    // 不合并, 新增条目保住两边密钥。缺排他身份的旧条目
    // (只有邮箱) 若同邮箱另有与本次冲突的频道条目, 它到底
    // 是哪个品牌频道定不了, 同样不合并 (A20 单条回填不受
    // 影响, 凭据档已证明同一账号的也不受影响)。
    bool ambiguousEntry(int i) {
      final List<String> mine = exclusiveOf(accounts[i]);
      final bool lacksIncomingExclusive = _exclusiveIdentityNamespaces.any(
        (String namespace) =>
            incomingExclusive.any(
              (String e) => e.startsWith('$namespace:'),
            ) &&
            !mine.any((String e) => e.startsWith('$namespace:')),
      );
      if (!lacksIncomingExclusive) return false;
      for (int k = 0; k < accounts.length; k++) {
        if (k == i) continue;
        if (!_identityNamespacesConflict(
          incomingExclusive,
          exclusiveOf(accounts[k]),
        )) {
          continue;
        }
        final bool sharesIdentity = accounts[k].identities
            .toSet()
            .intersection(cleanIdentities.toSet())
            .isNotEmpty;
        final bool sharesLabel =
            cleanLabel != null && accounts[k].accountLabel == cleanLabel;
        if (sharesIdentity || sharesLabel) return true;
      }
      return false;
    }

    for (final Iterable<int> tier in <Iterable<int>>[
      identityHits,
      labelHits,
    ]) {
      final List<int> rest = tier
          .where((int i) => !accepted.contains(i))
          .where((int i) => !conflictsWithAccepted(i, accepted))
          .where((int i) => !ambiguousEntry(i))
          .toList();
      bool ambiguous = false;
      for (int x = 0; x < rest.length && !ambiguous; x++) {
        for (int y = x + 1; y < rest.length; y++) {
          if (_identityNamespacesConflict(
            exclusiveOf(accounts[rest[x]]),
            exclusiveOf(accounts[rest[y]]),
          )) {
            ambiguous = true;
            break;
          }
        }
      }
      if (!ambiguous) accepted.addAll(rest);
    }
    // 幸存者优先排他命中, 其次凭据, 再身份/label; 同级靠前。
    int survivor = -1;
    for (final Iterable<int> tier in <Iterable<int>>[
      exclusiveHits,
      keyHits,
      identityHits,
      labelHits,
    ]) {
      final List<int> inTier =
          tier.where(accepted.contains).toList()..sort();
      if (inTier.isNotEmpty) {
        survivor = inTier.first;
        break;
      }
    }
    // 本机无命中时认领云端同身份条目的 accountId (B-DISCONNECT):
    // 切 Hub 后重连同一真实账号不生成新 id 与云端幽灵双份,
    // 云端授权名单也随同名保留。快照读失败则退回新 id,
    // 列表合并时再按身份去重清理。
    String? adoptedCloudId;
    if (survivor < 0 && _cloud != null) {
      // 保存手势探活绕退避, 同 _explicitSaveRound 口径。
      final CloudConnectorSnapshot snap =
          await _cloud.snapshot(force: true);
      if (snap.ok) {
        for (final CloudConnectorAccount c
            in snap.accounts[def.id] ?? const <CloudConnectorAccount>[]) {
          if (_sameCloudIdentity(
            accountId: '',
            stableId: cleanStableId,
            identities: cleanIdentities,
            otherAccountId: c.accountId,
            otherStableId: c.stableId,
            otherIdentities: c.identities,
          )) {
            adoptedCloudId = c.accountId;
            break;
          }
        }
      }
    }
    final String accountId = survivor >= 0
        ? accounts[survivor].accountId
        : adoptedCloudId ??
              'acct-${now.microsecondsSinceEpoch.toRadixString(36)}';
    // 合并身份并集: 旧条目无身份时这次校验回填, 不丢已有
    // 身份; 本次带排他身份时该命名空间只留本次的值, 不
    // 累积冲突 id (修复前 A18 攒下的冲突频道 id 在此自愈)。
    final Set<String> merged = <String>{
      for (final int i in accepted) ...accounts[i].identities,
      ...cleanIdentities,
    };
    for (final String namespace in _exclusiveIdentityNamespaces) {
      final Set<String> incoming = cleanIdentities
          .where((String e) => e.startsWith('$namespace:'))
          .toSet();
      if (incoming.isNotEmpty) {
        merged.removeWhere(
          (String e) =>
              e.startsWith('$namespace:') && !incoming.contains(e),
        );
      }
    }
    final ThirdPartyAccount account = ThirdPartyAccount(
      accountId: accountId,
      accountLabel: cleanLabel,
      stableId: cleanStableId ??
          (survivor >= 0 ? accounts[survivor].stableId : null),
      identities: cleanThirdPartyIdentities(merged.toList()),
      connectedAt: now,
      baseUrl: survivor >= 0 ? accounts[survivor].baseUrl : null,
      // 基线只在 push 成功后推进 (B-ROTATE-R3 P1): 先保留
      // 幸存者旧基线落盘, 宕机期保存轮换 push 失败时基线
      // 不毒化, 恢复后 list 靠旧基线判定本机轮换重试传播;
      // 无幸存者基线为 null, 由下方 push 成功后建立。
      cloudFingerprint: key.isEmpty
          ? null
          : (survivor >= 0 ? accounts[survivor].cloudFingerprint : null),
    );
    final List<ThirdPartyAccount> kept = <ThirdPartyAccount>[];
    final List<String> removedIds = <String>[];
    for (int i = 0; i < accounts.length; i++) {
      if (i == survivor) {
        kept.add(account);
      } else if (accepted.contains(i)) {
        removedIds.add(accounts[i].accountId);
      } else {
        kept.add(accounts[i]);
      }
    }
    if (survivor < 0) kept.add(account);
    for (final String removedId in removedIds) {
      await _secrets.delete(_accountKeyKey(def.id, removedId));
    }
    if (key.isEmpty) {
      await _secrets.delete(_accountKeyKey(def.id, accountId));
    } else {
      await _secrets.write(_accountKeyKey(def.id, accountId), key);
    }
    await _writeAccounts(def, kept);
    await _clearLegacy(def);
    // 保存后单身份管线轮: key 非空走保存手势入口 (基线只在
    // Push 成功后由管线 SetBaseline 推进; cloud 不可达或
    // _cloud==null 走 A0 登记 repush explicitSave observed=null);
    // key 空走断开手势入口 (explicit disconnect 语义)。
    // 去重孤儿 removedIds 走 orphanCleanupAction 执行
    // (DeleteCredentialOnly, 失败保留计数, 不写身份墓碑)。
    final _ExecOutcome outcome;
    if (key.isEmpty) {
      outcome = await _explicitDisconnectRound(
        def,
        accountId: accountId,
        label: account.accountLabel,
        stableId: account.stableId,
        identities: account.identities,
        localAccount: account,
      );
    } else {
      outcome = await _explicitSaveRound(def, account, key);
    }
    for (final String removedId in removedIds) {
      if (removedId == accountId) continue;
      await _executeOrphanCleanup(
        outcome.cluster,
        removedId,
        outcome.cluster.toInput(null),
        null,
      );
    }
    final List<ThirdPartyAccount> current = await _readAccounts(def);
    return ThirdPartyConnection(def: def, accounts: current);
  }

  /// 某条目当前存的密钥 (per-account 槽)。
  Future<String?> _storedSecret(
    ThirdPartyConnectorDef def,
    ThirdPartyAccount account,
  ) async {
    final String? stored =
        await _secrets.read(_accountKeyKey(def.id, account.accountId));
    if (stored != null && stored.trim().isNotEmpty) return stored.trim();
    return null;
  }

  /// 断开单个账号: 只删这个账号的密钥与条目, 别的账号不受影响。
  /// 走断开手势入口逐身份管线轮 (含云端独有条目)。
  Future<void> disconnectAccount(
    ThirdPartyConnectorDef def,
    String accountId,
  ) async {
    final List<ThirdPartyAccount> accounts = await _readAccounts(def);
    ThirdPartyAccount? target;
    for (final ThirdPartyAccount a in accounts) {
      if (a.accountId == accountId) target = a;
    }
    await _explicitDisconnectRound(
      def,
      accountId: accountId,
      label: target?.accountLabel,
      stableId: target?.stableId,
      identities: target?.identities ?? const <String>[],
      localAccount: target,
    );
    // 本机条目无条件清 (含无密钥残留/索引残留)。
    await _secrets.delete(_accountKeyKey(def.id, accountId));
    final List<ThirdPartyAccount> rest = await _readAccounts(def);
    rest.removeWhere((ThirdPartyAccount a) => a.accountId == accountId);
    if (rest.isEmpty) {
      await _secrets.delete(_accountsKey(def.id));
      await _clearLegacy(def);
    } else {
      await _writeAccounts(def, rest);
    }
  }

  /// 断开这家全部账号 (兼容旧调用)。逐身份断开手势管线轮
  /// (含云端独有); 离线时云端独有未知, 通配意图保留遗留形状
  /// {accountId:'*'} 待展开 (target=null)。索引损坏枚举不到
  /// 账号时也 best-effort 按前缀删 per-account 密钥键, 再删
  /// 索引与旧键, 不留删不掉的孤儿密钥。
  Future<void> disconnect(ThirdPartyConnectorDef def) async {
    await _supersedeIntents(connectorId: def.id, kind: 'repush');
    final ({List<_Cluster> clusters, bool cloudOk}) collected =
        await _collectClusters(def);
    final List<_Cluster> clusters = collected.clusters;
    final bool cloudOk = collected.cloudOk;
    bool anyLocal = false;
    for (final _Cluster cluster in clusters) {
      final bool hasTarget = cluster.localAccount != null ||
          cluster.cloud != null ||
          cluster.rawEntries.isNotEmpty;
      if (!hasTarget) continue;
      if (cluster.localAccount != null) anyLocal = true;
      await _explicitDisconnectRound(
        def,
        accountId: cluster.accountId,
        label: cluster.label,
        stableId: cluster.stableId,
        identities: cluster.identities,
        localAccount: cluster.localAccount,
        precollected: cluster,
      );
    }
    if (!cloudOk && _cloud != null) {
      // Hub 宕机: 云端独有条目未知, 通配落队列恢复后展开。
      await _registerWildcardDelete(def.id);
    } else if (!cloudOk && _cloud == null && anyLocal) {
      // 纯本机模式无云端独有概念, 不登记通配; 各身份 A0
      // delete 意图已由管线登记, 日后启用云同步时承接。
    }
    await _deleteAccountKeysByPrefix(def.id);
    await _secrets.delete(_accountsKey(def.id));
    await _clearLegacy(def);
  }


  /// 供本机后续调用取密钥 (只在本机进程内使用, 不外发 Hub)。
  /// 不指定账号时取第一个账号的密钥。
  Future<String?> readKey(String connectorId, {String? accountId}) async {
    final ThirdPartyConnectorDef? def = thirdPartyDefById(connectorId);
    // comingSoon 家不读回任何残留密钥 (清理走 disconnect)。
    if (def == null || !def.canConnect) return null;
    final List<ThirdPartyAccount> accounts = await _readAccounts(def);
    final String? target =
        accountId ?? (accounts.isEmpty ? null : accounts.first.accountId);
    if (target == null) return null;
    return _secrets.read(_accountKeyKey(def.id, target));
  }
}

/// 队列意图条目解析形 (#342 新结构): {qid:int(新)/string(遗留),
/// kind:'delete'|'repush'(缺省 delete 遗留), connectorId,
/// accountId, label?, stableId?, identities?, targetFingerprint?,
/// observedTombStamp?, origin?}。
class _IntentEntry {
  const _IntentEntry({
    required this.raw,
    required this.qid,
    required this.kind,
    required this.connectorId,
    required this.accountId,
    required this.label,
    required this.stableId,
    required this.identities,
    required this.targetFingerprint,
    required this.observedTombStamp,
    required this.origin,
    required this.corrupt,
  });

  final Map<String, Object?> raw;
  final int qid;
  final String kind;
  final String connectorId;
  final String accountId;
  final String? label;
  final String? stableId;
  final List<String> identities;
  final String? targetFingerprint;
  final int? observedTombStamp;
  final String? origin;
  final bool corrupt;
}

/// 单身份采集簇: local/cloud/墓碑对/intent 对齐结果, 供
/// adjudicate 输入与执行器上下文 (登记身份字段/展示映射)。
class _Cluster {
  _Cluster({
    required this.def,
    required this.cloudOk,
    required this.corrupt,
    required this.wildcardQids,
  });

  final ThirdPartyConnectorDef def;
  final bool cloudOk;
  final bool corrupt;
  final Set<int> wildcardQids;
  final List<({String id, String? stable, List<String> ids})> members =
      <({String id, String? stable, List<String> ids})>[];
  ThirdPartyAccount? localAccount;
  String? localKey;
  final List<ThirdPartyAccount> extraLocals = <ThirdPartyAccount>[];
  CloudConnectorAccount? cloud;
  final List<CloudConnectorAccount> orphanClouds =
      <CloudConnectorAccount>[];
  final List<CloudConnectorTombstone> pairRecords =
      <CloudConnectorTombstone>[];
  final List<_IntentEntry> rawEntries = <_IntentEntry>[];
  final List<SyncIntent> rawIntents = <SyncIntent>[];
  final Set<int> fromWildcardQids = <int>{};
  String? syntheticAccountId;
  String? syntheticLabel;
  String? syntheticStableId;
  List<String> syntheticIdentities = const <String>[];

  String accountId = '';
  String? label;
  String? stableId;
  List<String> identities = const <String>[];
  IdentityFields identityFields = const IdentityFields();
  TombstonePair pair = const TombstonePair.knownEmpty();
  String? pairAccountId;
  final Map<String, TombstonePair> pairByAccountId =
      <String, TombstonePair>{};

  void finalize() {
    for (final CloudConnectorTombstone t in pairRecords) {
      pairByAccountId[t.accountId] =
          ThirdPartyConnectorStore._pairOf(t);
    }
    if (pairRecords.isNotEmpty) {
      final List<CloudConnectorTombstone> sorted =
          <CloudConnectorTombstone>[...pairRecords]
            ..sort((CloudConnectorTombstone x, CloudConnectorTombstone y) {
              // eff 最大对; pairKnown=false 未知对排最前 (安全侧)。
              if (x.pairKnown != y.pairKnown) {
                return x.pairKnown ? 1 : -1;
              }
              return (y.eff ?? -1).compareTo(x.eff ?? -1);
            });
      pair = ThirdPartyConnectorStore._pairOf(sorted.first);
      pairAccountId = sorted.first.accountId;
    } else if (cloudOk) {
      // 云快照在场但该身份无墓碑对记录: pairKnown=false 未知
      // (双记录皆 absent), 不读作 known-empty。仅本机/意图簇
      // 且云端从未见过该身份时同样未知, 管线 C2 守卫承接;
      // 显式保存 A2 不受守卫挡。
      pair = const TombstonePair.absent();
    }
    final ThirdPartyAccount? local = localAccount;
    final CloudConnectorAccount? cloudAccount = cloud;
    accountId = syntheticAccountId ??
        local?.accountId ??
        cloudAccount?.accountId ??
        pairAccountId ??
        (rawEntries.isNotEmpty
            ? rawEntries.first.accountId
            : (members.isNotEmpty ? members.first.id : ''));
    if (local != null) {
      label = local.accountLabel;
      stableId = local.stableId;
      identities = local.identities;
    } else if (cloudAccount != null) {
      label = cloudAccount.label;
      stableId = cloudAccount.stableId;
      identities = cloudAccount.identities;
    } else if (pairRecords.isNotEmpty) {
      final CloudConnectorTombstone t = pairRecords.firstWhere(
        (CloudConnectorTombstone e) => e.accountId == pairAccountId,
        orElse: () => pairRecords.first,
      );
      label = t.label;
      stableId = t.stableId;
      identities = t.identities;
    } else if (rawEntries.isNotEmpty) {
      label = rawEntries.first.label;
      stableId = rawEntries.first.stableId;
      identities = rawEntries.first.identities;
    } else {
      label = syntheticLabel;
      stableId = syntheticStableId;
      identities = syntheticIdentities;
    }
    identityFields =
        ThirdPartyConnectorStore._identityFields(stableId, identities);
    for (final _IntentEntry e in rawEntries) {
      rawIntents.add(ThirdPartyConnectorStore._toSyncIntent(e));
    }
  }

  AccountInput toInput(ExplicitAction? explicit) {
    final ThirdPartyAccount? local = localAccount;
    LocalEntry? localEntry;
    if (local != null && localKey != null && localKey!.isNotEmpty) {
      localEntry = LocalEntry(
        identity: ThirdPartyConnectorStore._identityFields(
          local.stableId,
          local.identities,
        ),
        accountId: local.accountId,
        fingerprint: ConnectorCloudSync.fingerprintOf(localKey!),
        cloudFingerprint: local.cloudFingerprint,
      );
    }
    CloudEntry? cloudEntry;
    final CloudConnectorAccount? c = cloud;
    if (c != null && cloudOk) {
      cloudEntry = CloudEntry(
        identity: ThirdPartyConnectorStore._identityFields(
          c.stableId,
          c.identities,
        ),
        accountId: c.accountId,
        fingerprint: c.fingerprint ?? '',
        serverStamp: c.version,
        expired: c.expired,
        hasGrant: c.agentIds.isNotEmpty,
        badShape:
            !c.usable && !c.expired && c.agentIds.isNotEmpty,
      );
    }
    return AccountInput(
      identity: identityFields,
      local: localEntry,
      cloud: cloudEntry,
      tombstonePair: pair,
      rawIntents: rawIntents,
      explicit: explicit,
      cloudOk: cloudOk,
    );
  }
}

/// 执行器一轮结果 (展示映射与手势入口共用)。
class _ExecOutcome {
  const _ExecOutcome({
    required this.cluster,
    required this.displays,
    required this.deletedLocal,
    required this.cloudDeleted,
    required this.allOk,
    required this.identityChanged,
    required this.baseline,
    required this.cell,
  });

  final _Cluster cluster;
  final List<DisplayAction> displays;
  final bool deletedLocal;
  final bool cloudDeleted;
  final bool allOk;
  final bool identityChanged;
  final String? baseline;
  final String cell;
}


