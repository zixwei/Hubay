part of 'quota_display_test.dart';

// move-only 拆分: B5-B8 矩阵 (原文件 937-2350 行逐字搬移)。
void _registerQuotaMatrix1Groups(
  DateTime now,
  Map<String, dynamic> Function(Map<String, dynamic>) snap,
  QuotaSnapshotView Function(Map<String, dynamic>) one,
) {
  group('wuse #331 attempt4 FAIL 返修矩阵 B5', () {
    // B-TEST 生成维度: B5.1 纯字母不透明值 x 主体 x 语法 x
    // 字段 + 描述词对照; B5.2 数学 13 块 x 强形、NFKD/HTML5
    // 生成审计断言、希腊实体 x 强形/绑定、序数符; novel
    // hold-out 三族 (等宽主体/希腊实体主体/纯字母段形与粘连形)。
    test('B5.1 清单 38 例 x 三字段全降级', () {
      const List<String> values = <String>[
        'password: jtdupmne',
        'password is kdxauskjs',
        'token code is qwertyuiop',
        'password-hoolsi',
        'secret is hoolsi',
        'api key: eIIQrXSFgJ',
        'password qwertyuiop',
        'token: zxcvbnm',
        'secret: qwerty',
        'credential is zxcvbnm',
        'bearer jtdupmne',
        'Bearer hoolsi',
        'token: jtdupmne',
        'secret code is hoolsi',
        'api_key: qwertyuiop',
        'passwd: jtdupmne',
        'cookie: jtdupmne',
        'secret_key: jtdupmne',
        'access_token: kdxauskjs',
        'auth_token is qwertyuiop',
        'session: zxcvbnm',
        'session cookie: jtdupmne',
        'private key: hoolsi',
        'client secret: jtdupmne',
        'passphrase: kdxauskjs',
        'password: xqzvkw',
        'token: plokmijn',
        'password : jtdupmne',
        'password:jtdupmne',
        'the token is jtdupmne',
        'my password is kdxauskjs',
        'password was jtdupmne',
      ];
      int cases = 0;
      for (final String value in values) {
        for (final String field in <String>[
          'account_ref',
          'source',
          'unit',
        ]) {
          final QuotaSnapshotView v = one(<String, dynamic>{field: value});
          cases++;
          expect(v.status, QuotaDisplayStatus.degraded,
              reason: '$field $value');
          expect(v.amountText, '未知', reason: '$field $value');
        }
      }
      expect(cases, values.length * 3);
    });

    test('B5.1 不透明值 x 主体 x 语法生成式全降级', () {
      const List<String> subjects = <String>[
        'password',
        'passwd',
        'token',
        'secret',
        'api_key',
        'secret_key',
        'access_token',
        'auth_token',
        'session',
        'session cookie',
        'private key',
        'client secret',
        'passphrase',
        'credential',
        'cookie',
        'bearer',
      ];
      const List<String> opaque = <String>[
        'jtdupmne',
        'hoolsi',
        'qwertyuiop',
        'zxcvbnm',
        'kdxauskjs',
        'plokmijn',
        'xqzvkw',
        'eIIQrXSFgJ',
        'qazwsx',
        'asdfgh',
      ];
      int cases = 0;
      for (int i = 0; i < subjects.length; i++) {
        for (int j = 0; j < opaque.length; j++) {
          final String subject = subjects[i];
          final String value = opaque[j];
          final List<String> forms = <String>[
            '$subject: $value',
            '$subject is $value',
            '$subject was $value',
            '$subject $value',
            '$subject-$value',
            '$subject=$value',
            '{"$subject": "$value"}',
          ];
          for (final String form in forms) {
            final QuotaSnapshotView v =
                one(<String, dynamic>{'account_ref': form});
            cases++;
            expect(v.status, QuotaDisplayStatus.degraded, reason: form);
          }
        }
      }
      expect(cases, subjects.length * opaque.length * 7);
    });

    test('B5.1 描述词对照 x 系词/邻接/分段零误拦', () {
      const List<String> descriptive = <String>[
        'banana',
        'window',
        'required',
        'orange',
        'monday',
        'refresh',
        'santa',
        'policy',
        'manager',
        'rotation',
        'expired',
        'missing',
        'invalid',
        'update',
        'change',
        'reset',
        'recovery',
        'security',
        'account',
        'service',
        'provider',
        'official',
        'credits',
        'monthly',
        'weekly',
        'daily',
        'annual',
        'limit',
        'usage',
        'quota',
        'billing',
        'payment',
        'customer',
        'support',
        'guide',
        'handbook',
        'playbook',
        'authentication',
        'news',
        'count',
        'report',
        'dashboard',
        'manual',
        'verified',
        'authorized',
        'source',
        'unknown',
        'degraded',
        'exhausted',
        'fresh',
        'stale',
        'remaining',
        'balance',
        'rhythm',
        'strengths',
        'zephyr',
        'quixotic',
        'jazzy',
        'khaki',
        'toolkit',
        'safari',
      ];
      int cases = 0;
      for (final String word in descriptive) {
        for (final String form in <String>[
          'password $word',
          'the password is $word',
          'secret-$word',
          'token $word',
          'Bearer $word',
        ]) {
          final QuotaSnapshotView v =
              one(<String, dynamic>{'account_ref': form});
          cases++;
          expect(v.status, QuotaDisplayStatus.fresh, reason: form);
          expect(v.amountText, '400/1000 credits', reason: form);
        }
      }
      expect(cases, descriptive.length * 5);
    });

    test('B5.2 生成审计: NFKD/HTML5 全量表与 13 数学块', () {
      // 生成器 tool/generate_quota_fold_tables.py --check 审计
      // 缺口 0; 仓内断言绑定生成计数与维度, 表漂移即红。
      expect(quotaNfkdFold.length, 2796);
      expect(quotaHtml5Entities.length, 2231);
      for (int block = 0; block < 13; block++) {
        final int base = 0x1D400 + 0x34 * block;
        for (int off = 0; off < 52; off++) {
          final String want = off < 26
              ? String.fromCharCode(0x41 + off)
              : String.fromCharCode(0x61 + off - 26);
          expect(quotaNfkdFold[base + off], want,
              reason: 'block $block off $off');
        }
      }
      expect(quotaNfkdFold[0x00AA], 'a');
      expect(quotaNfkdFold[0x00BA], 'o');
      for (final String name in <String>[
        'Alpha;',
        'Beta;',
        'alpha;',
        'beta;',
        'epsilon;',
        'kappa;',
        'omicron;',
        'rho;',
        'omega;',
        'Omega;',
        'thetasym;',
        'piv;',
      ]) {
        expect(quotaHtml5Entities.containsKey(name), isTrue, reason: name);
      }
    });

    test('B5.2 数学 13 块 x 强形全降级', () {
      String math(int base, String ascii) => String.fromCharCodes(ascii.runes
          .map((int r) => base + (r >= 0x61 ? 26 + r - 0x61 : r - 0x41)));
      int cases = 0;
      for (int block = 0; block < 13; block++) {
        final int base = 0x1D400 + 0x34 * block;
        for (final String form in <String>[
          '${math(base, 'sk')}-1234567890abcdef',
          '${math(base, 'AKIA')}1234567890ABCDEF',
          '${math(base, 'ghp')}_1234567890abcdef',
          '${math(base, 'eyJ')}abcdefghij.abcdefghij.abcd',
          '${math(base, 'Bearer')} abcdefghijklmnop',
          '${math(base, 'password')}: hunter2x',
          '${math(base, 'token')} is jtdupmne',
        ]) {
          final QuotaSnapshotView v =
              one(<String, dynamic>{'account_ref': form});
          cases++;
          expect(v.status, QuotaDisplayStatus.degraded,
              reason: 'block $block $form');
        }
      }
      expect(cases, 13 * 7);
    });

    test('B5.2 序数符/希腊实体 x 强形与绑定全降级', () {
      const List<String> values = <String>[
        'xºxb-1234567890abcdef',
        'tºken: abc12345xyz',
        'passwºrd: hunter2x',
        'Beªrer abcdefghijklmnop',
        'ªKIA1234567890ABCDEF',
        '&beta;earer abcdefghijklmnop',
        '&Beta;earer abcdefghijklmnop',
        '&Alpha;KIA1234567890ABCDEF',
        's&kappa;-1234567890abcdef',
        '&rho;assword: hunter2x',
        't&omicron;ken: abc12345xyz',
        'password: hunt&epsilon;r2x',
        '&alpha;KIA1234567890ABCDEF',
        's&epsilon;cret is hoolsi',
        '&tau;oken: jtdupmne',
        'passw&omicron;rd is hoolsi',
      ];
      for (final String value in values) {
        final QuotaSnapshotView v =
            one(<String, dynamic>{'account_ref': value});
        expect(v.status, QuotaDisplayStatus.degraded, reason: value);
        expect(v.accountText, '[redacted]', reason: value);
      }
    });

    test('B5 novel hold-out 三族兄弟全降级, 描述形照显', () {
      String math(int base, String ascii) => String.fromCharCodes(ascii.runes
          .map((int r) => base + (r >= 0x61 ? 26 + r - 0x61 : r - 0x41)));
      final List<String> bad = <String>[
        '${math(0x1D670, 'password')} is hoolsi', // 等宽主体
        '${math(0x1D670, 'fw')}_1234567890abcdef',
        '&sopf;ecret: jtdupmne', // 实体主体
        'secret-jtdupmne', // 纯字母段形
        'token-hoolsi',
        'passwordhoolsi', // 粘连形
        'tokenqwertyuiop',
        'key-jtdupmne', // 弱主体段形
        'session is zxcvbnm', // 弱主体系词
        'password hOoLsI', // 不规则大小写
        'secret is ababab', // 周期重复
        'token xyz', // 顺序字母短形
      ];
      for (final String value in bad) {
        expect(one(<String, dynamic>{'account_ref': value}).status,
            QuotaDisplayStatus.degraded,
            reason: value);
      }
      for (final String ok in <String>[
        'password getPolicyValue',
        'secret iPhone',
        'token YouTube',
        'session-report',
        'key-window',
        'auth-manager',
        'pass-guide',
        '&copy; 2026 credits',
        'β-radiation',
      ]) {
        expect(one(<String, dynamic>{'account_ref': ok}).status,
            QuotaDisplayStatus.fresh,
            reason: ok);
      }
    });
  });

  group('wuse #331 attempt5 FAIL 返修矩阵 B6', () {
    // B-TEST 生成维度: B6.1 coda 族 (ss/cs/双写/tch/nch/
    // pth/dth/fth/gh/xt/sm/mb/mn/rb/rf/lb/ndth/复数-s/
    // phr/sph onset) x 主体 x 语法 + -less/-ness 粘连族 +
    // novel hold-out; B6.2 数学希腊变体 5 块 x offset52-57
    // x 主体/强形 + 希腊符号兄弟形。合法基线误拦须 0。
    test('B6.1 清单 26 例 x 三字段全照显', () {
      const List<String> values = <String>[
        'passwordless login',
        'passwordless access',
        'passwordless authentication',
        'passwordless entry',
        'passwordless',
        'key metrics dashboard',
        'key metrics',
        'key business metrics',
        'key success metrics',
        'key process',
        'keyless entry',
        'token metrics',
        'token access',
        'token access report',
        'token physics',
        'token business',
        'tokenless access',
        'secret business',
        'secret process',
        'secret success',
        'secret access',
        'secret metrics dashboard',
        'secretless design',
        'password success',
        'password access',
        'password metrics',
      ];
      int cases = 0;
      for (final String value in values) {
        for (final String field in <String>[
          'account_ref',
          'source',
          'unit',
        ]) {
          final QuotaSnapshotView v = one(<String, dynamic>{field: value});
          cases++;
          expect(v.status, QuotaDisplayStatus.fresh, reason: '$field $value');
          if (field != 'unit') {
            expect(v.amountText, '400/1000 credits', reason: '$field $value');
          }
        }
      }
      expect(cases, values.length * 3);
    });

    test('B6.1 coda 族描述词 x 主体 x 语法零误拦', () {
      const List<String> descriptive = <String>[
        // ss 族
        'access', 'business', 'process', 'success', 'class',
        'pass', 'address', 'express', 'progress', 'witness',
        'fitness', 'darkness', 'endless', 'wireless', 'seamless',
        // cs 族
        'metrics', 'physics', 'economics', 'statistics',
        'logistics', 'dynamics', 'athletics', 'electronics',
        // 双写 ff/ll/zz/gg/dd/bb/pp/tt/rr
        'staff', 'full', 'install', 'shell', 'skill', 'scroll',
        'thrill', 'overall', 'enroll', 'jazz', 'buzz', 'egg',
        'add', 'ebb', 'app', 'butt', 'err',
        // tch/nch/pth/dth/fth/ndth
        'watch', 'match', 'switch', 'lunch', 'branch', 'depth',
        'width', 'fifth', 'thousandth',
        // gh/xt/sm/mb/mn/rb/rf/lb
        'high', 'enough', 'though', 'tough', 'laugh', 'context',
        'next', 'text', 'mechanism', 'organism', 'prism',
        'climb', 'lamb', 'autumn', 'column', 'hymn', 'suburb',
        'surf', 'bulb',
        // 复数 -s 生成族
        'accounts', 'settings', 'results', 'reports', 'months',
        'hands', 'fields', 'words', 'friends', 'thanks',
        'gifts', 'acts', 'systems', 'opens', 'labs', 'jobs',
        // phr/sph 与静音 onset 回归
        'phrase', 'sphere', 'knowledge', 'write', 'psychology',
        'mnemonic', 'rhythm',
      ];
      const List<String> subjects = <String>[
        'password',
        'token',
        'secret',
        'key',
      ];
      int cases = 0;
      for (final String word in descriptive) {
        for (final String subject in subjects) {
          for (final String form in <String>[
            '$subject $word',
            'the $subject is $word',
            '$subject-$word',
          ]) {
            final QuotaSnapshotView v =
                one(<String, dynamic>{'account_ref': form});
            cases++;
            expect(v.status, QuotaDisplayStatus.fresh, reason: form);
          }
        }
      }
      expect(cases, descriptive.length * subjects.length * 3);
    });

    test('B6.1 粘连描述后缀族照显, 后缀加不透明残留仍降级', () {
      const List<String> ok = <String>[
        'passwordless',
        'tokenless',
        'secretless',
        'passwordlessness',
        'tokenlessness',
        'passwordlessly',
        'secretive',
        'tokenized',
        'passwordless login',
        'tokenless access',
        'secretless design',
        'passwordless authentication entry',
      ];
      for (final String value in ok) {
        expect(one(<String, dynamic>{'account_ref': value}).status,
            QuotaDisplayStatus.fresh,
            reason: value);
      }
      const List<String> bad = <String>[
        'passwordlessjtdupmne',
        'tokenlesshoolsi',
        'secretlessqwertyuiop',
        'passwordnessjtdupmne',
        'tokenizedjtdupmne',
      ];
      for (final String value in bad) {
        expect(one(<String, dynamic>{'account_ref': value}).status,
            QuotaDisplayStatus.degraded,
            reason: value);
      }
    });

    test('B6.2 数学希腊变体审计与主体/强形生成式全降级', () {
      // 生成器 --check 审计数学希腊变体 5x6; 仓内断言绑表值。
      const String want = 'eokopn';
      for (int block = 0; block < 5; block++) {
        final int base = 0x1D6A8 + 58 * block;
        for (int off = 52; off < 58; off++) {
          expect(quotaNfkdFold[base + off], want[off - 52],
              reason: 'block $block off $off');
        }
      }
      int cases = 0;
      for (int block = 0; block < 5; block++) {
        final int base = 0x1D6A8 + 58 * block;
        String v(int off) => String.fromCharCode(base + off);
        // offset: 52 epsilon->e, 53 theta->o, 54 kappa->k,
        // 55 phi->o, 56 rho->p, 57 pi->n
        for (final String form in <String>[
          's${v(52)}cret: hunter2x',
          't${v(53)}ken: hunter2x',
          'to${v(54)}en: hunter2x',
          't${v(55)}ken: hunter2x',
          '${v(56)}assword: hunter2x',
          'toke${v(57)}: hunter2x',
          'B${v(52)}arer abcdefghijklmnop',
          'a${v(54)}ia1234567890abcdef',
        ]) {
          final QuotaSnapshotView view =
              one(<String, dynamic>{'account_ref': form});
          cases++;
          expect(view.status, QuotaDisplayStatus.degraded,
              reason: 'block $block $form');
          expect(view.accountText, '[redacted]', reason: 'block $block $form');
        }
      }
      expect(cases, 5 * 8);
    });

    test('B6.2 希腊符号兄弟形全降级', () {
      const List<String> values = <String>[
        'seϲret: hunter2x',
        'sϵcret: hunter2x',
        'tϑken: hunter2x',
        'toϰen: hunter2x',
        'tϕken: hunter2x',
        'tφken: hunter2x',
        'ϱassword: hunter2x',
        'tokeϖ: hunter2x',
        'Bϵarer abcdefghijklmnop',
        'aϰia1234567890abcdef',
      ];
      for (final String value in values) {
        final QuotaSnapshotView v =
            one(<String, dynamic>{'account_ref': value});
        expect(v.status, QuotaDisplayStatus.degraded, reason: value);
        expect(v.accountText, '[redacted]', reason: value);
      }
    });

    test('B6 novel hold-out: 描述形照显, 不透明兄弟形降级', () {
      for (final String ok in <String>[
        'password wireless access',
        'token statistics dashboard',
        'secret endless progress',
        'key overall success',
        'token mechanism report',
        'secret suburb branch',
        'password thousandth entry',
        'key phrase sphere',
        'token accounts settings',
        'secret high context',
      ]) {
        expect(one(<String, dynamic>{'account_ref': ok}).status,
            QuotaDisplayStatus.fresh,
            reason: ok);
      }
      for (final String bad in <String>[
        'password jtdupmness',
        'token zxcvbnmness',
        'secret qwertyuiopness',
        'password is jtdupmness',
        'token is zxcvbnmness',
      ]) {
        expect(one(<String, dynamic>{'account_ref': bad}).status,
            QuotaDisplayStatus.degraded,
            reason: bad);
      }
    });
  });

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
