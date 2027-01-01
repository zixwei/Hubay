part of 'quota_display_test.dart';

// ignore_for_file: unused_element, unused_local_variable

void _registerQuotaDisplayTestMatrix1Part2(DateTime now,
  Map<String, dynamic> Function(Map<String, dynamic>) snap,
  QuotaSnapshotView Function(Map<String, dynamic>) one,) {
  group('wuse #331 attempt6 FAIL 返修矩阵 B7', () {
    // B-TEST 生成维度: B7.1 尾簇族 (th/ph/x/ld/st/ss/cs/
    // 双写/tch/nch/gh/xt/sm/mb/mn/rb/rf/lb/复数-s) x 主体
    // 4 x 语法 3 + 中段簇族 + novel hold-out; B7.2 i 核 x
    // 后缀 (ness/less/ly/ful/ed/er/est) x 语法生成 +
    // novel i 核 hold-out + 描述派生基线零误拦。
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

    test('B7.1 清单 13 词族 14 形 x 主体 4 x 语法 3 全照显', () {
      const List<String> words = <String>[
        'growth',
        'warmth',
        'world',
        'worlds',
        'sphinx',
        'angst',
        'triumph',
        'nymph',
        'glyph',
        'lymph',
        'lynx',
        'pharynx',
        'larynx',
        'asthma',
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
      expect(cases, words.length * subjects.length * 3);
    });

    test('B7.1 尾簇族描述词 x 主体 x 语法零误拦', () {
      const List<String> words = <String>[
        // th/ph/x/ld/st 生成尾
        'breadth', 'health', 'wealth', 'stealth', 'length',
        'strength', 'month', 'cloth', 'fifth', 'twelfth',
        'sixth', 'eighth', 'morph', 'onyx', 'field', 'build',
        'child', 'wild', 'cold', 'gold', 'hold', 'fold',
        'amongst', 'whilst', 'midst', 'film', 'prompt',
        'instinct',
        // ss/cs/双写/tch/nch/gh/xt/sm/mb/mn/rb/rf/lb 回归族
        'access', 'business', 'metrics', 'physics', 'staff',
        'full', 'jazz', 'watch', 'lunch', 'high', 'context',
        'mechanism', 'climb', 'autumn', 'suburb', 'surf',
        'bulb',
        // 复数 -s 生成族 (含双附属 th+s)
        'strengths', 'lengths', 'months', 'cloths', 'fifths',
        'twelfths', 'sixths', 'eighths', 'warmths', 'worlds',
        'fields', 'words', 'hands', 'accounts', 'exempts',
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
      expect(cases, words.length * subjects.length * 3);
    });

    test('B7.1 中段簇分割族 x 主体 x 语法零误拦', () {
      const List<String> words = <String>[
        'asthma',
        'isthmus',
        'chestnut',
        'wrestle',
        'whistle',
        'castle',
        'bristle',
        'hustle',
        'nestle',
        'often',
        'listen',
        'christmas',
        'postman',
        'atmosphere',
        'sclerosis',
        'splash',
        'spring',
        'string',
        'squash',
        'thrill',
        'shrink',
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
      expect(cases, words.length * subjects.length * 3);
    });

    test('B7.2 清单 9 例全降级', () {
      const List<String> values = <String>[
        'token hoolsiness',
        'password hoolsiness',
        'secret is hoolsiness',
        'token hoolsiless',
        'token flurbiness',
        'token torabiness',
        'token hoolsily',
        'token hoolsiful',
        'token hoolsied',
      ];
      for (final String value in values) {
        for (final String field in <String>[
          'account_ref',
          'source',
          'unit',
        ]) {
          expect(one(<String, dynamic>{field: value}).status,
              QuotaDisplayStatus.degraded,
              reason: '$field $value');
        }
      }
    });

    test('B7.2 i 核 x 后缀 x 语法生成式全降级', () {
      const List<String> cores = <String>[
        'hoolsi',
        'flurbi',
        'torabi',
        // novel i 核 hold-out (同族生成核)
        'blorbi',
        'snarpi',
        'zorabi',
        'velosi',
        'quilmi',
        'torami',
        'zoragi',
      ];
      const List<String> suffixes = <String>[
        'ness',
        'less',
        'ly',
        'ful',
        'ed',
        'er',
        'est',
      ];
      int cases = 0;
      for (final String core in cores) {
        for (final String suffix in suffixes) {
          final String value = '$core$suffix';
          for (final String form in <String>[
            'token $value',
            'secret is $value',
            'password-$value',
            'secret$value',
          ]) {
            cases++;
            expect(one(<String, dynamic>{'account_ref': form}).status,
                QuotaDisplayStatus.degraded,
                reason: form);
          }
        }
      }
      // y 拼写派生形同族
      for (final String form in <String>[
        'token hoolsyness',
        'token torabyness',
        'token flurbyness',
        'secret is hoolsyless',
      ]) {
        cases++;
        expect(one(<String, dynamic>{'account_ref': form}).status,
            QuotaDisplayStatus.degraded,
            reason: form);
      }
      expect(cases, cores.length * suffixes.length * 4 + 4);
    });

    test('B7 描述派生基线 x 主体 x 语法零误拦', () {
      const List<String> words = <String>[
        'happiness',
        'business',
        'readiness',
        'loneliness',
        'loveliness',
        'friendliness',
        'emptiness',
        'dirtiness',
        'healthiness',
        'curviness',
        'craziness',
        'smokiness',
        'fishiness',
        'angriness',
        'hungriness',
        'worthiness',
        'flashiness',
        'accompanied',
        'verified',
        'identified',
        'classified',
        'simplified',
        'beautiful',
        'merciful',
        'plentiful',
        'fanciful',
        'bountiful',
        'happily',
        'busily',
        'readily',
        'easily',
        'heavily',
        'lonelily',
        'emptily',
        'dirtily',
        'healthily',
        'hungrily',
        'worthily',
        'fitness',
        'darkness',
        'endless',
        'wireless',
        'seamless',
        'endlessness',
        'required',
        'expired',
        'missing',
        'authorized',
        'degraded',
        'exhausted',
        'monthly',
        'weekly',
        'daily',
        'witness',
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
      expect(cases, words.length * subjects.length * 3);
    });

    test('B7 性能: 200 行现实规模解析不回归', () {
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
      print('B7 perf 200 rows: ${sw.elapsedMilliseconds}ms');
      expect(sw.elapsedMilliseconds, lessThan(5000));
    });
  });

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

    test('B8.1 全尾类 y 词干合法派生 67 词 x 主体 4 x 语法 3 全照显', () {
      const List<String> words = <String>[
        'cheesiness',
        'cheesier',
        'cheesiest',
        'cheesily',
        'drowsiness',
        'drowsily',
        'drowsier',
        'drowsiest',
        'clumsiness',
        'clumsily',
        'clumsier',
        'clumsiest',
        'flimsiness',
        'flimsily',
        'flimsier',
        'flimsiest',
        'quirkiness',
        'quirkily',
        'quirkier',
        'quirkiest',
        'crispiness',
        'crispily',
        'crispier',
        'crispiest',
        'sturdiness',
        'sturdily',
        'sturdier',
        'sturdiest',
        'cloudiness',
        'cloudily',
        'cloudier',
        'cloudiest',
        'bounciness',
        'bouncily',
        'bouncier',
        'bounciest',
        'flounciness',
        'flouncily',
        'priceiness',
        'pricier',
        'priciest',
        'spiceiness',
        'spicily',
        'screwiness',
        'screwily',
        'screwier',
        'screwiest',
        'scurviness',
        'scurvily',
        'stodginess',
        'stodgily',
        'foaminess',
        'loaminess',
        'storminess',
        'stormily',
        'sparkiness',
        'sparkily',
        'booziness',
        'wooziness',
        'mousiness',
        'lousiness',
        'snooziness',
        'frowsiness',
        'whimsiness',
        'dropsiness',
        'squirmyness',
        'squirmily',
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
        // source/unit 字段同口径照显。
        for (final String field in <String>['source', 'unit']) {
          cases++;
          expect(one(<String, dynamic>{field: 'password $word'}).status,
              QuotaDisplayStatus.fresh,
              reason: '$field password $word');
        }
      }
      expect(words.length, 67);
      expect(cases, words.length * (subjects.length * 3 + 2));
    });

    test('B8.1 ed/est 假核族 9 词 x 主体 4 x 语法 3 全照显', () {
      const List<String> words = <String>[
        'shred',
        'hundred',
        'kindred',
        'sacred',
        'hatred',
        'sacredness',
        'northwest',
        'southwest',
        'midwest',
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
        for (final String field in <String>['source', 'unit']) {
          cases++;
          expect(one(<String, dynamic>{field: 'password $word'}).status,
              QuotaDisplayStatus.fresh,
              reason: '$field password $word');
        }
      }
      expect(cases, words.length * (subjects.length * 3 + 2));
    });

    test('B8.2 短 i 核 12 x 后缀 8 x 语法 4 全降级', () {
      const List<String> cores = <String>[
        'zorbi',
        'zorpi',
        'zorgi',
        'zorki',
        'zorvi',
        'zorzi',
        'zorci',
        'zordi',
        'zormi',
        'zorsi',
        'torbi',
        'velbi',
      ];
      int cases = 0;
      for (final String core in cores) {
        // 直绑同核降级 (直绑/后缀判定一致)。
        for (final String form in boundForms(core)) {
          cases++;
          expect(one(<String, dynamic>{'account_ref': form}).status,
              QuotaDisplayStatus.degraded,
              reason: form);
        }
        for (final String suffix in suffixes) {
          for (final String form in boundForms('$core$suffix')) {
            cases++;
            expect(one(<String, dynamic>{'account_ref': form}).status,
                QuotaDisplayStatus.degraded,
                reason: form);
          }
        }
      }
      expect(cases, cores.length * (1 + suffixes.length) * 4);
    });

    test('B8.2 例外滥用核 12 x 后缀 8 x 语法 4 全降级', () {
      const List<String> cores = <String>[
        'zorabli',
        'zorafli',
        'zorabri',
        'zorabbi',
        'zoraibi',
        'zoraubi',
        'zoraiti',
        'zorashi',
        'zorathi',
        'flubbri',
        'snarpli',
        'torabli',
      ];
      int cases = 0;
      for (final String core in cores) {
        for (final String form in boundForms(core)) {
          cases++;
          expect(one(<String, dynamic>{'account_ref': form}).status,
              QuotaDisplayStatus.degraded,
              reason: form);
        }
        for (final String suffix in suffixes) {
          for (final String form in boundForms('$core$suffix')) {
            cases++;
            expect(one(<String, dynamic>{'account_ref': form}).status,
                QuotaDisplayStatus.degraded,
                reason: form);
          }
        }
      }
      expect(cases, cores.length * (1 + suffixes.length) * 4);
    });

    test('B8.2 复数链 6 值 x 语法 4 + y 拼写短核 x 后缀 8 全降级', () {
      const List<String> plurals = <String>[
        'hoolsinesses',
        'hoolsilesses',
        'hoolsilies',
        'hoolsies',
        'flurbinesses',
        'torabinesses',
      ];
      int cases = 0;
      for (final String word in plurals) {
        for (final String form in boundForms(word)) {
          cases++;
          expect(one(<String, dynamic>{'account_ref': form}).status,
              QuotaDisplayStatus.degraded,
              reason: form);
        }
      }
      // y 拼写短核: zorby/zorpy + 后缀 (ness/less/ly/ful/
      // ed/er/est/ing) 与 i 拼写同判。
      for (final String stem in <String>['zorby', 'zorpy']) {
        for (final String suffix in suffixes) {
          for (final String form in boundForms('$stem$suffix')) {
            cases++;
            expect(one(<String, dynamic>{'account_ref': form}).status,
                QuotaDisplayStatus.degraded,
                reason: form);
          }
        }
      }
      expect(cases, plurals.length * 4 + 2 * suffixes.length * 4);
    });

    test('B8.3 tz 尾族 12 词 + vl/zl onset 5 词全照显', () {
      const List<String> words = <String>[
        'waltz',
        'quartz',
        'blitz',
        'ritz',
        'spritz',
        'glitz',
        'chintz',
        'ersatz',
        'kibitz',
        'putz',
        'fritz',
        'schmaltz',
        'vlog',
        'vlogger',
        'vlogs',
        'vlogging',
        'zloty',
        'waltzes',
        'quartzes',
        'blitzes',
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
        for (final String field in <String>['source', 'unit']) {
          cases++;
          expect(one(<String, dynamic>{field: 'password $word'}).status,
              QuotaDisplayStatus.fresh,
              reason: '$field password $word');
        }
      }
      expect(cases, words.length * (subjects.length * 3 + 2));
    });

    test('B8.3 ization 粘连残留 4 值含 source/unit 全降级', () {
      const List<String> values = <String>[
        'passwordizationjtdupmne',
        'passwordisationjtdupmne',
        'tokenizationjtdupmne',
        'secretizationjtdupmne',
        'passwordlessjtdupmne',
      ];
      int cases = 0;
      for (final String value in values) {
        for (final String field in <String>[
          'account_ref',
          'source',
          'unit',
        ]) {
          cases++;
          expect(one(<String, dynamic>{field: value}).status,
              QuotaDisplayStatus.degraded,
              reason: '$field $value');
        }
      }
      // 无残留描述粘连照显。
      for (final String value in <String>[
        'passwordless',
        'tokenless',
        'secretive',
        'passwordization',
        'tokenization',
        'secretization',
      ]) {
        cases++;
        expect(one(<String, dynamic>{'account_ref': value}).status,
            QuotaDisplayStatus.fresh,
            reason: value);
      }
      expect(cases, values.length * 3 + 6);
    });

    test('B8 novel hold-out: 新根新尾不透明兄弟降级, 合法兄弟照显', () {
      // 新根 (hool/flur/blor/snar/vel/quil/tor) x 新尾
      // (bi/pi/mi/ti/ki/fi/si) 后缀形降级。
      const List<String> nonceCores = <String>[
        'hoolbi',
        'hoolpi',
        'hoolmi',
        'hoolti',
        'hoolki',
        'hoolfi',
        'flurpi',
        'flurmi',
        'flursi',
        'blorpi',
        'blormi',
        'blorsi',
        'snarbi',
        'snarmi',
        'snarsi',
        'velpi',
        'velmi',
        'velsi',
        'velti',
        'velki',
        'velfi',
        'quilbi',
        'quilpi',
        'quilsi',
        'quilki',
        'quilfi',
        'torpi',
        'tormi',
        'torsi',
        'velgi',
        'quilgi',
        'hoolgi',
        'veldi',
        'quildi',
        'hooldi',
        'velchi',
        'quilchi',
        'hoolchi',
      ];
      int cases = 0;
      for (final String core in nonceCores) {
        for (final String suffix in <String>['ness', 'ly', 'ing']) {
          for (final String form in boundForms('$core$suffix')) {
            cases++;
            expect(one(<String, dynamic>{'account_ref': form}).status,
                QuotaDisplayStatus.degraded,
                reason: form);
          }
        }
      }
      // 多音节新尾兄弟 (toral/toran/toraf/torar/torapl/
      // torall/toratr/torans 类) 后缀形降级。
      const List<String> polyNonce = <String>[
        'toraliness',
        'toraniness',
        'torafiness',
        'torariness',
        'torapliness',
        'toralliness',
        'toratriness',
        'toransiness',
        'velaliness',
        'velaniness',
        'velafiness',
        'velariness',
        'quilaliness',
        'quilaniness',
        'quilafiness',
        'quilariness',
        'torasiness',
        'toresiness',
        'toroginess',
        'toroniness',
        'torifiness',
        'tororiness',
        'toripliness',
        'torembliness',
        'torulliness',
        'toretriness',
        'torensiness',
        'toritiness',
        'toraciness',
        'torenciness',
        'veleminess',
        'toreminess',
        'veloginess',
        'velifiness',
        'veloriness',
      ];
      for (final String word in polyNonce) {
        for (final String form in boundForms(word)) {
          cases++;
          expect(one(<String, dynamic>{'account_ref': form}).status,
              QuotaDisplayStatus.degraded,
              reason: form);
        }
      }
      // 合法兄弟 (l 簇/b/p 尾组合/多音节尾元音生成形)
      // 派生形照显。
      const List<String> legal = <String>[
        'bulbiness',
        'filminess',
        'helminess',
        'falsiness',
        'pulsiness',
        'saltiness',
        'milkiness',
        'folkiness',
        'wolfiness',
        'selfiness',
        'herbiness',
        'curbiness',
        'verbiness',
        'garbiness',
        'barbiness',
        'carbiness',
        'orbiness',
        'blurbiness',
        'sharpiness',
        'carpiness',
        'harpiness',
        'tarpiness',
        'warpiness',
        'corpiness',
        'burpiness',
        'slurpiness',
        'chirpiness',
        'twirpiness',
        'storminess',
        'sparkiness',
        'quirkiness',
        'sturdiness',
        'scurviness',
        'squirmyness',
        'familiness',
        'enemyness',
        'academyness',
        'anatomyness',
        'economyness',
        'astronomyness',
        'origaminess',
        'salaminess',
        'tsunaminess',
        'biologyness',
        'strategyness',
        'energyness',
        'allergyness',
        'jealousyness',
        'courtesyness',
        'fantasyness',
        'legacyness',
        'agencyness',
        'sympathyness',
        'qualityness',
        'identityness',
        'activityness',
        'assemblyness',
        'awfullyness',
        'multiplyness',
        'libraryness',
        'poetryness',
        'industryness',
        'describeness',
        'absorbness',
        'disturbness',
        'suburbness',
        'loneliness',
        'loveliness',
        'accompanied',
        'verified',
        'identified',
        'classified',
        'simplified',
        'bulginess',
        'childiness',
        'wildiness',
        'fieldiness',
        'anomalyness',
        'monopolyness',
        'melancholyness',
        'accuracyness',
        'heresyness',
        'ironyness',
        'knowledginess',
        'currencyness',
        'frequencyness',
        'emergencyness',
        'urgencyness',
        'diplomacyness',
        'privacyness',
        'delicacyness',
        'intimacyness',
      ];
      for (final String word in legal) {
        for (final String subject in subjects) {
          for (final String form in forms(subject, word)) {
            cases++;
            expect(one(<String, dynamic>{'account_ref': form}).status,
                QuotaDisplayStatus.fresh,
                reason: form);
          }
        }
      }
      expect(
          cases,
          nonceCores.length * 3 * 4 +
              polyNonce.length * 4 +
              legal.length * subjects.length * 3);
    });

  });
}
