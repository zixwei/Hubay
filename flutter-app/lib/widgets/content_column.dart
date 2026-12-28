import 'package:flutter/material.dart';

import '../theme/app_theme.dart';

/// Single-column page content cap (owner screenshot 2026-12-28, secrets
/// page at 1918 wide): cards/search stretched ~1740px edge to edge and
/// the sort dropdown hugged the right edge. Content is capped at
/// [AppLayout.contentMaxWidth] and centered; narrower than the cap the
/// layout is unchanged (a constraint, not a fixed width).
///
/// Only for single-column list/form pages. Wide surfaces (task board,
/// multi-pane workbench, wide tables) must NOT be wrapped: they use the
/// full width on purpose.
class ContentColumn extends StatelessWidget {
  const ContentColumn({super.key, this.padding, required this.child});

  /// Optional page padding, applied outside the cap (same place the
  /// page's old Padding sat, so narrow-window layout is identical).
  final EdgeInsetsGeometry? padding;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    Widget content = Align(
      alignment: Alignment.topCenter,
      child: ConstrainedBox(
        constraints:
            const BoxConstraints(maxWidth: AppLayout.contentMaxWidth),
        // Fill the capped width instead of shrinking to the widest
        // child, so headers/search rows keep their full-row layout.
        child: SizedBox(width: double.infinity, child: child),
      ),
    );
    if (padding != null) {
      content = Padding(padding: padding!, child: content);
    }
    return content;
  }
}
