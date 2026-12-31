part of 'quota_display.dart';

/// 强形凭据清单, 逐项对齐 #303 quota_sync._SECRET_VALUE_PATTERNS
/// + _AWS_PREFIXES (B3, head b97eb5b): 无 scheme userinfo 两形、
/// AWS 12 前缀含分组/拆分形。B2.3 合法基线不回退: 无 {40,}
/// 兜底长串, 合法 40/45 位引用、UUID、描述性 ASIA-PACIFIC 照显。
/// Bearer 不再单设长度门槛 (B4.5): 并入绑定层值形判定, 与 #303
/// 同口径 (描述性 "Bearer <redacted>" 照显, 令牌形尾巴降级)。
/// fw_ 为本层保留强形 (Fireworks key 形, #303 清单外, 只严不松)。
String _awsPrefixPattern(String prefix) => prefix.split('').join(r'[-_.\s]?');

final RegExp _secretShaped = RegExp(
  r'(-----begin [a-z ]*private key-----|'
  r'\b(?:sk|rk|pk)[-_](?:live|test|proj)?[-_]?[A-Za-z0-9]{8,}|'
  r'\bsk-(?:ant|proj)-[A-Za-z0-9_\-]{8,}|'
  r'\bgh[pousr]_[A-Za-z0-9]+|\bgithub_pat_[A-Za-z0-9_]+|'
  r'\bxox[baprs]-[A-Za-z0-9\-]{10,}|'
  '(?:^|[^A-Za-z0-9])(?:'
  '${<String>[
    'ABIA',
    'ACCA',
    'AGPA',
    'AIDA',
    'AIPA',
    'AKIA',
    'ANPA',
    'ANVA',
    'APKA',
    'AROA',
    'ASCA',
    'ASIA'
  ].map(_awsPrefixPattern).join('|')}'
  r')[-_.\s]?(?:[0-9A-Z]{16}'
  r'|(?:[0-9A-Z]{4}[-_.\s]){3}[0-9A-Z]{4}'
  r'|[0-9A-Z]{8}[-_.\s][0-9A-Z]{8})(?![A-Za-z0-9])|'
  r'\bAIza[0-9A-Za-z_\-]{20,}|'
  r'\bgl(?:pat|rt|so|cbt)[-_][A-Za-z0-9_\-]{8,}|'
  r'\bnpm[-_][A-Za-z0-9]{8,}|\bpypi[-_][A-Za-z0-9_\-]{8,}|'
  r'\bdo(?:p[-_]v1|o[-_]v1)[-_][A-Za-z0-9]{8,}|\bdopt_[A-Za-z0-9]{8,}|'
  r'\bhf[-_][A-Za-z0-9]{8,}|\bwhsec[-_][A-Za-z0-9]{8,}|'
  r'\bya29\.[A-Za-z0-9_\-]{8,}|\bSG\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}|'
  r'AWS4-HMAC|://[^/@\s]*:[^/@\s]+@|'
  // B3.1 无 scheme userinfo 两形 (冒号/等号), 对齐 #303。
  r'(?:^|[^A-Za-z0-9_.\-])[^/@\s:=]{1,64}[:=][^/@\s]{1,128}@[A-Za-z0-9.\-]+|'
  r'\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{4,}|'
  r'\bfw_[A-Za-z0-9_\-]{8,})',
  caseSensitive: false,
);

/// B4.3/B5.2 单管线规范化 (筛查专用, 显示原文不改写), 镜像
/// #303 _normalize/_screen_variants (head b97eb5b):
/// 折叠 = NFKD 全量生成表 quotaNfkdFold (tool/
/// generate_quota_fold_tables.py 程序化生成, 审计缺口 0, 含
/// 数学 13 块/等宽块/序数符/圈字/罗马/全角) + 数学希腊区间
/// 算术 + _modifierFold + _confusableFold (镜像 #303 同形表
/// 含 Cherokee, 补希腊符号变体/词尾 sigma); 命名实体 =
/// HTML5 全集生成表 quotaHtml5Entities (diff 0, 含希腊族);
/// 剥离 = Cf/Mn/Me 类别区间表 (_stripRanges, 二分查找);
/// 解码固定点 (见 _decodeFixedPoint) 后重折叠; 变体 = 每种子
/// plain/leet/强 leet 三形。禁逐变体打补丁: 新兄弟形由区间/
/// 类别/生成表整族覆盖。
bool _isStrippedRune(int r) {
  int lo = 0;
  int hi = _stripRanges.length ~/ 2 - 1;
  while (lo <= hi) {
    final int mid = (lo + hi) ~/ 2;
    if (r < _stripRanges[mid * 2]) {
      hi = mid - 1;
    } else if (r > _stripRanges[mid * 2 + 1]) {
      lo = mid + 1;
    } else {
      return true;
    }
  }
  return false;
}

const String _greekCapitals = 'ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡϴΣΤΥΦΧΨΩ';
const String _greekSmalls = 'αβγδεζηθικλμνξοπρςστυφχψω';

String? _foldRune(int r) {
  if (r == 0x3000 || r == 0x00A0 || (r >= 0x2000 && r <= 0x200A)) {
    return ' ';
  }
  // 数学希腊 5 块 x 58: 先折回希腊字母, 再走同形表 (β=b, γ=r)。
  // (数学字母 13 块含等宽块、圈字、罗马数字、全角、序数符
  // ª/º 均在 NFKD 全量生成表 quotaNfkdFold 内, B5.2。)
  if (r >= 0x1D6A8 && r <= 0x1D7CB) {
    final int off = (r - 0x1D6A8) % 58;
    if (off < 25) {
      final int g = _greekCapitals.runes.elementAt(off);
      return _confusableFold[g] ?? String.fromCharCode(g);
    }
    if (off >= 26 && off < 51) {
      final int g = _greekSmalls.runes.elementAt(off - 26);
      return _confusableFold[g] ?? String.fromCharCode(g);
    }
    // offset 25/51 (nabla/partial) 与 52-57 变体符号
    // (epsilon/theta/kappa/phi/rho/pi symbol) 不在此返回 null
    // 遮蔽生成表: 落到下方 NFKD 全量表, 变体经
    // 「数学变体 -> 普通希腊 εθκφρπ -> 同形 e/o/k/o/p/n」链
    // 折叠 (B6.2, 生成器审计覆盖数学希腊变体全集)。
  }
  return quotaNfkdFold[r] ?? _modifierFold[r] ?? _confusableFold[r];
}

String _foldForScreen(String text) {
  final StringBuffer out = StringBuffer();
  for (final int r in text.runes) {
    if (_isStrippedRune(r)) continue;
    out.write(_foldRune(r) ?? String.fromCharCode(r));
  }
  return out.toString();
}

/// 实体边界多解析 (镜像 #303 _entity_boundary_parse 三策略):
/// &#x70assword 的短 hex 形、&#X104; 的 x-十进制形、&#1123 的
/// 有界十进制形, 每策略一颗种子全筛, 不靠单一正则。
String _entityBoundaryParse(String text, String strategy) {
  String? chr(int v) => (v >= 32 && v < 127) ? String.fromCharCode(v) : null;
  if (strategy == 'short-hex') {
    return text.replaceAllMapped(
      RegExp(r'&#[xX]0*([0-9a-fA-F]{2});?(?=[0-9a-zA-Z&;])'),
      (Match m) => chr(int.parse(m.group(1)!, radix: 16)) ?? m.group(0)!,
    );
  }
  if (strategy == 'x-decimal') {
    return text.replaceAllMapped(
      RegExp(r'&#[xX]0*(\d{2,3});?'),
      (Match m) => chr(int.parse(m.group(1)!)) ?? m.group(0)!,
    );
  }
  return text.replaceAllMapped(
    RegExp(r'&#0*(\d{2,3})(?=\d)'),
    (Match m) => chr(int.parse(m.group(1)!)) ?? m.group(0)!,
  );
}

String _decodeOnce(String text, String? strategy) {
  String s = text;
  if (s.contains('%')) {
    s = s.replaceAllMapped(
      RegExp(r'%[uU]([0-9a-fA-F]{4})'),
      (Match m) => String.fromCharCode(int.parse(m.group(1)!, radix: 16)),
    );
    // 深百分号链一趟折叠 (%252525...61 -> a), 层数不作边界。
    s = s.replaceAllMapped(
      RegExp(r'%(?:25)+([0-9a-fA-F]{2})'),
      (Match m) => String.fromCharCode(int.parse(m.group(1)!, radix: 16)),
    );
    // 百分号按 UTF-8 解码 (对齐 unquote): 连续 %XX 先拼字节再解,
    // 全角/西里尔等非 ASCII 形 (%EF%BD%93, %D1%95) 还原后折叠。
    s = s.replaceAllMapped(RegExp(r'(?:%[0-9a-fA-F]{2})+'), (Match m) {
      final String hex = m.group(0)!.replaceAll('%', '');
      final List<int> bytes = <int>[
        for (int i = 0; i < hex.length; i += 2)
          int.parse(hex.substring(i, i + 2), radix: 16),
      ];
      return utf8.decode(bytes, allowMalformed: true);
    });
  }
  if (s.contains(r'\u') || s.contains(r'\U') || s.contains(r'\x')) {
    s = s.replaceAllMapped(
      RegExp(r'\\+(?=[uU](?:[0-9a-fA-F]{4}|\{[0-9a-fA-F]+\})'
          r'|x[0-9a-fA-F]{2})'),
      (Match m) => r'\',
    );
    s = s.replaceAllMapped(RegExp(r'\\[uU]\{([0-9a-fA-F]+)\}'), (Match m) {
      final int v = int.parse(m.group(1)!, radix: 16);
      return v <= 0x10FFFF ? String.fromCharCode(v) : m.group(0)!;
    });
    s = s.replaceAllMapped(RegExp(r'\\U([0-9a-fA-F]{8})'), (Match m) {
      final int v = int.parse(m.group(1)!, radix: 16);
      return v <= 0x10FFFF ? String.fromCharCode(v) : m.group(0)!;
    });
    s = s.replaceAllMapped(
      RegExp(r'\\u([0-9a-fA-F]{4})'),
      (Match m) => String.fromCharCode(int.parse(m.group(1)!, radix: 16)),
    );
    s = s.replaceAllMapped(
      RegExp(r'\\x([0-9a-fA-F]{2})'),
      (Match m) => String.fromCharCode(int.parse(m.group(1)!, radix: 16)),
    );
  }
  if (strategy != null && s.contains('&')) {
    s = _entityBoundaryParse(s, strategy);
  }
  if (s.contains('&')) {
    // 规范实体解码: 数值 (hex/十进制, 分号可缺) + 命名实体表
    // (数学/符号族整族, &sopf;&kopf; 形) + &amp; 双编码下一轮。
    s = s.replaceAllMapped(RegExp(r'&#[xX]([0-9a-fA-F]+);?'), (Match m) {
      final int v = int.parse(m.group(1)!, radix: 16);
      return v <= 0x10FFFF ? String.fromCharCode(v) : m.group(0)!;
    });
    s = s.replaceAllMapped(RegExp(r'&#(\d+);?'), (Match m) {
      final int v = int.parse(m.group(1)!);
      return v <= 0x10FFFF ? String.fromCharCode(v) : m.group(0)!;
    });
    // HTML5 命名实体全集 (quotaHtml5Entities, 生成表 diff 0):
    // 最长匹配, 含希腊族与无分号旧形; 多字符值原样代入后折叠。
    s = s.replaceAllMapped(RegExp(r'&[A-Za-z][A-Za-z0-9]{0,32};?'), (Match m) {
      final String whole = m.group(0)!;
      for (int len = whole.length - 1; len >= 2; len--) {
        final String? v = quotaHtml5Entities[whole.substring(1, 1 + len)];
        if (v != null) return v + whole.substring(1 + len);
      }
      return whole;
    });
    s = s.replaceAll('&amp;', '&');
    s = s.replaceAllMapped(RegExp(r'&amp(?![A-Za-z0-9=])'), (Match m) => '&');
  }
  return _foldForScreen(s);
}

/// 解码到固定点, 不设轮数硬顶 (镜像 #303): 每步解码严格缩短
/// 编码 (%XX 3->1, \uXXXX 6->1, &#NNN; >=5->1), seen 集防环,
/// 合法文本 1-2 轮稳定。256 轮仅作病态输入安全闸 (深百分号链
/// 已一趟折叠, 正常链远不及此)。
String _decodeFixedPoint(String seed, String? strategy) {
  String text = seed;
  final Set<String> seen = <String>{text};
  for (int i = 0; i < 256; i++) {
    final String next = _decodeOnce(text, strategy);
    if (next == text || !seen.add(next)) return next;
    text = next;
  }
  return text;
}

String _foldProtectingIdentifiers(String text, String Function(String) fold) {
  final String protected = text
      .replaceAllMapped(
          RegExp(r'auth0', caseSensitive: false), (Match m) => '\uE000')
      .replaceAllMapped(
          RegExp(r'oauth2', caseSensitive: false), (Match m) => '\uE001');
  return fold(protected)
      .replaceAll('\uE000', 'auth0')
      .replaceAll('\uE001', 'oauth2');
}

const Map<String, String> _leetDigits = <String, String>{
  '0': 'o',
  '1': 'i',
  '3': 'e',
  '4': 'a',
  '5': 's',
  '7': 't',
  '8': 'b',
};

String _leetFold(String text) {
  String fold(String t) => t
      .replaceAllMapped(
        RegExp(r'(?<=[A-Za-z])[0134578](?=[A-Za-z])'),
        (Match m) => _leetDigits[m.group(0)]!,
      )
      .replaceAll('@', 'a')
      .replaceAll(r'$', 's');
  return _foldProtectingIdentifiers(text, fold);
}

String _leetFoldAggressive(String text) {
  String fold(String t) => t.replaceAllMapped(
        RegExp(r'[@$0134578!]'),
        (Match m) => const <String, String>{
          '@': 'a',
          r'$': 's',
          '0': 'o',
          '1': 'i',
          '3': 'e',
          '4': 'a',
          '5': 's',
          '7': 't',
          '8': 'b',
          '!': 'i',
        }[m.group(0)]!,
      );
  return _foldProtectingIdentifiers(text, fold);
}

/// 筛查变体: plain/leet/强 leet x 每颗解码种子 (规范 + 实体
/// 三策略, 去重)。实体可能解码中途才出现 (%26%23x70...),
/// 三策略无条件作种子 (镜像 #303 B4-R46)。
List<(String, bool)> _screenVariants(String value) {
  final List<String> seeds = <String>[_foldForScreen(value)];
  for (final String? strategy in <String?>[
    null,
    'short-hex',
    'x-decimal',
    'bounded-decimal',
  ]) {
    final String text = _decodeFixedPoint(seeds[0], strategy);
    if (!seeds.contains(text)) seeds.add(text);
  }
  // 变体去重 (plain 标记取或): 无 leet 字符的正常文本三形相同,
  // 只筛一次; 强形仍只查 plain/解码种子。
  final Map<String, bool> byVariant = <String, bool>{};
  for (final String seed in seeds) {
    byVariant[seed] = true;
    byVariant.putIfAbsent(_leetFold(seed), () => false);
    byVariant.putIfAbsent(_leetFoldAggressive(seed), () => false);
  }
  return byVariant.entries
      .map((MapEntry<String, bool> e) => (e.key, e.value))
      .toList();
}

