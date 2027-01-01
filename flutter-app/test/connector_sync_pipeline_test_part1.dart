part of 'connector_sync_pipeline_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerConnectorSyncPipelineTestPart1() {
  group('单点函数: baselineRule / tombstoneSuppresses / effTombStamp', () {
    test('baselineRule 三判, baseline 空永不猜 (v1 1.4)', () {
      expect(
        baselineRule(mkLocal(fp: 'x'), mkCloud(fp: 'x')),
        BaselineVerdict.equal,
      );
      expect(
        baselineRule(
          mkLocal(fp: 'new', baseline: 'old'),
          mkCloud(fp: 'old'),
        ),
        BaselineVerdict.localRotated,
      );
      expect(
        baselineRule(
          mkLocal(fp: 'new', baseline: 'old'),
          mkCloud(fp: 'other'),
        ),
        BaselineVerdict.cloudWins,
      );
      expect(
        baselineRule(mkLocal(fp: 'new', baseline: null), mkCloud(fp: 'old')),
        BaselineVerdict.cloudWins,
      );
    });

    test('等戳凭据胜, 严格大于才压制 (I8)', () {
      expect(tombstoneSuppresses(10, mkCloud(stamp: 10)), isFalse);
      expect(tombstoneSuppresses(11, mkCloud(stamp: 10)), isTrue);
      expect(tombstoneSuppresses(10, null), isTrue);
      expect(tombstoneSuppresses(null, null), isFalse);
    });

    test('eff = max(tomb, cleared), pairKnown/fence 未决 (v1.4+架构补充)', () {
      expect(effTombStamp(const TombstonePair.knownEmpty()), isNull);
      expect(const TombstonePair.knownEmpty().effKnown, isTrue);
      expect(
        effTombStamp(
          const TombstonePair(
            tombStamp: 5,
            clearedStamp: 9,
            clearedKind: ClearedKind.real,
          ),
        ),
        9,
      );
      expect(const TombstonePair.absent().pairKnown, isFalse);
      expect(const TombstonePair.absent().effKnown, isFalse);
      expect(const TombstonePair.migrationFence(99).pairKnown, isTrue);
      expect(const TombstonePair.migrationFence(99).effKnown, isFalse);
    });

    test('normalizeIntents: explicit 取代 / qid 最大 / 同 qid 全丢 (N7/I7)', () {
      final raw = <SyncIntent>[
        deleteIntent(qid: 1),
        repushIntent(qid: 3),
        deleteIntent(qid: 2),
      ];
      expect(normalizeIntents(raw, null)?.qid, 3);
      expect(normalizeIntents(raw, ExplicitAction.save), isNull);
      expect(normalizeIntents(raw, ExplicitAction.disconnect), isNull);
      final dup = normalizeIntentsDetailed(
        <SyncIntent>[
          deleteIntent(qid: 2),
          repushIntent(qid: 2),
          repushIntent(qid: 1),
        ],
        null,
      );
      expect(dup.intent?.qid, 1);
      expect(dup.duplicateQidConflict, isTrue);
      expect(dup.droppedCount, 2);
      expect(
        normalizeIntents(
          <SyncIntent>[deleteIntent(qid: 2), repushIntent(qid: 2)],
          null,
        ),
        isNull,
      );
    });
  });

  group('A0/A1/A2', () {
    test('A0 无 explicit: 零写零判死, 意图保留, 降级 pendingSync (N6/I9)', () {
      final r = adjudicate(
        mk(
          local: mkLocal(),
          cloud: mkCloud(),
          intents: <SyncIntent>[repushIntent()],
          cloudOk: false,
        ),
      );
      expect(r.writes, isEmpty);
      expect(hasDisplay(r, DisplayKind.keepLocalDegraded,
          DegradedReason.pendingSync), isTrue);
    });

    test('A0 离线断开: DeleteLocal + delete 意图 target=基线 (N6/S2)', () {
      final r = adjudicate(
        mk(
          local: mkLocal(fp: 'fp-local', baseline: 'fp-base'),
          explicit: ExplicitAction.disconnect,
          cloudOk: false,
        ),
      );
      expect(has(r, WriteActionKind.deleteLocal), isTrue);
      expect(r.hasCloudWrite, isFalse);
      final setIntent = r.firstOfKind(WriteActionKind.setIntent)!;
      expect(setIntent.intentDraft?.kind, IntentKind.delete);
      expect(setIntent.intentDraft?.targetFingerprint, 'fp-base');
      final deleteLocal = r.firstOfKind(WriteActionKind.deleteLocal)!;
      expect(deleteLocal.unconditional, isTrue);
      expect(deleteLocal.fallback.kind, FallbackKind.registerDraft);
      expectOrdered(r);
    });

    test('A0 离线断开 local 空: 只登记 target=null (R-OFFLINE)', () {
      final r = adjudicate(
        mk(explicit: ExplicitAction.disconnect, cloudOk: false),
      );
      expect(has(r, WriteActionKind.deleteLocal), isFalse);
      expect(
        r.firstOfKind(WriteActionKind.setIntent)?.intentDraft
            ?.targetFingerprint,
        isNull,
      );
    });

    test('A0 离线保存: 登记 explicitSave observed=null, 基线不动 (G2)', () {
      final r = adjudicate(
        mk(
          local: mkLocal(),
          explicit: ExplicitAction.save,
          cloudOk: false,
        ),
      );
      expect(has(r, WriteActionKind.pushCredential), isFalse);
      expect(has(r, WriteActionKind.setBaseline), isFalse);
      final draft =
          r.firstOfKind(WriteActionKind.setIntent)?.intentDraft;
      expect(draft?.origin, RepushOrigin.explicitSave);
      expect(draft?.observedTombStamp, isNull);
    });

    test('A1 在线断开: 云写+无条件 DeleteLocal+成功清意图, 失败登记 delete', () {
      final r = adjudicate(
        mk(
          local: mkLocal(),
          cloud: mkCloud(fp: 'fp-cloud'),
          intents: <SyncIntent>[repushIntent(qid: 7)],
          explicit: ExplicitAction.disconnect,
        ),
      );
      expect(
        has(r, WriteActionKind.writeTombstoneAndDeleteCredential),
        isTrue,
      );
      expect(has(r, WriteActionKind.deleteLocal), isTrue);
      expect(has(r, WriteActionKind.pushCredential), isFalse);
      final setIntent = r.firstOfKind(WriteActionKind.setIntent)!;
      expect(setIntent.isSetIntentClear, isTrue);
      expect(
        setIntent.requiresSuccessOf,
        containsAll(<WriteActionKind>[
          WriteActionKind.writeTombstoneAndDeleteCredential,
          WriteActionKind.deleteLocal,
        ]),
      );
      final cloudWrite = r.firstOfKind(
        WriteActionKind.writeTombstoneAndDeleteCredential,
      )!;
      expect(cloudWrite.fallback.draft?.targetFingerprint, 'fp-cloud');
      expect(r.normalizedIntent, isNull); // explicit 取代旧 repush (N7)
      expectOrdered(r);
    });

    test('A2 显式保存: Push 压墓碑, 不含同轮 Clear, fallback observed=eff', () {
      final r = adjudicate(
        mk(
          local: mkLocal(fp: 'fp-local'),
          cloud: mkCloud(fp: 'fp-cloud', stamp: 10),
          pair: tombPair(20),
          explicit: ExplicitAction.save,
        ),
      );
      expect(has(r, WriteActionKind.pushCredential), isTrue);
      expect(has(r, WriteActionKind.clearTombstone), isFalse); // N4-iv 延轮
      final push = r.firstOfKind(WriteActionKind.pushCredential)!;
      expect(push.pushSource, PushSource.a2ExplicitSave);
      expect(push.fallback.draft?.origin, RepushOrigin.explicitSave);
      expect(push.fallback.draft?.observedTombStamp, 20);
      expect(
        r.firstOfKind(WriteActionKind.setBaseline)?.requiresSuccessOf,
        contains(WriteActionKind.pushCredential),
      );
      expect(
        r.firstOfKind(WriteActionKind.setIntent)?.requiresSuccessOf,
        contains(WriteActionKind.pushCredential),
      );
      expectOrdered(r);
    });

    test('A2 local 空防御格零写 (G4 不可达)', () {
      final r = adjudicate(mk(cloud: mkCloud(), explicit: ExplicitAction.save));
      expect(r.writes, isEmpty);
    });

    test('架构补充: A2 未知格 Push 照常, observed=null, 计数信号', () {
      for (final pair in <TombstonePair>[
        const TombstonePair.absent(),
        const TombstonePair.migrationFence(99),
      ]) {
        final r = adjudicate(
          mk(
            local: mkLocal(),
            cloud: mkCloud(),
            pair: pair,
            explicit: ExplicitAction.save,
          ),
        );
        expect(has(r, WriteActionKind.pushCredential), isTrue, reason: '$pair');
        expect(has(r, WriteActionKind.deleteLocal), isFalse);
        final push = r.firstOfKind(WriteActionKind.pushCredential)!;
        expect(push.fallback.draft?.observedTombStamp, isNull);
        expect(push.fallback.draft?.origin, RepushOrigin.explicitSave);
        expect(r.countTombstoneAmbiguous, isTrue);
      }
    });
  });

  group('A3 delete 五格 (N1) 与格 a 过期', () {
    test('格 a/(i): cloud fp != target 过期转无意图, 零云删 (I13)', () {
      final r = adjudicate(
        mk(
          local: mkLocal(fp: 'fp-new'),
          cloud: mkCloud(fp: 'fp-new'),
          intents: <SyncIntent>[deleteIntent(target: 'fp-old')],
        ),
      );
      expect(has(r, WriteActionKind.writeTombstoneAndDeleteCredential),
          isFalse);
      expect(has(r, WriteActionKind.deleteCredentialOnly), isFalse);
      expect(has(r, WriteActionKind.writeTombstoneOnly), isFalse);
      expect(has(r, WriteActionKind.deleteLocal), isFalse);
      expect(r.firstOfKind(WriteActionKind.setIntent)?.isSetIntentClear,
          isTrue);
      expect(has(r, WriteActionKind.setBaseline), isTrue); // A6 相等
    });

    test('S1: delete 过期 x 墓碑压制首轮进 A4 判死, 不跳格', () {
      final r = adjudicate(
        mk(
          local: mkLocal(),
          cloud: mkCloud(fp: 'fp-new', stamp: 10),
          pair: tombPair(20),
          intents: <SyncIntent>[deleteIntent(target: 'fp-old')],
        ),
      );
      expect(has(r, WriteActionKind.deleteLocal), isTrue);
      expect(has(r, WriteActionKind.pushCredential), isFalse);
      expect(has(r, WriteActionKind.writeTombstoneAndDeleteCredential),
          isFalse);
    });

    test('(ii) fp==target 未压制: 写墓碑删凭据 -> DeleteLocal -> 清意图', () {
      final r = adjudicate(
        mk(
          local: mkLocal(),
          cloud: mkCloud(fp: 'fp-cloud', stamp: 10),
          pair: tombPair(10), // 等戳凭据胜, 重写拿严格更新戳
          intents: <SyncIntent>[deleteIntent(target: 'fp-cloud')],
        ),
      );
      expect(has(r, WriteActionKind.writeTombstoneAndDeleteCredential),
          isTrue);
      expect(has(r, WriteActionKind.deleteCredentialOnly), isFalse);
      final deleteLocal = r.firstOfKind(WriteActionKind.deleteLocal)!;
      expect(
        deleteLocal.requiresSuccessOf,
        contains(WriteActionKind.writeTombstoneAndDeleteCredential),
      );
      expect(deleteLocal.fallback.kind, FallbackKind.retainIntentVerbatim);
      expectOrdered(r);
    });

    test('(iii) fp==target 已压制: 只删凭据不重写墓碑', () {
      final r = adjudicate(
        mk(
          local: mkLocal(),
          cloud: mkCloud(fp: 'fp-cloud', stamp: 10),
          pair: tombPair(20),
          intents: <SyncIntent>[deleteIntent(target: 'fp-cloud')],
        ),
      );
      expect(has(r, WriteActionKind.deleteCredentialOnly), isTrue);
      expect(has(r, WriteActionKind.writeTombstoneAndDeleteCredential),
          isFalse);
      expect(has(r, WriteActionKind.deleteLocal), isTrue);
    });

    test('(iv) cloud 空墓碑在场: 已达成不重写, DeleteLocal+清意图', () {
      final r = adjudicate(
        mk(
          local: mkLocal(),
          pair: tombPair(20),
          intents: <SyncIntent>[deleteIntent()],
        ),
      );
      expect(r.hasCloudWrite, isFalse);
      expect(has(r, WriteActionKind.deleteLocal), isTrue);
      expect(r.firstOfKind(WriteActionKind.setIntent)?.isSetIntentClear,
          isTrue);
    });

    test('(v) cloud 空无墓碑: 只写墓碑传播 + DeleteLocal + 清意图', () {
      final r = adjudicate(
        mk(local: mkLocal(), intents: <SyncIntent>[deleteIntent()]),
      );
      expect(has(r, WriteActionKind.writeTombstoneOnly), isTrue);
      expect(has(r, WriteActionKind.deleteLocal), isTrue);
      expectOrdered(r);
    });

    test('遗留 delete target=null x cloud 非空: 过期不误杀 (R-LEGACY)', () {
      final r = adjudicate(
        mk(
          local: mkLocal(fp: 'fp-cloud'),
          cloud: mkCloud(fp: 'fp-cloud'),
          intents: const <SyncIntent>[
            SyncIntent.legacyDelete(qid: 1, identity: id),
          ],
        ),
      );
      expect(r.hasCloudWrite, isFalse);
      expect(has(r, WriteActionKind.deleteLocal), isFalse);
    });
  });

  group('A5 repush 核 (N1 格 b/d + C2 未知守卫)', () {
    test('格 b: eff > observed 过期零 Push 判死 (I6/I13)', () {
      final r = adjudicate(
        mk(
          local: mkLocal(),
          intents: <SyncIntent>[
            repushIntent(origin: RepushOrigin.explicitSave, observed: 10),
          ],
          pair: waterPair(20),
        ),
      );
      expect(has(r, WriteActionKind.pushCredential), isFalse);
      expect(has(r, WriteActionKind.deleteLocal), isTrue);
      expect(has(r, WriteActionKind.setBaseline), isFalse);
    });

    test('格 d: explicitSave 未过期强制推, 不被 CloudWins 丢弃', () {
      final r = adjudicate(
        mk(
          local: mkLocal(fp: 'fp-local', baseline: 'fp-base'),
          cloud: mkCloud(fp: 'fp-other'),
          intents: <SyncIntent>[
            repushIntent(origin: RepushOrigin.explicitSave),
          ],
        ),
      );
      expect(has(r, WriteActionKind.pushCredential), isTrue);
      final push = r.firstOfKind(WriteActionKind.pushCredential)!;
      expect(push.fallback.kind, FallbackKind.retainIntentVerbatim);
    });

    test('recovery 三判: Equal 清意图+基线 / Rotated Push / CloudWins 降级', () {
      final equal = adjudicate(
        mk(
          local: mkLocal(fp: 'fp-cloud'),
          cloud: mkCloud(fp: 'fp-cloud'),
          intents: <SyncIntent>[repushIntent()],
        ),
      );
      expect(has(equal, WriteActionKind.pushCredential), isFalse);
      expect(has(equal, WriteActionKind.setBaseline), isTrue);
      expect(equal.firstOfKind(WriteActionKind.setIntent)?.isSetIntentClear,
          isTrue);

      final rotated = adjudicate(
        mk(
          local: mkLocal(fp: 'fp-new', baseline: 'fp-cloud'),
          cloud: mkCloud(fp: 'fp-cloud'),
          intents: <SyncIntent>[repushIntent()],
        ),
      );
      expect(has(rotated, WriteActionKind.pushCredential), isTrue);

      final cloudWins = adjudicate(
        mk(
          local: mkLocal(fp: 'fp-local', baseline: 'fp-base'),
          cloud: mkCloud(fp: 'fp-other'),
          intents: <SyncIntent>[repushIntent()],
        ),
      );
      expect(has(cloudWins, WriteActionKind.pushCredential), isFalse);
      expect(has(cloudWins, WriteActionKind.setBaseline), isFalse);
      expect(
        hasDisplay(cloudWins, DisplayKind.keepLocalDegraded,
            DegradedReason.cloudWins),
        isTrue,
      );
    });

    test('A5 cloud 空未过期 Push 恢复; local 空清意图; 压制删本机', () {
      final push = adjudicate(
        mk(local: mkLocal(), intents: <SyncIntent>[repushIntent()]),
      );
      expect(has(push, WriteActionKind.pushCredential), isTrue);

      final noLocal = adjudicate(
        mk(cloud: mkCloud(), intents: <SyncIntent>[repushIntent()]),
      );
      expect(has(noLocal, WriteActionKind.pushCredential), isFalse);
      expect(noLocal.firstOfKind(WriteActionKind.setIntent)?.isSetIntentClear,
          isTrue);
      expect(hasDisplay(noLocal, DisplayKind.cloudOnly), isTrue);

      final suppressed = adjudicate(
        mk(
          local: mkLocal(),
          cloud: mkCloud(stamp: 10),
          pair: tombPair(20),
          intents: <SyncIntent>[repushIntent(observed: 20)],
        ),
      );
      expect(has(suppressed, WriteActionKind.pushCredential), isFalse);
      expect(has(suppressed, WriteActionKind.deleteLocal), isTrue);
      expect(
        suppressed.firstOfKind(WriteActionKind.setIntent)
            ?.requiresSuccessOf,
        contains(WriteActionKind.deleteLocal),
      );
    });

    test('C2/格9 拆格: 未知 x cloud 空/非空零 Push 不 DeleteLocal 清意图降级', () {
      for (final pair in <TombstonePair>[
        const TombstonePair.absent(),
        const TombstonePair.migrationFence(99),
      ]) {
        for (final cloud in <CloudEntry?>[null, mkCloud()]) {
          final r = adjudicate(
            mk(
              local: mkLocal(),
              cloud: cloud,
              pair: pair,
              intents: <SyncIntent>[repushIntent(observed: 10)],
            ),
          );
          expect(has(r, WriteActionKind.pushCredential), isFalse,
              reason: '${r.cell}');
          expect(has(r, WriteActionKind.deleteLocal), isFalse,
              reason: '${r.cell}');
          expect(has(r, WriteActionKind.setBaseline), isFalse);
          expect(r.countTombstoneAmbiguous, isTrue);
          expect(
            hasDisplay(r, DisplayKind.keepLocalDegraded,
                DegradedReason.tombstoneAmbiguous),
            isTrue,
          );
          expect(r.firstOfKind(WriteActionKind.setIntent)?.isSetIntentClear,
              isTrue);
          expect(r.cell, contains(cloud == null ? 'cloudEmpty' : 'cloudNonEmpty'));
        }
      }
    });

    test('过期但 credStamp >= eff 凭据胜: 保留+Clear, 本轮零 Push (C3ii)', () {
      final r = adjudicate(
        mk(
          local: mkLocal(fp: 'fp-local', baseline: 'fp-base'),
          cloud: mkCloud(fp: 'fp-other', stamp: 30),
          pair: tombPair(20),
          intents: <SyncIntent>[repushIntent(observed: 10)],
        ),
      );
      expect(has(r, WriteActionKind.pushCredential), isFalse);
      expect(has(r, WriteActionKind.deleteLocal), isFalse);
      expect(has(r, WriteActionKind.clearTombstone), isTrue);
    });
  });

}
