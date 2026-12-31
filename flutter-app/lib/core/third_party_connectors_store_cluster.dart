part of 'third_party_connectors.dart';

mixin _ThirdPartyStoreCluster on _ThirdPartyConnectorStoreCore {
  /// 身份聚类: local/cloud/墓碑对/intent 按 _sameCloudIdentity
  /// 单点对齐成簇。cloud 同身份多条取最高 version, 其余进
  /// orphanClouds 待 orphanCleanupAction; 墓碑对多条取 eff 最大
  /// (pairKnown=false 的未知对排最前, 安全侧); 通配 delete 意图
  /// 按 R-LEGACY 展开规则展开: 只展开云端独有且本机无同身份
  /// 带密钥者, target=该云 fingerprint, 本机已重连者不展开
  /// (防遗留通配误杀重连, 见 integration_notes 歧义)。
  @override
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
  @override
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

  @override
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

  @override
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
  @override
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
  @override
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
  @override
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

  @override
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

  @override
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
  @override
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
  @override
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
}
