part of 'data_pay_probes_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerDataPayProbesTestPart3() {
  test('BSON 编解码往返 (探活响应类型)', () {
    final Map<String, Object?> doc = <String, Object?>{
      'ok': 1,
      'done': true,
      'name': 'x',
      'payload': <int>[1, 2, 3],
      'nested': <String, Object?>{'a': 2},
    };
    final Map<String, Object?> back = decodeBsonDocument(
      encodeBsonDocument(doc),
    );
    expect(back['ok'], 1);
    expect(back['done'], isTrue);
    expect(back['name'], 'x');
    expect(back['payload'], <int>[1, 2, 3]);
    expect((back['nested']! as Map<String, Object?>)['a'], 2);
  });
}
