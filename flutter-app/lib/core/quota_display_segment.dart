part of 'quota_display.dart';

/// B4.4 绑定层 (镜像 #303 plan A): 凭据主体 + 绑定语法 (赋值/
/// 系词/冒号/邻接/分段) + 值形判定; 描述歧义放行 (password
/// policy / the password is banana / secret window / tokenizer)。
const List<String> _strongSubjects = <String>[
  'password',
  'passwd',
  'passphrase',
  'passcode',
  'passkey',
  'pwd',
  'pswd',
  'apikey',
  'accesstoken',
  'refreshtoken',
  'authtoken',
  'clientsecret',
  'privatekey',
  'secretkey',
  'accesskey',
  'masterkey',
  'signingkey',
  'encryptionkey',
  'sessionkey',
  'authkey',
  'secret',
  'token',
  'credential',
  'credentials',
  'cookie',
  'bearer',
];
const List<String> _weakSubjects = <String>[
  'auth',
  'oauth',
  'session',
  'cred',
  'creds',
  'pass',
  'key',
  'keys',
  'pin',
  'otp',
  'pw',
];
final String _subjectAlt = (<String>[..._strongSubjects, ..._weakSubjects]
      ..sort((String a, String b) => b.length.compareTo(a.length)))
    .join('|');
const Set<String> _filler = <String>{'value', 'code', 'string', 'text'};
const List<String> _benignCompounds = <String>[
  'tokenizer',
  'secretary',
  'secretariat',
  'auth0',
  'oauth2',
];
const Map<String, String> _compoundSubjects = <String, String>{
  'pass word': 'password',
  'pass phrase': 'passphrase',
  'pass code': 'passcode',
  'pass key': 'passkey',
  'api key': 'apikey',
  'private key': 'privatekey',
  'secret key': 'secretkey',
  'access key': 'accesskey',
  'master key': 'masterkey',
  'signing key': 'signingkey',
  'encryption key': 'encryptionkey',
  'session key': 'sessionkey',
  'auth key': 'authkey',
  'access token': 'accesstoken',
  'refresh token': 'refreshtoken',
  'auth token': 'authtoken',
  'id token': 'authtoken',
  'client secret': 'clientsecret',
  'session cookie': 'cookie',
  'bearer token': 'bearer',
  'bearer tokens': 'bearer',
};

double _vowelRatio(String text) {
  final List<int> letters = text
      .toLowerCase()
      .runes
      .where((int r) => r >= 0x61 && r <= 0x7A)
      .toList();
  if (letters.isEmpty) return 0;
  final int vowels =
      letters.where((int r) => 'aeiou'.contains(String.fromCharCode(r))).length;
  return vowels / letters.length;
}

bool _sequentialAlpha(String seg) {
  final String low = seg.toLowerCase();
  if (low.length < 6 || !RegExp(r'^[a-z]+$').hasMatch(low)) {
    return false;
  }
  final Set<int> diffs = <int>{
    for (int i = 0; i + 1 < low.length; i++)
      low.codeUnitAt(i + 1) - low.codeUnitAt(i),
  };
  return diffs.length == 1 && (diffs.single == 1 || diffs.single == -1);
}

bool _boundValue(String tok0) {
  final String tok = tok0.replaceAll(
      RegExp(r'''^[.,;:!?"'()\[\]{}<>]+|[.,;:!?"'()\[\]{}<>]+$'''), '');
  if (tok.length < 2) return false;
  final bool hasDigit = RegExp(r'\d').hasMatch(tok);
  final bool hasAlpha = RegExp(r'[A-Za-z]').hasMatch(tok);
  if (!hasAlpha && hasDigit) return tok.length >= 2;
  if (hasDigit && hasAlpha) return tok.length >= 4;
  if (_sequentialAlpha(tok)) return true;
  return tok.length >= 8 &&
      RegExp(r'^[A-Za-z]+$').hasMatch(tok) &&
      _vowelRatio(tok) <= 0.15;
}

bool _segmentValue(String seg, {bool weak = false}) {
  final bool hasDigit = RegExp(r'\d').hasMatch(seg);
  final bool hasAlpha = RegExp(r'[A-Za-z]').hasMatch(seg);
  if (!hasAlpha && hasDigit) return seg.length >= (weak ? 6 : 4);
  if (_sequentialAlpha(seg)) return !weak;
  final int digits = RegExp(r'\d').allMatches(seg).length;
  if (digits > 0 && hasAlpha) {
    if (weak) return seg.length >= 8 && digits / seg.length > 0.3;
    return seg.length >= 6 && digits / seg.length > 0.3;
  }
  if (RegExp(r'^[0-9a-fA-F]{8,}$').hasMatch(seg) && digits > 0) {
    return true;
  }
  // 长低元音描述派生形 (strengthly 类 -ly/-ness/-less
  // 派生, 核描述且词形合规) 不作不透明值; 无后缀长低
  // 元音串仍拦。
  final bool descriptiveDerived = const <String>[
        'ly',
        'ness',
        'less',
        'ful',
        'ing',
        'ed',
        'er',
        'est'
      ].any(seg.toLowerCase().endsWith) &&
      !_suffixCoreOpaque(seg) &&
      !_opaqueWordPart(seg);
  return seg.length >= 10 &&
      RegExp(r'^[A-Za-z]+$').hasMatch(seg) &&
      _vowelRatio(seg) <= 0.15 &&
      !descriptiveDerived;
}

/// B5.1 不透明纯字母值判定 (显式绑定路径专用): 按英语词形
/// 结构判, 不查描述词表。描述性英语词 (banana/window/
/// required/policy/authentication) 词形合规放行; 不透明值
/// (jtdupmne/hoolsi/qwertyuiop/zxcvbnm/plokmijn/xqzvkw)
/// 命中键盘序列/无元音核/非法辅音簇/顺序字母/重复形/
/// 不规则大小写/词尾 -i 簇形。赋值/JSON/冒号路径不经此门
/// (显式绑定直接拦, 见 _proseBindingHit); 值形门
/// (_boundValue/_segmentValue) 只留给弱路径与数字形。
bool _keyboardSequence(String w) {
  if (w.length < 4) return false;
  const List<String> rows = <String>[
    'qwertyuiop',
    'asdfghjkl',
    'zxcvbnm',
  ];
  const List<String> cols = <String>[
    'qaz',
    'wsx',
    'edc',
    'rfv',
    'tgb',
    'yhn',
    'ujm',
    'ik',
    'ol',
    'p',
  ];
  final List<String> seqs = <String>[
    for (final String row in rows) ...<String>[
      row,
      row.split('').reversed.join(),
    ],
    cols.join(),
    cols.reversed.join(),
    cols.map((String c) => c.split('').reversed.join()).join(),
    cols.reversed.map((String c) => c.split('').reversed.join()).join(),
  ];
  return seqs.any((String seq) => seq.contains(w));
}

const Set<String> _legalOnsets = <String>{
  'bl',
  'br',
  'cl',
  'cr',
  'dr',
  'dw',
  'fl',
  'fr',
  'gl',
  'gr',
  'kl',
  'kr',
  'pl',
  'pr',
  'tr',
  'tw',
  'sc',
  'sk',
  'sl',
  'sm',
  'sn',
  'sp',
  'st',
  'sw',
  'sh',
  'ch',
  'th',
  'wh',
  'ph',
  'gh',
  'kh',
  'rh',
  'qu',
  'gu',
  'gn',
  'kn',
  'wr',
  'ps',
  'pn',
  'mn',
  'chr',
  'sch',
  'scr',
  'spl',
  'spr',
  'str',
  'squ',
  'thr',
  'shr',
  'scl',
  'skl',
  'phr',
  'sph',
};
const Set<String> _legalCodas = <String>{
  'ch',
  'sh',
  'th',
  'ng',
  'ck',
  'nd',
  'nt',
  'nk',
  'mp',
  'ld',
  'lt',
  'lp',
  'lk',
  'lf',
  'lm',
  'ln',
  'ls',
  'lz',
  'rd',
  'rt',
  'rk',
  'rp',
  'rm',
  'rn',
  'rl',
  'rs',
  'st',
  'sk',
  'sp',
  'ft',
  'pt',
  'kt',
  'ct',
  'ps',
  'ts',
  'ks',
  'ws',
  'wn',
  'nth',
  'thm',
  'ngth',
  'ngths',
  'xth',
  'xths',
  'lch',
  'lsh',
  'rch',
  'rsh',
  'mpt',
  'nct',
  'rst',
  'lpt',
  'rpt',
  'skt',
  'lfth',
  'lfths',
  'ngsts',
  'rrh',
  'lth',
  'rth',
  'mth',
  'lths',
  'rths',
  // B6.1 coda 结构补全 (英语音节尾簇整族, 非逐词):
  // 双写辅音尾、-cs 学科/复数尾、-tch/-nch、-pth/-dth/-fth、
  // -gh、-xt、-sm、-mb/-mn、-rb/-rf/-lb、-ndth。
  'bb',
  'dd',
  'ff',
  'gg',
  'll',
  'mm',
  'nn',
  'pp',
  'rr',
  'ss',
  'tt',
  'zz',
  'cs',
  'tch',
  'nch',
  'pth',
  'dth',
  'fth',
  'gh',
  'xt',
  'sm',
  'mb',
  'mn',
  'rb',
  'rf',
  'lb',
  'ndth',
};

/// B7.1 簇生成代数 (单一规范化管线): _legalOnsets/_legalCodas
/// 降为生成基元 (静音 onset kn/gn/ps/pn/mn、thm/sm 类不可
/// 生成的正字法残留), 判定由 grapheme 分词 + 响度/附属
/// 生成规则承载, 不再逐词尾枚举。th/ph 尾由合法前簇生成
/// (wth/rmth/mph/lph), x 尾生成 (nx/lx), ld 尾生成
/// (r+ld), st 尾生成 (ng+st), 中段簇按生成 coda+生成
/// onset 分割 (asthma sthm = st+hm / s+thm)。
List<String> _graphemes(String c) {
  const List<String> multi = <String>[
    'tch',
    'ch',
    'sh',
    'th',
    'ph',
    'gh',
    'ck',
    'ng',
    'qu',
    'wh',
    'kh',
    'rh',
  ];
  final List<String> out = <String>[];
  int i = 0;
  while (i < c.length) {
    String? hit;
    for (final String g in multi) {
      if (c.startsWith(g, i)) {
        hit = g;
        break;
      }
    }
    if (hit != null) {
      out.add(hit);
      i += hit.length;
    } else {
      out.add(c[i]);
      i += 1;
    }
  }
  return out;
}

/// 响音响度: glide w/y > liquid l/r > nasal m/n/ng。
int _sonorantRank(String g) {
  if (g == 'w' || g == 'y') return 5;
  if (g == 'l' || g == 'r') return 4;
  if (g == 'm' || g == 'n' || g == 'ng') return 3;
  return 0;
}

bool _isFricative(String g) => const <String>{
      'f',
      'v',
      's',
      'z',
      'th',
      'ph',
      'gh',
      'sh',
      'h',
      'rh'
    }.contains(g);
bool _isStop(String g) => const <String>{
      'p',
      'b',
      't',
      'd',
      'k',
      'g',
      'c',
      'j',
      'ck',
      'ch',
      'qu'
    }.contains(g);
bool _isObstruent(String g) => _isFricative(g) || _isStop(g) || g == 'x';

/// 阻塞音核 + 附属 (appendix) 生成形: 单阻塞音 (rld 的 d、
/// wth 的 th、mph 的 ph、nx 的 x); fric+stop (st/sk/sp/ft/
/// xt); stop+t (pt/kt/ct/mpt 的 pt); stop+fric (ps/ts/ks/
/// cs/pth/dth); fric+th (fth/ghth); s+stop+t (skt);
/// stop+s+t (midst 的 dst、glimpse 的 mpst); 阻塞音+th
/// 附属 (ndth/lfth)。jt/kd/zv 类 stop+stop 非 t 尾不生成。
bool _obstruentCore(List<String> rem) {
  if (rem.isEmpty) return true;
  if (!rem.every(_isObstruent)) return false;
  if (rem.length == 1) return true;
  if (rem.length == 2) {
    final String a = rem[0];
    final String b = rem[1];
    if (b == 'th') return true; // th 附属: pth/dth/fth/ndth
    if (_isStop(a) && b == 'z') return true; // tz 附属整族 B8.3
    if (_isFricative(a) && _isStop(b)) return true; // st/sk/ft
    if (a == 'x' && _isStop(b)) return true; // xt
    if (b == 't' && const <String>{'p', 'k', 'c', 'b'}.contains(a)) {
      return true; // pt/kt/ct/bt, jt 接缝簇不生成 B8.3
    }
    if (_isStop(a) && (b == 's' || b == 'sh')) return true; // ps/ts/cs
    return false;
  }
  if (rem.length == 3) {
    // skt (s+stop+t) / dst (stop+s+t) 附属链。
    if (rem[2] == 't' &&
        ((rem[0] == 's' && _isStop(rem[1])) ||
            (_isStop(rem[0]) && rem[1] == 's'))) {
      return true;
    }
    return false;
  }
  return false;
}

bool _legalCoda(String c) {
  if (c.isEmpty || c.length == 1 || _legalCodas.contains(c)) {
    return true;
  }
  if (_obstruentLiquidCoda(c)) return true;
  // 复数/三单 -s 生成规则: 生成 coda + s 整族 (rlds/ngths/
  // months/fifths/sixths/warmths), 递归承载双附属 th+s。
  if (c.endsWith('s') && _legalCoda(c.substring(0, c.length - 1))) {
    return true;
  }
  // 双写辅音尾生成 (ss/ff/ll/pp/tt 等整族)。
  if (c.length == 2 && c[0] == c[1]) return true;
  final List<String> toks = _graphemes(c);
  if (toks.length == 1) return true; // 单 grapheme: ph/ng/ch/sh/th/gh
  // 响音前缀: 响度不升的 glide/liquid/nasal 序列
  // (rld 的 rl、rmth 的 rm、wl/lm/mn), 其后阻塞音核生成。
  int i = 0;
  int prevRank = 6;
  while (i < toks.length) {
    final int rank = _sonorantRank(toks[i]);
    if (rank == 0 || rank > prevRank) break;
    prevRank = rank;
    i++;
  }
  if (i == toks.length) return i >= 2; // 纯响音序列 coda
  if (i == 0 && toks.length < 2) return false;
  return _obstruentCore(toks.sublist(i));
}

/// onset 生成: [s] + 阻塞音/digraph 核 + [liquid/glide/
/// nasal] (scr/spl/str/sph/sch/thr/shr/phr、thm/hm 中段
/// 分割、sl/sm/sn/sw); 静音 onset 只留基元集 (kn/gn/ps/
/// pn/mn), stop+nasal 不生成 (km/jn 类仍非法)。
bool _legalOnset(String c) {
  if (c.isEmpty || c.length == 1 || _legalOnsets.contains(c)) {
    return true;
  }
  // y glide 尾 onset (slyer/dryer/tryer/spryer/flyer 类
  // y 词干 + 元音后缀): 去 y 后 onset 合法即生成。
  if (c.length >= 2 && c.endsWith('y')) {
    return _legalOnset(c.substring(0, c.length - 1));
  }
  final List<String> toks = _graphemes(c);
  // sq = s+qu onset 且 u 作元音核 (squash/squad/squint)。
  if (toks.length == 2 && toks[0] == 's' && toks[1] == 'q') return true;
  // ts onset: tsunami/tsetse/tsar 类借词形生成。
  if (toks.length == 2 && toks[0] == 't' && toks[1] == 's') return true;
  // sch onset 簇: schm/schn/schl/schw (schmaltz/schnapps/
  // schlep/schwa), s+ch 核 + m/n/l/r/w 尾生成 (B8.3)。
  if (toks.length == 3 &&
      toks[0] == 's' &&
      toks[1] == 'ch' &&
      const <String>{'m', 'n', 'l', 'r', 'w'}.contains(toks[2])) {
    return true;
  }
  int i = 0;
  bool sPrefix = false;
  if (toks.length > 1 && toks[0] == 's') {
    sPrefix = true;
    i = 1;
  }
  if (i >= toks.length) return false;
  final String core = toks[i];
  final bool coreOk = _isObstruent(core) ||
      (sPrefix && _sonorantRank(core) > 0 && core != 'ng');
  if (!coreOk) return false;
  final List<String> tail = toks.sublist(i + 1);
  if (tail.isEmpty) return sPrefix; // sc/sk/sp/st/sph/sch
  if (tail.length > 1) return false;
  final String t = tail[0];
  // liquid/glide 尾: bl/br/tr/tw/thr/phr/scr/str 类; vl/zl
  // onset 生成纳入 (vlog/vlogger/vlogs/vlogging/zloty,
  // B8.3), vr/zr/jl 不生成。
  if (t == 'l' || t == 'r' || t == 'w' || t == 'y') {
    if (t == 'l' && (core == 'v' || core == 'z')) return true;
    return const <String>{
      'p',
      'b',
      't',
      'd',
      'k',
      'g',
      'c',
      'f',
      'th',
      'sh',
      'ph',
      'ch',
      'qu',
      's',
    }.contains(core);
  }
  // nasal 尾只在 fricative/digraph 核后生成 (thm/hm/shm),
  // stop+nasal (km/tm/jn) 不生成, 中段靠 coda 侧分割。
  if (t == 'm' || t == 'n') return _isFricative(core);
  return false;
}

bool _opaqueWordPart(String part0, {bool endsI = true}) {
  if (part0.length < 2) return false;
  // 不规则大小写 (eIIQrXSFgJ/hOoLsI): 全大写/首大写/全小写
  // 以外的多次大小写跳变是不透明形; CamelCase 描述复合词
  // 由调用方先拆段逐段判。
  final bool hasUpper = RegExp(r'[A-Z]').hasMatch(part0);
  final bool hasLower = RegExp(r'[a-z]').hasMatch(part0);
  if (hasUpper && hasLower) {
    final bool capitalized = RegExp(r'^[A-Z][a-z]+$').hasMatch(part0);
    if (!capitalized) return true;
  }
  final String w = part0.toLowerCase();
  if (_keyboardSequence(w)) return true;
  if (RegExp(r'q(?!u)').hasMatch(w)) return true;
  if (w.length >= 3) {
    bool up = true;
    bool down = true;
    for (int i = 0; i + 1 < w.length; i++) {
      final int d = w.codeUnitAt(i + 1) - w.codeUnitAt(i);
      if (d != 1) up = false;
      if (d != -1) down = false;
    }
    if (up || down) return true;
  }
  if (RegExp(r'(.)\1\1').hasMatch(w)) return true;
  // 元音核 (aeiou; y 在辅音后且不在元音前作元音核, rhythm)。
  final List<List<int>> nuclei = <List<int>>[];
  const String vowels = 'aeiou';
  for (int i = 0; i < w.length; i++) {
    final String ch = w[i];
    final bool isVowel = vowels.contains(ch) ||
        (ch == 'y' &&
            i > 0 &&
            !vowels.contains(w[i - 1]) &&
            (i + 1 == w.length || !vowels.contains(w[i + 1])));
    if (!isVowel) continue;
    if (nuclei.isNotEmpty &&
        i == nuclei.last.last + 1 &&
        vowels.contains(ch) &&
        vowels.contains(w[nuclei.last.last])) {
      nuclei.last.add(i);
    } else {
      nuclei.add(<int>[i]);
    }
  }
  if (nuclei.isEmpty) return true;
  int prev = 0;
  for (int n = 0; n <= nuclei.length; n++) {
    final bool last = n == nuclei.length;
    final String cluster =
        last ? w.substring(prev) : w.substring(prev, nuclei[n].first);
    if (cluster.length >= 6) return true;
    if (n == 0 && !last) {
      if (!_legalOnset(cluster)) return true;
    } else if (last) {
      if (!_legalCoda(cluster)) return true;
    } else {
      bool ok = false;
      for (int i = 0; i <= cluster.length && !ok; i++) {
        ok = _legalCoda(cluster.substring(0, i)) &&
            _legalOnset(cluster.substring(i));
      }
      // B10.1 between 簇同一生成管线 (judgment dgm =
      // dg+m 派生尾分割类), 与 -li 基代数同口径。
      if (!ok) {
        final String prevNuc =
            w.substring(nuclei[n - 1].first, nuclei[n - 1].last + 1);
        final String nextNuc = w.substring(nuclei[n].first, nuclei[n].last + 1);
        ok = _betweenClusterOk(cluster, prevNuc, nextNuc);
      }
      if (!ok) return true;
    }
    if (!last) prev = nuclei[n].last + 1;
  }
  // 词尾 -i 借词形: 带辅音簇/双元音才是不透明形 (hoolsi),
  // safari/taxi/bikini 类规则词形放行。
  if (endsI && w.endsWith('i') && w.length >= 5) {
    final String before = w.substring(0, w.length - 1);
    if (RegExp(r'[^aeiou]{2}$').hasMatch(before) ||
        RegExp(r'[aeiou]{2}').hasMatch(w)) {
      return true;
    }
  }
  const Set<String> rareBigrams = <String>{
    'jt',
    'kd',
    'xq',
    'zv',
    'km',
    'jn',
    'qw',
    'zx',
    'vj',
    'jq',
    'qz',
    'xj',
    'fv',
    'sj',
    'zj',
    'cj',
    'gj',
    'fj',
    'hj',
    'kj',
    'lj',
    'mj',
    'pj',
    'rj',
    'tj',
    'wj',
    'yj',
    'bx',
    'cx',
    'dx',
    'fx',
    'gx',
    'hx',
    'jx',
    'kx',
    'mx',
    'nx',
    'px',
    'rx',
    'sx',
    'tx',
    'vx',
    'wx',
    'yx',
  };
  int bad = 0;
  for (int i = 0; i + 1 < w.length; i++) {
    if (rareBigrams.contains(w.substring(i, i + 2))) bad++;
  }
  return bad >= 2;
}

