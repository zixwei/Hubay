part of 'api_client.dart';

/// ApiClient 核心: 构造/字段/缓存/ETag/请求管线/错误映射。
/// 域方法在 api_client_*.dart 的 mixin 里 (on 本类),
/// 私有成员同库可见。
abstract class _ApiClientCore {
  _ApiClientCore({
    required AuthStore authStore,
    Dio? dio,
    List<Duration> retryDelays = ApiClient.defaultRetryDelays,
  })  : _authStore = authStore,
        // B1: cascade must bind to the default Dio only, never to an
        // injected one (tests). B6 invariant: client idleTimeout
        // (60s) < server uvicorn timeout-keep-alive (75s), so the
        // client never reuses a connection the server already closed.
        _dio = dio ??
            (Dio()
              ..httpClientAdapter = IOHttpClientAdapter(
                createHttpClient: () => HttpClient()
                  ..idleTimeout = const Duration(seconds: 60)
                  ..maxConnectionsPerHost = 6,
              )),
        _retryDelays = retryDelays {
    _dio.options.connectTimeout = AppConfig.connectTimeout;
    _dio.options.receiveTimeout = AppConfig.receiveTimeout;
    _dio.interceptors.add(
      InterceptorsWrapper(onRequest: _onRequest),
    );
  }


  final AuthStore _authStore;
  final Dio _dio;
  final List<Duration> _retryDelays;

  /// GET 短缓存 + 在途去重: 首屏多处同时拉同一接口只发一次,
  /// 5 秒内重复读直接用缓存; 任何写操作清缓存。
  static const Duration _getCacheTtl = Duration(seconds: 5);
  final Map<String, Future<dynamic>> _inFlightGets =
      <String, Future<dynamic>>{};
  final Map<String, ({dynamic data, DateTime expiresAt})> _getCache =
      <String, ({dynamic data, DateTime expiresAt})>{};

  /// #jty691 M5: ETag per cache key (endpoint+identity scope+
  /// normalized query, same key as _getCache); a per-key sequence
  /// stops a slow older response overwriting a newer ETag. The
  /// key already carries hubUrl + tenant-key hash, so a retained
  /// ETag can only revalidate inside its own auth scope.
  final Map<String, String> _etagByKey = <String, String>{};
  final Map<String, int> _etagSeqByKey = <String, int>{};

  /// Single invalidation pipeline: every write (and Hub switch,
  /// via hubUrl in the key) bumps generation and drops the
  /// in-flight map. A GET started before a write may still
  /// complete for its original caller, but never refills the
  /// cache and is never joined by post-write readers. Dropping
  /// the map does not cancel old futures; a duplicate concurrent
  /// request is the accepted cost.
  int _cacheGeneration = 0;

  void _invalidateGetCache() {
    _cacheGeneration++;
    _inFlightGets.clear();
    // Zero-304 fix (2026-12-25): invalidation must NOT drop the
    // ETag. Clearing body+ETag on every write/SSE event made the
    // next GET unconditional, so the Hub answered 200 with the
    // full body every poll (258 messages GETs, zero 304s). Keep
    // body+ETag as an UNVERIFIED pair: expiresAt is forced to
    // the epoch, so the retained body is never served directly;
    // the next GET revalidates with If-None-Match and only a
    // server 304 (auth checked server-side before 304) may
    // serve it and refresh the TTL, while a 200 replaces it.
    // Bodies without an ETag cannot revalidate, so they drop.
    // The per-key sequence stays monotonic across invalidation
    // so a pre-write in-flight response can never refill.
    final DateTime epoch = DateTime.fromMillisecondsSinceEpoch(0);
    for (final String k in _getCache.keys.toList()) {
      if (_etagByKey.containsKey(k)) {
        _getCache[k] = (data: _getCache[k]!.data, expiresAt: epoch);
      } else {
        _getCache.remove(k);
      }
    }
  }

  /// SSE 事件到达时调用: 事件意味着服务端状态已变, 缓存必须
  /// 失效, 否则事件触发的刷新会读到事件前数据。
  void invalidateGetCache() => _invalidateGetCache();

  /// B2-R3d: (hubUrl, tenantKey) 只捕获一次, 经 Options.extra 传给
  /// _onRequest, 组键与发请求用同一快照。组键后切档案, 请求仍按
  /// 捕获时的档案发, 响应按同档案的键落地, 不毒化异档案作用域。
  static const String _kHubNotReady = 'hub not ready for active profile';
  static const String _kSnapshotHubUrl = 'octopus.snapshot.hubUrl';
  static const String _kSnapshotTenantKey = 'octopus.snapshot.tenantKey';

  Options _snapshotOptions(String hubUrl, String? tenantKey) {
    return Options(extra: <String, dynamic>{
      _kSnapshotHubUrl: hubUrl,
      _kSnapshotTenantKey: tenantKey,
    });
  }

  /// Deep copy via JSON round-trip; null when not JSON-encodable
  /// (such payloads bypass the cache entirely).
  dynamic _deepCopy(dynamic data) {
    try {
      return jsonDecode(jsonEncode(data));
    } catch (_swE, _swSt) {
      logSwallowed('api_client.dart', _swE, _swSt);
      return null;
    }
  }

  Future<dynamic> _cachedGetData(
    String path,
    Map<String, dynamic>? queryParameters,
    Future<({dynamic data, String? etag, bool notModified})> Function(
            Options options, String? etag)
        load,
  ) async {
    // C1 capture discipline: scope + generation captured after the
    // credential reads, before load() issues the server read.
    final String hubUrl = await _authStore.readHubUrl();
    final String? tenantKey = await _authStore.readTenantKey();
    if (hubUrl.trim().isEmpty || tenantKey == null || tenantKey.isEmpty) {
      // Mid profile-switch: bypass cache read/write; F1 gate in
      // _onRequest rejects on this same empty snapshot, so a
      // profile that becomes ready a microtask later cannot make
      // this call read or fill another profile's cache.
      return (await load(_snapshotOptions(hubUrl, tenantKey), null)).data;
    }
    final String scope = sha256.convert(utf8.encode(tenantKey)).toString();
    final List<String> qkeys = (queryParameters?.keys.toList() ?? <String>[])
      ..sort();
    final String key;
    try {
      // C7: whole key JSON-encoded, no separator joins.
      key = jsonEncode(<String, dynamic>{
        'hub': hubUrl,
        'scope': scope,
        'path': path,
        'query': <String, dynamic>{
          for (final String k in qkeys) k: queryParameters![k],
        },
      });
    } catch (_swE, _swSt) {
      logSwallowed('api_client.dart', _swE, _swSt);
      // Unencodable query value bypasses cache, snapshot still applies.
      return (await load(_snapshotOptions(hubUrl, tenantKey), null)).data;
    }
    final int generation = _cacheGeneration;
    final ({dynamic data, DateTime expiresAt})? hit = _getCache[key];
    if (hit != null && DateTime.now().isBefore(hit.expiresAt)) {
      return _deepCopy(hit.data);
    }
    // Expired hit stays as the 304 body source until replaced (M5).
    final Future<dynamic>? pending = _inFlightGets[key];
    if (pending != null) {
      // Joiners get their own deep copy (C3).
      return pending.then((dynamic d) => _deepCopy(d) ?? d);
    }
    final int seq = (_etagSeqByKey[key] ?? 0) + 1;
    _etagSeqByKey[key] = seq;
    // Only send If-None-Match when the retained body it guards
    // is still here; an orphan ETag (body evicted) is dropped
    // with its body, never sent alone.
    final String? sentEtag = hit == null ? null : _etagByKey[key];
    if (hit == null) {
      _etagByKey.remove(key);
    }
    late final Future<dynamic> future;
    future = load(_snapshotOptions(hubUrl, tenantKey), sentEtag)
        .then((({dynamic data, String? etag, bool notModified}) result) {
      // 304: serve the retained copy only when we actually sent
      // its ETag, refresh TTL, clear error state by succeeding;
      // no redraw data change for callers (M5). Errors (401/403/
      // 5xx) never reach here: load throws, the retained body
      // is not replayed and its TTL is not refreshed.
      final dynamic data = result.notModified
          ? (sentEtag == null ? null : _deepCopy(hit?.data))
          : result.data;
      if (data == null) {
        throw StateError('304 without cached body for $path');
      }
      final dynamic copy = _deepCopy(data);
      if (copy != null &&
          generation == _cacheGeneration &&
          _etagSeqByKey[key] == seq) {
        while (_getCache.length >= 128 && !_getCache.containsKey(key)) {
          final String evicted = _getCache.keys.first;
          _getCache.remove(evicted);
          _etagByKey.remove(evicted);
        }
        _getCache[key] =
            (data: copy, expiresAt: DateTime.now().add(_getCacheTtl));
        if (result.etag != null) {
          _etagByKey[key] = result.etag!;
        } else if (!result.notModified) {
          // 200 without an ETag: the old ETag guards the old
          // body, not this one; drop it so a later 304 can
          // never serve a body the server did not confirm.
          _etagByKey.remove(key);
        }
      }
      return data;
    }).whenComplete(() {
      if (identical(_inFlightGets[key], future)) {
        _inFlightGets.remove(key);
      }
    });
    _inFlightGets[key] = future;
    return future;
  }

  Future<void> _onRequest(
    RequestOptions options,
    RequestInterceptorHandler handler,
  ) async {
    // B2-R3d: a caller that already captured credentials for cache
    // keying passes the same snapshot via extra; never re-read the
    // store here, or a profile switch between keying and sending
    // would land the new profile's data under the old profile's key.
    final Map<String, dynamic> extra = options.extra;
    final bool hasSnapshot = extra.containsKey(_kSnapshotHubUrl) &&
        extra.containsKey(_kSnapshotTenantKey);
    String hubUrl = hasSnapshot
        ? (extra[_kSnapshotHubUrl] as String? ?? '')
        : await _authStore.readHubUrl();
    String? tenantKey = hasSnapshot
        ? extra[_kSnapshotTenantKey] as String?
        : await _authStore.readTenantKey();
    // 无快照的写请求现读凭据: 安全存储瞬时读空 / 模式未稳时
    // 按退避重读, 不把一次读空变成用户动作永久失败 (2027-01-02
    // 真机重发连接码反复"请求已取消")。带快照的 GET 不重读,
    // 免得切档案后把新凭据落到旧快照的缓存键上 (B2-R3d)。
    for (int i = 0;
        !hasSnapshot &&
            (hubUrl.trim().isEmpty ||
                tenantKey == null ||
                tenantKey.isEmpty) &&
            i < _retryDelays.length;
        i++) {
      // 短等即可: 长退避会拖住无关的云同步/界面流程。
      await Future<void>.delayed(
        _retryDelays[i] > const Duration(milliseconds: 150)
            ? const Duration(milliseconds: 150)
            : _retryDelays[i],
      );
      hubUrl = await _authStore.readHubUrl();
      tenantKey = await _authStore.readTenantKey();
    }
    if (hubUrl.trim().isEmpty || tenantKey == null || tenantKey.isEmpty) {
      // F1: Hub 未就绪或正切账号 (凭据被档案 gate 扣住) 时
      // 不发请求, 免得新账号流量落到上一个账号的 Hub。
      // cancel + 标记: retryable 请求在 _request 里再退避重试,
      // 界面文案说清是凭据未就绪, 不误报"请求已取消"。
      handler.reject(DioException(
        requestOptions: options,
        type: DioExceptionType.cancel,
        error: _kHubNotReady,
      ));
      return;
    }
    options.baseUrl = hubUrl;
    options.headers['X-API-Key'] = tenantKey;
    options.headers['X-Octopus-Client-Version'] = kOctopusClientVersion;
    options.headers['X-Octopus-Sync-Protocol'] = kOctopusSyncProtocol;
    handler.next(options);
  }

  Future<Map<String, dynamic>> get(
    String path, {
    Map<String, dynamic>? queryParameters,
  }) async {
    final dynamic data = await _cachedGetData(
      path,
      queryParameters,
      (Options options, String? etag) async {
        final Options opts = options.copyWith(
          headers: <String, dynamic>{
            ...?options.headers,
            if (etag != null) 'If-None-Match': etag,
          },
          validateStatus: (int? s) =>
              s != null && ((s >= 200 && s < 300) || s == 304),
        );
        final Response<dynamic> response = await _request(
          () => _dio.get<dynamic>(path,
              queryParameters: queryParameters, options: opts),
          retryable: true,
          retryReceiveTimeout: false,
        );
        return (
          data: response.data,
          etag: response.headers.value('etag'),
          notModified: response.statusCode == 304,
        );
      },
    );
    return asJsonMap(data);
  }

  Future<List<dynamic>> getList(
    String path, {
    Map<String, dynamic>? queryParameters,
  }) async {
    return asJsonList(
        await _getListRaw(path, queryParameters: queryParameters));
  }

  /// getList 的原始响应 (不做 asJsonList 兜底): 账本/审计须区分
  /// 错载与真空, 调用方用 parseLedgerRows 严格校验 (B-1)。
  Future<dynamic> _getListRaw(
    String path, {
    Map<String, dynamic>? queryParameters,
  }) async {
    final dynamic data = await _cachedGetData(
      path,
      queryParameters,
      (Options options, String? etag) async {
        final Options opts = options.copyWith(
          headers: <String, dynamic>{
            ...?options.headers,
            if (etag != null) 'If-None-Match': etag,
          },
          validateStatus: (int? s) =>
              s != null && ((s >= 200 && s < 300) || s == 304),
        );
        final Response<dynamic> response = await _request(
          () => _dio.get<dynamic>(path,
              queryParameters: queryParameters, options: opts),
          retryable: true,
          retryReceiveTimeout: false,
        );
        return (
          data: response.data,
          etag: response.headers.value('etag'),
          notModified: response.statusCode == 304,
        );
      },
    );
    return data;
  }

  Future<Map<String, dynamic>> post(
    String path, {
    Object? data,
    bool retryable = false,
  }) async {
    _invalidateGetCache();
    try {
      final Response<dynamic> response = await _request(
        () => _dio.post<dynamic>(path, data: data),
        retryable: retryable,
      );
      return asJsonMap(response.data);
    } finally {
      // Write-complete bump: a GET issued mid-write captured the
      // new generation but may hold pre-write server state.
      _invalidateGetCache();
    }
  }

  /// 带自定义头 POST (首页派活/验收的 Idempotency-Key /
  /// If-Match); 独立方法不改 post 签名, 免破既有 override。
  Future<Map<String, dynamic>> postWithHeaders(
    String path, {
    Object? data,
    required Map<String, String> headers,
  }) async {
    _invalidateGetCache();
    try {
      final Response<dynamic> response = await _request(
        () => _dio.post<dynamic>(path,
            data: data, options: Options(headers: headers)),
        retryable: false,
      );
      return asJsonMap(response.data);
    } finally {
      _invalidateGetCache();
    }
  }

  Future<Map<String, dynamic>> put(
    String path, {
    Object? data,
    bool retryable = false,
  }) async {
    _invalidateGetCache();
    try {
      final Response<dynamic> response = await _request(
        () => _dio.put<dynamic>(path, data: data),
        retryable: retryable,
      );
      return asJsonMap(response.data);
    } finally {
      // Write-complete bump: a GET issued mid-write captured the
      // new generation but may hold pre-write server state.
      _invalidateGetCache();
    }
  }

  Future<Map<String, dynamic>> patch(
    String path, {
    Object? data,
    bool retryable = false,
  }) async {
    _invalidateGetCache();
    try {
      final Response<dynamic> response = await _request(
        () => _dio.patch<dynamic>(path, data: data),
        retryable: retryable,
      );
      return asJsonMap(response.data);
    } finally {
      // Write-complete bump: a GET issued mid-write captured the
      // new generation but may hold pre-write server state.
      _invalidateGetCache();
    }
  }

  Future<Map<String, dynamic>> delete(
    String path, {
    bool retryable = false,
  }) async {
    _invalidateGetCache();
    try {
      final Response<dynamic> response = await _request(
        () => _dio.delete<dynamic>(path),
        retryable: retryable,
      );
      return asJsonMap(response.data);
    } finally {
      _invalidateGetCache();
    }
  }

  // Cross-domain calls (loadAgentsHome/nudgeAgent/editTaskMessage/
  // recallTaskMessage) resolve through these declarations; the
  // implementations live in the domain mixins below.
  Future<List<TaskItem>> listTasks({String? groupId, String? query});
  Future<TaskItem> createTask(Map<String, dynamic> body);
  Future<TaskMessage> sendTaskMessage(
      String taskId, Map<String, dynamic> body);
  Future<List<Approval>> listApprovals(
      {String? status, int limit = 200, int offset = 0});

  /// [retryable] 只给幂等请求 (GET、建成员等): 连接被掐时按退避
  /// 自动重试, 3 次都失败才把错误抛给界面。非幂等写请求结果未知
  /// 时不自动重试, 避免重复执行; 有状态码的明确拒绝
  /// (badResponse) 永不重试。
  ///
  /// [retryReceiveTimeout] 默认 true 只给幂等写/下载: 接收超时
  /// 意味着服务端可能仍在算, JSON GET 再重试只会把同一慢查询
  /// 叠三份打回 Hub 池 (2026-12-20 群聊 timeline 6-36s, 重试
  /// 放大成全屏超时), 故 get/getList 关掉; 连接类错误 (链路被
  /// 掐, 服务端没在算) 照常重试自愈。
  Future<Response<dynamic>> _request(
    Future<Response<dynamic>> Function() action, {
    bool retryable = false,
    bool retryReceiveTimeout = true,
  }) async {
    int attempt = 0;
    while (true) {
      try {
        return await action();
      } on DioException catch (error) {
        final bool transient = error.response == null &&
            (error.type == DioExceptionType.connectionTimeout ||
                error.type == DioExceptionType.sendTimeout ||
                (retryReceiveTimeout &&
                    error.type == DioExceptionType.receiveTimeout) ||
                error.type == DioExceptionType.connectionError ||
                // F1 gate 的凭据未就绪 cancel: 请求没发出去,
                // 幂等请求退避后重读凭据再发是安全的。
                (error.type == DioExceptionType.cancel &&
                    error.error == _kHubNotReady) ||
                error.type == DioExceptionType.unknown);
        final bool rateLimited = retryable && error.response?.statusCode == 429;
        if ((!retryable || !transient) && !rateLimited ||
            attempt >= _retryDelays.length) {
          throw _mapError(error);
        }
        if (rateLimited) {
          // M5: honor Retry-After + jitter, capped at 30s.
          final int secs = int.tryParse(
                  error.response?.headers.value('Retry-After') ?? '') ??
              1;
          final int capped = math.min(secs, 30);
          await Future<void>.delayed(Duration(
              seconds: capped, milliseconds: math.Random().nextInt(500)));
        } else if (error.type == DioExceptionType.cancel) {
          // gate-cancel 短等重读凭据, 不吃满链路退避。
          await Future<void>.delayed(
            _retryDelays[attempt] > const Duration(milliseconds: 150)
                ? const Duration(milliseconds: 150)
                : _retryDelays[attempt],
          );
        } else {
          await Future<void>.delayed(_retryDelays[attempt]);
        }
        attempt++;
      }
    }
  }

  ApiException _mapError(DioException error) {
    final String? traceId = error.response?.headers.value('X-Trace-Id');
    switch (error.type) {
      case DioExceptionType.connectionTimeout:
      case DioExceptionType.sendTimeout:
      case DioExceptionType.receiveTimeout:
      case DioExceptionType.transformTimeout:
        return ApiException.timeout(traceId: traceId);
      case DioExceptionType.connectionError:
        return ApiException.network(traceId: traceId);
      case DioExceptionType.badCertificate:
        return ApiException.network(
          message: tr('证书校验失败, 请检查 Hub 地址'),
          traceId: traceId,
        );
      case DioExceptionType.cancel:
        return ApiException.network(
          message: error.error == _kHubNotReady
              ? tr('Hub 凭据未就绪, 请稍后重试')
              : tr('请求已取消'),
          traceId: traceId,
        );
      case DioExceptionType.badResponse:
        final int statusCode = error.response?.statusCode ?? 0;
        // 下载类请求 responseType=bytes, 错误体也是字节: 先解码再读
        // detail, 不然 Hub 的中文超限/不存在提示会被默认文案盖掉。
        dynamic rawBody = error.response?.data;
        if (rawBody is List<int>) {
          try {
            rawBody = jsonDecode(utf8.decode(rawBody));
          } catch (_swE, _swSt) {
            logSwallowed('api_client.dart', _swE, _swSt);
            rawBody = null;
          }
        } else if (rawBody is String && rawBody.trim().startsWith('{')) {
          try {
            rawBody = jsonDecode(rawBody);
          } catch (_swE, _swSt) {
            logSwallowed('api_client.dart', _swE, _swSt);
            // 保留字符串, _readBackendMessage 读不到就走默认文案。
          }
        }
        final Map<String, dynamic> body = asJsonMap(rawBody);
        final String? backendMessage = _readBackendMessage(body);
        final String? code = readString(body, 'code');
        Duration? retryAfter;
        if (statusCode == 429) {
          final String? retryAfterHeader =
              error.response?.headers.value('Retry-After');
          final int? seconds = int.tryParse(retryAfterHeader ?? '');
          if (seconds != null) {
            retryAfter = Duration(seconds: seconds);
          }
        }
        return ApiException.fromStatusCode(
          statusCode: statusCode,
          code: code,
          backendMessage: backendMessage,
          traceId: traceId,
          retryAfter: retryAfter,
        );
      case DioExceptionType.unknown:
        return ApiException.network(
          message: error.message,
          traceId: traceId,
        );
    }
  }
}

