import 'dart:math';

import 'package:flutter/material.dart';

import '../core/vendor_logos.dart';
import '../theme/app_theme.dart';

/// 共享头像组件层 (前端拆分 move-only 自 core/vendor_logos.dart 原文移入,
/// 不改行为): VendorAvatar / AgentIdentityRow / initialsFor。
/// vendor 表与 vendorKey 仍在 core/vendor_logos.dart, 调用方经其 export 零改动。

String initialsFor(String name) {
  final String t = name.trim();
  if (t.isEmpty) return '?';
  final String latin = t.replaceAll(RegExp(r'[^A-Za-z0-9]'), '');
  if (latin.isNotEmpty) {
    return latin.substring(0, min(2, latin.length)).toUpperCase();
  }
  return String.fromCharCode(t.runes.first);
}

/// 头像: 官方 logo, 加载失败先重试一次, 再失败才露字母圆; 不删图、单一渲染路径。
class VendorAvatar extends StatefulWidget {
  const VendorAvatar({
    super.key,
    required this.vendor,
    required this.name,
    this.size = 40,
    this.neutralPlaceholder = true,
  });

  final String? vendor;
  final String name;
  final double size;

  /// 无官方 logo 时只露中性占位图标, 不拿名字首字母冒充 logo
  /// (A5, 默认开; 显式 false 才露字母圆)。
  final bool neutralPlaceholder;

  @override
  State<VendorAvatar> createState() => _VendorAvatarState();
}

class _VendorAvatarState extends State<VendorAvatar> {
  static const int _maxRetries = 1;
  int _attempt = 0;
  bool _failed = false;

  @override
  void didUpdateWidget(VendorAvatar oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.vendor != widget.vendor) {
      _attempt = 0;
      _failed = false;
    }
  }

  void _onError() {
    if (_failed) return;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || _failed) return;
      setState(() {
        if (_attempt < _maxRetries) {
          _attempt++;
        } else {
          _failed = true;
        }
      });
    });
  }

  Widget _letters() {
    if (widget.neutralPlaceholder) {
      return Container(
        width: widget.size,
        height: widget.size,
        alignment: Alignment.center,
        decoration: BoxDecoration(
          shape: BoxShape.circle,
          color: AppColors.accentMuted,
          border: Border.all(color: AppColors.glassBorder(context)),
        ),
        child: Icon(
          Icons.smart_toy_outlined,
          size: widget.size * 0.55,
          color: Theme.of(context).colorScheme.onSurfaceVariant,
        ),
      );
    }
    return Container(
      width: widget.size,
      height: widget.size,
      alignment: Alignment.center,
      decoration: BoxDecoration(
        shape: BoxShape.circle,
        color: AppColors.accentMuted,
        border: Border.all(color: AppColors.glassBorder(context)),
      ),
      child: Text(
        initialsFor(widget.name),
        style: TextStyle(
          fontSize: widget.size * 0.36,
          fontWeight: FontWeight.w600,
          color: Theme.of(context).colorScheme.onSurface,
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    // product 为空且名字本身就是产品名时按名字查表: DeepSeek Harness /
    // Grok Bot / cue 档案 product 未填, 不能掉成通用机器人占位。
    // 只认这几个产品名, 不认 guse/xuse/wuse 等成员名别名 (那是 product
    // 自报名映射, 拿名字查会给无 product 的成员错挂 Muse logo)。
    // product 已填但查不到 (如裸 DeepSeek) 不拿名字冒充, 保持占位。
    final String nameNorm = widget.name.trim().toLowerCase();
    const Set<String> productNames = <String>{
      'deepseek harness',
      'dsh',
      'grok bot',
      'cue',
    };
    // cue 等成员 product 可能填了查不到的值 (other/旧写法), 名字本身
    // 是产品名时仍按名字查, 不掉通用占位 (主人 2027-01-02 cue logo 又没了)。
    final String? key = vendorKey(widget.vendor) ??
        ((productNames.contains(nameNorm) &&
                    ((widget.vendor ?? '').trim().isEmpty || nameNorm == 'cue'))
                ? vendorKey(widget.name)
                : null);
    final String? asset = key == null ? null : VENDOR_LOGOS[key];
    if (asset == null || _failed) return _letters();
    return ClipOval(
      child: Image.asset(
        asset,
        key: ValueKey<String>('$asset#$_attempt'),
        width: widget.size,
        height: widget.size,
        fit: BoxFit.cover,
        errorBuilder: (BuildContext context, Object error, StackTrace? stack) {
          _onError();
          return _letters();
        },
      ),
    );
  }
}

/// 选人行文案 (主人 2026-12-26): 用户命名 + 产品名称。
/// 产品为空、与命名完全相同、或命名已带「· 产品」后缀时只显命名,
/// 永不出现「xuse (xuse)」式重复。
String agentIdentityLabel(String name, String product) {
  final String n = name.trim();
  final String p = product.trim();
  if (p.isEmpty || p == n) return n;
  String norm(String v) => v
      .trim()
      .toLowerCase()
      .replaceAll(RegExp(r'\s*·\s*'), '·')
      .replaceAll(RegExp(r'\s+'), ' ');
  if (norm(n).endsWith('·${norm(p)}')) return n;
  return '$n · $p';
}

/// 选已连接 agent 的统一行 (主人 2026-12-26): 官方 logo +
/// 用户命名 + 产品名称。凡要选 agent 的按钮/下拉/勾选一律用它;
/// 无官方 logo 露中性占位, 不伪造、不拿文字当 logo。
class AgentIdentityRow extends StatelessWidget {
  const AgentIdentityRow({
    super.key,
    required this.name,
    this.product = '',
    this.vendor,
    this.logoSize = 24,
  });

  /// 用户命名 (空时调用方传 agentId)。
  final String name;

  /// 产品名称 (agent.product); 空或与命名相同则不显示。
  final String product;

  /// logo 查表键; 缺省用产品名查 (vendorKey 含别名表)。
  final String? vendor;
  final double logoSize;

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        VendorAvatar(
          vendor: vendor ?? product,
          name: name,
          size: logoSize,
          neutralPlaceholder: true,
        ),
        const SizedBox(width: 8),
        Flexible(
          child: Text(
            agentIdentityLabel(name, product),
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
          ),
        ),
      ],
    );
  }
}
