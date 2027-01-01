import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/theme/app_theme.dart';
import 'package:octopus/widgets/content_column.dart';

// Proportion fix (owner screenshot 2026-12-28, 1918-wide secrets page):
// single-column pages cap content at AppLayout.contentMaxWidth (1100)
// centered; wide boards/tables stay unwrapped. Per-page coverage is
// pinned by the source scan below plus the width pumps; real-device
// screenshots stay UNKNOWN until the owner desktop build.
void main() {
  Future<void> pumpAt(WidgetTester tester, Size size, Widget child) async {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(
      MaterialApp(home: Scaffold(body: child)),
    );
    await tester.pump();
  }

  Finder cappedBox() => find.byWidgetPredicate(
        (Widget w) =>
            w is ConstrainedBox &&
            w.constraints.maxWidth == AppLayout.contentMaxWidth,
      );

  test('content cap token is 1100', () {
    expect(AppLayout.contentMaxWidth, 1100);
  });

  testWidgets('1918 wide: content capped at 1100 and centered',
      (WidgetTester tester) async {
    await pumpAt(
      tester,
      const Size(1918, 1000),
      const ContentColumn(
        padding: EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text('header'),
            Expanded(child: SizedBox.expand(key: Key('body'))),
          ],
        ),
      ),
    );
    expect(tester.takeException(), isNull);
    final Size box = tester.getSize(cappedBox());
    expect(box.width, AppLayout.contentMaxWidth);
    final Offset topLeft = tester.getTopLeft(cappedBox());
    // Centered inside the 16px page padding: left gap == right gap.
    expect(topLeft.dx, closeTo((1918 - 1100) / 2, 0.5));
  });

  testWidgets('800 wide: full width inside padding, no overflow',
      (WidgetTester tester) async {
    await pumpAt(
      tester,
      const Size(800, 1000),
      const ContentColumn(
        padding: EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Text('header'),
            Expanded(child: SizedBox.expand()),
          ],
        ),
      ),
    );
    expect(tester.takeException(), isNull);
    expect(tester.getSize(cappedBox()).width, 800 - 32);
    expect(tester.getTopLeft(cappedBox()).dx, 16);
  });

  testWidgets('list child (approvals shape) gets bounded height',
      (WidgetTester tester) async {
    await pumpAt(
      tester,
      const Size(1918, 1000),
      ContentColumn(
        padding: const EdgeInsets.all(16),
        child: ListView(
          children: const <Widget>[Text('a'), Text('b')],
        ),
      ),
    );
    expect(tester.takeException(), isNull);
    expect(tester.getSize(cappedBox()).width, AppLayout.contentMaxWidth);
  });

  test('single-column pages wrapped, wide pages not wrapped', () {
    const List<String> wrapped = <String>[
      'secrets_page',
      'files_page',
      'memory_page',
      'search_page',
      'workflows_page',
      'approvals_page',
      'skillpedia_page',
      'connectors_page',
    ];
    for (final String page in wrapped) {
      final String src = <String>['lib/pages/$page.dart', ...Directory('lib/pages').listSync().whereType<File>().map((File f) => f.path).where((String x) => x.contains('/${page}_'))].map((String x) => File(x).readAsStringSync()).join('\n');
      expect(src, contains('ContentColumn('),
          reason: '$page must cap its single column');
    }
    // Wide surfaces keep full width on purpose (board / multi-pane).
    for (final String page in <String>['tasks_page', 'agents_page']) {
      final String src = <String>['lib/pages/$page.dart', ...Directory('lib/pages').listSync().whereType<File>().map((File f) => f.path).where((String x) => x.contains('/${page}_'))].map((String x) => File(x).readAsStringSync()).join('\n');
      expect(src, isNot(contains('ContentColumn(')),
          reason: '$page is a wide surface and must not be capped');
    }
  });
}
