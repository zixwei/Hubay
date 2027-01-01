part of 'quota_display_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerQuotaDisplayTestMatrix2Part1(DateTime now,
  Map<String, dynamic> Function(Map<String, dynamic>) snap,
  QuotaSnapshotView Function(Map<String, dynamic>) one,) {
  group('wuse #331 attempt8 FAIL 返修矩阵 B9', () {
    // B-TEST-R8 生成维度: B9.1 清单 73 核 x 后缀 8 x
    // 语法 4 + 复数链 novel 根 + threlami; 生成式 disjoint
    // 根 onset x nucleus x coda (l 尾复杂 onset 根 x 全尾类,
    // p/n 尾 r 色根 x 全尾类除 -li 派生尾) 与判定表不重叠;
    // B9.2 -liness/y 核合法族 19 词 x 主体 4 x 语法 3 +
    // 合法兄弟族; B9.3 adv-suffix200 性能。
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

    test('B9.1 清单 73 核 x 后缀 8 x 语法 4 全降级 + 复数链/threlami', () {
      const List<String> cores = <String>[
        'drelchi',
        'drelci',
        'dreldi',
        'drelli',
        'drelni',
        'drelri',
        'drelshi',
        'drelti',
        'threlchi',
        'threlci',
        'threldi',
        'threlli',
        'threlni',
        'threlri',
        'threlshi',
        'threlti',
        'kwilchi',
        'kwilci',
        'kwilli',
        'kwilni',
        'kwilri',
        'kwilti',
        'gorppi',
        'gorpshi',
        'gorpsi',
        'gorpthi',
        'gorpti',
        'gorpzi',
        'krelpshi',
        'krelpsi',
        'krelpthi',
        'krelpti',
        'krelpzi',
        'norppi',
        'norpshi',
        'norpsi',
        'norp' 'thi',
        'norpti',
        'norpzi',
        'sarnbi',
        'sarnchi',
        'sarnci',
        'sarndi',
        'sarnfi',
        'sarngi',
        'sarnki',
        'sarnmi',
        'sarnni',
        'sarnpi',
        'sarnshi',
        'sarnsi',
        'sarnthi',
        'sarnti',
        'sarnvi',
        'sarnzi',
        'vornbi',
        'vornchi',
        'vornci',
        'vorndi',
        'vornfi',
        'vorngi',
        'vornki',
        'vornmi',
        'vornni',
        'vornpi',
        'vornshi',
        'vornsi',
        'vornthi',
        'vornti',
        'vornvi',
        'vornzi',
        'misksi',
        'miskti',
      ];
      int cases = 0;
      for (final String core in cores) {
        for (final String suffix in suffixes) {
          for (final String form in boundForms('$core$suffix')) {
            cases++;
            expect(one(<String, dynamic>{'account_ref': form}).status,
                QuotaDisplayStatus.degraded,
                reason: form);
          }
        }
      }
      const List<String> plural = <String>[
        'vornilesses',
        'miskilies',
        'drelies',
        'sarnilesses',
        'threlilies',
      ];
      for (final String word in plural) {
        for (final String form in boundForms(word)) {
          cases++;
          expect(one(<String, dynamic>{'account_ref': form}).status,
              QuotaDisplayStatus.degraded,
              reason: form);
        }
      }
      for (final String suffix in <String>['', ...suffixes]) {
        for (final String form in boundForms('threlami$suffix')) {
          cases++;
          expect(one(<String, dynamic>{'account_ref': form}).status,
              QuotaDisplayStatus.degraded,
              reason: form);
        }
      }
      expect(cases, 73 * 8 * 4 + 5 * 4 + 9 * 4);
    });

    test('B9.1 生成式 disjoint 根 onset x nucleus x coda x 全尾类全降级', () {
      const List<String> tails = <String>[
        'bi',
        'chi',
        'ci',
        'di',
        'fi',
        'gi',
        'ki',
        'li',
        'mi',
        'ni',
        'pi',
        'ri',
        'shi',
        'si',
        'thi',
        'ti',
        'vi',
        'zi',
      ];
      int cases = 0;
      // l 尾复杂 onset 根 (br/cl/dr/fl/gl/pl/tr/kr x 短元音
      // x l) x 全尾类 18 x ness x 语法 2。
      for (final String onset in <String>[
        'br',
        'cl',
        'dr',
        'fl',
        'gl',
        'pl',
        'tr',
        'kr',
      ]) {
        for (final String nuc in <String>['a', 'e', 'i', 'o', 'u']) {
          for (final String tail in tails) {
            final String word = '$onset${nuc}l${tail}ness';
            for (final String form in <String>[
              'token $word',
              'secret$word',
            ]) {
              cases++;
              expect(one(<String, dynamic>{'account_ref': form}).status,
                  QuotaDisplayStatus.degraded,
                  reason: form);
            }
          }
        }
      }
      // p/n 尾 r 色根 (onset 11 x r 色核 5 x p/n) x 全尾类
      // 除 -li 派生尾 17 x ness x 语法 2。
      final List<String> pnTails =
          tails.where((String t) => t != 'li').toList();
      for (final String onset in <String>[
        'b',
        'd',
        'f',
        'g',
        'k',
        'm',
        'n',
        'p',
        't',
        'v',
        'z',
      ]) {
        for (final String nuc in <String>['ar', 'er', 'ir', 'or', 'ur']) {
          for (final String coda in <String>['p', 'n']) {
            for (final String tail in pnTails) {
              final String word = '$onset$nuc$coda${tail}ness';
              for (final String form in <String>[
                'token $word',
                'secret$word',
              ]) {
                cases++;
                expect(one(<String, dynamic>{'account_ref': form}).status,
                    QuotaDisplayStatus.degraded,
                    reason: form);
              }
            }
          }
        }
      }
      expect(cases, 8 * 5 * 18 * 2 + 11 * 5 * 2 * 17 * 2);
    });

    test('B9.2 -liness/y 核合法族 19 词 x 主体 4 x 语法 3 + 兄弟族全照显', () {
      const List<String> words = <String>[
        'costliness',
        'earthliness',
        'ghostliness',
        'godliness',
        'kingliness',
        'lordliness',
        'manliness',
        'neighborliness',
        'orderliness',
        'saintliness',
        'worldliness',
        'costlier',
        'costlily',
        'godlier',
        'manlier',
        'tardiness',
        'slyer',
        'spryness',
        'spryly',
      ];
      int cases = 0;
      for (final String word in words) {
        for (final String subject in subjects) {
          for (final String form in forms(subject, word)) {
            cases++;
            expect(one(<String, dynamic>{'account_ref': form}).status,
                QuotaDisplayStatus.fresh,
                reason: form);
          }
        }
      }
      const List<String> siblings = <String>[
        'friendliness',
        'loveliness',
        'loneliness',
        'liveliness',
        'timeliness',
        'homeliness',
        'comeliness',
        'shapeliness',
        'stateliness',
        'fulliness',
        'dulliness',
        'sulliness',
        'bulliness',
        'folliness',
        'holliness',
        'jolliness',
        'lolliness',
        'walliness',
        'salliness',
        'ralliness',
        'talliness',
        'shyness',
        'shyly',
        'flyness',
        'tryness',
        'cryness',
        'dryness',
        'fryness',
        'pryness',
        'spyness',
        'skyness',
        'scryness',
        'plyness',
        'styness',
        'dryer',
        'tryer',
        'spryer',
        'shyer',
        'gladliness',
        'sadliness',
        'madliness',
        'badliness',
      ];
      for (final String word in siblings) {
        for (final String subject in subjects) {
          for (final String form in forms(subject, word)) {
            cases++;
            expect(one(<String, dynamic>{'account_ref': form}).status,
                QuotaDisplayStatus.fresh,
                reason: form);
          }
        }
      }
      expect(cases, 19 * 4 * 3 + siblings.length * 4 * 3);
    });

    test('B9.3 adv-suffix200 性能不回归', () {
      final Map<String, dynamic> payload = <String, dynamic>{
        'snapshots': <dynamic>[
          for (int i = 0; i < 200; i++)
            snap(<String, dynamic>{
              'account_ref':
                  List<String>.filled(60, 'passwordlessness').join(' '),
            }),
        ],
      };
      final Stopwatch sw = Stopwatch()..start();
      final List<QuotaSnapshotView> views = parseQuotaSnapshots(payload);
      sw.stop();
      expect(views.length, 200);
      // ignore: avoid_print
      print('B9 adv-suffix200: ${sw.elapsedMilliseconds}ms');
      expect(sw.elapsedMilliseconds, lessThan(5000));
    });
  });

}
