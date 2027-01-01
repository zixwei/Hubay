// Octopus #342 硬化: 生成式矩阵测试 (flutter_test 风格)。
// 期望由不变量 I3/I4/I5/I6/I8/I9/I13/I16 与设计格语义推出, 不逐格抄裁决表。
// 管线模块: flutter-app/lib/core/connector_sync_pipeline.dart。
import 'package:flutter_test/flutter_test.dart';

import 'package:octopus/core/connector_sync_pipeline.dart';

part 'connector_sync_pipeline_test_part1.dart';
part 'connector_sync_pipeline_test_part2.dart';
part 'connector_sync_pipeline_test_part3.dart';
part 'connector_sync_pipeline_test_part4.dart';

const IdentityFields id = IdentityFields(stableId: 'stable-1', channel: 'ch-1');
const IdentityFields otherId =
    IdentityFields(stableId: 'stable-2', channel: 'ch-1');

LocalEntry mkLocal({
  String fp = 'fp-local',
  String? baseline = 'fp-base',
  IdentityFields identity = id,
}) =>
    LocalEntry(identity: identity, fingerprint: fp, cloudFingerprint: baseline);

CloudEntry mkCloud({
  String fp = 'fp-cloud',
  int stamp = 10,
  bool expired = false,
  bool hasGrant = true,
  bool badShape = false,
}) =>
    CloudEntry(
      identity: id,
      fingerprint: fp,
      serverStamp: stamp,
      expired: expired,
      hasGrant: hasGrant,
      badShape: badShape,
    );

AccountInput mk({
  LocalEntry? local,
  CloudEntry? cloud,
  TombstonePair pair = const TombstonePair.knownEmpty(),
  List<SyncIntent> intents = const <SyncIntent>[],
  ExplicitAction? explicit,
  bool cloudOk = true,
}) =>
    AccountInput(
      identity: id,
      local: local,
      cloud: cloud,
      tombstonePair: pair,
      rawIntents: intents,
      explicit: explicit,
      cloudOk: cloudOk,
    );

SyncIntent deleteIntent({String? target = 'fp-cloud', int qid = 1}) =>
    SyncIntent(
      kind: IntentKind.delete,
      qid: qid,
      identity: id,
      targetFingerprint: target,
    );

SyncIntent repushIntent({
  RepushOrigin origin = RepushOrigin.recovery,
  int? observed,
  int qid = 1,
}) =>
    SyncIntent(
      kind: IntentKind.repush,
      qid: qid,
      identity: id,
      observedTombStamp: observed,
      origin: origin,
    );

TombstonePair tombPair(int tomb) => TombstonePair(tombStamp: tomb);

TombstonePair waterPair(int cleared) => TombstonePair(
      clearedStamp: cleared,
      clearedKind: ClearedKind.real,
    );

bool has(AdjudicationResult r, WriteActionKind kind) => r.hasKind(kind);

bool hasDisplay(
  AdjudicationResult r,
  DisplayKind kind, [
  DegradedReason? reason,
]) =>
    r.displays.any(
      (d) => d.kind == kind && (reason == null || d.reason == reason),
    );

int rankOf(WriteActionKind kind) {
  // N4 顺序: 云写 -> DeleteLocal -> SetBaseline -> SetIntent。
  if (kind == WriteActionKind.deleteLocal) return 1;
  if (kind == WriteActionKind.setBaseline) return 2;
  if (kind == WriteActionKind.setIntent) return 3;
  return 0;
}

void expectOrdered(AdjudicationResult r) {
  for (var i = 1; i < r.writes.length; i++) {
    expect(
      rankOf(r.writes[i].kind) >= rankOf(r.writes[i - 1].kind),
      isTrue,
      reason: 'N4 order violated in ${r.cell}: ${r.writes}',
    );
  }
}

void main() {
  _registerConnectorSyncPipelineTestPart1();
  _registerConnectorSyncPipelineTestPart2();
  _registerConnectorSyncPipelineTestPart3();
  _registerConnectorSyncPipelineTestPart4();
}
