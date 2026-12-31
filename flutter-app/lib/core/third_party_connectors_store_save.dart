part of 'third_party_connectors.dart';

mixin _ThirdPartyStoreSave on _ThirdPartyConnectorStoreCore {
  @override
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
  @override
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
