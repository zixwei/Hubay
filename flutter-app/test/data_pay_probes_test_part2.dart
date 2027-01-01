part of 'data_pay_probes_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerDataPayProbesTestPart2() {
  group('wuse FAIL 回归 (B1-B4/M1/M3)', () {
    Matcher invalidFormat() => throwsA(
      isA<DataPayProbeException>().having(
        (DataPayProbeException e) => e.error,
        'error',
        DataPayProbeError.invalidFormat,
      ),
    );

    Future<void> pgFake(
      Future<void> Function(Socket, _Reader) script,
      String Function(int port) url,
      Matcher matcher,
    ) async {
      final ServerSocket server = await ServerSocket.bind('127.0.0.1', 0);
      unawaited(() async {
        try {
          final Socket socket = await server.first;
          await script(socket, _Reader(socket));
          await socket.close();
        } catch (_) {
          // 客户端拒绝后断开, 脚本侧读失败不算测试失败。
        }
        await server.close();
      }());
      await expectLater(probePostgres(url(server.port)), matcher);
    }

    Future<void> pgStartup(Socket socket, _Reader reader,
        {bool sslN = true}) async {
      if (sslN) {
        await reader.read(8);
        socket.add(<int>[0x4E]);
      }
      final Uint8List head = await reader.read(4);
      final int length = ByteData.sublistView(head).getInt32(0, Endian.big);
      await reader.read(length - 4);
    }

    Matcher probeError(DataPayProbeError error) => throwsA(
          isA<DataPayProbeException>().having(
            (DataPayProbeException e) => e.error,
            'error',
            error,
          ),
        );

    Future<Map<String, Object?>> mongoRead(_Reader reader) async {
      final Uint8List header = await reader.read(16);
      final int length =
          ByteData.sublistView(header, 0, 4).getInt32(0, Endian.little);
      final Uint8List rest = await reader.read(length - 16);
      return decodeBsonDocument(Uint8List.sublistView(rest, 5));
    }

    void mongoReply(Socket socket, Map<String, Object?> doc) {
      final Uint8List body = encodeBsonDocument(doc);
      socket.add(<int>[
        ..._i32le(16 + 4 + 1 + body.length),
        ..._i32le(1),
        ..._i32le(0),
        ..._i32le(2013),
        ..._i32le(0),
        0,
        ...body,
      ]);
    }

    Future<void> mongoFake(
      Future<void> Function(Socket, _Reader, String) script,
      Matcher matcher,
    ) async {
      final ServerSocket server = await ServerSocket.bind('127.0.0.1', 0);
      unawaited(() async {
        final Socket socket = await server.first;
        final _Reader reader = _Reader(socket);
        try {
          await mongoRead(reader); // hello
          mongoReply(socket, <String, Object?>{'ok': 1});
          final Map<String, Object?> start = await mongoRead(reader);
          final String clientFirst =
              utf8.decode(start['payload']! as List<int>);
          await script(socket, reader, clientFirst);
        } catch (_) {}
        await socket.close();
        await server.close();
      }());
      await expectLater(
        probeMongo('mongodb://bob:hunter2@127.0.0.1:${server.port}/appdb'
            '?authSource=admin'),
        matcher,
      );
    }

    String mongoServerFirst(String clientFirst) {
      final String nonce = clientFirst.split('r=').last;
      final String salt = base64Encode(utf8.encode('fedcba9876543210'));
      return 'r=${nonce}SRVN,s=$salt,i=4096';
    }

    String mongoServerFinal(
        String clientFirst, String serverFirst, String clientFinal) {
      final String withoutProof =
          clientFinal.substring(0, clientFinal.indexOf(',p='));
      final String authMessage =
          '${clientFirst.substring(3)},$serverFirst,$withoutProof';
      final List<int> salted = pbkdf2HmacSha256(
        utf8.encode('hunter2'),
        utf8.encode('fedcba9876543210'),
        4096,
      );
      final List<int> serverKey =
          Hmac(sha256, salted).convert(utf8.encode('Server Key')).bytes;
      final String sig = base64Encode(
          Hmac(sha256, serverKey).convert(utf8.encode(authMessage)).bytes);
      return 'v=$sig';
    }

    test('B5 OP_MSG kind=1 sectionLength 非法不挂死报 serverError', () async {
      for (final int badLength in <int>[-1, 0, 1, 3, 9999]) {
        final ServerSocket server = await ServerSocket.bind('127.0.0.1', 0);
        unawaited(() async {
          try {
            final Socket socket = await server.first;
            final _Reader reader = _Reader(socket);
            final Uint8List header = await reader.read(16);
            final int length = ByteData.sublistView(
              header,
              0,
              4,
            ).getInt32(0, Endian.little);
            await reader.read(length - 16);
            // 回 OP_MSG: flagBits + kind=1 + 坏 sectionLength + 填充。
            final List<int> rest = <int>[
              ..._i32le(0),
              1,
              ..._i32le(badLength),
              0,
              0,
              0,
              0,
            ];
            socket.add(<int>[
              ..._i32le(16 + rest.length),
              ..._i32le(1),
              ..._i32le(0),
              ..._i32le(2013),
              ...rest,
            ]);
            await socket.flush();
          } catch (_) {}
          await server.close();
        }());
        await expectLater(
          probeMongo('mongodb://127.0.0.1:${server.port}/db')
              .timeout(const Duration(seconds: 5)),
          probeError(DataPayProbeError.serverError),
          reason: 'sectionLength=$badLength',
        );
      }
    });
  });
  group('wuse FAIL 回归 (B7/B8/M9-M13)', () {
    Matcher invalidFormat() => throwsA(
      isA<DataPayProbeException>().having(
        (DataPayProbeException e) => e.error,
        'error',
        DataPayProbeError.invalidFormat,
      ),
    );

    test('B7 Mongo/PG IPv6 带端口合法不误拦', () {
      expect(
        parseMongoConnectionString('mongodb://u:p@[::1]:27017/db').hosts,
        <(String, int)>[('::1', 27017)],
      );
      expect(
        parseMongoConnectionString('mongodb://u:p@[2001:db8::1]:27018/db')
            .hosts,
        <(String, int)>[('2001:db8::1', 27018)],
      );
      expect(
        parseMongoConnectionString('mongodb://u:p@[::1]/db').hosts,
        <(String, int)>[('::1', 27017)],
      );
      expect(
        parseMongoConnectionString('mongodb://u:p@[::1]:27017,h2:27018/db')
            .hosts
            .length,
        2,
      );
      final PostgresConnectionTarget pg = parsePostgresConnectionString(
        'postgresql://u:p@[::1]:5433/db',
      );
      expect(pg.host, '::1');
      expect(pg.port, 5433);
      expect(
        parsePostgresConnectionString('postgresql://u:p@[::1]/db').port,
        5432,
      );
    });

    test('B7 无括号多冒号与方括号畸形拒绝', () {
      for (final String bad in <String>[
        'mongodb://u:p@::1/db',
        'mongodb://u:p@2001:db8::1/db',
        'mongodb://u:p@[::1]junk/db',
        'mongodb://u:p@[::1]:/db',
        'mongodb://u:p@[]:27017/db',
        'mongodb://u:p@[::1/db',
        'mongodb://u:p@h1,,h2/db',
        'mongodb://u:p@h1,/db',
        'mongodb://u:p@[fe80::1%25eth0]/db',
        'mongodb://u:p@[fe80::1%25eth0]:27017/db',
      ]) {
        expect(
          () => parseMongoConnectionString(bad),
          invalidFormat(),
          reason: bad,
        );
      }
      expect(
        () => parsePostgresConnectionString('postgresql://u:p@::1/db'),
        invalidFormat(),
      );
      expect(
        () => parsePostgresConnectionString(
          'postgresql://u:p@[fe80::1%25eth0]:5432/db',
        ),
        invalidFormat(),
      );
    });

    test('M9/M12 端口与 host 百分号矩阵 (双路), 前导零合法', () {
      for (final String bad in <String>[
        'mongodb://u:p@h:0/db',
        'mongodb://u:p@[::1]:0/db',
        'mongodb://u:p@h:+27017/db',
        'mongodb://u:p@h:65536/db',
        'mongodb://u:p@h:99999999999999999999/db',
        'mongodb://u:p@h:/db',
        'mongodb://u:p@h: 27017/db',
        'mongodb://u:p@h%00x/db',
        'mongodb://u:p@h%FFx/db',
        'mongodb://u:p@h%41x/db',
      ]) {
        expect(
          () => parseMongoConnectionString(bad),
          invalidFormat(),
          reason: bad,
        );
      }
      for (final String bad in <String>[
        'postgresql://u:p@h:0/db',
        'postgresql://u:p@[::1]:0/db',
        'postgresql://u:p@h:+5432/db',
        'postgresql://u:p@h:65536/db',
        'postgresql://u:p@h:99999999999999999999/db',
        'postgresql://u:p@h:/db',
        'postgresql://u:p@h%00x/db',
        'postgresql://u:p@h%FFx/db',
        'postgresql://u:p@h%41x/db',
      ]) {
        expect(
          () => parsePostgresConnectionString(bad),
          invalidFormat(),
          reason: bad,
        );
      }
      // 合法不误拦: 前导零端口按数值, 转义 userinfo 照常。
      expect(
        parseMongoConnectionString('mongodb://u:p@h:027017/db').hosts.single.$2,
        27017,
      );
      expect(
        parsePostgresConnectionString('postgresql://u:p@h:05432/db').port,
        5432,
      );
      expect(
        parsePostgresConnectionString('postgresql://u%40x:p@h/db').user,
        'u@x',
      );
    });

    test('M10 authSource/database NUL 与空 authSource 拒绝', () {
      for (final String bad in <String>[
        'mongodb://u:p@h/db?authSource=a%00b',
        'mongodb://u:p@h/db%00x',
        'mongodb://u:p@h/db?authSource=',
        'mongodb://u:p@h/db?authSource',
      ]) {
        expect(
          () => parseMongoConnectionString(bad),
          invalidFormat(),
          reason: bad,
        );
      }
      expect(
        parseMongoConnectionString('mongodb://u:p@h/db?authSource=admin')
            .authSource,
        'admin',
      );
      // M13: 未知选项忽略不误拦 (replicaSet 等合法串照常解析)。
      expect(
        parseMongoConnectionString(
          'mongodb://u:p@h/db?replicaSet=rs0&retryWrites=true&tls=true',
        ).useTls,
        isTrue,
      );
    });

    test('M11 BSON 深度上限 100 接受 101 与 20000 拒绝不崩', () {
      Uint8List nested(int wraps) {
        // 每层包一层 {'n': <inner>}, 直接填缓冲 O(n) 构造
        // (逐层拷贝 20000 层是 O(n^2), 会拖挂测试)。
        final Uint8List inner =
            encodeBsonDocument(<String, Object?>{'a': 1});
        final Uint8List doc = Uint8List(inner.length + wraps * 8);
        for (int i = 0; i < wraps; i++) {
          final int offset = i * 7;
          doc.setRange(offset, offset + 4, _i32le(doc.length - i * 8));
          doc[offset + 4] = 0x03;
          doc[offset + 5] = 0x6E; // 'n'
        }
        doc.setRange(wraps * 7, wraps * 7 + inner.length, inner);
        return doc;
      }

      // wraps+1 层文档: 100 层合法, 101 层起 serverError。
      expect(decodeBsonDocument(nested(99)), isA<Map<String, Object?>>());
      for (final int wraps in <int>[100, 20000]) {
        expect(
          () => decodeBsonDocument(nested(wraps)),
          throwsA(
            isA<DataPayProbeException>().having(
              (DataPayProbeException e) => e.error,
              'error',
              DataPayProbeError.serverError,
            ),
          ),
          reason: 'wraps=$wraps',
        );
      }
    });

    test('B8 PG ParameterStatus 洪泛限时 serverError, 上限内不误拦', () async {
      Future<void> flood(int parameterStatusCount, Matcher matcher) async {
        final ServerSocket server = await ServerSocket.bind('127.0.0.1', 0);
        unawaited(() async {
          try {
            final Socket socket = await server.first;
            final _Reader reader = _Reader(socket);
            await reader.read(8); // SSLRequest
            socket.add(<int>[0x4E]); // 'N'
            final Uint8List head = await reader.read(4);
            final int length = ByteData.sublistView(head)
                .getInt32(0, Endian.big);
            await reader.read(length - 4); // StartupMessage
            final List<int> statusBody = <int>[
              ...utf8.encode('server_version'),
              0,
              ...utf8.encode('16'),
              0,
            ];
            for (int i = 0; i < parameterStatusCount; i++) {
              socket.add(<int>[
                0x53, // 'S' ParameterStatus
                ..._i32be(statusBody.length + 4),
                ...statusBody,
              ]);
            }
            final List<int> errorBody = <int>[
              0x43, // 'C'
              ...utf8.encode('28P01'),
              0,
              0,
            ];
            socket.add(<int>[
              0x45, // 'E' ErrorResponse
              ..._i32be(errorBody.length + 4),
              ...errorBody,
            ]);
            await socket.flush();
          } catch (_) {}
          await server.close();
        }());
        await expectLater(
          probePostgres('postgresql://alice:pw@127.0.0.1:${server.port}/db')
              .timeout(const Duration(seconds: 5)),
          matcher,
          reason: 'count=$parameterStatusCount',
        );
      }

      Matcher probeError(DataPayProbeError error) => throwsA(
        isA<DataPayProbeException>().having(
          (DataPayProbeException e) => e.error,
          'error',
          error,
        ),
      );
      // 上限内 (63 条 + ErrorResponse = 第 64 条) 按认证拒绝走。
      await flood(63, probeError(DataPayProbeError.authRejected));
      // 超上限 (64 条后第 65 条) serverError, 不无限拖。
      await flood(64, probeError(DataPayProbeError.serverError));
      await flood(500, probeError(DataPayProbeError.serverError));
    });
  });

}
