part of 'data_pay_probes.dart';

Future<_BufferedSocket> _connect(String host, int port, bool tls) async {
  try {
    final Socket socket = tls
        ? await SecureSocket.connect(
            host,
            port,
            timeout: const Duration(seconds: 10),
          )
        : await Socket.connect(
            host,
            port,
            timeout: const Duration(seconds: 10),
          );
    return _BufferedSocket(socket);
  } catch (_) {
    _fail(DataPayProbeError.unreachable);
  }
}

/// 只认回环 IP 字面 (127.0.0.0/8 与 ::1): localhost 是 DNS 名,
/// 可被解析到非回环地址, 不当本地放行明文/MD5/prefer 回退。
bool _isLocalHost(String host) {
  final String h = host.toLowerCase();
  if (h == '::1') return true;
  final List<String> parts = h.split('.');
  if (parts.length != 4 || parts.first != '127') return false;
  return parts.every((String part) {
    final int? value = int.tryParse(part);
    return value != null && value >= 0 && value <= 255;
  });
}

// ---------------------------------------------------------------------------
// PostgreSQL
// ---------------------------------------------------------------------------

class PostgresConnectionTarget {
  const PostgresConnectionTarget({
    required this.host,
    required this.port,
    required this.user,
    required this.password,
    required this.database,
    required this.sslMode,
  });

  final String host;
  final int port;
  final String user;
  final String password;
  final String database;

  /// disable / prefer / require (verify-ca、verify-full 按 require 处理,
  /// 且证书校验比 verify-ca 更严: 主机名也校验)。
  final String sslMode;

  /// 展示用标识 (不含密码)。
  String get label => '$user@$host:$port/$database';
}

/// 解析 postgresql:// 或 postgres:// 连接串; 形状不对抛 invalidFormat。
PostgresConnectionTarget parsePostgresConnectionString(String raw) {
  final String rawText = raw.trim();
  // 规范化层统一入口: 原始串百分号扫描 (B1'), 与 Mongo 同一函数。
  _validatePercentEscapes(rawText);
  final Uri? uri = Uri.tryParse(rawText);
  if (uri == null ||
      (uri.scheme != 'postgresql' && uri.scheme != 'postgres') ||
      uri.host.isEmpty) {
    _fail(DataPayProbeError.invalidFormat);
  }
  final List<String> userInfo = uri.userInfo.split(':');
  final String user = userInfo.isEmpty
      ? ''
      : _decodeComponentStrict(userInfo.first);
  final String password = userInfo.length < 2
      ? ''
      : _decodeComponentStrict(userInfo.sublist(1).join(':'));
  // host/port 按原始 authority 走规范化层 (B7/M9/M12): Uri 会
  // 把显式 :0 吞成默认端口、接受 +5432、把 h%41x 解码成 hax,
  // 只能查原始串。host 值仍用 uri.host (小写归一), 端口用
  // 严格解析结果。
  final int schemeEnd = rawText.indexOf('://');
  if (schemeEnd < 0) _fail(DataPayProbeError.invalidFormat);
  final String afterScheme = rawText.substring(schemeEnd + 3);
  int authorityEnd = afterScheme.length;
  for (final String sep in <String>['/', '?', '#']) {
    final int idx = afterScheme.indexOf(sep);
    if (idx >= 0 && idx < authorityEnd) authorityEnd = idx;
  }
  final String authority = afterScheme.substring(0, authorityEnd);
  final int atSign = authority.lastIndexOf('@');
  final String hostPort = atSign >= 0
      ? authority.substring(atSign + 1)
      : authority;
  final int port = _parseHostPort(hostPort, 5432).$2;
  String database = uri.path.startsWith('/')
      ? _decodeComponentStrict(uri.path.substring(1))
      : '';
  // query 走严格解析: 重复键冲突拒绝 (M5), 解码两类异常统一封。
  final Map<String, List<String>> query = _parseQueryStrict(uri.query);
  String sslMode = (_singleQueryValue(query, 'sslmode') ?? 'prefer')
      .toLowerCase();
  final String? sslFlag = _singleQueryValue(query, 'ssl')?.toLowerCase();
  // M6: ssl 与 sslmode 冲突拒绝, 与 Mongo tls/ssl 同口径。
  if (sslFlag == 'true' && sslMode == 'disable') {
    _fail(DataPayProbeError.invalidFormat);
  }
  if (sslFlag == 'false' &&
      (sslMode == 'require' ||
          sslMode == 'verify-ca' ||
          sslMode == 'verify-full')) {
    _fail(DataPayProbeError.invalidFormat);
  }
  if (sslFlag == 'true' && sslMode == 'prefer') sslMode = 'require';
  if (user.isEmpty) _fail(DataPayProbeError.invalidFormat);
  _rejectNul(user);
  _rejectNul(password);
  _rejectNul(database);
  if (port < 1 || port > 65535) _fail(DataPayProbeError.invalidFormat);
  if (database.isEmpty) database = user;
  if (sslMode == 'verify-ca' || sslMode == 'verify-full') {
    sslMode = 'require';
  }
  if (!<String>['disable', 'prefer', 'require'].contains(sslMode)) {
    _fail(DataPayProbeError.invalidFormat);
  }
  return PostgresConnectionTarget(
    host: uri.host,
    port: port,
    user: user,
    password: password,
    database: database,
    sslMode: sslMode,
  );
}

Uint8List _pgMessage(String type, List<int> body) {
  final BytesBuilder builder = BytesBuilder()
    ..addByte(type.codeUnitAt(0))
    ..add(_int32be(body.length + 4))
    ..add(body);
  return builder.toBytes();
}

List<int> _int32be(int value) =>
    (ByteData(4)..setInt32(0, value, Endian.big)).buffer.asUint8List();

int _readInt32be(List<int> bytes, int offset) => ByteData.sublistView(
  Uint8List.fromList(bytes),
  offset,
  offset + 4,
).getInt32(0, Endian.big);

/// 真连一次 PostgreSQL 并完成认证; 成功返回展示标识 (不含密码)。
Future<String> probePostgres(String connectionString) async {
  final PostgresConnectionTarget target = parsePostgresConnectionString(
    connectionString,
  );
  final _BufferedSocket conn = await _connect(target.host, target.port, false);
  bool tls = false;
  try {
    if (target.sslMode != 'disable') {
      // SSLRequest: 长度 8 + 魔数 80877103。
      conn.write(<int>[..._int32be(8), ..._int32be(80877103)]);
      final Uint8List reply = await conn.readExactly(1);
      if (reply[0] == 0x53) {
        // 'S'
        await conn.upgradeToTls(target.host);
        tls = true;
      } else if (target.sslMode == 'require' || !_isLocalHost(target.host)) {
        // prefer 非本地: TLS 被拒不静默回退明文 (中间人可伪造 'N');
        // 显式 sslmode=disable 才明文。本地回环 prefer 可回退。
        _fail(DataPayProbeError.tlsUnsupported);
      }
    }
    // StartupMessage: 协议 3.0 + user/database 参数。
    final BytesBuilder startup = BytesBuilder()
      ..add(_int32be(196608))
      ..add(utf8.encode('user'))
      ..addByte(0)
      ..add(utf8.encode(target.user))
      ..addByte(0)
      ..add(utf8.encode('database'))
      ..addByte(0)
      ..add(utf8.encode(target.database))
      ..addByte(0)
      ..addByte(0);
    final Uint8List startupBody = startup.toBytes();
    conn.write(<int>[..._int32be(startupBody.length + 4), ...startupBody]);

    final ScramSha256Exchange scram = ScramSha256Exchange(username: '');
    bool authenticated = false;
    // 真实凭据证明交换: SCRAM server-final 已验, 或明文/MD5
    // 密码已发送并被服务器接受。裸 AuthenticationOk (trust)
    // 不算验证通过。
    bool passwordSent = false;
    // B8: 认证循环双上限 (与 Mongo 轮次上限同类)。流氓服务器
    // 持续发 ParameterStatus/NoticeResponse 时, 单条长度校验
    // 挡不住无限 await: 消息数上限 64 (真 PG 认证期约 10-20
    // 条) + 总截止 45 秒 (慢滴漏也封顶), 超限 serverError。
    final DateTime authDeadline =
        DateTime.now().add(const Duration(seconds: 45));
    int messages = 0;
    while (true) {
      if (++messages > 64) _fail(DataPayProbeError.serverError);
      final Uint8List header = await conn.readExactly(
        5,
        deadline: authDeadline,
        timeoutError: DataPayProbeError.serverError,
      );
      final String type = String.fromCharCode(header[0]);
      final int length = _readInt32be(header, 1);
      if (length < 4 || length > 1048576) {
        _fail(DataPayProbeError.serverError);
      }
      final Uint8List body = await conn.readExactly(
        length - 4,
        deadline: authDeadline,
        timeoutError: DataPayProbeError.serverError,
      );
      switch (type) {
        case 'R': // Authentication
          final int kind = _readInt32be(body, 0);
          if (kind == 0) {
            if (!scram.serverFinalVerified && !passwordSent) {
              _fail(DataPayProbeError.serverError);
            }
            authenticated = true;
          } else if (kind == 3) {
            // 明文密码: 只在 TLS 或本地时发送。
            if (!tls && !_isLocalHost(target.host)) {
              _fail(DataPayProbeError.cleartextRefused);
            }
            conn.write(
              _pgMessage('p', <int>[...utf8.encode(target.password), 0]),
            );
            passwordSent = true;
          } else if (kind == 5) {
            // MD5 与明文同门: 响应可离线破解, 只在 TLS 或本地发送。
            if (!tls && !_isLocalHost(target.host)) {
              _fail(DataPayProbeError.md5Refused);
            }
            // MD5: md5(md5(password+user)+salt)
            final List<int> salt = body.sublist(4, 8);
            final String inner = md5
                .convert(utf8.encode('${target.password}${target.user}'))
                .toString();
            final String outer = md5.convert(<int>[
              ...utf8.encode(inner),
              ...salt,
            ]).toString();
            conn.write(_pgMessage('p', <int>[...utf8.encode('md5$outer'), 0]));
            passwordSent = true;
          } else if (kind == 10) {
            // SASL: 机制名列表, 只接受 SCRAM-SHA-256 (不含 -PLUS)。
            final List<String> mechanisms = utf8
                .decode(body.sublist(4), allowMalformed: true)
                .split('\x00')
                .where((String s) => s.isNotEmpty)
                .toList();
            if (!mechanisms.contains('SCRAM-SHA-256')) {
              _fail(DataPayProbeError.unsupportedAuth);
            }
            final List<int> first = utf8.encode(scram.clientFirst);
            conn.write(
              _pgMessage('p', <int>[
                ...utf8.encode('SCRAM-SHA-256'),
                0,
                ..._int32be(first.length),
                ...first,
              ]),
            );
          } else if (kind == 11) {
            // SASLContinue: server-first。
            final String serverFirst = utf8.decode(body.sublist(4));
            final String clientFinal = scram.clientFinal(
              serverFirst,
              target.password,
            );
            conn.write(_pgMessage('p', utf8.encode(clientFinal)));
          } else if (kind == 12) {
            // SASLFinal: 校验服务器签名。
            scram.verifyServerFinal(utf8.decode(body.sublist(4)));
          } else {
            _fail(DataPayProbeError.unsupportedAuth);
          }
        case 'E': // ErrorResponse: 只看 SQLSTATE 类别, 不透传原文。
          String? sqlState;
          int offset = 0;
          while (offset < body.length && body[offset] != 0) {
            final int field = body[offset];
            final int end = body.indexOf(0, offset + 1);
            if (end < 0) break;
            if (field == 0x43) {
              // 'C'
              sqlState = utf8.decode(body.sublist(offset + 1, end));
            }
            offset = end + 1;
          }
          if (sqlState != null &&
              (sqlState.startsWith('28') || sqlState == '3D000')) {
            _fail(DataPayProbeError.authRejected);
          }
          _fail(DataPayProbeError.serverError);
        case 'Z': // ReadyForQuery
          if (!authenticated) _fail(DataPayProbeError.serverError);
          conn.write(_pgMessage('X', const <int>[]));
          return target.label;
        default:
          // ParameterStatus / BackendKeyData / NoticeResponse 等忽略。
          break;
      }
    }
  } on DataPayProbeException {
    rethrow;
  } catch (_) {
    _fail(DataPayProbeError.serverError);
  } finally {
    conn.destroy();
  }
}

// ---------------------------------------------------------------------------
// MongoDB (OP_MSG + SCRAM-SHA-256, 最小 BSON)
// ---------------------------------------------------------------------------

class MongoConnectionTarget {
  const MongoConnectionTarget({
    required this.hosts,
    required this.user,
    required this.password,
    required this.database,
    required this.authSource,
    required this.useTls,
  });

  /// (host, port) 列表, 按序尝试连接。
  final List<(String, int)> hosts;
  final String user;
  final String password;
  final String database;
  final String authSource;
  final bool useTls;

  String get label {
    final (String host, int port) = hosts.first;
    final String db = database.isEmpty ? authSource : database;
    if (user.isEmpty) {
      // 未认证连通与已认证保存必须可区分 (M1)。
      return '$host:$port/$db (unauthenticated)';
    }
    return '$user@$host:$port/$db';
  }
}

/// 解析 mongodb:// 连接串; mongodb+srv:// 如实报 srvUnsupported
/// (需要 DNS SRV 查询, Dart 标准库没有)。
