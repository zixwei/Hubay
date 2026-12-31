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

/// 存储核心: 字段与跨域方法声明。域实现拆在
/// third_party_connectors_store_{local,pending,cluster,
/// execute,connect,save}.dart 的 mixin 里 (move-only,
/// 公开 API 不变)。
abstract class _ThirdPartyConnectorStoreCore {
  _ThirdPartyConnectorStoreCore({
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

  Future<List<ThirdPartyAccount>> _readAccounts(
    ThirdPartyConnectorDef def,
  );
  Future<void> _writeAccounts(
    ThirdPartyConnectorDef def,
    List<ThirdPartyAccount> accounts,
  );
  Future<void> _clearLegacy(ThirdPartyConnectorDef def);
  Future<bool> _hasStoredResidue(
    ThirdPartyConnectorDef def,
    List<ThirdPartyAccount> accounts,
  );
  Future<void> _deleteAccountKeysByPrefix(String id);
  Future<ThirdPartyConnection> _connection(
    ThirdPartyConnectorDef def,
  );
  Future<void> _purgeRemovedConnectors();
  Future<List<Map<String, Object?>>> _readPendingDeletes();
  void _countSync(String name);
  Future<int?> _registerIntentDraft({
    required _Cluster cluster,
    required IntentDraft draft,
    required Set<int> expectedQids,
  });
  Future<void> _clearIntentQids(String connectorId, Set<int> qids);
  Future<void> _supersedeIntents({
    required String connectorId,
    required String kind,
    String? accountId,
    String? stableId,
    List<String> identities,
  });
  Future<void> _registerWildcardDelete(String connectorId);
  List<_Cluster> _buildClusters({
    required ThirdPartyConnectorDef def,
    required List<({ThirdPartyAccount account, String? key})> locals,
    required CloudConnectorSnapshot? snap,
    required List<Map<String, Object?>> queue,
  });
  Future<({List<_Cluster> clusters, bool cloudOk})> _collectClusters(
    ThirdPartyConnectorDef def, {
    bool forceSnapshot,
  });
  _Cluster? _findClusterFor(
    List<_Cluster> clusters, {
    required String accountId,
    String? stableId,
    List<String> identities,
  });
  _Cluster _syntheticCluster({
    required ThirdPartyConnectorDef def,
    required String accountId,
    String? label,
    String? stableId,
    List<String> identities,
    ThirdPartyAccount? localAccount,
    String? localKey,
    required bool cloudOk,
    bool corrupt, // ignore: unused_element_parameter
    Set<int> wildcardQids, // ignore: unused_element_parameter
  });
  Future<LocalRecheck> _localRecheck(_Cluster cluster);
  Future<CloudRecheck> _cloudRecheck(_Cluster cluster);
  AccountInput _vetoSnapshot(_Cluster cluster, AccountInput input);
  Future<bool> _deleteLocalEntry(_Cluster cluster);
  Future<bool> _setBaselineEntry(
    _Cluster cluster,
    String fingerprint,
  );
  Future<void> _applyFallback(
    _Cluster cluster,
    SyncAction action,
    Set<int> expectedQids,
  );
  Future<void> _executeOrphanCleanup(
    _Cluster cluster,
    String orphanAccountId,
    AccountInput input,
    Set<int>? expectedQids,
  );
  Future<_ExecOutcome> _executeCluster(
    _Cluster cluster, {
    ExplicitAction? explicit, // ignore: unused_element_parameter
    bool allowRerun, // ignore: unused_element_parameter
  });
  Future<_ExecOutcome> _explicitSaveRound(
    ThirdPartyConnectorDef def,
    ThirdPartyAccount account,
    String key,
  );
  Future<_ExecOutcome> _explicitDisconnectRound(
    ThirdPartyConnectorDef def, {
    required String accountId,
    String? label,
    String? stableId,
    List<String> identities,
    ThirdPartyAccount? localAccount,
    _Cluster? precollected,
  });
  Future<ThirdPartyConnection> _saveAccount(
    ThirdPartyConnectorDef def,
    String key, {
    required String? label,
    String? stableId,
    List<String> identities,
  });
  Future<String?> _storedSecret(
    ThirdPartyConnectorDef def,
    ThirdPartyAccount account,
  );
}

class ThirdPartyConnectorStore extends _ThirdPartyConnectorStoreCore
    with
        _ThirdPartyStoreLocal,
        _ThirdPartyStorePending,
        _ThirdPartyStoreCluster,
        _ThirdPartyStoreExecute,
        _ThirdPartyStoreConnect,
        _ThirdPartyStoreSave {
  ThirdPartyConnectorStore({
    super.secrets,
    super.verifier,
    super.cloudSync,
  });
}
