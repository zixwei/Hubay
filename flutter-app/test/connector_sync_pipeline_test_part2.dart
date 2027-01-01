part of 'connector_sync_pipeline_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerConnectorSyncPipelineTestPart2() {
  group('A4/A6-A10 与 N5 保留格 ClearTombstone', () {
    test('A4 eff 压制判死; 等戳保留清墓碑 (I8/N5)', () {
      final dead = adjudicate(
        mk(local: mkLocal(), cloud: mkCloud(stamp: 10), pair: tombPair(20)),
      );
      expect(has(dead, WriteActionKind.deleteLocal), isTrue);
      expect(has(dead, WriteActionKind.clearTombstone), isFalse);
      expect(dead.displays, isEmpty);

      final equalStamp = adjudicate(
        mk(
          local: mkLocal(fp: 'fp-cloud'),
          cloud: mkCloud(fp: 'fp-cloud', stamp: 10),
          pair: tombPair(10),
        ),
      );
      expect(has(equalStamp, WriteActionKind.deleteLocal), isFalse);
      expect(has(equalStamp, WriteActionKind.clearTombstone), isTrue);
      expect(has(equalStamp, WriteActionKind.setBaseline), isTrue);
      expect(hasDisplay(equalStamp, DisplayKind.normal), isTrue);
    });

    test('A6 不可用降级原因 expired/noGrant/badShape', () {
      for (final entry in <MapEntry<CloudEntry, DegradedReason>>[
        MapEntry(mkCloud(fp: 'fp-local', expired: true),
            DegradedReason.expired),
        MapEntry(mkCloud(fp: 'fp-local', hasGrant: false),
            DegradedReason.noGrant),
        MapEntry(mkCloud(fp: 'fp-local', badShape: true),
            DegradedReason.badShape),
      ]) {
        final r = adjudicate(mk(local: mkLocal(), cloud: entry.key));
        expect(
          hasDisplay(r, DisplayKind.keepLocalDegraded, entry.value),
          isTrue,
        );
        expect(has(r, WriteActionKind.pushCredential), isFalse);
      }
    });

    test('A7 Rotated Push fallback recovery observed=eff; CloudWins 不推不动基线', () {
      final rotated = adjudicate(
        mk(
          local: mkLocal(fp: 'fp-new', baseline: 'fp-cloud'),
          cloud: mkCloud(fp: 'fp-cloud', stamp: 30),
          pair: tombPair(20),
        ),
      );
      expect(has(rotated, WriteActionKind.pushCredential), isTrue);
      final push = rotated.firstOfKind(WriteActionKind.pushCredential)!;
      expect(push.pushSource, PushSource.a7a8Recovery);
      expect(push.fallback.draft?.origin, RepushOrigin.recovery);
      expect(push.fallback.draft?.observedTombStamp, 20);
      expect(has(rotated, WriteActionKind.clearTombstone), isFalse);

      final cloudWins = adjudicate(
        mk(
          local: mkLocal(fp: 'fp-local', baseline: 'fp-base'),
          cloud: mkCloud(fp: 'fp-other', stamp: 30),
          pair: tombPair(20),
        ),
      );
      expect(has(cloudWins, WriteActionKind.pushCredential), isFalse);
      expect(has(cloudWins, WriteActionKind.setBaseline), isFalse);
      expect(has(cloudWins, WriteActionKind.clearTombstone), isTrue);
    });

    test('A8 已知 eff=null 补推; 未知零 Push 降级不判死 (架构补充/格9)', () {
      final known = adjudicate(mk(local: mkLocal()));
      expect(has(known, WriteActionKind.pushCredential), isTrue);

      for (final pair in <TombstonePair>[
        const TombstonePair.absent(),
        const TombstonePair.migrationFence(99),
      ]) {
        final r = adjudicate(mk(local: mkLocal(), pair: pair));
        expect(has(r, WriteActionKind.pushCredential), isFalse);
        expect(has(r, WriteActionKind.deleteLocal), isFalse);
        expect(r.countTombstoneAmbiguous, isTrue);
        expect(
          hasDisplay(r, DisplayKind.keepLocalDegraded,
              DegradedReason.tombstoneAmbiguous),
          isTrue,
        );
      }

      // A7 未知格与 A3(i) 过期转入子裁决的计数信号同样
      // 不得被 adjudicate 包装层吞掉 (#342 返修锁)。
      final a7Unknown = adjudicate(
        mk(
          local: mkLocal(fp: 'fp-new', baseline: 'fp-cloud'),
          cloud: mkCloud(fp: 'fp-cloud', stamp: 30),
          pair: const TombstonePair.absent(),
        ),
      );
      expect(has(a7Unknown, WriteActionKind.pushCredential), isFalse);
      expect(a7Unknown.countTombstoneAmbiguous, isTrue);
      final a3Unknown = adjudicate(
        mk(
          local: mkLocal(fp: 'fp-new', baseline: 'fp-cloud'),
          cloud: mkCloud(fp: 'fp-cloud', stamp: 30),
          pair: const TombstonePair.absent(),
          intents: <SyncIntent>[deleteIntent(target: 'fp-other')],
        ),
      );
      expect(has(a3Unknown, WriteActionKind.pushCredential), isFalse);
      expect(a3Unknown.countTombstoneAmbiguous, isTrue);
    });

    test('A9 cloudOnly + Clear; A10 全空无动作', () {
      final cloudOnly = adjudicate(
        mk(cloud: mkCloud(stamp: 30), pair: tombPair(20)),
      );
      expect(hasDisplay(cloudOnly, DisplayKind.cloudOnly), isTrue);
      expect(has(cloudOnly, WriteActionKind.clearTombstone), isTrue);
      expect(has(cloudOnly, WriteActionKind.pushCredential), isFalse);
      expect(has(cloudOnly, WriteActionKind.setBaseline), isFalse);

      final empty = adjudicate(mk());
      expect(empty.writes, isEmpty);
      expect(empty.displays, isEmpty);
    });

    test('孤儿清理与补墓碑动作 fallback (N4)', () {
      final orphan = orphanCleanupAction(id);
      expect(orphan.kind, WriteActionKind.deleteCredentialOnly);
      expect(orphan.fallback.kind, FallbackKind.retainOrphanForRetry);
      final aftermath = writeTombstoneOnlyAfterClearAction(id);
      expect(aftermath.kind, WriteActionKind.writeTombstoneOnly);
      expect(aftermath.fallback.draft?.kind, IntentKind.delete);
      expect(aftermath.fallback.draft?.targetFingerprint, isNull);
    });
  });

  group('v1.4 矩阵格 1-12 + C3 三钉', () {
    test('格1 主格: 写 T2 再清 x observed=T1 x cloud 空零 Push 判死', () {
      final r = adjudicate(
        mk(
          local: mkLocal(),
          pair: waterPair(20),
          intents: <SyncIntent>[repushIntent(observed: 10)],
        ),
      );
      expect(has(r, WriteActionKind.pushCredential), isFalse);
      expect(has(r, WriteActionKind.setBaseline), isFalse);
      expect(has(r, WriteActionKind.deleteLocal), isTrue);
    });

    test('格2 良性消失: observed=T1 水位=T1 未过期 Push', () {
      final r = adjudicate(
        mk(
          local: mkLocal(),
          pair: waterPair(10),
          intents: <SyncIntent>[repushIntent(observed: 10)],
        ),
      );
      expect(has(r, WriteActionKind.pushCredential), isTrue);
    });

    test('格3+C3(i): 保存介于写戳与清除之间 observed=T2 清后不误杀', () {
      // 保存时现戳 T2 在场: A2 fallback observed=T2。
      final save = adjudicate(
        mk(
          local: mkLocal(),
          pair: tombPair(20),
          explicit: ExplicitAction.save,
        ),
      );
      expect(
        save.firstOfKind(WriteActionKind.pushCredential)?.fallback.draft
            ?.observedTombStamp,
        20,
      );
      // 清除后 eff=T2 (水位), 意图 observed=T2 未过期强制推。
      final next = adjudicate(
        mk(
          local: mkLocal(),
          pair: waterPair(20),
          intents: <SyncIntent>[
            repushIntent(origin: RepushOrigin.explicitSave, observed: 20),
          ],
        ),
      );
      expect(has(next, WriteActionKind.pushCredential), isTrue);
      expect(has(next, WriteActionKind.deleteLocal), isFalse);
    });

    test('格4 A0 格: observed=null x 仅水位过期零 Push', () {
      final r = adjudicate(
        mk(
          local: mkLocal(),
          pair: waterPair(20),
          intents: <SyncIntent>[
            repushIntent(origin: RepushOrigin.explicitSave),
          ],
        ),
      );
      expect(has(r, WriteActionKind.pushCredential), isFalse);
      expect(has(r, WriteActionKind.deleteLocal), isTrue);
    });

    test('格5 (vii) 良性清除窗内否决, 次轮核放行', () {
      final snapshot = mk(
        local: mkLocal(),
        pair: tombPair(10),
        intents: <SyncIntent>[repushIntent(observed: 10)],
      );
      final veto = pushVeto(
        snapshot,
        LocalRecheck(local: mkLocal(), rawIntentQids: const <int>{1}),
        CloudRecheck(readOk: true, tombstonePair: waterPair(10)),
      );
      expect(veto.reasons, contains(VetoReason.tombstonePairChanged));
      expect(
        pushVetoDisposition(PushSource.a5Intent, snapshot, veto).kind,
        PushVetoDispositionKind.retainIntentVerbatimAndRerun,
      );
      final next = adjudicate(
        mk(
          local: mkLocal(),
          pair: waterPair(10),
          intents: <SyncIntent>[repushIntent(observed: 10)],
        ),
      );
      expect(has(next, WriteActionKind.pushCredential), isTrue);
    });

    test('格6 (vii) 写后清窗内否决, 次轮 A5/A8 均零 Push', () {
      final snapshot = mk(local: mkLocal());
      final veto = pushVeto(
        snapshot,
        LocalRecheck(local: mkLocal()),
        CloudRecheck(readOk: true, tombstonePair: waterPair(20)),
      );
      expect(veto.vetoed, isTrue);
      expect(
        pushVetoDisposition(PushSource.a7a8Recovery, snapshot, veto).kind,
        PushVetoDispositionKind.noIntentRerun,
      );
      final a5 = adjudicate(
        mk(
          local: mkLocal(),
          pair: waterPair(20),
          intents: <SyncIntent>[repushIntent()],
        ),
      );
      expect(has(a5, WriteActionKind.pushCredential), isFalse);
      final a8 = adjudicate(mk(local: mkLocal(), pair: waterPair(20)));
      expect(has(a8, WriteActionKind.pushCredential), isFalse);
      expect(has(a8, WriteActionKind.deleteLocal), isTrue);
    });

    test('格7 戳变旧未过期; 兄弟格水位新证据过期', () {
      final old = adjudicate(
        mk(
          local: mkLocal(),
          pair: tombPair(5),
          intents: <SyncIntent>[repushIntent(observed: 10)],
        ),
      );
      expect(has(old, WriteActionKind.pushCredential), isTrue);
      final water = adjudicate(
        mk(
          local: mkLocal(),
          pair: const TombstonePair(
            tombStamp: 5,
            clearedStamp: 20,
            clearedKind: ClearedKind.real,
          ),
          intents: <SyncIntent>[repushIntent(observed: 10)],
        ),
      );
      expect(has(water, WriteActionKind.pushCredential), isFalse);
      expect(has(water, WriteActionKind.deleteLocal), isTrue);
    });

    test('格8 重读失败 (vi) 三来源分格处置, 零 Push 前提', () {
      final snapshot = mk(local: mkLocal(), pair: tombPair(10));
      final veto = pushVeto(
        snapshot,
        LocalRecheck(local: mkLocal()),
        const CloudRecheck.failed(),
      );
      expect(veto.reasons, contains(VetoReason.cloudRereadFailed));
      expect(
        pushVetoDisposition(PushSource.a2ExplicitSave, snapshot, veto)
            .draft
            ?.observedTombStamp,
        10,
      );
      expect(
        pushVetoDisposition(PushSource.a5Intent, snapshot, veto).kind,
        PushVetoDispositionKind.retainIntentVerbatimAndRerun,
      );
      expect(
        pushVetoDisposition(PushSource.a7a8Recovery, snapshot, veto).kind,
        PushVetoDispositionKind.noIntentRerun,
      );
    });

    test('格9 legacy 救回: A2 Push 后新快照已知 eff 保留格 fold 转 real 计划', () {
      // 未知格 A2 救回 Push (observed=null) 见 A2 未知格用例;
      // Push 成功后凭据戳胜 fence, 保留格输出 ClearTombstone fold (执行层转 real)。
      final r = adjudicate(
        mk(
          local: mkLocal(fp: 'fp-cloud'),
          cloud: mkCloud(fp: 'fp-cloud', stamp: 100),
          pair: const TombstonePair.migrationFence(99),
        ),
      );
      expect(has(r, WriteActionKind.clearTombstone), isTrue);
      expect(has(r, WriteActionKind.deleteLocal), isFalse);
      // fold 执行后 kind=real (服务端救回, vault 端到端测试钉):
      // 次轮 pair 已知 real, 本机轮换走 A7 正常 Push, 不重复 Clear。
      final rescued = adjudicate(
        mk(
          local: mkLocal(fp: 'fp-new', baseline: 'fp-cloud'),
          cloud: mkCloud(fp: 'fp-cloud', stamp: 100),
          pair: waterPair(99),
        ),
      );
      expect(has(rescued, WriteActionKind.pushCredential), isTrue);
      expect(
        rescued.firstOfKind(WriteActionKind.pushCredential)!.pushSource,
        PushSource.a7a8Recovery,
      );
      expect(has(rescued, WriteActionKind.clearTombstone), isFalse);
      expect(has(rescued, WriteActionKind.deleteLocal), isFalse);
      // Push 失败登记 observed=null 后次轮仍未知: 清意图降级不判死, 重新显式保存救回。
      final next = adjudicate(
        mk(
          local: mkLocal(),
          pair: const TombstonePair.migrationFence(99),
          intents: <SyncIntent>[
            repushIntent(origin: RepushOrigin.explicitSave),
          ],
        ),
      );
      expect(has(next, WriteActionKind.pushCredential), isFalse);
      expect(has(next, WriteActionKind.deleteLocal), isFalse);
      expect(next.countTombstoneAmbiguous, isTrue);
    });

    test('格10 fold 计划面: Clear fallback 重试 + 对变否决 (写层单调在管线外)', () {
      final snapshot = mk(
        local: mkLocal(fp: 'fp-cloud'),
        cloud: mkCloud(fp: 'fp-cloud', stamp: 30),
        pair: tombPair(20),
      );
      final r = adjudicate(snapshot);
      final clear = r.firstOfKind(WriteActionKind.clearTombstone)!;
      expect(clear.fallback.kind, FallbackKind.retryNextRoundNoIntent);
      final veto = clearTombstoneVeto(
        snapshot,
        LocalRecheck(local: mkLocal(fp: 'fp-cloud')),
        CloudRecheck(
          readOk: true,
          cloud: mkCloud(fp: 'fp-cloud', stamp: 30),
          tombstonePair: tombPair(25),
        ),
      );
      expect(veto.reasons, contains(VetoReason.tombstonePairChanged));
    });

    test('格11+C3(ii): 水位压制前提 eff>credStamp; 对照已知空 A8 Push', () {
      final dead = adjudicate(
        mk(local: mkLocal(), cloud: mkCloud(stamp: 10), pair: waterPair(20)),
      );
      expect(has(dead, WriteActionKind.deleteLocal), isTrue);
      expect(has(dead, WriteActionKind.pushCredential), isFalse);
      final alive = adjudicate(
        mk(
          local: mkLocal(fp: 'fp-cloud'),
          cloud: mkCloud(fp: 'fp-cloud', stamp: 30),
          pair: waterPair(20),
        ),
      );
      expect(has(alive, WriteActionKind.deleteLocal), isFalse);
      final knownEmpty = adjudicate(mk(local: mkLocal()));
      expect(has(knownEmpty, WriteActionKind.pushCredential), isTrue);
    });

    test('格12 cloud 非空水位压制零 Push 不 Clear; cred>=eff 保留 Clear', () {
      final suppressed = adjudicate(
        mk(local: mkLocal(), cloud: mkCloud(stamp: 10), pair: waterPair(20)),
      );
      expect(has(suppressed, WriteActionKind.pushCredential), isFalse);
      expect(has(suppressed, WriteActionKind.clearTombstone), isFalse);
      final retained = adjudicate(
        mk(
          local: mkLocal(fp: 'fp-cloud'),
          cloud: mkCloud(fp: 'fp-cloud', stamp: 20),
          pair: tombPair(20),
        ),
      );
      expect(has(retained, WriteActionKind.clearTombstone), isTrue);
      expect(has(retained, WriteActionKind.deleteLocal), isFalse);
    });

    test('C3(iii) A2 重跑重采重登记: 新快照 eff 决定 observed', () {
      final stale = adjudicate(
        mk(local: mkLocal(), pair: tombPair(10),
            explicit: ExplicitAction.save),
      );
      expect(
        stale.firstOfKind(WriteActionKind.pushCredential)?.fallback.draft
            ?.observedTombStamp,
        10,
      );
      // 重跑轮重采快照 eff=20 后重新裁决登记, 不沿用旧 observed。
      final rerun = adjudicate(
        mk(local: mkLocal(), pair: tombPair(20),
            explicit: ExplicitAction.save),
      );
      expect(
        rerun.firstOfKind(WriteActionKind.pushCredential)?.fallback.draft
            ?.observedTombStamp,
        20,
      );
    });
  });

}
