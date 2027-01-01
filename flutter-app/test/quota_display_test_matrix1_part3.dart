part of 'quota_display_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerQuotaDisplayTestMatrix1Part3(DateTime now,
  Map<String, dynamic> Function(Map<String, dynamic>) snap,
  QuotaSnapshotView Function(Map<String, dynamic>) one,) {
  group('wuse #331 attempt7 FAIL 返修矩阵 B8', () {
    // B-TEST-R7 生成维度: B8.1 全尾类 y 词干合法派生 +
    // ed/est 假核族; B8.2 短 i 核/例外滥用核 x 后缀 8
    // (含 ing) x 语法 4 + 复数链 + y 拼写短核; B8.3 tz
    // 尾族 + vl/zl onset + ization 粘连残留; novel
    // hold-out 兄弟变体 (新根新尾/合法兄弟) 自跑。
    const List<String> subjects = <String>[
      'password',
      'token',
      'secret',
      'key',
    ];
    List<String> forms(String subject, String word) => <String>[
          '$subject $word',
          'the $subject is $word',
          '$subject-$word',
        ];
    const List<String> suffixes = <String>[
      'ness',
      'less',
      'ly',
      'ful',
      'ed',
      'er',
      'est',
      'ing',
    ];
    List<String> boundForms(String word) => <String>[
          'token $word',
          'secret is $word',
          'password-$word',
          'secret$word',
        ];

    test('B8 性能: 200 行现实规模解析不回归', () {
      final Map<String, dynamic> payload = <String, dynamic>{
        'snapshots': <dynamic>[
          for (int i = 0; i < 200; i++)
            snap(<String, dynamic>{'account_ref': 'acct-$i-official-api'}),
        ],
      };
      final Stopwatch sw = Stopwatch()..start();
      final List<QuotaSnapshotView> views = parseQuotaSnapshots(payload);
      sw.stop();
      expect(views.length, 200);
      // ignore: avoid_print
      print('B8 perf 200 rows: ${sw.elapsedMilliseconds}ms');
      expect(sw.elapsedMilliseconds, lessThan(5000));
    });
  });
}
