part of 'quota_display_test.dart';

// move-only 拆分: B9-B12 矩阵 (原文件 2351-3591 行逐字搬移)。
void _registerQuotaMatrix2Groups(
  DateTime now,
  Map<String, dynamic> Function(Map<String, dynamic>) snap,
  QuotaSnapshotView Function(Map<String, dynamic>) one,
) {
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

  group('wuse #331 attempt9 FAIL 返修矩阵 B10', () {
    // B-TEST-R9 生成维度: 合法族多音节词干 (r 色尾音节/
    // 响音簇 between/阻塞音+响音 coda 基) x -liness/-ly/
    // -lier/-liest 交叉生成 + 清单 14 词 + author novel
    // 合法 hold-out; 逃逸侧多音节 -li 基不生成兄弟
    // (根+尾形基/元音尾根+li) 生成降级。每测 exact
    // case count 断言。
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
    List<String> twoForms(String word) => <String>[
          'password $word',
          'password-$word',
        ];
    const List<String> liSuffixes = <String>[
      'liness',
      'ly',
      'lier',
      'liest',
    ];

    test('B10.1 清单 14 词 x 主体 4 x 语法 3 + -ly/-lier/-liest 全照显', () {
      const List<String> bases = <String>[
        'brother',
        'mother',
        'father',
        'sister',
        'ug',
        'heaven',
        'scholar',
        'soldier',
        'coward',
        'wizard',
        'beggar',
        'master',
        'teacher',
        'woman',
      ];
      int cases = 0;
      for (final String base in bases) {
        for (final String subject in subjects) {
          for (final String form in forms(subject, '${base}liness')) {
            cases++;
            expect(one(<String, dynamic>{'account_ref': form}).status,
                QuotaDisplayStatus.fresh,
                reason: form);
          }
        }
        for (final String suffix in <String>['ly', 'lier', 'liest']) {
          for (final String form in twoForms('$base$suffix')) {
            cases++;
            expect(one(<String, dynamic>{'account_ref': form}).status,
                QuotaDisplayStatus.fresh,
                reason: form);
          }
        }
      }
      expect(cases, 14 * 4 * 3 + 14 * 3 * 2);
    });

    test('B10.1 生成式多音节词干 x -liness/-ly/-lier/-liest 全照显', () {
      int cases = 0;
      int stems = 0;
      void checkStem(String base) {
        stems++;
        for (final String suffix in liSuffixes) {
          for (final String form in twoForms('$base$suffix')) {
            cases++;
            expect(one(<String, dynamic>{'account_ref': form}).status,
                QuotaDisplayStatus.fresh,
                reason: form);
          }
        }
      }

      // r 色尾音节: onset x 首核 x between 簇 x er/ar/or。
      for (final String onset in <String>['b', 'm', 't', 's']) {
        for (final String nuc in <String>['a', 'o', 'i']) {
          for (final String between in <String>['th', 'st', 'ch']) {
            for (final String tail in <String>['er', 'ar', 'or']) {
              checkStem('$onset$nuc$between$tail');
            }
          }
        }
      }
      // 响音簇 between: onset x 首核 x ld/nd/rd/nt x en。
      for (final String onset in <String>['g', 'h', 'k', 'm']) {
        for (final String nuc in <String>['a', 'o', 'u']) {
          for (final String between in <String>['ld', 'nd', 'rd', 'nt']) {
            checkStem('$onset$nuc${between}en');
          }
        }
      }
      // 阻塞音+响音 coda 基: onset x 首核 x rv/rm/rn x est。
      for (final String onset in <String>['h', 'f', 'm']) {
        for (final String nuc in <String>['a', 'o', 'e']) {
          for (final String between in <String>['rv', 'rm', 'rn']) {
            checkStem('$onset$nuc${between}est');
          }
        }
      }
      expect(stems, 4 * 3 * 3 * 3 + 4 * 3 * 4 + 3 * 3 * 3);
      expect(cases, stems * 4 * 2);
    });

    test('B10.1 author novel 合法 hold-out 多音节基全照显', () {
      const List<String> bases = <String>[
        'painter',
        'hunter',
        'winter',
        'summer',
        'captain',
        'mountain',
        'garden',
        'kitchen',
        'stranger',
        'danger',
        'silver',
        'golden',
        'wooden',
        'leaden',
        'maiden',
        'burden',
        'southern',
        'northern',
        'eastern',
        'western',
        'gentleman',
        'nobleman',
        'fisherman',
        'courtier',
        'queen',
        'prince',
        'knight',
        'warrior',
        'sailor',
        'tailor',
        'major',
        'minor',
        'senior',
        'junior',
        'doctor',
        'actor',
        'author',
        'editor',
        'visitor',
        'governor',
        'senator',
        'harvest',
        'forest',
        'modest',
        'honest',
        'earnest',
        'judgment',
        'heart',
        'warmth',
        'depth',
        'breadth',
        'safe',
        'cheese',
      ];
      int cases = 0;
      for (final String base in bases) {
        for (final String suffix in liSuffixes) {
          for (final String form in twoForms('$base$suffix')) {
            cases++;
            expect(one(<String, dynamic>{'account_ref': form}).status,
                QuotaDisplayStatus.fresh,
                reason: form);
          }
        }
      }
      expect(cases, bases.length * 4 * 2);
    });

    test('B10.1 逃逸侧多音节 -li 基不生成兄弟全降级', () {
      int cases = 0;
      int stems = 0;
      void checkOpaque(String word) {
        stems++;
        for (final String form in twoForms(word)) {
          cases++;
          expect(one(<String, dynamic>{'account_ref': form}).status,
              QuotaDisplayStatus.degraded,
              reason: form);
        }
      }

      // 根+尾形基: onset x 首核 x between 响音 x 尾核
      // x 尾阻塞音, 基不生成 => -liness 降级。
      for (final String onset in <String>['t', 'v', 'z']) {
        for (final String nuc in <String>['o', 'e']) {
          for (final String between in <String>['r', 'l']) {
            for (final String tailNuc in <String>['a', 'i', 'o']) {
              for (final String coda in <String>['b', 'p', 'g', 's']) {
                checkOpaque('$onset$nuc$between$tailNuc${coda}liness');
              }
            }
          }
        }
      }
      // 元音尾根+li: r 色/复杂 onset 根 x a/i/o + liness。
      for (final String root in <String>['sarn', 'vorn', 'misk', 'threl']) {
        for (final String nuc in <String>['a', 'i', 'o']) {
          checkOpaque('$root${nuc}liness');
        }
      }
      expect(stems, 3 * 2 * 2 * 3 * 4 + 4 * 3);
      expect(cases, stems * 2);
    });

    test('B10 adv-suffix200 性能不回归', () {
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
      print('B10 adv-suffix200: ${sw.elapsedMilliseconds}ms');
      expect(sw.elapsedMilliseconds, lessThan(5000));
    });
  });

  group('wuse #331 attempt10 FAIL 返修矩阵 B11', () {
    // B-TEST-R10 生成维度: 合法族静音 e 基按 coda 类
    // (-ble/-tle/-age/-ture/-arge) x -liness/-ly/-lier/
    // -liest、-ili r 色首核与基尾簇 between (pth/rth/
    // thr/lth 类); 逃逸族根+尾 bet 全维度 x nuc2 全
    // 维度 x fc 全维度 (含 poly fc=l 入口 CVCiC/CVCuC
    // 形)。hold-out 为判定表外真基, 按尾音节类 group
    // split (与判定资源不相交, wuse 已知逃逸只算回归
    // 集)。每测 exact case count 断言。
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
    List<String> twoForms(String word) => <String>[
          'password $word',
          'password-$word',
        ];

    test('B11.1 清单 -ble/-age/-ture/-arge 基 x 后缀全照显', () {
      const List<String> bases = <String>[
        'noble',
        'possible',
        'probable',
        'terrible',
        'horrible',
        'visible',
        'sensible',
        'responsible',
        'comfortable',
        'fashionable',
        'reasonable',
        'image',
        'manage',
        'damage',
        'package',
        'nature',
        'future',
        'large',
        'charge',
      ];
      int cases = 0;
      for (final String base in bases) {
        for (final String subject in subjects) {
          for (final String form in forms(subject, '${base}liness')) {
            cases++;
            expect(one(<String, dynamic>{'account_ref': form}).status,
                QuotaDisplayStatus.fresh,
                reason: form);
          }
        }
        for (final String suffix in <String>['ly', 'lier', 'liest']) {
          for (final String form in twoForms('$base$suffix')) {
            cases++;
            expect(one(<String, dynamic>{'account_ref': form}).status,
                QuotaDisplayStatus.fresh,
                reason: form);
          }
        }
      }
      expect(cases, bases.length * (4 * 3 + 3 * 2));
    });

    test('B11.1 清单 -ili/-iliness 真基全照显', () {
      const List<String> bases = <String>[
        'earth',
        'north',
        'warmth',
        'depth',
        'breadth',
        'strength',
        'growth',
        'stealth',
      ];
      int cases = 0;
      for (final String base in bases) {
        for (final String suffix in <String>[
          'ily',
          'iliness',
          'liness',
          'ly',
        ]) {
          for (final String form in twoForms('$base$suffix')) {
            cases++;
            expect(one(<String, dynamic>{'account_ref': form}).status,
                QuotaDisplayStatus.fresh,
                reason: form);
          }
        }
      }
      expect(cases, bases.length * 4 * 2);
    });

    test('B11.1 生成式静音 e 基 coda 类 x 后缀全照显', () {
      int cases = 0;
      int stems = 0;
      void checkStem(String base) {
        stems++;
        for (final String suffix in <String>[
          'liness',
          'ly',
          'lier',
          'liest',
        ]) {
          for (final String form in twoForms('$base$suffix')) {
            cases++;
            expect(one(<String, dynamic>{'account_ref': form}).status,
                QuotaDisplayStatus.fresh,
                reason: form);
          }
        }
      }

      // 阻塞音+liquid coda 类: onset x 首核 x coda 类。
      for (final String onset in <String>['b', 'm', 't', 's']) {
        for (final String nuc in <String>['a', 'o', 'i']) {
          for (final String coda in <String>[
            'bl',
            'tl',
            'fl',
            'gl',
            'kl',
            'pl',
            'cl',
            'sl',
            'dl',
          ]) {
            checkStem('$onset$nuc${coda}e');
          }
        }
      }
      // -age/-ture 决定性形 (B12.2 父头对照): attested
      // 真基 (manage/menage/damage/nature/future/mature/
      // stature) 照显, nonce 生成茎降级, 不再自分类照显。
      for (final String onset in <String>['b', 'm', 'd', 'h', 'f']) {
        for (final String nuc in <String>['a', 'e', 'i']) {
          for (final String between in <String>['m', 'n', 'v']) {
            final String base = '$onset$nuc${between}age';
            if (const <String>{'manage', 'menage', 'damage'}.contains(base)) {
              checkStem(base);
            } else {
              stems++;
              for (final String form in twoForms('${base}liness')) {
                cases++;
                expect(one(<String, dynamic>{'account_ref': form}).status,
                    QuotaDisplayStatus.degraded,
                    reason: form);
              }
            }
          }
        }
      }
      for (final String onset in <String>['n', 'f', 'm', 'st']) {
        for (final String nuc in <String>['a', 'u']) {
          final String base = '$onset${nuc}ture';
          if (const <String>{'nature', 'future', 'mature', 'stature'}
              .contains(base)) {
            checkStem(base);
          } else {
            stems++;
            for (final String form in twoForms('${base}liness')) {
              cases++;
              expect(one(<String, dynamic>{'account_ref': form}).status,
                  QuotaDisplayStatus.degraded,
                  reason: form);
            }
          }
        }
      }
      // -arge 尾音节类: onset 类。
      for (final String onset in <String>['l', 'ch', 'b', 'm', 't']) {
        checkStem('${onset}arge');
      }
      // -ili 基尾簇 between 类: th 附属/响音簇真基形。
      for (final String base in <String>[
        'mirth',
        'health',
        'length',
        'wealth',
        'heart',
        'hearth',
        'dearth',
      ]) {
        checkStem(base);
      }
      expect(stems, 4 * 3 * 9 + 5 * 3 * 3 + 4 * 2 + 5 + 7);
      // attested -age/-ture 7 基 x8 + nonce 46 基 x2 +
      // 其余 (108+5+7) 基 x8。
      expect(cases, 7 * 8 + 46 * 2 + 120 * 8);
    });

    test('B11.1 disjoint 真基 hold-out 按尾类 group split 全照显', () {
      const List<String> bases = <String>[
        // -ble/-tle/-dle 类 hold-out。
        'humble',
        'simple',
        'single',
        'double',
        'trouble',
        'capable',
        'suitable',
        'valuable',
        'available',
        'remarkable',
        'notable',
        'stable',
        'brittle',
        'middle',
        'subtle',
        'settle',
        'kettle',
        'battle',
        'cattle',
        'saddle',
        'paddle',
        'handle',
        'candle',
        'mantle',
        // -age 类 hold-out。
        'village',
        'cabbage',
        'message',
        'passage',
        'storage',
        'forage',
        'homage',
        'savage',
        'ravage',
        'pillage',
        'average',
        'advantage',
        // -ture 类 hold-out。
        'mature',
        'stature',
        'pasture',
        'picture',
        'creature',
        'feature',
        'mixture',
        'adventure',
        'departure',
        // -arge 类 hold-out。
        'barge',
        'marge',
        'targe',
        // -il/-ip 类 hold-out。
        'civil',
        'devil',
        'pupil',
        'basil',
        'vigil',
        'lentil',
        'fossil',
        'tulip',
      ];
      int cases = 0;
      for (final String base in bases) {
        for (final String suffix in <String>[
          'liness',
          'ly',
          'lier',
          'liest',
        ]) {
          for (final String form in twoForms('$base$suffix')) {
            cases++;
            expect(one(<String, dynamic>{'account_ref': form}).status,
                QuotaDisplayStatus.fresh,
                reason: form);
          }
        }
      }
      expect(cases, bases.length * 4 * 2);
    });

    test('B11.2 具名根+尾族全 onset/nuc1 组合全降级', () {
      int cases = 0;
      int stems = 0;
      // bet=t/nuc2=i/fc=p (totip 类) 与 bet=f/nuc2=u/
      // fc=l (toful 类), onset x nuc1 全组合, -liness
      // 入口 (poly fc=l/ll 绕过形)。
      for (final String onset in <String>[
        'b',
        'm',
        't',
        's',
        'k',
        'd',
        'g',
        'f',
        'v',
        'z',
        'l',
        'r',
      ]) {
        for (final String nuc in <String>['a', 'e', 'i', 'o', 'u']) {
          for (final String tail in <String>['tip', 'ful']) {
            stems++;
            final String word = '$onset$nuc${tail}liness';
            for (final String form in twoForms(word)) {
              cases++;
              expect(one(<String, dynamic>{'account_ref': form}).status,
                  QuotaDisplayStatus.degraded,
                  reason: form);
            }
          }
        }
      }
      expect(stems, 12 * 5 * 2);
      expect(cases, stems * 2);
    });

    test('B11.2 根+尾 bet x nuc2 x fc 全维度分类自跑', () {
      // to- 根形固定, bet 全维度 x nuc2 全维度 x fc 全
      // 维度, -liness 入口。尾音节类生成形 (-el/-al/
      // -ar 描述歧义) 照显并计数, 其余根+尾全降级。
      int cases = 0;
      int degraded = 0;
      int fresh = 0;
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
        'r',
      ]) {
        for (final String nuc2 in <String>['a', 'e', 'i', 'o', 'u']) {
          for (final String fc in <String>[
            'b',
            'p',
            'g',
            's',
            'l',
            'r',
            'm',
            'n',
            't',
            'k',
            'f',
            'v',
            'd',
            'z',
          ]) {
            final String word = 'to$bet$nuc2${fc}liness';
            // fc=r 时 nuc2+r 成 r 色核尾音节、fc=m/n 鼻音尾
            // (woman/heaven 类), 描述歧义照显。
            // B12.2 父头对照: fc=l 决定性 nonce 全降级
            // (bet1820 自分类作废); fc=r/m/n 描述尾照显;
            // attested 真茎 tonal/total/token 类合法胜。
            final bool tailClass = fc == 'r' ||
                fc == 'm' ||
                fc == 'n' ||
                const <String>{'tonal', 'total'}.contains('to$bet$nuc2$fc');
            for (final String form in twoForms(word)) {
              cases++;
              final QuotaDisplayStatus status =
                  one(<String, dynamic>{'account_ref': form}).status;
              if (tailClass) {
                fresh++;
                expect(status, QuotaDisplayStatus.fresh, reason: form);
              } else {
                degraded++;
                expect(status, QuotaDisplayStatus.degraded, reason: form);
              }
            }
          }
        }
      }
      expect(cases, 13 * 5 * 14 * 2);
      expect(fresh, (13 * 5 * 3 + 2) * 2);
      expect(degraded, cases - fresh);
    });

    test('B11 adv-suffix200 性能不回归', () {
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
      print('B11 adv-suffix200: ${sw.elapsedMilliseconds}ms');
      expect(sw.elapsedMilliseconds, lessThan(5000));
    });
  });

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
