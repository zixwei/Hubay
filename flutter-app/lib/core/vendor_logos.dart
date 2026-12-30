import 'dart:convert';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'agent_sort.dart';
import 'l10n.dart';

export '../widgets/vendor_avatar.dart';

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
  // Grok Bot 官方 mark 是圆脸双眼, 与 Grok 黑洞标不同 (x.ai/bot)。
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

/// 解析持久化的三栏宽度: 只认 contacts/board 两键的有限数值,
/// 其余形状 (非对象顶层/字符串/数组/布尔/嵌套/坏 JSON) 一律丢弃回退默认。
/// 范围钳制在 agents_page 的 sanitizePaneWidth 做, 这里只管形状与有限性。
Map<String, double> parsePaneWidths(String? raw) {
  if (raw == null || raw.isEmpty) return <String, double>{};
  try {
    final dynamic decoded = jsonDecode(raw);
    if (decoded is Map) {
      return <String, double>{
        for (final MapEntry<dynamic, dynamic> e in decoded.entries)
          if ((e.key == 'contacts' || e.key == 'board') &&
              e.value is num &&
              (e.value as num).isFinite)
            e.key as String: (e.value as num).toDouble(),
      };
    }
  } catch (_) {
    // 损坏按默认宽度处理, 不崩。
  }
  return <String, double>{};
}

final Provider<VendorStore> vendorStoreProvider =
    Provider<VendorStore>((ref) => VendorStore());

/// 本地厂商映射 / 角色映射 / 主聊槽位 (Hub 无 vendor、role 字段, §4.14 v1 决定)。
class VendorStore {
  VendorStore({FlutterSecureStorage? storage})
      : _storage = storage ?? const FlutterSecureStorage();

  final FlutterSecureStorage _storage;

  static const String _keyVendorMap = 'vendor_map';
  static const String _keyRoleMap = 'role_map';
  static const String _keyMainSlot = 'main_slot_agent_id';
  static const String _keyPaneWidths = 'agents_pane_widths';
  static const String _keyAgentSortMode = 'agent_sort_mode';
  static String defaultMainSlot = 'muse';
  static String get defaultMainSlotRole => tr('总协调 · 主脑');

  Future<Map<String, String>> _readMap(String key) async {
    try {
      final String? raw = await _storage.read(key: key);
      if (raw == null || raw.isEmpty) return <String, String>{};
      final dynamic decoded = jsonDecode(raw);
      if (decoded is Map) {
        return decoded.map((dynamic k, dynamic v) =>
            MapEntry<String, String>(k.toString(), v.toString()));
      }
    } catch (_) {
      // 损坏的映射按空处理, 不崩。
    }
    return <String, String>{};
  }

  Future<void> _writeEntry(String key, String id, String value) async {
    final Map<String, String> map = await _readMap(key);
    map[id] = value;
    await _storage.write(key: key, value: jsonEncode(map));
  }

  Future<Map<String, String>> readVendorMap() => _readMap(_keyVendorMap);

  Future<Map<String, String>> readRoleMap() => _readMap(_keyRoleMap);

  Future<String> readMainSlot() async {
    final String? raw = await _storage.read(key: _keyMainSlot);
    if (raw == null || raw.isEmpty) return defaultMainSlot;
    return raw;
  }

  Future<void> setMainSlot(String agentId) async {
    await _storage.write(key: _keyMainSlot, value: agentId);
  }

  Future<void> setVendor(String id, String vendor) =>
      _writeEntry(_keyVendorMap, id, vendor);

  Future<void> setRole(String id, String role) =>
      _writeEntry(_keyRoleMap, id, role);

  /// 三栏宽度 (左成员列表 / 右全局看板), 用户拖动间隙后持久化。
  /// 损坏/缺失返回空, 调用方回退默认宽度。
  Future<Map<String, double>> readPaneWidths() async {
    try {
      return parsePaneWidths(await _storage.read(key: _keyPaneWidths));
    } catch (_) {
      // 损坏按默认宽度处理, 不崩。
      return <String, double>{};
    }
  }

  Future<void> writePaneWidths(Map<String, double> widths) async {
    try {
      await _storage.write(key: _keyPaneWidths, value: jsonEncode(widths));
    } catch (_) {
      // 写失败只丢持久化, 本次拖动仍生效。
    }
  }

  /// 成员排序模式 (手动/状态/连接时间), 本地持久化重启恢复;
  /// 缺失/损坏回退手动, 与 parseAgentSortMode 同口径。
  Future<AgentSortMode> readAgentSortMode() async {
    try {
      return parseAgentSortMode(await _storage.read(key: _keyAgentSortMode));
    } catch (_) {
      return AgentSortMode.manual;
    }
  }

  Future<void> writeAgentSortMode(AgentSortMode mode) async {
    try {
      await _storage.write(
          key: _keyAgentSortMode, value: agentSortModeName(mode));
    } catch (_) {
      // 写失败只丢持久化, 本次切换仍生效。
    }
  }
}
