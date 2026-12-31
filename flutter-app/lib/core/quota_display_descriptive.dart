part of 'quota_display.dart';

bool _monoStemDescriptive(String stem, (int, int, String) nucleus) {
  final String onset = stem.substring(0, nucleus.$1);
  final String nuc = nucleus.$3;
  String coda = stem.substring(nucleus.$2);
  // 静音 e: price/spice/wire/hope/care/cheese/bounce 类
  // coda 尾 e 不计 (ce->c, nce->nc, re->r/空)。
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

  // -li 派生生成 (costly/earthly/ghostly/godly/kingly/
  // lordly/manly/saintly/worldly/friendly/humbly/supply/
  // comply/reply/fully/dully/bully/folly/jolly 类): 词干
  // 尾 l 是派生后缀, 基词干按同一代数判定; 复杂阻塞音+
  // 响音 onset + 短元音 + 响音 coda 的 drelli/threlli/
  // kwilli 类根+尾不生成。
  if (coda.endsWith('l') && stem.length >= 4) {
    if (_obstruentLiquidOnset(onset) &&
        !_isLongNucleus(nuc) &&
        !_isRColored(nuc) &&
        (coda.startsWith('l') || coda.startsWith('r'))) {
      return false;
    }
    // 基词干须本身生成 (snarpli 基 snarp 不生成); B10.1
    // 基走完整词干代数 (mono+poly 同一管线, 不设单核
    // 门); earthli/saintli/worldli/lordli 类基尾簇
    // rth/nt/ld/rd 与 -li 叠加的 rthl/ntl/ldl/rdl
    // 派生重量形放行。
    final String base = stem.substring(0, stem.length - 1);
    final bool baseOk = _stemDescriptive(base);
    return baseOk ||
        const <String>{'rthl', 'ntl', 'ldl', 'rdl', 'stl', 'ngl'}
            .contains(coda);
  }
  // -ri 派生生成 (entry/country/angry/hungry 类): 词干尾
  // r 是派生后缀, 基词干尾簇合法才生成; flubbr 类复杂
  // onset + 短元音 + 双写尾不生成。
  if (coda.endsWith('r') && codaToks.length >= 3) {
    if (_obstruentLiquidOnset(onset) && !_isLongNucleus(nuc)) {
      return false;
    }
    return true;
  }

  if (_isRColored(nuc)) {
    // r 色核 th 附属簇与 mono 基同口径 (warmth mth 类,
    // B11.1; gorpth 类 pth 不在此列)。
    if (codaToks.length >= 2) {
      return (coda == 'st' &&
              (onset.length <= 1 || _digraphOnsets.contains(onset))) ||
          const <String>{'mth', 'lth', 'rth', 'ngth', 'lfth', 'ndth'}
              .contains(coda);
    }
    return _rColoredMonoDescriptive(onset, nuc, coda, codaToks);
  }
  if (_isLongNucleus(nuc)) {
    // 长元音核重量预算: coda 至多 2 grapheme; 响音+阻塞音
    // coda 只在 ea/ie/ui 核后生成 (health/field/build/
    // guilt 类), oo/ou/ow/ai/oa/oi/au/ew/ei 核后响音簇
    // 不生成 (hoolbi/quilbi 类根+尾)。
    if (codaToks.length > 2) return false;
    if (codaToks.length == 2 && _sonorantRank(codaToks.first) > 0) {
      if (!const <String>{'ea', 'ie', 'ui', 'ou', 'ow'}.contains(nuc)) {
        return false;
      }
      if (nuc == 'ow') return coda == 'wth';
      // ou 核响音簇按 coda 类生成 (count nt、sound nd、
      // bounce nc、court rt、source rc、course rs、
      // could ld 类, B10.1 courtier 基)。
      if (nuc == 'ou' &&
          !const <String>{'nt', 'nd', 'nc', 'rt', 'rc', 'rs', 'ld'}
              .contains(coda)) {
        return false;
      }
      // ui 核响音簇只生成 ld/lt (build/guild/guilt/quilt/
      // built), qu onset 只生成 lt (quilt), quilbi/quilchi/
      // quildi 类不生成; ea 响音簇按 coda 类生成
      // (health lth、heart rt、learn rn、heard rd,
      // B10.1); ie 只生成 ld/nd (field/shield/friend/
      // fiend)。
      if (nuc == 'ui' &&
          !(coda == 'ld' && onset != 'qu' && onset != 'q' || coda == 'lt')) {
        return false;
      }
      if (nuc == 'ea' &&
          !const <String>{'lth', 'rt', 'rn', 'rd', 'rth'}.contains(coda)) {
        return false;
      }
      if (nuc == 'ie' && !(coda == 'ld' || coda == 'nd')) return false;
    }
    return true;
  }
  // 短元音核 (a/e/i/o/u/y):
  // 复杂阻塞音+响音 onset 后响音起首 coda 簇不生成
  // (drelchi/threlchi/kwilchi/krelpshi 类根+尾; scalpi/
  // sculpti/skulki/squelchi 的 s 簇 onset 与 clampi/
  // plumpy/glimpsy/fringy/branchy/trenchy 的鼻音起首
  // coda 不在此列)。
  if (_obstruentLiquidOnset(onset) &&
      codaToks.length >= 2 &&
      (codaToks.first == 'l' || codaToks.first == 'r')) {
    return false;
  }
  // v onset 后响音簇只生成 lv (valve/solve/twelve 类),
  // velbi/velpi/velchi 类根+尾不生成。
  if (onset == 'v' &&
      codaToks.length >= 2 &&
      _sonorantRank(codaToks.first) > 0 &&
      coda != 'lv') {
    return false;
  }
  if (coda == 'x') return true;
  // coda 重量预算: 3+ grapheme 只生成派生尾 (上 -li/-ri)
  // 与附属链 ngth/lfth/mpt/mps/lpt (length/twelfth/
  // tempt/glimpse/sculpt 类); miskti 类阻塞音三连不生成。
  if (codaToks.length >= 3) {
    return const <String>{'ngth', 'lfth', 'mpt', 'mps', 'lpt'}.contains(coda);
  }
  return true;
}

/// r 色元音单音节生成: r 色核本身占重量, coda 至多 1
/// grapheme (st 附属 worst/first/burst/thirst 除外);
/// sarnbi/gorppi 类根+尾 coda 2+ grapheme 不生成。单
/// coda 按尾音类生成 onset/核组合 (herb/curb/verb/garb/
/// barb/carb/orb/blurb, sharp/carp/harp/tarp/warp/corp/
/// burp/slurp/chirp/twirp, storm/squirm/form/norm/dorm/
/// worm/term/germ/firm/farm/harm/charm/warm, horse/nurse/
/// terse/verse/purse/curse/worse/sparse, spark/stark/
/// snark/park/dark/bark/lark/mark/shark/fork/pork/cork/
/// stork/work/clerk/jerk/perk/kirk/dirk/smirk/burk/lurk/
/// murk/turk, scurv/serve/nerve/curve/swerve, scarce/
/// force, tardi/sturdi/word/lord/cord/ford/sword/ward/
/// hard/card/yard/lard/bard/nerd/herd/bird/third/curd/
/// turd, dwarf/scarf/wharf/turf/surf/serf, hearty/party/
/// dirty/thirty/forty/sport/short/sort/port/fort/wart/
/// heart/part/chart/start/smart/dart/cart/fart/mart/tart/
/// hurt/curt/blurt/flirt/shirt/skirt/squirt/dirt/pert,
/// north/forth/torch/porch/scorch/harsh/marsh/march/arch/
/// starch/perch/church/birch/lurch, snarl/snare/blare/
/// flare/scare/spare/stare/share/care/dare/fare/hare/mare/
/// pare/rare/tare/ware/bare/char/scar/star/far/jar/bar/
/// car/tar/war/blur/slur/spur/fur/cur, sorry/hurry/merry/
/// carry/cherry/berry/worry/furry/blurry/starry, barn/
/// darn/fern/stern/turn/burn/churn/warn/yarn/corn/horn/
/// morn/torn/worn/born 类); zorbi/torbi/flurpi/blorpi/
/// snarbi/tormi/flurmi/blormi/snarmi/torsi/flursi/blorsi/
/// snarsi 类 onset/核/尾音组合不生成。
bool _rColoredMonoDescriptive(
    String onset, String nuc, String coda, List<String> codaToks) {
  if (onset == 'z') return false;
  if (codaToks.length >= 2) {
    return coda == 'st' &&
        (onset.length <= 1 || _digraphOnsets.contains(onset));
  }
  if (coda.isEmpty) return true;
  final bool liquidOnset = _obstruentLiquidOnset(onset);
  final bool sCluster = _sClusterOnset(onset);
  switch (coda) {
    case 'b':
      if (liquidOnset && onset != 'bl') return false;
      if (sCluster) return false;
      return nuc != 'or' || onset.isEmpty;
    case 'p':
      if (liquidOnset && onset != 'sl' && onset != 'tw') return false;
      if (sCluster && onset != 'sl') return false;
      return nuc != 'or' || onset == 'c';
    case 'm':
      if (liquidOnset || onset == 'sn' || onset == 'sm') return false;
      if (nuc == 'or') {
        return const <String>{'f', 'n', 'd', 'w', 'st'}.contains(onset);
      }
      if (nuc == 'er') return const <String>{'t', 'g'}.contains(onset);
      if (nuc == 'ir') return const <String>{'f', 'squ'}.contains(onset);
      if (nuc == 'ar') {
        return const <String>{'f', 'h', 'ch', 'w'}.contains(onset);
      }
      return false;
    case 's':
      if (liquidOnset || onset == 'sn' || onset == 'sm') return false;
      if (nuc == 'or') return const <String>{'h', 'w'}.contains(onset);
      if (nuc == 'ur') return const <String>{'n', 'p', 'c'}.contains(onset);
      if (nuc == 'er') return const <String>{'t', 'v'}.contains(onset);
      if (nuc == 'ar') return const <String>{'sp', 'sc'}.contains(onset);
      return false;
    case 'g':
      // -arge 尾音节类 (large/charge/barge/marge/targe 类,
      // B11.1; zarge/varge 类不生成)。
      if (nuc == 'ar') {
        return const <String>{'l', 'ch', 'b', 'm', 't'}.contains(onset);
      }
      if (nuc == 'or') return const <String>{'f', 'g'}.contains(onset);
      if (nuc == 'ur') return const <String>{'p', 's', ''}.contains(onset);
      if (nuc == 'er') return const <String>{'v', 'm', 's'}.contains(onset);
      return false;
    case 'k':
      if (nuc == 'ar') {
        return const <String>{
          'p',
          'd',
          'b',
          'l',
          'm',
          'sh',
          'st',
          'sn',
          'sc',
          'sp',
        }.contains(onset);
      }
      if (nuc == 'or') {
        return const <String>{'f', 'p', 'c', 'st', 'w'}.contains(onset);
      }
      if (nuc == 'er') return const <String>{'cl', 'j', 'p'}.contains(onset);
      if (nuc == 'ir') {
        return const <String>{'k', 'd', 'sm', 'q', 'qu'}.contains(onset);
      }
      if (nuc == 'ur') {
        return const <String>{'b', 'l', 'm', 't'}.contains(onset);
      }
      return false;
    case 'v':
      if (nuc == 'er') return const <String>{'s', 'n', 'sw'}.contains(onset);
      if (nuc == 'ur') return const <String>{'c', 'sc'}.contains(onset);
      if (nuc == 'ar') return const <String>{'c', 'st'}.contains(onset);
      return false;
    case 'z':
      return false;
    case 'c':
      return (nuc == 'ar' && onset == 'sc') ||
          (nuc == 'or' && onset == 'f') ||
          (nuc == 'er' && onset == 'm');
    case 'd':
      if (nuc == 'ar') {
        return const <String>{'t', 'w', 'h', 'c', 'y', 'l', 'b'}
            .contains(onset);
      }
      if (nuc == 'or') {
        return const <String>{'w', 'l', 'c', 'f', 'sw'}.contains(onset);
      }
      if (nuc == 'er') return const <String>{'n', 'h'}.contains(onset);
      if (nuc == 'ir') return const <String>{'b', 'th'}.contains(onset);
      if (nuc == 'ur') return const <String>{'c', 't', 'st'}.contains(onset);
      return false;
    case 'f':
    case 'ph':
      if (nuc == 'ar') return const <String>{'dw', 'sc', 'wh'}.contains(onset);
      if (nuc == 'ur') return const <String>{'t', 's'}.contains(onset);
      if (nuc == 'er') return const <String>{'s', 'p'}.contains(onset);
      if (nuc == 'or') return onset == 'm';
      return false;
    case 't':
      if (nuc == 'ar') {
        return const <String>{
          'p',
          'h',
          'ch',
          'st',
          'sm',
          'd',
          'c',
          'f',
          'm',
          't',
          'w',
        }.contains(onset);
      }
      if (nuc == 'or') {
        return const <String>{'f', 'sp', 'sh', 's', 'p', 'm'}.contains(onset);
      }
      if (nuc == 'er') return onset == 'p';
      if (nuc == 'ir') {
        return const <String>{'d', 'f', 'sh', 'sk', 'squ'}.contains(onset);
      }
      if (nuc == 'ur') return const <String>{'h', 'c', 'bl'}.contains(onset);
      return false;
    case 'th':
      return const <String>{'or', 'ar', 'ir'}.contains(nuc) &&
          const <String>{'n', 'f', 'w', 'b', 'm', 'g'}.contains(onset);
    case 'ch':
      if (nuc == 'or') return const <String>{'t', 'p', 'sc'}.contains(onset);
      if (nuc == 'ar') return const <String>{'m', '', 'st'}.contains(onset);
      if (nuc == 'er') return onset == 'p';
      if (nuc == 'ur') return onset == 'ch';
      if (nuc == 'ir') return onset == 'b';
      return false;
    case 'sh':
      return nuc == 'ar' && const <String>{'h', 'm'}.contains(onset);
    case 'l':
    case 'r':
    case 'n':
      return true;
    case 'ng':
      return false;
    default:
      return false;
  }
}

/// 多音节词干生成: 尾音节按派生后缀类生成 (尾 coda 类 +
/// 尾元音类 + 尾 onset 类 + 前置音节重量), 不查词表。
/// -ili (family/sicily/emily/cecily/verily/merrily/
/// happily/easily/busily/lazily/cozily/dizzily/sillily/
/// jollily) 与 -ly/-oly (italy/anomaly/monopoly/
/// melancholy/neighborly/orderly), -ami/-emy/-omy
/// (origami/salami/tsunami/enemy/academy/anatomy/
/// economy/astronomy), -cribe/-sorb/-turb (describe/
/// absorb/disturb/perturb/suburb), -asy/-esy/-ousy
/// (fantasy/courtesy/jealousy/heresy), -acy (accuracy/
/// privacy/delicacy/intimacy/legacy/diplomacy), -ency
/// (agency/urgency/currency/frequency/emergency), -ogy
/// (biology/strategy/energy/allergy), -athy (sympathy/
/// apathy/empathy/antipathy/telepathy), -ony/-any
/// (symphony/harmony/ceremony/company/accompany/irony),
/// -ify (verify/identify/classify/simplify/qualify/
/// modify/notify), -ory/-ery (history/mystery/victory/
/// factory/memory/category), -ply/-mbly/-fully/-try/
/// -stry/-edge (multiply/assembly/awfully/poetry/
/// symmetry/geometry/industry/ministry/registry/
/// chemistry/forestry/knowledge/acknowledge), -ity
/// (quality/identity/activity/ninety), -brary/-fari
/// (library/safari) 类生成; threlami/vornili/miskili/
/// sarnili/threlili/torabi/velosi/zoragi 类根+尾尾音节
/// 组合不生成。
bool _polyStemDescriptive(String stem, List<(int, int, String)> nuclei) {
  final (int, int, String) last = nuclei.last;
  final String firstNuc = nuclei.first.$3;
  final String finalNuc = last.$3;
  String finalCoda = stem.substring(last.$2);
  if (finalCoda.length >= 2 &&
      finalCoda.endsWith('e') &&
      !'aeiou'.contains(finalCoda[finalCoda.length - 2])) {
    finalCoda = finalCoda.substring(0, finalCoda.length - 1);
  }
  if (_illegalCoda(finalCoda)) return false;
  final (int, int, String) prev = nuclei[nuclei.length - 2];
  final String between = stem.substring(prev.$2, last.$1);
  // 尾音节 onset: 前一核与尾核之间辅音串的尾段 (最大
  // onset 原则, scr/str/spl/spr/thr/shr 三 grapheme 簇
  // 与 digraph/双辅音 onset 整段取)。
  String finalOnset = '';
  if (between.isNotEmpty) {
    final List<String> toks = _graphemes(between);
    if (toks.length >= 3 &&
        const <String>{'scr', 'str', 'spl', 'spr', 'thr', 'shr'}
            .contains(toks.sublist(toks.length - 3).join())) {
      finalOnset = toks.sublist(toks.length - 3).join();
    } else if (toks.length >= 2 && toks[toks.length - 2] == toks.last) {
      finalOnset = toks.last;
    } else if (toks.length >= 2 &&
        _legalOnset(toks.sublist(toks.length - 2).join())) {
      finalOnset = toks.sublist(toks.length - 2).join();
    } else {
      finalOnset = toks.last;
    }
  }
  final String onset = stem.substring(0, nuclei.first.$1);
  final bool simpleOnset = onset.length <= 1 || _digraphOnsets.contains(onset);
  switch (finalCoda) {
    case 'l':
      if (finalNuc == 'i') {
        // -ili: 首核非 r 色, 首 onset 简单/digraph/空;
        // B10.1 between 簇按 onset 类生成: 单 grapheme/
        // 双写、thr/shr/chr 三 grapheme 簇、响音+阻塞
        // 音簇 (heartily rt/healthily lth/lengthily
        // ngth 类); 阻塞音簇 between (miskili sk 类)
        // 与 r 色首核 (vornili/sarnili 类) 不生成。
        final List<String> betweenToks = _graphemes(between);
        // B11.1 基尾簇 between 按类生成: th 附属簇
        // (north rth/warmth rmth/depth pth/breadth dth/
        // strength ngth/growth wth/stealth lth 类) 与
        // 响音+阻塞音簇 (heartily rt 类); r 色首核只在
        // 此类 between 下生成, 单 grapheme between 的
        // vornili/sarnili 类仍不生成; 阻塞音簇 between
        // (miskili sk 类) 不生成。
        final bool thAppendix = between.endsWith('th') &&
            betweenToks.length >= 2 &&
            betweenToks.length <= 3 &&
            _legalCoda(between) &&
            !_illegalCoda(between);
        final bool sonorantCluster = betweenToks.length >= 2 &&
            betweenToks.length <= 3 &&
            _sonorantRank(betweenToks.first) > 0 &&
            betweenToks.skip(1).every(_isObstruent);
        // C4 th 去配对枚举: th 附属/响音簇 between 不再按
        // 核+簇配对放行; 基 attested (strength/warmth/
        // heart 类) 才生成, nonce th 簇 (bormthili 类)
        // 与元音尾 -li (gorpthili 类) 不生成。
        final bool clusterBaseOk = _attestedStem(stem);
        final bool betweenOk =
            (betweenToks.length == 1 && (between != 'th' || clusterBaseOk)) ||
                (betweenToks.length == 2 && betweenToks[0] == betweenToks[1]) ||
                const <String>{'thr', 'shr', 'chr'}.contains(between) ||
                ((thAppendix || sonorantCluster) && clusterBaseOk);
        // 复杂 onset 只在 th 附属/响音簇 between 下生成
        // (breadth/strength/growth/stealth 类), 单
        // grapheme between 的 threlili 类仍不生成; r 色
        // 首核+th between (north/mirth 类) 生成, t/v/z
        // onset 根+尾不生成。
        final bool onsetOk = simpleOnset ||
            (_onsetOk(onset) &&
                ((thAppendix || sonorantCluster || between == 'th') &&
                    clusterBaseOk));
        final bool thBetween = between == 'th' &&
            clusterBaseOk &&
            simpleOnset &&
            !const <String>{'t', 'v', 'z'}.contains(onset);
        return betweenOk &&
            onsetOk &&
            (!_isRColored(firstNuc) ||
                ((thAppendix || sonorantCluster) && clusterBaseOk) ||
                thBetween);
      }
      if (finalNuc == 'a') {
        return nuclei.length >= 3 ||
            const <String>{'t', 'm', 'p', 'ch'}.contains(finalOnset);
      }
      if (finalNuc == 'o') {
        return nuclei.length >= 3 &&
            const <String>{'p', 'ch', 'm'}.contains(finalOnset);
      }
      if (_isRColored(finalNuc)) {
        return const <String>{'b', 'd'}.contains(finalOnset);
      }
      if (finalNuc == 'e') {
        // -ely (lonely/lovely/lively/timely/homely/comely/
        // shapely/stately 类) 尾音节生成。
        return const <String>{'n', 'v', 'm', 'p', 't'}.contains(finalOnset);
      }
      return false;
    case 'm':
      if (finalNuc == 'e') {
        return const <String>{'n', 'd'}.contains(finalOnset);
      }
      if (finalNuc == 'o') {
        return const <String>{'t', 'n'}.contains(finalOnset);
      }
      if (finalNuc == 'a') {
        // -ami 借词形: 全开音节, 简单 onset, 前置核
        // a/o/u/i (origami/salami/tsunami); threlami/
        // torami/velami 类不生成。
        return (simpleOnset || onset == 'ts') &&
            const <String>{'g', 'l', 'n'}.contains(finalOnset) &&
            !const <String>{
              'e',
              'ea',
              'ee',
              'ai',
              'ay',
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
              'ie',
              'ei',
              'ey'
            }.contains(firstNuc) &&
            !_isRColored(firstNuc);
      }
      return false;
    case 'b':
      return (finalNuc == 'i' && finalOnset == 'scr') ||
          (finalNuc == 'or' && finalOnset == 's') ||
          (finalNuc == 'ur' && const <String>{'t', ''}.contains(finalOnset));
    case 's':
      if (finalNuc == 'a') return finalOnset == 't';
      if (finalNuc == 'e') {
        return finalOnset == 't' || (finalOnset == 'r' && firstNuc == 'e');
      }
      if (finalNuc == 'ou') return finalOnset == 'l';
      return false;
    case 'c':
      return finalNuc == 'a' &&
          (nuclei.length >= 3 ||
              const <String>{'v', 'c', 'm', 'g'}.contains(finalOnset));
    case 'nc':
    case 'ns':
      return finalNuc == 'e' &&
          (finalOnset == 'g' ||
              finalOnset == 'qu' ||
              (finalOnset == 'r' && firstNuc == 'ur'));
    case 'g':
      if (finalNuc == 'o') {
        return finalOnset == 'l' && (nuclei.length >= 3 || firstNuc == 'o');
      }
      if (finalNuc == 'e') return finalOnset == 't';
      if (finalNuc == 'er') {
        return const <String>{'n', 'l'}.contains(finalOnset);
      }
      return false;
    case 'n':
      if (finalNuc == 'i') {
        final List<String> betweenToks = _graphemes(between);
        final bool betweenOk = betweenToks.length == 1 ||
            (betweenToks.length == 2 && betweenToks[0] == betweenToks[1]);
        return betweenOk &&
            const <String>{'k', 't', 'ch', 'gu', 'n'}.contains(finalOnset) &&
            !_isRColored(firstNuc);
      }
      if (finalNuc == 'o') {
        return const <String>{'m', 'ph', 'b', 'g', 'n'}.contains(finalOnset) ||
            (finalOnset == 'l' &&
                const <String>{'o', 'e'}.contains(firstNuc)) ||
            (finalOnset == 'r' && firstNuc == 'i');
      }
      if (finalNuc == 'a') return finalOnset == 'p';
      return false;
    case 'f':
      if (finalNuc != 'i') return false;
      if (const <String>{'f', 't', 's', 'd', 'c', 'st'}.contains(finalOnset)) {
        return true;
      }
      if (finalOnset == 'r') {
        return const <String>{'e', 'a'}.contains(firstNuc);
      }
      if (finalOnset == 'l' || finalOnset == 'pl') {
        return between.endsWith('mpl') || firstNuc == 'a';
      }
      return false;
    case 'r':
      if (finalNuc == 'o') {
        return const <String>{'t', 'm', 'g'}.contains(finalOnset);
      }
      if (finalNuc == 'e' || finalNuc == 'er') return finalOnset == 't';
      return false;
    case 'pl':
      return finalNuc == 'i' && finalOnset == 't';
    case 'mbl':
      return finalNuc == 'e' && finalOnset == 's';
    case 'll':
      return finalNuc == 'u' && finalOnset == 'f';
    case 'tr':
      return finalNuc == 'e' &&
          const <String>{'t', 'm', ''}.contains(finalOnset);
    case 'str':
      return (finalNuc == 'u' && finalOnset == 'd') ||
          (finalNuc == 'i' &&
              const <String>{'n', 'g', 't', 'm'}.contains(finalOnset)) ||
          (finalNuc == 'e' && const <String>{'r', 'p'}.contains(finalOnset));
    case 'dg':
      return finalNuc == 'e' && finalOnset == 'l';
    case 't':
      if (finalNuc == 'i') {
        return const <String>{'l', 't', 'v', 'c'}.contains(finalOnset);
      }
      if (finalNuc == 'eigh') return true;
      if (finalNuc == 'e') return finalOnset == 'n' && prev.$3 == 'i';
      return false;
    case 'th':
      return finalNuc == 'a' && finalOnset == 'p';
    case 'sh':
      return finalNuc == 'i' &&
          const <String>{'n', 'l', 'r', 'gu', 'qu'}.contains(finalOnset);
    case '':
      if (finalNuc != 'ar') return false;
      if (finalOnset == 'r') return firstNuc == 'e';
      if (finalOnset == 'br') return firstNuc == 'i';
      if (finalOnset == 'f' || finalOnset == 't') return firstNuc == 'a';
      if (finalOnset == 'h') return nuclei.length >= 3;
      return false;
    default:
      return false;
  }
}

