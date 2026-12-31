part of 'quota_display.dart';

/// 纯字母/字母分隔值是否不透明: 先拆 CamelCase 与分隔段,
/// 任一段不透明即整体不透明; 描述复合词逐段合规放行。
bool _opaqueAlphaValue(String value0) {
  final String value = value0.replaceAll(
      RegExp(r'''^[.,;:!?"'()\[\]{}<>]+|[.,;:!?"'()\[\]{}<>]+$'''), '');
  if (value.isEmpty || RegExp(r'\d').hasMatch(value)) return false;
  final List<String> parts = value
      .replaceAllMapped(RegExp(r'(?<=[a-z0-9])(?=[A-Z])'), (Match m) => ' ')
      .replaceAllMapped(RegExp(r'(?<=[A-Z])(?=[A-Z][a-z])'), (Match m) => ' ')
      .split(RegExp(r'[^A-Za-z]+'))
      .where((String s) => s.isNotEmpty)
      .toList();
  if (parts.isEmpty) return false;
  // 周期重复形 (ababab) 不是描述词。
  final String joined = parts.join().toLowerCase();
  for (int period = 1; period <= 3; period++) {
    if (joined.length >= period * 3 &&
        joined.length % period == 0 &&
        joined == joined.substring(0, period) * (joined.length ~/ period)) {
      return true;
    }
  }
  return parts.any((String p) =>
      _opaqueWordPart(p) ||
      _suffixCoreOpaque(p) ||
      (p.toLowerCase().endsWith('i') && _iCoreOpaque(p.toLowerCase())));
}

/// B9 后缀感知核判定 (单一规范化管线): 绑定路径先剥描述
/// 后缀链 (ness/less/ly/ful/ed/er/est/ing + 复数 es/ies/
/// lies 链, 可链) 再判核不透明, 与粘连路径共用同一管线。
/// 单遍剥离 (B9.3): 元音位置一次扫描建前缀表, 候选核
/// 守卫只看尾簇合法性, 不每轮重扫元音核/全词形; 纯函数
/// 结果有界缓存, 重复行不重算。
/// 剥离守卫 (B8.1 假核): 候选核须带元音核, 且尾簇合法或
/// 以 i/y 结尾才剥; shred/hundred/kindred/sacred/hatred/
/// northwest/southwest/midwest 剥 ed/est 后核 shr/hundr/
/// northw 无元音核或尾簇非法, 不剥, 普通词不被制造成
/// 不透明核。复数链: hoolsinesses/hoolsilesses/
/// hoolsilies/hoolsies/flurbinesses/torabinesses 剥 es/
/// lies/ies 后回同一 i 核判定; novel 复数链
/// vornilesses/miskilies/drelies/sarnilesses/threlilies
/// 同管线回同一核判定 (B9.1)。
final Map<String, bool> _suffixCoreCache = <String, bool>{};
bool _suffixCoreOpaque(String part0) {
  final String key = part0.toLowerCase();
  final bool? cached = _suffixCoreCache[key];
  if (cached != null) return cached;
  final bool result = _suffixCoreOpaqueUncached(key);
  if (_suffixCoreCache.length >= 4096) _suffixCoreCache.clear();
  _suffixCoreCache[key] = result;
  return result;
}

bool _suffixCoreOpaqueUncached(String part0) {
  const List<String> suffixes = <String>[
    'ilinesses',
    'ilesses',
    'nesses',
    'lesses',
    'ness',
    'less',
    'lies',
    'ies',
    'ful',
    'ing',
    'est',
    'ed',
    'er',
    'ly',
    'es',
  ];
  String core = part0;
  // 元音前缀表一次扫描: vowelPrefix[i] = core[0..i) 元音数。
  // 剥离只缩短尾部, 前缀表对所有候选核有效。
  final List<int> vowelPrefix = List<int>.filled(core.length + 1, 0);
  for (int i = 0; i < core.length; i++) {
    vowelPrefix[i + 1] = vowelPrefix[i] + ('aeiouy'.contains(core[i]) ? 1 : 0);
  }
  // 后缀链多义解析 (复数链 vornilesses/miskilies/drelies/
  // hoolsilies 类): 任一合法剥离解析的核不透明即降级,
  // 描述词的任一解析核均描述才照显。
  final Set<String> seen = <String>{core};
  final List<String> queue = <String>[core];
  final List<String> cores = <String>[];
  int queueHead = 0;
  while (queueHead < queue.length) {
    final String current = queue[queueHead++];
    for (final String suffix in suffixes) {
      if (!current.endsWith(suffix)) continue;
      final String candidate = suffix == 'ies'
          ? '${current.substring(0, current.length - 3)}i'
          : (suffix == 'ilesses' || suffix == 'ilinesses')
              ? '${current.substring(0, current.length - suffix.length)}ili'
              : current.substring(0, current.length - suffix.length);
      if (candidate.length < 3) continue;
      final int candLen = suffix == 'ies'
          ? candidate.length - 1
          : (suffix == 'ilesses' || suffix == 'ilinesses')
              ? candidate.length - 3
              : candidate.length;
      if (vowelPrefix[candLen] == 0 && !candidate.endsWith('i')) continue;
      if (!candidate.endsWith('i') &&
          !candidate.endsWith('y') &&
          !_finalClusterLegal(candidate)) {
        continue;
      }
      if (seen.add(candidate)) {
        cores.add(candidate);
        queue.add(candidate);
      }
    }
  }
  // 后缀多义解析: 任一核是真词条身份 (atelierly->atelier,
  // nepalily->nepali) 即描述派生, 不被假核解析 (ateli)
  // 制造成不透明。
  final Set<String> lemmas = quotaAttestedLemmas();
  if (cores.any((String c) =>
      c.length >= 6 && 'aeiou'.contains(c[0]) && lemmas.contains(c))) {
    return false;
  }
  for (final String strippedCore in cores) {
    if (strippedCore.length < 3) continue;
    if (_opaqueWordPart(strippedCore, endsI: false)) return true;
    final String iCore = strippedCore.endsWith('y')
        ? '${strippedCore.substring(0, strippedCore.length - 1)}i'
        : strippedCore;
    if (_iCoreOpaque(iCore)) return true;
  }
  return false;
}

/// 候选核尾簇 (末元音后辅音串) 是否合法 coda 生成形。
bool _finalClusterLegal(String w) {
  int i = w.length;
  while (i > 0 && !'aeiou'.contains(w[i - 1])) {
    i--;
  }
  final String cluster = w.substring(i);
  if (cluster.length <= 1) return true;
  return _legalCoda(cluster) && !_illegalCoda(cluster);
}

/// 元音字形 (nucleus grapheme) 扫描: 长字形优先, qu/gu 的
/// u 作 onset glide 不计核, r 色元音 ar/er/ir/or/ur 只在
/// r 后非元音时成核。返回 (start, end, grapheme) 列表。
List<(int, int, String)> _nucleiOf(String stem) {
  const List<String> graphemes = <String>[
    'eau',
    'eigh',
    'aigh',
    'ough',
    'augh',
    'ai',
    'ay',
    'ea',
    'ee',
    'ei',
    'ey',
    'ie',
    'oa',
    'oi',
    'oy',
    'oo',
    'ou',
    'ow',
    'au',
    'aw',
    'ew',
    'ue',
    'ui',
    'ar',
    'er',
    'ir',
    'or',
    'ur',
    'a',
    'e',
    'i',
    'o',
    'u',
  ];
  const String vowels = 'aeiou';
  final List<(int, int, String)> out = <(int, int, String)>[];
  int i = 0;
  while (i < stem.length) {
    // qu/gu glide: u 后跟元音时不计核 (quirk/quality/guilt)。
    if ((stem[i] == 'q' || stem[i] == 'g') &&
        i + 2 < stem.length &&
        stem[i + 1] == 'u' &&
        vowels.contains(stem[i + 2]) &&
        !(stem[i + 2] == 'i' &&
            i + 3 < stem.length &&
            !vowels.contains(stem[i + 3]) &&
            stem[i + 3] != 'r')) {
      // qui/gui + 辅音: ui 是元音核 (quilt/guild/quilbi 类
      // 同判), u 不作 glide 跳过。
      i += 2;
      continue;
    }
    String? hit;
    for (final String g in graphemes) {
      if (!stem.startsWith(g, i)) continue;
      // r 色元音: r 后须非元音 (storm/carry 分别 or/a+rr)。
      if (g.length == 2 &&
          g[1] == 'r' &&
          i + 2 < stem.length &&
          vowels.contains(stem[i + 2])) {
        continue;
      }
      hit = g;
      break;
    }
    if (hit != null) {
      out.add((i, i + hit.length, hit));
      i += hit.length;
    } else if (stem[i] == 'y' &&
        i > 0 &&
        !vowels.contains(stem[i - 1]) &&
        (i + 1 >= stem.length || !vowels.contains(stem[i + 1]))) {
      // y 作元音核: sympathy/mystery/symmetry/gypsy 类。
      out.add((i, i + 1, 'y'));
      i += 1;
    } else {
      i += 1;
    }
  }
  return out;
}

bool _isRColored(String nucleus) =>
    const <String>{'ar', 'er', 'ir', 'or', 'ur'}.contains(nucleus);

bool _isLongNucleus(String nucleus) =>
    nucleus.length >= 2 && !_isRColored(nucleus);

const Set<String> _digraphOnsets = <String>{
  'ch',
  'sh',
  'th',
  'ph',
  'gh',
  'wh',
  'qu',
  'gu',
  'kh',
  'rh',
};

/// 阻塞音+响音 onset 簇 (bl/cl/fl/gl/pl/br/cr/dr/fr/gr/pr/
/// tr/tw/kw/dw/thr/shr/chr/phr): 与 s 簇 onset (st/sp/sc/
/// sk/sl/sm/sn/sw/squ/sch/scr/spl/spr/str) 分开, 两类
/// onset 后可生成的 coda 重量不同 (B9.1)。
bool _obstruentLiquidOnset(String onset) {
  final List<String> toks = _graphemes(onset);
  if (toks.length < 2) return false;
  if (toks.first == 's') return false;
  const Set<String> liquids = <String>{'l', 'r', 'w', 'y'};
  return liquids.contains(toks.last) && _isObstruent(toks.first);
}

bool _sClusterOnset(String onset) {
  final List<String> toks = _graphemes(onset);
  return toks.length >= 2 && toks.first == 's';
}

/// 阻塞音+liquid 派生 coda 类 (B11.1 -ble/-tle/-fle/-gle/
/// -kle/-ple/-cle/-sle/-dle 静音 e 基尾音节, noble/
/// possible/little/gentle 类): 按 coda 类生成, 不逐词列。
bool _obstruentLiquidCoda(String coda) {
  final List<String> toks = _graphemes(coda);
  if (toks.length == 2) {
    return _isObstruent(toks.first) && toks.last == 'l';
  }
  // 双写/阻塞音簇+liquid 音节尾 (little/middle/brittle/
  // subtle/settle/saddle 类 ttl/ddl/btl)。
  return toks.length == 3 &&
      toks.last == 'l' &&
      toks.take(2).every(_isObstruent);
}

/// coda 非法序列 (响度/同部位代数): 鼻音+阻塞音须同部位
/// (mp/nt/nd/nk/nch/nth/ns 合法, nb/nf/nm/nn/np/nsh/nv/
/// nz 非法); 响音+响音 lr/rl 非法 (ll/rr 双写合法);
/// 阻塞音+响音尾 (除派生 bl/fl/br/pl/tr/str/mbl 与
/// dg/thm 类) 非法; stop+stop 只生成 pt/kt/ct/bt/tz/dg;
/// fric+fric 只生成 th 附属与 months 类 ths。
bool _illegalCoda(String coda) {
  if (coda.length <= 1) return false;
  final List<String> toks = _graphemes(coda);
  if (toks.length <= 1) return false;
  // 派生尾簇 (assembly/multiply/poetry/knowledge 类) 与
  // 附属链 (length/twelfth/tempt/glimpse 类) 由重量规则管。
  const Set<String> derivational = <String>{
    'bl',
    'fl',
    'br',
    'pl',
    'tr',
    'str',
    'mbl',
    'dg',
    'thm',
    'ngth',
    'lfth',
    'mpt',
    'mps',
    'lpt',
    'ndl',
    'ngr',
    'ntr',
    'ppl',
    'mpl',
    'stl',
    'ntl',
    'dl',
    'rdl',
    'ldl',
    'ngl',
    'rthl',
    'nl',
  };
  if (derivational.contains(coda) || _obstruentLiquidCoda(coda)) {
    return false;
  }
  for (int i = 0; i + 1 < toks.length; i++) {
    final String a = toks[i];
    final String b = toks[i + 1];
    if (a == b) continue; // 双写辅音
    final bool aNasal = a == 'm' || a == 'n' || a == 'ng';
    final bool bNasal = b == 'm' || b == 'n' || b == 'ng';
    if (aNasal && _isObstruent(b)) {
      // 同部位: m+p/b/ph, n+t/d/th/s/z/ch/sh/c/k/g/j, ng+k/g/th。
      final bool homorganic =
          (a == 'm' && const <String>{'p', 'b', 'ph', 's', 'f'}.contains(b)) ||
              (a == 'n' &&
                  const <String>{
                    't',
                    'd',
                    'th',
                    's',
                    'z',
                    'ch',
                    'c',
                    'k',
                    'g',
                    'j',
                    'dg',
                  }.contains(b)) ||
              (a == 'ng' && const <String>{'k', 'g', 'th'}.contains(b));
      if (!homorganic) return true;
    }
    if (aNasal && bNasal) return true;
    if ((a == 'l' || a == 'r') && (b == 'l' || b == 'r')) return true;
    if (_isObstruent(a) && _sonorantRank(b) > 0) {
      // 阻塞音+响音只在派生尾 (bl/pl/tr 类, 上面已放行)
      // 与 lv 类 (valve/solve/twelve) 生成。
      if (!(a == 'l' && b == 'v')) return true;
    }
    if (_isStop(a) && _isStop(b)) {
      if (!(b == 't' && const <String>{'p', 'k', 'c', 'b'}.contains(a)) &&
          !(a == 'd' && b == 'g') &&
          !(b == 'z')) {
        return true;
      }
    }
    if (_isFricative(a) && _isFricative(b)) {
      if (!(b == 'th' || (a == 'th' && b == 's') || (a == 'x' && b == 'th'))) {
        return true;
      }
    }
    if (a == 'x' && b != 't' && b != 'th') return true;
  }
  return false;
}

/// B9 i 核判定改生成式音节代数 (删 (onset,nucleus,coda)
/// 三元组枚举表): 核 = 词干 + i。描述形按音节重量与响度
/// 生成: onset 合法性、元音核类 (短/长/r 色/y 核)、coda
/// 响度合法性与重量预算、复杂 onset 与响音 coda 的组合
/// 限制、多音节尾音节的派生后缀生成形。直绑 -i 形与后缀
/// 形共用同一管线同一核判定 (drelchi 直绑拦下,
/// drelchiness 后缀同核拦下; cheesi 生成形放行,
/// cheesiness 照显; costli -li 派生生成, costliness 照显;
/// sli/spri y 核词干生成, slyer/spryness 照显)。
final Map<String, bool> _iCoreCache = <String, bool>{};
bool _iCoreOpaque(String core) {
  final bool? cached = _iCoreCache[core];
  if (cached != null) return cached;
  final bool result = _iCoreOpaqueUncached(core);
  if (_iCoreCache.length >= 4096) _iCoreCache.clear();
  _iCoreCache[core] = result;
  return result;
}

/// C 契约 attestation 证据 (wuse 定版 7870089747): OEWN lemma
/// 只产出 attested 布尔进分析记录, 判定只消费布尔 + 类保持
/// 后缀闭包; 未 attested 决定性形保守, attested 合法形胜
/// (合法误拦优先于 unknown 保守)。词干规范化候选六路
/// 统一同构判定: 茎本身、strip (stem[:-1], il 尾仅
/// len>=5)、stem+y、stem+i admissible; ilbase
/// (stem[:-2]) 与 i2y 仅非决定性形 admissible
/// (B16.1 决定性形同闸), 禁手工加词。
/// B13.2 C5 分类改按词条身份 + 派生形态特征类, 不再尾类
/// 枚举表: 候选须是真词条 (基词本身或规则派生基), 且派生
/// 形态属特征类之一: 静音 e 尾 (辅音+e, bake/grace/tone/
/// abode 类全尾辅音同口径, 不逐尾列)、liquid l 尾音节
/// (model/label/final 类)、th/rt 附属簇尾 (strength/heart
/// 类)、y 尾 (verify/strategy 类)、元音尾 (igloo 类)、
/// i 核+p 尾 (tulip 类)。名词茎 brill/teras 候选尾形不在
/// 特征类内 (ll/s 尾), -liness 派生不豁免保持降级。
bool _attestedStem(String stem, {bool stripL = true}) {
  if (stem.length < 4) return false;
  final Set<String> lemmas = quotaAttestedLemmas();
  final List<String> candidates = <String>[stem];
  // -y 规则派生候选: 原 f/c/g/s 尾与长茎, 加元音首
  // -y 名词茎 (anomy/apathy/enemy/ninety 类 m/n/v/t 尾);
  // l/r 尾茎不加 (famil/velar 类 -liness 保持降级)。
  if (stem.endsWith('f') ||
      stem.endsWith('c') ||
      stem.endsWith('g') ||
      stem.endsWith('s') ||
      stem.length >= 6 ||
      const <String>{'m', 'n', 'v', 't'}.contains(stem[stem.length - 1]) ||
      ('aeiou'.contains(stem[0]) &&
          !stem.endsWith('ll') &&
          stem.endsWith('l'))) {
    candidates.add('${stem}y');
  }
  if (stripL && stem.endsWith('l') && !stem.endsWith('ll')) {
    // B15.1 候选与尾单元同构: il 尾茎 stem[:-1] 把 il
    // 拆成 i+l, base+i 候选仅 len>=5 i 尾真基 admissible
    // (sushi/okapi/alibi 类), len4 base+i (buyi/taxi/kami
    // 类) 不洗白决定性 il 茎; bodil/heartil 靠 stem+y,
    // pupil/nihil 靠茎本身词条, 不受此闸。
    final String stripCandidate = stem.substring(0, stem.length - 1);
    if (!stem.endsWith('il') || stripCandidate.length >= 5) {
      candidates.add(stripCandidate);
    }
    candidates.add('${stem}y');
    candidates.add('${stem}i');
  }
  // B16.1 六路候选统一同构: 茎本身/strip/stem+y/stem+i
  // admissible; ilbase (stem[:-2]) 与 i2y (base i->y)
  // 仅非决定性形 admissible — 决定性 il 茎把 il 拆作
  // 后缀拿基词条给 nonce 茎背书 (bathil/bragil 类),
  // 与 B15.1 strip 洗白同类, 决定性形内无合法独占案例
  // (heartil/bodil 靠 stem+y, pupil/nihil 靠茎本身,
  // sushil/okapil/alibil 靠 len>=5 strip); 非决定性
  // th 簇真基 (earthil/strengthil/warmthil 类 between
  // >=2 grapheme) 靠 ilbase 合法胜, 不误拦。
  if (stem.endsWith('il') &&
      !_decisiveRootTailShape(stem, _nucleiOf(stem))) {
    final String base = stem.substring(0, stem.length - 2);
    candidates.add(base);
    if (base.endsWith('i')) {
      candidates.add('${base.substring(0, base.length - 1)}y');
    }
  }
  bool featureClass(String c) {
    // B14.2 attestation 候选统一 len>=4: il 基/stripL
    // len3 词条 (bel/aba 类) 不洗白决定性 nonce 茎。
    if (c.length < 4) return false;
    final String last = c[c.length - 1];
    final String prev = c[c.length - 2];
    // 静音 e 尾: 辅音 + e (bake/grace/place/tone/abode)。
    if (last == 'e' && !'aeiou'.contains(prev)) return true;
    // liquid l 尾音节 (model/label/final/angel), 双 ll 除外
    // (brill 类名词茎不豁免)。
    if (last == 'l' && prev != 'l') return true;
    // th/rt 附属簇尾 (strength/warmth/heart)。
    if (c.endsWith('th') || c.endsWith('rt')) return true;
    // y 尾派生基 (verify/strategy/homely)。
    if (last == 'y') return true;
    // 元音尾真基 (igloo/epa 类; abal/anel 类 nonce 茎由
    // 根+尾身份核 stripL:false 挡, 不靠长度)。
    if ('aiou'.contains(last)) return true;
    if (last == 'i' && c.length >= 5) return true;
    // g/p 尾词条身份真基 (tulip/debug/setup/bebop 与
    // gaap/nadp/vamp len4 p 尾类, B14.3 下限统一
    // len>=4; 候选本身真词条, nonce p 茎不在词表)。
    if (last == 'g' || last == 'p') return true;
    // 鼻音/r 尾真基 (atom/oven/item/velar 类); s 尾名词茎
    // (teras 类) 与 ll 尾 (brill 类) 不在此列。
    if ('aeiou'.contains(c[0]) && (last == 'm' || last == 'n' || last == 'r')) {
      return true;
    }
    // ng 附属尾真基 (aching/along/using 类 -ing/-ong 派生)。
    if ('aeiou'.contains(c[0]) && c.endsWith('ng')) return true;
    return false;
  }

  // 元音首词条身份: 茎本身是真词条即真基合法胜
  // (eyas/ayah/ubykh/atelier 类尾形不限)。
  if ('aeiou'.contains(stem[0]) &&
      !stem.endsWith('ll') &&
      lemmas.contains(stem)) {
    return true;
  }
  return candidates.any((String c) => featureClass(c) && lemmas.contains(c));
}

/// 决定性根+尾形 (P2 disjoint 边界): 双短核非 r 色、
/// between 单 grapheme、尾 coda 单 grapheme 阻塞音/l/r
/// (静音 e 剥离)。B13.1 元音首茎同属决定性形 (删 onset
/// 非空条件, 不按 onset 枚举): abod/egob 类未 attested
/// 保守, abode/igloo 类 attested 真基合法胜。与合法族
/// 特征级 disjoint:
/// r 色尾核 (L3)、响音簇 between>=2 (L4)、三核、长核
/// 均不在此形; 重叠处 attested 真基合法 pass 胜。
bool _decisiveRootTailShape(String stem, List<(int, int, String)> nuclei) {
  if (nuclei.length != 2) return false;
  final (int, int, String) first = nuclei.first;
  final (int, int, String) last = nuclei.last;
  final bool vowelInitial = first.$1 == 0;
  // 元音首 glide 首核 (awab/ayab 类 w/y between 合并核)
  // 同属决定性形; 辅音首长核仍不在此形。
  final bool glideFirst = vowelInitial &&
      const <String>{'aw', 'ay', 'ew', 'ey', 'ow', 'oy'}.contains(first.$3);
  if (!glideFirst && (first.$3.length != 1 || _isRColored(first.$3))) {
    return false;
  }
  // 元音首尾核 r 色 (abor/odor 类 fc=r) 同属决定性形,
  // r 并入尾核故 coda 为空; attested 真基合法胜。
  final bool rColoredLast = vowelInitial && _isRColored(last.$3);
  if (!rColoredLast && (last.$3.length != 1 || _isRColored(last.$3))) {
    return false;
  }
  final String between = stem.substring(first.$2, last.$1);
  // B14.1 glide 首核 between 0 或 1 grapheme 同属决定性
  // 形 (awab 与 awbab/awthab 类; w/y 已入核, between
  // 为其后辅音 grapheme 含 th/ch/sh)。between>=2
  // 簇生成边界不变 (已知限制)。
  final int betweenLen = _graphemes(between).length;
  if (glideFirst ? betweenLen > 1 : betweenLen != 1) return false;
  String finalCoda = stem.substring(last.$2);
  if (finalCoda.length >= 2 &&
      finalCoda.endsWith('e') &&
      !'aeiou'.contains(finalCoda[finalCoda.length - 2])) {
    finalCoda = finalCoda.substring(0, finalCoda.length - 1);
  }
  final List<String> codaToks = _graphemes(finalCoda);
  if (codaToks.length != (rColoredLast ? 0 : 1)) return false;
  // 元音首决定性形尾 coda 全单 grapheme 类 (含 r/m/n
  // 描述尾, 父头同降级; attested 真基 atom/oven/idol
  // 合法胜)。辅音首 fc=r/m/n 仍描述歧义已知限制。
  if (vowelInitial) return true;
  return _isObstruent(codaToks.single) ||
      codaToks.single == 'l' ||
      codaToks.single == 'r';
}

bool _iCoreOpaqueUncached(String core) {
  if (!core.endsWith('i')) return false;
  final String stem = core.substring(0, core.length - 1);
  // 短词干 (dai/babi/ladi/copi/citi 类 baby/lady/copy/city
  // 派生形, ly 剥离后 dai) 是描述形; 直绑短 -i 形同口径
  // 照显, 不作强形逃逸。
  if (stem.length < 3) return false;
  final List<(int, int, String)> nuclei = _nucleiOf(stem);
  if (nuclei.isEmpty) {
    // y 核词干 (sly/spry/fly/try/cry/dry/spy/sky/scry 类):
    // 词干本身是合法 onset 簇才生成, jtd/zxv/krl 类不生成。
    return !_legalOnset(stem);
  }
  // 静音 e 不计核: price/spice/hope/care/cheese/bounce 类
  // 词干尾辅音+e, 且另有元音核时尾 e 是静音形。
  if (nuclei.length >= 2 &&
      stem.endsWith('e') &&
      nuclei.last.$3 == 'e' &&
      nuclei.last.$2 == stem.length) {
    nuclei.removeLast();
  }
  // C 契约闸门: attested 真基合法胜 (B12.1); 决定性
  // 根+尾形未 attested 保守不透明 (B12.2 fc=l/g/p 网格
  // 与直绑不变式同口径, 后缀形不得洗白 nonce 茎)。
  if (_attestedStem(stem)) return false;
  if (_decisiveRootTailShape(stem, nuclei)) return true;
  // B10.1 -li 派生解析 (brotherliness/motherliness/
  // ugliness/heavenliness/scholarliness/womanliness 类):
  // stem 尾 l 是 -ly 派生后缀, 基词干走完整词干代数
  // (mono+poly 同一管线递归, 不设单核门); 基须辅音尾
  // 或静音 e 尾, 元音尾根+li (vorni/miski/sarni 类)
  // 不解析, 仍走原判定降级。
  // B13.1 -ili 入口同闸门: stem 尾 il 的基 (egobil->egob)
  // 是决定性根+尾 nonce 则整核不透明, 不经 poly -ili
  // 描述分支绕过; family/emily/heartily 基非决定性形。
  if (stem.endsWith('il')) {
    final String ilBase = stem.substring(0, stem.length - 2);
    if (_rootTailNonce(ilBase, _nucleiOf(ilBase))) return true;
  }
  if (stem.endsWith('l') && _liDerivativeDescriptive(stem)) {
    return false;
  }
  // B11.2 根+尾单一管线: stem 尾 l 的 poly fc=l/ll 入口
  // (totipl/tofull 类) 与 -li 基入口共用同一根+尾判定,
  // 基 (stem 去尾 l) 是根+尾 nonce 则整核不透明, 不经
  // -ili/ll 分支绕过; family/civil/homily/comely/italy
  // 类尾音节生成基不在此列。
  if (nuclei.length >= 2 && stem.endsWith('l')) {
    final String base = stem.substring(0, stem.length - 1);
    final List<(int, int, String)> baseNuclei = _nucleiOf(base);
    if (baseNuclei.length >= 2 &&
        base.endsWith('e') &&
        baseNuclei.last.$3 == 'e' &&
        baseNuclei.last.$2 == base.length) {
      baseNuclei.removeLast();
    }
    if (_rootTailNonce(base, baseNuclei)) return true;
  }
  if (nuclei.length == 1) {
    return !_monoStemDescriptive(stem, nuclei.single);
  }
  return !_polyStemDescriptive(stem, nuclei);
}

bool _onsetOk(String onset) =>
    onset.isEmpty ||
    onset.length == 1 ||
    _digraphOnsets.contains(onset) ||
    _legalOnset(onset);

/// -li 派生基生成 (B10.1): base = stem 去尾 l, base 须
/// 辅音尾或静音 e 尾 (love/safe/shape/cheese 类), 元音
/// 尾 (vorni/miski/sarni/threli 类根+li) 不解析; base
/// 按完整词干代数 _stemDescriptive 判定, 基不生成则
/// -li 形降级 (drelli 基 drel、snarpli 基 snarp 类)。
bool _liDerivativeDescriptive(String stem) {
  if (stem.length < 3) return false;
  final String base = stem.substring(0, stem.length - 1);
  final String last = base[base.length - 1];
  if ('aiou'.contains(last)) return false;
  if (last == 'e' &&
      (base.length < 3 ||
          'aeiou'.contains(base[base.length - 2]) ||
          // 静音 e 基须另有元音核 (love/safe/shape/
          // cheese 类); dre/be 类单核 e 尾不解析
          // (drelies 复数链同核降级)。
          _nucleiOf(base).length < 2)) {
    return false;
  }
  return _stemDescriptive(base);
}

/// 根+尾 nonce 单一判定 (B11.2): 双核、首核短单非 r 色、
/// between 单 grapheme、尾核短单非 r 色、尾 coda 单
/// grapheme 阻塞音或 l/r, 且尾音节类不生成 (zorab/
/// torap/toral/torip/toful/tomag/toture 类)。-li 基
/// 代数与 poly fc=l/ll 入口共用此判定, 不再一处拦
/// 一处放。woman/heaven/garden 类尾鼻音、brother/
/// scholar 类 r 色尾核、captain 类长尾核、poet/lion
/// 类空 between 不在此列。
bool _rootTailNonce(String stem, List<(int, int, String)> nuclei) {
  // C 契约: 决定性形 + 未 attested = nonce; attested 真基
  // (model/legal/dosage 类) 合法胜。尾音节类生成表已删
  // (C4/C7 去配对枚举), 不再按 onset/核/between 配对放行。
  return _decisiveRootTailShape(stem, nuclei) &&
      !_attestedStem(stem, stripL: false);
}

/// 完整词干代数 (B10.1 -li 基): 单核走 mono 基代数
/// (coda 重量生成, ug/warmth/depth 类), 多核走音节
/// 代数 (首 onset 合法、between 簇 coda+onset 分割
/// 生成、尾 coda 重量生成; brother/heaven/scholar/
/// soldier/coward/woman/captain/gentleman 类 r 色尾
/// 音节、响音簇 between、阻塞音+响音 coda 基均生成)。
bool _stemDescriptive(String stem) {
  if (stem.length < 2) return false;
  if (_attestedStem(stem, stripL: false)) return true;
  final List<(int, int, String)> nuclei = _nucleiOf(stem);
  if (nuclei.isEmpty) return _legalOnset(stem);
  if (nuclei.length >= 2 &&
      stem.endsWith('e') &&
      nuclei.last.$3 == 'e' &&
      nuclei.last.$2 == stem.length) {
    nuclei.removeLast();
  }
  if (nuclei.length == 1) {
    return _monoBaseDescriptive(stem, nuclei.single);
  }
  final String onset = stem.substring(0, nuclei.first.$1);
  if (!_onsetOk(onset)) return false;
  for (int i = 0; i + 1 < nuclei.length; i++) {
    final String between = stem.substring(nuclei[i].$2, nuclei[i + 1].$1);
    if (!_betweenClusterOk(between, nuclei[i].$3, nuclei[i + 1].$3)) {
      return false;
    }
  }
  final (int, int, String) last = nuclei.last;
  String finalCoda = stem.substring(last.$2);
  if (finalCoda.length >= 2 &&
      finalCoda.endsWith('e') &&
      !'aeiou'.contains(finalCoda[finalCoda.length - 2])) {
    finalCoda = finalCoda.substring(0, finalCoda.length - 1);
  }
  final List<String> codaToks = _graphemes(finalCoda);
  if (codaToks.length > 2) return false;
  if (finalCoda.isNotEmpty &&
      !_legalCoda(finalCoda) &&
      !_obstruentLiquidCoda(finalCoda) &&
      finalCoda.length != 1) {
    return false;
  }
  if (_illegalCoda(finalCoda) && !_legalCodas.contains(finalCoda)) {
    return false;
  }
  // r 色尾音节重量: 尾簇只生成 st/th 附属 (harvest/
  // forest 类尾 st, brother/scholar 尾空, soldier 尾 r)。
  if (_isRColored(last.$3) && codaToks.length >= 2) {
    return const <String>{'st', 'mth', 'lth', 'rth', 'ngth', 'lfth'}
        .contains(finalCoda);
  }
  // 根+尾形基不生成: 与 poly fc=l 入口共用单一判定
  // _rootTailNonce (尾音节类 -age/-ture/-il/-el/-al/-ar
  // 生成基除外, B11.1)。
  if (_rootTailNonce(stem, nuclei)) return false;
  // 尾短核簇 coda 只生成 nt/st/nd 附属类 (harvest/
  // judgment/husband 类); toremb e+mb、torans a+ns、
  // toratr a+tr、torenc e+nc 类根+尾不生成。
  if (last.$3.length == 1 &&
      !_isRColored(last.$3) &&
      codaToks.length == 2 &&
      !_obstruentLiquidCoda(finalCoda) &&
      !const <String>{'nt', 'st', 'nd'}.contains(finalCoda)) {
    return false;
  }
  // e+e 响音 between + m 尾根形不生成 (velem/torem
  // 类; golem/harem/problem/system/item 类首核非 e
  // 或 between 非响音不在此列)。
  if (nuclei.length == 2 &&
      nuclei.first.$3 == 'e' &&
      last.$3 == 'e' &&
      finalCoda == 'm') {
    final String between = stem.substring(nuclei.first.$2, nuclei.last.$1);
    if (const <String>{'l', 'r'}.contains(between)) return false;
  }
  return true;
}

/// between 簇生成 (B10.1): 单 grapheme/双写、整簇 onset
/// (thr/shr/chr/scr/str/spl/spr/bl/br 类, mithril/
/// nobleman 类)、整簇 coda (ng/st 类, stranger/
/// eastern 类)、coda+onset 分割 (ld/rd/nt/pt/st/rt/
/// lth 类, soldier/garden/captain/heartily 类) 均按
/// onset/coda 类生成, 不查词表; 空 between 只在长核/
/// r 色核相邻时生成 (coward ow+ar、poet/lion 类)。
bool _betweenClusterOk(String between, String prevNuc, String nextNuc) {
  if (between.isEmpty) {
    // 元音相邻 (hiatus): 长核/r 色核相邻 (coward ow+ar)
    // 与 i/o 起首相邻 (poet o+e、lion/senior i+o 类)
    // 生成; a+o 类短核相邻 (kaon 类) 不生成。
    return _isLongNucleus(prevNuc) ||
        _isRColored(prevNuc) ||
        _isLongNucleus(nextNuc) ||
        _isRColored(nextNuc) ||
        prevNuc == 'y' ||
        nextNuc == 'y' ||
        (const <String>{'i', 'o'}.contains(prevNuc) &&
            const <String>{'a', 'e', 'o'}.contains(nextNuc)) ||
        (prevNuc == 'u' && const <String>{'a', 'e'}.contains(nextNuc));
  }
  final List<String> toks = _graphemes(between);
  if (toks.length == 1) return true;
  if (toks.length == 2 && toks[0] == toks[1]) return true;
  if (toks.length > 4) return false;
  if (toks.length <= 3 && _legalOnset(between)) return true;
  if (toks.length <= 2 && _legalCoda(between) && !_illegalCoda(between)) {
    return true;
  }
  for (int i = 1; i < toks.length; i++) {
    final String left = toks.sublist(0, i).join();
    final String right = toks.sublist(i).join();
    if (i > 2) continue;
    // 派生尾簇作左 coda (judgment dgm = dg+m 类)。
    final bool leftOk =
        (_legalCoda(left) || _obstruentLiquidCoda(left) || left.length == 1) &&
                (!_illegalCoda(left) || _legalCodas.contains(left)) ||
            const <String>{
              'dg',
              'thm',
              'mbl',
              'ndl',
              'ngr',
              'ntr',
              'ppl',
              'mpl',
              'stl',
              'ntl',
              'dl',
              'nl',
              'rdl',
              'ldl',
              'ngl',
              'rthl',
            }.contains(left);
    if (leftOk && _onsetOk(right)) {
      return true;
    }
  }
  return false;
}

/// mono 基代数 (B10.1): onset 合法、coda 按重量生成
/// (ug 单 coda、warmth/depth/breadth th 附属簇、
/// saint/paint 鼻音簇、health/field 响音簇、grand/
/// blind/blond 复杂 onset+鼻音簇类); 复杂 onset+短核
/// +单 l coda (drel/threl/kwil/bral 类) 与 r 色核簇
/// coda 非 st/th 附属 (gorp/norp/gorpth 类) 不生成。
bool _monoBaseDescriptive(String stem, (int, int, String) nucleus) {
  final String onset = stem.substring(0, nucleus.$1);
  final String nuc = nucleus.$3;
  String coda = stem.substring(nucleus.$2);
  if (coda.length >= 2 &&
      coda.endsWith('e') &&
      !'aeiou'.contains(coda[coda.length - 2])) {
    coda = coda.substring(0, coda.length - 1);
  }
  if (!_onsetOk(onset)) return false;
  if (_illegalCoda(coda) && !_legalCodas.contains(coda)) return false;
  final List<String> codaToks = _graphemes(coda);
  final bool codaOk = coda.isEmpty ||
      coda.length == 1 ||
      _legalCoda(coda) ||
      _obstruentLiquidCoda(coda) ||
      const <String>{
        'ngr',
        'ndl',
        'mbl',
        'ppl',
        'mpl',
        'pl',
        'ntr',
        'dg',
        'thm',
        'stl',
        'ntl',
        'rthl',
        'ngl',
        'ldl',
        'rdl',
        'll',
        'rr',
        'dl',
        'nl',
      }.contains(coda);
  if (!codaOk) return false;
  if (codaToks.length > 3) return false;
  // 复杂 onset + 短核 + 单 l coda 不生成 (drel/threl/
  // kwil/bral/sclil 类根+尾; full/dull 简单 onset 与
  // droll 双写 ll 不在此列)。
  if (_graphemes(onset).length >= 2 &&
      !_isLongNucleus(nuc) &&
      !_isRColored(nuc) &&
      coda == 'l') {
    return false;
  }
  if (coda.endsWith('l') && stem.length >= 4) {
    if (_obstruentLiquidOnset(onset) &&
        !_isLongNucleus(nuc) &&
        !_isRColored(nuc) &&
        (coda.startsWith('l') || coda.startsWith('r')) &&
        coda != 'll') {
      return false;
    }
    final String base = stem.substring(0, stem.length - 1);
    return _stemDescriptive(base) ||
        const <String>{'rthl', 'ntl', 'ldl', 'rdl', 'stl', 'ngl'}
            .contains(coda);
  }
  if (_isRColored(nuc)) {
    if (codaToks.length >= 2) {
      return (coda == 'st' &&
              (onset.length <= 1 || _digraphOnsets.contains(onset))) ||
          const <String>{'mth', 'lth', 'rth', 'ngth', 'lfth', 'ndth'}
              .contains(coda);
    }
    return _rColoredMonoDescriptive(onset, nuc, coda, codaToks);
  }
  if (_isLongNucleus(nuc)) {
    if (codaToks.length > 2) {
      return const <String>{'ngth', 'lfth', 'ndth'}.contains(coda);
    }
    if (codaToks.length == 2 && _sonorantRank(codaToks.first) > 0) {
      // 鼻音簇长核后整族生成 (saint/paint/joint/count/
      // sound 类); 响音簇只 ea/ie/ui 核后生成 (health/
      // field/build 类, hoolb/quilb 类不生成)。
      if (codaToks.first == 'm' ||
          codaToks.first == 'n' ||
          codaToks.first == 'ng') {
        return true;
      }
      if (nuc == 'ou') {
        return const <String>{'nt', 'nd', 'nc', 'rt', 'rc', 'rs', 'ld'}
            .contains(coda);
      }
      if (nuc == 'ow') return coda == 'wth';
      if (!const <String>{'ea', 'ie', 'ui'}.contains(nuc)) return false;
      if (nuc == 'ui' &&
          !(coda == 'ld' && onset != 'qu' && onset != 'q' || coda == 'lt')) {
        return false;
      }
      // ea 核响音簇按 coda 类生成 (health lth、heart
      // rt、learn/earn rn、heard/beard rd 类)。
      if (nuc == 'ea' &&
          !const <String>{'lth', 'rt', 'rn', 'rd', 'rth'}.contains(coda)) {
        return false;
      }
      if (nuc == 'ie' && !(coda == 'ld' || coda == 'nd')) return false;
    }
    return true;
  }
  if (_obstruentLiquidOnset(onset) &&
      codaToks.length >= 2 &&
      (codaToks.first == 'l' || codaToks.first == 'r')) {
    return false;
  }
  if (onset == 'v' &&
      codaToks.length >= 2 &&
      _sonorantRank(codaToks.first) > 0 &&
      coda != 'lv') {
    return false;
  }
  if (coda == 'x') return true;
  if (codaToks.length >= 3) {
    return const <String>{'ngth', 'lfth', 'mpt', 'mps', 'lpt', 'ndth'}
        .contains(coda);
  }
  return true;
}

