part of 'connector_sync_pipeline_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerConnectorSyncPipelineTestPart3() {
  group('M1 执行前重查否决分格 (i-iii + iv/v/vi/vii)', () {
    AccountInput snapshot() => mk(
          local: mkLocal(),
          cloud: mkCloud(),
          pair: tombPair(10),
          intents: <SyncIntent>[repushIntent(observed: 10)],
        );

    LocalRecheck sameLocal() =>
        LocalRecheck(local: mkLocal(), rawIntentQids: const <int>{1});

    CloudRecheck sameCloud() => CloudRecheck(
          readOk: true,
          cloud: mkCloud(),
          tombstonePair: tombPair(10),
        );

    test('一致放行; 每类变异逐一否决 (I16)', () {
      expect(pushVeto(snapshot(), sameLocal(), sameCloud()).allowed, isTrue);

      final mutations = <MapEntry<VetoReason, VetoResult>>[
        MapEntry(
          VetoReason.localExistenceOrFingerprintChanged,
          pushVeto(
            snapshot(),
            LocalRecheck(
              local: mkLocal(fp: 'fp-changed'),
              rawIntentQids: const <int>{1},
            ),
            sameCloud(),
          ),
        ),
        MapEntry(
          VetoReason.rawQidSetChanged,
          pushVeto(
            snapshot(),
            LocalRecheck(local: mkLocal(), rawIntentQids: const <int>{1, 9}),
            sameCloud(),
          ),
        ),
        MapEntry(
          VetoReason.identityFieldsChanged,
          pushVeto(
            snapshot(),
            LocalRecheck(
              local: mkLocal(identity: otherId),
              rawIntentQids: const <int>{1},
            ),
            sameCloud(),
          ),
        ),
        MapEntry(
          VetoReason.cloudExistenceChanged,
          pushVeto(
            snapshot(),
            sameLocal(),
            CloudRecheck(readOk: true, tombstonePair: tombPair(10)),
          ),
        ),
        MapEntry(
          VetoReason.cloudFingerprintChanged,
          pushVeto(
            snapshot(),
            sameLocal(),
            CloudRecheck(
              readOk: true,
              cloud: mkCloud(fp: 'fp-changed'),
              tombstonePair: tombPair(10),
            ),
          ),
        ),
        MapEntry(
          VetoReason.cloudRereadFailed,
          pushVeto(snapshot(), sameLocal(), const CloudRecheck.failed()),
        ),
        MapEntry(
          VetoReason.tombstonePairChanged,
          pushVeto(
            snapshot(),
            sameLocal(),
            CloudRecheck(
              readOk: true,
              cloud: mkCloud(),
              tombstonePair: const TombstonePair(
                tombStamp: 10,
                clearedStamp: 10,
                clearedKind: ClearedKind.real,
              ),
            ),
          ),
        ),
      ];
      for (final entry in mutations) {
        expect(entry.value.vetoed, isTrue, reason: '${entry.key}');
        expect(entry.value.reasons, contains(entry.key));
        // 任一否决: A5 保留 / A7A8 不登记 / A2 登记 explicitSave (iii 除外)。
        expect(
          pushVetoDisposition(PushSource.a5Intent, snapshot(), entry.value)
              .kind,
          PushVetoDispositionKind.retainIntentVerbatimAndRerun,
        );
        expect(
          pushVetoDisposition(
                  PushSource.a7a8Recovery, snapshot(), entry.value)
              .kind,
          PushVetoDispositionKind.noIntentRerun,
        );
      }
    });

    test('A2 (iii) 身份变化不登记 + identityChanged (M1-3b)', () {
      final veto = pushVeto(
        snapshot(),
        LocalRecheck(
          local: mkLocal(identity: otherId),
          rawIntentQids: const <int>{1},
        ),
        sameCloud(),
      );
      final disposition =
          pushVetoDisposition(PushSource.a2ExplicitSave, snapshot(), veto);
      expect(
        disposition.kind,
        PushVetoDispositionKind.noRegisterIdentityChangedRerun,
      );
      expect(disposition.draft, isNull);
      expect(disposition.displayReason, DegradedReason.identityChanged);
    });

    test('登记前复核断开胜: 期望外新增 qid 不登记 (M1-3a)', () {
      expect(
        canRegisterNewIntent(
          expectedRawIntentQids: const <int>{1},
          currentRawIntentQids: const <int>{1},
        ),
        isTrue,
      );
      expect(
        canRegisterNewIntent(
          expectedRawIntentQids: const <int>{1},
          currentRawIntentQids: const <int>{1, 9},
        ),
        isFalse,
      );
    });

    test('S3-1 Clear 后重读三态处置', () {
      expect(
        clearTombstoneAftermath(id, rereadOk: false, cloudExists: false).kind,
        ClearAftermathKind.registerDeleteCarrier,
      );
      expect(
        clearTombstoneAftermath(id, rereadOk: false, cloudExists: true)
            .draft
            ?.targetFingerprint,
        isNull,
      );
      expect(
        clearTombstoneAftermath(id, rereadOk: true, cloudExists: false).kind,
        ClearAftermathKind.writeTombstoneOnly,
      );
      expect(
        clearTombstoneAftermath(id, rereadOk: true, cloudExists: true).kind,
        ClearAftermathKind.none,
      );
    });
  });

  group('不变量生成式断言', () {
    test('I9: cloudOk=false 全组合零云写, DeleteLocal 仅显式断开, 不清意图', () {
      for (final explicit in <ExplicitAction?>[
        null,
        ExplicitAction.save,
        ExplicitAction.disconnect,
      ]) {
        for (final local in <LocalEntry?>[null, mkLocal()]) {
          for (final intents in <List<SyncIntent>>[
            const <SyncIntent>[],
            <SyncIntent>[deleteIntent()],
            <SyncIntent>[repushIntent()],
          ]) {
            for (final pair in <TombstonePair>[
              const TombstonePair.knownEmpty(),
              tombPair(20),
              const TombstonePair.migrationFence(99),
              const TombstonePair.absent(),
            ]) {
              final r = adjudicate(
                mk(
                  local: local,
                  cloud: mkCloud(),
                  pair: pair,
                  intents: intents,
                  explicit: explicit,
                  cloudOk: false,
                ),
              );
              expect(r.hasCloudWrite, isFalse, reason: r.cell);
              expect(has(r, WriteActionKind.setBaseline), isFalse);
              if (has(r, WriteActionKind.deleteLocal)) {
                expect(explicit, ExplicitAction.disconnect);
                expect(local, isNotNull);
              }
              for (final action in r.writes) {
                expect(action.isSetIntentClear, isFalse, reason: r.cell);
              }
              expectOrdered(r);
            }
          }
        }
      }
    });

    test('I3/I4: 无 explicit 无意图时基线只随 Push/相等, Push 只 Rotated/cloud 空', () {
      final pairs = <TombstonePair>[
        const TombstonePair.knownEmpty(),
        tombPair(5),
        tombPair(20),
        waterPair(20),
        const TombstonePair.migrationFence(99),
        const TombstonePair.absent(),
      ];
      for (final pair in pairs) {
        for (final local in <LocalEntry>[
          mkLocal(fp: 'fp-cloud'),
          mkLocal(fp: 'fp-new', baseline: 'fp-cloud'),
          mkLocal(fp: 'fp-local', baseline: 'fp-base'),
          mkLocal(fp: 'fp-local', baseline: null),
        ]) {
          for (final cloud in <CloudEntry?>[
            null,
            mkCloud(fp: 'fp-cloud', stamp: 10),
            mkCloud(fp: 'fp-cloud', stamp: 30),
          ]) {
            final r = adjudicate(mk(local: local, cloud: cloud, pair: pair));
            if (has(r, WriteActionKind.setBaseline)) {
              final equal =
                  cloud != null && local.fingerprint == cloud.fingerprint;
              expect(
                has(r, WriteActionKind.pushCredential) || equal,
                isTrue,
                reason: 'I3 ${r.cell}',
              );
            }
            if (has(r, WriteActionKind.pushCredential)) {
              final rotated = cloud != null &&
                  baselineRule(local, cloud) ==
                      BaselineVerdict.localRotated;
              expect(cloud == null || rotated, isTrue,
                  reason: 'I4 ${r.cell}');
              expect(pair.effKnown, isTrue, reason: 'unknown push ${r.cell}');
            }
            expectOrdered(r);
          }
        }
      }
    });

    test('I5: 结算依赖与 fallback 保留/登记逐格', () {
      // A3(ii) 云写失败保留意图, DeleteLocal 依赖云写成功。
      final a3 = adjudicate(
        mk(
          local: mkLocal(),
          cloud: mkCloud(),
          intents: <SyncIntent>[deleteIntent()],
        ),
      );
      expect(
        a3
            .firstOfKind(WriteActionKind.writeTombstoneAndDeleteCredential)
            ?.fallback
            .kind,
        FallbackKind.retainIntentVerbatim,
      );
      // A5 压制 DeleteLocal 失败保留, 清意图依赖 DeleteLocal。
      final a5 = adjudicate(
        mk(
          local: mkLocal(),
          cloud: mkCloud(stamp: 10),
          pair: tombPair(20),
          intents: <SyncIntent>[repushIntent(observed: 20)],
        ),
      );
      expect(
        a5.firstOfKind(WriteActionKind.deleteLocal)?.fallback.kind,
        FallbackKind.retainIntentVerbatim,
      );
      // A1 DeleteLocal 无条件但 fallback 登记 delete (S2)。
      final a1 = adjudicate(
        mk(
          local: mkLocal(),
          cloud: mkCloud(),
          explicit: ExplicitAction.disconnect,
        ),
      );
      final a1Delete = a1.firstOfKind(WriteActionKind.deleteLocal)!;
      expect(a1Delete.unconditional, isTrue);
      expect(a1Delete.fallback.kind, FallbackKind.registerDraft);
    });

    test('I6: disconnect 结算后他机判死/不展示, 旧 repush 不复活', () {
      for (final cloud in <CloudEntry?>[null, mkCloud(stamp: 10)]) {
        final r = adjudicate(
          mk(local: mkLocal(), cloud: cloud, pair: waterPair(20)),
        );
        expect(has(r, WriteActionKind.pushCredential), isFalse);
        expect(has(r, WriteActionKind.deleteLocal), isTrue);
      }
      final stale = adjudicate(
        mk(
          local: mkLocal(),
          pair: waterPair(20),
          intents: <SyncIntent>[
            repushIntent(origin: RepushOrigin.explicitSave, observed: 10),
          ],
        ),
      );
      expect(has(stale, WriteActionKind.pushCredential), isFalse);
    });

    test('I8: 戳关系生成式双向 (保留 Clear / 压制不 Clear)', () {
      for (final eff in <int>[5, 10, 20]) {
        for (final cred in <int>[5, 10, 20]) {
          final r = adjudicate(
            mk(
              local: mkLocal(fp: 'fp-cloud'),
              cloud: mkCloud(fp: 'fp-cloud', stamp: cred),
              pair: tombPair(eff),
            ),
          );
          if (eff > cred) {
            expect(has(r, WriteActionKind.deleteLocal), isTrue,
                reason: 'eff=$eff cred=$cred');
            expect(has(r, WriteActionKind.clearTombstone), isFalse);
          } else {
            expect(has(r, WriteActionKind.deleteLocal), isFalse,
                reason: 'eff=$eff cred=$cred');
            expect(has(r, WriteActionKind.clearTombstone), isTrue,
                reason: 'eff=$eff cred=$cred');
          }
        }
      }
    });

    test('I13: delete 过期零云删 / repush 过期零 Push 生成式', () {
      for (final pair in <TombstonePair>[
        const TombstonePair.knownEmpty(),
        tombPair(20),
        waterPair(20),
      ]) {
        final del = adjudicate(
          mk(
            local: mkLocal(fp: 'fp-new', baseline: 'fp-new'),
            cloud: mkCloud(fp: 'fp-new', stamp: 30),
            pair: pair,
            intents: <SyncIntent>[deleteIntent(target: 'fp-old')],
          ),
        );
        expect(
          has(del, WriteActionKind.writeTombstoneAndDeleteCredential),
          isFalse,
        );
        expect(has(del, WriteActionKind.deleteCredentialOnly), isFalse);
        expect(has(del, WriteActionKind.writeTombstoneOnly), isFalse);

        for (final cloud in <CloudEntry?>[
          null,
          mkCloud(stamp: 10),
          mkCloud(stamp: 30),
        ]) {
          final rep = adjudicate(
            mk(
              local: mkLocal(),
              cloud: cloud,
              pair: pair.tombStamp == null && pair.clearedStamp == null
                  ? waterPair(20)
                  : pair,
              intents: <SyncIntent>[repushIntent(observed: 10)],
            ),
          );
          expect(has(rep, WriteActionKind.pushCredential), isFalse,
              reason: rep.cell);
        }
      }
    });

    test('I16: 否决处置不含 SetBaseline/SetIntent(null) 语义 (草案面)', () {
      final snapshot = mk(local: mkLocal(), cloud: mkCloud(), pair: tombPair(10));
      final veto = pushVeto(
        snapshot,
        LocalRecheck(local: mkLocal()),
        const CloudRecheck.failed(),
      );
      for (final source in PushSource.values) {
        final disposition = pushVetoDisposition(source, snapshot, veto);
        expect(disposition.rerun, isTrue);
        // 处置只可能是登记 explicitSave 草案 / 保留 / 不登记, 永不清意图。
        if (disposition.draft != null) {
          expect(disposition.draft?.kind, IntentKind.repush);
          expect(disposition.draft?.origin, RepushOrigin.explicitSave);
        }
      }
    });
  });

}
