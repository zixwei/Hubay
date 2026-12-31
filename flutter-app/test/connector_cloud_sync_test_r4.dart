part of 'connector_cloud_sync_test.dart';

// move-only 拆分: R4 等戳/删除/交错矩阵 (原文件 1491-1827 行逐字搬移)。
void _registerCloudSyncR4Tests() {
  test('R4-1 equal-stamp tie: credential wins everywhere '
      '(B-TOMB-TIE-R4 matrix)', () async {
    int legitSurvived = 0;
    int legitBlocked = 0;
    // 等戳 x {本机+云端凭据, 云端独有} x 墓碑戳 {早, 等, 晚}:
    // 墓碑严格更新才判死, 等戳凭据赢平局 (与删墓碑门 >= 同规)。
    for (final int deltaSeconds in <int>[-10, 0, 10]) {
      for (final bool local in <bool>[true, false]) {
        final _FakeApi api = _FakeApi();
        await ConnectorCloudSync(api).pushAccount(
          connectorId: 'github',
          accountId: 'a1',
          key: 'tok-back',
          label: 'me',
          stableId: 'gh-42',
          version: 1000,
        );
        final DateTime credStamp =
            api.updatedAt['connector.github.a1']!;
        api.vault['connector-tombstone.github.a1'] =
            '{"deleted":true,"stable_id":"gh-42","version":1}';
        api.updatedAt['connector-tombstone.github.a1'] =
            credStamp.add(Duration(seconds: deltaSeconds));
        final _MemorySecretStore secrets = _MemorySecretStore();
        if (local) {
          _seedLocal(secrets, key: 'tok-back', stableId: 'gh-42');
        }
        final ThirdPartyConnection github =
            await _github(_store(secrets, api));
        final bool alive = github.accounts
            .any((ThirdPartyAccount a) => a.accountId == 'a1');
        if (deltaSeconds > 0) {
          expect(alive, isFalse, reason: 'delta=$deltaSeconds local=$local');
          if (local) {
            expect(
              secrets.data[
                  'third_party_connector.github.account.a1.key'],
              isNull,
              reason: 'newer tombstone propagates delete',
            );
          }
        } else {
          if (alive) {
            legitSurvived++;
          } else {
            legitBlocked++;
          }
          expect(alive, isTrue, reason: 'delta=$deltaSeconds local=$local');
          expect(api.vault.containsKey('connector.github.a1'), isTrue,
              reason: 'delta=$deltaSeconds local=$local');
          if (local) {
            expect(
              secrets.data[
                  'third_party_connector.github.account.a1.key'],
              'tok-back',
              reason: 'equal-stamp reconnect key not cleared',
            );
          }
        }
      }
    }
    expect(legitSurvived, 4);
    expect(legitBlocked, 0);
    // 无凭据条目 (match 为空): 墓碑仍判死, 不因平局规则复活。
    final _FakeApi api = _FakeApi();
    api.vault['connector-tombstone.github.a1'] =
        '{"deleted":true,"stable_id":"gh-42","version":1}';
    api.updatedAt['connector-tombstone.github.a1'] =
        DateTime.utc(2026, 12, 19);
    final _MemorySecretStore secrets = _MemorySecretStore();
    _seedLocal(secrets, key: 'tok-stale', stableId: 'gh-42');
    final ThirdPartyConnection github =
        await _github(_store(secrets, api));
    expect(github.accounts, isEmpty);
  });

  test('R4-2 gate delete-tombstone failure at equal stamps '
      '(B-TOMB-TIE-R4 Q1)', () async {
    // 合法重连: 门判定凭据赢平局但 deleteSecret 失败被吞,
    // push 仍 true、墓碑留存; 下一轮列表不得清本机密钥。
    final _FakeApi api = _FakeApi();
    final ConnectorCloudSync sync = ConnectorCloudSync(api);
    await sync.removeAccount('github', 'a1', stableId: 'gh-42');
    api.failDeleteNames.add('connector-tombstone.github.a1');
    api.onPut = (String name) {
      if (name == 'connector.github.a1') {
        // ms 截断平局: 墓碑戳与新凭据戳相等。
        api.updatedAt['connector-tombstone.github.a1'] =
            api.updatedAt[name]!;
      }
    };
    final bool pushed = await sync.pushAccount(
      connectorId: 'github',
      accountId: 'a1',
      key: 'tok-back',
      stableId: 'gh-42',
      version: 1000,
    );
    expect(pushed, isTrue);
    expect(api.vault.containsKey('connector-tombstone.github.a1'), isTrue);
    final _MemorySecretStore secrets = _MemorySecretStore();
    _seedLocal(secrets, key: 'tok-back', stableId: 'gh-42');
    final ThirdPartyConnection github =
        await _github(_store(secrets, api));
    expect(github.accounts.single.accountId, 'a1');
    expect(
      secrets.data['third_party_connector.github.account.a1.key'],
      'tok-back',
    );
    expect(api.vault.containsKey('connector.github.a1'), isTrue);
  });

  test('R4-3 flush interleave: save/enqueue/cancel during flush '
      '(B-DELETE-R4 matrix)', () async {
    // 保存落在检查与 remove 之间 (非通配): 重连补推存活。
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
          // #342 迁移: 新世界 delete 意图带 target 上下文,
          // 遗留 target=null 对云非空按过期不误杀 (R-LEGACY)。
          if (!wildcard)
            'targetFingerprint':
                ConnectorCloudSync.fingerprintOf('tok-old'),
        },
      ]);
      api.onPut = (String name) {
        if (name == 'connector-tombstone.github.a1') {
          api.onPut = null;
          // remove 进行中用户重连 a1 (本机落盘)。
          _seedLocal(secrets, key: 'tok-back', stableId: 'gh-42');
        }
      };
      final ThirdPartyConnection github =
          await _github(_store(secrets, api));
      expect(api.vault.containsKey('connector.github.a1'), isTrue,
          reason: 'wildcard=$wildcard reconnect survives flush');
      expect(
        github.accounts
            .any((ThirdPartyAccount a) => a.accountId == 'a1'),
        isTrue,
        reason: 'wildcard=$wildcard',
      );
      if (wildcard) {
        expect(api.vault.containsKey('connector.github.a2'), isFalse,
            reason: 'wildcard still deletes cloud-only a2');
      }
    }
    // 刷队列期间新入队待删: 合并写保留, 下一轮照刷。
    final _FakeApi api = _FakeApi();
    final ConnectorCloudSync sync = ConnectorCloudSync(api);
    await sync.pushAccount(
      connectorId: 'github',
      accountId: 'a1',
      key: 'tok-1',
      stableId: 'gh-42',
      version: 1000,
    );
    await sync.pushAccount(
      connectorId: 'github',
      accountId: 'a2',
      key: 'tok-2',
      stableId: 'gh-99',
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
        'targetFingerprint':
            ConnectorCloudSync.fingerprintOf('tok-1'),
      },
    ]);
    api.onPut = (String name) {
      if (name == 'connector-tombstone.github.a1') {
        api.onPut = null;
        // 刷 a1 期间新删除意图 a2 入队 (另一路落盘)。
        secrets.data['third_party_connector.pending_cloud_deletes'] =
            jsonEncode(<Map<String, Object?>>[
          <String, Object?>{
            'qid': 'q1',
            'connectorId': 'github',
            'accountId': 'a1',
            'stableId': 'gh-42',
            'targetFingerprint':
                ConnectorCloudSync.fingerprintOf('tok-1'),
          },
          <String, Object?>{
            'qid': 'q2',
            'connectorId': 'github',
            'accountId': 'a2',
            'stableId': 'gh-99',
            'targetFingerprint':
                ConnectorCloudSync.fingerprintOf('tok-2'),
          },
        ]);
      }
    };
    await _github(_store(secrets, api));
    expect(api.vault.containsKey('connector.github.a1'), isFalse);
    expect(api.vault.containsKey('connector.github.a2'), isTrue,
        reason: 'mid-flush enqueue not executed this round');
    expect(
      secrets.data['third_party_connector.pending_cloud_deletes'],
      contains('q2'),
      reason: 'mid-flush enqueue survives merge-on-write',
    );
    await _github(_store(secrets, api));
    expect(api.vault.containsKey('connector.github.a2'), isFalse,
        reason: 'preserved enqueue flushes next round');
    // 刷队列期间取消待删: 被取消条目不执行。
    final _FakeApi api2 = _FakeApi();
    final ConnectorCloudSync sync2 = ConnectorCloudSync(api2);
    await sync2.pushAccount(
      connectorId: 'github',
      accountId: 'a1',
      key: 'tok-1',
      stableId: 'gh-42',
      version: 1000,
    );
    await sync2.pushAccount(
      connectorId: 'github',
      accountId: 'a2',
      key: 'tok-2',
      stableId: 'gh-99',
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
        'targetFingerprint':
            ConnectorCloudSync.fingerprintOf('tok-1'),
      },
      <String, Object?>{
        'qid': 'q2',
        'connectorId': 'github',
        'accountId': 'a2',
        'stableId': 'gh-99',
        'targetFingerprint':
            ConnectorCloudSync.fingerprintOf('tok-2'),
      },
    ]);
    api2.onPut = (String name) {
      if (name == 'connector-tombstone.github.a1') {
        api2.onPut = null;
        // 刷 a1 期间 a2 待删被重连取消。
        secrets2.data['third_party_connector.pending_cloud_deletes'] =
            jsonEncode(<Map<String, Object?>>[
          <String, Object?>{
            'qid': 'q1',
            'connectorId': 'github',
            'accountId': 'a1',
            'stableId': 'gh-42',
            'targetFingerprint':
                ConnectorCloudSync.fingerprintOf('tok-1'),
          },
        ]);
      }
    };
    await _github(_store(secrets2, api2));
    expect(api2.vault.containsKey('connector.github.a1'), isFalse);
    expect(api2.vault.containsKey('connector.github.a2'), isTrue,
        reason: 'cancelled mid-flush entry not executed');
    // 留出: 同 JSON 新 qid 重入队不被本轮结算误删。
    final _FakeApi api3 = _FakeApi();
    await ConnectorCloudSync(api3).pushAccount(
      connectorId: 'github',
      accountId: 'a1',
      key: 'tok-1',
      stableId: 'gh-42',
      version: 1000,
    );
    final _MemorySecretStore secrets3 = _MemorySecretStore();
    secrets3.data['third_party_connector.pending_cloud_deletes'] =
        jsonEncode(<Map<String, Object?>>[
      <String, Object?>{
        'qid': 'q-old',
        'connectorId': 'github',
        'accountId': 'a1',
        'stableId': 'gh-42',
        'targetFingerprint':
            ConnectorCloudSync.fingerprintOf('tok-1'),
      },
    ]);
    api3.onPut = (String name) {
      if (name == 'connector-tombstone.github.a1') {
        api3.onPut = null;
        secrets3.data['third_party_connector.pending_cloud_deletes'] =
            jsonEncode(<Map<String, Object?>>[
          <String, Object?>{
            'qid': 'q-new',
            'connectorId': 'github',
            'accountId': 'a1',
            'stableId': 'gh-42',
            'targetFingerprint':
                ConnectorCloudSync.fingerprintOf('tok-1'),
          },
        ]);
      }
    };
    await _github(_store(secrets3, api3));
    expect(
      secrets3.data['third_party_connector.pending_cloud_deletes'],
      contains('q-new'),
      reason: 'identical re-enqueue with new qid preserved',
    );
  });
}
