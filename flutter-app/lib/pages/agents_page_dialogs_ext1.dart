part of 'agents_page.dart';

// ignore_for_file: invalid_use_of_protected_member

extension _AgentsPageDialogsExt1 on _RegisterAgentDialogState {
  bool get _canMakeCode =>
      tunnel.isConnected || ref.read(authStoreProvider).isRemote;

  /// 本体未支持硬守卫: 按最终 slug/agent_id/名字/预填产品判定,
  /// 不只看入口 vendor。通用注册输入 Gemini/Perplexity (含折叠
  /// 变体) 即拦; 已注册分支同样拦, 不直达一键生成码。显式
  /// vendor 不在目录 (未知) fail-closed 一并拦。
  bool get _bodyUnsupported =>
      !widget.allowGenericConnectCode &&
      (isBodyUnsupportedSlug(widget.vendor) ||
      isBodyUnsupportedSlug(_slug) ||
      isBodyUnsupportedSlug(_registeredId) ||
      isBodyUnsupportedSlug(_name.text) ||
      isBodyUnsupportedSlug(widget.nativeProduct) ||
      isBodyUnsupportedSlug(widget.productPrefill) ||
      ((widget.vendor ?? '').trim().isNotEmpty &&
              !canGenerateConnectCodeFor(vendor: widget.vendor)));

  bool get _codeGuardOk =>
      widget.allowGenericConnectCode ||
      (!_bodyUnsupported &&
      canGenerateConnectCodeFor(
        vendor: widget.vendor,
        agentId: _registeredId ?? _slug,
        name: _name.text,
        product: widget.nativeProduct ?? widget.productPrefill,
          ));

  /// 一键串联: 创建成员成功后直接生成连接码, 不让主人再点第二下。
  /// 创建失败停在原地报错; 生成码失败保留已建档案, 下方按钮可重试
  /// 生成 (不回滚创建)。远程连接没开时只建档案, 界面已有开远程
  /// 连接的提示, 开好后回来点生成连接码。
  Future<void> _registerAndMakeCode() async {
    final bool registered = await _register();
    if (!registered || !mounted) return;
    if (_canMakeCode) await _makeCode();
  }

  Future<bool> _register() async {
    final String id = _slug;
    if (id.isEmpty) {
      setState(() => _error = tr('请填写成员名称'));
      return false;
    }
    // 建档案前按最终身份复核 (一键路径第一道): 本体未支持
    // 不建档案、不生成连接码。
    if (!_codeGuardOk) {
      setState(() => _error = tr('本体未支持: 这里不建成员档案、不生成连接码'));
      return false;
    }
    if (kSeedAgentIds.contains(id)) {
      // 种子 id 是系统预留行, 撞名会拿到 Hub 英文 already registered;
      // 本地先拦下, 给中文改名提示。
      setState(() => _error = tr('这个名字是系统预留的, 换个名字再连接'));
      return false;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await () async {
        await ref
            .read(apiClientProvider)
            .post('/agents', data: <String, dynamic>{
              'agent_id': id,
              'name': _name.text.trim(),
              // endpoint 连接时才有, 不传 (Hub 侧可选); 此前传空串被
              // Hub 的 min_length=1 拦下, 每次连接都报英文 422。
              'capabilities': <String>['execute'],
            });
        final VendorStore store = ref.read(vendorStoreProvider);
        await store.setRole(id, _RegisterAgentDialogState._defaultRole);
        if (widget.vendor != null) await store.setVendor(id, widget.vendor!);
      }()
          .timeout(kConnectDialogTimeout);
      if (!mounted) return false;
      // 只给人话状态, 不展示 Hub 原始 JSON (真机反馈看不懂)。
      setState(() => _registeredId = id);
      return true;
    } on TimeoutException {
      // 整条链超时: 可能其实已建好, 按幂等进下一步, 不卡死。
      if (mounted) setState(() => _registeredId = id);
      return mounted;
    } on ApiException catch (e) {
      // 幂等重试: 超时可能其实已建好 (远程慢), 或成员本就存在
      // (guse/gemini 等批准行)。两种都直接进入生成连接码一步,
      // 不卡死在「名字已被占用」。真撞别人名字由兑换时再拦。
      if (connectRegisterCountsAsDone(e)) {
        if (mounted) setState(() => _registeredId = id);
        return mounted;
      }
      if (mounted) setState(() => _error = e.message);
      return false;
    } catch (_) {
      // 非 ApiException (安全存储异常等) 以前直接抛掉, 界面毫无
      // 反应像卡死; 现在给人话错误, 按钮复位可重试。
      if (mounted) setState(() => _error = tr('创建失败, 请再点一次; 还不行就重启 Hubay 再试'));
      return false;
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// 批准接入是死路: Hub 准入要订阅+确认, 无订阅必被拦 (真机
  /// subscription_missing 点了像没反应)。云 agent 的正路是连接码:
  /// 兑换即 Active, 不用批准。隧道已连就在弹窗里直接生成。
  Future<void> _makeCode() async {
    // 已注册/一键分支生成码前再复核一道, 不直达发码。
    if (!_codeGuardOk) {
      setState(() => _codeError = tr('本体未支持: 这里不建成员档案、不生成连接码'));
      return;
    }
    setState(() {
      _busy = true;
      _codeError = null;
    });
    try {
      final String connectString = await () async {
        final Map<String, dynamic> res =
            await ref.read(apiClientProvider).createConnectCode(
                  agentId: _registeredId!,
                  name: _name.text.trim(),
                  // 本体产品与目录入口都预填 vendor=产品名 (entry.name),
                  // redeem 落库 product 以主人预填为准。
                  vendor: widget.nativeProduct ?? widget.productPrefill ?? '',
                );
        _nativeCode = res['code'] as String;
        _codeExpiresAt =
            DateTime.tryParse((res['expires_at'] ?? '').toString());
        final String? hubUrl =
            await ref.read(authStoreProvider).connectHubUrl(tunnel.url);
        return buildConnectString(hubUrl!, res['code'] as String);
      }()
          .timeout(kConnectDialogTimeout);
      if (!mounted) return;
      setState(() {
        _connectString = connectString;
        _codeGeneratedAt = DateTime.now().toUtc();
        _waitConfirmed = false;
        _waitExpired = false;
      });
      _startWaitPoll();
    } on TimeoutException {
      if (mounted) {
        setState(() => _codeError = tr('生成连接码超时, 请再点一次'));
      }
    } on ApiException catch (e) {
      if (mounted) setState(() => _codeError = e.message);
    } catch (_) {
      if (mounted) setState(() => _codeError = tr('生成连接码失败, 请再点一次'));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  /// 等候态自动确认: 连接码发出去后每 3 秒看一次成员列表, 它
  /// redeem 并 heartbeat 后 last_seen 刷新, 这里自动变已确认,
  /// 主人不用关弹窗再去列表里找。连接码过期 (60 分钟,
  /// 按 Hub expires_at) 就停并提示
  /// 重新生成。本体产品由主人本人激活, 不轮询。轮询失败静默
  /// 等下一轮, 不拿一次失败当没连上。
  void _startWaitPoll() {
    _waitTimer?.cancel();
    if (widget.nativeProduct != null) return;
    _waitTimer = Timer.periodic(const Duration(seconds: 3), (_) async {
      if (!mounted || _waitPollInFlight || _codeGeneratedAt == null) return;
      final DateTime deadline = _codeExpiresAt ??
          _codeGeneratedAt!.add(const Duration(minutes: 60));
      if (DateTime.now().toUtc().isAfter(deadline)) {
        _waitTimer?.cancel();
        if (mounted) setState(() => _waitExpired = true);
        return;
      }
      _waitPollInFlight = true;
      try {
        final List<Agent> agents =
            await ref.read(apiClientProvider).listAgents();
        if (!mounted) return;
        Agent? mine;
        for (final Agent a in agents) {
          if (a.agentId == _registeredId) mine = a;
        }
        if (connectWaitConfirmed(mine, _codeGeneratedAt!)) {
          _waitTimer?.cancel();
          setState(() => _waitConfirmed = true);
        }
      } catch (_) {
        // 下一轮再看。
      } finally {
        _waitPollInFlight = false;
      }
    });
  }

  /// 本体成员本人激活: 主人在本机 redeem 预填产品的连接码, 成员
  /// Active 且 product 落库; 发的 agent key 只由主人保管 (授权页
  /// 绑定用), 不展示不外发。激活不等于握手: 之后仍待 OAuth/runner。
  Future<void> _activateNative() async {
    if (_nativeCode == null || widget.nativeProduct == null) return;
    setState(() {
      _busy = true;
      _codeError = null;
    });
    try {
      await ref
          .read(apiClientProvider)
          .post('/connect/redeem', data: <String, dynamic>{
        'code': _nativeCode,
        'display_name': _name.text.trim(),
        'product': widget.nativeProduct,
      }).timeout(kConnectDialogTimeout);
      if (!mounted) return;
      setState(() => _nativeActivated = true);
    } on ApiException catch (e) {
      if (mounted) setState(() => _codeError = e.message);
    } catch (_) {
      if (mounted) {
        setState(() => _codeError = tr('激活失败, 连接码可能已过期, 重新生成再试'));
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

}
