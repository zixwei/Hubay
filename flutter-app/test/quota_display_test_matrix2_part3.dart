part of 'quota_display_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerQuotaDisplayTestMatrix2Part3(DateTime now,
  Map<String, dynamic> Function(Map<String, dynamic>) snap,
  QuotaSnapshotView Function(Map<String, dynamic>) one,) {
  group('wuse #331 定版 C 契约矩阵 B12', () {
    List<String> twoForms(String word) => <String>[
          'password $word',
          'password-$word',
        ];

    test('B12.1 32 真基 x 后缀全照显 exact count', () {
      const List<String> bases = <String>[
        'polite',
        'private',
        'dosage',
        'engage',
        'usage',
        'visage',
        'closure',
        'angel',
        'circle',
        'label',
        'model',
        'nickel',
        'coral',
        'final',
        'floral',
        'focal',
        'legal',
        'local',
        'moral',
        'naval',
        'pedal',
        'rival',
        'vocal',
        'ankle',
        'example',
        'people',
        'turtle',
        'twinkle',
        'uncle',
        'wrinkle',
      ];
      int cases = 0;
      for (final String base in bases) {
        for (final String suffix in <String>['liness', 'ly', 'lier', 'liest']) {
          for (final String form in twoForms('$base$suffix')) {
            cases++;
            expect(one(<String, dynamic>{'account_ref': form}).status,
                QuotaDisplayStatus.fresh,
                reason: form);
          }
        }
      }
      for (final String base in <String>['april', 'nostril']) {
        for (final String suffix in <String>['ily', 'iliness']) {
          for (final String form in twoForms('$base$suffix')) {
            cases++;
            expect(one(<String, dynamic>{'account_ref': form}).status,
                QuotaDisplayStatus.fresh,
                reason: form);
          }
        }
      }
      expect(cases, 30 * 4 * 2 + 2 * 2 * 2);
    });

    test('B12.2 fc=l/g/p 全网格决定性 nonce 降级 attested 合法胜', () {
      int cases = 0;
      int fresh = 0;
      int degraded = 0;
      for (final String onset in <String>[
        't',
        'v',
        'z',
        'b',
        'm',
        'd',
        'h',
        'f',
        's',
        'k',
        'p',
        'g'
      ]) {
        for (final String nuc1 in <String>['a', 'e', 'i', 'o', 'u']) {
          for (final String bet in <String>[
            'm',
            'n',
            'b',
            'p',
            't',
            'k',
            's',
            'd',
            'g',
            'f',
            'v',
            'l',
            'r'
          ]) {
            for (final String nuc2 in <String>['a', 'e', 'i', 'o', 'u']) {
              for (final String fc in <String>['l', 'g', 'p']) {
                final String word = '$onset$nuc1$bet$nuc2${fc}liness';
                cases++;
                final QuotaDisplayStatus status =
                    one(<String, dynamic>{'account_ref': 'password $word'})
                        .status;
                if (status == QuotaDisplayStatus.fresh) {
                  fresh++;
                } else {
                  degraded++;
                  expect(status, QuotaDisplayStatus.degraded, reason: word);
                }
              }
            }
          }
        }
      }
      expect(cases, 12 * 5 * 13 * 5 * 3);
      // C5 attested 合法修复茎 81 (B14.2 候选 len>=4 后
      // len3 洗白 22 例降级, B13.2 时 103), 其余决定性
      // nonce 全降级。
      expect(fresh, 81);
      expect(degraded, cases - 81);
    });

    test('B12.2 th 簇 nonce 网格降级 attested 真基照显', () {
      int cases = 0;
      int fresh = 0;
      for (final String onset in <String>[
        't',
        'v',
        'z',
        'b',
        'm',
        'd',
        'h',
        'f',
        's',
        'k',
        'p',
        'g'
      ]) {
        for (final String nuc in <String>['a', 'e', 'i', 'o', 'u']) {
          for (final String cluster in <String>[
            'rth',
            'rmth',
            'pth',
            'ngth',
            'wth',
            'lth',
            'mth',
            'ndth',
            'lfth',
            'dth'
          ]) {
            final String word = '$onset$nuc${cluster}ili';
            cases++;
            final QuotaDisplayStatus status =
                one(<String, dynamic>{'account_ref': 'password $word'}).status;
            if (status == QuotaDisplayStatus.fresh) fresh++;
          }
        }
      }
      expect(cases, 12 * 5 * 10);
      // attested 真基形 (north/mirth/berth 类) 合法胜计数
      // 在对照表逐项列明, nonce 回归 0 以 fresh 上界断言。
      expect(fresh, lessThan(60));
      for (final String word in <String>[
        'bormthili',
        'tripthili',
        'gorpthili',
        'krelpili',
        'strengthili',
        'warmthili',
        'heartily',
        'northili',
      ]) {
        final bool legal = word.startsWith('strength') ||
            word.startsWith('warmth') ||
            word.startsWith('heart') ||
            word.startsWith('north');
        expect(one(<String, dynamic>{'account_ref': 'password $word'}).status,
            legal ? QuotaDisplayStatus.fresh : QuotaDisplayStatus.degraded,
            reason: word);
      }
    });

    test('B12 hold-out 真基按尾类 group split 全照显', () {
      const List<String> bases = <String>[
        'humble',
        'simple',
        'gentle',
        'bottle',
        'candle',
        'village',
        'message',
        'storage',
        'courage',
        'voyage',
        'picture',
        'mixture',
        'texture',
        'gesture',
        'posture',
        'pupil',
        'basil',
        'vigil',
        'lentil',
        'fossil',
        'tulip',
        'solar',
        'polar',
        'cedar',
        'sugar',
        'velvet',
        'honest',
      ];
      int cases = 0;
      for (final String base in bases) {
        for (final String form in twoForms('${base}liness')) {
          cases++;
          expect(one(<String, dynamic>{'account_ref': form}).status,
              QuotaDisplayStatus.fresh,
              reason: form);
        }
      }
      expect(cases, bases.length * 2);
    });

    test('B12.3 adv-suffix200 三形性能', () {
      for (final String shape in <String>['spaced', 'glued', 'ili']) {
        final String word =
            shape == 'ili' ? 'passwordiliness' : 'passwordlessness';
        final Map<String, dynamic> payload = <String, dynamic>{
          'snapshots': <dynamic>[
            for (int i = 0; i < 200; i++)
              snap(<String, dynamic>{
                'account_ref': shape == 'glued'
                    ? List<String>.filled(60, word).join('-')
                    : List<String>.filled(60, word).join(' '),
              }),
          ],
        };
        final Stopwatch sw = Stopwatch()..start();
        final List<QuotaSnapshotView> views = parseQuotaSnapshots(payload);
        sw.stop();
        expect(views.length, 200);
        // ignore: avoid_print
        print('B12 adv-$shape: ${sw.elapsedMilliseconds}ms');
        expect(sw.elapsedMilliseconds, lessThan(5000));
      }
    });
  });

}
