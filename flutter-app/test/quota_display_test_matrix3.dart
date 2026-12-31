part of 'quota_display_test.dart';

// move-only 拆分: B13-B17 矩阵/widget (原文件 3592-4515 行逐字搬移)。
void _registerQuotaMatrix3Groups(
  DateTime now,
  Map<String, dynamic> Function(Map<String, dynamic>) snap,
  QuotaSnapshotView Function(Map<String, dynamic>) one,
) {
  group('wuse #331 attempt12 矩阵 B13', () {
    List<String> twoForms(String word) => <String>[
          'password $word',
          'password-$word',
        ];

    test('B13.1 元音首网格未 attested 逃逸 0 attested 真基照显', () {
      final Set<String> lemmas = quotaAttestedLemmas();
      int cases = 0;
      int fresh = 0;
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
          'r',
          'z',
          'h',
          'w',
          'y',
          'j',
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
            ]) {
              final String stem = '$nuc1$bet$nuc2$fc';
              cases++;
              final QuotaDisplayStatus status = one(<String, dynamic>{
                'account_ref': 'password ${stem}liness'
              }).status;
              if (status == QuotaDisplayStatus.fresh) {
                fresh++;
                // 逐例 attested 核: 茎本身词条或规则派生
                // (-y 形 elegy/ology/edify/unify) 才许照显。
                expect(lemmas.contains(stem) || lemmas.contains('${stem}y'),
                    isTrue,
                    reason: stem);
              } else {
                expect(status, QuotaDisplayStatus.degraded, reason: stem);
              }
            }
          }
        }
      }
      expect(cases, 5 * 18 * 5 * 13);
      expect(fresh, 108);
      // 元音首 attested 真基派生照显, nonce 降级。
      for (final String base in <String>[
        'abode',
        'olive',
        'agile',
        'evil',
        'idol',
        'atom',
        'oven',
        'igloo',
      ]) {
        for (final String form in twoForms('${base}liness')) {
          expect(one(<String, dynamic>{'account_ref': form}).status,
              QuotaDisplayStatus.fresh,
              reason: form);
        }
      }
      for (final String word in <String>[
        'abodliness',
        'egobili',
        'abodlier',
        'egoblier',
        'awabliness',
      ]) {
        expect(one(<String, dynamic>{'account_ref': 'password $word'}).status,
            QuotaDisplayStatus.degraded,
            reason: word);
      }
    });

    test('B13.2 静音 e 短基全尾类网格 attested 照显 nonce 降级', () {
      final Set<String> lemmas = quotaAttestedLemmas();
      int cases = 0;
      int fresh = 0;
      int lemmaBases = 0;
      for (final String onset in <String>[
        'b',
        'c',
        'd',
        'f',
        'g',
        'h',
        'j',
        'k',
        'l',
        'm',
        'n',
        'p',
        'r',
        's',
        't',
        'v',
        'w',
        'z',
      ]) {
        for (final String nuc in <String>['a', 'e', 'i', 'o', 'u']) {
          for (final String tail in <String>[
            'b',
            'c',
            'd',
            'f',
            'g',
            'k',
            'l',
            'm',
            'n',
            'p',
            'r',
            's',
            't',
            'v',
            'z',
          ]) {
            final String base = '$onset$nuc${tail}e';
            final bool isLemma = lemmas.contains(base);
            if (isLemma) lemmaBases++;
            for (final String suffix in <String>[
              'liness',
              'ly',
              'lier',
              'liest',
            ]) {
              cases++;
              final QuotaDisplayStatus status =
                  one(<String, dynamic>{'account_ref': 'password $base$suffix'})
                      .status;
              if (isLemma) {
                fresh++;
                expect(status, QuotaDisplayStatus.fresh,
                    reason: '$base$suffix');
              } else if (status == QuotaDisplayStatus.fresh) {
                fresh++;
              }
            }
          }
        }
      }
      expect(cases, 18 * 5 * 15 * 4);
      // attested 静音 e 基全照显; fresh 总数 exact count
      // 含 -ly 直形描述歧义 (nonce -ly 形父头同照显)。
      expect(lemmaBases, 325);
      expect(fresh, 2382);
      for (final String base in <String>[
        'bake',
        'bike',
        'bone',
        'care',
        'cake',
        'case',
        'cave',
        'code',
        'cone',
        'cope',
        'core',
        'crime',
        'cube',
        'grace',
        'place',
        'price',
        'spice',
        'voice',
        'choice',
        'hate',
        'dare',
        'tone',
        'zone',
      ]) {
        for (final String suffix in <String>[
          'liness',
          'ly',
          'lier',
          'liest',
        ]) {
          for (final String form in twoForms('$base$suffix')) {
            expect(one(<String, dynamic>{'account_ref': form}).status,
                QuotaDisplayStatus.fresh,
                reason: form);
          }
        }
      }
      // 名词茎派生保持降级 (velar r 尾描述歧义已知限制)。
      for (final String word in <String>['brillliness', 'terasliness']) {
        expect(one(<String, dynamic>{'account_ref': 'password $word'}).status,
            QuotaDisplayStatus.degraded,
            reason: word);
      }
    });

    test('B13 th 网格逐例分类 fresh 逐例 attested 核', () {
      final Set<String> lemmas = quotaAttestedLemmas();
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
        'g',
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
            'dth',
          ]) {
            final String base = '$onset$nuc$cluster';
            final String word = '${base}ili';
            cases++;
            final QuotaDisplayStatus status =
                one(<String, dynamic>{'account_ref': 'password $word'}).status;
            if (status == QuotaDisplayStatus.fresh) {
              fresh++;
              expect(lemmas.contains(base), isTrue, reason: word);
            } else {
              expect(status, QuotaDisplayStatus.degraded, reason: word);
            }
          }
        }
      }
      expect(cases, 12 * 5 * 10);
      expect(fresh, 9);
    });
  });

  group('wuse #331 attempt13 矩阵 B14', () {
    test('B14.1 glide+between 网格未 attested 逃逸 0 真基照显', () {
      final Set<String> lemmas = quotaAttestedLemmas();
      int cases = 0;
      int fresh = 0;
      for (final String glide in <String>['aw', 'ay', 'ew', 'ey', 'ow', 'oy']) {
        for (final String bet in <String>[
          '',
          'b',
          'c',
          'd',
          'f',
          'g',
          'h',
          'j',
          'k',
          'l',
          'm',
          'n',
          'p',
          'q',
          'r',
          's',
          't',
          'v',
          'w',
          'x',
          'y',
          'z',
          'th',
          'ch',
          'sh',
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
              'h',
            ]) {
              final String stem = '$glide$bet$nuc2$fc';
              for (final String suffix in <String>['liness', 'iliness']) {
                cases++;
                final QuotaDisplayStatus status = one(<String, dynamic>{
                  'account_ref': 'password $stem$suffix'
                }).status;
                if (status == QuotaDisplayStatus.fresh) {
                  fresh++;
                  expect(
                      lemmas.contains(stem) ||
                          lemmas.contains('${stem}y') ||
                          lemmas.contains('${stem}i'),
                      isTrue,
                      reason: '$stem$suffix');
                } else {
                  expect(status, QuotaDisplayStatus.degraded,
                      reason: '$stem$suffix');
                }
              }
            }
          }
        }
      }
      expect(cases, 6 * 25 * 5 * 15 * 2);
      // 14 attested glide 真基 x2 形 (awed/awol/awful/awned/
      // ayah/ayin/ewer/eyas/eyes/eyed/eyrir/owlet/owner/owned)。
      expect(fresh, 28);
      for (final String word in <String>[
        'awbabliness',
        'awthabliness',
        'awbabiliness',
        'awabliness',
      ]) {
        expect(one(<String, dynamic>{'account_ref': 'password $word'}).status,
            QuotaDisplayStatus.degraded,
            reason: word);
      }
    });

    test('B14.2 len3 候选族不洗白 len>=4 基保持照显', () {
      final Set<String> lemmas = quotaAttestedLemmas();
      // il 基 len3 CVC 全词条基生成式 exact count。
      int ilCases = 0;
      int ilFresh = 0;
      for (final String w in lemmas.where((String w) =>
          w.length == 3 &&
          !'aeiou'.contains(w[0]) &&
          'aeiou'.contains(w[1]) &&
          !'aeiou'.contains(w[2]))) {
        ilCases++;
        if (one(<String, dynamic>{'account_ref': 'password ${w}iliness'})
                .status ==
            QuotaDisplayStatus.fresh) {
          ilFresh++;
        }
      }
      expect(ilCases, 546);
      // B15.1 len4 base+i 候选闸后 34->10 (洗白族降级)。
      expect(ilFresh, 10);
      // stripL len3 元音尾全词条基生成式 exact count,
      // fresh 逐例茎/派生词条核 (len3 基不再洗白)。
      int stripCases = 0;
      int stripFresh = 0;
      for (final String w in lemmas
          .where((String w) => w.length == 3 && 'aiou'.contains(w[2]))) {
        stripCases++;
        final String stem = '${w}l';
        if (one(<String, dynamic>{'account_ref': 'password ${stem}liness'})
                .status ==
            QuotaDisplayStatus.fresh) {
          stripFresh++;
          expect(
              lemmas.contains(stem) ||
                  lemmas.contains('${stem}y') ||
                  lemmas.contains(w),
              isTrue,
              reason: stem);
        }
      }
      expect(stripCases, 170);
      expect(stripFresh, 47);
      for (final String word in <String>[
        'beliliness',
        'mililiness',
        'aballiness',
        'okalliness',
      ]) {
        expect(one(<String, dynamic>{'account_ref': 'password $word'}).status,
            QuotaDisplayStatus.degraded,
            reason: word);
      }
      for (final String word in <String>['heartiliness', 'tulipliness']) {
        expect(one(<String, dynamic>{'account_ref': 'password $word'}).status,
            QuotaDisplayStatus.fresh,
            reason: word);
      }
    });

    test('B14.3 p 尾 len4 真基照显 p nonce 网格逃逸 0', () {
      final Set<String> lemmas = quotaAttestedLemmas();
      for (final String word in <String>[
        'gaapliness',
        'nadpliness',
        'vampliness',
        'gaaplier',
        'nadplier',
        'frogliness',
      ]) {
        expect(one(<String, dynamic>{'account_ref': 'password $word'}).status,
            QuotaDisplayStatus.fresh,
            reason: word);
      }
      int cases = 0;
      int fresh = 0;
      for (final String onset in <String>[
        'b',
        'd',
        'g',
        'k',
        'l',
        'm',
        'n',
        'r',
        's',
        't',
        'v',
        'z',
        '',
      ]) {
        for (final String nuc in <String>['a', 'e', 'i', 'o', 'u']) {
          for (final String mid in <String>[
            'b',
            'd',
            'g',
            'k',
            'l',
            'm',
            'n',
            'r',
            's',
            't',
            'v',
            'z',
          ]) {
            for (final String nuc2 in <String>['a', 'e', 'i', 'o', 'u']) {
              final String stem = '$onset$nuc$mid${nuc2}p';
              cases++;
              if (one(<String, dynamic>{
                    'account_ref': 'password ${stem}liness'
                  }).status ==
                  QuotaDisplayStatus.fresh) {
                fresh++;
                expect(lemmas.contains(stem), isTrue, reason: stem);
              }
            }
          }
        }
      }
      expect(cases, 13 * 5 * 12 * 5);
      expect(fresh, 14);
      expect(
          one(<String, dynamic>{'account_ref': 'password zorapliness'}).status,
          QuotaDisplayStatus.degraded);
    });
  });

  group('wuse #331 attempt14 矩阵 B15', () {
    // B15.1+B16.1 候选路径断言: il 茎 fresh 须有
    // admissible 候选 (茎本身/stem+y/stem+i/
    // stem[:-1] len>=5); len4 base+i 与 ilbase
    // (stem[:-2])/i2y 单独不洗白。
    bool admissible(String stem, Set<String> lemmas) {
      final List<String> cands = <String>[
        stem,
        '${stem}y',
        '${stem}i',
        if (stem.length - 1 >= 5) stem.substring(0, stem.length - 1),
      ];
      return cands.any(lemmas.contains);
    }

    test('B15.1 decisive il 网格 len4 base+i 不洗白 exact count', () {
      final Set<String> lemmas = quotaAttestedLemmas();
      int cases = 0;
      int fresh = 0;
      int familyCases = 0;
      int familyFresh = 0;
      for (final String onset in <String>[
        'b', 'd', 'f', 'g', 'h', 'k', 'l', 'm', 'n', 'p', 'r', 's',
        't', 'v', 'z', 'br', 'cr', 'dr', 'fr', 'gr', 'pr', 'tr',
        'bl', 'cl', 'fl', 'gl', 'pl', 'st', 'sp', 'sk', 'th', 'ch',
        'sh', '',
      ]) {
        for (final String nuc in <String>['a', 'e', 'i', 'o', 'u']) {
          for (final String bet in <String>[
            'b', 'd', 'f', 'g', 'h', 'k', 'l', 'm', 'n', 'p', 'r',
            's', 't', 'v', 'x', 'y', 'z', 'th', 'ch', 'sh',
          ]) {
            final String stem = '$onset$nuc$bet' 'il';
            final String cand = stem.substring(0, stem.length - 1);
            final bool family =
                cand.length == 4 && lemmas.contains(cand);
            for (final String suffix in <String>[
              'liness',
              'iliness',
              'lier',
            ]) {
              cases++;
              if (family) familyCases++;
              final QuotaDisplayStatus status = one(<String, dynamic>{
                'account_ref': 'password $stem$suffix'
              }).status;
              if (status == QuotaDisplayStatus.fresh) {
                fresh++;
                if (family) {
                  familyFresh++;
                  // fresh 只能靠其他 admissible 候选
                  // (peril/zoril 茎本身词条), 不靠 len4 base+i。
                  expect(admissible(stem, lemmas), isTrue,
                      reason: '$stem$suffix via $cand');
                }
              } else {
                expect(status, QuotaDisplayStatus.degraded,
                    reason: '$stem$suffix');
              }
            }
          }
        }
      }
      expect(cases, 34 * 5 * 20 * 3);
      // B16.1 ilbase 移除后 485->323 (162 例 ilbase 洗白降级)。
      expect(fresh, 323);
      // 网格内 len4 base+i attested 族 44 茎 x3 形,
      // fresh 仅 peril/zoril 茎本身词条族。
      expect(familyCases, 44 * 3);
      expect(familyFresh, lessThan(familyCases));
      for (final String stem in <String>[
        'buyil',
        'taxil',
        'tipil',
        'kamil',
      ]) {
        for (final String suffix in <String>['liness', 'iliness', 'lier']) {
          expect(
              one(<String, dynamic>{
                'account_ref': 'password $stem$suffix'
              }).status,
              QuotaDisplayStatus.degraded,
              reason: '$stem$suffix');
        }
      }
      for (final String stem in <String>[
        'bodil',
        'heartil',
        'pupil',
        'nihil',
      ]) {
        expect(
            one(<String, dynamic>{'account_ref': 'password ${stem}iness'})
                .status,
            QuotaDisplayStatus.fresh,
            reason: stem);
      }
    });

    test('B15.1 i 尾真基 len4/len>=5 分界 exact count', () {
      final Set<String> lemmas = quotaAttestedLemmas();
      // len4 i 尾词条族: stem=w+l, fresh 须靠其他
      // admissible 候选, 不靠 w 本身。
      int cases4 = 0;
      int fresh4 = 0;
      for (final String w in lemmas
          .where((String w) => w.length == 4 && w.endsWith('i'))) {
        final String stem = '${w}l';
        for (final String suffix in <String>['liness', 'iliness']) {
          cases4++;
          if (one(<String, dynamic>{
                    'account_ref': 'password $stem$suffix'
                  }).status ==
              QuotaDisplayStatus.fresh) {
            fresh4++;
            // 决定性形 (单 onset+单核+单 between+il) fresh
            // 须靠 admissible 候选; 元音首/glide/簇 onset
            // 描述形 (antil/uglil 类) 非决定性不在此列。
            if (RegExp(r'^[^aeiou][aeiou][^aeiou]il$').hasMatch(stem)) {
              expect(admissible(stem, lemmas), isTrue,
                  reason: '$stem$suffix via $w');
            }
          }
        }
      }
      expect(cases4, 87 * 2);
      expect(fresh4, 23);
      // len>=5 i 尾真基族逐例 attested 核 (候选 w 本身),
      // exact count 锁定合法基线不误拦面。
      int cases5 = 0;
      int fresh5 = 0;
      for (final String w in lemmas
          .where((String w) => w.length >= 5 && w.endsWith('i'))) {
        final String stem = '${w}l';
        for (final String suffix in <String>['liness', 'iliness']) {
          cases5++;
          if (one(<String, dynamic>{
                    'account_ref': 'password $stem$suffix'
                  }).status ==
              QuotaDisplayStatus.fresh) {
            fresh5++;
            expect(lemmas.contains(w), isTrue, reason: '$stem$suffix');
          }
        }
      }
      expect(cases5, 401 * 2);
      // B16.1 ilbase 移除后 634->630 (lathil/lungil
      // iliness 解析 ilbase 独占, 规定降级)。
      expect(fresh5, 630);
      for (final String stem in <String>[
        'sushil',
        'lichil',
        'chilil',
        'pirogil',
        'okapil',
        'alibil',
      ]) {
        expect(
            one(<String, dynamic>{'account_ref': 'password ${stem}iness'})
                .status,
            QuotaDisplayStatus.fresh,
            reason: stem);
      }
    });
  });

  group('wuse #331 attempt15/16 矩阵 B16/B17', () {
    // B16.1/B-TEST-R15 候选路径六路作生成维度: 茎本身/
    // strip/stem+y/stem+i admissible, ilbase/i2y 不
    // admissible。决定性 il 网格 (簇首 str/spr/skr/thr/
    // chr/shr 与 th 基为留出新基, bet=y glide 与 bet=dg
    // 非决定性描述形不在此网格) 逐例断言: fresh 须有
    // admissible 路径 attested, ilbase-only 族全降级。
    test('B16.1 ilbase-only 族 exact count 全降级 合法基线照显', () {
      final Set<String> lemmas = quotaAttestedLemmas();
      int cases = 0;
      int fresh = 0;
      int ilbaseOnlyStems = 0;
      int ilbaseOnlyFresh = 0;
      int freshNoPath = 0;
      int nonDecisiveFresh = 0;
      int i2yStems = 0;
      for (final String onset in <String>[
        'b', 'd', 'f', 'g', 'h', 'k', 'l', 'm', 'n', 'p', 'r', 's',
        't', 'v', 'z', 'br', 'cr', 'dr', 'fr', 'gr', 'pr', 'tr',
        'bl', 'cl', 'fl', 'gl', 'pl', 'st', 'sp', 'sk', 'th', 'ch',
        'sh', 'str', 'spr', 'skr', 'thr', 'chr', 'shr', '',
      ]) {
        for (final String nuc in <String>['a', 'e', 'i', 'o', 'u']) {
          // B-TEST-R16 bet 全 grapheme 集: 单字母辅音全集
          // (含 c/j/q/w/y) + th/ch/sh/ph/gh/ck/ng/qu/wh/
          // kh/rh, 决定性 c/j/q/gh/kh 不再缺席 (y/wh/rh/
          // qu 非决定性形同网格分类披露)。
          for (final String bet in <String>[
            'b', 'c', 'd', 'f', 'g', 'h', 'j', 'k', 'l', 'm', 'n',
            'p', 'q', 'r', 's', 't', 'v', 'w', 'x', 'y', 'z', 'th',
            'ch', 'sh', 'ph', 'gh', 'ck', 'ng', 'qu', 'wh', 'kh',
            'rh',
          ]) {
            final String stem = '$onset$nuc$bet' 'il';
            final String base = stem.substring(0, stem.length - 2);
            // bet=w/y/wh/rh/qu 非决定性描述形 (glide/长核),
            // fresh 按已知限制分类计数披露, 不计逃逸;
            // 其余 bet (含 c/j/q/gh/kh) 决定性形 fresh
            // 只认 adm。
            final bool decisiveBet =
                !const <String>{'w', 'y', 'wh', 'rh', 'qu'}.contains(bet);
            final bool adm = lemmas.contains(stem) ||
                (stem.length - 1 >= 5 &&
                    lemmas
                        .contains(stem.substring(0, stem.length - 1))) ||
                lemmas.contains('${stem}y') ||
                lemmas.contains('${stem}i');
            final bool i2y = base.endsWith('i') &&
                lemmas
                    .contains('${base.substring(0, base.length - 1)}y');
            if (i2y) i2yStems++;
            // B-TEST-R16 ilbaseOnly 去 i2y 豁免: ilbase/i2y
            // 均不计 admissible, fresh 只认 adm。
            final bool ilbaseOnly =
                base.length >= 4 && lemmas.contains(base) && !adm;
            if (decisiveBet && ilbaseOnly) ilbaseOnlyStems++;
            for (final String suffix in <String>[
              'liness',
              'iliness',
              'lier',
            ]) {
              cases++;
              final QuotaDisplayStatus status = one(<String, dynamic>{
                'account_ref': 'password $stem$suffix'
              }).status;
              if (status == QuotaDisplayStatus.fresh) {
                fresh++;
                if (!decisiveBet) {
                  nonDecisiveFresh++;
                } else {
                  if (ilbaseOnly) ilbaseOnlyFresh++;
                  if (!adm) freshNoPath++;
                  expect(adm, isTrue, reason: '$stem$suffix');
                }
              }
            }
          }
        }
      }
      expect(cases, 40 * 5 * 32 * 3);
      // 决定性 bet fresh 97 (旧 92 + c/j/q/gh/kh 新
      // grapheme 5) 全 adm; 非决定性 bet (w/y/wh/rh/qu)
      // fresh 1759 描述形已知限制分类披露。
      expect(fresh, 1856);
      expect(nonDecisiveFresh, 1759);
      expect(ilbaseOnlyStems, 409);
      // 本网格 base 永不尾 i, i2y 恒 0 已明示; i2y 生成
      // 维度在下个 test (lemma 派生 + base 尾 i 网格)。
      expect(i2yStems, 0);
      expect(ilbaseOnlyFresh, 0);
      expect(freshNoPath, 0);
      // wuse 71 茎样本 (簇首族 + th 基族) 逐例降级。
      for (final String stem in <String>[
        'bathil', 'bethil', 'bothil', 'tethil', 'kithil', 'gothil',
        'mathil', 'methil', 'mothil', 'lothil', 'ruthil', 'pathil',
        'bragil', 'brigil', 'brithil', 'brothil', 'trapil', 'tripil',
        'trigil', 'trothil', 'truthil', 'gripil', 'grogil', 'prepil',
        'prigil', 'propil', 'dragil', 'dregil', 'dripil', 'dropil',
        'drugil', 'blogil', 'flagil', 'flogil', 'glugil', 'plugil',
        'skagil', 'skegil', 'thugil', 'chugil', 'shagil',
      ]) {
        for (final String suffix in <String>['liness', 'iliness']) {
          expect(
              one(<String, dynamic>{
                'account_ref': 'password $stem$suffix'
              }).status,
              QuotaDisplayStatus.degraded,
              reason: '$stem$suffix');
        }
      }
      // 合法基线逐例照显: stem+y (heartil/bodil/privil/
      // prosil/stonil/shakil), 茎本身 (pupil/nihil),
      // len>=5 strip (sushil/okapil/alibil)。
      for (final String stem in <String>[
        'heartil', 'bodil', 'privil', 'prosil', 'stonil', 'shakil',
        'pupil', 'nihil', 'sushil', 'okapil', 'alibil',
      ]) {
        expect(
            one(<String, dynamic>{'account_ref': 'password ${stem}iness'})
                .status,
            QuotaDisplayStatus.fresh,
            reason: stem);
      }
    });

    // B-TEST-R16 i2y 路径作生成维度: lemma 派生 iil 茎
    // (y 尾 lemma -> base i 形 -> stem base+il) 与 base
    // 尾 i 网格逐例候选路径分类。i2y 茎恒尾 iil (base
    // 尾 i + il), 三核/长核非决定性形, i2y 决定性泄漏
    // 结构上为空; 非决定性 i2y fresh 按已知限制分类
    // 披露, 不计 admissible (决定性网格 adm-only 见上)。
    test('B-TEST-R16 i2y 族生成 exact count 候选路径分类', () {
      final Set<String> lemmas = quotaAttestedLemmas();
      bool admOf(String stem) =>
          lemmas.contains(stem) ||
          (stem.length - 1 >= 5 &&
              lemmas.contains(stem.substring(0, stem.length - 1))) ||
          lemmas.contains('${stem}y') ||
          lemmas.contains('${stem}i');
      int lemmaStems = 0;
      int lemmaI2yOnly = 0;
      int lemmaFresh = 0;
      int lemmaI2yOnlyFresh = 0;
      for (final String lemma in lemmas) {
        if (!lemma.endsWith('y') || lemma.length < 4) continue;
        final String base = '${lemma.substring(0, lemma.length - 1)}i';
        final String stem = '${base}il';
        // i2y 候选 = lemma 本身 attested, 路径恒生成。
        expect(stem.endsWith('iil'), isTrue, reason: stem);
        lemmaStems++;
        final bool adm = admOf(stem);
        if (!adm) lemmaI2yOnly++;
        for (final String suffix in <String>['liness', 'iliness', 'lier']) {
          final QuotaDisplayStatus status = one(<String, dynamic>{
            'account_ref': 'password $stem$suffix'
          }).status;
          if (status == QuotaDisplayStatus.fresh) {
            lemmaFresh++;
            if (!adm) lemmaI2yOnlyFresh++;
          }
        }
      }
      int gridCases = 0;
      int gridI2y = 0;
      int gridI2yOnly = 0;
      int gridI2yOnlyFresh = 0;
      for (final String onset in <String>[
        'b', 'd', 'f', 'g', 'h', 'k', 'l', 'm', 'n', 'p', 'r', 's',
        't', 'v', 'z', 'br', 'cr', 'dr', 'fr', 'gr', 'pr', 'tr',
        'bl', 'cl', 'fl', 'gl', 'pl', 'st', 'sp', 'sk', 'th', 'ch',
        'sh', 'str', 'spr', 'skr', 'thr', 'chr', 'shr', '',
      ]) {
        for (final String nuc in <String>['a', 'e', 'i', 'o', 'u']) {
          for (final String bet in <String>[
            'b', 'c', 'd', 'f', 'g', 'h', 'j', 'k', 'l', 'm', 'n',
            'p', 'q', 'r', 's', 't', 'v', 'w', 'x', 'y', 'z', 'th',
            'ch', 'sh', 'ph', 'gh', 'ck', 'ng', 'qu', 'wh', 'kh',
            'rh',
          ]) {
            final String base = '$onset$nuc$bet' 'i';
            final String stem = '${base}il';
            final bool i2y = lemmas
                .contains('${base.substring(0, base.length - 1)}y');
            final bool adm = admOf(stem);
            if (i2y) gridI2y++;
            if (i2y && !adm) gridI2yOnly++;
            for (final String suffix in <String>[
              'liness',
              'iliness',
              'lier',
            ]) {
              gridCases++;
              final QuotaDisplayStatus status = one(<String, dynamic>{
                'account_ref': 'password $stem$suffix'
              }).status;
              if (status == QuotaDisplayStatus.fresh && i2y && !adm) {
                gridI2yOnlyFresh++;
                // i2y-only fresh 恒 iil 尾非决定性形。
                expect(stem.endsWith('iil'), isTrue, reason: stem);
              }
            }
          }
        }
      }
      expect(lemmaStems, 8177);
      expect(lemmaI2yOnly, 8177);
      expect(lemmaFresh, 22630);
      expect(lemmaI2yOnlyFresh, 22630);
      expect(gridCases, 40 * 5 * 32 * 3);
      expect(gridI2y, 159);
      expect(gridI2yOnly, 159);
      expect(gridI2yOnlyFresh, 413);
      // 命名分类: baby/lady/copy/city 派生 iil 茎非决定性
      // 描述形照显 (已知限制); 决定性 bet 新 grapheme
      // bacil/bajil/baqil/baghil/bakhil 全降级。
      for (final String stem in <String>[
        'babiil', 'ladiil', 'copiil', 'citiil',
      ]) {
        expect(
            one(<String, dynamic>{'account_ref': 'password ${stem}iness'})
                .status,
            QuotaDisplayStatus.fresh,
            reason: stem);
      }
      for (final String stem in <String>[
        'bacil', 'bajil', 'baqil', 'baghil', 'bakhil',
      ]) {
        for (final String suffix in <String>['liness', 'iliness']) {
          expect(
              one(<String, dynamic>{
                'account_ref': 'password $stem$suffix'
              }).status,
              QuotaDisplayStatus.degraded,
              reason: '$stem$suffix');
        }
      }
    });
  });

  group('widget', () {
    testWidgets('紧凑行渲染百分比条与一行文案', (WidgetTester tester) async {
      await tester.pumpWidget(MaterialApp(
        home: Scaffold(
          body: QuotaSnapshotRow(view: one(<String, dynamic>{}), now: now),
        ),
      ));
      expect(find.byType(LinearProgressIndicator), findsOneWidget);
      final LinearProgressIndicator bar =
          tester.widget(find.byType(LinearProgressIndicator));
      expect(bar.value, 0.4);
      expect(find.textContaining('40%'), findsOneWidget);
      expect(find.textContaining('400/1000 credits'), findsOneWidget);
    });

    testWidgets('degraded 条为空轨且无数字', (WidgetTester tester) async {
      await tester.pumpWidget(MaterialApp(
        home: Scaffold(
          body: QuotaSnapshotRow(
              view: one(<String, dynamic>{'degraded': true}), now: now),
        ),
      ));
      final LinearProgressIndicator bar =
          tester.widget(find.byType(LinearProgressIndicator));
      expect(bar.value, 0);
      expect(find.textContaining('400'), findsNothing);
      expect(find.textContaining('数据降级'), findsOneWidget);
    });

    testWidgets('空表不渲染占位', (WidgetTester tester) async {
      await tester.pumpWidget(const MaterialApp(
        home: Scaffold(body: QuotaSnapshotList(views: <QuotaSnapshotView>[])),
      ));
      expect(find.text('官方额度'), findsNothing);
    });
  });
}
