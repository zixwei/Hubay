part of 'connector_sync_pipeline.dart';

// ---------------------------------------------------------------------------
// 裁决管线 adjudicate (A0-A10 全格, 优先级自上而下首个命中)
// ---------------------------------------------------------------------------

/// 单一裁决管线纯函数。输入同一次采集快照, 输出动作清单 + 展示类。
AdjudicationResult adjudicate(AccountInput input) {
  final normalized = normalizeIntentsDetailed(
    input.rawIntents,
    input.explicit,
  );
  final intent = normalized.intent;

  AdjudicationResult finish(
    String cell,
    List<SyncAction> writes,
    List<DisplayAction> displays, {
    bool countTombstoneAmbiguous = false,
  }) =>
      _result(
        cell,
        writes,
        displays,
        normalizedIntent: intent,
        droppedIntentCount: normalized.droppedCount,
        duplicateQidConflict: normalized.duplicateQidConflict,
        countTombstoneAmbiguous: countTombstoneAmbiguous,
      );

  // A0: cloudOk=false (N6 定版)。零云写、零裁决判死; 显式断开删本机为唯一例外。
  if (!input.cloudOk) {
    if (input.explicit == ExplicitAction.disconnect) {
      final local = input.local;
      final target = local?.cloudFingerprint ?? local?.fingerprint;
      final draft = _deleteDraft(input.identity, target);
      return finish(
        'A0-disconnect',
        <SyncAction>[
          if (local != null)
            _deleteLocalAction(
              input,
              'A0',
              // S2: A0 DeleteLocal 失败保留/登记同一 delete 意图。
              _registerFallback(draft, 'S2:deleteLocal-A0'),
              unconditional: true,
            ),
          _setIntentAction(input, 'A0', draft),
        ],
        const <DisplayAction>[],
      );
    }
    if (input.explicit == ExplicitAction.save) {
      if (input.local == null) {
        // G4: explicit=save + local 空采集层拒绝, 管线防御性零写降级。
        return finish(
          'A0-save-noLocal',
          const <SyncAction>[],
          <DisplayAction>[_degraded(input, DegradedReason.pendingSync)],
        );
      }
      // G2/N6: 离线显式保存登记 repush (observed=null, R-D 安全侧), 基线不动。
      return finish(
        'A0-save',
        <SyncAction>[
          _setIntentAction(
            input,
            'A0',
            _repushDraft(input.identity, RepushOrigin.explicitSave, null),
          ),
        ],
        <DisplayAction>[_degraded(input, DegradedReason.pendingSync)],
      );
    }
    // 无 explicit: 意图只增不减 (不清除), 本地/意图在场才降级展示 (I9)。
    final showDegraded = input.local != null || intent != null;
    return finish(
      'A0',
      const <SyncAction>[],
      showDegraded
          ? <DisplayAction>[_degraded(input, DegradedReason.pendingSync)]
          : const <DisplayAction>[],
    );
  }

  // A1: explicit=disconnect。云写传播删除 + DeleteLocal 无条件 (手势语义, N4);
  // 成功 SetIntent(null) 取代旧意图, 任一失败登记 delete (target=快照 cloud.fp)。
  if (input.explicit == ExplicitAction.disconnect) {
    final draft = _deleteDraft(input.identity, input.cloud?.fingerprint);
    final cloudWrite = SyncAction(
      kind: WriteActionKind.writeTombstoneAndDeleteCredential,
      identity: input.identity,
      cell: 'A1',
      fallback: _registerFallback(draft, 'N4:writeTombstone-A1'),
    );
    final requires = <WriteActionKind>{
      WriteActionKind.writeTombstoneAndDeleteCredential,
      if (input.local != null) WriteActionKind.deleteLocal,
    };
    return finish(
      'A1',
      <SyncAction>[
        cloudWrite,
        if (input.local != null)
          _deleteLocalAction(
            input,
            'A1',
            // S2: A1 DeleteLocal 失败登记同一 delete, 不 SetIntent(null)。
            _registerFallback(draft, 'S2:deleteLocal-A1'),
            unconditional: true,
          ),
        _setIntentAction(input, 'A1', null, requiresSuccessOf: requires),
      ],
      const <DisplayAction>[],
    );
  }

  // A2: explicit=save 且 local 非空。无条件 Push 压云值/墓碑 (用户意图语义, N3);
  // ClearTombstone 延下一轮保留格 (N4-iv), 本轮只 SetBaseline + SetIntent(null)。
  // observed 登记取快照 eff (v1.4); eff 未知 (pairKnown=false/migrationFence)
  // 时 observed=null, 次轮以新快照 eff 核 (架构补充救回格)。
  // C3(iii): 重跑须重采快照重登记 observed, 执行器职责, 本函数只读本轮快照。
  if (input.explicit == ExplicitAction.save) {
    final local = input.local;
    if (local == null) {
      // G4 防御格: 采集层保证不可达。
      return finish(
        'A2-noLocal',
        const <SyncAction>[],
        <DisplayAction>[_degraded(input, DegradedReason.badShape)],
      );
    }
    final eff = input.tombstonePair.effKnown
        ? effTombStamp(input.tombstonePair)
        : null;
    return finish(
      'A2',
      <SyncAction>[
        _pushAction(
          input,
          'A2',
          PushSource.a2ExplicitSave,
          _registerFallback(
            _repushDraft(input.identity, RepushOrigin.explicitSave, eff),
            'N4:push-A2',
          ),
        ),
        _setBaselineAction(
          input,
          'A2',
          local.fingerprint,
          requiresSuccessOf: const <WriteActionKind>{
            WriteActionKind.pushCredential,
          },
        ),
        _setIntentAction(
          input,
          'A2',
          null,
          requiresSuccessOf: const <WriteActionKind>{
            WriteActionKind.pushCredential,
          },
        ),
      ],
      <DisplayAction>[_normal(input)],
      countTombstoneAmbiguous: !input.tombstonePair.effKnown,
    );
  }

  // A3: intent=delete, explicit 空 (N1 五格)。
  if (intent != null && intent.kind == IntentKind.delete) {
    final cloud = input.cloud;
    // 格 (i): cloud 非空且 fp != target (含 target 空) -> 过期, 转无意图裁决
    // (含 A4, S1), 不跳格; SetIntent(null) 须子裁决主写成功才落 (I5/I13)。
    if (cloud != null && cloud.fingerprint != intent.targetFingerprint) {
      final sub = _adjudicateNoIntent(input);
      final mainKinds = sub.writes
          .where(
            (action) =>
                action.isCloudWrite ||
                action.kind == WriteActionKind.deleteLocal,
          )
          .map((action) => action.kind)
          .toSet();
      return finish(
        'A3(i)->${sub.cell}',
        <SyncAction>[
          ...sub.writes,
          _setIntentAction(
            input,
            'A3(i)',
            null,
            requiresSuccessOf: mainKinds,
          ),
        ],
        sub.displays,
        // 子裁决计数信号不得被包装层吞掉 (A7/A8 未知格)。
        countTombstoneAmbiguous: sub.countTombstoneAmbiguous,
      );
    }
    if (cloud != null) {
      // fp == target: 压制已成只删凭据 (iii), 未压制写墓碑+删凭据 (ii, 等戳重写拿新戳)。
      final suppressed = _provenSuppression(input);
      final cloudKind = suppressed
          ? WriteActionKind.deleteCredentialOnly
          : WriteActionKind.writeTombstoneAndDeleteCredential;
      final cell = suppressed ? 'A3(iii)' : 'A3(ii)';
      final requires = <WriteActionKind>{
        cloudKind,
        if (input.local != null) WriteActionKind.deleteLocal,
      };
      return finish(
        cell,
        <SyncAction>[
          SyncAction(
            kind: cloudKind,
            identity: input.identity,
            cell: cell,
            fallback: _retainFallback('N4:deleteCloud-A3'),
          ),
          if (input.local != null)
            _deleteLocalAction(
              input,
              cell,
              _retainFallback('N4:deleteLocal-A3'),
              requiresSuccessOf: <WriteActionKind>{cloudKind},
            ),
          _setIntentAction(input, cell, null, requiresSuccessOf: requires),
        ],
        const <DisplayAction>[],
      );
    }
    // cloud 空: 墓碑在场已达成不重写 (iv); 无墓碑只写墓碑传播 (v)。
    // v1.4: A3 (iv)/(v) 分流按现戳, 水位不改分流。
    if (input.tombstonePair.tombStamp != null) {
      return finish(
        'A3(iv)',
        <SyncAction>[
          if (input.local != null)
            _deleteLocalAction(
              input,
              'A3(iv)',
              _retainFallback('N4:deleteLocal-A3'),
            ),
          _setIntentAction(
            input,
            'A3(iv)',
            null,
            requiresSuccessOf: input.local != null
                ? const <WriteActionKind>{WriteActionKind.deleteLocal}
                : const <WriteActionKind>{},
          ),
        ],
        const <DisplayAction>[],
      );
    }
    final requires = <WriteActionKind>{
      WriteActionKind.writeTombstoneOnly,
      if (input.local != null) WriteActionKind.deleteLocal,
    };
    return finish(
      'A3(v)',
      <SyncAction>[
        SyncAction(
          kind: WriteActionKind.writeTombstoneOnly,
          identity: input.identity,
          cell: 'A3(v)',
          fallback: _retainFallback('N4:writeTombstoneOnly-A3'),
        ),
        if (input.local != null)
          _deleteLocalAction(
            input,
            'A3(v)',
            _retainFallback('N4:deleteLocal-A3'),
            requiresSuccessOf: const <WriteActionKind>{
              WriteActionKind.writeTombstoneOnly,
            },
          ),
        _setIntentAction(input, 'A3(v)', null, requiresSuccessOf: requires),
      ],
      const <DisplayAction>[],
    );
  }

  // A5: intent=repush, explicit 空 (N1 核 + v1.4 eff 核 + C2 未知守卫)。
  if (intent != null && intent.kind == IntentKind.repush) {
    return _adjudicateRepush(input, intent, finish);
  }

  // A4-A10: 无意图无 explicit。
  final sub = _adjudicateNoIntent(input);
  return finish(
    sub.cell,
    sub.writes,
    sub.displays,
    // 子裁决计数信号不得被包装层吞掉 (A7/A8 未知格)。
    countTombstoneAmbiguous: sub.countTombstoneAmbiguous,
  );
}
