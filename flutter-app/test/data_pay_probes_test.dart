import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/data_pay_probes.dart';

part 'data_pay_probes_test_part1.dart';
part 'data_pay_probes_test_part2.dart';
part 'data_pay_probes_test_part3.dart';

List<int> _i32be(int v) =>
    (ByteData(4)..setInt32(0, v, Endian.big)).buffer.asUint8List();
List<int> _i32le(int v) =>
    (ByteData(4)..setInt32(0, v, Endian.little)).buffer.asUint8List();

class _Reader {
  _Reader(Socket socket) {
    socket.listen(
      (Uint8List data) {
        _buf.addAll(data);
        _waiter?.complete();
        _waiter = null;
      },
      onDone: () {
        _done = true;
        _waiter?.complete();
        _waiter = null;
      },
      // 客户端拒绝后断开的 reset 不泄漏到 zone 误伤已结束测试。
      onError: (Object _) {
        _done = true;
        _waiter?.complete();
        _waiter = null;
      },
    );
  }

  final List<int> _buf = <int>[];
  Completer<void>? _waiter;
  bool _done = false;

  Future<Uint8List> read(int count) async {
    while (_buf.length < count) {
      if (_done) throw StateError('closed');
      _waiter = Completer<void>();
      await _waiter!.future;
    }
    final Uint8List out = Uint8List.fromList(_buf.sublist(0, count));
    _buf.removeRange(0, count);
    return out;
  }
}

void main() {
  _registerDataPayProbesTestPart1();
  _registerDataPayProbesTestPart2();
  _registerDataPayProbesTestPart3();
}
