part of 'data_pay_probes.dart';


/// PostgreSQL / MongoDB 连接串探活 (手写协议, 无第三方驱动)。
///
/// 只做一件事: 拿连接串真连一次、真认证一次, 通了才算连上。
/// 不执行任何查询、不读任何数据。认证只支持 SCRAM-SHA-256
/// (PostgreSQL 另支持 MD5 与 TLS/本地明文), 不支持的认证方式
/// 如实报错, 不冒充连上。报错只带类别代码, 绝不带连接串、
/// 密码与服务器返回原文; 界面文案由调用方按代码翻译。

enum DataPayProbeError {
  /// 连接串格式不对 (缺主机/用户/端口越界等)。
  invalidFormat,

  /// mongodb+srv:// 需要 DNS SRV 查询, 本机探活暂不支持。
  srvUnsupported,

  /// 服务器拒绝认证 (密码错/用户不存在/数据库不存在)。
  authRejected,

  /// 服务器只提供不支持的认证方式 (如 SCRAM-SHA-1)。
  unsupportedAuth,

  /// 服务器要求明文密码但连接未加密且非本地, 拒绝发送。
  cleartextRefused,

  /// 服务器要求 MD5 密码响应但连接未加密且非本地, 拒绝发送
  /// (与明文同门, 文案区分, M7)。
  md5Refused,

  /// 要求 TLS 但服务器不支持 TLS。
  tlsUnsupported,

  /// 连不上 (DNS/拒绝连接/超时)。
  unreachable,

  /// 协议对不上或服务器返回了无法理解的响应。
  serverError,
}

class DataPayProbeException implements Exception {
  const DataPayProbeException(this.error);

  final DataPayProbeError error;

  @override
  String toString() => 'DataPayProbeException($error)';
}

Never _fail(DataPayProbeError error) => throw DataPayProbeException(error);

/// 规范化层统一入口 (PG/Mongo 共用, 不逐点打补丁):
/// 原始串里每个 % 后必须跟两位十六进制。截断 (%A / 末尾 %) 与
/// 非法 (%ZZ) 在 Uri 规范化后会被掩盖, 只能查原始串。
void _validatePercentEscapes(String raw) {
  for (int i = 0; i < raw.length; i++) {
    if (raw[i] == '%' &&
        (i + 2 >= raw.length ||
            int.tryParse(raw.substring(i + 1, i + 3), radix: 16) == null)) {
      _fail(DataPayProbeError.invalidFormat);
    }
  }
}

/// 严格百分号解码: 非法 UTF-8 (%FF) 抛 FormatException, 转义
/// 语法非法 (%A/%ZZ/末尾 %) 抛 ArgumentError, 两类统一收为
/// invalidFormat, 绝不逃逸到 UI。
String _decodeComponentStrict(String value) {
  try {
    return Uri.decodeComponent(value);
  } on FormatException {
    _fail(DataPayProbeError.invalidFormat);
  } on ArgumentError {
    _fail(DataPayProbeError.invalidFormat);
  }
}

/// 严格 query 解析 (PG/Mongo 共用): 保留重复键全集, 解码失败
/// 统一 invalidFormat。键按小写归一, 值原样保留。
Map<String, List<String>> _parseQueryStrict(String query) {
  final Map<String, List<String>> out = <String, List<String>>{};
  if (query.isEmpty) return out;
  for (final String pair in query.split('&')) {
    if (pair.isEmpty) continue;
    final int eq = pair.indexOf('=');
    final String rawKey = eq >= 0 ? pair.substring(0, eq) : pair;
    final String rawValue = eq >= 0 ? pair.substring(eq + 1) : '';
    String decode(String s) {
      try {
        return Uri.decodeQueryComponent(s);
      } on FormatException {
        _fail(DataPayProbeError.invalidFormat);
      } on ArgumentError {
        _fail(DataPayProbeError.invalidFormat);
      }
    }

    final String key = decode(rawKey).toLowerCase();
    out.putIfAbsent(key, () => <String>[]).add(decode(rawValue));
  }
  return out;
}

/// 取单值参数: 重复键值冲突 (大小写归一后) 拒绝, 不后值胜
/// (防 ?tls=true&tls=false 静默降级明文)。同值重复合法。
String? _singleQueryValue(Map<String, List<String>> query, String key) {
  final List<String>? values = query[key];
  if (values == null || values.isEmpty) return null;
  final String first = values.first;
  for (final String value in values.skip(1)) {
    if (value.toLowerCase() != first.toLowerCase()) {
      _fail(DataPayProbeError.invalidFormat);
    }
  }
  return first;
}

/// 解码后含 NUL 的凭据/库名拒绝: NUL 上线会被 C 字符串截断,
/// 可能把非空密码截成空 (Nexus 二读). 规范化层统一封。
void _rejectNul(String value) {
  if (value.contains('\x00')) _fail(DataPayProbeError.invalidFormat);
}

/// 严格端口 (PG/Mongo 共用): 只认十进制数字, 1..65535。
/// int.tryParse 与 Dart Uri 都接受 +号/空格/前导零, 显式 :0
/// 还会被 Uri.hasPort=false 静默吞成默认端口 (M9); 规范化层
/// 一律按原始串判: +27017/空格/空端口/0/65536/溢出拒绝,
/// 前导零 (027017) 是合法数字写法, 按数值接受不误拦。
int _parsePortStrict(String raw) {
  if (raw.isEmpty || raw.codeUnits.any((int c) => c < 0x30 || c > 0x39)) {
    _fail(DataPayProbeError.invalidFormat);
  }
  final String stripped = raw.replaceFirst(RegExp(r'^0+'), '');
  // 全零即显式 0 端口; 去前导零后超 5 位必溢出 65535。
  if (stripped.isEmpty || stripped.length > 5) {
    _fail(DataPayProbeError.invalidFormat);
  }
  final int port = int.parse(stripped);
  if (port > 65535) _fail(DataPayProbeError.invalidFormat);
  return port;
}

/// 严格 host (PG/Mongo 共用, M12): host 含 % 一律拒绝。
/// %00/%FF 字面 host 以前按字面接受报 unreachable 分类错误;
/// h%41x 还会被 Uri 解码成 hax 悄悄改主机。IPv6 zone id
/// ([fe80::1%25eth0]) 同含 %, 探活不支持, 同口径拒绝。
/// 空格/控制符/括号/逗号 (PG 多 host 串) 同样不是单 host。
void _validateHost(String host) {
  if (host.isEmpty ||
      host.contains('%') ||
      host.contains('[') ||
      host.contains(']') ||
      host.contains(',') ||
      host.codeUnits.any((int c) => c <= 0x20 || c == 0x7f)) {
    _fail(DataPayProbeError.invalidFormat);
  }
}

/// host[:port] 切分规范化层 (PG/Mongo 共用, B7):
/// 方括号形式按右括号位置取端口 ([::1]:27017 合法, 旧代码
/// startsWith(']:') 查整串开头把带端口 IPv6 100% 误拦);
/// 非方括号 host 含多冒号 (无括号 IPv6 ::1) 直接拒绝,
/// 不再 lastIndexOf 切成 host=':' port=1 畸形误收。
(String, int) _parseHostPort(String item, int defaultPort) {
  if (item.startsWith('[')) {
    final int close = item.indexOf(']');
    if (close < 0) _fail(DataPayProbeError.invalidFormat);
    final String host = item.substring(1, close);
    _validateHost(host);
    if (item.length == close + 1) return (host, defaultPort);
    if (item[close + 1] != ':') _fail(DataPayProbeError.invalidFormat);
    return (host, _parsePortStrict(item.substring(close + 2)));
  }
  final int colon = item.indexOf(':');
  if (colon < 0) {
    _validateHost(item);
    return (item, defaultPort);
  }
  final String host = item.substring(0, colon);
  final String portRaw = item.substring(colon + 1);
  if (portRaw.contains(':')) _fail(DataPayProbeError.invalidFormat);
  _validateHost(host);
  return (host, _parsePortStrict(portRaw));
}

/// SCRAM-SHA-256 客户端交换 (RFC 5802 / RFC 7677)。
/// PostgreSQL 的 client-first 里用户名为空 (用户名走 StartupMessage),
/// MongoDB 里带真实用户名, 由 [username] 决定。
class ScramSha256Exchange {
  ScramSha256Exchange({required this.username, String? clientNonce})
    : clientNonce = clientNonce ?? _randomNonce();

  final String username;
  final String clientNonce;

  String? _authMessage;
  List<int>? _saltedPassword;

  /// server-final 签名已验过 (会话级): 成功判定必须看它,
  /// 不能只看服务器自称 done / AuthenticationOk。
  bool serverFinalVerified = false;

  static String _randomNonce() {
    final Random random = Random.secure();
    final List<int> bytes = List<int>.generate(18, (_) => random.nextInt(256));
    return base64Encode(bytes);
  }

  static String _escapeUsername(String value) =>
      value.replaceAll('=', '=3D').replaceAll(',', '=2C');

  /// client-first-message-bare (不含 gs2 头 "n,,")。
  String get clientFirstBare => 'n=${_escapeUsername(username)},r=$clientNonce';

  /// 完整 client-first (带 gs2 头, 无 channel binding)。
  String get clientFirst => 'n,,$clientFirstBare';

  /// 收到 server-first 后算 client-final (含 proof)。
  /// 形状不对或服务器 nonce 不以客户端 nonce 开头时抛 serverError。
  String clientFinal(String serverFirst, String password) {
    final Map<String, String> attrs = <String, String>{};
    for (final String part in serverFirst.split(',')) {
      final int eq = part.indexOf('=');
      if (eq <= 0) _fail(DataPayProbeError.serverError);
      final String attrKey = part.substring(0, eq);
      if (attrs.containsKey(attrKey)) _fail(DataPayProbeError.serverError);
      attrs[attrKey] = part.substring(eq + 1);
    }
    // RFC 5802: m= 是强制扩展, 不认识就必须认证失败, 不能忽略。
    if (attrs.containsKey('m')) _fail(DataPayProbeError.serverError);
    final String? serverNonce = attrs['r'];
    final String? saltB64 = attrs['s'];
    final int? iterations = int.tryParse(attrs['i'] ?? '');
    if (serverNonce == null ||
        !serverNonce.startsWith(clientNonce) ||
        serverNonce.length == clientNonce.length ||
        saltB64 == null ||
        iterations == null ||
        iterations < 4096 ||
        iterations > 1000000) {
      _fail(DataPayProbeError.serverError);
    }
    final List<int> salt;
    try {
      salt = base64Decode(saltB64);
    } on FormatException {
      _fail(DataPayProbeError.serverError);
    }
    // 盐长下限 (M7): 空盐/短盐让离线破解变便宜, fail-closed。
    if (salt.length < 8) _fail(DataPayProbeError.serverError);
    final List<int> salted = pbkdf2HmacSha256(
      utf8.encode(password),
      salt,
      iterations,
    );
    _saltedPassword = salted;
    final String clientFinalWithoutProof =
        'c=${base64Encode(utf8.encode('n,,'))},r=$serverNonce';
    final String authMessage =
        '$clientFirstBare,$serverFirst,$clientFinalWithoutProof';
    _authMessage = authMessage;
    final List<int> clientKey = _hmac(salted, 'Client Key');
    final List<int> storedKey = sha256.convert(clientKey).bytes;
    final List<int> clientSignature = _hmac(storedKey, authMessage);
    final List<int> proof = List<int>.generate(
      clientKey.length,
      (int i) => clientKey[i] ^ clientSignature[i],
    );
    return '$clientFinalWithoutProof,p=${base64Encode(proof)}';
  }

  /// 校验 server-final 的 v= 签名; 不对抛 serverError。
  void verifyServerFinal(String serverFinal) {
    final String? authMessage = _authMessage;
    final List<int>? salted = _saltedPassword;
    if (authMessage == null || salted == null) {
      _fail(DataPayProbeError.serverError);
    }
    String? verifier;
    for (final String part in serverFinal.split(',')) {
      if (part.startsWith('v=')) verifier = part.substring(2);
      if (part.startsWith('e=')) _fail(DataPayProbeError.authRejected);
    }
    if (verifier == null) _fail(DataPayProbeError.serverError);
    final List<int> serverKey = _hmac(salted, 'Server Key');
    final String expected = base64Encode(_hmac(serverKey, authMessage));
    if (verifier != expected) _fail(DataPayProbeError.serverError);
    serverFinalVerified = true;
  }

  static List<int> _hmac(List<int> key, String message) =>
      Hmac(sha256, key).convert(utf8.encode(message)).bytes;
}

/// PBKDF2-HMAC-SHA256 (输出 32 字节, SCRAM 用)。
List<int> pbkdf2HmacSha256(List<int> password, List<int> salt, int iterations) {
  final Hmac hmac = Hmac(sha256, password);
  List<int> u = hmac.convert(<int>[...salt, 0, 0, 0, 1]).bytes;
  final List<int> out = List<int>.of(u);
  for (int i = 1; i < iterations; i++) {
    u = hmac.convert(u).bytes;
    for (int j = 0; j < out.length; j++) {
      out[j] ^= u[j];
    }
  }
  return out;
}

/// 带缓冲的 socket 读端: 按字节数精确读, 超时/断开统一报 unreachable。
class _BufferedSocket {
  _BufferedSocket(this._socket) {
    _listen();
  }

  Socket _socket;
  StreamSubscription<Uint8List>? _subscription;
  final List<int> _buffer = <int>[];
  Completer<void>? _waiter;
  bool _closed = false;

  void _listen() {
    _subscription = _socket.listen(
      (Uint8List data) {
        _buffer.addAll(data);
        _wake();
      },
      onError: (Object _) {
        _closed = true;
        _wake();
      },
      onDone: () {
        _closed = true;
        _wake();
      },
    );
  }

  void _wake() {
    final Completer<void>? waiter = _waiter;
    _waiter = null;
    waiter?.complete();
  }

  void write(List<int> bytes) => _socket.add(bytes);

  /// [deadline] 为整段交换的总截止 (B8): 与单次 15 秒截止取
  /// 更早者, 超总截止按 [timeoutError] 报 (流氓服务器拖住
  /// 认证循环属 serverError, 不是 unreachable)。
  Future<Uint8List> readExactly(
    int count, {
    DateTime? deadline,
    DataPayProbeError timeoutError = DataPayProbeError.unreachable,
  }) async {
    DateTime effective = DateTime.now().add(const Duration(seconds: 15));
    if (deadline != null && deadline.isBefore(effective)) {
      effective = deadline;
    }
    while (_buffer.length < count) {
      if (_closed) _fail(DataPayProbeError.unreachable);
      final Duration remaining = effective.difference(DateTime.now());
      if (remaining.isNegative) _fail(timeoutError);
      _waiter = Completer<void>();
      await _waiter!.future.timeout(
        remaining,
        onTimeout: () => _fail(timeoutError),
      );
    }
    final Uint8List out = Uint8List.fromList(_buffer.sublist(0, count));
    _buffer.removeRange(0, count);
    return out;
  }

  /// PostgreSQL SSL 升级: 取消当前订阅后把裸 socket 升为 TLS 再重听。
  /// 升级点缓冲必须为空 (服务器在 TLS 握手前不会再发数据)。
  Future<void> upgradeToTls(String host) async {
    if (_buffer.isNotEmpty) _fail(DataPayProbeError.serverError);
    await _subscription?.cancel();
    _subscription = null;
    try {
      _socket = await SecureSocket.secure(
        _socket,
        host: host,
      ).timeout(const Duration(seconds: 15));
    } catch (_) {
      _fail(DataPayProbeError.unreachable);
    }
    _closed = false;
    _listen();
  }

  void destroy() {
    unawaited(_subscription?.cancel());
    _socket.destroy();
  }
}

