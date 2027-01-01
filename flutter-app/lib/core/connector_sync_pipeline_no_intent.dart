part of 'connector_sync_pipeline.dart';

/// A4-A10 无意图裁决 (delete 过期转入亦走此, S1 含 A4)。
AdjudicationResult _adjudicateNoIntent(AccountInput input) {
  final local = input.local;
  final cloud = input.cloud;
  final pair = input.tombstonePair;
  final eff = effTombStamp(pair);

  // A4: 已证实压制 (eff 输入单点, v1.4; 未知只认真实压制)。
  // DeleteLocal (若有) + 不展示云端, 墓碑/水位保留。格 11/12 压制分支前提 eff>credStamp。
  if (_provenSuppression(input)) {
    return _result(
      'A4',
      <SyncAction>[
        if (local != null)
          _deleteLocalAction(
            input,
            'A4',
            _retryFallback('N4:deleteLocal-A4'),
          ),
      ],
      const <DisplayAction>[],
    );
  }

  // A6/A7: local 与 cloud 均非空。
  if (local != null && cloud != null) {
    if (local.fingerprint == cloud.fingerprint) {
      // A6: 指纹相等 SetBaseline + 保留格 ClearTombstone (N5)。
      final ambiguous = !pair.effKnown &&
          eff != null &&
          cloud.serverStamp < eff &&
          !_shouldClearTombstone(input);
      return _result(
        'A6',
        <SyncAction>[
          ..._maybeClear(input, 'A6'),
          _setBaselineAction(input, 'A6', cloud.fingerprint),
        ],
        <DisplayAction>[
          if (ambiguous)
            _degraded(input, DegradedReason.tombstoneAmbiguous)
          else if (cloud.usable)
            _normal(input)
          else
            _degraded(input, cloud.unusableReason!),
        ],
      );
    }
    // A7: 基线规则单点。
    if (baselineRule(local, cloud) == BaselineVerdict.localRotated) {
      if (!pair.effKnown) {
        // 未知格 fail-closed: 零 Push、不 DeleteLocal、降级计数 (C2 同族)。
        return _result(
          'A7-unknown',
          const <SyncAction>[],
          <DisplayAction>[
            _degraded(input, DegradedReason.tombstoneAmbiguous),
          ],
          countTombstoneAmbiguous: true,
        );
      }
      return _result(
        'A7-localRotated',
        <SyncAction>[
          _pushAction(
            input,
            'A7',
            PushSource.a7a8Recovery,
            _registerFallback(
              _repushDraft(input.identity, RepushOrigin.recovery, eff),
              'N4:push-A7A8',
            ),
          ),
          _setBaselineAction(
            input,
            'A7',
            local.fingerprint,
            requiresSuccessOf: const <WriteActionKind>{
              WriteActionKind.pushCredential,
            },
          ),
        ],
        <DisplayAction>[_normal(input)],
      );
    }
    return _result(
      'A7-cloudWins',
      _maybeClear(input, 'A7-cloudWins'),
      <DisplayAction>[_degraded(input, DegradedReason.cloudWins)],
    );
  }

  // A8: local 非空、cloud 空、无已证实压制。未知格零 Push 降级不判死 (格 9)。
  if (local != null && cloud == null) {
    if (!pair.effKnown) {
      return _result(
        'A8-unknown',
        const <SyncAction>[],
        <DisplayAction>[
          _degraded(input, DegradedReason.tombstoneAmbiguous),
        ],
        countTombstoneAmbiguous: true,
      );
    }
    return _result(
      'A8',
      <SyncAction>[
        _pushAction(
          input,
          'A8',
          PushSource.a7a8Recovery,
          _registerFallback(
            _repushDraft(input.identity, RepushOrigin.recovery, eff),
            'N4:push-A7A8',
          ),
        ),
        _setBaselineAction(
          input,
          'A8',
          local.fingerprint,
          requiresSuccessOf: const <WriteActionKind>{
            WriteActionKind.pushCredential,
          },
        ),
      ],
      <DisplayAction>[_normal(input)],
    );
  }

  // A9: local 空、cloud 非空、无压制。云端恢复展示, 不写本机密钥。
  if (local == null && cloud != null) {
    final ambiguous = !pair.effKnown &&
        eff != null &&
        cloud.serverStamp < eff &&
        !_shouldClearTombstone(input);
    return _result(
      'A9',
      _maybeClear(input, 'A9'),
      <DisplayAction>[
        _cloudOnly(
          input,
          ambiguous
              ? DegradedReason.tombstoneAmbiguous
              : cloud.unusableReason,
        ),
      ],
    );
  }

  // A10: 全空/仅墓碑 (已证实压制已在 A4 处理; 未知 fence 全空无展示无写)。
  return _result('A10', const <SyncAction>[], const <DisplayAction>[]);
}
