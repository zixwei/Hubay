import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:octopus/core/models.dart';
import 'package:octopus/pages/audit_page.dart';

void main() {
  testWidgets('A4: copy with empty exportText shows feedback, not silent',
      (WidgetTester tester) async {
    await tester.pumpWidget(
      ProviderScope(
        child: MaterialApp(
          home: AuditPage(
            taskId: 'T-SEC4',
            loader: () async => const TaskAuditPage(
              taskId: 'T-SEC4',
              gaps: <String>['no_cost_entries'],
              exportText: '',
            ),
          ),
        ),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await tester.tap(find.byTooltip('复制审计摘要'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('暂无审计摘要可复制'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('cost card renders honest no-cost state',
      (WidgetTester tester) async {
    await tester.pumpWidget(
      ProviderScope(
        child: MaterialApp(
          home: AuditPage(
            taskId: 'T-SEC4',
            loader: () async => const TaskAuditPage(
              taskId: 'T-SEC4',
              gaps: <String>['no_cost_entries'],
              exportText: 'summary',
            ),
          ),
        ),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    await tester.scrollUntilVisible(find.text('成本'), 200,
        scrollable: find.byType(Scrollable).first);
    await tester.pump();
    expect(find.textContaining('暂无成本记录'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
