// 本地厂商/角色映射与三栏宽度持久化 (代码地图 §2: 共用核心 core/)。
//
// 从 vendor_logos.dart move-only 抽出: logo 表只管 logo, 本地存储
// (VendorStore / parsePaneWidths / vendorStoreProvider) 单独一处。
// vendor_logos.dart re-export 本文件, 既有调用方 import 不变。

import 'dart:convert';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'agent_sort.dart';
import 'l10n.dart';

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
