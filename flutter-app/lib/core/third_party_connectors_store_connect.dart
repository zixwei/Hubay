part of 'third_party_connectors.dart';

/// 第 3 批七家 + 第 5 批四家 + 通讯类 7 家: 展示值 (邮箱/组织名/
/// 套餐/显示名/全名/Bot 名) 不是身份, 必须带稳定 id 才落盘,
/// 旧条目只认凭据证明收编, 不走 label 合并。
const Set<String> _stableIdentityConnectorIds = <String>{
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

mixin _ThirdPartyStoreConnect on _ThirdPartyConnectorStoreCore {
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
}
