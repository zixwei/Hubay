import 'l10n.dart';

export '../widgets/vendor_avatar.dart';
export 'vendor_store.dart';

/// vendor 值 -> 本地官方 logo (§4.14)。大圆 / 列表 / 会话头 / 注册预览全走这张表。
// ignore: constant_identifier_names
const Map<String, String> VENDOR_LOGOS = <String, String>{
  'muse': 'assets/vendor/logo-muse.png',
  'claude': 'assets/vendor/logo-claude.png',
  'gemini': 'assets/vendor/logo-gemini.png',
  'chatgpt': 'assets/vendor/logo-chatgpt.png',
  // Codex 官方 logo (云朵 >_ 紫蓝渐变, 非 OpenAI/ChatGPT 通用标):
  // lobehub/lobe-icons codex-color.svg 渲染 512px (官方 artwork 复刻)。
  'codex': 'assets/vendor/logo-codex.png',
  'grok': 'assets/vendor/logo-grok.png',
  // Grok Bot 官方应用图标: 白圆脸双黑眼黑底, 与 Grok 黑洞标不同。
  // 来源: 官方 App Store listing (apps.apple.com/us/app/grok-bot/id6794501026)
  // 512px 图标原文件, 不是只剩双眼的透明裁切图。
  'grok-bot': 'assets/vendor/logo-grok-bot.png',
  'cue': 'assets/vendor/logo-cue.png',
  'antigravity': 'assets/vendor/logo-antigravity.png',
  'manus': 'assets/vendor/logo-manus.png',
  'cursor': 'assets/vendor/logo-cursor.png',
  'perplexity': 'assets/vendor/logo-perplexity.png',
  // DeepSeek Harness 黑鲸标: deepseek-ai/deepseek-harness 官方仓
  // apps/web/public/icon-512.png 官方应用图标原文件。与 DeepSeek 蓝鲸标
  // (chat/API) 是两个产品标, 不混用; 裸 'deepseek' 不映射到本键。
  'deepseek-harness': 'assets/vendor/logo-deepseek-harness.png',
  // AWS Quick 官方应用图标: 紫粉六边形标。来源: 官方 App Store
  // listing (apps.apple.com/app/aws-quick/id1148226615) 512px 图标。
  'aws-quick': 'assets/vendor/logo-aws-quick.png',
};

/// 产品自报名别名 -> vendor 键 (agent redeem 时 product 写法不一)。
const Map<String, String> kVendorAliases = <String, String>{
  'google gemini': 'gemini',
  'gemini cli': 'gemini',
  'google antigravity': 'antigravity',
  'antigravity ide': 'antigravity',
  'antigravity cli': 'antigravity',
  'cue by manus': 'cue',
  'manus cue': 'cue',
  'xai grok': 'grok',
  'grok api': 'grok',
  'grok bot': 'grok-bot',
  'grokbot': 'grok-bot',
  'cursor ai': 'cursor',
  'cursor editor': 'cursor',
  'perplexity ai': 'perplexity',
  'claude code': 'claude',
  'guse': 'muse',
  'xuse': 'muse',
  'wuse': 'muse',
  'anthropic claude': 'claude',
  'openai chatgpt': 'chatgpt',
  'chat gpt': 'chatgpt',
  'deepseek harness': 'deepseek-harness',
  'dsh': 'deepseek-harness',
  'openai codex': 'codex',
  'codex cli': 'codex',
  'aws quick': 'aws-quick',
  'amazon quick': 'aws-quick',
};

/// 连接面板厂商下拉 (§4.5 原文六项); 'other' = 其他, 回退字母圆。
List<MapEntry<String, String>> get kVendorChoices => <MapEntry<String, String>>[
  MapEntry<String, String>('gemini', 'Gemini'),
  MapEntry<String, String>('claude', 'Claude'),
  MapEntry<String, String>('muse', 'Muse'),
  MapEntry<String, String>('chatgpt', 'ChatGPT'),
  MapEntry<String, String>('codex', 'Codex'),
  MapEntry<String, String>('grok', 'Grok'),
  MapEntry<String, String>('grok-bot', 'Grok Bot'),
  MapEntry<String, String>('antigravity', 'Antigravity'),
  MapEntry<String, String>('cue', 'Cue'),
  MapEntry<String, String>('manus', 'Manus'),
  MapEntry<String, String>('cursor', 'Cursor'),
  MapEntry<String, String>('perplexity', 'Perplexity'),
  MapEntry<String, String>('deepseek-harness', 'DeepSeek Harness'),
  MapEntry<String, String>('aws-quick', 'AWS Quick'),
  MapEntry<String, String>('other', tr('其他')),
];

/// 职责选项 (§4.5); 连接表单不选角色, 连好后用户自行定职责时用。
List<String> get kRoleChoices => <String>[tr('执行'), tr('复核'), tr('军师'), tr('监督'), tr('总协调')];

String? vendorKey(String? raw) {
  if (raw == null) return null;
  // Normalize self-reported spellings (#u260ol): case, runs of
  // space/underscore/hyphen, and a trailing parenthetical qualifier
  // must not drop a known vendor to the letter circle.
  String v = raw.trim().toLowerCase();
  v = v.replaceAll(RegExp(r'\s*\([^)]*\)\s*$'), '');
  v = v.replaceAll(RegExp(r'[_\-]+'), ' ');
  v = v.replaceAll(RegExp(r'\s+'), ' ').trim();
  final String hyphenated = v.replaceAll(' ', '-');
  if (VENDOR_LOGOS.containsKey(v)) return v;
  if (VENDOR_LOGOS.containsKey(hyphenated)) return hyphenated;
  return kVendorAliases[v] ?? kVendorAliases[hyphenated];
}

