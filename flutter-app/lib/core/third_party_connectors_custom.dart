part of 'third_party_connectors.dart';

class CustomConnector {
  const CustomConnector({
    required this.id,
    required this.name,
    this.description = '',
    this.baseUrl = '',
    this.iconBase64,
    this.accounts = const <ThirdPartyAccount>[],
  });

  final String id;
  final String name;
  final String description;

  /// 服务地址 (可选, 如 https://api.example.com), 只作记录与展示。
  final String baseUrl;

  /// 用户上传图标的 base64 (png/jpg), 为空用默认图标。
  final String? iconBase64;

  /// 已连接账号列表 (可多个, 每账号独立密钥)。
  final List<ThirdPartyAccount> accounts;

  bool get connected => accounts.isNotEmpty;

  CustomConnector copyWith({List<ThirdPartyAccount>? accounts}) {
    return CustomConnector(
      id: id,
      name: name,
      description: description,
      baseUrl: baseUrl,
      iconBase64: iconBase64,
      accounts: accounts ?? this.accounts,
    );
  }

  Map<String, Object?> toJson() => <String, Object?>{
    'id': id,
    'name': name,
    'description': description,
    'baseUrl': baseUrl,
    if (iconBase64 != null) 'iconBase64': iconBase64,
    'accounts': accounts
        .map(
          (ThirdPartyAccount a) => <String, Object?>{
            'id': a.accountId,
            if (a.accountLabel != null) 'label': a.accountLabel,
            if (a.stableId != null) 'stableId': a.stableId,
            if (a.identities.isNotEmpty) 'identities': a.identities,
            if (a.connectedAt != null) 'at': a.connectedAt!.toIso8601String(),
          },
        )
        .toList(),
  };

  static CustomConnector? fromJson(Object? data) {
    if (data is! Map) return null;
    final Object? id = data['id'];
    final Object? name = data['name'];
    if (id is! String || id.isEmpty || name is! String || name.isEmpty) {
      return null;
    }
    String text(Object? v) => v is String ? v : '';
    final Object? icon = data['iconBase64'];
    final Object? rawAccounts = data['accounts'];
    final List<ThirdPartyAccount> accounts = <ThirdPartyAccount>[];
    if (rawAccounts is List) {
      for (final Object? item in rawAccounts) {
        if (item is! Map) continue;
        final Object? aid = item['id'];
        if (aid is! String || aid.isEmpty) continue;
        final Object? label = item['label'];
        final Object? stableId = item['stableId'];
        final Object? at = item['at'];
        accounts.add(
          ThirdPartyAccount(
            accountId: aid,
            accountLabel:
                cleanThirdPartyLabel(label is String ? label : null),
            stableId: cleanThirdPartyStableId(
              stableId is String ? stableId : null,
            ),
            identities: cleanThirdPartyIdentities(item['identities']),
            connectedAt: DateTime.tryParse(at is String ? at : ''),
          ),
        );
      }
    }
    return CustomConnector(
      id: id,
      name: name,
      description: text(data['description']),
      baseUrl: text(data['baseUrl']),
      iconBase64: icon is String && icon.isNotEmpty ? icon : null,
      accounts: accounts,
    );
  }
}

/// 自定义连接器存储: 定义列表 + 每账号一把密钥, 全在本机安全存储。
class CustomConnectorStore {
  CustomConnectorStore({SecretStore? secrets})
    : _secrets = secrets ?? FlutterSecureSecretStore();

  final SecretStore _secrets;

  static const String _defsKey = 'custom_connectors.defs';
  static String _keyKey(String id) => 'custom_connectors.$id.key';
  static String _accountKeyKey(String id, String accountId) =>
      'custom_connectors.$id.account.$accountId.key';

  /// 图标 base64 上限 (约 384KB 原图), 防安全存储塞爆。
  static const int maxIconBase64Length = 512 * 1024;

  Future<List<CustomConnector>> _readDefs() async {
    final String? raw = await _secrets.read(_defsKey);
    if (raw == null || raw.trim().isEmpty) return <CustomConnector>[];
    try {
      final Object? decoded = jsonDecode(raw);
      if (decoded is! List) return <CustomConnector>[];
      return decoded
          .map(CustomConnector.fromJson)
          .whereType<CustomConnector>()
          .toList();
    } catch (_) {
      return <CustomConnector>[];
    }
  }

  Future<void> _writeDefs(List<CustomConnector> defs) {
    return _secrets.write(
      _defsKey,
      jsonEncode(defs.map((CustomConnector d) => d.toJson()).toList()),
    );
  }

  Future<List<CustomConnector>> list() async {
    return _readDefs();
  }

  /// 新建自定义连接器; [key] 非空时同时保存密钥 (即已连接)。
  Future<CustomConnector> add({
    required String name,
    String description = '',
    String baseUrl = '',
    String? iconBase64,
    String key = '',
    String accountLabel = '',
  }) async {
    final String trimmedName = name.trim();
    if (trimmedName.isEmpty) {
      throw ThirdPartyConnectException(tr('请先填工具名称'));
    }
    if (iconBase64 != null && iconBase64.length > maxIconBase64Length) {
      throw ThirdPartyConnectException(tr('图标图片太大了, 换一张小一点的'));
    }
    final List<CustomConnector> defs = await _readDefs();
    final String id =
        'custom-${DateTime.now().microsecondsSinceEpoch.toRadixString(36)}';
    final CustomConnector def = CustomConnector(
      id: id,
      name: trimmedName,
      description: description.trim(),
      baseUrl: baseUrl.trim(),
      iconBase64: iconBase64,
    );
    if (key.trim().isNotEmpty) {
      final String accountId =
          'acct-${DateTime.now().microsecondsSinceEpoch.toRadixString(36)}';
      final CustomConnector withAccount = def.copyWith(
        accounts: <ThirdPartyAccount>[
          ThirdPartyAccount(
            accountId: accountId,
            accountLabel: cleanThirdPartyLabel(accountLabel),
            connectedAt: DateTime.now(),
          ),
        ],
      );
      defs.add(withAccount);
      await _writeDefs(defs);
      await _secrets.write(_accountKeyKey(id, accountId), key.trim());
      return withAccount;
    }
    defs.add(def);
    await _writeDefs(defs);
    return def;
  }

  /// 再连接一个账号 (或第一个): 新增独立条目与密钥。
  Future<void> connect(
    String id,
    String rawKey, {
    String accountLabel = '',
  }) async {
    final String key = rawKey.trim();
    if (key.isEmpty) {
      throw ThirdPartyConnectException(tr('请先粘贴密钥'));
    }
    final List<CustomConnector> defs = await list();
    final int index = defs.indexWhere((CustomConnector d) => d.id == id);
    if (index < 0) {
      throw ThirdPartyConnectException(tr('这个自定义工具不存在了'));
    }
    final String accountId =
        'acct-${DateTime.now().microsecondsSinceEpoch.toRadixString(36)}';
    final List<ThirdPartyAccount> accounts =
        List<ThirdPartyAccount>.of(defs[index].accounts)..add(
          ThirdPartyAccount(
            accountId: accountId,
            accountLabel: cleanThirdPartyLabel(accountLabel),
            connectedAt: DateTime.now(),
          ),
        );
    defs[index] = defs[index].copyWith(accounts: accounts);
    await _writeDefs(defs);
    await _secrets.write(_accountKeyKey(id, accountId), key);
  }

  /// 断开单个账号; 不指定时断开全部。定义保留, 需要时重新粘贴。
  Future<void> disconnect(String id, {String? accountId}) async {
    final List<CustomConnector> defs = await list();
    final int index = defs.indexWhere((CustomConnector d) => d.id == id);
    if (index < 0) return;
    final List<ThirdPartyAccount> removed = accountId == null
        ? defs[index].accounts
        : defs[index].accounts
              .where((ThirdPartyAccount a) => a.accountId == accountId)
              .toList();
    for (final ThirdPartyAccount a in removed) {
      await _secrets.delete(_accountKeyKey(id, a.accountId));
    }
    await _secrets.delete(_keyKey(id));
    final List<ThirdPartyAccount> kept = accountId == null
        ? <ThirdPartyAccount>[]
        : defs[index].accounts
              .where((ThirdPartyAccount a) => a.accountId != accountId)
              .toList();
    defs[index] = defs[index].copyWith(accounts: kept);
    await _writeDefs(defs);
  }

  /// 删除: 定义与全部账号密钥一起删。
  Future<void> delete(String id) async {
    final List<CustomConnector> defs = await list();
    for (final CustomConnector d in defs.where(
      (CustomConnector d) => d.id == id,
    )) {
      for (final ThirdPartyAccount a in d.accounts) {
        await _secrets.delete(_accountKeyKey(id, a.accountId));
      }
    }
    defs.removeWhere((CustomConnector d) => d.id == id);
    await _writeDefs(defs);
    await _secrets.delete(_keyKey(id));
  }

  Future<String?> readKey(String id, {String? accountId}) async {
    if (accountId != null) {
      return _secrets.read(_accountKeyKey(id, accountId));
    }
    final List<CustomConnector> defs = await list();
    for (final CustomConnector d in defs) {
      if (d.id == id && d.accounts.isNotEmpty) {
        return readKey(id, accountId: d.accounts.first.accountId);
      }
    }
    return null;
  }
}

final Provider<CustomConnectorStore> customConnectorStoreProvider =
    Provider<CustomConnectorStore>((ref) => CustomConnectorStore());
