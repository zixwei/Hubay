part of 'connector_cloud_sync_test.dart';

// move-only 拆分: R5/R6 补推/意图矩阵 (原文件 1829-2434 行逐字搬移)。
void _registerCloudSyncR5R6Tests() {
  test('R5-1 repush failure keeps reconnect alive until converge '
      '(B-REPUSH-R5 matrix)', () async {
    // C1 窗口 x {非通配, 通配}: 保存 PUT 落在 remove 删凭据
    // 前, 补推 PUT 瞬时失败。同轮裁决不得判死本机密钥,
    // 补推意图留队; 失败清除后下一轮收敛。
    for (final bool wildcard in <bool>[false, true]) {
      final _FakeApi api = _FakeApi();
      final ConnectorCloudSync sync = ConnectorCloudSync(api);
      await sync.pushAccount(
        connectorId: 'github',
        accountId: 'a1',
        key: 'tok-old',
        stableId: 'gh-42',
        version: 1000,
      );
      await sync.pushAccount(
        connectorId: 'github',
        accountId: 'a2',
        key: 'tok-other',
        stableId: 'gh-99',
        version: 1000,
      );
      final _MemorySecretStore secrets = _MemorySecretStore();
      secrets.data['third_party_connector.pending_cloud_deletes'] =
          jsonEncode(<Map<String, Object?>>[
        <String, Object?>{
          'qid': 'q1',
          'connectorId': 'github',
          'accountId': wildcard ? '*' : 'a1',
          if (!wildcard) 'stableId': 'gh-42',
          // #342 迁移: 新世界 delete 意图带 target 上下文。
          if (!wildcard)
            'targetFingerprint':
                ConnectorCloudSync.fingerprintOf('tok-old'),
        },
      ]);
      api.onPut = (String name) {
        if (name == 'connector-tombstone.github.a1') {
          api.onPut = null;
          // 重连保存本机落盘 + 云端 PUT 已落地, 随后 remove
          // 删掉云端凭据, 补推 PUT 瞬时失败。
          _seedLocal(secrets, key: 'tok-back', stableId: 'gh-42');
          api.vault['connector.github.a1'] =
              '{"key":"tok-back","stable_id":"gh-42","version":2,'
              '"fingerprint":"${ConnectorCloudSync.fingerprintOf('tok-back')}"}';
          api.updatedAt['connector.github.a1'] = api.serverNow;
          api.failPutNames.add('connector.github.a1');
        }
      };
      final ThirdPartyConnection during =
          await _github(_store(secrets, api));
      expect(
        during.accounts.any((ThirdPartyAccount a) =>
            a.accountId == 'a1' && a.cloudPendingSync),
        isTrue,
        reason: 'wildcard=$wildcard same-round adjudication survives',
      );
      expect(
        secrets.data['third_party_connector.github.account.a1.key'],
        'tok-back',
        reason: 'wildcard=$wildcard local key not cleared',
      );
      expect(api.vault.containsKey('connector.github.a1'), isFalse,
          reason: 'wildcard=$wildcard remove deleted cloud credential');
      expect(
        secrets.data['third_party_connector.pending_cloud_deletes'],
        contains('repush'),
        reason: 'wildcard=$wildcard repush intent persisted',
      );
      if (wildcard) {
        expect(api.vault.containsKey('connector.github.a2'), isFalse,
            reason: 'wildcard still deletes cloud-only a2');
      }
      api.failPutNames.clear();
      final ThirdPartyConnection after =
          await _github(_store(secrets, api));
      expect(api.vault['connector.github.a1'], contains('tok-back'),
          reason: 'wildcard=$wildcard repush converges next round');
      // #342 迁移: Push 不链清墓碑, 下一轮保留格 fold 清除。
      expect(
          api.vault.containsKey('connector-tombstone.github.a1'), isTrue,
          reason: 'wildcard=$wildcard push does not chain-clear');
      await _github(_store(secrets, api));
      expect(
          api.vault.containsKey('connector-tombstone.github.a1'), isFalse,
          reason: 'wildcard=$wildcard tombstone cleared next round');
      expect(
        secrets.data['third_party_connector.pending_cloud_deletes'],
        isNull,
        reason: 'wildcard=$wildcard intent settled after success',
      );
      expect(
        after.accounts.any((ThirdPartyAccount a) =>
            a.accountId == 'a1' && !a.cloudPendingSync),
        isTrue,
        reason: 'wildcard=$wildcard',
      );
    }
    // 密钥读空变体: liveLocal 见到密钥, 紧接着 _storedSecret
    // 读空。不得静默放弃结算, 意图留队同轮存活后收敛。
    final _FakeApi api = _FakeApi();
    await ConnectorCloudSync(api).pushAccount(
      connectorId: 'github',
      accountId: 'a1',
      key: 'tok-old',
      stableId: 'gh-42',
      version: 1000,
    );
    final _MemorySecretStore secrets = _MemorySecretStore();
    secrets.data['third_party_connector.pending_cloud_deletes'] =
        jsonEncode(<Map<String, Object?>>[
      <String, Object?>{
        'qid': 'q1',
        'connectorId': 'github',
        'accountId': 'a1',
        'stableId': 'gh-42',
        // #342 迁移: 新世界 delete 意图带 target 上下文。
        'targetFingerprint':
            ConnectorCloudSync.fingerprintOf('tok-old'),
      },
    ]);
    api.onPut = (String name) {
      if (name == 'connector-tombstone.github.a1') {
        api.onPut = null;
        _seedLocal(secrets, key: 'tok-back', stableId: 'gh-42');
        // #342 重校准: aftermath 救回重读 + 重跑采集各读
        // 一次密钥, 第 3 次 (Push 执行前重查) 读空。
        secrets.nullAfterReads[
            'third_party_connector.github.account.a1.key'] = 2;
      }
    };
    final ThirdPartyConnection during =
        await _github(_store(secrets, api));
    expect(
      during.accounts.any((ThirdPartyAccount a) => a.accountId == 'a1'),
      isTrue,
      reason: 'key-read-empty same-round survives',
    );
    expect(
      secrets.data['third_party_connector.github.account.a1.key'],
      'tok-back',
    );
    expect(
      secrets.data['third_party_connector.pending_cloud_deletes'],
      contains('repush'),
    );
    secrets.nullAfterReads.clear();
    await _github(_store(secrets, api));
    expect(api.vault['connector.github.a1'], contains('tok-back'),
        reason: 'key readable again repush converges');
    expect(
      secrets.data['third_party_connector.pending_cloud_deletes'],
      isNull,
    );
  });

  test('R5-2 equal-stamp credential delete failure retries '
      '(B-DELETE-RETRY-R5 matrix)', () async {
    // 单元面: 删凭据 500 返回 false, 404 视为成功。
    final _FakeApi api = _FakeApi();
    final ConnectorCloudSync sync = ConnectorCloudSync(api);
    await sync.pushAccount(
      connectorId: 'github',
      accountId: 'a1',
      key: 'tok-old',
      stableId: 'gh-42',
      version: 1000,
    );
    api.failDeleteNames.add('connector.github.a1');
    expect(await sync.removeAccount('github', 'a1', stableId: 'gh-42'),
        isFalse);
    expect(api.vault.containsKey('connector.github.a1'), isTrue);
    api.failDeleteNames.clear();
    expect(await sync.removeAccount('github', 'a1', stableId: 'gh-42'),
        isTrue);
    expect(api.vault.containsKey('connector.github.a1'), isFalse);
    expect(await sync.removeAccount('github', 'a9'), isTrue,
        reason: 'credential 404 is delete success');
    // 队列面: 等戳 + 删凭据瞬时失败, 条目留队; 重试重 PUT
    // 墓碑拿严格更新戳后删除收敛, 意图不丢失。
    final _FakeApi api2 = _FakeApi();
    await ConnectorCloudSync(api2).pushAccount(
      connectorId: 'github',
      accountId: 'a1',
      key: 'tok-old',
      stableId: 'gh-42',
      version: 1000,
    );
    final _MemorySecretStore secrets = _MemorySecretStore();
    secrets.data['third_party_connector.pending_cloud_deletes'] =
        jsonEncode(<Map<String, Object?>>[
      <String, Object?>{
        'qid': 'q1',
        'connectorId': 'github',
        'accountId': 'a1',
        'stableId': 'gh-42',
        // #342 迁移: 新世界 delete 意图带 target 上下文,
        // 遗留 target=null 对云非空过期不执行删除。
        'targetFingerprint':
            ConnectorCloudSync.fingerprintOf('tok-old'),
      },
    ]);
    api2.failDeleteNames.add('connector.github.a1');
    api2.onPut = (String name) {
      if (name == 'connector-tombstone.github.a1') {
        // ms 截断等戳: 墓碑戳与凭据戳相等, 平局凭据赢,
        // 删凭据失败时账号暂存活但删除意图必须留队。
        api2.updatedAt[name] = api2.updatedAt['connector.github.a1']!;
      }
    };
    await _github(_store(secrets, api2));
    expect(api2.vault.containsKey('connector.github.a1'), isTrue,
        reason: 'equal-stamp credential survives failed delete');
    expect(
      secrets.data['third_party_connector.pending_cloud_deletes'],
      contains('q1'),
      reason: 'delete intent retained for retry',
    );
    api2.failDeleteNames.clear();
    api2.onPut = null;
    final ThirdPartyConnection after =
        await _github(_store(secrets, api2));
    expect(api2.vault.containsKey('connector.github.a1'), isFalse,
        reason: 'retry re-PUT tombstone and deletes credential');
    expect(after.accounts, isEmpty);
    expect(
      secrets.data['third_party_connector.pending_cloud_deletes'],
      isNull,
    );
    // 留出兄弟面: remove 删凭据失败期间重连, 补推成功结算
    // 待删条目, 重连不被等戳墓碑杀。
    final _FakeApi api3 = _FakeApi();
    await ConnectorCloudSync(api3).pushAccount(
      connectorId: 'github',
      accountId: 'a1',
      key: 'tok-old',
      stableId: 'gh-42',
      version: 1000,
    );
    final _MemorySecretStore secrets3 = _MemorySecretStore();
    secrets3.data['third_party_connector.pending_cloud_deletes'] =
        jsonEncode(<Map<String, Object?>>[
      <String, Object?>{
        'qid': 'q1',
        'connectorId': 'github',
        'accountId': 'a1',
        'stableId': 'gh-42',
        // #342 迁移: 新世界 delete 意图带 target 上下文,
        // 遗留 target=null 对云非空过期不执行删除。
        'targetFingerprint':
            ConnectorCloudSync.fingerprintOf('tok-old'),
      },
    ]);
    api3.failDeleteNames.add('connector.github.a1');
    api3.onPut = (String name) {
      if (name == 'connector-tombstone.github.a1') {
        api3.onPut = null;
        _seedLocal(secrets3, key: 'tok-back', stableId: 'gh-42');
        api3.vault['connector.github.a1'] =
            '{"key":"tok-back","stable_id":"gh-42","version":2,'
            '"fingerprint":"${ConnectorCloudSync.fingerprintOf('tok-back')}"}';
        api3.updatedAt['connector.github.a1'] = api3.serverNow;
      }
    };
    final ThirdPartyConnection held =
        await _github(_store(secrets3, api3));
    expect(
      held.accounts.any((ThirdPartyAccount a) => a.accountId == 'a1'),
      isTrue,
    );
    expect(api3.vault['connector.github.a1'], contains('tok-back'));
    expect(
      secrets3.data['third_party_connector.pending_cloud_deletes'],
      isNull,
      reason: 'repush success settles despite remove failure',
    );
  });

  test('R6-1 repush intent never rolls back other-device rotation '
      '(B-REPUSH-ROTATE-R6 matrix)', () async {
    // 意图在场 x 基线 {旧指纹, 空} x 云端 {他机轮换, 本机
    // 轮换面, 墓碑 dead}: 他机轮换云胜+意图清+降级; 本机
    // 轮换 (云==基线) 合法补推不误拦; dead 自由补推恢复。
    int cloudWon = 0;
    int legitPushed = 0;
    for (final bool withBaseline in <bool>[true, false]) {
      final _FakeApi api = _FakeApi();
      await ConnectorCloudSync(api).pushAccount(
        connectorId: 'github',
        accountId: 'a1',
        key: 'tok-rotated',
        stableId: 'gh-42',
        version: 2000,
      );
      final _MemorySecretStore secrets = _MemorySecretStore();
      _seedLocal(
        secrets,
        key: 'tok-old',
        stableId: 'gh-42',
        cloudFingerprint: withBaseline
            ? ConnectorCloudSync.fingerprintOf('tok-old')
            : null,
      );
      secrets.data['third_party_connector.pending_cloud_deletes'] =
          jsonEncode(<Map<String, Object?>>[
        <String, Object?>{
          'qid': 'q1',
          'kind': 'repush',
          'connectorId': 'github',
          'accountId': 'a1',
          'stableId': 'gh-42',
        },
      ]);
      final ThirdPartyConnection github =
          await _github(_store(secrets, api));
      expect(api.vault['connector.github.a1'], contains('tok-rotated'),
          reason: 'baseline=$withBaseline cloud rotation not rolled back');
      expect(
        secrets.data['third_party_connector.pending_cloud_deletes'],
        isNull,
        reason: 'baseline=$withBaseline intent settled cloud-wins',
      );
      expect(github.accounts.single.cloudDegraded, isTrue,
          reason: 'baseline=$withBaseline local marked degraded');
      expect(
        secrets.data['third_party_connector.github.account.a1.key'],
        'tok-old',
        reason: 'baseline=$withBaseline local key kept',
      );
      cloudWon++;
    }
    expect(cloudWon, 2);
    // 合法面: 云==基线, 本机已轮换, 意图补推必须推。
    final _FakeApi api2 = _FakeApi();
    await ConnectorCloudSync(api2).pushAccount(
      connectorId: 'github',
      accountId: 'a1',
      key: 'tok-old',
      stableId: 'gh-42',
      version: 1000,
    );
    final _MemorySecretStore secrets2 = _MemorySecretStore();
    _seedLocal(
      secrets2,
      key: 'tok-new',
      stableId: 'gh-42',
      cloudFingerprint: ConnectorCloudSync.fingerprintOf('tok-old'),
    );
    secrets2.data['third_party_connector.pending_cloud_deletes'] =
        jsonEncode(<Map<String, Object?>>[
      <String, Object?>{
        'qid': 'q1',
        'kind': 'repush',
        'connectorId': 'github',
        'accountId': 'a1',
        'stableId': 'gh-42',
      },
    ]);
    final ThirdPartyConnection rotated =
        await _github(_store(secrets2, api2));
    expect(api2.vault['connector.github.a1'], contains('tok-new'),
        reason: 'local rotation with intent still pushes');
    expect(rotated.accounts.single.cloudDegraded, isFalse);
    expect(
      secrets2.data['third_party_connector.pending_cloud_deletes'],
      isNull,
    );
    legitPushed++;
    // #342 新语义锁: 遗留 repush observed=null 安全侧,
    // 墓碑 eff 非空即过期判死零 Push, 不再 dead 面自由
    // 补推 (行为变更 1); 新意图带 observed 才恢复 (下)。
    final _FakeApi apiLegacy = _FakeApi();
    final ConnectorCloudSync syncLegacy = ConnectorCloudSync(apiLegacy);
    await syncLegacy.pushAccount(
      connectorId: 'github',
      accountId: 'a1',
      key: 'tok-old',
      stableId: 'gh-42',
      version: 1000,
    );
    await syncLegacy.removeAccount('github', 'a1', stableId: 'gh-42');
    final _MemorySecretStore secretsLegacy = _MemorySecretStore();
    _seedLocal(secretsLegacy, key: 'tok-back', stableId: 'gh-42');
    secretsLegacy.data['third_party_connector.pending_cloud_deletes'] =
        jsonEncode(<Map<String, Object?>>[
      <String, Object?>{
        'qid': 'q1',
        'kind': 'repush',
        'connectorId': 'github',
        'accountId': 'a1',
        'stableId': 'gh-42',
      },
    ]);
    final ThirdPartyConnection legacyHeld =
        await _github(_store(secretsLegacy, apiLegacy));
    expect(apiLegacy.vault.containsKey('connector.github.a1'), isFalse,
        reason: 'legacy repush observed=null expires on tombstone');
    expect(legacyHeld.accounts, isEmpty);
    expect(
      secretsLegacy.data['third_party_connector.github.account.a1.key'],
      isNull,
    );
    expect(
      secretsLegacy.data['third_party_connector.pending_cloud_deletes'],
      isNull,
    );
    // dead 面: 只有墓碑, 新世界意图带 observed=eff 与
    // origin 上下文补推恢复, 墓碑下一轮保留格清除。
    final _FakeApi api3 = _FakeApi();
    final ConnectorCloudSync sync3 = ConnectorCloudSync(api3);
    await sync3.pushAccount(
      connectorId: 'github',
      accountId: 'a1',
      key: 'tok-old',
      stableId: 'gh-42',
      version: 1000,
    );
    await sync3.removeAccount('github', 'a1', stableId: 'gh-42');
    final _MemorySecretStore secrets3 = _MemorySecretStore();
    _seedLocal(secrets3, key: 'tok-back', stableId: 'gh-42');
    secrets3.data['third_party_connector.pending_cloud_deletes'] =
        jsonEncode(<Map<String, Object?>>[
      <String, Object?>{
        'qid': 'q1',
        'kind': 'repush',
        'connectorId': 'github',
        'accountId': 'a1',
        'stableId': 'gh-42',
        // #342 迁移: 意图登记时已见墓碑 eff, observed 不过期。
        'observedTombStamp': api3
            .updatedAt['connector-tombstone.github.a1']!
            .millisecondsSinceEpoch,
        'origin': 'explicitSave',
      },
    ]);
    await _github(_store(secrets3, api3));
    expect(api3.vault['connector.github.a1'], contains('tok-back'),
        reason: 'dead tombstone repush with observed restores');
    // Push 不链清墓碑, 下一轮保留格 fold 清除。
    expect(
        api3.vault.containsKey('connector-tombstone.github.a1'), isTrue);
    await _github(_store(secrets3, api3));
    expect(
        api3.vault.containsKey('connector-tombstone.github.a1'), isFalse);
    expect(
      secrets3.data['third_party_connector.pending_cloud_deletes'],
      isNull,
    );
    legitPushed++;
    expect(legitPushed, 2);
  });

  test('R6-2 save push failure registers intent, survives tombstone '
      '(B-REPUSH-SAVE-R6 matrix)', () async {
    // 变体 a: 他机墓碑在先, 离线重连保存 push 失败登记意图;
    // 同轮裁决存活, 恢复后补推收敛。
    final _FakeApi api = _FakeApi();
    final ConnectorCloudSync sync = ConnectorCloudSync(api);
    await sync.pushAccount(
      connectorId: 'github',
      accountId: 'a1',
      key: 'tok-old',
      stableId: 'gh-42',
      version: 1000,
    );
    await sync.removeAccount('github', 'a1', stableId: 'gh-42');
    final _MemorySecretStore secrets = _MemorySecretStore();
    _seedLocal(secrets, key: 'tok-old', stableId: 'gh-42');
    final ThirdPartyConnectorStore store = _store(secrets, api);
    api.failPutNames.add('connector.github.a1');
    await store.connectVerified(
      thirdPartyDefById('github')!,
      'tok-back',
      label: 'me',
      stableId: 'gh-42',
    );
    expect(
      secrets.data['third_party_connector.pending_cloud_deletes'],
      contains('repush'),
      reason: 'save push failure registers repush intent',
    );
    final ThirdPartyConnection during = await _github(store);
    expect(
      during.accounts.any((ThirdPartyAccount a) => a.cloudPendingSync),
      isTrue,
      reason: 'offline reconnect survives other-device tombstone',
    );
    expect(
      secrets.data.values.any((String v) => v == 'tok-back'),
      isTrue,
      reason: 'local key not cleared by tombstone',
    );
    api.failPutNames.clear();
    await _github(store);
    expect(api.vault.values.any((String v) => v.contains('tok-back')),
        isTrue,
        reason: 'repush converges after recovery');
    expect(
      secrets.data['third_party_connector.pending_cloud_deletes'],
      isNull,
      reason: 'intent settled after convergence',
    );
    // 变体 b: 保存落在采集 snapshot 期间 (三读序后两读
    // 见到本机+意图), explicitSave 意图不被待删误杀。
    final _FakeApi api2 = _FakeApi();
    await ConnectorCloudSync(api2).pushAccount(
      connectorId: 'github',
      accountId: 'a1',
      key: 'tok-old',
      stableId: 'gh-42',
      version: 1000,
    );
    final _MemorySecretStore secrets2 = _MemorySecretStore();
    secrets2.data['third_party_connector.pending_cloud_deletes'] =
        jsonEncode(<Map<String, Object?>>[
      <String, Object?>{
        'qid': 'q1',
        'connectorId': 'github',
        'accountId': 'a1',
        'stableId': 'gh-42',
        // #342 迁移: 新世界 delete 意图带 target 上下文。
        'targetFingerprint':
            ConnectorCloudSync.fingerprintOf('tok-old'),
      },
    ]);
    int lists = 0;
    api2.onList = () {
      lists++;
      if (lists == 1) {
        // #342 迁移: 单一管线三读序 snapshot->本机->队列,
        // 保存落在 snapshot 期间即被本机/队列读见到 (旧双
        // 快照刷后重读时序已不存在); 意图带 origin 上下文,
        // eff known-null 时 observed=null 不过期。
        _seedLocal(secrets2, key: 'tok-back', stableId: 'gh-42');
        secrets2.data['third_party_connector.pending_cloud_deletes'] =
            jsonEncode(<Map<String, Object?>>[
          <String, Object?>{
            'qid': 'q1',
            'connectorId': 'github',
            'accountId': 'a1',
            'stableId': 'gh-42',
            'targetFingerprint':
                ConnectorCloudSync.fingerprintOf('tok-old'),
          },
          <String, Object?>{
            'qid': 'q2',
            'kind': 'repush',
            'connectorId': 'github',
            'accountId': 'a1',
            'stableId': 'gh-42',
            'origin': 'explicitSave',
          },
        ]);
        api2.failPutNames.add('connector.github.a1');
      }
    };
    final ThirdPartyConnection held =
        await _github(_store(secrets2, api2));
    api2.onList = null;
    expect(
      held.accounts.any((ThirdPartyAccount a) => a.accountId == 'a1'),
      isTrue,
      reason: 'save during flush survives via queue re-read',
    );
    expect(
      secrets2.data['third_party_connector.github.account.a1.key'],
      'tok-back',
    );
    expect(
      secrets2.data['third_party_connector.pending_cloud_deletes'],
      contains('repush'),
      reason: 'intent retained while push still failing',
    );
    api2.failPutNames.clear();
    await _github(_store(secrets2, api2));
    expect(api2.vault['connector.github.a1'], contains('tok-back'),
        reason: 'converges next round');
    expect(
      secrets2.data['third_party_connector.pending_cloud_deletes'],
      isNull,
    );
    // 留出兄弟面: 保存 push 成功清同身份旧意图。
    final _FakeApi api3 = _FakeApi();
    final _MemorySecretStore secrets3 = _MemorySecretStore();
    secrets3.data['third_party_connector.pending_cloud_deletes'] =
        jsonEncode(<Map<String, Object?>>[
      <String, Object?>{
        'qid': 'q1',
        'kind': 'repush',
        'connectorId': 'github',
        'accountId': 'a1',
        'stableId': 'gh-42',
      },
    ]);
    await _store(secrets3, api3).connectVerified(
      thirdPartyDefById('github')!,
      'tok-back',
      label: 'me',
      stableId: 'gh-42',
    );
    expect(
      secrets3.data['third_party_connector.pending_cloud_deletes'],
      isNull,
      reason: 'save push success clears stale repush intent',
    );
  });
}
