part of 'connector_cloud_sync_test.dart';

// move-only 拆分: attempt3 R3 五族生成式矩阵 (原文件 1031-1489 行逐字搬移)。
void _registerCloudSyncR3Tests() {
  // ---- attempt3 R3 五族生成式矩阵 ----
  // 维度: 宕机时点 x 重连身份形 x 时钟偏移 x 基线有无。
  // 合法基线误拦计数: 基线在且本机轮换必须推 (不误拦),
  // 基线在且云端轮换必须不覆盖 (不误推), 逐格计数断言。

  test('R3-1 outage save-rotation retries after recovery '
      '(B-ROTATE-R3 P1 matrix)', () async {
    int legitPushed = 0;
    int legitBlocked = 0;
    for (final String outageAt in <String>['save', 'list']) {
      final _FakeApi api = _FakeApi();
      await ConnectorCloudSync(api).pushAccount(
        connectorId: 'github',
        accountId: 'a1',
        key: 'tok-old',
        label: 'me',
        stableId: 'gh-42',
        version: 1000,
      );
      final _MemorySecretStore secrets = _MemorySecretStore();
      _seedLocal(
        secrets,
        stableId: 'gh-42',
        cloudFingerprint: ConnectorCloudSync.fingerprintOf('tok-old'),
      );
      final ThirdPartyConnectorStore store = _store(secrets, api);
      if (outageAt == 'save') {
        api.down = true;
        await store.connectVerified(
          thirdPartyDefById('github')!,
          'tok-new',
          label: 'me',
          stableId: 'gh-42',
        );
        // 基线未毒化: 索引里仍是旧基线, 不是新密钥指纹。
        final String index =
            secrets.data['third_party_connector.github.accounts']!;
        expect(
          index,
          contains(ConnectorCloudSync.fingerprintOf('tok-old')),
          reason: outageAt,
        );
        expect(
          index,
          isNot(contains(ConnectorCloudSync.fingerprintOf('tok-new'))),
          reason: outageAt,
        );
        api.down = false;
      } else {
        // list 时点宕机: 本机已轮换 (基线旧), push 失败降级
        // 且基线保留, 恢复后重试。
        _seedLocal(
          secrets,
          key: 'tok-new',
          stableId: 'gh-42',
          cloudFingerprint: ConnectorCloudSync.fingerprintOf('tok-old'),
        );
        api.failPutNames.add('connector.github.a1');
        final ThirdPartyConnection during = await _github(store);
        expect(during.accounts.single.cloudDegraded, isTrue);
        expect(api.vault['connector.github.a1'], contains('tok-old'));
        api.failPutNames.clear();
      }
      final ThirdPartyConnection github = await _github(store);
      if ((api.vault['connector.github.a1'] ?? '').contains('tok-new')) {
        legitPushed++;
      } else {
        legitBlocked++;
      }
      expect(api.vault['connector.github.a1'], contains('tok-new'),
          reason: outageAt);
      expect(github.accounts.single.cloudDegraded, isFalse,
          reason: outageAt);
      // 恢复后基线推进到新指纹, 再 list 不重复推。
      final int puts = api.putCalls;
      await store.listConnections();
      expect(api.putCalls, puts, reason: outageAt);
    }
    expect(legitPushed, 2);
    expect(legitBlocked, 0);
    // 兄弟变体: 宕机期全新账号保存, 恢复后首推 (无云端条目)。
    final _FakeApi api2 = _FakeApi()..down = true;
    final _MemorySecretStore secrets2 = _MemorySecretStore();
    final ThirdPartyConnectorStore store2 = _store(secrets2, api2);
    await store2.connectVerified(
      thirdPartyDefById('github')!,
      'tok-fresh',
      label: 'me',
      stableId: 'gh-42',
    );
    api2.down = false;
    // #342 迁移+新语义锁: 离线保存 observed=null, 恢复后
    // pair absent 未知格零 Push 不删本机, 意图结算降级,
    // 须重新显式保存救回 (行为变更 2/3), 不再靠 list 首推。
    final ThirdPartyConnection held =
        await _github(_store(secrets2, api2));
    expect(
      api2.vault.values.any((String v) => v.contains('tok-fresh')),
      isFalse,
    );
    expect(held.accounts.single.cloudDegraded, isTrue);
    expect(
      secrets2.data.values.any((String v) => v == 'tok-fresh'),
      isTrue,
    );
    expect(
      secrets2.data['third_party_connector.pending_cloud_deletes'],
      isNull,
    );
    await _store(secrets2, api2).connectVerified(
      thirdPartyDefById('github')!,
      'tok-fresh',
      label: 'me',
      stableId: 'gh-42',
    );
    expect(
      api2.vault.values.any((String v) => v.contains('tok-fresh')),
      isTrue,
    );
  });

  test('R3-2 pending-delete cancelled by reconnect '
      '(B-DELETE-R3 P3 matrix)', () async {
    for (final String shape in <String>['same-id', 'identity-new-id']) {
      final _FakeApi api = _FakeApi();
      final _MemorySecretStore secrets = _MemorySecretStore();
      _seedLocal(secrets, stableId: 'gh-42');
      // #342 迁移: known-null marker 模拟服务端已知身份补推。
      _seedKnownNullMarker(api, stableId: 'gh-42');
      final ThirdPartyConnectorStore store = _store(secrets, api);
      await store.listConnections();
      api.failPutNames.add('connector-tombstone.github.a1');
      await store.disconnectAccount(thirdPartyDefById('github')!, 'a1');
      expect(api.vault.containsKey('connector.github.a1'), isTrue,
          reason: shape);
      api.failPutNames.clear();
      if (shape == 'identity-new-id') {
        // 待删条目改记旧 accountId, 重连认领云端 a1:
        // 身份 (stableId) 命中也必须取消, 不只 accountId。
        secrets.data['third_party_connector.pending_cloud_deletes'] =
            jsonEncode(<Map<String, Object?>>[
          <String, Object?>{
            'connectorId': 'github',
            'accountId': 'old-x',
            'stableId': 'gh-42',
          },
        ]);
      }
      await store.connectVerified(
        thirdPartyDefById('github')!,
        'tok-back',
        label: 'me',
        stableId: 'gh-42',
      );
      final ThirdPartyConnection github = await _github(store);
      expect(github.accounts.length, 1, reason: shape);
      expect(api.vault['connector.github.a1'], contains('tok-back'),
          reason: shape);
      expect(
        api.vault.containsKey('connector-tombstone.github.a1'),
        isFalse,
        reason: shape,
      );
    }
    // 留出: 绕过保存路径的本机重连条目 (恢复/种子) + 待删
    // 队列, 刷队列身份级跳过不误杀。
    final _FakeApi api = _FakeApi();
    await ConnectorCloudSync(api).pushAccount(
      connectorId: 'github',
      accountId: 'a1',
      key: 'tok-old',
      label: 'me',
      stableId: 'gh-42',
      version: 1000,
    );
    final _MemorySecretStore secrets = _MemorySecretStore();
    _seedLocal(
      secrets,
      accountId: 'new-local',
      key: 'tok-old',
      stableId: 'gh-42',
      cloudFingerprint: ConnectorCloudSync.fingerprintOf('tok-old'),
    );
    secrets.data['third_party_connector.pending_cloud_deletes'] =
        jsonEncode(<Map<String, Object?>>[
      <String, Object?>{
        'connectorId': 'github',
        'accountId': 'a1',
        'stableId': 'gh-42',
      },
    ]);
    final ThirdPartyConnection github =
        await _github(_store(secrets, api));
    expect(github.accounts.length, 1);
    expect(api.vault.containsKey('connector.github.a1'), isTrue);
  });

  test('R3-3 wildcard flush skips identity reconnect '
      '(B-DELETE-R3 P4 matrix)', () async {
    for (final String shape in <String>['online', 'outage']) {
      final _FakeApi api = _FakeApi();
      final ConnectorCloudSync seed = ConnectorCloudSync(api);
      await seed.pushAccount(
        connectorId: 'github',
        accountId: 'cloud1',
        key: 'tok-old',
        label: 'me',
        stableId: 'gh-42',
        version: 1000,
      );
      await seed.pushAccount(
        connectorId: 'github',
        accountId: 'cloud2',
        key: 'tok-other',
        label: 'other',
        stableId: 'gh-99',
        version: 1000,
      );
      final _MemorySecretStore secrets = _MemorySecretStore();
      DateTime now = DateTime.parse('2026-12-19T12:00:00.000');
      final ThirdPartyConnectorStore store = ThirdPartyConnectorStore(
        secrets: secrets,
        cloudSync: ConnectorCloudSync(api, now: () => now),
      );
      api.down = true;
      await store.disconnect(thirdPartyDefById('github')!);
      // 通配待删已落队列。
      expect(
        secrets.data.values.any((String v) => v.contains('"*"')),
        isTrue,
        reason: shape,
      );
      if (shape == 'outage') {
        // 宕机期以新 accountId 同 stableId 重连。
        await store.connectVerified(
          thirdPartyDefById('github')!,
          'tok-back',
          label: 'me',
          stableId: 'gh-42',
        );
        api.down = false;
        now = now.add(const Duration(minutes: 5));
      } else {
        api.down = false;
        now = now.add(const Duration(minutes: 5));
        await store.connectVerified(
          thirdPartyDefById('github')!,
          'tok-back',
          label: 'me',
          stableId: 'gh-42',
        );
      }
      final ThirdPartyConnection github = await _github(store);
      // 重连身份存活 (通配只按 accountId 跳过会误杀),
      // 另一云端独有条目照删。
      expect(
        github.accounts
            .any((ThirdPartyAccount a) => a.stableId == 'gh-42'),
        isTrue,
        reason: shape,
      );
      expect(api.vault.containsKey('connector.github.cloud1'), isTrue,
          reason: shape);
      expect(api.vault.containsKey('connector.github.cloud2'), isFalse,
          reason: shape);
    }
  });

  test('R3-4 tomb gate server-vs-server, fast clock '
      '(B-TOMB-GATE-R3 P5 matrix)', () async {
    final int fastAssigned =
        DateTime.utc(2027, 12, 19).millisecondsSinceEpoch;
    for (final int assigned in <int>[1000, fastAssigned]) {
      final _FakeApi api = _FakeApi();
      final ConnectorCloudSync sync = ConnectorCloudSync(api);
      api.onPut = (String name) {
        if (name == 'connector.github.a1') {
          api.onPut = null;
          // 并发 remove 在凭据 PUT 之后落墓碑: 服务端戳更新。
          api.serverNow = api.serverNow.add(const Duration(seconds: 10));
          api.updatedAt['connector-tombstone.github.a1'] = api.serverNow;
          api.vault['connector-tombstone.github.a1'] =
              '{"deleted":true,"version":1}';
        }
      };
      await sync.pushAccount(
        connectorId: 'github',
        accountId: 'a1',
        key: 'tok',
        version: assigned,
      );
      expect(
        api.vault.containsKey('connector-tombstone.github.a1'),
        isTrue,
        reason: 'assigned=$assigned',
      );
    }
    // 合法重连: 墓碑服务端戳早于凭据戳 -> 删墓碑 (不误拦)。
    final _FakeApi api = _FakeApi();
    final ConnectorCloudSync sync = ConnectorCloudSync(api);
    await sync.removeAccount('github', 'a1', stableId: 'gh-42');
    expect(
      api.vault.containsKey('connector-tombstone.github.a1'),
      isTrue,
    );
    await sync.pushAccount(
      connectorId: 'github',
      accountId: 'a1',
      key: 'tok-back',
      stableId: 'gh-42',
      version: 1000,
    );
    // #342 迁移+新语义锁: Push 原语不链式删墓碑 (旧墓碑门
    // 已删, 防并发 remove 墓碑被抹), 墓碑由下一轮保留格
    // ClearTombstone fold 清除, 凭据不被误杀。
    expect(
      api.vault.containsKey('connector-tombstone.github.a1'),
      isTrue,
    );
    final _MemorySecretStore secrets = _MemorySecretStore();
    _seedLocal(
      secrets,
      key: 'tok-back',
      stableId: 'gh-42',
      cloudFingerprint: ConnectorCloudSync.fingerprintOf('tok-back'),
    );
    await _github(_store(secrets, api));
    expect(
      api.vault.containsKey('connector-tombstone.github.a1'),
      isFalse,
    );
    expect(api.vault['connector.github.a1'], contains('tok-back'));
    // 留出: 凭据服务端戳缺失 -> 不删墓碑 (无法证明先后)。
    final _FakeApi api2 = _FakeApi();
    api2.vault['connector-tombstone.github.a1'] =
        '{"deleted":true,"version":1}';
    api2.updatedAt['connector-tombstone.github.a1'] =
        DateTime.utc(2026, 12, 19);
    api2.onPut = (String name) {
      if (name == 'connector.github.a1') {
        api2.updatedAt.remove(name);
      }
    };
    await ConnectorCloudSync(api2).pushAccount(
      connectorId: 'github',
      accountId: 'a1',
      key: 'tok',
      version: fastAssigned,
    );
    expect(
      api2.vault.containsKey('connector-tombstone.github.a1'),
      isTrue,
    );
  });

  test('R3-5 no-baseline skew never rolls back cloud rotation '
      '(B-ROTATE-R3 P2 matrix)', () async {
    int cloudKept = 0;
    int legitPushed = 0;
    for (final String at in <String>[
      '2025-12-19T00:00:00.000',
      '2026-12-19T00:00:00.000',
      '2027-12-19T00:00:00.000',
    ]) {
      final _FakeApi api = _FakeApi();
      await ConnectorCloudSync(api).pushAccount(
        connectorId: 'github',
        accountId: 'a1',
        key: 'tok-cloud-rotated',
        label: 'me',
        stableId: 'gh-42',
        version: 1000,
      );
      final _MemorySecretStore secrets = _MemorySecretStore();
      // 无基线 + 本机旧密钥, connectedAt 任意偏移都不覆盖。
      _seedLocal(secrets, key: 'tok-revoked', stableId: 'gh-42', at: at);
      final ThirdPartyConnection github =
          await _github(_store(secrets, api));
      if ((api.vault['connector.github.a1'] ?? '')
          .contains('tok-cloud-rotated')) {
        cloudKept++;
      }
      expect(api.vault['connector.github.a1'],
          contains('tok-cloud-rotated'),
          reason: at);
      expect(github.accounts.single.cloudDegraded, isTrue, reason: at);
    }
    expect(cloudKept, 3);
    // 合法基线不误拦: 基线=云端旧指纹, 本机轮换照推;
    // 基线=本机指纹, 云端轮换不覆盖; 双变云端为准。
    for (final (String, String, String, bool) cell
        in <(String, String, String, bool)>[
      ('tok-old', 'tok-new', 'tok-old', true),
      ('tok-old', 'tok-old', 'tok-cloud', false),
      ('tok-old', 'tok-new', 'tok-cloud', false),
    ]) {
      final _FakeApi api = _FakeApi();
      await ConnectorCloudSync(api).pushAccount(
        connectorId: 'github',
        accountId: 'a1',
        key: cell.$3,
        label: 'me',
        stableId: 'gh-42',
        version: 1000,
      );
      final _MemorySecretStore secrets = _MemorySecretStore();
      _seedLocal(
        secrets,
        key: cell.$2,
        stableId: 'gh-42',
        at: '2027-12-19T00:00:00.000',
        cloudFingerprint: ConnectorCloudSync.fingerprintOf(cell.$1),
      );
      await _github(_store(secrets, api));
      final bool pushed =
          (api.vault['connector.github.a1'] ?? '').contains(cell.$2) &&
              cell.$2 != cell.$3;
      if (cell.$4) {
        expect(pushed, isTrue, reason: '$cell');
        legitPushed++;
      } else {
        expect(api.vault['connector.github.a1'], contains(cell.$3),
            reason: '$cell');
      }
    }
    expect(legitPushed, 1);
  });

  test('R3 hold-out: corrupt pending queue marked, snapshot '
      'identities cleaned', () async {
    final _FakeApi api = _FakeApi();
    await ConnectorCloudSync(api).pushAccount(
      connectorId: 'github',
      accountId: 'a1',
      key: 'tok',
      label: 'me',
      stableId: 'gh-42',
      identities: const <String>[
        'email:ME@Example.COM',
        'bad namespace:x',
        'email:not-an-email',
        'stable:gh-42',
      ],
      version: 1000,
    );
    final CloudConnectorSnapshot snap =
        await ConnectorCloudSync(api).snapshot();
    expect(snap.accounts['github']!.single.identities,
        <String>['email:me@example.com', 'stable:gh-42']);
    final _MemorySecretStore secrets = _MemorySecretStore();
    _seedLocal(secrets, stableId: 'gh-42');
    secrets.data['third_party_connector.pending_cloud_deletes'] =
        'not-json{';
    final ThirdPartyConnection github =
        await _github(_store(secrets, api));
    // 损坏不静默: 标待同步, 且不乱删云端条目。
    expect(github.accounts.single.cloudPendingSync, isTrue);
    expect(api.vault.containsKey('connector.github.a1'), isTrue);
  });
}
