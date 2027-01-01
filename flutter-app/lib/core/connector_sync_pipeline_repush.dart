part of 'connector_sync_pipeline.dart';

/// A5 repush 核与分流。判定式 (C2): eff 已知时过期当且仅当 eff > observed;
/// eff 未知 (absent/migrationFence 未决) 走前置守卫零 Push 不 DeleteLocal,
/// 未知格不 DeleteLocal 为特定覆盖, 优先于 A5 cloud 空 DeleteLocal (wuse 次要项)。
AdjudicationResult _adjudicateRepush(
  AccountInput input,
  SyncIntent intent,
  AdjudicationResult Function(
    String,
    List<SyncAction>,
    List<DisplayAction>, {
    bool countTombstoneAmbiguous,
  }) finish,
) {
  final pair = input.tombstonePair;
  final eff = effTombStamp(pair);
  final observed = intent.observedTombStamp;
  final cloud = input.cloud;
  final local = input.local;

  // 真实过期证据: 现戳新于 observed (含 observed 空现戳非空), eff 未知亦成立。
  final tomb = pair.tombStamp;
  final realExpired =
      tomb != null && (observed == null || tomb > observed);
  // eff 未知 (pairKnown=false 或 migrationFence) 一律前置守卫, 无例外放行 (C2)。
  final effDecidable = pair.effKnown;

  if (!realExpired && !effDecidable) {
    // 未知守卫 (C2/格 9): 不判未过期、零 Push、不 DeleteLocal;
    // 清意图 + 降级 tombstoneAmbiguous + 计数 (执行器记计数)。
    // 格 9 A5 分支按 cloud 空/非空拆格 (wuse 次要项), 处置同为 fail-closed。
    final cell = cloud == null ? 'A5-unknown-cloudEmpty' : 'A5-unknown-cloudNonEmpty';
    return finish(
      cell,
      <SyncAction>[_setIntentAction(input, cell, null)],
      <DisplayAction>[
        if (local != null)
          _degraded(input, DegradedReason.tombstoneAmbiguous)
        else if (cloud != null)
          _cloudOnly(input, DegradedReason.tombstoneAmbiguous),
      ],
      countTombstoneAmbiguous: true,
    );
  }

  final expired = realExpired ||
      (eff != null && (observed == null || eff > observed));
  if (expired) {
    // 过期: SetIntent(null) 转 A4 裁决 (格 b/格 1), 零 Push (I13)。
    // 压制成立 (含 cloud 空 eff 非空) 判死 DeleteLocal; credStamp >= eff
    // 凭据胜则保留展示 + ClearTombstone, 本轮不 Push (C3(ii) 前提 eff>credStamp)。
    if (_provenSuppression(input) || cloud == null) {
      return finish(
        'A5-expired-A4',
        <SyncAction>[
          if (local != null)
            _deleteLocalAction(
              input,
              'A5-expired',
              _retainFallback('N4:deleteLocal-A5'),
            ),
          _setIntentAction(
            input,
            'A5-expired',
            null,
            requiresSuccessOf: local != null
                ? const <WriteActionKind>{WriteActionKind.deleteLocal}
                : const <WriteActionKind>{},
          ),
        ],
        const <DisplayAction>[],
      );
    }
    final clear = _maybeClear(input, 'A5-expired-retained');
    final equal = local != null && local.fingerprint == cloud.fingerprint;
    return finish(
      'A5-expired-retained',
      <SyncAction>[
        ...clear,
        if (equal)
          _setBaselineAction(input, 'A5-expired-retained', cloud.fingerprint),
        _setIntentAction(
          input,
          'A5-expired-retained',
          null,
          requiresSuccessOf: clear.isEmpty
              ? const <WriteActionKind>{}
              : const <WriteActionKind>{WriteActionKind.clearTombstone},
        ),
      ],
      <DisplayAction>[
        if (local != null)
          equal
              ? (cloud.usable
                  ? _normal(input)
                  : _degraded(input, cloud.unusableReason!))
              : _degraded(input, DegradedReason.cloudWins)
        else
          _cloudOnly(input, cloud.unusableReason),
      ],
    );
  }

  // 未过期。local 空: 意图无对象, 清除 (N1); 压制时不展示云端。
  if (local == null) {
    final suppressed = _provenSuppression(input);
    return finish(
      'A5-noLocal',
      <SyncAction>[_setIntentAction(input, 'A5-noLocal', null)],
      <DisplayAction>[
        if (cloud != null && !suppressed)
          _cloudOnly(input, cloud.unusableReason),
      ],
    );
  }

  // 墓碑压制且 cloud 非空 (observed 已见此 eff): 不 Push, 删本机后清意图 (N1)。
  if (cloud != null && _provenSuppression(input)) {
    return finish(
      'A5-suppressed',
      <SyncAction>[
        _deleteLocalAction(
          input,
          'A5-suppressed',
          _retainFallback('N4:deleteLocal-A5'),
        ),
        _setIntentAction(
          input,
          'A5-suppressed',
          null,
          requiresSuccessOf: const <WriteActionKind>{
            WriteActionKind.deleteLocal,
          },
        ),
      ],
      const <DisplayAction>[],
    );
  }

  // cloud 空: Push 恢复 (墓碑清除延下一轮, N4-iv); 失败保留原意图逐字 (I14)。
  if (cloud == null) {
    return finish(
      'A5-cloudEmpty',
      <SyncAction>[
        _pushAction(
          input,
          'A5',
          PushSource.a5Intent,
          _retainFallback('N4:push-A5'),
        ),
        _setBaselineAction(
          input,
          'A5',
          local.fingerprint,
          requiresSuccessOf: const <WriteActionKind>{
            WriteActionKind.pushCredential,
          },
        ),
        _setIntentAction(
          input,
          'A5',
          null,
          requiresSuccessOf: const <WriteActionKind>{
            WriteActionKind.pushCredential,
          },
        ),
      ],
      <DisplayAction>[_normal(input)],
    );
  }

  // cloud 非空未压制: explicitSave 强制推 (格 d, 只压云值/基线不压 eff 核),
  // recovery 套 baselineRule 单点。
  if (intent.effectiveOrigin == RepushOrigin.explicitSave) {
    return finish(
      'A5-explicitSave',
      <SyncAction>[
        _pushAction(
          input,
          'A5',
          PushSource.a5Intent,
          _retainFallback('N4:push-A5'),
        ),
        _setBaselineAction(
          input,
          'A5',
          local.fingerprint,
          requiresSuccessOf: const <WriteActionKind>{
            WriteActionKind.pushCredential,
          },
        ),
        _setIntentAction(
          input,
          'A5',
          null,
          requiresSuccessOf: const <WriteActionKind>{
            WriteActionKind.pushCredential,
          },
        ),
      ],
      <DisplayAction>[_normal(input)],
    );
  }

  switch (baselineRule(local, cloud)) {
    case BaselineVerdict.equal:
      return finish(
        'A5-equal',
        <SyncAction>[
          ..._maybeClear(input, 'A5-equal'),
          _setBaselineAction(input, 'A5-equal', cloud.fingerprint),
          _setIntentAction(input, 'A5-equal', null),
        ],
        <DisplayAction>[
          cloud.usable
              ? _normal(input)
              : _degraded(input, cloud.unusableReason!),
        ],
      );
    case BaselineVerdict.localRotated:
      return finish(
        'A5-localRotated',
        <SyncAction>[
          _pushAction(
            input,
            'A5',
            PushSource.a5Intent,
            _retainFallback('N4:push-A5'),
          ),
          _setBaselineAction(
            input,
            'A5',
            local.fingerprint,
            requiresSuccessOf: const <WriteActionKind>{
              WriteActionKind.pushCredential,
            },
          ),
          _setIntentAction(
            input,
            'A5',
            null,
            requiresSuccessOf: const <WriteActionKind>{
              WriteActionKind.pushCredential,
            },
          ),
        ],
        <DisplayAction>[_normal(input)],
      );
    case BaselineVerdict.cloudWins:
      return finish(
        'A5-cloudWins',
        <SyncAction>[
          ..._maybeClear(input, 'A5-cloudWins'),
          _setIntentAction(input, 'A5-cloudWins', null),
        ],
        <DisplayAction>[_degraded(input, DegradedReason.cloudWins)],
      );
  }
}
