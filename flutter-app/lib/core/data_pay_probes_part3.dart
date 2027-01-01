part of 'data_pay_probes.dart';

MongoConnectionTarget parseMongoConnectionString(String raw) {
  final String text = raw.trim();
  if (text.toLowerCase().startsWith('mongodb+srv://')) {
    _fail(DataPayProbeError.srvUnsupported);
  }
  if (!text.toLowerCase().startsWith('mongodb://')) {
    _fail(DataPayProbeError.invalidFormat);
  }
  // 规范化层统一入口: 原始串百分号扫描 (B1'), 与 PG 同一函数。
  _validatePercentEscapes(text);
  // 多 host 串 Uri 解析不了 authority, 全程手工切:
  // mongodb://[user:pass@]host1[:port][,host2...][/db][?query]
  final String rest = text.substring('mongodb://'.length);
  int authorityEnd = rest.length;
  for (final String sep in <String>['/', '?']) {
    final int idx = rest.indexOf(sep);
    if (idx >= 0 && idx < authorityEnd) authorityEnd = idx;
  }
  String authority = rest.substring(0, authorityEnd);
  final String tail = rest.substring(authorityEnd);
  String user = '';
  String password = '';
  final int at = authority.lastIndexOf('@');
  if (at >= 0) {
    final String userInfo = authority.substring(0, at);
    authority = authority.substring(at + 1);
    final int colon = userInfo.indexOf(':');
    user = _decodeComponentStrict(
      colon >= 0 ? userInfo.substring(0, colon) : userInfo,
    );
    password = colon >= 0
        ? _decodeComponentStrict(userInfo.substring(colon + 1))
        : '';
  }
  final List<(String, int)> hosts = <(String, int)>[];
  for (final String part in authority.split(',')) {
    final String item = part.trim();
    // 空 host 项 (h1,,h2 / 尾逗号) 是畸形串, 不静默跳过。
    if (item.isEmpty) _fail(DataPayProbeError.invalidFormat);
    // B7: 方括号 IPv6 带/无端口、无括号多冒号、host 含 %、
    // 端口 0/+号/溢出全走规范化层, 与 PG 同一函数。
    hosts.add(_parseHostPort(item, 27017));
  }
  if (hosts.isEmpty) _fail(DataPayProbeError.invalidFormat);
  _rejectNul(user);
  _rejectNul(password);
  // M8: 空用户带密码无法认证, 不按未认证静默保存。
  if (user.isEmpty && password.isNotEmpty) {
    _fail(DataPayProbeError.invalidFormat);
  }
  String database = '';
  final int q = tail.indexOf('?');
  final String path = q >= 0 ? tail.substring(0, q) : tail;
  if (path.startsWith('/') && path.length > 1) {
    database = _decodeComponentStrict(path.substring(1));
  }
  // query 走严格解析: 重复键冲突拒绝 (M5), 解码两类异常统一封 (B1')。
  final Map<String, List<String>> query = q >= 0
      ? _parseQueryStrict(tail.substring(q + 1))
      : <String, List<String>>{};
  final String authSource =
      _singleQueryValue(query, 'authsource') ??
      (database.isNotEmpty ? database : 'admin');
  // M10: database/authSource 与 user/password 同一 NUL 检查
  // (authSource=a%00b 以前漏拒); 显式空 authSource 同样拒绝,
  // 不拿空 $db 去撞服务器。
  _rejectNul(database);
  _rejectNul(authSource);
  if (authSource.isEmpty) _fail(DataPayProbeError.invalidFormat);
  // M13: 未知 query 选项 (replicaSet/retryWrites/tlsInsecure
  // 等) 静默忽略, 只认 tls/ssl/authSource。忽略方向更严:
  // tlsInsecure 被忽略意味着证书校验照常开, 不会降级;
  // directConnection 等不影响探活结论。文案如实标注只认
  // tls 与 authSource (见连接器 keyHelp)。
  // tls/ssl 键值大小写不敏感, 只认 true/false; 不认识的值
  // (1/yes 等) 报 invalidFormat, 绝不静默明文 (fail-open)。
  bool? parseTlsFlag(String key) {
    final String? raw = _singleQueryValue(query, key);
    if (raw == null) return null;
    final String value = raw.toLowerCase();
    if (value == 'true') return true;
    if (value == 'false') return false;
    _fail(DataPayProbeError.invalidFormat);
  }

  final bool? tlsFlag = parseTlsFlag('tls');
  final bool? sslFlag = parseTlsFlag('ssl');
  if (tlsFlag != null && sslFlag != null && tlsFlag != sslFlag) {
    _fail(DataPayProbeError.invalidFormat);
  }
  final bool useTls = tlsFlag ?? sslFlag ?? false;
  return MongoConnectionTarget(
    hosts: hosts,
    user: user,
    password: password,
    database: database,
    authSource: authSource,
    useTls: useTls,
  );
}

/// 最小 BSON 编码: int32 / string / binary / 子文档 / bool。
Uint8List encodeBsonDocument(Map<String, Object?> doc) {
  final BytesBuilder body = BytesBuilder();
  doc.forEach((String key, Object? value) {
    final List<int> keyBytes = <int>[...utf8.encode(key), 0];
    if (value is int) {
      body
        ..addByte(0x10)
        ..add(keyBytes)
        ..add(
          (ByteData(4)..setInt32(0, value, Endian.little)).buffer.asUint8List(),
        );
    } else if (value is String) {
      final List<int> text = utf8.encode(value);
      body
        ..addByte(0x02)
        ..add(keyBytes)
        ..add(
          (ByteData(
            4,
          )..setInt32(0, text.length + 1, Endian.little)).buffer.asUint8List(),
        )
        ..add(text)
        ..addByte(0);
    } else if (value is List<int>) {
      body
        ..addByte(0x05)
        ..add(keyBytes)
        ..add(
          (ByteData(
            4,
          )..setInt32(0, value.length, Endian.little)).buffer.asUint8List(),
        )
        ..addByte(0)
        ..add(value);
    } else if (value is Map<String, Object?>) {
      body
        ..addByte(0x03)
        ..add(keyBytes)
        ..add(encodeBsonDocument(value));
    } else if (value is bool) {
      body
        ..addByte(0x08)
        ..add(keyBytes)
        ..addByte(value ? 1 : 0);
    } else {
      _fail(DataPayProbeError.serverError);
    }
  });
  final Uint8List bodyBytes = body.toBytes();
  final BytesBuilder out = BytesBuilder()
    ..add(
      (ByteData(
        4,
      )..setInt32(0, bodyBytes.length + 5, Endian.little)).buffer.asUint8List(),
    )
    ..add(bodyBytes)
    ..addByte(0);
  return out.toBytes();
}

/// 最小 BSON 解码: 探活响应里出现的类型都覆盖, 不认识的类型报
/// serverError 而不是猜。
Map<String, Object?> decodeBsonDocument(Uint8List bytes) {
  int offset = 0;
  int readInt32() {
    final int value = ByteData.sublistView(
      bytes,
      offset,
      offset + 4,
    ).getInt32(0, Endian.little);
    offset += 4;
    return value;
  }

  // M11: 嵌套深度上限 100 (与 MongoDB 本身一致), 流氓响应
  // 嵌套 20000 层以前抛 StackOverflowError 逃逸解码器。
  Map<String, Object?> readDocument(int depth) {
    if (depth > 100) _fail(DataPayProbeError.serverError);
    final int start = offset;
    final int length = readInt32();
    if (length < 5 || start + length > bytes.length) {
      _fail(DataPayProbeError.serverError);
    }
    final Map<String, Object?> doc = <String, Object?>{};
    while (true) {
      final int type = bytes[offset++];
      if (type == 0) break;
      final int keyEnd = bytes.indexOf(0, offset);
      if (keyEnd < 0) _fail(DataPayProbeError.serverError);
      final String key = utf8.decode(bytes.sublist(offset, keyEnd));
      offset = keyEnd + 1;
      switch (type) {
        case 0x01: // double
          doc[key] = ByteData.sublistView(
            bytes,
            offset,
            offset + 8,
          ).getFloat64(0, Endian.little);
          offset += 8;
        case 0x02: // string
          final int len = readInt32();
          doc[key] = utf8.decode(bytes.sublist(offset, offset + len - 1));
          offset += len;
        case 0x03: // embedded document
          doc[key] = readDocument(depth + 1);
        case 0x04: // array (当作下标文档读)
          doc[key] = readDocument(depth + 1);
        case 0x05: // binary
          final int len = readInt32();
          final int subtype = bytes[offset++];
          if (subtype == 2) {
            // 旧式 binary: 内层还有一个长度。
            final int inner = readInt32();
            doc[key] = bytes.sublist(offset, offset + inner);
            offset += inner;
          } else {
            doc[key] = bytes.sublist(offset, offset + len);
            offset += len;
          }
        case 0x07: // ObjectId
          doc[key] = bytes.sublist(offset, offset + 12);
          offset += 12;
        case 0x08: // bool
          doc[key] = bytes[offset++] != 0;
        case 0x09: // UTC datetime
        case 0x11: // timestamp
        case 0x12: // int64
          doc[key] = ByteData.sublistView(
            bytes,
            offset,
            offset + 8,
          ).getInt64(0, Endian.little);
          offset += 8;
        case 0x0A: // null
          doc[key] = null;
        case 0x10: // int32
          doc[key] = readInt32();
        default:
          _fail(DataPayProbeError.serverError);
      }
    }
    if (offset != start + length) _fail(DataPayProbeError.serverError);
    return doc;
  }

  final Map<String, Object?> doc = readDocument(1);
  if (offset != bytes.length) _fail(DataPayProbeError.serverError);
  return doc;
}

int _mongoRequestId = 1;

Future<Map<String, Object?>> _mongoCommand(
  _BufferedSocket conn,
  Map<String, Object?> command,
) async {
  final Uint8List doc = encodeBsonDocument(command);
  final int requestId = _mongoRequestId++;
  final BytesBuilder out = BytesBuilder()
    ..add(
      (ByteData(4)..setInt32(0, 16 + 4 + 1 + doc.length, Endian.little)).buffer
          .asUint8List(),
    )
    ..add(
      (ByteData(4)..setInt32(0, requestId, Endian.little)).buffer.asUint8List(),
    )
    ..add((ByteData(4)..setInt32(0, 0, Endian.little)).buffer.asUint8List())
    ..add((ByteData(4)..setInt32(0, 2013, Endian.little)).buffer.asUint8List())
    ..add((ByteData(4)..setInt32(0, 0, Endian.little)).buffer.asUint8List())
    ..addByte(0)
    ..add(doc);
  conn.write(out.toBytes());

  final Uint8List header = await conn.readExactly(16);
  final int length = ByteData.sublistView(
    header,
    0,
    4,
  ).getInt32(0, Endian.little);
  final int opCode = ByteData.sublistView(
    header,
    12,
    16,
  ).getInt32(0, Endian.little);
  if (opCode != 2013 || length < 21 || length > 16777216) {
    _fail(DataPayProbeError.serverError);
  }
  final Uint8List rest = await conn.readExactly(length - 16);
  int offset = 4; // flagBits
  Map<String, Object?>? result;
  while (offset < rest.length) {
    final int kind = rest[offset++];
    // 长度字段本身必须完整在界内, 否则 serverError 不越界读。
    if (rest.length - offset < 4) _fail(DataPayProbeError.serverError);
    final int sectionLength = ByteData.sublistView(
      rest,
      offset,
      offset + 4,
    ).getInt32(0, Endian.little);
    if (kind == 0) {
      // BSON 文档长 >=5 且不越界 (与 kind=1 同一长度校验口径)。
      if (sectionLength < 5 || offset + sectionLength > rest.length) {
        _fail(DataPayProbeError.serverError);
      }
      result = decodeBsonDocument(
        Uint8List.sublistView(rest, offset, offset + sectionLength),
      );
      offset += sectionLength;
    } else if (kind == 1) {
      // B5: sectionLength 含自身 4 字节, 必须 >=4 且不越界;
      // -1/0/小值会让 offset 不前进或回退, 同步死循环挂死 UI。
      if (sectionLength < 4 || offset + sectionLength > rest.length) {
        _fail(DataPayProbeError.serverError);
      }
      offset += sectionLength;
    } else {
      _fail(DataPayProbeError.serverError);
    }
  }
  if (result == null) _fail(DataPayProbeError.serverError);
  return result;
}

void _mongoCheckOk(Map<String, Object?> response) {
  final Object? ok = response['ok'];
  if (ok == 1 || ok == 1.0) return;
  final Object? code = response['code'];
  if (code == 18) _fail(DataPayProbeError.authRejected);
  _fail(DataPayProbeError.serverError);
}

/// 真连一次 MongoDB: hello 探活 + (有用户名时) SCRAM-SHA-256 认证。
/// 成功返回展示标识 (不含密码)。
Future<String> probeMongo(String connectionString) async {
  final MongoConnectionTarget target = parseMongoConnectionString(
    connectionString,
  );
  _BufferedSocket? conn;
  for (final (String host, int port) in target.hosts) {
    try {
      conn = await _connect(host, port, target.useTls);
      break;
    } on DataPayProbeException {
      conn = null;
    }
  }
  if (conn == null) _fail(DataPayProbeError.unreachable);
  try {
    final Map<String, Object?> hello = await _mongoCommand(
      conn,
      <String, Object?>{'hello': 1, '\$db': 'admin'},
    );
    _mongoCheckOk(hello);
    if (target.user.isEmpty) return target.label;

    final ScramSha256Exchange scram = ScramSha256Exchange(
      username: target.user,
    );
    Map<String, Object?> response = await _mongoCommand(conn, <String, Object?>{
      'saslStart': 1,
      'mechanism': 'SCRAM-SHA-256',
      'payload': utf8.encode(scram.clientFirst),
      'options': <String, Object?>{'skipEmptyExchange': true},
      '\$db': target.authSource,
    });
    _mongoCheckOk(response);
    bool sentClientFinal = false;
    int rounds = 0;
    while (response['done'] != true) {
      if (++rounds > 5) _fail(DataPayProbeError.serverError);
      final Object? conversationId = response['conversationId'];
      final Object? payload = response['payload'];
      if (conversationId is! int || payload is! List<int>) {
        _fail(DataPayProbeError.serverError);
      }
      final String serverMessage = utf8.decode(payload);
      final List<int> replyPayload;
      if (!sentClientFinal) {
        replyPayload = utf8.encode(
          scram.clientFinal(serverMessage, target.password),
        );
        sentClientFinal = true;
      } else {
        // 服务器没走 skipEmptyExchange: 先验 server-final 再发空包收尾。
        scram.verifyServerFinal(serverMessage);
        replyPayload = const <int>[];
      }
      response = await _mongoCommand(conn, <String, Object?>{
        'saslContinue': 1,
        'conversationId': conversationId,
        'payload': replyPayload,
        '\$db': target.authSource,
      });
      _mongoCheckOk(response);
      if (response['done'] == true && sentClientFinal) {
        final Object? finalPayload = response['payload'];
        if (finalPayload is List<int> && finalPayload.isNotEmpty) {
          scram.verifyServerFinal(utf8.decode(finalPayload));
        }
      }
    }
    // done=true 不等于认证通过: 必须发过 client-final 且
    // server-final 签名已验 (空 final payload 仅在上一轮
    // saslContinue 已验签名时合法)。
    if (!sentClientFinal || !scram.serverFinalVerified) {
      _fail(DataPayProbeError.serverError);
    }
    return target.label;
  } on DataPayProbeException {
    rethrow;
  } catch (_) {
    _fail(DataPayProbeError.serverError);
  } finally {
    conn.destroy();
  }
}
