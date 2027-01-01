part of 'connector_sync_pipeline_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerConnectorSyncPipelineTestPart4() {
  group('留出集: intent x explicit x 等戳交叉 (注释标留出, 不进开发矩阵口径)', () {
    // 留出组合: 等戳 cred==tomb==10 下意图与 explicit 三方交叉,
    // 期望只由 I5/I6/I8/I13 与 explicit 语义推出。
    test('留出: explicit save x 旧 delete x 等戳 -> Push 取代', () {
      final r = adjudicate(
        mk(
          local: mkLocal(),
          cloud: mkCloud(stamp: 10),
          pair: tombPair(10),
          intents: <SyncIntent>[deleteIntent()],
          explicit: ExplicitAction.save,
        ),
      );
      expect(has(r, WriteActionKind.pushCredential), isTrue);
      expect(r.droppedIntentCount, 1);
    });

    test('留出: explicit disconnect x repush x 等戳 -> 删除传播不 Push', () {
      final r = adjudicate(
        mk(
          local: mkLocal(),
          cloud: mkCloud(stamp: 10),
          pair: tombPair(10),
          intents: <SyncIntent>[repushIntent(observed: 10)],
          explicit: ExplicitAction.disconnect,
        ),
      );
      expect(has(r, WriteActionKind.pushCredential), isFalse);
      expect(has(r, WriteActionKind.writeTombstoneAndDeleteCredential),
          isTrue);
      expect(has(r, WriteActionKind.deleteLocal), isTrue);
    });

    test('留出: repush explicitSave x 等戳未压制 -> 强制推', () {
      final r = adjudicate(
        mk(
          local: mkLocal(fp: 'fp-local', baseline: 'fp-base'),
          cloud: mkCloud(fp: 'fp-other', stamp: 10),
          pair: tombPair(10),
          intents: <SyncIntent>[
            repushIntent(origin: RepushOrigin.explicitSave, observed: 10),
          ],
        ),
      );
      expect(has(r, WriteActionKind.pushCredential), isTrue);
      expect(has(r, WriteActionKind.deleteLocal), isFalse);
    });

    test('留出: repush recovery 相等 x 等戳 -> 基线+清意图+Clear 不 Push', () {
      final r = adjudicate(
        mk(
          local: mkLocal(fp: 'fp-cloud'),
          cloud: mkCloud(fp: 'fp-cloud', stamp: 10),
          pair: tombPair(10),
          intents: <SyncIntent>[repushIntent(observed: 10)],
        ),
      );
      expect(has(r, WriteActionKind.pushCredential), isFalse);
      expect(has(r, WriteActionKind.setBaseline), isTrue);
      expect(has(r, WriteActionKind.clearTombstone), isTrue);
    });

    test('留出: delete target 命中 x 等戳 -> 重写墓碑格 (ii) 不走 (iii)', () {
      final r = adjudicate(
        mk(
          local: mkLocal(),
          cloud: mkCloud(stamp: 10),
          pair: tombPair(10),
          intents: <SyncIntent>[deleteIntent()],
        ),
      );
      expect(has(r, WriteActionKind.writeTombstoneAndDeleteCredential),
          isTrue);
      expect(has(r, WriteActionKind.deleteCredentialOnly), isFalse);
    });
  });
}
