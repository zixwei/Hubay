part of 'third_party_connectors.dart';

mixin _ThirdPartyStoreExecute on _ThirdPartyConnectorStoreCore {
  /// 执行器: 动作按清单序, requiresSuccessOf 依赖跳过; 破坏性/
  /// Push 执行前本机重查, Push 另加云 detailTriple 否决并按
  /// pushVetoDisposition 分格, ClearTombstone 执行前 C2 整对
  /// 比对 + 成功后 clearTombstoneAftermath; 否决标记重跑一轮
  /// (重采快照+队列再裁决该身份, 至多一轮防循环)。
  @override
  Future<_ExecOutcome> _executeCluster(
    _Cluster cluster, {
    ExplicitAction? explicit,
    bool allowRerun = true,
  }) async {
    final AccountInput input = cluster.toInput(explicit);
    final AdjudicationResult result = adjudicate(input);
    if (result.countTombstoneAmbiguous) {
      _countSync('tombstoneAmbiguous');
    }
    if (result.duplicateQidConflict) {
      _countSync('supersededByNewIntent');
    }
    final Set<int> expectedQids = <int>{...input.rawIntentQids};
    final Set<WriteActionKind> succeeded = <WriteActionKind>{};
    bool allOk = true;
    bool deletedLocal = false;
    bool cloudDeleted = false;
    bool identityChanged = false;
    String? baseline;
    bool rerun = false;
    final ConnectorCloudSync? cloud = _cloud;
    final int nowMs = DateTime.now().millisecondsSinceEpoch;

    // 去重孤儿先清: 与主写独立, 本机重查保护重连竞态。
    for (final CloudConnectorAccount orphan in cluster.orphanClouds) {
      await _executeOrphanCleanup(
        cluster,
        orphan.accountId,
        input,
        expectedQids,
      );
    }
    for (final SyncAction action in result.writes) {
      if (!action.requiresSuccessOf.every(succeeded.contains)) {
        allOk = false;
        continue;
      }
      bool ok = false;
      bool vetoed = false;
      bool alreadyHandled = false;
      switch (action.kind) {
        case WriteActionKind.pushCredential:
          final LocalRecheck localReread = await _localRecheck(cluster);
          final CloudRecheck cloudReread = await _cloudRecheck(cluster);
          final VetoResult veto = pushVeto(
            _vetoSnapshot(cluster, input),
            localReread,
            cloudReread,
            expectedRawIntentQids: expectedQids,
          );
          if (veto.vetoed) {
            vetoed = true;
            final PushSource source =
                action.pushSource ?? PushSource.a7a8Recovery;
            final PushVetoDisposition disposition =
                pushVetoDisposition(source, input, veto);
            switch (disposition.kind) {
              case PushVetoDispositionKind.registerExplicitSaveAndRerun:
                // A2 登记 explicitSave, observed=快照 eff/未知 null
                // (草案由管线分格给出)。
                final IntentDraft? draft = disposition.draft;
                if (draft != null) {
                  try {
                    final int? qid = await _registerIntentDraft(
                      cluster: cluster,
                      draft: draft,
                      expectedQids: expectedQids,
                    );
                    if (qid != null) expectedQids.add(qid);
                  } catch (_) {
                    _countSync('persistenceError');
                  }
                }
                break;
              case PushVetoDispositionKind.retainIntentVerbatimAndRerun:
                // A5 保留逐字, 不动队列。
                break;
              case PushVetoDispositionKind.noIntentRerun:
                // A7/A8 不登记。
                break;
              case PushVetoDispositionKind
                    .noRegisterIdentityChangedRerun:
                // (iii) identityChanged 降级计数, 旧/新身份均不登记。
                identityChanged = true;
                _countSync('identityChanged');
                break;
              case PushVetoDispositionKind.notVetoed:
                break;
            }
            break;
          }
          final ThirdPartyAccount? local = cluster.localAccount;
          final String? key = local == null
              ? null
              : await _storedSecret(cluster.def, local);
          if (cloud == null ||
              local == null ||
              key == null ||
              key.isEmpty) {
            ok = false;
          } else {
            ok = await cloud.pushAccount(
              connectorId: cluster.def.id,
              accountId: cluster.cloud?.accountId ?? local.accountId,
              key: key,
              label: local.accountLabel ?? cluster.cloud?.label,
              stableId: local.stableId ?? cluster.cloud?.stableId,
              identities: local.identities.isNotEmpty
                  ? local.identities
                  : (cluster.cloud?.identities ?? local.identities),
              connectedAt: local.connectedAt ?? cluster.cloud?.connectedAt,
              baseUrl: local.baseUrl ?? cluster.cloud?.baseUrl,
              version: nowMs,
            );
          }
          break;
        case WriteActionKind.clearTombstone:
          final LocalRecheck localReread = await _localRecheck(cluster);
          final CloudRecheck cloudReread = await _cloudRecheck(cluster);
          final VetoResult veto = clearTombstoneVeto(
            _vetoSnapshot(cluster, input),
            localReread,
            cloudReread,
            expectedRawIntentQids: expectedQids,
          );
          if (veto.vetoed) {
            vetoed = true;
            break;
          }
          final String clearId = cluster.pairAccountId ??
              cluster.cloud?.accountId ??
              cluster.accountId;
          ok = cloud != null &&
              (await cloud.clearTombstone(cluster.def.id, clearId));
          if (ok) {
            // S3-1 aftermath: 重读失败登记 delete target=null 载体,
            // 凭据消失补 WriteTombstoneOnly, 仍在无动作; 登记受
            // canRegisterNewIntent 复核 (在登记原语内)。
            final CloudDetailTriple triple =
                await cloud.detailTriple(cluster.def.id, clearId);
            final ClearAftermath aftermath = clearTombstoneAftermath(
              cluster.identityFields,
              rereadOk: triple.readOk,
              cloudExists: triple.exists,
            );
            switch (aftermath.kind) {
              case ClearAftermathKind.none:
                break;
              case ClearAftermathKind.registerDeleteCarrier:
                final IntentDraft? draft = aftermath.draft;
                if (draft != null) {
                  try {
                    final int? qid = await _registerIntentDraft(
                      cluster: cluster,
                      draft: draft,
                      expectedQids: expectedQids,
                    );
                    if (qid != null) expectedQids.add(qid);
                  } catch (_) {
                    _countSync('persistenceError');
                  }
                }
                break;
              case ClearAftermathKind.writeTombstoneOnly:
                final SyncAction supplementAction =
                    writeTombstoneOnlyAfterClearAction(
                        cluster.identityFields);
                final bool supplementOk = await cloud.writeTombstoneOnly(
                  cluster.def.id,
                  clearId,
                  label: cluster.label,
                  stableId: cluster.stableId,
                  identities: cluster.identities,
                );
                if (!supplementOk) {
                  allOk = false;
                  await _applyFallback(cluster, supplementAction, expectedQids);
                }
                break;
            }
          }
          break;
        case WriteActionKind.writeTombstoneAndDeleteCredential:
        case WriteActionKind.writeTombstoneOnly:
        case WriteActionKind.deleteCredentialOnly:
          if (!action.unconditional) {
            final LocalRecheck localReread =
                await _localRecheck(cluster);
            final VetoResult veto = destructiveVeto(
              input,
              localReread,
              expectedRawIntentQids: expectedQids,
            );
            if (veto.vetoed) {
              vetoed = true;
              if (explicit != null) {
                // 显式断开云写被否决: 登记 delete target=快照
                // cloud fp (fallback 草案), DeleteLocal 无条件
                // 照常执行, 不重跑丢手势。
                allOk = false;
                alreadyHandled = true;
                await _applyFallback(cluster, action, expectedQids);
                break;
              }
              break;
            }
          }
          if (cloud == null) {
            ok = false;
          } else if (action.kind ==
              WriteActionKind.writeTombstoneAndDeleteCredential) {
            ok = await cloud.removeAccount(
              cluster.def.id,
              cluster.cloud?.accountId ?? cluster.accountId,
              label: cluster.label,
              stableId: cluster.stableId,
              identities: cluster.identities,
              version: nowMs,
            );
            if (ok) cloudDeleted = true;
          } else if (action.kind == WriteActionKind.writeTombstoneOnly) {
            ok = await cloud.writeTombstoneOnly(
              cluster.def.id,
              cluster.cloud?.accountId ?? cluster.accountId,
              label: cluster.label,
              stableId: cluster.stableId,
              identities: cluster.identities,
            );
          } else {
            ok = await cloud.deleteCredentialOnly(
              cluster.def.id,
              cluster.cloud?.accountId ?? cluster.accountId,
            );
            if (ok) cloudDeleted = true;
          }
          break;
        case WriteActionKind.deleteLocal:
          if (!action.unconditional) {
            final LocalRecheck localReread =
                await _localRecheck(cluster);
            final VetoResult veto = destructiveVeto(
              input,
              localReread,
              expectedRawIntentQids: expectedQids,
            );
            if (veto.vetoed) {
              vetoed = true;
              break;
            }
          }
          ok = await _deleteLocalEntry(cluster);
          if (ok) deletedLocal = true;
          break;
        case WriteActionKind.setBaseline:
          final String? fp = action.baselineFingerprint;
          ok = fp != null && await _setBaselineEntry(cluster, fp);
          if (ok) baseline = fp;
          break;
        case WriteActionKind.setIntent:
          try {
            final IntentDraft? draft = action.intentDraft;
            if (draft == null) {
              // 清快照 raw qid 集 (合并写保留期间入队);
              // 通配 qid 不在此清, 全部展开簇结算后统一清。
              final Set<int> toClear = expectedQids
                  .intersection(input.rawIntentQids)
                  .difference(cluster.fromWildcardQids);
              await _clearIntentQids(cluster.def.id, toClear);
              expectedQids.removeAll(toClear);
            } else {
              final int? qid = await _registerIntentDraft(
                cluster: cluster,
                draft: draft,
                expectedQids: expectedQids,
              );
              if (qid != null) expectedQids.add(qid);
            }
            ok = true;
          } catch (_) {
            _countSync('persistenceError');
            ok = false;
          }
          break;
      }
      // 破坏性云写 aftermath 救回 (R4-3/R5-1/R5-2): 快照时
      // 本机无条目、云写进行中重连保存本机落盘时, 执行前重查
      // 已错过该落盘, 若照计划结算 delete 意图, 新本机条目
      // 下一轮会被墓碑判死。写后重读本机, 见新条目即登记
      // repush explicitSave (observed=写后 eff, eff 已知才
      // 登记; 期望外新意图已在队列时不重复登记) 并重跑一轮
      // 由 A5 裁决。显式断开手势不救回, 不逆手势语义。
      if (!vetoed &&
          !alreadyHandled &&
          explicit == null &&
          allowRerun &&
          input.local == null &&
          (action.kind ==
                  WriteActionKind.writeTombstoneAndDeleteCredential ||
              action.kind == WriteActionKind.writeTombstoneOnly ||
              action.kind == WriteActionKind.deleteCredentialOnly)) {
        final LocalRecheck afterLocal = await _localRecheck(cluster);
        if (afterLocal.local != null) {
          final CloudRecheck afterCloud = await _cloudRecheck(cluster);
          final TombstonePair? afterPair = afterCloud.tombstonePair;
          if (afterCloud.readOk &&
              afterPair != null &&
              afterPair.effKnown) {
            final bool hasNewIntent = afterLocal.rawIntentQids
                .difference(expectedQids)
                .isNotEmpty;
            if (!hasNewIntent) {
              try {
                final int? qid = await _registerIntentDraft(
                  cluster: cluster,
                  draft: IntentDraft(
                    kind: IntentKind.repush,
                    identity: cluster.identityFields,
                    observedTombStamp: effTombStamp(afterPair),
                    origin: RepushOrigin.explicitSave,
                  ),
                  expectedQids: expectedQids,
                );
                if (qid != null) expectedQids.add(qid);
              } catch (_) {
                _countSync('persistenceError');
              }
            }
            if (!ok) {
              allOk = false;
              await _applyFallback(cluster, action, expectedQids);
            } else {
              succeeded.add(action.kind);
            }
            rerun = true;
            break;
          }
        }
      }
      if (alreadyHandled) continue;
      if (vetoed) {
        allOk = false;
        rerun = allowRerun;
        break;
      }
      if (ok) {
        succeeded.add(action.kind);
      } else {
        allOk = false;
        await _applyFallback(cluster, action, expectedQids);
      }
    }

    if (rerun) {
      // 重跑一轮: 重采快照+队列再裁决该身份 (explicit 清空,
      // A2 已登记 explicitSave 意图由 A5 承接)。
      final ({List<_Cluster> clusters, bool cloudOk}) freshCollected =
          await _collectClusters(cluster.def);
      final List<_Cluster> fresh = freshCollected.clusters;
      final _Cluster? again = _findClusterFor(
        fresh,
        accountId: cluster.accountId,
        stableId: cluster.stableId,
        identities: cluster.identities,
      );
      if (again != null) {
        final _ExecOutcome rerunOutcome = await _executeCluster(
          again,
          allowRerun: false,
        );
        return _ExecOutcome(
          cluster: again,
          displays: rerunOutcome.displays,
          deletedLocal: deletedLocal || rerunOutcome.deletedLocal,
          cloudDeleted: cloudDeleted || rerunOutcome.cloudDeleted,
          allOk: rerunOutcome.allOk,
          identityChanged:
              identityChanged || rerunOutcome.identityChanged,
          baseline: rerunOutcome.baseline ?? baseline,
          cell: rerunOutcome.cell,
        );
      }
    }

    // 云已删而本机只剩无密钥条目: 索引一并清, 不留幽灵条目。
    if (!deletedLocal &&
        cloudDeleted &&
        cluster.localAccount != null &&
        (cluster.localKey == null || cluster.localKey!.isEmpty) &&
        result.displays.isEmpty) {
      deletedLocal = await _deleteLocalEntry(cluster);
    }

    return _ExecOutcome(
      cluster: cluster,
      displays: result.displays,
      deletedLocal: deletedLocal,
      cloudDeleted: cloudDeleted,
      allOk: allOk,
      identityChanged: identityChanged,
      baseline: baseline,
      cell: result.cell,
    );
  }

  /// 保存手势入口: explicit 置位点之一 (保存)。先取代同身份
  /// delete 意图, 再三读采集单身份管线轮; cloud 不可达或
  /// _cloud==null 时 cloudOk=false 走 A0 登记 repush
  /// explicitSave observed=null。
  @override
  Future<_ExecOutcome> _explicitSaveRound(
    ThirdPartyConnectorDef def,
    ThirdPartyAccount account,
    String key,
  ) async {
    await _supersedeIntents(
      connectorId: def.id,
      kind: 'delete',
      accountId: account.accountId,
      stableId: account.stableId,
      identities: account.identities,
    );
    // 保存手势探活绕退避: 离线保存失败不毒化恢复后首轮 list。
    final List<_Cluster> clusters =
        (await _collectClusters(def, forceSnapshot: true)).clusters;
    final _Cluster cluster = _findClusterFor(
          clusters,
          accountId: account.accountId,
          stableId: account.stableId,
          identities: account.identities,
        ) ??
        _syntheticCluster(
          def: def,
          accountId: account.accountId,
          label: account.accountLabel,
          stableId: account.stableId,
          identities: account.identities,
          localAccount: account,
          localKey: key,
          cloudOk: false,
        );
    return _executeCluster(cluster, explicit: ExplicitAction.save);
  }

  /// 断开手势入口: explicit 置位点之一 (断开)。逐身份管线轮
  /// (含云端独有), DeleteLocal 无条件 (A1/A0), 失败 fallback
  /// 登记 delete target=快照 cloud fp。
  @override
  Future<_ExecOutcome> _explicitDisconnectRound(
    ThirdPartyConnectorDef def, {
    required String accountId,
    String? label,
    String? stableId,
    List<String> identities = const <String>[],
    ThirdPartyAccount? localAccount,
    _Cluster? precollected,
  }) async {
    if (precollected == null) {
      await _supersedeIntents(
        connectorId: def.id,
        kind: 'repush',
        accountId: accountId,
        stableId: stableId,
        identities: identities,
      );
    }
    final ({List<_Cluster> clusters, bool cloudOk}) collected =
        precollected == null
            ? await _collectClusters(def)
            : (clusters: <_Cluster>[], cloudOk: false);
    final List<_Cluster> clusters = collected.clusters;
    final _Cluster cluster = precollected ??
        _findClusterFor(
          clusters,
          accountId: accountId,
          stableId: stableId,
          identities: identities,
        ) ??
        _syntheticCluster(
          def: def,
          accountId: accountId,
          label: label,
          stableId: stableId,
          identities: identities,
          localAccount: localAccount,
          cloudOk: collected.cloudOk,
        );
    final _ExecOutcome outcome =
        await _executeCluster(cluster, explicit: ExplicitAction.disconnect);
    // 无密钥本机条目管线 local 为空不输出 DeleteLocal, 手势
    // 语义仍无条件删本机条目。
    if (!outcome.deletedLocal && cluster.localAccount != null) {
      await _deleteLocalEntry(cluster);
    }
    return outcome;
  }
}
