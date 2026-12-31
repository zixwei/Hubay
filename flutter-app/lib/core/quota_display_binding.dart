part of 'quota_display.dart';

bool _placeholder(String value0) {
  final String value =
      value0.replaceAll(RegExp(r'''^[.,;:!?"']+|[.,;:!?"']+$'''), '');
  return RegExp(r'^[<\[{].*[>\]}]$').hasMatch(value) ||
      RegExp(r'^[*xX•·._-]+$').hasMatch(value);
}

List<String> _segments(String text) {
  final String spaced = text
      .replaceAllMapped(RegExp(r'(?<=[a-z0-9])(?=[A-Z])'), (Match m) => ' ')
      .replaceAllMapped(RegExp(r'(?<=[A-Z])(?=[A-Z][a-z])'), (Match m) => ' ');
  return spaced
      .split(RegExp(r'[^A-Za-z0-9]+'))
      .where((String s) => s.isNotEmpty)
      .map((String s) => s.toLowerCase())
      .toList();
}

List<String> _mergeCompoundSegments(List<String> segments) {
  final List<String> merged = <String>[];
  int i = 0;
  while (i < segments.length) {
    if (i + 1 < segments.length) {
      final String? hit =
          _compoundSubjects['${segments[i]} ${segments[i + 1]}'];
      if (hit != null) {
        merged.add(hit);
        i += 2;
        continue;
      }
    }
    merged.add(segments[i]);
    i += 1;
  }
  return merged;
}

/// 粘连主体描述后缀 (B6.1): passwordless/tokenless/secretive
/// 类 rest 为派生后缀 (可链 less+ness/ful+ly/ize+ation) 时是
/// 描述构词, 不是绑定值; rest=后缀+不透明残留 (lessjtdupmne)
/// 剥链后有残留, 不在此放行, 仍走不透明判定。
bool _descriptiveSuffixRest(String rest) {
  const List<String> suffixes = <String>[
    'ization',
    'isation',
    'lessness',
    'fulness',
    'iveness',
    'ability',
    'ibility',
    'ational',
    'less',
    'ness',
    'ment',
    'ments',
    'tion',
    'sion',
    'able',
    'ible',
    'ously',
    'ively',
    'ally',
    'ical',
    'ship',
    'hood',
    'wise',
    'ful',
    'ous',
    'ive',
    'ity',
    'ies',
    'ize',
    'ise',
    'ized',
    'ised',
    'izing',
    'ising',
    'ing',
    'est',
    'ist',
    'ism',
    'dom',
    'ed',
    'er',
    'ly',
    'al',
    'ic',
    's',
    'es',
  ];
  String r = rest;
  bool stripped = false;
  while (r.isNotEmpty) {
    String? hit;
    for (final String suffix in suffixes) {
      if (r == suffix || r.endsWith(suffix)) {
        hit = suffix;
        break;
      }
    }
    if (hit == null) return false;
    stripped = true;
    r = r.substring(0, r.length - hit.length);
  }
  return stripped;
}

/// 整段是否真词条派生形 (secretaseliness->secretase):
/// 剥描述后缀链后核是真词条, 段内主体子串 (secret) 不
/// 作绑定主体误绑。
bool _attestedDerivative(String seg) {
  final Set<String> lemmas = quotaAttestedLemmas();
  if (lemmas.contains(seg)) return true;
  const List<String> suffixes = <String>[
    'liness',
    'lier',
    'liest',
    'ness',
    'less',
    'ful',
    'ing',
    'est',
    'ed',
    'er',
    'ly',
    'es',
    's',
  ];
  final Set<String> seen = <String>{seg};
  final List<String> queue = <String>[seg];
  int head = 0;
  while (head < queue.length) {
    final String current = queue[head++];
    for (final String suffix in suffixes) {
      if (!current.endsWith(suffix) || current.length <= suffix.length + 2) {
        continue;
      }
      final String candidate =
          current.substring(0, current.length - suffix.length);
      if (lemmas.contains(candidate)) return true;
      if (seen.add(candidate)) queue.add(candidate);
    }
  }
  return false;
}

bool _segmentBindingHit(String variant) {
  final List<String> segments = _mergeCompoundSegments(_segments(variant));
  for (int i = 0; i < segments.length; i++) {
    final String seg = segments[i];
    if (_benignCompounds.any(seg.startsWith)) continue;
    final bool strong = _strongSubjects.contains(seg);
    final bool weak = _weakSubjects.contains(seg);
    if (strong || weak) {
      String? next = i + 1 < segments.length ? segments[i + 1] : null;
      if (next != null && _filler.contains(next) && i + 2 < segments.length) {
        next = segments[i + 2];
      }
      if (next != null) {
        if ((seg == 'pin' || seg == 'otp') &&
            RegExp(r'^\d+$').hasMatch(next) &&
            next.length >= 4) {
          return true;
        }
        if (_segmentValue(next, weak: weak) || _opaqueAlphaValue(next)) {
          return true;
        }
      }
      continue;
    }
    // 整段真词条派生形 (secretaseliness) 段内主体子串
    // 不作绑定主体; 主体段本身与邻接值判定不受影响。
    if (_attestedDerivative(seg)) continue;
    for (final String subject in _strongSubjects) {
      final int idx = seg.indexOf(subject);
      if (idx < 0) continue;
      final String rest = seg.substring(idx + subject.length);
      if (RegExp(r'^\d+$').hasMatch(rest) &&
          rest.length >= (idx == 0 ? 2 : 4)) {
        return true;
      }
      if (idx == 0 && rest.isNotEmpty && !_descriptiveSuffixRest(rest)) {
        if (_segmentValue(rest) || _opaqueAlphaValue(rest)) {
          return true;
        }
        // B8.3 粘连残留: rest 以描述后缀链开头 (ization/
        // isation/less/ness/ful/ive/ity/ize/ise/ing/ed/er/
        // ly/al/ic/s/es) 时剥链后残留走同一规范化判定,
        // 接缝簇 nj/jt 不得赚取合规分割
        // (passwordizationjtdupmne 类)。
        String residual = rest;
        bool strippedPrefix = false;
        bool changedPrefix = true;
        const List<String> prefixes = <String>[
          'ization',
          'isation',
          'lessness',
          'fulness',
          'iveness',
          'ability',
          'ibility',
          'ational',
          'less',
          'ness',
          'ment',
          'tion',
          'sion',
          'able',
          'ible',
          'ously',
          'ively',
          'ally',
          'ical',
          'ship',
          'hood',
          'wise',
          'ful',
          'ous',
          'ive',
          'ity',
          'ies',
          'ize',
          'ise',
          'ized',
          'ised',
          'izing',
          'ising',
          'ing',
          'est',
          'ist',
          'ism',
          'dom',
          'ed',
          'er',
          'ly',
          'al',
          'ic',
          'es',
          's',
        ];
        while (changedPrefix) {
          changedPrefix = false;
          for (final String prefix in prefixes) {
            if (residual.length > prefix.length &&
                residual.startsWith(prefix)) {
              residual = residual.substring(prefix.length);
              strippedPrefix = true;
              changedPrefix = true;
              break;
            }
          }
        }
        if (strippedPrefix &&
            residual.isNotEmpty &&
            (_segmentValue(residual) || _opaqueAlphaValue(residual))) {
          return true;
        }
      }
    }
    for (final String subject in <String>['pin', 'otp']) {
      if (seg.startsWith(subject) &&
          RegExp(r'^\d+$').hasMatch(seg.substring(subject.length)) &&
          seg.length - subject.length >= 4) {
        return true;
      }
    }
  }
  return false;
}

String _joinCompoundSubjects(String text) {
  String s = text;
  s = s.replaceAllMapped(
    RegExp(r'\bpass[^A-Za-z0-9]+(word|phrase|code|key)\b',
        caseSensitive: false),
    (Match m) => 'pass${m.group(1)!.toLowerCase()}',
  );
  s = s.replaceAllMapped(
    RegExp(
        r'\b(api|private|access|secret|auth|master|signing|encryption|session)[^A-Za-z0-9]+key\b',
        caseSensitive: false),
    (Match m) => '${m.group(1)!.toLowerCase()}key',
  );
  s = s.replaceAllMapped(
    RegExp(r'\b(access|refresh|auth|id)[^A-Za-z0-9]+token\b',
        caseSensitive: false),
    (Match m) => '${m.group(1)!.toLowerCase()}token',
  );
  s = s.replaceAllMapped(
    RegExp(r'\bclient[^A-Za-z0-9]+secret\b', caseSensitive: false),
    (Match m) => 'clientsecret',
  );
  s = s.replaceAllMapped(
    RegExp(r'\bsession[^A-Za-z0-9]+cookie\b', caseSensitive: false),
    (Match m) => 'cookie',
  );
  s = s.replaceAllMapped(
    RegExp(r'\bbearer[^A-Za-z0-9]+tokens?\b', caseSensitive: false),
    (Match m) => 'bearer',
  );
  return s;
}

final RegExp _assignBinding = RegExp(
  '(?<![A-Za-z0-9])($_subjectAlt)'
  r'''["']?\s*(?:=|=>)\s*["']?(\S{2,128})''',
  caseSensitive: false,
);
final RegExp _jsonBinding = RegExp(
  '(?<![A-Za-z0-9])($_subjectAlt)'
  r'''["']\s*:\s*["']([^"']{2,128})["']''',
  caseSensitive: false,
);
final RegExp _copulaBinding = RegExp(
  '(?<![A-Za-z0-9])($_subjectAlt)'
  r'''(\s*:\s*|\s+(?:is|equals|was)\s+|\s*[-—|]\s+|\s+)'''
  r'''(?:(value|code|string|text)(?:\s+(?:is|equals)\s+|\s*[:=]\s*|\s+))?'''
  r'''["']?([A-Za-z0-9][A-Za-z0-9._~+/=-]{1,127})''',
  caseSensitive: false,
);

final RegExp _dashBinding = RegExp(
  '(?<![A-Za-z0-9])($_subjectAlt)'
  r'[-_]([A-Za-z][A-Za-z0-9._~+/=-]{1,127})',
  caseSensitive: false,
);

bool _proseBindingHit(String variant) {
  final String text = _joinCompoundSubjects(variant);
  for (final Match m in _assignBinding.allMatches(text)) {
    if (!_placeholder(m.group(2)!)) return true;
  }
  for (final Match m in _jsonBinding.allMatches(text)) {
    if (!_placeholder(m.group(2)!)) return true;
  }
  // 分段显式绑定 (password-eIIQrXSFgJ): 分段层小写化会丢
  // 不规则大小写信号, 在原文层按不透明判定补查; 描述段
  // (secret-window/secret-window-12345678) 词形合规放行。
  for (final Match m in _dashBinding.allMatches(text)) {
    if (!_placeholder(m.group(2)!) && _opaqueAlphaValue(m.group(2)!)) {
      return true;
    }
  }
  for (final Match m in _copulaBinding.allMatches(text)) {
    final String subject = m.group(1)!.toLowerCase();
    final String separator = m.group(2)!;
    final String value = m.group(4)!;
    if (_placeholder(value)) continue;
    final bool colon = separator.contains(':');
    final bool explicit = m.group(3) != null ||
        RegExp(r'[:\-—|]|\b(?:is|equals|was)\b', caseSensitive: false)
            .hasMatch(separator);
    if (_strongSubjects.contains(subject)) {
      // B5.1 路径分离: 冒号显式绑定非占位值直接拦 (与赋值/
      // JSON 同口径); 系词/邻接/分段经不透明判定, 描述词
      // 放行。数字形仍走值形门 + 邻接描述复合例外。
      if (colon) return true;
      if (_opaqueAlphaValue(value)) return true;
      // 纯字母描述词已过不透明判定, 不再经旧元音比门
      // (password strengths 类元音贫描述词照显)。
      if (!RegExp(r'\d').hasMatch(value)) continue;
      final int digits = RegExp(r'\d').allMatches(value).length;
      if (_boundValue(value) &&
          (explicit ||
              digits != 1 ||
              value.length <= 8 ||
              _vowelRatio(value) < 0.3)) {
        return true;
      }
    } else if (subject == 'pin' || subject == 'otp') {
      if (RegExp(r'^\d+$').hasMatch(value) && value.length >= 4) {
        return true;
      }
    } else if (colon && subject != 'auth' && subject != 'oauth') {
      // 弱主体冒号显式绑定同拦 (session: zxcvbnm); auth:
      // 绑定为 #303 同口径已知限制, 不在此扩。
      return true;
    } else if (_opaqueAlphaValue(value)) {
      return true;
    }
  }
  return false;
}

String? _b64DecodedText(String candidate) {
  if (candidate.length < 16 || candidate.length > 8192) return null;
  final String body = candidate.replaceAll(RegExp(r'=+$'), '');
  if (body.length % 4 == 1) return null;
  final String std = body.replaceAll('-', '+').replaceAll('_', '/');
  final String padded = std + '=' * ((4 - std.length % 4) % 4);
  List<int> raw;
  try {
    raw = base64Decode(padded);
  } catch (_) {
    return null;
  }
  if (raw.length < 4) return null;
  String text;
  try {
    text = utf8.decode(raw);
  } catch (_) {
    return null;
  }
  if (text.isEmpty) return null;
  final int printable = text.runes
      .where((int r) => (r >= 32 && r != 127) || r == 10 || r == 13 || r == 9)
      .length;
  if (printable / text.runes.length < 0.95) return null;
  return text;
}

bool _strongShapeHit(String variant) {
  if (_secretShaped.hasMatch(variant)) return true;
  // 空白压实复查 (镜像 #303 compact): sk -x / s k-x / ghp_ x 形。
  final String compact = variant.replaceAll(RegExp(r'\s+'), '');
  if (compact != variant && _secretShaped.hasMatch(compact)) {
    return true;
  }
  return false;
}

/// base64 解出强形/绑值才命中 (镜像 #303 _base64_binding_hit,
/// 深度有界 3); base64 描述散文 (hello world / secret window)
/// 豁免照显。
bool _base64BindingHit(String variant, int depth) {
  if (depth >= 3) return false;
  int seen = 0;
  for (final Match m in RegExp(r'[A-Za-z0-9+/=_-]{16,}').allMatches(variant)) {
    if (++seen > 64) break;
    final String? decoded = _b64DecodedText(m.group(0)!);
    if (decoded != null && _isSecretShapedText(decoded, depth + 1)) {
      return true;
    }
  }
  return false;
}

bool _isSecretShapedText(String value, int depth) {
  final String trimmed = value.trim();
  if (trimmed.isEmpty) return false;
  // UUID / ISO 时间戳标识形豁免 (镜像 #303)。
  if (RegExp(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$',
          caseSensitive: false)
      .hasMatch(trimmed)) {
    return false;
  }
  if (RegExp(r'^\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}'
          r'(?::\d{2}(?:\.\d+)?)?(?:[Zz]|[+-]\d{2}:?\d{2})?$')
      .hasMatch(trimmed)) {
    return false;
  }
  for (final (String variant, bool plainSeed) in _screenVariants(value)) {
    if (_proseBindingHit(variant)) return true;
    if (_segmentBindingHit(variant)) return true;
    // 强形只查 plain/解码种子: leet 折叠会把描述词制造成熵形。
    if (plainSeed) {
      if (_strongShapeHit(variant)) return true;
      if (_base64BindingHit(variant, depth)) return true;
    }
  }
  return false;
}

/// M-b 扫描长度上限: 显示只截 64 字, 扫前 1024 字足够且防极端
/// 长文本二次扫描耗时。
bool _isSecretShaped(Object? value) {
  if (value == null) return false;
  String text = value.toString().trim();
  if (text.isEmpty) return false;
  if (text.length > 1024) text = text.substring(0, 1024);
  return _isSecretShapedText(text, 0);
}

